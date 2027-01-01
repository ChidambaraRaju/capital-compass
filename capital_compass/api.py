"""Phase 4: Single-file async FastAPI backend for Capital Compass v2.

Exposes:
- POST /api/research/start              -> SSE stream (progress + HITL interrupt or final report)
- POST /api/research/{thread_id}/resume -> Resume HITL via Command(resume=...) and stream to end
- GET  /api/reports                     -> Saved report summaries (newest first)
- GET  /api/reports/{report_id}         -> Full saved report bundle (chart, debate, citations)
- GET  /api/health                      -> Postgres, Redis, and TensorZero health check
"""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
import logging
import sys
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from capital_compass.config import get_settings
from capital_compass.data.cache import RedisCache
from capital_compass.data.finnhub_client import FinnhubClient
from capital_compass.data.tavily_client import TavilyClient
from capital_compass.data.yfinance_client import YFinanceClient
from capital_compass.graph.builder import build_checkpoint_serde, build_research_graph
from capital_compass.graph.nodes.planner import validate_ticker
from capital_compass.llm import check_tensorzero_health
from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    FinalReport,
    FundamentalsData,
    HITLPlanDecision,
    ResearchPlan,
)

logger = logging.getLogger(__name__)

_REPORTS_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS reports (
        id TEXT PRIMARY KEY,
        thread_id TEXT NOT NULL,
        ticker TEXT NOT NULL,
        verdict TEXT NOT NULL,
        confidence INTEGER NOT NULL,
        payload JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_reports_created_at ON reports (created_at DESC)",
)


# --- API Request / Response Models ---


class StartResearchRequest(BaseModel):
    """Payload to initiate a Single-Ticker equity research run."""

    ticker: str
    custom_question: str | None = None
    auto_approve: bool = False


class ReportSummary(BaseModel):
    """Compact saved report metadata for the history sidebar."""

    id: str
    thread_id: str
    ticker: str
    verdict: str
    confidence: int
    created_at: datetime


