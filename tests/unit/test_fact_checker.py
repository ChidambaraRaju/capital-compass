"""Unit tests for Stage 4 Two-Layer Fact-Checker, targeted retries, and max-retry auto-drop."""

from functools import partial
from typing import Any

from langgraph.graph import END, START, StateGraph

from capital_compass.graph.nodes.debate import bear_node, bull_node
from capital_compass.graph.nodes.fact_checker import fact_checker_node
from capital_compass.graph.state import ResearchState
from capital_compass.graph.verifier import (
    Layer2ClaimIssue,
    Layer2JudgeOutput,
    build_verification_report,
    verify_layer1_citations,
    verify_layer2_grounding,
)
from capital_compass.schemas import (
    Claim,
    DebateArgument,
    EvidenceItem,
    ResearchPlan,
)


class SequencedFakeLLM:
    """Stub LLM returning a sequence of structured outputs across invocations."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[Any] = []

    def with_structured_output(self, schema: type) -> "SequencedFakeLLM":
        return self

    async def ainvoke(self, messages: Any) -> Any:
        self.calls.append(messages)
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


def _evidence_store() -> dict[str, EvidenceItem]:
    return {
        "FIN-NVDA-GROSS-MARGIN": EvidenceItem(
            id="FIN-NVDA-GROSS-MARGIN",
            source_type="fundamentals",
            ticker="NVDA",
            title="NVDA Gross Margin",
            content="NVDA Gross Margin: 73.00%",
            metric_key="gross_margin",
        ),
        "FIN-NVDA-PE": EvidenceItem(
            id="FIN-NVDA-PE",
            source_type="fundamentals",
            ticker="NVDA",
            title="NVDA Trailing P/E",
            content="NVDA Trailing P/E Ratio: 45.20x",
            metric_key="pe_ratio",
        ),
    }


def _base_state() -> ResearchState:
    return {
        "ticker": "NVDA",
        "plan": ResearchPlan(ticker="NVDA", peers=["AMD"], focus_areas=["Margins", "Valuation"]),
        "evidence_store": _evidence_store(),
    }


def test_verify_layer1_citations_catches_missing_ids_and_scores_once_per_claim() -> None:
    args = {
        "bull": DebateArgument(
            side="bull",
            ticker="NVDA",
            thesis="Strong margins.",
            claims=[
                Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"]),
                Claim(statement="Fake claim.", evidence_ids=["FIN-NVDA-FAKE1", "FIN-NVDA-FAKE2"]),
            ],
        ),
        "bear": DebateArgument(
            side="bear",
            ticker="NVDA",
            thesis="High multiple.",
            claims=[Claim(statement="P/E is 45.2x.", evidence_ids=["FIN-NVDA-PE"])],
        ),
    }

    issues = verify_layer1_citations(args, _evidence_store())
    assert len(issues) == 2
    assert all(i.layer == "layer1_id" and i.side == "bull" and i.claim_index == 1 for i in issues)

    # 2 issues on the same claim still count as 1 failed claim out of 3 total.
    report = build_verification_report(args, issues)
    assert report.passed is False
    assert report.total_claims == 3
    assert report.verified_claims == 2
    assert report.verification_rate == 0.6667
    assert report.failing_sides == ["bull"]


async def test_verify_layer2_grounding_ignores_out_of_range_indices() -> None:
    args = {
        "bear": DebateArgument(
            side="bear",
            ticker="NVDA",
            thesis="Rich multiple.",
            claims=[Claim(statement="P/E is 60x.", evidence_ids=["FIN-NVDA-PE"])],
        )
    }
    judge_llm = SequencedFakeLLM(
        [
            Layer2JudgeOutput(
                issues=[
                    Layer2ClaimIssue(
                        side="bear",
                        claim_index=0,
                        message="Claimed 60x P/E contradicts cited 45.20x.",
                        evidence_id="FIN-NVDA-PE",
                    ),
                    Layer2ClaimIssue(
                        side="bear",
                        claim_index=99,  # hallucinated index should be ignored
                        message="Out of range.",
                    ),
                ]
            )
        ]
    )

    issues = await verify_layer2_grounding(args, _evidence_store(), llm=judge_llm)
    assert len(issues) == 1
    assert issues[0].layer == "layer2_llm"
    assert issues[0].claim_index == 0


async def test_fact_checker_skips_layer2_when_no_valid_citations_exist() -> None:
    judge_llm = SequencedFakeLLM([Layer2JudgeOutput(issues=[])])
    state: ResearchState = {
        **_base_state(),
        "debate_arguments": {
            "bull": DebateArgument(
                side="bull",
                ticker="NVDA",
                thesis="Hallucinated IDs.",
                claims=[Claim(statement="Made up.", evidence_ids=["FIN-NVDA-NOPE"])],
            )
        },
        "retry_count": 0,
    }

    cmd = await fact_checker_node(state, llm=judge_llm)
    assert judge_llm.calls == []
    assert cmd.goto == ["bull"]
    assert cmd.update["retry_count"] == 1
    assert cmd.update["verification_report"].failing_sides == ["bull"]


def _build_debate_verify_graph(
    bull_llm: SequencedFakeLLM,
    bear_llm: SequencedFakeLLM,
    judge_llm: SequencedFakeLLM,
):
    synth_calls: list[dict[str, Any]] = []

    async def fake_synthesizer(state: ResearchState) -> dict[str, Any]:
        synth_calls.append({"retry_count": state.get("retry_count", 0)})
        return {}

    builder = StateGraph(ResearchState)
    builder.add_node("bull", partial(bull_node, llm=bull_llm))
    builder.add_node("bear", partial(bear_node, llm=bear_llm))
    builder.add_node("fact_checker", partial(fact_checker_node, llm=judge_llm))
    builder.add_node("synthesizer", fake_synthesizer)

    builder.add_edge(START, "bull")
    builder.add_edge(START, "bear")
    builder.add_edge("bull", "fact_checker")
    builder.add_edge("bear", "fact_checker")
    builder.add_edge("synthesizer", END)

    return builder.compile(), synth_calls


async def test_fact_checker_targeted_retry_reruns_only_failing_side() -> None:
    bull_llm = SequencedFakeLLM(
        [
            DebateArgument(
                side="bull",
                ticker="NVDA",
                thesis="High margins.",
                claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
            )
        ]
    )
    bear_llm = SequencedFakeLLM(
        [
            # Attempt 0: misstates P/E
            DebateArgument(
                side="bear",
                ticker="NVDA",
                thesis="Expensive.",
                claims=[Claim(statement="P/E is 60x.", evidence_ids=["FIN-NVDA-PE"])],
            ),
            # Retry #1: fixes P/E after feedback
            DebateArgument(
                side="bear",
                ticker="NVDA",
                thesis="Expensive.",
                claims=[Claim(statement="P/E is 45.2x.", evidence_ids=["FIN-NVDA-PE"])],
            ),
        ]
    )
    judge_llm = SequencedFakeLLM(
        [
            Layer2JudgeOutput(
                issues=[
                    Layer2ClaimIssue(
                        side="bear",
                        claim_index=0,
                        message="Claimed 60x P/E contradicts cited 45.20x.",
                        evidence_id="FIN-NVDA-PE",
                    )
                ]
            ),
            Layer2JudgeOutput(issues=[]),
        ]
    )

    graph, synth_calls = _build_debate_verify_graph(bull_llm, bear_llm, judge_llm)
    result = await graph.ainvoke(_base_state())

    # Only bear re-ran; bull ran once; synthesizer ran once after verification passed.
    assert len(bull_llm.calls) == 1
    assert len(bear_llm.calls) == 2
    assert len(judge_llm.calls) == 2
    assert len(synth_calls) == 1

    assert result["retry_count"] == 1
    assert result["verification_report"].passed is True
    assert result["verification_report"].verification_rate == 1.0
    assert result.get("warnings") == []
    assert result["debate_arguments"]["bear"].claims[0].statement == "P/E is 45.2x."


async def test_fact_checker_drops_unverified_claims_after_max_retries() -> None:
    bull_llm = SequencedFakeLLM(
        [
            DebateArgument(
                side="bull",
                ticker="NVDA",
                thesis="High margins.",
                claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
            )
        ]
    )
    # Bear keeps repeating 1 valid claim + 1 bad claim across all retries.
    stubborn_bear = DebateArgument(
        side="bear",
        ticker="NVDA",
        thesis="Valuation risk.",
        claims=[
            Claim(statement="P/E is 45.2x.", evidence_ids=["FIN-NVDA-PE"]),
            Claim(statement="P/E is 99x.", evidence_ids=["FIN-NVDA-PE"]),
        ],
    )
    bear_llm = SequencedFakeLLM([stubborn_bear])
    judge_llm = SequencedFakeLLM(
        [
            Layer2JudgeOutput(
                issues=[
                    Layer2ClaimIssue(
                        side="bear",
                        claim_index=1,
                        message="Claimed 99x P/E contradicts cited 45.20x.",
                        evidence_id="FIN-NVDA-PE",
                    )
                ]
            )
        ]
    )

    graph, synth_calls = _build_debate_verify_graph(bull_llm, bear_llm, judge_llm)
    result = await graph.ainvoke(_base_state())

    # Initial run + 2 retries = 3 bear calls total; bull still only ran once.
    assert len(bull_llm.calls) == 1
    assert len(bear_llm.calls) == 3
    assert len(judge_llm.calls) == 3
    assert len(synth_calls) == 1

    assert result["retry_count"] == 2
    assert result["verification_report"].passed is False
    assert result["verification_report"].verified_claims == 2
    assert result["verification_report"].total_claims == 3

    # Bad bear claim #1 was dropped while valid claim #0 and bull's claim were preserved.
    assert len(result["debate_arguments"]["bull"].claims) == 1
    assert [c.statement for c in result["debate_arguments"]["bear"].claims] == ["P/E is 45.2x."]
    assert len(result["warnings"]) == 1
    assert "Dropped 1 unverified bear claim(s) after 2 fact-check retries" in result["warnings"][0]
