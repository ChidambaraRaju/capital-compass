"""Unit tests for LangGraph state reducers and centralized Single-Ticker prompts."""

from capital_compass.data.evidence_store import format_evidence_for_prompt
from capital_compass.graph.state import ResearchState, merge_dicts
from capital_compass.prompts import (
    build_debate_system_prompt,
    build_debate_user_prompt,
    build_fact_checker_user_prompt,
    build_planner_user_prompt,
    build_synthesizer_user_prompt,
    format_briefs_section,
)
from capital_compass.schemas import (
    Claim,
    DebateArgument,
    EvidenceItem,
    ResearchBrief,
    ResearchPlan,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
)


def test_merge_dicts_merges_without_mutating_inputs() -> None:
    left = {"FIN-NVDA-PE": 45.2, "bull": "old"}
    right = {"NEWS-NVDA-01": "headline", "bull": "revised"}

    merged = merge_dicts(left, right)

    assert merged == {"FIN-NVDA-PE": 45.2, "NEWS-NVDA-01": "headline", "bull": "revised"}
    assert left == {"FIN-NVDA-PE": 45.2, "bull": "old"}
    assert right == {"NEWS-NVDA-01": "headline", "bull": "revised"}
    assert merge_dicts(None, {"a": 1}) == {"a": 1}
    assert merge_dicts({"a": 1}, None) == {"a": 1}
    assert merge_dicts(None, None) == {}


def test_research_state_exposes_expected_channels() -> None:
    keys = set(ResearchState.__annotations__.keys())
    expected = {
        "ticker",
        "plan",
        "evidence_store",
        "fundamentals_data",
        "fundamentals_brief",
        "news_brief",
        "web_brief",
        "degraded_sources",
        "debate_arguments",
        "retry_count",
        "verification_report",
        "warnings",
        "final_report",
    }
    assert expected.issubset(keys)


def test_prompt_builders_include_evidence_and_retry_feedback() -> None:
    evidence = {
        "FIN-NVDA-GROSS-MARGIN": EvidenceItem(
            id="FIN-NVDA-GROSS-MARGIN",
            source_type="fundamentals",
            ticker="NVDA",
            title="NVDA Gross Margin",
            content="NVDA Gross Margin: 73.00%",
            metric_key="gross_margin",
        ),
        "NEWS-NVDA-01": EvidenceItem(
            id="NEWS-NVDA-01",
            source_type="news",
            ticker="NVDA",
            title="AI Demand",
            content="[Reuters | 2026-12-20] Strong AI GPU demand.",
        ),
    }

    evidence_text = format_evidence_for_prompt(evidence)
    assert "[FIN-NVDA-GROSS-MARGIN] NVDA Gross Margin: 73.00%" in evidence_text
    assert "[NEWS-NVDA-01]" in evidence_text

    planner_prompt = build_planner_user_prompt(
        ticker="NVDA",
        peers=["AMD", "AVGO"],
        custom_question="How durable are data center margins?",
    )
    assert "NVDA" in planner_prompt
    assert "AMD, AVGO" in planner_prompt
    assert "data center margins" in planner_prompt

    brief = ResearchBrief(
        ticker="NVDA",
        area="fundamentals",
        summary="High margins and rapid growth.",
        key_points=["73% gross margin"],
        risks=["Valuation multiple"],
        evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
    )
    briefs_text = format_briefs_section(brief, None, None)
    assert "[Fundamentals & Peers]" in briefs_text
    assert "73% gross margin" in briefs_text

    system_prompt = build_debate_system_prompt("bull", "NVDA")
    assert "BULL analyst for NVDA" in system_prompt

    arg = DebateArgument(
        side="bull",
        ticker="NVDA",
        thesis="Strong moat.",
        claims=[Claim(statement="Gross margin is 73%.", evidence_ids=["FIN-NVDA-GROSS-MARGIN"])],
    )
    plan = ResearchPlan(ticker="NVDA", peers=["AMD"])
    feedback = [
        VerificationIssue(
            side="bull",
            claim_index=0,
            layer="layer2_llm",
            message="Claimed 85% gross margin contradicts cited 73.00%.",
            evidence_id="FIN-NVDA-GROSS-MARGIN",
        )
    ]

    debate_prompt = build_debate_user_prompt(
        plan=plan,
        briefs_text=briefs_text,
        evidence_text=evidence_text,
        feedback=feedback,
        previous_argument=arg,
    )
    assert "REVISION REQUIRED" in debate_prompt
    assert "Claimed 85% gross margin contradicts cited 73.00%." in debate_prompt

    judge_prompt = build_fact_checker_user_prompt(
        debate_arguments={"bull": arg},
        evidence_store=evidence,
    )
    assert "Claim #0: Gross margin is 73%." in judge_prompt
    assert "[FIN-NVDA-GROSS-MARGIN]" in judge_prompt

    synth_prompt = build_synthesizer_user_prompt(
        plan=plan,
        briefs_text=briefs_text,
        debate_arguments={"bull": arg},
        evidence_text=evidence_text,
        verification_report=VerificationReport(
            passed=True,
            total_claims=1,
            verified_claims=1,
            verification_rate=1.0,
        ),
        degraded_sources=[SourceStatus(source="tavily", ticker="NVDA", status="degraded", error_message="timeout")],
        warnings=["Web research degraded."],
    )
    assert "1/1 (100%)" in synth_prompt
    assert "tavily: degraded" in synth_prompt
    assert "Web research degraded." in synth_prompt
