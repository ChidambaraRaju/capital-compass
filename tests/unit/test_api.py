"""FastAPI integration tests for SSE streaming, HITL /resume, report history, and /health."""

from datetime import UTC, datetime
import json
from typing import Any

import httpx
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver

from capital_compass.api import ReportSummary, SavedReport, create_app
from capital_compass.data.tavily_client import TavilyClient
from capital_compass.graph.builder import build_research_graph
from capital_compass.graph.nodes.planner import PlannerFocusOutput
from capital_compass.graph.nodes.synthesizer import SynthesizerOutput
from capital_compass.graph.verifier import Layer2JudgeOutput
from capital_compass.schemas import (
    Claim,
    DebateArgument,
    FundamentalsData,
    FundamentalsMetrics,
    NewsArticle,
    PricePoint,
    ResearchBrief,
    SourceStatus,
)


class InMemoryReportStore:
    """Test double matching PostgresReportStore's async interface."""

    def __init__(self, healthy: bool = True) -> None:
        self._reports: dict[str, SavedReport] = {}
        self._healthy = healthy

    async def save(self, report: SavedReport) -> None:
        self._reports[report.id] = report

    async def list_reports(self, limit: int = 50) -> list[ReportSummary]:
        items = sorted(self._reports.values(), key=lambda r: r.created_at, reverse=True)[:limit]
        return [
            ReportSummary(
                id=r.id,
                thread_id=r.thread_id,
                ticker=r.ticker,
                verdict=r.final_report.verdict,
                confidence=r.final_report.confidence,
                created_at=r.created_at,
            )
            for r in items
        ]

    async def get_report(self, report_id: str) -> SavedReport | None:
        return self._reports.get(report_id)

    async def ping(self) -> bool:
        return self._healthy


class FakeCache:
    def __init__(self, healthy: bool = True) -> None:
        self._healthy = healthy

    async def ping(self) -> bool:
        return self._healthy


class SequencedStructuredLLM:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[Any] = []

    def with_structured_output(self, schema: type) -> "SequencedStructuredLLM":
        return self

    async def ainvoke(self, messages: Any) -> Any:
        self.calls.append(messages)
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


class FakeToolCallingChatModel(GenericFakeChatModel):
    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeToolCallingChatModel":
        return self


class FakeFinnhubClient:
    async def get_peers(self, ticker: str, *, max_peers: int = 5) -> tuple[list[str], SourceStatus]:
        return ["AMD", "INTC"][:max_peers], SourceStatus(source="finnhub_peers", ticker=ticker, status="ok")

    async def get_news(self, ticker: str) -> tuple[list[NewsArticle], SourceStatus]:
        return [
            NewsArticle(
                ticker=ticker,
                headline="NVIDIA expands AI data center partnerships",
                summary="Hyperscaler demand remains strong.",
                source="Reuters",
                url="https://example.com/news/1",
                published_at=datetime(2026, 12, 20, tzinfo=UTC),
            )
        ], SourceStatus(source="finnhub_news", ticker=ticker, status="ok")


class FakeYFinanceClient:
    async def get_fundamentals(
        self, ticker: str, peer_tickers: list[str] | None = None
    ) -> tuple[FundamentalsData, SourceStatus]:
        return FundamentalsData(
            ticker=ticker,
            metrics=FundamentalsMetrics(
                ticker=ticker,
                company_name="NVIDIA",
                current_price=140.0,
                pe_ratio=45.2,
                gross_margin=0.73,
            ),
            peers=[FundamentalsMetrics(ticker="AMD", pe_ratio=38.0)],
            peer_medians={"pe_ratio": 38.0},
            price_history_1y=[
                PricePoint(date="2025-12-26", open=100, high=101, low=99, close=100.0, volume=1000),
                PricePoint(date="2026-12-26", open=139, high=141, low=138, close=140.0, volume=1000),
            ],
        ), SourceStatus(source="yfinance", ticker=ticker, status="ok")


class FakeTavilyTool:
    async def ainvoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "results": [
                {
                    "title": "Wall Street Consensus",
                    "url": "https://example.com/consensus",
                    "content": "Analysts maintain Strong Buy consensus on NVDA.",
                }
            ]
        }


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_line = line.removeprefix("data:").strip()
        events.append((event_name, json.loads(data_line)))
    return events


