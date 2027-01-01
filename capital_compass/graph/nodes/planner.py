"""Stage 1: Planner node and HITL Plan Approval node.

Why two separate nodes:
When a LangGraph node calls `interrupt()`, resuming with `Command(resume=...)`
re-executes that node from its first line. Keeping Finnhub + LLM I/O inside
`planner_node` and isolating `interrupt()` inside `plan_approval_node` prevents
re-fetching peers or re-calling the LLM when the user approves or edits the plan.
"""

import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from capital_compass.data.finnhub_client import FinnhubClient
from capital_compass.graph.state import ResearchState
from capital_compass.llm import get_llm
from capital_compass.prompts import PLANNER_SYSTEM_PROMPT, build_planner_user_prompt
from capital_compass.schemas import (
    HITLPlanDecision,
    ResearchPlan,
    SourceStatus,
    normalize_ticker,
)

# Allows standard equity symbols including class/exchange suffixes (e.g. NVDA, BRK.B, BF-B).
_TICKER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")


class PlannerFocusOutput(BaseModel):
    """Structured LLM output for Stage 1 research focus areas."""

    focus_areas: list[str] = Field(min_length=1, max_length=6)


def validate_ticker(raw_ticker: str) -> str:
    """Normalize and validate a stock ticker symbol."""
    ticker = normalize_ticker(raw_ticker)
    if not _TICKER_PATTERN.match(ticker):
        raise ValueError(f"Invalid ticker symbol: '{raw_ticker}'.")
    return ticker


def apply_plan_decision(
    plan: ResearchPlan,
    decision: HITLPlanDecision,
) -> tuple[ResearchPlan, bool]:
    """Apply a user's HITL decision to a ResearchPlan. Returns `(updated_plan, cancelled)`."""
    if decision.action == "cancel":
        return plan, True

    peers = list(plan.peers)
    if decision.action == "edit" and decision.peers is not None:
        peers = []
        for raw_peer in decision.peers:
            peer = validate_ticker(raw_peer)
            if peer != plan.ticker and peer not in peers:
                peers.append(peer)

    custom_question = plan.custom_question
    if decision.custom_question is not None:
        custom_question = decision.custom_question.strip() or None

    updated = plan.model_copy(update={"peers": peers, "custom_question": custom_question})
    return updated, False


async def planner_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    finnhub: FinnhubClient | None = None,
    llm: Any | None = None,
    max_peers: int = 5,
) -> dict[str, Any]:
    """Stage 1a: Validate ticker, fetch suggested peers, and build ResearchPlan."""
    ticker = validate_ticker(state.get("ticker", ""))
    raw_question = state.get("custom_question")
    custom_question = raw_question.strip() if isinstance(raw_question, str) else None
    custom_question = custom_question or None

    # 1. Fetch suggested sector peers from Finnhub.
    client = finnhub or FinnhubClient()
    peers, status = await client.get_peers(ticker, max_peers=max_peers)
    degraded_sources: list[SourceStatus] = [status] if status.status != "ok" else []

    # 2. Ask the fast planner LLM for 3-5 research focus areas.
    thread_id = (config or {}).get("configurable", {}).get("thread_id")
    model = llm or get_llm("planner", session_id=str(thread_id) if thread_id else None)
    messages = [
        SystemMessage(content=PLANNER_SYSTEM_PROMPT),
        HumanMessage(
            content=build_planner_user_prompt(
                ticker=ticker,
                peers=peers,
                custom_question=custom_question,
            )
        ),
    ]
    focus_output = await model.with_structured_output(PlannerFocusOutput).ainvoke(messages)
    if not isinstance(focus_output, PlannerFocusOutput):
        focus_output = PlannerFocusOutput.model_validate(focus_output)

    plan = ResearchPlan(
        ticker=ticker,
        peers=peers,
        focus_areas=[a.strip() for a in focus_output.focus_areas if a.strip()],
        custom_question=custom_question,
    )
    return {
        "ticker": ticker,
        "custom_question": custom_question,
        "plan": plan,
        "degraded_sources": degraded_sources,
        "cancelled": False,
    }


async def plan_approval_node(state: ResearchState) -> dict[str, Any]:
    """Stage 1b (HITL): Pause for user peer/focus approval unless `auto_approve=True`."""
    plan = state.get("plan")
    if plan is None:
        raise ValueError("ResearchPlan is missing; planner_node must run first.")

    if state.get("auto_approve", False):
        return {"cancelled": False}

    raw_decision = interrupt(
        {
            "type": "hitl_plan_approval",
            "message": "Review suggested peers and focus areas before starting research.",
            "plan": plan.model_dump(mode="json"),
        },
        response_schema=HITLPlanDecision,
    )
    decision = (
        raw_decision
        if isinstance(raw_decision, HITLPlanDecision)
        else HITLPlanDecision.model_validate(raw_decision)
    )
    updated_plan, cancelled = apply_plan_decision(plan, decision)
    return {
        "plan": updated_plan,
        "custom_question": updated_plan.custom_question,
        "cancelled": cancelled,
    }
