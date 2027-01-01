"""Unit tests for Stage 3 Parallel Bull vs Bear Adversarial Debate nodes."""

from functools import partial
from typing import Any

from langgraph.graph import END, START, StateGraph

from capital_compass.graph.nodes.debate import bear_node, bull_node
from capital_compass.graph.state import ResearchState
from capital_compass.schemas import (
    Claim,
    DebateArgument,
    EvidenceItem,
    NumericClaim,
    ResearchBrief,
    ResearchPlan,
    VerificationIssue,
    VerificationReport,
)


class FakeDebateLLM:
    """Minimal LLM stub capturing prompts and returning a canned DebateArgument."""

    def __init__(self, response: DebateArgument) -> None:
        self._response = response
        self.calls: list[Any] = []

    def with_structured_output(self, schema: type) -> "FakeDebateLLM":
        return self

    async def ainvoke(self, messages: Any) -> DebateArgument:
        self.calls.append(messages)
        return self._response


def _sample_state() -> ResearchState:
    return {
        "ticker": "NVDA",
        "plan": ResearchPlan(ticker="NVDA", peers=["AMD"], focus_areas=["Margins", "Valuation"]),
        "fundamentals_brief": ResearchBrief(
            ticker="NVDA",
            area="fundamentals",
            summary="73% gross margin, 45.2x trailing P/E.",
            evidence_ids=["FIN-NVDA-GROSS-MARGIN", "FIN-NVDA-PE"],
        ),
        "evidence_store": {
            "FIN-NVDA-GROSS-MARGIN": EvidenceItem(
                id="FIN-NVDA-GROSS-MARGIN",
                source_type="fundamentals",
                ticker="NVDA",
                title="NVDA Gross Margin",
                content="NVDA Gross Margin: 73.00%",
                metric_key="gross_margin",
                numeric_value=0.73,
            ),
            "FIN-NVDA-PE": EvidenceItem(
                id="FIN-NVDA-PE",
                source_type="fundamentals",
                ticker="NVDA",
                title="NVDA Trailing P/E",
                content="NVDA Trailing P/E Ratio: 45.20x",
                metric_key="pe_ratio",
                numeric_value=45.2,
            ),
        },
    }


async def test_bull_and_bear_run_in_parallel_and_merge_arguments() -> None:
    bull_llm = FakeDebateLLM(
        DebateArgument(
            side="bear",  # node should enforce side="bull" and plan.ticker
            ticker="wrong",
            thesis="Industry-leading gross margins support premium growth.",
            claims=[
                Claim(
                    statement="Gross margin stands at 73%.",
                    evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
                    numeric_claims=[NumericClaim(evidence_id="FIN-NVDA-GROSS-MARGIN", claimed_value=0.73)],
                )
            ],
        )
    )
    bear_llm = FakeDebateLLM(
        DebateArgument(
            side="bear",
            ticker="NVDA",
            thesis="Rich valuation leaves little margin of safety.",
            claims=[
                Claim(
                    statement="Trailing P/E is elevated at 45.2x.",
                    evidence_ids=["FIN-NVDA-PE"],
                    numeric_claims=[NumericClaim(evidence_id="FIN-NVDA-PE", claimed_value=45.2)],
                )
            ],
        )
    )

    builder = StateGraph(ResearchState)
    builder.add_node("bull", partial(bull_node, llm=bull_llm))
    builder.add_node("bear", partial(bear_node, llm=bear_llm))
    builder.add_edge(START, "bull")
    builder.add_edge(START, "bear")
    builder.add_edge("bull", END)
    builder.add_edge("bear", END)
    graph = builder.compile()

    result = await graph.ainvoke(_sample_state())

    assert set(result["debate_arguments"].keys()) == {"bull", "bear"}
    assert result["debate_arguments"]["bull"].side == "bull"
    assert result["debate_arguments"]["bull"].ticker == "NVDA"
    assert result["debate_arguments"]["bear"].side == "bear"
    # Raw numeric values must be surfaced in prompts for Stage 4 NumericClaim accuracy.
    assert "raw numeric_value=0.73" in bull_llm.calls[0][1][1]


async def test_targeted_retry_passes_feedback_and_overwrites_only_failing_side() -> None:
    bull_original = DebateArgument(
        side="bull",
        ticker="NVDA",
        thesis="Verified bull thesis.",
        claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
    )
    bear_old = DebateArgument(
        side="bear",
        ticker="NVDA",
        thesis="Old bear thesis with wrong number.",
        claims=[Claim(statement="Trailing P/E is 60x.", evidence_ids=["FIN-NVDA-PE"])],
    )
    bear_fixed = DebateArgument(
        side="bear",
        ticker="NVDA",
        thesis="Revised bear thesis.",
        claims=[
            Claim(
                statement="Trailing P/E is 45.2x.",
                evidence_ids=["FIN-NVDA-PE"],
                numeric_claims=[NumericClaim(evidence_id="FIN-NVDA-PE", claimed_value=45.2)],
            )
        ],
    )

    bear_llm = FakeDebateLLM(bear_fixed)
    state = _sample_state()
    state["debate_arguments"] = {"bull": bull_original, "bear": bear_old}
    state["verification_report"] = VerificationReport(
        passed=False,
        total_claims=2,
        verified_claims=1,
        verification_rate=0.5,
        failing_sides=["bear"],
        issues=[
            VerificationIssue(
                side="bear",
                claim_index=0,
                layer="layer1_numeric",
                message="Claimed 60.0 vs expected 45.2.",
                evidence_id="FIN-NVDA-PE",
                claimed_value=60.0,
                expected_value=45.2,
            )
        ],
    )

    builder = StateGraph(ResearchState)
    builder.add_node("bear", partial(bear_node, llm=bear_llm))
    builder.add_edge(START, "bear")
    builder.add_edge("bear", END)
    graph = builder.compile()

    result = await graph.ainvoke(state)

    # Prompt sent to bear_node includes exact Stage 4 feedback + previous draft.
    user_prompt = bear_llm.calls[0][1][1]
    assert "REVISION REQUIRED" in user_prompt
    assert "Claimed 60.0 vs expected 45.2." in user_prompt
    assert "Old bear thesis with wrong number." in user_prompt

    # Only bear was updated; verified bull argument remains untouched.
    assert result["debate_arguments"]["bull"] == bull_original
    assert result["debate_arguments"]["bear"].thesis == "Revised bear thesis."


async def test_debate_node_returns_empty_claims_when_evidence_store_is_empty() -> None:
    llm = FakeDebateLLM(
        DebateArgument(side="bull", ticker="NVDA", thesis="unused", claims=[])
    )
    out = await bull_node(
        {"plan": ResearchPlan(ticker="NVDA"), "evidence_store": {}},
        llm=llm,
    )
    assert out["debate_arguments"]["bull"].claims == []
    assert llm.calls == []
