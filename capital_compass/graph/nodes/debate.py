"""Stage 3: Parallel Adversarial Debate nodes (Bull vs Bear).

Both nodes run concurrently on the Stage 2 briefs + Evidence Store and return
`{"debate_arguments": {side: argument}}`. Because `ResearchState.debate_arguments`
uses the `merge_dicts` reducer, initial runs merge both sides in parallel and
Stage 4 targeted retries overwrite ONLY the failing side.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig

from capital_compass.data.evidence_store import format_evidence_for_prompt
from capital_compass.graph.state import ResearchState
from capital_compass.llm import get_llm
from capital_compass.prompts import (
    build_debate_system_prompt,
    build_debate_user_prompt,
    format_briefs_section,
)
from capital_compass.schemas import DebateArgument, DebateSide, VerificationIssue


async def _run_debate_side(
    side: DebateSide,
    state: ResearchState,
    config: RunnableConfig | None,
    llm: Any | None,
) -> dict[str, Any]:
    plan = state.get("plan")
    if plan is None:
        raise ValueError("ResearchPlan is missing; Stage 1 must run before Stage 3 debate.")

    evidence_store = state.get("evidence_store") or {}
    if not evidence_store:
        fallback = DebateArgument(
            side=side,
            ticker=plan.ticker,
            thesis=f"Insufficient grounded evidence to build a {side} case for {plan.ticker}.",
            claims=[],
            caveats=["All external research data sources were unavailable for this run."],
        )
        return {"debate_arguments": {side: fallback}}

    # On targeted retries from Stage 4, pass ONLY this side's verification issues + prior draft.
    report = state.get("verification_report")
    feedback: list[VerificationIssue] | None = None
    previous_argument: DebateArgument | None = None
    if report is not None and not report.passed and side in report.failing_sides:
        feedback = [issue for issue in report.issues if issue.side == side]
        previous_argument = (state.get("debate_arguments") or {}).get(side)

    briefs_text = format_briefs_section(
        state.get("fundamentals_brief"),
        state.get("news_brief"),
        state.get("web_brief"),
    )
    evidence_text = format_evidence_for_prompt(evidence_store)
    system_prompt = build_debate_system_prompt(side, plan.ticker)
    user_prompt = build_debate_user_prompt(
        plan=plan,
        briefs_text=briefs_text,
        evidence_text=evidence_text,
        feedback=feedback,
        previous_argument=previous_argument,
    )

    if llm is not None:
        model = llm
    else:
        thread_id = (config or {}).get("configurable", {}).get("thread_id")
        model = get_llm("debate_advocate", session_id=str(thread_id) if thread_id else None)

    raw = await model.with_structured_output(DebateArgument).ainvoke(
        [("system", system_prompt), ("user", user_prompt)]
    )
    arg = raw if isinstance(raw, DebateArgument) else DebateArgument.model_validate(raw)
    arg = arg.model_copy(update={"side": side, "ticker": plan.ticker})
    return {"debate_arguments": {side: arg}}


async def bull_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Stage 3a: Build (or revise) the evidence-backed Bull case."""
    return await _run_debate_side("bull", state, config, llm)


async def bear_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Stage 3b: Build (or revise) the evidence-backed Bear case."""
    return await _run_debate_side("bear", state, config, llm)
