# Capital Compass v2 — High-Level Architecture & Session Context

> **Purpose of this document:** Persistent high-level context for future development sessions. It captures why we are rebuilding Capital Compass from the ground up, all agreed architectural decisions, the end-to-end multi-agent workflow, and the phased build order.

---

## 1. Project Goal & Why v2

- **v1 State:** A basic Streamlit + LangGraph static prompt chain (Alpha Vantage + Tavily + Groq) returning untyped Markdown with no verification, no caching, no evals, and no backend API.
- **v2 Goal:** Rework Capital Compass from the ground up into a **production-grade, multi-agent equity research & verification platform** suitable as an AI Engineer portfolio centerpiece.
- **Positioning:** Complements a single-agent multimodal RAG project (*ReportLens*) by showcasing:
  - True **multi-agent orchestration** in LangGraph (parallel fan-out, adversarial debate, conditional reflection/retry loop, **PostgreSQL checkpointing**, and **two HITL `interrupt()` patterns**)
  - **Zero-hallucination citation grounding** via an Evidence Store + two-layer verifier
  - **Production LLM Gateway** via **TensorZero** (routing, fallbacks, variant testing, OpenCode Go → Gemini API swap)
  - **Systematic LLM evaluation** using **DeepEval** (ablation study on frozen snapshots)
  - **End-to-end observability** using **Pydantic Logfire** + **LangSmith**
  - **Async FastAPI + SSE streaming** backend with **Redis** caching/rate-limiting, **PostgreSQL** persistence, and a polished React UI (built last)

---

## 2. Agreed Tech Stack & Decisions

| Area | Decision |
| :--- | :--- |
| **Research Modes** | 1. **Single-Ticker Deep Dive** (with automatic sector peer benchmarking)<br>2. **Head-to-Head Peer Comparison** (e.g., `NVDA` vs `AMD`) |
| **Data Providers & Tool Strategy** | **Hybrid Pattern:**<br>• **`yfinance`** *(Deterministic Fetch + LLM Synthesis)* — Fundamentals, valuation/profitability/growth ratios, balance sheet, 1Y OHLCV price history, analyst targets, and Python-computed peer medians<br>• **Finnhub** *(free tier, Deterministic Fetch + LLM Synthesis)* — Sector peer tickers (`/stock/peers`) + recent 30–60d company news with URLs (`/company-news`)<br>• **Tavily** *(Bounded Agentic Tool Loop, max 3 calls)* — Open-ended forward-looking web search (analyst upgrades/downgrades, earnings takeaways, custom user focus questions) |
| **LLM Gateway & Strategy** | **TensorZero** as the unified LLM gateway (routing, fallbacks, prompt/variant A/B testing, metrics). Two logical model tiers (`fast_model`, `strong_model`) both initially backed by **DeepSeek V4.1 Flash 1214** via **OpenCode Go** (`type = "openai"`, `api_base = "https://opencode.ai/inference/go/openai/v1"`), with a 1-line `routing` config swap later to **Gemini API** (`google_ai_studio_gemini`). Called from LangGraph via TensorZero's `/openai/v1` endpoint (`tensorzero::function_name::<fn>`). |
| **Caching & Rate Limiting** | **Redis** — per-tool **TTL caching** of structured Pydantic outputs (e.g., 6h fundamentals, 1h news/web) + FastAPI endpoint rate limiting |
| **Persistence & Checkpointing** | **PostgreSQL** (+ Alembic) for:<br>• **LangGraph `AsyncPostgresSaver`** (checkpointing, crash recovery, HITL `interrupt()` resume, time-travel audit)<br>• **Saved report history**<br>• **Frozen market snapshots** (`record` / `replay` mode, JSON/DB) for reproducible DeepEval benchmarks |
| **Orchestration** | **LangGraph** (async, parallel-safe state with reducers, conditional edges, `AsyncPostgresSaver` checkpointing, 2 HITL `interrupt()` points) |
| **Observability** | **Pydantic Logfire** + **LangSmith** (per-node latency, token usage, retry counts, cost tracking) |
| **Evaluations** | **DeepEval** ablation suite across 15–20 tickers (Single-Agent baseline vs. Multi-Agent w/o Verifier vs. Multi-Agent + Two-Layer Verifier) |
| **Backend** | **Async FastAPI** with **SSE (Server-Sent Events)** streaming live agent progress |
| **Frontend** | Polished **React UI** — **built last**, only after the core engine, evals, and FastAPI backend are complete |