class SavedReport(BaseModel):
    """Complete saved report bundle needed to render the full React dashboard."""

    id: str
    thread_id: str
    ticker: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    plan: ResearchPlan | None = None
    final_report: FinalReport
    fundamentals_data: FundamentalsData | None = None
    debate_arguments: dict[DebateSide, DebateArgument] = Field(default_factory=dict)
    evidence_store: dict[str, EvidenceItem] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Dependency health report for Postgres, Redis, and TensorZero."""

    status: Literal["ok", "degraded"]
    postgres: bool
    redis: bool
    tensorzero: bool


# --- Minimal PostgreSQL Report Persistence (plain psycopg, no ORM/Alembic) ---


class PostgresReportStore:
    """Thin async PostgreSQL store for completed SavedReport bundles."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def setup(self) -> None:
        async with self._pool.connection() as conn:
            for stmt in _REPORTS_DDL_STATEMENTS:
                await conn.execute(stmt)

    async def save(self, report: SavedReport) -> None:
        payload = report.model_dump(mode="json")
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO reports (id, thread_id, ticker, verdict, confidence, payload, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (
                    report.id,
                    report.thread_id,
                    report.ticker,
                    report.final_report.verdict,
                    report.final_report.confidence,
                    Jsonb(payload),
                    report.created_at,
                ),
            )

    async def list_reports(self, limit: int = 50) -> list[ReportSummary]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT id, thread_id, ticker, verdict, confidence, created_at
                FROM reports
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = await cur.fetchall()
        return [ReportSummary.model_validate(row) for row in rows]

    async def get_report(self, report_id: str) -> SavedReport | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT payload FROM reports WHERE id = %s",
                (report_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return SavedReport.model_validate(row["payload"])

    async def ping(self) -> bool:
        try:
            async with self._pool.connection() as conn:
                await conn.execute("SELECT 1")
            return True
        except Exception as exc:
            logger.warning("Postgres health check failed: %s", exc)
            return False


# --- SSE Helpers ---


def _format_sse(event: str, data: dict[str, Any]) -> str:
    """Format a single Server-Sent Events frame."""
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _summarize_node_update(node_name: str, update: Any) -> dict[str, Any]:
    """Extract compact, UI-friendly progress metadata from a LangGraph node update."""
    if not isinstance(update, dict):
        return {}

    if node_name == "planner" and update.get("plan") is not None:
        plan = update["plan"]
        return {"peers": list(plan.peers), "focus_areas": list(plan.focus_areas)}

    if node_name == "plan_approval":
        return {"cancelled": bool(update.get("cancelled", False))}

    if node_name in ("fundamentals", "news", "web_research"):
        return {
            "evidence_count": len(update.get("evidence_store") or {}),
            "degraded_count": len(update.get("degraded_sources") or []),
        }

    if node_name in ("bull", "bear"):
        arg = (update.get("debate_arguments") or {}).get(node_name)
        return {"claims_count": len(arg.claims) if arg else 0}

    if node_name == "fact_checker" and update.get("verification_report") is not None:
        report = update["verification_report"]
        return {
            "passed": report.passed,
            "retry_count": update.get("retry_count"),
            "failing_sides": list(report.failing_sides),
            "verification_rate": report.verification_rate,
            "issues_count": len(report.issues),
            "warnings_count": len(update.get("warnings") or []),
        }

    if node_name == "synthesizer" and update.get("final_report") is not None:
        final = update["final_report"]
        return {"verdict": final.verdict, "confidence": final.confidence}

    return {}


async def _stream_graph_run(
    *,
    graph: Any,
    report_store: Any,
    graph_input: Any,
    thread_id: str,
    emit_started_ticker: str | None = None,
) -> AsyncGenerator[str]:
    """Stream LangGraph `updates` as SSE events and persist completed FinalReports."""
    config = {"configurable": {"thread_id": thread_id}}

    if emit_started_ticker is not None:
        logger.info("[%s] Starting research for %s", thread_id, emit_started_ticker)
        yield _format_sse("run_started", {"thread_id": thread_id, "ticker": emit_started_ticker})
    else:
        logger.info("[%s] Resuming research after HITL approval", thread_id)

    interrupted = False
    try:
        async for chunk in graph.astream(
            graph_input,
            config=config,
            stream_mode="updates",
            version="v2",
        ):
            data = chunk.get("data") if isinstance(chunk, dict) else None
            if not isinstance(data, dict):
                continue

            for node_name, node_update in data.items():
                if node_name == "__interrupt__":
                    interrupted = True
                    first = node_update[0] if isinstance(node_update, (list, tuple)) and node_update else node_update
                    payload = getattr(first, "value", first)
                    logger.info("[%s] Paused at HITL interrupt", thread_id)
                    yield _format_sse(
                        "hitl_interrupt",
                        {"thread_id": thread_id, "payload": payload},
                    )
                    continue

                summary = _summarize_node_update(node_name, node_update)
                logger.info("[%s] Completed node '%s' -> %s", thread_id, node_name, summary)
                yield _format_sse(
                    "node_completed",
                    {
                        "thread_id": thread_id,
                        "node": node_name,
                        "summary": summary,
                    },
                )

        if interrupted:
            return

        snapshot = await graph.aget_state(config)
        values = snapshot.values if snapshot else {}

        if values.get("cancelled"):
            logger.info("[%s] Research cancelled by user", thread_id)
            yield _format_sse(
                "cancelled",
                {"thread_id": thread_id, "message": "Research cancelled by user."},
            )
            return

        final_report = values.get("final_report")
        if final_report is None:
            yield _format_sse(
                "error",
                {"thread_id": thread_id, "message": "Graph finished without a FinalReport."},
            )
            return

        saved = SavedReport(
            id=uuid4().hex,
            thread_id=thread_id,
            ticker=final_report.ticker,
            plan=values.get("plan"),
            final_report=final_report,
            fundamentals_data=values.get("fundamentals_data"),
            debate_arguments=values.get("debate_arguments") or {},
            evidence_store=values.get("evidence_store") or {},
        )
        await report_store.save(saved)
        logger.info(
            "[%s] Saved report %s for %s (verdict=%s, confidence=%s)",
            thread_id,
            saved.id,
            saved.ticker,
            saved.final_report.verdict,
            saved.final_report.confidence,
        )
        yield _format_sse(
            "report_ready",
            {
                "thread_id": thread_id,
                "report_id": saved.id,
                "report": saved.model_dump(mode="json"),
            },
        )
    except Exception as exc:
        logger.exception("SSE stream failed for thread_id=%s", thread_id)
        yield _format_sse("error", {"thread_id": thread_id, "message": str(exc)})


# --- FastAPI App Factory ---


def create_app(
    *,
    graph: Any | None = None,
    report_store: Any | None = None,
    cache: RedisCache | None = None,
    tensorzero_health_check: Callable[[], Awaitable[bool]] | None = None,
) -> FastAPI:
    """Create the FastAPI application.

    Optional overrides allow fast offline integration testing without Docker;
    leaving them unset initializes Postgres (`AsyncPostgresSaver` + `reports`),
    RedisCache, and the full LangGraph workflow automatically in lifespan.
    """

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncGenerator[None]:
        pool: AsyncConnectionPool | None = None
        owned_cache: RedisCache | None = None

        active_cache = cache
        active_store = report_store
        active_graph = graph

        if active_cache is None and (active_graph is None or active_store is None):
            owned_cache = RedisCache()
            active_cache = owned_cache

        if active_graph is None or active_store is None:
            pool = AsyncConnectionPool(
                conninfo=get_settings().psycopg_database_url,
                open=False,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            )
            await pool.open()

            if active_store is None:
                pg_store = PostgresReportStore(pool)
                await pg_store.setup()
                active_store = pg_store

            if active_graph is None:
                checkpointer = AsyncPostgresSaver(pool, serde=build_checkpoint_serde())
                await checkpointer.setup()
                active_graph = build_research_graph(
                    checkpointer=checkpointer,
                    finnhub=FinnhubClient(cache=active_cache),
                    yfinance=YFinanceClient(cache=active_cache),
                    tavily=TavilyClient(cache=active_cache),
                )

        fastapi_app.state.graph = active_graph
        fastapi_app.state.report_store = active_store
        fastapi_app.state.cache = active_cache
        fastapi_app.state.tz_health = tensorzero_health_check or check_tensorzero_health

        try:
            yield
        finally:
            if owned_cache is not None:
                await owned_cache.aclose()
            if pool is not None:
                await pool.close()

    fastapi_app = FastAPI(
        title="Capital Compass v2 API",
        version="2.0.0",
        lifespan=lifespan,
    )
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @fastapi_app.post("/api/research/start")
    async def start_research(body: StartResearchRequest, request: Request) -> StreamingResponse:
        try:
            ticker = validate_ticker(body.ticker)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        thread_id = f"run_{uuid4().hex}"
        initial_state = {
            "ticker": ticker,
            "custom_question": body.custom_question,
            "auto_approve": body.auto_approve,
        }
        return StreamingResponse(
            _stream_graph_run(
                graph=request.app.state.graph,
                report_store=request.app.state.report_store,
                graph_input=initial_state,
                thread_id=thread_id,
                emit_started_ticker=ticker,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @fastapi_app.post("/api/research/{thread_id}/resume")
    async def resume_research(
        thread_id: str,
        decision: HITLPlanDecision,
        request: Request,
    ) -> StreamingResponse:
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await request.app.state.graph.aget_state(config)
        if not snapshot or not snapshot.values:
            raise HTTPException(status_code=404, detail=f"Research thread '{thread_id}' not found.")
        if not snapshot.interrupts:
            raise HTTPException(
                status_code=409,
                detail=f"Research thread '{thread_id}' is not paused for HITL approval.",
            )

        return StreamingResponse(
            _stream_graph_run(
                graph=request.app.state.graph,
                report_store=request.app.state.report_store,
                graph_input=Command(resume=decision.model_dump()),
                thread_id=thread_id,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @fastapi_app.get("/api/reports", response_model=list[ReportSummary])
    async def list_reports(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[ReportSummary]:
        return await request.app.state.report_store.list_reports(limit=limit)

    @fastapi_app.get("/api/reports/{report_id}", response_model=SavedReport)
    async def get_report(report_id: str, request: Request) -> SavedReport:
        report = await request.app.state.report_store.get_report(report_id)
        if report is None:
            raise HTTPException(status_code=404, detail=f"Report '{report_id}' not found.")
        return report

    @fastapi_app.get("/api/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        pg_ok = await request.app.state.report_store.ping()
        redis_ok = await request.app.state.cache.ping() if request.app.state.cache else False
        tz_ok = await request.app.state.tz_health()
        overall: Literal["ok", "degraded"] = "ok" if (pg_ok and redis_ok and tz_ok) else "degraded"
        return HealthResponse(status=overall, postgres=pg_ok, redis=redis_ok, tensorzero=tz_ok)

    return fastapi_app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    config = uvicorn.Config("capital_compass.api:app", host="0.0.0.0", port=8000, reload=False)
    server = uvicorn.Server(config)
    # psycopg async requires SelectorEventLoop on Windows; loop_factory avoids deprecated policies.
    if sys.platform == "win32":
        asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
    else:
        server.run()
