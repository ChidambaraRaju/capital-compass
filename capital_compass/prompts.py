"""Centralized prompts for all 5 stages of Capital Compass v2 (Single-Ticker)."""

from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    ResearchBrief,
    ResearchPlan,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
)


def format_evidence_with_raw_values(evidence: dict[str, EvidenceItem]) -> str:
    """Format Evidence Store items, showing exact `numeric_value` for quantitative cards."""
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
    fundamentals_brief: ResearchBrief | None,
    news_brief: ResearchBrief | None,
    web_brief: ResearchBrief | None,
) -> str:
    """Render Stage 2 specialist briefs into a compact prompt block."""
    lines: list[str] = []
    for label, brief in (
        ("Fundamentals & Peers", fundamentals_brief),
        ("News & Sentiment", news_brief),
        ("Web & Analyst Research", web_brief),
    ):
        if brief is None:
            lines.append(f"[{label}]: Unavailable.")
            continue
        block = [f"[{label}]", f"Summary: {brief.summary}"]
        if brief.sentiment_score is not None:
            block.append(f"Sentiment Score: {brief.sentiment_score:+.2f}")
        if brief.key_points:
            block.append("Key Points:\n" + "\n".join(f"- {pt}" for pt in brief.key_points))
        if brief.risks:
            block.append("Risks:\n" + "\n".join(f"- {risk}" for risk in brief.risks))
        if brief.evidence_ids:
            block.append(f"Evidence IDs: {', '.join(brief.evidence_ids)}")
        lines.append("\n".join(block))
    return "\n\n".join(lines)


# --- Stage 1: Planner ---

PLANNER_SYSTEM_PROMPT = """\
You are an equity research director planning a deep-dive investment memo.
Given the target ticker, suggested sector peers, and any custom user question, return
3 to 5 concise research focus areas (valuation vs. peers, growth, margins, catalysts, risks).

Rules:
- Keep each focus area under 15 words and specific to the company.
- Do not invent stock prices, earnings numbers, or unverified events.
- If a custom user question is provided, reflect it directly in the focus areas.
"""


def build_planner_user_prompt(
    *,
    ticker: str,
    peers: list[str],
    custom_question: str | None = None,
) -> str:
    peers_text = ", ".join(peers) if peers else "(none found)"
    question_text = custom_question or "(none provided)"
    return (
        f"Target Ticker: {ticker}\n"
        f"Suggested Sector Peers: {peers_text}\n"
        f"Custom User Question: {question_text}\n\n"
        "Return 3-5 focused research areas to guide the specialist analysts."
    )


# --- Stage 2: Parallel Research Specialists ---

FUNDAMENTALS_SYSTEM_PROMPT = """\
You are an equity fundamentals analyst. Synthesize a concise ResearchBrief (area='fundamentals',
sentiment_score=null) strictly from the provided Evidence Store cards.

Rules:
- Cite ONLY Evidence IDs that appear verbatim in the provided list.
- Never invent numbers or peer comparisons not present in the evidence.
- Highlight how the stock compares against its peer medians (valuation, growth, margins, balance sheet).
"""

NEWS_SYSTEM_PROMPT = """\
You are a financial news and sentiment analyst. Synthesize a concise ResearchBrief (area='news')
strictly from the provided company news Evidence Store cards.

Rules:
- Cite ONLY Evidence IDs that appear verbatim in the provided list.
- Put catalysts in `key_points` and headline risks in `risks`.
- Assign a calibrated `sentiment_score` between -1.0 (very bearish) and +1.0 (very bullish).
  If news is sparse or unavailable, keep it near 0.0 and note the limitation.
"""

WEB_RESEARCH_SYSTEM_PROMPT = """\
You are a forward-looking equity web researcher with a bounded `web_search` tool (MAX 3 calls).
Gather Wall Street analyst consensus, recent upgrades/downgrades, earnings takeaways, and
answers to any custom user question.

Rules:
- Plan focused queries and stop once you have enough evidence or hit the 3-search budget.
- Every tool result is prefixed with a `WEB-...` Evidence ID.
- After searching, synthesize a concise ResearchBrief (area='web', sentiment_score=null)
  citing ONLY the exact `WEB-...` Evidence IDs returned by the tool.
"""


def build_specialist_user_prompt(
    *,
    ticker: str,
    focus_areas: list[str],
    evidence_text: str,
    area_label: str,
    custom_question: str | None = None,
) -> str:
    """Build the user prompt for Stage 2 deterministic specialists (Fundamentals or News)."""
    focus_text = "\n".join(f"- {a}" for a in focus_areas) or "- Core fundamentals and key risks"
    question_line = f"\nCustom User Question: {custom_question}\n" if custom_question else ""
    return (
        f"Target Ticker: {ticker}\n"
        f"Focus Areas:\n{focus_text}\n"
        f"{question_line}\n"
        f"{area_label} Evidence Cards:\n{evidence_text}\n\n"
        "Produce a structured ResearchBrief grounded strictly in these cards."
    )


def build_web_research_user_prompt(
    *,
    ticker: str,
    focus_areas: list[str],
    custom_question: str | None = None,
    max_searches: int = 3,
) -> str:
    focus_text = "\n".join(f"- {a}" for a in focus_areas) or "- Analyst consensus and forward outlook"
    question_line = (
        f"Priority Custom User Question (make sure to search this): {custom_question}\n"
        if custom_question
        else ""
    )
    return (
        f"Target Ticker: {ticker}\n"
        f"Search Budget: At most {max_searches} calls to `web_search`.\n"
        f"Focus Areas:\n{focus_text}\n"
        f"{question_line}\n"
        "Run targeted searches (analyst consensus/ratings, latest earnings outlook, custom question) "
        "and then summarize your findings using exact `WEB-...` Evidence IDs."
    )