def _build_test_graph():
    web_messages: list[BaseMessage] = [
        AIMessage(
            content="",
            tool_calls=[{"name": "web_search", "args": {"query": "NVDA analyst consensus"}, "id": "c1"}],
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "ResearchBrief",
                    "args": {
                        "ticker": "NVDA",
                        "area": "web",
                        "summary": "Wall Street consensus is Strong Buy.",
                        "evidence_ids": ["WEB-NVDA-01"],
                    },
                    "id": "c2",
                }
            ],
        ),
    ]
    return build_research_graph(
        checkpointer=InMemorySaver(),
        finnhub=FakeFinnhubClient(),  # type: ignore[arg-type]
        yfinance=FakeYFinanceClient(),  # type: ignore[arg-type]
        tavily=TavilyClient(search_tool=FakeTavilyTool()),
        planner_llm=SequencedStructuredLLM(
            [PlannerFocusOutput(focus_areas=["Valuation vs peers", "Gross margins"])]
        ),
        research_llm=SequencedStructuredLLM(
            [
                ResearchBrief(
                    ticker="NVDA",
                    area="fundamentals",
                    summary="73% gross margin, 45.2x trailing P/E.",
                    evidence_ids=["FIN-NVDA-GROSS-MARGIN", "FIN-NVDA-PE"],
                ),
                ResearchBrief(
                    ticker="NVDA",
                    area="news",
                    summary="Strong AI partnership momentum.",
                    evidence_ids=["NEWS-NVDA-01"],
                    sentiment_score=0.7,
                ),
            ]
        ),
        web_research_llm=FakeToolCallingChatModel(messages=iter(web_messages)),
        bull_llm=SequencedStructuredLLM(
            [
                DebateArgument(
                    side="bull",
                    ticker="NVDA",
                    thesis="Industry-leading margins.",
                    claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
                )
            ]
        ),
        bear_llm=SequencedStructuredLLM(
            [
                # Attempt 0 fails Layer 1 -> triggers 1 targeted retry on bear
                DebateArgument(
                    side="bear",
                    ticker="NVDA",
                    thesis="Expensive multiple.",
                    claims=[Claim(statement="Stretched multiple.", evidence_ids=["FIN-NVDA-MISSING"])],
                ),
                DebateArgument(
                    side="bear",
                    ticker="NVDA",
                    thesis="Expensive multiple.",
                    claims=[Claim(statement="Trailing P/E is 45.2x.", evidence_ids=["FIN-NVDA-PE"])],
                ),
            ]
        ),
        fact_checker_llm=SequencedStructuredLLM([Layer2JudgeOutput(issues=[])]),
        synthesizer_llm=SequencedStructuredLLM(
            [
                SynthesizerOutput(
                    verdict="Invest",
                    confidence=82,
                    time_horizon="12-18 months",
                    executive_summary="High margins outweigh valuation risk.",
                    key_drivers=["73% gross margin"],
                    bull_summary="Strong AI margins.",
                    bear_summary="45.2x trailing P/E.",
                    key_risks=["Multiple compression"],
                    evidence_ids=["FIN-NVDA-GROSS-MARGIN", "FIN-NVDA-PE", "WEB-NVDA-01"],
                )
            ]
        ),
    )


