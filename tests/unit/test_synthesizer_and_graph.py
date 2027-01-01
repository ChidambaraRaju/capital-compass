"""Unit and end-to-end mocked graph tests for Stage 5 Synthesizer and full StateGraph."""

from datetime import UTC, datetime
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from capital_compass.data.tavily_client import TavilyClient
from capital_compass.graph.builder import build_research_graph
from capital_compass.graph.nodes.planner import PlannerFocusOutput
from capital_compass.graph.nodes.synthesizer import SynthesizerOutput, synthesizer_node
from capital_compass.graph.verifier import Layer2ClaimIssue, Layer2JudgeOutput
from capital_compass.schemas import (
    Claim,
    DebateArgument,
    EvidenceItem,
    FinalReport,
    FundamentalsData,
    FundamentalsMetrics,
    NewsArticle,
    PricePoint,
    ResearchBrief,
    ResearchPlan,
    SourceStatus,
    VerificationReport,
)


class SequencedStructuredLLM:
    """Stub LLM supporting `.with_structured_output()` with a sequence of responses."""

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
    """Minimal chat model stub compatible with LangChain `create_agent` + `ToolStrategy`."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeToolCallingChatModel":
        return self


class FakeFinnhubClient:
    def __init__(self, peers: list[str], articles: list[NewsArticle]) -> None:
        self._peers = peers
        self._articles = articles
        self.peer_calls: list[str] = []
        self.news_calls: list[str] = []

    async def get_peers(self, ticker: str, *, max_peers: int = 5) -> tuple[list[str], SourceStatus]:
        self.peer_calls.append(ticker)
        return self._peers[:max_peers], SourceStatus(source="finnhub_peers", ticker=ticker, status="ok")

    async def get_news(self, ticker: str) -> tuple[list[NewsArticle], SourceStatus]:
        self.news_calls.append(ticker)
        return self._articles, SourceStatus(source="finnhub_news", ticker=ticker, status="ok")


class FakeYFinanceClient:
    def __init__(self, data: FundamentalsData) -> None:
        self._data = data
        self.calls: list[tuple[str, list[str]]] = []

    async def get_fundamentals(
        self, ticker: str, peer_tickers: list[str] | None = None
    ) -> tuple[FundamentalsData, SourceStatus]:
        self.calls.append((ticker, list(peer_tickers or [])))
        return self._data, SourceStatus(source="yfinance", ticker=ticker, status="ok")


class FakeTavilyTool:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def ainvoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        query = payload["query"]
        self.queries.append(query)
        return {
            "results": [
                {
                    "title": "Wall Street Consensus",
                    "url": "https://example.com/consensus",
                    "content": "Analysts maintain Strong Buy consensus on NVDA.",
                }
            ]
        }


def _sample_fundamentals() -> FundamentalsData:
    return FundamentalsData(
        ticker="NVDA",
        metrics=FundamentalsMetrics(
            ticker="NVDA",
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
    )


def _sample_news() -> list[NewsArticle]:
    return [
        NewsArticle(
            ticker="NVDA",
            headline="NVIDIA expands AI data center partnerships",
            summary="Hyperscaler demand remains strong.",
            source="Reuters",
            url="https://example.com/news/1",
            published_at=datetime(2026, 12, 20, tzinfo=UTC),
        )
    ]


def _make_web_agent_llm() -> FakeToolCallingChatModel:
    messages: list[BaseMessage] = [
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
                        "key_points": ["Strong Buy analyst consensus"],
                        "risks": ["Export restrictions"],
                        "evidence_ids": ["WEB-NVDA-01"],
                    },
                    "id": "c2",
                }
            ],
        ),
    ]
    return FakeToolCallingChatModel(messages=iter(messages))


async def test_synthesizer_node_builds_final_report_and_filters_invalid_ids() -> None:
    synth_llm = SequencedStructuredLLM(
        [
            SynthesizerOutput(
                verdict="Invest",
                confidence=84,
                time_horizon="12-18 months",
                executive_summary="Durable AI leadership outweighs valuation risk.",
                key_drivers=["73% gross margin"],
                bull_summary="Strong margins and ecosystem lock-in.",
                bear_summary="Elevated 45.2x trailing P/E.",
                key_risks=["Multiple compression"],
                evidence_ids=["FIN-NVDA-GROSS-MARGIN", "FIN-NVDA-FAKE", "FIN-NVDA-GROSS-MARGIN"],
            )
        ]
    )
    verification = VerificationReport(
        passed=True, total_claims=2, verified_claims=2, verification_rate=1.0
    )
    degraded = [SourceStatus(source="tavily", ticker="NVDA", status="degraded", error_message="timeout")]

    out = await synthesizer_node(
        {
            "plan": ResearchPlan(ticker="NVDA", peers=["AMD"]),
            "evidence_store": {
                "FIN-NVDA-GROSS-MARGIN": EvidenceItem(
                    id="FIN-NVDA-GROSS-MARGIN",
                    source_type="fundamentals",
                    ticker="NVDA",
                    title="NVDA Gross Margin",
                    content="NVDA Gross Margin: 73.00%",
                )
            },
            "verification_report": verification,
            "degraded_sources": degraded,
            "warnings": ["Web search degraded."],
        },
        llm=synth_llm,
    )

    report = out["final_report"]
    assert isinstance(report, FinalReport)
    assert report.ticker == "NVDA"
    assert report.verdict == "Invest"
    assert report.confidence == 84
    assert report.evidence_ids == ["FIN-NVDA-GROSS-MARGIN"]
    assert report.degraded_sources == degraded
    assert report.warnings == ["Web search degraded."]
    assert report.verification_summary == verification


async def test_synthesizer_node_returns_hold_fallback_when_evidence_is_empty() -> None:
    synth_llm = SequencedStructuredLLM([])
    out = await synthesizer_node(
        {"plan": ResearchPlan(ticker="NVDA"), "evidence_store": {}},
        llm=synth_llm,
    )
    report = out["final_report"]
    assert report.verdict == "Hold"
    assert report.confidence == 0
    assert len(report.warnings) == 1
    assert synth_llm.calls == []


async def test_full_graph_hitl_edit_resume_targeted_retry_and_final_report() -> None:
    finnhub = FakeFinnhubClient(peers=["AMD", "INTC"], articles=_sample_news())
    yfinance = FakeYFinanceClient(_sample_fundamentals())
    tavily_tool = FakeTavilyTool()
    tavily = TavilyClient(search_tool=tavily_tool)

    planner_llm = SequencedStructuredLLM(
        [PlannerFocusOutput(focus_areas=["Valuation vs peers", "Gross margins", "AI catalysts"])]
    )
    research_llm = SequencedStructuredLLM(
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
                summary="Positive AI partnership momentum.",
                evidence_ids=["NEWS-NVDA-01"],
                sentiment_score=0.7,
            ),
        ]
    )
    bull_llm = SequencedStructuredLLM(
        [
            DebateArgument(
                side="bull",
                ticker="NVDA",
                thesis="Industry-leading margins and analyst support.",
                claims=[
                    Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"]),
                    Claim(statement="Analysts rate Strong Buy.", evidence_ids=["WEB-NVDA-01"]),
                ],
            )
        ]
    )
    bear_llm = SequencedStructuredLLM(
        [
            # Attempt 0: cites nonexistent ID -> caught by Layer 1 -> only bear retries
            DebateArgument(
                side="bear",
                ticker="NVDA",
                thesis="Expensive multiple.",
                claims=[Claim(statement="P/E is stretched.", evidence_ids=["FIN-NVDA-DOES-NOT-EXIST"])],
            ),
            # Retry #1: fixes citation -> passes Layer 1 + Layer 2
            DebateArgument(
                side="bear",
                ticker="NVDA",
                thesis="Expensive multiple.",
                claims=[Claim(statement="Trailing P/E is 45.2x.", evidence_ids=["FIN-NVDA-PE"])],
            ),
        ]
    )
    judge_llm = SequencedStructuredLLM(
        [
            Layer2JudgeOutput(issues=[]),  # attempt 0: bull valid, bear caught by Layer 1
            Layer2JudgeOutput(issues=[]),  # retry #1: both valid
        ]
    )
    synth_llm = SequencedStructuredLLM(
        [
            SynthesizerOutput(
                verdict="Invest",
                confidence=80,
                time_horizon="12-18 months",
                executive_summary="Strong margins and consensus outweigh valuation risk.",
                key_drivers=["73% gross margin", "Strong Buy consensus"],
                bull_summary="High margins and AI demand.",
                bear_summary="45.2x trailing P/E multiple.",
                key_risks=["Valuation multiple compression"],
                evidence_ids=["FIN-NVDA-GROSS-MARGIN", "FIN-NVDA-PE", "NEWS-NVDA-01", "WEB-NVDA-01"],
            )
        ]
    )

    graph = build_research_graph(
        checkpointer=InMemorySaver(),
        finnhub=finnhub,  # type: ignore[arg-type]
        yfinance=yfinance,  # type: ignore[arg-type]
        tavily=tavily,
        planner_llm=planner_llm,
        research_llm=research_llm,
        web_research_llm=_make_web_agent_llm(),
        bull_llm=bull_llm,
        bear_llm=bear_llm,
        fact_checker_llm=judge_llm,
        synthesizer_llm=synth_llm,
    )
    config = {"configurable": {"thread_id": "e2e-hitl-retry"}}

    # 1. Start run -> pauses at HITL Plan Approval
    paused = await graph.ainvoke({"ticker": "nvda", "auto_approve": False}, config=config)
    assert "__interrupt__" in paused
    assert paused["__interrupt__"][0].value["plan"]["peers"] == ["AMD", "INTC"]
    assert yfinance.calls == []

    # 2. Resume with edited peers & custom question -> runs Stages 2-5
    final_state = await graph.ainvoke(
        Command(resume={"action": "edit", "peers": ["AMD", "TSM"], "custom_question": "Export risk?"}),
        config=config,
    )

    assert "__interrupt__" not in final_state
    # Planner did NOT re-run; yfinance received updated peers.
    assert len(planner_llm.calls) == 1
    assert yfinance.calls == [("NVDA", ["AMD", "TSM"])]
    # All 3 Stage 2 branches merged into Evidence Store.
    assert {"FIN-NVDA-PE", "NEWS-NVDA-01", "WEB-NVDA-01"}.issubset(final_state["evidence_store"].keys())
    # Targeted retry: only bear re-ran; bull stayed at 1 call.
    assert len(bull_llm.calls) == 1
    assert len(bear_llm.calls) == 2
    assert final_state["retry_count"] == 1
    assert final_state["verification_report"].passed is True
    # Final report produced cleanly.
    report = final_state["final_report"]
    assert isinstance(report, FinalReport)
    assert report.verdict == "Invest"
    assert report.ticker == "NVDA"
    assert "Export risk?" in synth_llm.calls[0][1][1]


async def test_full_graph_hitl_cancel_exits_without_running_research() -> None:
    finnhub = FakeFinnhubClient(peers=["AMD"], articles=_sample_news())
    yfinance = FakeYFinanceClient(_sample_fundamentals())
    planner_llm = SequencedStructuredLLM([PlannerFocusOutput(focus_areas=["Valuation"])])

    graph = build_research_graph(
        checkpointer=InMemorySaver(),
        finnhub=finnhub,  # type: ignore[arg-type]
        yfinance=yfinance,  # type: ignore[arg-type]
        planner_llm=planner_llm,
    )
    config = {"configurable": {"thread_id": "e2e-cancel"}}

    paused = await graph.ainvoke({"ticker": "NVDA", "auto_approve": False}, config=config)
    assert "__interrupt__" in paused

    cancelled = await graph.ainvoke(Command(resume={"action": "cancel"}), config=config)
    assert cancelled["cancelled"] is True
    assert cancelled.get("final_report") is None
    assert yfinance.calls == []
    assert finnhub.news_calls == []


async def test_full_graph_auto_approve_and_max_retry_auto_drop() -> None:
    finnhub = FakeFinnhubClient(peers=["AMD"], articles=_sample_news())
    yfinance = FakeYFinanceClient(_sample_fundamentals())
    tavily = TavilyClient(search_tool=FakeTavilyTool())

    planner_llm = SequencedStructuredLLM([PlannerFocusOutput(focus_areas=["Valuation"])])
    research_llm = SequencedStructuredLLM(
        [
            ResearchBrief(
                ticker="NVDA", area="fundamentals", summary="45.2x P/E.", evidence_ids=["FIN-NVDA-PE"]
            ),
            ResearchBrief(
                ticker="NVDA", area="news", summary="Strong demand.", evidence_ids=["NEWS-NVDA-01"]
            ),
        ]
    )
    bull_llm = SequencedStructuredLLM(
        [
            DebateArgument(
                side="bull",
                ticker="NVDA",
                thesis="Strong growth.",
                claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
            )
        ]
    )
    bear_llm = SequencedStructuredLLM(
        [
            DebateArgument(
                side="bear",
                ticker="NVDA",
                thesis="Overvalued.",
                claims=[Claim(statement="P/E is 99x.", evidence_ids=["FIN-NVDA-PE"])],
            )
        ]
    )
    judge_llm = SequencedStructuredLLM(
        [
            Layer2JudgeOutput(
                issues=[
                    Layer2ClaimIssue(
                        side="bear",
                        claim_index=0,
                        message="Claimed 99x P/E contradicts cited 45.20x.",
                        evidence_id="FIN-NVDA-PE",
                    )
                ]
            )
        ]
    )
    synth_llm = SequencedStructuredLLM(
        [
            SynthesizerOutput(
                verdict="Hold",
                confidence=60,
                time_horizon="12 months",
                executive_summary="Bear claims were unverified and dropped; moderate confidence.",
                bull_summary="73% gross margin.",
                bear_summary="No verified bear claims remained.",
                evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
            )
        ]
    )

    graph = build_research_graph(
        checkpointer=InMemorySaver(),
        finnhub=finnhub,  # type: ignore[arg-type]
        yfinance=yfinance,  # type: ignore[arg-type]
        tavily=tavily,
        planner_llm=planner_llm,
        research_llm=research_llm,
        web_research_llm=_make_web_agent_llm(),
        bull_llm=bull_llm,
        bear_llm=bear_llm,
        fact_checker_llm=judge_llm,
        synthesizer_llm=synth_llm,
    )

    result = await graph.ainvoke(
        {"ticker": "NVDA", "auto_approve": True},
        config={"configurable": {"thread_id": "e2e-auto-drop"}},
    )

    assert len(bull_llm.calls) == 1
    assert len(bear_llm.calls) == 3  # initial + 2 retries
    assert result["retry_count"] == 2
    assert result["debate_arguments"]["bear"].claims == []
    assert result["final_report"].verdict == "Hold"
    assert len(result["final_report"].warnings) == 1
    assert "Dropped 1 unverified bear claim(s) after 2 fact-check retries" in result["final_report"].warnings[0]