---

## 3. High-Level System Architecture

```mermaid
flowchart LR
    USER["User in React UI<br/>(Single or Compare)"]
    API["FastAPI Backend<br/>(SSE Streaming + Redis Cache + Postgres)"]
    TZ["TensorZero<br/>(LLM Gateway)"]

    subgraph GRAPH["LangGraph Multi-Agent Engine (AsyncPostgresSaver Checkpointing)"]
        P["1. Planner<br/>(Validate tickers &<br/>suggest peers)"]
        HITL1{{"HITL #1: interrupt()<br/>Approve / Edit Peers<br/>(skippable via auto_approve)"}}
        R["2. Parallel Research<br/>(Fundamentals + Peers,<br/>News, Web Analyst)"]
        D["3. Adversarial Debate<br/>(1 Parallel Round)"]
        V["4. Two-Layer Fact-Checker<br/>(Python + LLM Judge)"]
        HITL2{{"HITL #2: interrupt()<br/>Exception Escalation<br/>(if degraded or max retries)"}}
        S["5. Senior Synthesizer<br/>(Final Verdict & Memo)"]

        P --> HITL1 --> R --> D --> V
        V -->|"Targeted fix (max 2x)"| D
        V -->|"Verified"| S
        V -->|"Unresolved at max retries<br/>or degraded source"| HITL2 --> S
    end

    USER <-->|"Request + Live Progress + HITL Resume"| API
    API <--> GRAPH
    GRAPH <--> TZ
```

---

## 4. Stage-by-Stage High-Level Design

