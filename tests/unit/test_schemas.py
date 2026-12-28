"""Unit tests for the consolidated Pydantic schemas in capital_compass/schemas.py."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from capital_compass.schemas import (
    Claim,
    DebateArgument,
    DimensionComparison,
    EvidenceItem,
    FinalReport,
    FundamentalsData,
    FundamentalsMetrics,
    HITLEscalationDecision,
    HITLPlanDecision,
    HeadToHeadVerdict,
    NewsArticle,
    NumericClaim,
    PricePoint,
    ResearchBrief,
    ResearchPlan,
    SingleTickerVerdict,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
    WebSearchResult,
    normalize_ticker,
)


def test_normalize_ticker() -> None:
    assert normalize_ticker("  nvda ") == "NVDA"
    with pytest.raises(ValueError, match="cannot be empty"):
        normalize_ticker("   ")


def test_evidence_item_and_source_status_round_trip() -> None:
    item = EvidenceItem(
        id="FIN-NVDA-PE",
        source_type="fundamentals",
        ticker="NVDA",
        title="NVDA Trailing P/E",
        content="NVDA trades at a trailing P/E of 45.2x.",
        metric_key="pe_ratio",
        numeric_value=45.2,
    )
    assert item.fetched_at.tzinfo is not None
    assert EvidenceItem.model_validate_json(item.model_dump_json()) == item

    status = SourceStatus(source="yfinance", ticker="NVDA", status="degraded", error_message="timeout")
    assert status.status == "degraded"


def test_stage1_and_stage2_models() -> None:
    plan = ResearchPlan(
        mode="single",
        tickers=["NVDA"],
        peers_by_ticker={"NVDA": ["AMD", "INTC"]},
        focus_areas=["AI data center demand"],
    )
    assert plan.peers_by_ticker["NVDA"] == ["AMD", "INTC"]
    assert HITLPlanDecision(action="approve").action == "approve"

    bundle = FundamentalsData(
        ticker="NVDA",
        metrics=FundamentalsMetrics(ticker="NVDA", company_name="NVIDIA", pe_ratio=45.2),
        peers=[FundamentalsMetrics(ticker="AMD", pe_ratio=38.0)],
        peer_medians={"pe_ratio": 38.0},
        price_history_1y=[
            PricePoint(date="2026-12-24", open=135.0, high=140.0, low=134.5, close=139.2, volume=42_000_000)
        ],
    )
    assert bundle.peer_medians["pe_ratio"] == 38.0

    article = NewsArticle(
        ticker="NVDA",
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

    brief = ResearchBrief(
        ticker="NVDA",
        area="news",
        summary="Strong earnings momentum.",
        key_points=["Record data center revenue"],
        evidence_ids=["NEWS-NVDA-01"],
        sentiment_score=0.65,
    )
    assert brief.sentiment_score == 0.65

    with pytest.raises(ValidationError):
        ResearchBrief(ticker="NVDA", area="news", summary="Out of bounds", sentiment_score=1.5)


def test_debate_argument_and_verification_models() -> None:
    arg = DebateArgument(
        side="bull",
        ticker="NVDA",
        thesis="AI infrastructure leadership drives durable growth.",
        claims=[
            Claim(
                statement="Gross margin stands at 73%.",
                evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
                numeric_claims=[NumericClaim(evidence_id="FIN-NVDA-GROSS-MARGIN", claimed_value=0.73)],
            )
        ],
    )
    assert len(arg.claims) == 1

    # Claims must cite at least one Evidence ID.
    with pytest.raises(ValidationError):
        Claim(statement="Uncited claim", evidence_ids=[])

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
    assert HITLEscalationDecision(action="drop_unverified").action == "drop_unverified"


def test_final_report_single_and_compare_round_trip() -> None:
    single_report = FinalReport(
        mode="single",
        tickers=["NVDA"],
        single_verdict=SingleTickerVerdict(
            ticker="NVDA",
            verdict="Invest",
            confidence=82,
            time_horizon="12-18 months",
            executive_summary="Compelling growth backed by strong margins.",
            key_drivers=["73% gross margin [FIN-NVDA-GROSS-MARGIN]"],
            bull_summary="Dominant AI ecosystem.",
            bear_summary="Premium valuation.",
            evidence_ids=["FIN-NVDA-GROSS-MARGIN"],
        ),
    )
    assert FinalReport.model_validate_json(single_report.model_dump_json()) == single_report

    compare_report = FinalReport(
        mode="compare",
        tickers=["NVDA", "AMD"],
        head_to_head_verdict=HeadToHeadVerdict(
            tickers=["NVDA", "AMD"],
            winner="NVDA",
            confidence=76,
            executive_summary="NVDA leads on margins and growth.",
            dimension_comparisons=[
                DimensionComparison(
                    dimension="Valuation",
                    winner="AMD",
                    rationale="Lower trailing P/E.",
                    evidence_ids=["FIN-AMD-PE", "FIN-NVDA-PE"],
                )
            ],
            investor_fit={"NVDA": "High-conviction AI leaders", "AMD": "Relative value"},
            evidence_ids=["FIN-AMD-PE", "FIN-NVDA-PE"],
        ),
    )
    assert FinalReport.model_validate_json(compare_report.model_dump_json()) == compare_report
