"""Stage 4: Two-Layer Fact-Checker node with targeted retries and max-retry auto-drop.

Uses LangGraph `Command(update=..., goto=...)` so the same check decides both the
state update (`retry_count` / dropped claims) and the next node(s):
- All verified -> `"synthesizer"`
- Failed & `retry_count < max_retries` -> ONLY the failing side(s) (`["bull"]`, `["bear"]`, or both)
- Failed & `retry_count >= max_retries` -> drop unverified claims, append warning, proceed to `"synthesizer"`
"""

from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from capital_compass.graph.state import ResearchState
from capital_compass.graph.verifier import (
    build_verification_report,
    drop_unverified_claims,
    verify_layer1_citations,
    verify_layer2_grounding,
)
from capital_compass.llm import get_llm

MAX_VERIFICATION_RETRIES = 2


async def fact_checker_node(
    state: ResearchState,
    config: RunnableConfig | None = None,
    *,
    llm: Any | None = None,
    max_retries: int = MAX_VERIFICATION_RETRIES,
) -> Command[Literal["bull", "bear", "synthesizer"]]:
    """Stage 4: Run Layer 1 ID checks + Layer 2 LLM judge and route via `Command`."""
    debate_arguments = state.get("debate_arguments") or {}
    evidence_store = state.get("evidence_store") or {}
    retry_count = state.get("retry_count", 0)

    # Layer 1: Deterministic Python Evidence ID check (0 LLM cost).
    issues = verify_layer1_citations(debate_arguments, evidence_store)

    # Layer 2: LLM grounding judge (runs only if at least one cited Evidence ID exists).
    has_valid_citations = any(
        eid in evidence_store
        for arg in debate_arguments.values()
        for claim in arg.claims
        for eid in claim.evidence_ids
    )
    if has_valid_citations:
        if llm is not None:
            model = llm
        else:
            thread_id = (config or {}).get("configurable", {}).get("thread_id")
            model = get_llm(
                "fact_checker_judge",
                session_id=str(thread_id) if thread_id else None,
            )
        issues.extend(
            await verify_layer2_grounding(debate_arguments, evidence_store, llm=model)
        )

    report = build_verification_report(debate_arguments, issues)

    if report.passed:
        return Command(update={"verification_report": report}, goto="synthesizer")

    if retry_count < max_retries:
        return Command(
            update={
                "verification_report": report,
                "retry_count": retry_count + 1,
            },
            goto=list(report.failing_sides),
        )

    cleaned_arguments, warnings = drop_unverified_claims(
        debate_arguments,
        issues,
        max_retries=max_retries,
    )
    return Command(
        update={
            "verification_report": report,
            "debate_arguments": cleaned_arguments,
            "warnings": warnings,
        },
        goto="synthesizer",
    )
