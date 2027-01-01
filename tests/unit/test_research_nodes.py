"""Unit tests for Stage 2 Parallel Research nodes (Fundamentals, News, Web Research)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from pydantic import PrivateAttr

from capital_compass.data.tavily_client import TavilyClient
from capital_compass.graph.nodes.research import (
    fundamentals_node,
    news_node,
    web_research_node,
)
from capital_compass.graph.state import ResearchState
from capital_compass.schemas import (
    FundamentalsData,
    FundamentalsMetrics,
    NewsArticle,
    PricePoint,
    ResearchBrief,
    ResearchPlan,
    SourceStatus,
)


class FakeYFinanceClient:
    def __init__(self, data: FundamentalsData | None, status: SourceStatus) -> None:
        self._data = data
        self._status = status

    async def get_fundamentals(
        self, ticker: str, peer_tickers: list[str] | None = None
    ) -> tuple[FundamentalsData | None, SourceStatus]:
        return self._data, self._status


class FakeFinnhubClient:
    def __init__(self, articles: list[NewsArticle], status: SourceStatus) -> None:
        self._articles = articles
        self._status = status

    async def get_news(self, ticker: str) -> tuple[list[NewsArticle], SourceStatus]:
        return self._articles, self._status


class FakeTavilyTool:
    def __init__(self, responses: dict[str, Any] | None = None, fail_with: Exception | None = None) -> None:
        self._responses = responses or {}
        self._fail_with = fail_with
        self.queries_called: list[str] = []

    async def ainvoke(self, payload: dict[str, Any]) -> Any:
        query = payload["query"]
        self.queries_called.append(query)
        if self._fail_with is not None:
            raise self._fail_with
        return self._responses.get(query, {"results": []})


class FakeChatModel(BaseChatModel):
    """Real `BaseChatModel` stub compatible with `create_agent`, middleware, and `with_structured_output`."""

    _turns: list[AIMessage] = PrivateAttr(default_factory=list)
    _structured: ResearchBrief | None = PrivateAttr(default=None)
    _structured_calls: int = PrivateAttr(default=0)

    def __init__(
        self,
        *,
        structured_response: ResearchBrief | None = None,
        turns: list[AIMessage] | None = None,
    ) -> None:
        super().__init__()
        self._turns = list(turns or [])
        self._structured = structured_response

    @property
    def _llm_type(self) -> str:
        return "fake-chat-model"

    @property
    def structured_calls(self) -> int:
        return self._structured_calls

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._turns.pop(0) if self._turns else AIMessage(content="Done.")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | BaseTool | Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self

    def with_structured_output(self, schema: type, **kwargs: Any) -> Any:
        parent = self

        class _Invoker:
            async def ainvoke(self, messages: Any) -> ResearchBrief:
                parent._structured_calls += 1
                assert parent._structured is not None
                return parent._structured

        return _Invoker()


def _sample_plan() -> ResearchPlan:
    return ResearchPlan(
        ticker="NVDA",
        peers=["AMD", "AVGO"],
        focus_areas=["Valuation vs peers", "AI data center growth"],
        custom_question="How durable are margins?",
    )


def _sample_fundamentals() -> FundamentalsData:
    return FundamentalsData(
        ticker="NVDA",
        metrics=FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2, gross_margin=0.73),
        peers=[FundamentalsMetrics(ticker="AMD", pe_ratio=38.0)],
        peer_medians={"pe_ratio": 38.0},
        price_history_1y=[
            PricePoint(date="2025-12-26", open=100, high=101, low=99, close=100.0, volume=10),
            PricePoint(date="2026-12-26", open=140, high=141, low=139, close=140.0, volume=10),
        ],
    )


async def test_fundamentals_node_happy_path_and_failure_fallback() -> None:
    plan = _sample_plan()
    llm = FakeChatModel(
        structured_response=ResearchBrief(
            ticker="wrong",  # node enforces plan.ticker, area="fundamentals", sentiment_score=None
            area="news",
            summary="Strong margins above peer median.",
            key_points=["73% gross margin"],
            evidence_ids=["FIN-NVDA-GROSS-MARGIN", "PEER-NVDA-MEDIAN-PE"],
            sentiment_score=0.5,
        )
    )
    yf_client = FakeYFinanceClient(
        _sample_fundamentals(),
        SourceStatus(source="yfinance", ticker="NVDA", status="ok"),
    )

    out = await fundamentals_node({"plan": plan}, yfinance=yf_client, llm=llm)  # type: ignore[arg-type]
    assert out["fundamentals_data"].ticker == "NVDA"
    assert out["fundamentals_brief"].ticker == "NVDA"
    assert out["fundamentals_brief"].area == "fundamentals"
    assert out["fundamentals_brief"].sentiment_score is None
    assert "FIN-NVDA-PE" in out["evidence_store"]
    assert "PEER-NVDA-MEDIAN-PE" in out["evidence_store"]
    assert out["degraded_sources"] == []
    assert llm.structured_calls == 1

    failing_yf = FakeYFinanceClient(
        None,
        SourceStatus(source="yfinance", ticker="NVDA", status="failed", error_message="Yahoo timeout"),
    )
    fail_out = await fundamentals_node({"plan": plan}, yfinance=failing_yf, llm=llm)  # type: ignore[arg-type]
    assert fail_out["fundamentals_data"] is None
    assert "unavailable" in fail_out["fundamentals_brief"].summary.lower()
    assert len(fail_out["degraded_sources"]) == 1
    assert llm.structured_calls == 1


async def test_news_node_happy_path_and_degraded_fallback() -> None:
    plan = _sample_plan()
    articles = [
        NewsArticle(
            ticker="NVDA",
            headline="NVIDIA expands hyperscaler GPU shipments",
            summary="Strong quarterly cloud demand.",
            source="Reuters",
            url="https://example.com/news/1",
            published_at=datetime(2026, 12, 20, tzinfo=UTC),
        )
    ]
    llm = FakeChatModel(
        structured_response=ResearchBrief(
            ticker="NVDA",
            area="news",
            summary="Positive hyperscaler momentum.",
            key_points=["Cloud GPU demand accelerating"],
            evidence_ids=["NEWS-NVDA-01"],
            sentiment_score=0.7,
        )
    )
    finnhub = FakeFinnhubClient(articles, SourceStatus(source="finnhub_news", ticker="NVDA", status="ok"))

    out = await news_node({"plan": plan}, finnhub=finnhub, llm=llm)  # type: ignore[arg-type]
    assert out["news_brief"].sentiment_score == 0.7
    assert "NEWS-NVDA-01" in out["evidence_store"]
    assert out["degraded_sources"] == []

    degraded_finnhub = FakeFinnhubClient(
        [],
        SourceStatus(source="finnhub_news", ticker="NVDA", status="degraded", error_message="HTTP 429"),
    )
    deg_out = await news_node({"plan": plan}, finnhub=degraded_finnhub, llm=llm)  # type: ignore[arg-type]
    assert deg_out["news_brief"].sentiment_score == 0.0
    assert deg_out["evidence_store"] == {}
    assert len(deg_out["degraded_sources"]) == 1
    assert llm.structured_calls == 1


async def test_web_research_node_uses_create_agent_and_enforces_search_limit() -> None:
    plan = _sample_plan()
    fake_tavily_tool = FakeTavilyTool(
        responses={
            "NVDA analyst consensus": {
                "results": [
                    {"title": "Consensus Buy", "url": "https://example.com/w1", "content": "Strong Buy rating."}
                ]
            },
            "NVDA margin durability": {
                "results": [
                    {"title": "Margin Outlook", "url": "https://example.com/w2", "content": "Gross margins steady."}
                ]
            },
            "NVDA third search": {
                "results": [
                    {"title": "Third", "url": "https://example.com/w3", "content": "Should be blocked by limit."}
                ]
            },
        }
    )
    tavily = TavilyClient(search_tool=fake_tavily_tool)

    # Model attempts 3 web_search calls even though max_searches=2 -> middleware caps at 2,
    # then model emits structured output via ToolStrategy(ResearchBrief).
    llm = FakeChatModel(
        turns=[
            AIMessage(
                content="",
                tool_calls=[{"name": "web_search", "args": {"query": "NVDA analyst consensus"}, "id": "c1"}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"name": "web_search", "args": {"query": "NVDA margin durability"}, "id": "c2"}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"name": "web_search", "args": {"query": "NVDA third search"}, "id": "c3"}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "ResearchBrief",
                        "args": {
                            "ticker": "NVDA",
                            "area": "web",
                            "summary": "Analysts remain bullish on margins.",
                            "key_points": ["Consensus Strong Buy"],
                            "risks": ["Export restrictions"],
                            "evidence_ids": ["WEB-NVDA-01", "WEB-NVDA-02"],
                        },
                        "id": "c4",
                    }
                ],
            ),
        ]
    )

    out = await web_research_node({"plan": plan}, tavily=tavily, llm=llm, max_searches=2)
    assert sorted(out["evidence_store"].keys()) == ["WEB-NVDA-01", "WEB-NVDA-02"]
    assert fake_tavily_tool.queries_called == ["NVDA analyst consensus", "NVDA margin durability"]
    assert out["web_brief"].area == "web"
    assert out["web_brief"].summary == "Analysts remain bullish on margins."
    assert out["degraded_sources"] == []

    # Degraded Tavily returns fallback brief without hallucinated web evidence.
    broken_tavily = TavilyClient(search_tool=FakeTavilyTool(fail_with=RuntimeError("Tavily 503")))
    broken_llm = FakeChatModel(
        turns=[
            AIMessage(
                content="",
                tool_calls=[{"name": "web_search", "args": {"query": "NVDA risks"}, "id": "c1"}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "ResearchBrief",
                        "args": {"ticker": "NVDA", "area": "web", "summary": "Should be ignored"},
                        "id": "c2",
                    }
                ],
            ),
        ]
    )
    deg_out = await web_research_node({"plan": plan}, tavily=broken_tavily, llm=broken_llm, max_searches=2)
    assert deg_out["evidence_store"] == {}
    assert len(deg_out["degraded_sources"]) == 1
    assert "No web research snippets" in deg_out["web_brief"].summary


async def test_stage2_three_parallel_branches_merge_cleanly_in_state_graph() -> None:
    plan = _sample_plan()
    yf_client = FakeYFinanceClient(
        _sample_fundamentals(), SourceStatus(source="yfinance", ticker="NVDA", status="ok")
    )
    finnhub = FakeFinnhubClient(
        [
            NewsArticle(
                ticker="NVDA",
                headline="New AI chip milestone",
                source="Reuters",
                url="https://example.com/n1",
                published_at=datetime(2026, 12, 20, tzinfo=UTC),
            )
        ],
        SourceStatus(source="finnhub_news", ticker="NVDA", status="ok"),
    )
    tavily = TavilyClient(
        search_tool=FakeTavilyTool(
            responses={
                "NVDA outlook": {
                    "results": [{"title": "Outlook", "url": "https://example.com/w1", "content": "Bullish."}]
                }
            }
        )
    )

    fund_llm = FakeChatModel(
        structured_response=ResearchBrief(ticker="NVDA", area="fundamentals", summary="Strong.")
    )
    news_llm = FakeChatModel(
        structured_response=ResearchBrief(ticker="NVDA", area="news", summary="Positive.", sentiment_score=0.5)
    )
    web_llm = FakeChatModel(
        turns=[
            AIMessage(content="", tool_calls=[{"name": "web_search", "args": {"query": "NVDA outlook"}, "id": "c1"}]),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "ResearchBrief",
                        "args": {
                            "ticker": "NVDA",
                            "area": "web",
                            "summary": "Bullish consensus.",
                            "evidence_ids": ["WEB-NVDA-01"],
                        },
                        "id": "c2",
                    }
                ],
            ),
        ]
    )

    builder = StateGraph(ResearchState)
    builder.add_node("fundamentals", partial(fundamentals_node, yfinance=yf_client, llm=fund_llm))  # type: ignore[arg-type]
    builder.add_node("news", partial(news_node, finnhub=finnhub, llm=news_llm))  # type: ignore[arg-type]
    builder.add_node("web_research", partial(web_research_node, tavily=tavily, llm=web_llm))
    builder.add_edge(START, "fundamentals")
    builder.add_edge(START, "news")
    builder.add_edge(START, "web_research")
    builder.add_edge("fundamentals", END)
    builder.add_edge("news", END)
    builder.add_edge("web_research", END)
    graph = builder.compile()

    result = await graph.ainvoke({"ticker": "NVDA", "plan": plan})

    assert result["fundamentals_brief"].area == "fundamentals"
    assert result["news_brief"].area == "news"
    assert result["web_brief"].area == "web"
    evidence_ids = set(result["evidence_store"].keys())
    assert "FIN-NVDA-PE" in evidence_ids
    assert "PEER-NVDA-MEDIAN-PE" in evidence_ids
    assert "NEWS-NVDA-01" in evidence_ids
    assert "WEB-NVDA-01" in evidence_ids
    assert result["degraded_sources"] == []
