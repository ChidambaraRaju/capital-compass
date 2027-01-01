"""Full LangGraph StateGraph wiring and PostgreSQL checkpointer helper (Stages 1-5)."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from capital_compass.config import get_settings
from capital_compass.data.finnhub_client import FinnhubClient
from capital_compass.data.tavily_client import TavilyClient
from capital_compass.data.yfinance_client import YFinanceClient
from capital_compass.graph.nodes.debate import bear_node, bull_node
from capital_compass.graph.nodes.fact_checker import (
    MAX_VERIFICATION_RETRIES,
    fact_checker_node,
)
from capital_compass.graph.nodes.planner import plan_approval_node, planner_node
from capital_compass.graph.nodes.research import (
    fundamentals_node,
    news_node,
    web_research_node,
)
from capital_compass.graph.nodes.synthesizer import synthesizer_node
from capital_compass.graph.state import ResearchState

_STAGE2_NODES: list[str] = ["fundamentals", "news", "web_research"]

_ALLOWED_CHECKPOINT_MODELS: tuple[tuple[str, str], ...] = (
    ("capital_compass.schemas", "EvidenceItem"),
    ("capital_compass.schemas", "SourceStatus"),
    ("capital_compass.schemas", "ResearchPlan"),
    ("capital_compass.schemas", "HITLPlanDecision"),
    ("capital_compass.schemas", "PricePoint"),
    ("capital_compass.schemas", "FundamentalsMetrics"),
    ("capital_compass.schemas", "FundamentalsData"),
    ("capital_compass.schemas", "NewsArticle"),
    ("capital_compass.schemas", "WebSearchResult"),
    ("capital_compass.schemas", "ResearchBrief"),
    ("capital_compass.schemas", "Claim"),
    ("capital_compass.schemas", "DebateArgument"),
    ("capital_compass.schemas", "VerificationIssue"),
    ("capital_compass.schemas", "VerificationReport"),
    ("capital_compass.schemas", "FinalReport"),
)


def build_checkpoint_serde() -> JsonPlusSerializer:
    """Return a LangGraph serializer explicitly allowlisting our Pydantic state models."""
    return JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED_CHECKPOINT_MODELS)


def route_after_plan_approval(state: ResearchState) -> str | list[str]:
    """Route to END if cancelled during HITL approval, else fan out to Stage 2."""
    if state.get("cancelled", False):
        return END
    return list(_STAGE2_NODES)


def build_research_graph(
    *,
    checkpointer: BaseCheckpointSaver | None = None,
    finnhub: FinnhubClient | None = None,
    yfinance: YFinanceClient | None = None,
    tavily: TavilyClient | None = None,
    planner_llm: Any | None = None,
    research_llm: Any | None = None,
    web_research_llm: Any | None = None,
    bull_llm: Any | None = None,
    bear_llm: Any | None = None,
    fact_checker_llm: Any | None = None,
    synthesizer_llm: Any | None = None,
    max_verification_retries: int = MAX_VERIFICATION_RETRIES,
) -> CompiledStateGraph:
    """Build and compile the full 5-stage Single-Ticker equity research StateGraph.

    Optional clients and LLMs can be injected via `functools.partial` for unit/integration
    testing; omitting them uses the default clients and TensorZero-backed LLMs.
    """
    builder = StateGraph(ResearchState)

    # Stage 1: Planner + HITL Plan Approval
    builder.add_node("planner", partial(planner_node, finnhub=finnhub, llm=planner_llm))
    builder.add_node("plan_approval", plan_approval_node)

    # Stage 2: Parallel Research Specialists
    builder.add_node(
        "fundamentals",
        partial(fundamentals_node, yfinance=yfinance, llm=research_llm),
    )
    builder.add_node(
        "news",
        partial(news_node, finnhub=finnhub, llm=research_llm),
    )
    builder.add_node(
        "web_research",
        partial(web_research_node, tavily=tavily, llm=web_research_llm or research_llm),
    )

    # Stage 3: Parallel Adversarial Debate
    builder.add_node("bull", partial(bull_node, llm=bull_llm))
    builder.add_node("bear", partial(bear_node, llm=bear_llm))

    # Stage 4: Two-Layer Fact-Checker (routes via Command to failing side(s) or synthesizer)
    builder.add_node(
        "fact_checker",
        partial(
            fact_checker_node,
            llm=fact_checker_llm,
            max_retries=max_verification_retries,
        ),
        destinations=("bull", "bear", "synthesizer"),
    )

    # Stage 5: Senior Advisor Synthesizer
    builder.add_node("synthesizer", partial(synthesizer_node, llm=synthesizer_llm))

    # Edges: Stage 1 -> Stage 2 parallel fan-out (or END if cancelled)
    builder.add_edge(START, "planner")
    builder.add_edge("planner", "plan_approval")
    builder.add_conditional_edges(
        "plan_approval",
        route_after_plan_approval,
        [*_STAGE2_NODES, END],
    )

    # Fan-in: wait for all 3 Stage 2 specialists before starting Stage 3 Bull & Bear in parallel.
    builder.add_edge(_STAGE2_NODES, "bull")
    builder.add_edge(_STAGE2_NODES, "bear")

    # Separate edges into fact_checker (NOT a list join) so single-side targeted retries
    # still trigger fact_checker without waiting for the side that did not re-run.
    builder.add_edge("bull", "fact_checker")
    builder.add_edge("bear", "fact_checker")

    # Stage 4 routes dynamically via Command[Literal["bull", "bear", "synthesizer"]].
    builder.add_edge("synthesizer", END)

    return builder.compile(checkpointer=checkpointer)


@asynccontextmanager
async def postgres_checkpointer(
    database_url: str | None = None,
) -> AsyncGenerator[AsyncPostgresSaver]:
    """Open a pooled AsyncPostgresSaver and initialize LangGraph checkpoint tables."""
    url = database_url or get_settings().psycopg_database_url
    async with AsyncConnectionPool(
        conninfo=url,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    ) as pool:
        checkpointer = AsyncPostgresSaver(pool, serde=build_checkpoint_serde())
        await checkpointer.setup()
        yield checkpointer
