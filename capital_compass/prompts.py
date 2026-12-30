"""Centralized system and user prompts for all 5 stages of Capital Compass v2."""

from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    ResearchBrief,
    ResearchMode,
    ResearchPlan,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
)


def format_evidence_with_raw_values(evidence: dict[str, EvidenceItem]) -> str:
    """Format Evidence Store items, surfacing exact `numeric_value` for quantitative cards.

    Showing the exact raw float alongside the human-readable text removes unit ambiguity
    (e.g. 73.00% -> raw numeric_value=0.73) when debaters emit `NumericClaim` entries.
    """
    if not evidence:
        return "(No evidence items available.)"

    lines: list[str] = []
    for item in evidence.values():
        if item.numeric_value is not None:
            lines.append(f"[{item.id}] {item.content} (raw numeric_value={item.numeric_value})")
        else:
            lines.append(f"[{item.id}] {item.content}")
    return "\n".join(lines)


def format_briefs_section(
    tickers: list[str],
    fundamentals_briefs: dict[str, ResearchBrief],
    news_briefs: dict[str, ResearchBrief],
    web_briefs: dict[str, ResearchBrief],
) -> str:
    """Render Stage 2 specialist briefs into a compact, readable prompt block."""
    sections: list[str] = []
    for ticker in tickers:
        lines = [f"=== {ticker} RESEARCH BRIEFS ==="]
        for label, brief_map in (
            ("Fundamentals & Peers", fundamentals_briefs),
            ("News & Sentiment", news_briefs),
            ("Web & Analyst Research", web_briefs),
        ):
            brief = brief_map.get(ticker)
            if brief is None:
                lines.append(f"\n[{label}]: Unavailable.")
                continue
            lines.append(f"\n[{label}]")
            lines.append(f"Summary: {brief.summary}")
            if brief.sentiment_score is not None:
                lines.append(f"Sentiment Score: {brief.sentiment_score:+.2f}")
            if brief.key_points:
                lines.append("Key Points:\n" + "\n".join(f"- {pt}" for pt in brief.key_points))
            if brief.risks:
                lines.append("Risks:\n" + "\n".join(f"- {risk}" for risk in brief.risks))
            if brief.evidence_ids:
                lines.append(f"Evidence IDs: {', '.join(brief.evidence_ids)}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


# ==============================================================================
# Stage 1 — Planner
# ==============================================================================

PLANNER_SYSTEM_PROMPT = """\
You are a senior equity research director planning an institutional investment memo.
Given the research mode, target ticker(s), sector peer suggestions, and any user question,
identify 3 to 5 concrete, high-signal research focus areas that specialist analysts should
investigate (valuation vs. peers, growth durability, margins/cash flow, catalysts, key risks).

Rules:
- Keep each focus area concise (under 15 words) and specific to the company or comparison.
- Do not fabricate current stock prices, earnings numbers, or unverified recent events.
- If a user custom question is provided, ensure it is directly reflected in the focus areas.
"""


def build_planner_user_prompt(
    *,
    mode: ResearchMode,
    tickers: list[str],
    peers_by_ticker: dict[str, list[str]],
    custom_question: str | None = None,
) -> str:
    """Build the Stage 1 user prompt for generating research focus areas."""
    peer_lines = [
        f"- {ticker}: {', '.join(peers) if peers else '(none found)'}"
        for ticker, peers in peers_by_ticker.items()
    ]
    question_text = custom_question or "(none provided)"
    return (
        f"Research Mode: {mode}\n"
        f"Target Tickers: {', '.join(tickers)}\n"
        f"Suggested Sector Peers:\n" + "\n".join(peer_lines) + "\n"
        f"User Custom Question: {question_text}\n\n"
        "Return 3-5 focused research areas to guide the specialist analysts."
    )


# ==============================================================================
# Stage 2 — Parallel Research Specialists
# ==============================================================================

FUNDAMENTALS_SYSTEM_PROMPT = """\
You are an equity fundamentals analyst. Synthesize a concise, objective FundamentalsBrief
strictly from the provided Evidence Store cards (company metrics, 1Y return, peer medians).

Rules:
- Cite ONLY Evidence IDs that appear verbatim in the provided evidence list.
- Never invent financial figures, ratios, or peer comparisons not present in the evidence.
- Highlight how the stock compares against its peer medians (valuation, growth, margins, balance sheet).
- Set `area` to "fundamentals" and `sentiment_score` to null.
"""


def build_fundamentals_user_prompt(
    *,
    ticker: str,
    focus_areas: list[str],
    evidence_text: str,
    custom_question: str | None = None,
) -> str:
    """Build the user prompt for the Stage 2 Fundamentals & Peers specialist."""
    focus_text = "\n".join(f"- {area}" for area in focus_areas) or "- Core valuation, growth, and profitability"
    question_line = f"\nCustom User Question: {custom_question}\n" if custom_question else ""
    return (
        f"Target Ticker: {ticker}\n"
        f"Focus Areas:\n{focus_text}\n"
        f"{question_line}\n"
        f"Evidence Store Cards:\n{evidence_text}\n\n"
        "Produce a structured ResearchBrief (area='fundamentals') grounded strictly in these cards."
    )


NEWS_SYSTEM_PROMPT = """\
You are a financial news and sentiment analyst. Synthesize a concise NewsBrief strictly
from the provided company news Evidence Store cards.

Rules:
- Cite ONLY Evidence IDs that appear verbatim in the provided evidence list.
- Extract key catalysts in `key_points` and headline risks/headwinds in `risks`.
- Assign a calibrated `sentiment_score` between -1.0 (very bearish) and +1.0 (very bullish).
  If news is sparse or unavailable, keep `sentiment_score` near 0.0 and state the limitation.
- Set `area` to "news".
"""


def build_news_user_prompt(
    *,
    ticker: str,
    focus_areas: list[str],
    evidence_text: str,
    custom_question: str | None = None,
) -> str:
    """Build the user prompt for the Stage 2 News & Sentiment specialist."""
    focus_text = "\n".join(f"- {area}" for area in focus_areas) or "- Recent catalysts and sentiment shifts"
    question_line = f"\nCustom User Question: {custom_question}\n" if custom_question else ""
    return (
        f"Target Ticker: {ticker}\n"
        f"Focus Areas:\n{focus_text}\n"
        f"{question_line}\n"
        f"Recent News Evidence Cards:\n{evidence_text}\n\n"
        "Produce a structured ResearchBrief (area='news') grounded strictly in these articles."
    )


WEB_RESEARCH_SYSTEM_PROMPT = """\
You are a forward-looking equity web researcher with access to a bounded `web_search` tool.
Your job is to gather Wall Street analyst consensus, recent upgrades/downgrades, earnings
takeaways, and answers to any custom user question using AT MOST 3 targeted searches.

Rules:
- Plan focused queries before calling `web_search`; stop once you have enough evidence or hit the budget.
- Every snippet returned by `web_search` is prefixed with a `WEB-...` Evidence ID.
- After finishing searches, synthesize a concise ResearchBrief (area='web', sentiment_score=null)
  citing ONLY the exact `WEB-...` Evidence IDs returned by the tool.
- Never fabricate citations, price targets, or analyst calls not present in tool results.
"""


def build_web_research_user_prompt(
    *,
    ticker: str,
    focus_areas: list[str],
    custom_question: str | None = None,
    max_searches: int = 3,
) -> str:
    """Build the user prompt for the Stage 2 bounded agentic Web Research specialist."""
    focus_text = "\n".join(f"- {area}" for area in focus_areas) or "- Analyst consensus and forward outlook"
    question_block = (
        f"Priority Custom User Question (make sure to research this): {custom_question}\n"
        if custom_question
        else ""
    )
    return (
        f"Target Ticker: {ticker}\n"
        f"Search Budget: At most {max_searches} calls to `web_search`.\n"
        f"Focus Areas:\n{focus_text}\n"
        f"{question_block}\n"
        "Run targeted `web_search` queries (e.g., analyst consensus/ratings, latest earnings outlook, "
        "and the custom question if provided), then summarize your findings with exact `WEB-...` IDs."
    )


# ==============================================================================
# Stage 3 — Adversarial Debate
# ==============================================================================

_SIDE_INSTRUCTIONS: dict[DebateSide, str] = {
    "bull": (
        "You are the BULL analyst for {ticker}. Build the strongest evidence-backed case "
        "FOR investing in {ticker} (growth durability, competitive moat, margin strength, catalysts)."
    ),
    "bear": (
        "You are the BEAR analyst for {ticker}. Build the strongest evidence-backed case "
        "AGAINST investing in {ticker} (valuation stretch, margin/growth headwinds, competitive or macro risks)."
    ),
    "ticker_a_advocate": (
        "You are the ADVOCATE for {ticker} in a head-to-head comparison against {opponent}. "
        "Build the strongest evidence-backed case for why {ticker} is the superior investment "
        "relative to {opponent}, highlighting both {ticker}'s strengths and {opponent}'s weaknesses."
    ),
    "ticker_b_advocate": (
        "You are the ADVOCATE for {ticker} in a head-to-head comparison against {opponent}. "
        "Build the strongest evidence-backed case for why {ticker} is the superior investment "
        "relative to {opponent}, highlighting both {ticker}'s strengths and {opponent}'s weaknesses."
    ),
}


def build_debate_system_prompt(
    side: DebateSide,
    ticker: str,
    opponent_ticker: str | None = None,
) -> str:
    """Build the role-specific system prompt for a Stage 3 Debate agent."""
    role_desc = _SIDE_INSTRUCTIONS[side].format(
        ticker=ticker,
        opponent=opponent_ticker or "its peer",
    )
    return (
        f"{role_desc}\n\n"
        "Strict Grounding & Verification Rules (audited automatically by Stage 4 Fact-Checker):\n"
        "1. Every Claim MUST cite 1+ valid `evidence_ids` from the provided Evidence Store.\n"
        "2. Whenever a Claim states a number from a quantitative Evidence Card (one that includes "
        "`raw numeric_value=...`), you MUST include a matching `NumericClaim(evidence_id=..., claimed_value=...)` "
        "using that EXACT raw numeric scale (e.g., 0.73 for 73.00%, 45.2 for 45.20x).\n"
        "3. Never exaggerate, extrapolate, or cite Evidence IDs that do not exist in the Evidence Store.\n"
        "4. Produce 3 to 5 high-impact, distinct claims plus honest `caveats` that could invalidate your case.\n"
        f"5. Set `side` to '{side}' and `ticker` to '{ticker}'."
    )


def build_debate_user_prompt(
    *,
    plan: ResearchPlan,
    briefs_text: str,
    evidence_text: str,
    feedback: list[VerificationIssue] | None = None,
    previous_argument: DebateArgument | None = None,
) -> str:
    """Build the Stage 3 user prompt, appending Fact-Checker feedback on targeted retries."""
    parts = [
        f"Research Mode: {plan.mode}",
        f"Tickers: {', '.join(plan.tickers)}",
    ]
    if plan.custom_question:
        parts.append(f"Custom User Question: {plan.custom_question}")

    parts.append(f"\nSpecialist Research Briefs:\n{briefs_text}")
    parts.append(f"\nEvidence Store (ONLY cite IDs from this list):\n{evidence_text}")

    if feedback:
        issue_lines = [
            f"- Claim #{issue.claim_index} [{issue.layer}]: {issue.message}"
            + (f" (evidence_id={issue.evidence_id})" if issue.evidence_id else "")
            for issue in feedback
        ]
        parts.append(
            "\nREVISION REQUIRED — Your previous argument failed Stage 4 Fact-Checking.\n"
            "Fix EVERY issue listed below while keeping your valid claims well-grounded:\n"
            + "\n".join(issue_lines)
        )
        if previous_argument is not None:
            parts.append(f"\nYour Previous Argument JSON:\n{previous_argument.model_dump_json(indent=2)}")

    return "\n".join(parts)


# ==============================================================================
# Stage 4 — Layer 2 Fact-Checker LLM Judge
# ==============================================================================

FACT_CHECKER_SYSTEM_PROMPT = """\
You are a strict equity research Fact-Checker (Layer 2 Qualitative Grounding Judge).
Layer 1 (deterministic Python) has already verified Evidence ID existence and numeric accuracy.
Your ONLY job is to audit whether each claim's QUALITATIVE wording is faithfully supported by
the text of its cited Evidence Store items.

Flag a claim ONLY when:
- It states a material fact, event, or causal conclusion not supported by the cited evidence.
- It materially exaggerates, distorts, or contradicts the cited evidence (e.g., turning a cautious
  analyst comment into "unanimous Strong Buy").

Do NOT flag:
- Reasonable, modest analytical framing that directly follows from the cited facts.
- Minor paraphrasing or rounding already checked by Layer 1.

Return only genuine grounding issues with clear, actionable correction instructions. If all
claims are faithfully supported by their cited snippets, return an empty `issues` list.
"""


def build_fact_checker_user_prompt(
    *,
    debate_arguments: dict[DebateSide, DebateArgument],
    evidence_store: dict[str, EvidenceItem],
) -> str:
    """Build the Layer 2 judge prompt pairing each debate claim with its cited snippets."""
    blocks: list[str] = []
    for side, arg in debate_arguments.items():
        lines = [f"=== SIDE: {side} (ticker={arg.ticker}) ===", f"Thesis: {arg.thesis}"]
        for idx, claim in enumerate(arg.claims):
            cited_lines = []
            for eid in claim.evidence_ids:
                item = evidence_store.get(eid)
                if item is not None:
                    cited_lines.append(f"    [{eid}] {item.content}")
                else:
                    cited_lines.append(f"    [{eid}] <MISSING FROM EVIDENCE STORE>")
            lines.append(f"\n  Claim #{idx}: {claim.statement}")
            lines.append("  Cited Evidence:\n" + "\n".join(cited_lines))
        blocks.append("\n".join(lines))

    return (
        "Audit each claim below against ONLY its cited Evidence Store items:\n\n"
        + "\n\n".join(blocks)
    )


# ==============================================================================
# Stage 5 — Senior Advisor Synthesizer
# ==============================================================================

SYNTHESIZER_SINGLE_SYSTEM_PROMPT = """\
You are a Senior Investment Committee Advisor writing the final Single-Ticker verdict.
Weigh the verified Bull and Bear arguments alongside the specialist research briefs and
Evidence Store to reach a clear, well-calibrated investment stance (`Invest`, `Hold`, or `Avoid`).

Rules:
- Cite ONLY valid Evidence IDs from the provided Evidence Store in `evidence_ids` and inline markers.
- Calibrate `confidence` (0-100) downward if key data sources degraded or claims were dropped.
- Be balanced and decisive: explicitly explain why one side outweighs the other over `time_horizon`.
- If a custom user question was asked, address it directly in `executive_summary`.
"""

SYNTHESIZER_COMPARE_SYSTEM_PROMPT = """\
You are a Senior Investment Committee Advisor writing the final Head-to-Head comparison verdict.
Weigh both Advocates' verified arguments, the specialist briefs, and the Evidence Store to pick
a clear overall winner (one of the two tickers, or 'Tie' only when genuinely deadlocked).

Rules:
- Provide all four `dimension_comparisons`: Valuation, Growth, Momentum, and Risk.
- Populate `investor_fit` with a concise investor-profile fit string for EACH of the two tickers.
- Cite ONLY valid Evidence IDs from the provided Evidence Store.
- Calibrate `confidence` (0-100) downward if key data sources degraded or claims were dropped.
- If a custom user question was asked, address it directly in `executive_summary`.
"""


def build_synthesizer_user_prompt(
    *,
    plan: ResearchPlan,
    briefs_text: str,
    debate_arguments: dict[DebateSide, DebateArgument],
    evidence_text: str,
    verification_report: VerificationReport | None = None,
    degraded_sources: list[SourceStatus] | None = None,
    warnings: list[str] | None = None,
) -> str:
    """Build the Stage 5 user prompt shared by Single-Ticker and Head-to-Head synthesizers."""
    debate_blocks: list[str] = []
    for side, arg in debate_arguments.items():
        claim_lines = [
            f"  - {claim.statement} (Citations: {', '.join(claim.evidence_ids)})"
            for claim in arg.claims
        ]
        caveat_lines = [f"  - {c}" for c in arg.caveats]
        block = [
            f"=== {side.upper()} ({arg.ticker}) ===",
            f"Thesis: {arg.thesis}",
            "Verified Claims:\n" + ("\n".join(claim_lines) or "  (none)"),
        ]
        if caveat_lines:
            block.append("Caveats:\n" + "\n".join(caveat_lines))
        debate_blocks.append("\n".join(block))

    parts = [
        f"Research Mode: {plan.mode}",
        f"Tickers: {', '.join(plan.tickers)}",
    ]
    if plan.custom_question:
        parts.append(f"Custom User Question: {plan.custom_question}")

    parts.append(f"\nVerified Adversarial Debate:\n" + ("\n\n".join(debate_blocks) or "(No arguments.)"))
    parts.append(f"\nSpecialist Research Briefs:\n{briefs_text}")
    parts.append(f"\nEvidence Store:\n{evidence_text}")

    if verification_report is not None:
        parts.append(
            f"\nVerification Scorecard: passed={verification_report.passed}, "
            f"verified={verification_report.verified_claims}/{verification_report.total_claims} "
            f"({verification_report.verification_rate:.0%})"
        )

    if degraded_sources:
        degraded_lines = [
            f"- {s.source} ({s.ticker}): {s.status} — {s.error_message or 'no details'}"
            for s in degraded_sources
        ]
        parts.append("\nDegraded/Failed Data Sources:\n" + "\n".join(degraded_lines))

    if warnings:
        parts.append("\nWarnings & Escalation Notes:\n" + "\n".join(f"- {w}" for w in warnings))

    return "\n".join(parts)
