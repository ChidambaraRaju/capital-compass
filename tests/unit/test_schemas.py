"""Unit tests for Batch 2.1 Pydantic schemas."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from capital_compass.schemas import (
    CitedPoint,
    Claim,
    DebateArgument,
    DimensionComparison,
    EvidenceItem,
    FinalReport,
    FundamentalsBrief,
    FundamentalsData,
    FundamentalsMetrics,
    HITLEscalationDecision,
    HITLPlanDecision,
    HeadToHeadVerdict,
    NewsArticle,
    NewsBrief,
    NumericClaim,
    PeerComparison,
    PricePoint,
    ResearchPlan,
    RunTelemetry,
    SingleTickerVerdict,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
    WebResearchBrief,
    WebSearchResult,
)


def test_evidence_item_normalizes_ticker_and_round_trips_json() -> None:
    item = EvidenceItem(
        id=" FIN-NVDA-PE ",
        source_type="fundamentals",
        ticker=" nvda ",
        title="NVDA Trailing P/E",
        content="NVDA trades at a trailing P/E of 45.2x.",
        metric_key="pe_ratio",
        numeric_value=45.2,
    )

    assert item.id == "FIN-NVDA-PE"
    assert item.ticker == "NVDA"
    assert item.fetched_at.tzinfo is not None

    restored = EvidenceItem.model_validate_json(item.model_dump_json())
    assert restored == item


def test_evidence_item_rejects_blank_id_or_ticker() -> None:
    with pytest.raises(ValidationError):
        EvidenceItem(
            id="   ",
            source_type="fundamentals",
            ticker="NVDA",
            title="Test",
            content="Test",
        )

    with pytest.raises(ValidationError):
        SourceStatus(source="yfinance", ticker="  ", status="degraded")


def test_research_plan_single_and_compare_validation() -> None:
    single = ResearchPlan(
        mode="single",
        tickers=["nvda"],
        peers_by_ticker={"nvda": ["amd", "NVDA", "INTC", "amd"]},
        focus_areas=["AI data center demand"],
    )
    assert single.tickers == ["NVDA"]
    assert single.peers_by_ticker == {"NVDA": ["AMD", "INTC"]}

    compare = ResearchPlan(mode="compare", tickers=["nvda", "amd"])
    assert compare.tickers == ["NVDA", "AMD"]

    with pytest.raises(ValidationError, match="exactly 1 ticker"):
        ResearchPlan(mode="single", tickers=["NVDA", "AMD"])

    with pytest.raises(ValidationError, match="exactly 2 tickers"):
        ResearchPlan(mode="compare", tickers=["NVDA"])

    with pytest.raises(ValidationError, match="2 distinct tickers"):
        ResearchPlan(mode="compare", tickers=["nvda", "NVDA"])


def test_stage2_raw_payloads_and_briefs() -> None:
    metrics = FundamentalsMetrics(
        ticker="nvda",
        company_name="NVIDIA Corporation",
        pe_ratio=45.2,
        gross_margin=0.73,
    )
    peer_metrics = FundamentalsMetrics(ticker="amd", pe_ratio=38.0, gross_margin=0.52)
    bundle = FundamentalsData(
        ticker="nvda",
        metrics=metrics,
        peer_comparison=PeerComparison(
            ticker="nvda",
            peers=[peer_metrics],
            peer_medians={"pe_ratio": 38.0, "gross_margin": 0.52},
        ),
        price_history_1y=[
            PricePoint(
                date="2026-12-24",
                open=135.0,
                high=140.0,
                low=134.5,
                close=139.2,
                volume=42_000_000,
            )
        ],
    )
    assert bundle.ticker == "NVDA"
    assert bundle.peer_comparison is not None
    assert bundle.peer_comparison.peers[0].ticker == "AMD"

    article = NewsArticle(
        ticker="nvda",
        headline="NVIDIA launches next-gen GPU",
        source="Reuters",
        url="https://example.com/news/1",
        published_at=datetime(2026, 12, 20, tzinfo=UTC),
    )
    assert article.ticker == "NVDA"

    web_result = WebSearchResult(
        query="NVDA analyst consensus",
        title="Wall Street Consensus on NVDA",
        url="https://example.com/analyst",
        content="Consensus remains Strong Buy.",
        score=0.92,
    )
    assert web_result.score == 0.92

    brief = NewsBrief(
        ticker="nvda",
        sentiment_label="positive",
        sentiment_score=0.65,
        summary="Strong earnings momentum.",
        evidence_ids=["NEWS-NVDA-01"],
    )
    assert brief.ticker == "NVDA"

    # Sentiment score must stay within [-1.0, 1.0].
    with pytest.raises(ValidationError):
        NewsBrief(
            ticker="NVDA",
            sentiment_label="positive",
            sentiment_score=1.5,
            summary="Out of bounds",
        )

    assert FundamentalsBrief(
        ticker="nvda",
        summary="Solid margins",
        valuation_assessment="Premium multiple",
        profitability_and_growth="High growth",
        balance_sheet_health="Net cash",
        peer_positioning="Above peer median",
    ).ticker == "NVDA"

    assert WebResearchBrief(
        ticker="nvda",
        summary="Bullish analyst coverage",
        analyst_consensus="Buy",
    ).ticker == "NVDA"

    assert HITLPlanDecision(action="approve").action == "approve"


def test_debate_argument_enforces_citations() -> None:
    arg = DebateArgument(
        side="bull",
        ticker="nvda",
        thesis="AI infrastructure leadership drives durable growth.",
        claims=[
            Claim(
                statement="Gross margin stands at 73%.",
                evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
                numeric_claims=[
                    NumericClaim(
                        evidence_id="FIN-NVDA-GROSS-MARGIN",
                        metric_key="gross_margin",
                        claimed_value=0.73,
                    )
                ],
            )
        ],
    )
    assert arg.ticker == "NVDA"
    assert len(arg.claims) == 1

    # Claims without any evidence_ids are rejected.
    with pytest.raises(ValidationError):
        Claim(statement="Uncited claim", evidence_ids=[])


def test_verification_report_validates_claim_counts() -> None:
    report = VerificationReport(
        passed=False,
        total_claims=4,
        verified_claims=3,
        verification_rate=0.75,
        failing_sides=["bear"],
        issues=[
            VerificationIssue(
                side="bear",
                claim_index=1,
                layer="layer1_numeric",
                message="Claimed P/E of 60.0 exceeds tolerance vs actual 45.2.",
                evidence_id="FIN-NVDA-PE",
                claimed_value=60.0,
                expected_value=45.2,
            )
        ],
    )
    assert not report.passed
    assert report.failing_sides == ["bear"]

    with pytest.raises(ValidationError, match="cannot exceed total_claims"):
        VerificationReport(
            passed=True,
            total_claims=2,
            verified_claims=3,
            verification_rate=1.0,
        )

    assert HITLEscalationDecision(action="drop_unverified").action == "drop_unverified"


def test_final_report_single_and_compare_consistency() -> None:
    single_verdict = SingleTickerVerdict(
        ticker="nvda",
        verdict="Invest",
        confidence=82,
        time_horizon="12-18 months",
        executive_summary="Compelling growth backed by strong margins.",
        key_drivers=[CitedPoint(point="73% gross margin", evidence_ids=["FIN-NVDA-GM"])],
        bull_summary="Dominant AI ecosystem.",
        bear_summary="Premium valuation.",
    )
    single_report = FinalReport(
        mode="single",
        tickers=["nvda"],
        single_verdict=single_verdict,
        telemetry=RunTelemetry(total_latency_ms=12_400.0, retry_count=1, verification_rate=1.0),
    )
    assert single_report.tickers == ["NVDA"]
    assert FinalReport.model_validate_json(single_report.model_dump_json()) == single_report

    h2h_verdict = HeadToHeadVerdict(
        tickers=["nvda", "amd"],
        winner="nvda",
        confidence=76,
        executive_summary="NVDA leads on margins and growth.",
        dimension_comparisons=[
            DimensionComparison(
                dimension="Valuation",
                winner="amd",
                rationale="Lower trailing P/E.",
                evidence_ids=["FIN-AMD-PE", "FIN-NVDA-PE"],
            ),
            DimensionComparison(
                dimension="Risk",
                winner="tie",
                rationale="Both face export-control risk.",
            ),
        ],
        investor_fit={"nvda": "High-conviction AI leaders", "amd": "Relative value"},
    )
    assert h2h_verdict.winner == "NVDA"
    assert h2h_verdict.dimension_comparisons[1].winner == "Tie"
    assert "NVDA" in h2h_verdict.investor_fit

    compare_report = FinalReport(
        mode="compare",
        tickers=["nvda", "amd"],
        head_to_head_verdict=h2h_verdict,
    )
    assert compare_report.tickers == ["NVDA", "AMD"]

    # Winner must be one of the compared tickers or 'Tie'.
    with pytest.raises(ValidationError, match="must be 'Tie' or one of"):
        HeadToHeadVerdict(
            tickers=["NVDA", "AMD"],
            winner="INTC",
            confidence=70,
            executive_summary="Invalid winner",
        )

    # Mode must match the populated verdict object.
    with pytest.raises(ValidationError, match="single_verdict"):
        FinalReport(mode="single", tickers=["NVDA"], head_to_head_verdict=h2h_verdict)

    with pytest.raises(ValidationError, match="head_to_head_verdict"):
        FinalReport(mode="compare", tickers=["NVDA", "AMD"], single_verdict=single_verdict)
