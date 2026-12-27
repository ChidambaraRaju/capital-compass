"""Typed Pydantic schemas shared across all 5 stages of Capital Compass v2."""

from capital_compass.schemas.debate import Claim, DebateArgument, DebateSide, NumericClaim
from capital_compass.schemas.evidence import (
    EvidenceItem,
    SourceStatus,
    Ticker,
    normalize_ticker,
)
from capital_compass.schemas.report import (
    CitedPoint,
    DimensionComparison,
    FinalReport,
    HeadToHeadVerdict,
    RunTelemetry,
    SingleTickerVerdict,
)
from capital_compass.schemas.research import (
    FundamentalsBrief,
    FundamentalsData,
    FundamentalsMetrics,
    HITLPlanDecision,
    NewsArticle,
    NewsBrief,
    PeerComparison,
    PricePoint,
    ResearchMode,
    ResearchPlan,
    WebResearchBrief,
    WebSearchResult,
)
from capital_compass.schemas.verification import (
    HITLEscalationDecision,
    VerificationIssue,
    VerificationReport,
)

__all__ = [
    "CitedPoint",
    "Claim",
    "DebateArgument",
    "DebateSide",
    "DimensionComparison",
    "EvidenceItem",
    "FinalReport",
    "FundamentalsBrief",
    "FundamentalsData",
    "FundamentalsMetrics",
    "HITLPlanDecision",
    "HITLEscalationDecision",
    "HeadToHeadVerdict",
    "NewsArticle",
    "NewsBrief",
    "NumericClaim",
    "PeerComparison",
    "PricePoint",
    "ResearchMode",
    "ResearchPlan",
    "RunTelemetry",
    "SingleTickerVerdict",
    "SourceStatus",
    "Ticker",
    "VerificationIssue",
    "VerificationReport",
    "WebResearchBrief",
    "WebSearchResult",
    "normalize_ticker",
]
