"""Stage 2: Parallel Research Specialists (Fundamentals, News, and Bounded Web Research)."""

from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.runnables import RunnableConfig

from capital_compass.data.evidence_store import (
    format_evidence_for_prompt,
    register_fundamentals_evidence,
    register_news_evidence,
)
from capital_compass.data.finnhub_client import FinnhubClient
from capital_compass.data.tavily_client import TavilyClient
from capital_compass.data.yfinance_client import YFinanceClient
from capital_compass.graph.state import ResearchState
from capital_compass.llm import get_llm
from capital_compass.prompts import (
    FUNDAMENTALS_SYSTEM_PROMPT,
    NEWS_SYSTEM_PROMPT,
    WEB_RESEARCH_SYSTEM_PROMPT,
    build_specialist_user_prompt,
    build_web_research_user_prompt,
)
from capital_compass.schemas import EvidenceItem, ResearchBrief, ResearchPlan, SourceStatus

BriefArea = Literal["fundamentals", "news", "web"]


def _plan_and_model(
    state: ResearchState, config: RunnableConfig | None, llm: Any | None
) -> tuple[ResearchPlan, Any]:
    plan = state.get("plan")
    if plan is None:
        raise ValueError("ResearchPlan is missing; Stage 1 must run before Stage 2.")
    if llm is not None:
        return plan, llm
    thread_id = (config or {}).get("configurable", {}).get("thread_id")
    return plan, get_llm("research_analyst", session_id=str(thread_id) if thread_id else None)


def _normalize_brief(raw: Any, ticker: str, area: BriefArea) -> ResearchBrief:
    brief = raw if isinstance(raw, ResearchBrief) else ResearchBrief.model_validate(raw)
    return brief.model_copy(
        update={
            "ticker": ticker,
            "area": area,
            "sentiment_score": brief.sentiment_score if area == "news" else None,
        }
    )


async def _synthesize_brief(
    model: Any,
    plan: ResearchPlan,
    evidence: dict[str, EvidenceItem],
    *,
    system_prompt: str,
    area: BriefArea,
    area_label: str,
) -> ResearchBrief:
    user_prompt = build_specialist_user_prompt(
        ticker=plan.ticker,
        focus_areas=plan.focus_areas,
        evidence_text=format_evidence_for_prompt(evidence),
        area_label=area_label,
        custom_question=plan.custom_question,
    )
    raw = await model.with_structured_output(ResearchBrief).ainvoke(
        [("system", system_prompt), ("user", user_prompt)]
    )
    return _normalize_brief(raw, plan.ticker, area)


async def fundamentals_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    yfinance: YFinanceClient | None = None,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Stage 2a: Fetch yfinance fundamentals + peer medians and synthesize FundamentalsBrief."""
    plan, model = _plan_and_model(state, config, llm)
    data, status = await (yfinance or YFinanceClient()).get_fundamentals(
        plan.ticker, peer_tickers=plan.peers
    )
    degraded = [status] if status.status != "ok" else []

    if data is None:
        brief = ResearchBrief(
            ticker=plan.ticker,
            area="fundamentals",
            summary=f"Fundamentals unavailable for {plan.ticker} ({status.error_message or status.status}).",
            risks=["Yahoo Finance fundamentals could not be loaded."],
        )
        return {
            "fundamentals_data": None,
            "fundamentals_brief": brief,
            "evidence_store": {},
            "degraded_sources": degraded,
        }

    evidence = register_fundamentals_evidence(data)
    brief = await _synthesize_brief(
        model,
        plan,
        evidence,
        system_prompt=FUNDAMENTALS_SYSTEM_PROMPT,
        area="fundamentals",
        area_label="Fundamentals & Peers",
    )
    return {
        "fundamentals_data": data,
        "fundamentals_brief": brief,
        "evidence_store": evidence,
        "degraded_sources": degraded,
    }


async def news_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    finnhub: FinnhubClient | None = None,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Stage 2b: Fetch recent Finnhub news and synthesize NewsBrief with sentiment."""
    plan, model = _plan_and_model(state, config, llm)
    articles, status = await (finnhub or FinnhubClient()).get_news(plan.ticker)
    degraded = [status] if status.status != "ok" else []

    if not articles:
        reason = status.error_message if status.status != "ok" else "no recent articles found"
        brief = ResearchBrief(
            ticker=plan.ticker,
            area="news",
            summary=f"Recent news unavailable for {plan.ticker} ({reason}).",
            sentiment_score=0.0,
        )
        return {"news_brief": brief, "evidence_store": {}, "degraded_sources": degraded}

    evidence = register_news_evidence(plan.ticker, articles)
    brief = await _synthesize_brief(
        model,
        plan,
        evidence,
        system_prompt=NEWS_SYSTEM_PROMPT,
        area="news",
        area_label="Recent News",
    )
    return {"news_brief": brief, "evidence_store": evidence, "degraded_sources": degraded}


async def web_research_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    tavily: TavilyClient | None = None,
    llm: Any | None = None,
    max_searches: int = 3,
) -> dict[str, Any]:
    """Stage 2c: Bounded ReAct web research via LangChain `create_agent` (max 3 searches)."""
    plan, model = _plan_and_model(state, config, llm)
    evidence: dict[str, EvidenceItem] = {}
    status_log: list[SourceStatus] = []
    search_tool = (tavily or TavilyClient()).build_bounded_search_tool(
        plan.ticker, evidence_store=evidence, status_log=status_log, max_calls=max_searches
    )

    agent = create_agent(
        model=model,
        tools=[search_tool],
        system_prompt=WEB_RESEARCH_SYSTEM_PROMPT,
        response_format=ToolStrategy(ResearchBrief),
        middleware=[
            ToolCallLimitMiddleware(
                tool_name="web_search", run_limit=max_searches, exit_behavior="continue"
            ),
            ModelCallLimitMiddleware(run_limit=max_searches + 2, exit_behavior="end"),
        ],
    )
    prompt = build_web_research_user_prompt(
        ticker=plan.ticker,
        focus_areas=plan.focus_areas,
        custom_question=plan.custom_question,
        max_searches=max_searches,
    )
    result = await agent.ainvoke({"messages": [("user", prompt)]})
    degraded = [s for s in status_log if s.status != "ok"]

    if not evidence:
        brief = ResearchBrief(
            ticker=plan.ticker,
            area="web",
            summary=f"No web research snippets were collected for {plan.ticker}.",
            risks=["Forward-looking web search returned no usable evidence."],
        )
        return {"web_brief": brief, "evidence_store": {}, "degraded_sources": degraded}

    structured = result.get("structured_response")
    brief = (
        _normalize_brief(structured, plan.ticker, "web")
        if structured is not None
        else await _synthesize_brief(
            model,
            plan,
            evidence,
            system_prompt=WEB_RESEARCH_SYSTEM_PROMPT,
            area="web",
            area_label="Web & Analyst Research",
        )
    )
    return {"web_brief": brief, "evidence_store": evidence, "degraded_sources": degraded}