# --- Stage 3: Adversarial Debate (Bull vs Bear) ---


def build_debate_system_prompt(side: DebateSide, ticker: str) -> str:
    role = (
        f"You are the BULL analyst for {ticker}. Build the strongest evidence-backed case FOR investing."
        if side == "bull"
        else f"You are the BEAR analyst for {ticker}. Build the strongest evidence-backed case AGAINST investing."
    )
    return (
        f"{role}\n\n"
        "Strict Grounding Rules (audited automatically by Stage 4 Fact-Checker):\n"
        "1. Every Claim MUST cite 1+ valid `evidence_ids` from the Evidence Store.\n"
        "2. Whenever a Claim cites a quantitative card (containing `raw numeric_value=...`), include "
        "a matching `NumericClaim(evidence_id=..., claimed_value=...)` using that EXACT raw scale "
        "(e.g. 0.73 for 73.00%, 45.2 for 45.20x).\n"
        "3. Never exaggerate or cite Evidence IDs that do not exist.\n"
        "4. Produce 3 to 5 distinct claims plus honest `caveats`.\n"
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
    parts = [f"Target Ticker: {plan.ticker}"]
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
            "\nREVISION REQUIRED — Fix EVERY Stage 4 Fact-Checker issue below:\n"
            + "\n".join(issue_lines)
        )
        if previous_argument is not None:
            parts.append(f"\nYour Previous Argument:\n{previous_argument.model_dump_json(indent=2)}")

    return "\n".join(parts)


# --- Stage 4: Layer 2 Fact-Checker LLM Judge ---

FACT_CHECKER_SYSTEM_PROMPT = """\
You are a strict equity research Fact-Checker (Layer 2 Qualitative Grounding Judge).
Layer 1 (Python) already checked Evidence ID existence and numeric accuracy.
Your ONLY job is to audit whether each claim's QUALITATIVE wording is supported by its cited snippets.

Flag a claim ONLY when:
- It asserts a material fact, event, or conclusion not supported by its cited evidence.
- It materially exaggerates or contradicts the cited evidence.

Do NOT flag modest analytical framing that follows from the facts or minor rounding.
Return an empty `issues` list if all claims are faithfully supported.
"""


def build_fact_checker_user_prompt(
    *,
    debate_arguments: dict[DebateSide, DebateArgument],
    evidence_store: dict[str, EvidenceItem],
) -> str:
    blocks: list[str] = []
    for side, arg in debate_arguments.items():
        lines = [f"=== SIDE: {side.upper()} ({arg.ticker}) ===", f"Thesis: {arg.thesis}"]
        for idx, claim in enumerate(arg.claims):
            cited = [
                f"    [{eid}] {evidence_store[eid].content}"
                if eid in evidence_store
                else f"    [{eid}] <MISSING>"
                for eid in claim.evidence_ids
            ]
            lines.append(f"\n  Claim #{idx}: {claim.statement}\n  Cited:\n" + "\n".join(cited))
        blocks.append("\n".join(lines))
    return "Audit each claim below against ONLY its cited Evidence Store items:\n\n" + "\n\n".join(blocks)


# --- Stage 5: Senior Advisor Synthesizer ---

SYNTHESIZER_SYSTEM_PROMPT = """\
You are a Senior Investment Committee Advisor writing the final Single-Ticker investment verdict.
Weigh the verified Bull and Bear arguments, specialist briefs, and Evidence Store to output a
clear verdict (`Invest`, `Hold`, or `Avoid`).

Rules:
- Cite ONLY valid Evidence IDs from the Evidence Store.
- Lower `confidence` (0-100) if data sources degraded or claims were dropped.
- Explain clearly why one side outweighs the other over `time_horizon`.
- If a custom user question was asked, answer it directly in `executive_summary`.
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
    debate_blocks: list[str] = []
    for side, arg in debate_arguments.items():
        claims_text = "\n".join(
            f"  - {c.statement} (Citations: {', '.join(c.evidence_ids)})" for c in arg.claims
        ) or "  (none)"
        block = [f"=== {side.upper()} ===", f"Thesis: {arg.thesis}", f"Verified Claims:\n{claims_text}"]
        if arg.caveats:
            block.append("Caveats:\n" + "\n".join(f"  - {c}" for c in arg.caveats))
        debate_blocks.append("\n".join(block))

    parts = [f"Target Ticker: {plan.ticker}"]
    if plan.custom_question:
        parts.append(f"Custom User Question: {plan.custom_question}")
    parts.append("\nVerified Bull vs Bear Debate:\n" + ("\n\n".join(debate_blocks) or "(none)"))
    parts.append(f"\nSpecialist Research Briefs:\n{briefs_text}")
    parts.append(f"\nEvidence Store:\n{evidence_text}")

    if verification_report is not None:
        parts.append(
            f"\nVerification Scorecard: passed={verification_report.passed}, "
            f"verified={verification_report.verified_claims}/{verification_report.total_claims} "
            f"({verification_report.verification_rate:.0%})"
        )
    if degraded_sources:
        lines = [f"- {s.source}: {s.status} ({s.error_message or 'no details'})" for s in degraded_sources]
        parts.append("\nDegraded Data Sources:\n" + "\n".join(lines))
    if warnings:
        parts.append("\nWarnings:\n" + "\n".join(f"- {w}" for w in warnings))

    return "\n".join(parts)