async def test_api_start_hitl_resume_sse_and_report_history() -> None:
    store = InMemoryReportStore()

    async def healthy_tz() -> bool:
        return True

    app = create_app(
        graph=_build_test_graph(),
        report_store=store,
        cache=FakeCache(),  # type: ignore[arg-type]
        tensorzero_health_check=healthy_tz,
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            # 1. Start research -> pauses at HITL Plan Approval
            start_resp = await client.post(
                "/api/research/start",
                json={"ticker": "nvda", "auto_approve": False},
            )
            assert start_resp.status_code == 200
            assert "text/event-stream" in start_resp.headers["content-type"]

            start_events = _parse_sse(start_resp.text)
            event_names = [name for name, _ in start_events]
            assert event_names == ["run_started", "node_completed", "hitl_interrupt"]

            thread_id = start_events[0][1]["thread_id"]
            assert start_events[1][1]["node"] == "planner"
            assert start_events[2][1]["payload"]["type"] == "hitl_plan_approval"
            assert start_events[2][1]["payload"]["plan"]["peers"] == ["AMD", "INTC"]

            # 2. Resume with edited peers -> streams Stages 2-5 including Fact-Checker retry
            resume_resp = await client.post(
                f"/api/research/{thread_id}/resume",
                json={"action": "edit", "peers": ["AMD", "TSM"], "custom_question": "Export risk?"},
            )
            assert resume_resp.status_code == 200
            resume_events = _parse_sse(resume_resp.text)

            completed_nodes = [
                data["node"] for name, data in resume_events if name == "node_completed"
            ]
            assert "fundamentals" in completed_nodes
            assert "news" in completed_nodes
            assert "web_research" in completed_nodes
            assert completed_nodes.count("fact_checker") == 2  # initial fail + pass after retry
            assert "synthesizer" in completed_nodes

            fc_summaries = [
                data["summary"]
                for name, data in resume_events
                if name == "node_completed" and data["node"] == "fact_checker"
            ]
            assert fc_summaries[0]["passed"] is False
            assert fc_summaries[0]["failing_sides"] == ["bear"]
            assert fc_summaries[1]["passed"] is True

            assert resume_events[-1][0] == "report_ready"
            report_id = resume_events[-1][1]["report_id"]
            assert resume_events[-1][1]["report"]["final_report"]["verdict"] == "Invest"

            # 3. Saved report is listed and fetchable with full chart/debate/evidence data
            list_resp = await client.get("/api/reports")
            assert list_resp.status_code == 200
            summaries = list_resp.json()
            assert len(summaries) == 1
            assert summaries[0]["id"] == report_id
            assert summaries[0]["ticker"] == "NVDA"

            detail_resp = await client.get(f"/api/reports/{report_id}")
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert detail["final_report"]["verdict"] == "Invest"
            assert detail["plan"]["peers"] == ["AMD", "TSM"]
            assert "FIN-NVDA-PE" in detail["evidence_store"]
            assert len(detail["fundamentals_data"]["price_history_1y"]) == 2
            assert set(detail["debate_arguments"].keys()) == {"bull", "bear"}

            # 4. Resuming a completed thread returns 409 Conflict
            dup_resp = await client.post(
                f"/api/research/{thread_id}/resume",
                json={"action": "approve"},
            )
            assert dup_resp.status_code == 409


async def test_api_hitl_cancel_and_error_responses() -> None:
    store = InMemoryReportStore()

    async def healthy_tz() -> bool:
        return True

    app = create_app(
        graph=_build_test_graph(),
        report_store=store,
        cache=FakeCache(),  # type: ignore[arg-type]
        tensorzero_health_check=healthy_tz,
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            # Invalid ticker rejected before SSE stream starts
            bad_ticker = await client.post("/api/research/start", json={"ticker": "NV DA!"})
            assert bad_ticker.status_code == 422

            # Unknown thread & report return 404
            assert (
                await client.post("/api/research/missing/resume", json={"action": "approve"})
            ).status_code == 404
            assert (await client.get("/api/reports/does-not-exist")).status_code == 404

            # Cancel flow emits `cancelled` and does not save a report
            start_resp = await client.post("/api/research/start", json={"ticker": "NVDA"})
            thread_id = _parse_sse(start_resp.text)[0][1]["thread_id"]

            cancel_resp = await client.post(
                f"/api/research/{thread_id}/resume",
                json={"action": "cancel"},
            )
            assert cancel_resp.status_code == 200
            cancel_events = _parse_sse(cancel_resp.text)
            assert cancel_events[-1][0] == "cancelled"
            assert (await client.get("/api/reports")).json() == []


async def test_api_health_ok_and_degraded() -> None:
    async def tz_up() -> bool:
        return True

    async def tz_down() -> bool:
        return False

    healthy_app = create_app(
        graph=_build_test_graph(),
        report_store=InMemoryReportStore(healthy=True),
        cache=FakeCache(healthy=True),  # type: ignore[arg-type]
        tensorzero_health_check=tz_up,
    )
    async with healthy_app.router.lifespan_context(healthy_app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=healthy_app),
            base_url="http://testserver",
        ) as client:
            resp = await client.get("/api/health")
            assert resp.status_code == 200
            assert resp.json() == {
                "status": "ok",
                "postgres": True,
                "redis": True,
                "tensorzero": True,
            }

    degraded_app = create_app(
        graph=_build_test_graph(),
        report_store=InMemoryReportStore(healthy=True),
        cache=FakeCache(healthy=True),  # type: ignore[arg-type]
        tensorzero_health_check=tz_down,
    )
    async with degraded_app.router.lifespan_context(degraded_app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=degraded_app),
            base_url="http://testserver",
        ) as client:
            resp = await client.get("/api/health")
            assert resp.status_code == 200
            assert resp.json() == {
                "status": "degraded",
                "postgres": True,
                "redis": True,
                "tensorzero": False,
            }