### Data Layer, Caching & Evidence Store
- Every external tool call (`yfinance`, Finnhub, Tavily) is normalized into a **structured Pydantic model** and cached in **Redis with TTL**.
- All fetched facts, metrics, news articles, and web snippets are registered in a run-scoped **Evidence Store** — a simple lookup dictionary (`dict[str, EvidenceItem]`) keyed by short IDs (`FIN-NVDA-PE`, `PEER-MEDIAN-PE`, `NEWS-01`, `WEB-01`).
- **Cite by ID:** Agents never copy-paste URLs or raw blobs; they attach `evidence_ids` to every claim. This powers deterministic verification, compact inter-agent handoffs, and clickable UI citations.
- **Graceful Degradation:** If any data provider times out or fails, the run does **not** crash or silently produce empty-data reports — the source is marked `degraded`, other branches finish normally, and a clear warning is surfaced (or escalated via HITL #2).

### Stage 1: Planner / Supervisor + HITL #1 (Interactive Plan Approval)
- Resolves and validates the ticker(s) for either **Single-Ticker** or **Head-to-Head** mode.
- Identifies suggested sector peers (via Finnhub) and focus areas.
- **HITL #1 (`interrupt()`):** Pauses with state persisted in PostgreSQL (`AsyncPostgresSaver`) so the user can approve the suggested peers/focus, edit peers (e.g., swap `INTC` for `TSM`), or add a custom focus question (e.g., *"China export risk"*). Supports an `auto_approve=True` flag for unattended DeepEval/batch runs.

### Stage 2: Parallel Research Block
Runs **3 isolated specialists concurrently** per ticker via LangGraph `Send()` fan-out:
1. **Fundamentals & Peers Agent** (`yfinance` + Finnhub peers — *Deterministic Fetch + LLM Synthesis*) — fetches target + peer financials (Redis 6h TTL), computes peer medians in Python, registers `FIN-{TICKER}-*` / `PEER-{TICKER}-*` cards, and synthesizes `FundamentalsBrief`.
2. **News & Sentiment Agent** (Finnhub news — *Deterministic Fetch + LLM Synthesis*) — fetches 30–60d news (Redis 1h TTL), registers `NEWS-{TICKER}-*` cards, and synthesizes `NewsBrief` (sentiment score, catalysts, risks).
3. **Analyst & Web Research Agent** (Tavily — *Bounded Agentic Tool Loop, max 3 searches*) — dynamically queries Wall Street consensus, upgrades/downgrades, and any `custom_question` from HITL #1 (Redis 1h TTL), auto-registering `WEB-{TICKER}-*` cards and outputting `WebResearchBrief`.

- **Single-Ticker Mode:** 3 parallel branches.
- **Head-to-Head Mode:** 6 parallel branches (3 for Ticker A + 3 for Ticker B simultaneously), keeping total wall-clock latency roughly the same as single-ticker mode. Ticker-prefixed Evidence IDs prevent key collisions across parallel branches.

### Stage 3: Adversarial Debate (1 Parallel Round)
Two opposing agents run **in parallel for 1 round** using the specialist briefs and Evidence Store (every argument must cite `evidence_ids`):
- **Single-Ticker Mode (`NVDA`):**
  - **Bull Agent** — strongest evidence-backed case *for* investing.
  - **Bear Agent** — strongest evidence-backed case *against* investing / key risks.
- **Head-to-Head Mode (`NVDA` vs `AMD`):**
  - **Ticker A Advocate** — strongest case for why `NVDA` beats `AMD` (calling out `AMD`'s weaknesses).
  - **Ticker B Advocate** — strongest case for why `AMD` beats `NVDA` (calling out `NVDA`'s risks).

### Stage 4: Two-Layer Fact-Checker & Conditional Retry Loop
Gatekeeper between Debate and Final Synthesis:
1. **Layer 1 — Deterministic Python Check (0 LLM cost):**
   - Verifies every cited `evidence_id` exists in the Evidence Store.
   - Cross-checks numerical claims against raw `yfinance` values within a strict tolerance.
2. **Layer 2 — LLM Grounding Judge (fast/cheap model):**
   - Checks qualitative claims against their cited Evidence Store snippets to flag exaggerations or unsupported assertions.
3. **Conditional Routing + HITL #2 (Exception-Based Escalation):**
   - **Pass:** Proceed directly to Stage 5 (0 user interruption).
   - **Fail (`retry_count < 2`):** Targeted retry — re-runs **only** the failing debate agent with exact error feedback (no API re-fetching, no full pipeline restart).
   - **Unresolved at `max_retries == 2` or Degraded Data Source:** Triggers **HITL #2 (`interrupt()`)** so the user chooses how to proceed (*Proceed with warning* / *Drop unverified claims* / *Cancel run*). In `auto_approve=True` / eval mode, automatically drops/flags unverified claims and proceeds cleanly to Stage 5.

### Stage 5: Senior Advisor Synthesizer
Weighs the verified opposing cases + quantitative/peer metrics to output a structured final report:
- **Single-Ticker Mode:** Verdict (`Invest` / `Hold` / `Avoid`), confidence (`0–100`), time horizon, executive summary, key drivers with citations, Bull/Bear summaries, and any degraded-source warnings.
- **Head-to-Head Mode:** Winner declaration, dimension-by-dimension comparison (Valuation, Growth, Momentum, Risk), investor-profile fit for each stock, and cited rationale.

---

## 5. High-Level Frontend Vision (Built Last)

1. **Input Screen + History Sidebar:** Mode toggle (`Single Ticker` vs `Head-to-Head`), ticker autocomplete, suggested peer chips, and saved past reports.
2. **Live SSE Execution View:** Real-time progress per agent node, including live visibility when the Fact-Checker flags a claim and triggers a targeted retry.
3. **Final Report Dashboard:**
   - Verdict & Confidence header + Telemetry pill (latency, verification rate, tokens/cost)
   - 1-year interactive price chart (single or normalized `%` head-to-head overlay) + peer metrics table
   - Side-by-side Bull vs. Bear (or Ticker A vs. Ticker B) cards with clickable `[1]` citation pills
   - Executive summary + Markdown/PDF export

---

## 6. Planned Build Order

1. **Phase 1 — Foundation & Infra:** Clean v2 package structure, `pyproject.toml`, `.env.example`, `.gitignore`, `docker-compose.yml` (**Redis**, **PostgreSQL**, **TensorZero** gateway), and TensorZero config (OpenCode Go → Gemini API ready).
2. **Phase 2 — Data Layer & Evidence Store:** `yfinance`, Finnhub, Tavily clients (async, timeouts, retries), Pydantic models, **Redis TTL cache**, Evidence Store, and Snapshot record/replay mode.
3. **Phase 3 — LangGraph Multi-Agent Engine:** Planner → HITL #1 → Parallel Research → 1-Round Debate → Two-Layer Fact-Checker + Retry Loop → HITL #2 → Synthesizer wired with **`AsyncPostgresSaver`** checkpointing (both Single & Compare modes) + mocked unit/integration tests.
4. **Phase 4 — Observability & DeepEval Benchmark:** Pydantic Logfire + LangSmith + TensorZero telemetry, and 15–20 ticker DeepEval ablation suite on frozen snapshots.
5. **Phase 5 — FastAPI Backend:** Async REST + SSE streaming endpoints (including `/resume` for HITL interrupts), Redis rate limiting, PostgreSQL report history (Alembic), Markdown/PDF export.
6. **Phase 6 — React Frontend:** Clean, interactive UI consuming the SSE stream, HITL approval/escalation modals, and structured report payload.

---

## 7. Finalized Technical Decisions (Pre-Phase 1)

### 7.1 TensorZero Gateway (`tensorzero.toml`)
- **Logical Model Tiers:** `fast_model` (Planner, Research extraction, Layer 2 Fact-Checker Judge) and `strong_model` (Adversarial Debate, Senior Synthesizer).
- **Initial Provider (OpenCode Go):** Both tiers route to **DeepSeek V4.1 Flash 1214** via `type = "openai"`, `api_base = "https://opencode.ai/inference/go/openai/v1"`, `api_key_location = "env::OPENCODE_GO_API_KEY"`.
- **Future Swap (Gemini API):** Pre-wired `google_ai_studio_gemini` providers (`api_key_location = "env::GEMINI_API_KEY"`) so switching or adding fallback only changes `routing = [...]` in `tensorzero.toml`.
- **Functions:** `planner`, `research_analyst`, `debate_advocate`, `fact_checker_judge`, `senior_synthesizer` — invoked from LangChain/LangGraph via TensorZero's OpenAI-compatible gateway (`/openai/v1`).

### 7.2 Core Pydantic Schemas & LangGraph State Reducers
- **Evidence & Grounding:**
  - `EvidenceItem`: `id` (ticker-prefixed, e.g., `FIN-NVDA-PE`, `NEWS-NVDA-01`, `WEB-NVDA-01`), `source_type`, `ticker`, `title`, `content`, `metric_key`, `numeric_value`, `url`, `published_at`, `fetched_at`.
  - `SourceStatus`: `source`, `ticker`, `status` (`ok | degraded | failed`), `error_message`.
- **Stage Models:**
  - Stage 1: `ResearchPlan(mode, tickers, peers_by_ticker, custom_question)` + `HITLPlanDecision`.
  - Stage 2: `FundamentalsBrief`, `NewsBrief`, `WebResearchBrief` (each stored in a `dict[str, ...]` keyed by ticker).
  - Stage 3: `DebateArgument(side, ticker, thesis, claims, key_risks)` where each `Claim` holds `statement`, `evidence_ids`, and optional `numeric_claims: list[NumericClaim]` (`metric_key`, `value`) for Layer 1 Python tolerance checks.
  - Stage 4: `VerificationReport(passed, total_claims, verified_claims, verification_rate, failing_sides, issues)` + `HITLEscalationDecision`.
  - Stage 5: `FinalReport` containing `SingleTickerVerdict` or `HeadToHeadVerdict`, plus `degraded_sources`, `verification_summary`, and `telemetry`.
- **LangGraph `ResearchState` Reducers (Parallel-Safe):**
  - `merge_dicts` reducer on: `evidence_store`, `fundamentals_briefs`, `news_briefs`, `web_briefs`, and `debate_arguments` (so targeted retries overwrite only the failing side).
  - `operator.add` reducer on: `degraded_sources`.
  - Scalar fields: `mode`, `tickers`, `plan`, `retry_count`, `auto_approve`, `verification_report`, `final_report`.

### 7.3 Deferred Items
- **DeepEval Ticker List & Ablation Metrics:** Intentionally deferred until **Phase 4** (after core engine is working end-to-end).
