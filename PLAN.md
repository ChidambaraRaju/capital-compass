# PLAN.md — Capital Compass v2 Phased Build Plan

> **Architecture Reference:** [docs/V2_ARCHITECTURE_CONTEXT.md](docs/V2_ARCHITECTURE_CONTEXT.md)  
> **Coding Guidelines:** [AGENTS.md](AGENTS.md)

Track progress by checking off steps (`[x]`) as each batch is implemented and verified.

---

## Target v2 Package Layout

```text
capital-compass/
├── AGENTS.md
├── PLAN.md
├── pyproject.toml                  # uv-managed dependencies (no v1 Streamlit/Groq/AlphaVantage)
├── .env.example
├── docker-compose.yml              # Redis, PostgreSQL, TensorZero Gateway
├── config/
│   └── tensorzero.toml             # fast_model & strong_model (OpenCode Go → Gemini swap)
├── capital_compass/
│   ├── __init__.py
│   ├── config.py                   # Pydantic Settings loading .env
│   ├── prompts.py                  # Centralized agent prompts
│   ├── llm.py                      # Thin ChatOpenAI wrapper pointing at TensorZero /openai/v1
│   ├── schemas/
│   │   ├── evidence.py             # EvidenceItem, SourceStatus
│   │   ├── research.py             # ResearchPlan, FundamentalsBrief, NewsBrief, WebResearchBrief
│   │   ├── debate.py               # Claim, NumericClaim, DebateArgument
│   │   ├── verification.py         # VerificationIssue, VerificationReport, HITL decisions
│   │   └── report.py               # SingleTickerVerdict, HeadToHeadVerdict, FinalReport
│   ├── data/
│   │   ├── cache.py                # Async Redis TTL cache
│   │   ├── snapshots.py            # Frozen snapshot record / replay
│   │   ├── evidence_store.py       # Helpers to register ticker-prefixed EvidenceItems
│   │   ├── yfinance_client.py      # Async yfinance fundamentals, 1Y OHLCV, peer median math
│   │   ├── finnhub_client.py       # Async Finnhub peers & company news
│   │   └── tavily_client.py        # Async Tavily search + bounded tool wrapper
│   ├── graph/
│   │   ├── state.py                # ResearchState TypedDict + merge_dicts / operator.add reducers
│   │   ├── verifier.py             # Layer 1 deterministic Python math/ID checks + Layer 2 LLM judge
│   │   ├── nodes/
│   │   │   ├── planner.py          # Stage 1 Planner + HITL #1 interrupt()
│   │   │   ├── research.py         # Stage 2 Fundamentals, News, and Agentic Web Research nodes
│   │   │   ├── debate.py           # Stage 3 Bull/Bear or Ticker A/B Advocate parallel round
│   │   │   ├── fact_checker.py     # Stage 4 Two-Layer Verifier + targeted retry + HITL #2
│   │   │   └── synthesizer.py      # Stage 5 Senior Advisor Synthesizer
│   │   └── builder.py              # StateGraph wiring, Send() fan-out, AsyncPostgresSaver
│   ├── db/                         # Phase 5: SQLAlchemy + Alembic report history
│   └── api/                        # Phase 5: Async FastAPI + SSE streaming + HITL /resume
├── evals/                          # Phase 4: DeepEval ablation suite on frozen snapshots
├── frontend/                       # Phase 6: React UI (built last)
└── tests/
    ├── unit/
    └── integration/
```

---

## Phase 1 — Foundation & Infrastructure

**Goal:** Clean v2 project skeleton, `uv` environment, Dockerized local infra (Redis, PostgreSQL, TensorZero), and a verified smoke test through TensorZero → OpenCode Go.

- [x] **1.1 Clean v1 leftovers & init v2 `pyproject.toml`**
  - Remove legacy v1 files (`main.py`, `requirements.txt`, old `capital_compass/` & `tests/` modules).
  - Configure `pyproject.toml` with Phase 1 core dependencies using `uv` (`pydantic`, `pydantic-settings`, `langchain`, `langchain-openai`, `langgraph`, `httpx`, `pytest`, `pytest-asyncio`).
- [x] **1.2 Environment & Settings (`config.py`, `.env.example`, `.gitignore`)**
  - Create typed `Settings` via `pydantic-settings` for `OPENCODE_GO_API_KEY`, `GEMINI_API_KEY`, `FINNHUB_API_KEY`, `TAVILY_API_KEY`, `TENSORZERO_BASE_URL`, `REDIS_URL`, `DATABASE_URL`, `LANGSMITH_API_KEY`, `LOGFIRE_TOKEN`.
- [x] **1.3 TensorZero Gateway Config (`config/tensorzero.toml`)**
  - Define two logical model tiers (`fast_model`, `strong_model`) initially routed to OpenCode Go (`deepseek-v4.1-flash` via `type = "openai"`, `api_base = "https://opencode.ai/inference/go/openai/v1"`).
  - Pre-wire `google_ai_studio_gemini` providers for 1-line `routing` swap later.
  - Define the 5 functions: `planner`, `research_analyst`, `debate_advocate`, `fact_checker_judge`, `senior_synthesizer`.
- [x] **1.4 Local Docker Stack (`docker-compose.yml`)**
  - Services: `postgres` (PostgreSQL 16), `redis` (Redis 7), and `tensorzero-gateway` mounting `config/tensorzero.toml`.
- [x] **1.5 LLM Client Wrapper (`capital_compass/llm.py`)**
  - Thin helper returning `ChatOpenAI` pointed at TensorZero's `/openai/v1` endpoint (`tensorzero::function_name::<fn>`).
- [x] **Phase 1 Verification:**
  - `docker compose up -d` starts Postgres, Redis, and TensorZero cleanly.
  - `uv run pytest` passes config + TensorZero health/smoke test (including a structured Pydantic output test).

---

## Phase 2 — Pydantic Schemas, Data Layer & Evidence Store

**Goal:** Typed schemas for all 5 stages, resilient async data clients (`yfinance`, Finnhub, Tavily), Redis TTL cache, deterministic Evidence Store registration, and Snapshot record/replay.

- [x] **2.1 Core Pydantic Schemas (`capital_compass/schemas/`)**
  - `evidence.py` (`EvidenceItem`, `SourceStatus`), `research.py`, `debate.py`, `verification.py`, `report.py`.
- [x] **2.2 Redis TTL Cache & Snapshot Record/Replay (`capital_compass/data/cache.py`, `snapshots.py`)**
  - Async Redis wrapper serializing/deserializing Pydantic models with configurable TTLs (6h fundamentals, 1h news/web).
  - Record/replay mode (`LIVE | RECORD | REPLAY`) saving JSON snapshots for reproducible testing & Phase 4 evals.
- [x] **2.3 Deterministic Data Clients (`yfinance_client.py`, `finnhub_client.py`)**
  - Async `yfinance` client (fundamentals, ratios, balance sheet, 1Y OHLCV) + plain Python peer-median calculator.
  - Async `httpx` Finnhub client (`/stock/peers`, `/company-news`) with timeouts, retries, and graceful `SourceStatus(status="degraded")` fallback.
- [x] **2.4 Tavily Client & Evidence Store Helpers (`tavily_client.py`, `evidence_store.py`)**
  - Async Tavily search wrapper with Redis cache and automatic `WEB-{TICKER}-XX` Evidence Store registration.
  - Deterministic Evidence ID builders (`FIN-{TICKER}-*`, `PEER-{TICKER}-*`, `NEWS-{TICKER}-*`, `WEB-{TICKER}-*`).
- [x] **Phase 2 Verification:**
  - Unit tests for all Pydantic schemas, peer-median math, cache hit/miss, snapshot replay, and graceful degradation when an API fails (`uv run pytest tests/unit/`).

---

## Phase 3 — LangGraph Multi-Agent Engine

**Goal:** Complete end-to-end async LangGraph workflow supporting both **Single-Ticker** and **Head-to-Head** modes, `AsyncPostgresSaver` checkpointing, both HITL `interrupt()` gates, and Two-Layer Fact-Checking with targeted retries. *(Consult local `docs-langchain` & `reference-langchain` MCP servers before implementing each LangGraph API.)*

- [ ] **3.1 State, Reducers & Prompts (`graph/state.py`, `prompts.py`)**
  - `ResearchState` `TypedDict` with `merge_dicts` and `operator.add` reducers.
  - Centralized system/user prompts for all agents in `prompts.py`.
- [ ] **3.2 Stage 1: Planner + HITL #1 (`graph/nodes/planner.py`)**
  - Validate ticker(s), fetch suggested peers via Finnhub, build `ResearchPlan`.
  - `interrupt()` for peer approval/editing & custom focus question (skippable via `auto_approve=True`).
- [ ] **3.3 Stage 2: Parallel Research Block (`graph/nodes/research.py`)**
  - `Send()` fan-out spawning 3 branches per ticker (3 in Single mode, 6 in Compare mode):
    - Fundamentals & Peers (deterministic fetch + LLM synthesis)
    - News & Sentiment (deterministic fetch + LLM synthesis)
    - Web Research (bounded agentic Tavily tool loop, max 3 searches)
- [ ] **3.4 Stage 3: Adversarial Debate (`graph/nodes/debate.py`)**
  - 1 parallel round: `Bull` vs `Bear` (Single mode) or `Ticker A Advocate` vs `Ticker B Advocate` (Compare mode), citing `evidence_ids` + `numeric_claims`.
- [ ] **3.5 Stage 4: Two-Layer Fact-Checker + Retry Loop + HITL #2 (`graph/verifier.py`, `graph/nodes/fact_checker.py`)**
  - Layer 1 (deterministic Python): verify every `evidence_id` exists + numeric tolerance check against raw `yfinance` values.
  - Layer 2 (LLM Judge via `fast_model`): check qualitative claims against cited Evidence Store snippets.
  - Conditional routing: pass → Stage 5; fail (`retry_count < 2`) → targeted retry of **only** failing debate side(s); unresolved at `retry_count >= 2` or degraded source → HITL #2 `interrupt()` (auto-drop/flag in `auto_approve=True`).
- [ ] **3.6 Stage 5: Senior Advisor Synthesizer & Graph Builder (`graph/nodes/synthesizer.py`, `graph/builder.py`)**
  - Produce `FinalReport` (`SingleTickerVerdict` or `HeadToHeadVerdict`) with degraded-source warnings.
  - Wire full graph with `AsyncPostgresSaver` checkpointing.
- [ ] **Phase 3 Verification:**
  - Unit tests for Layer 1 verifier math/ID checks and routing logic.
  - Integration tests with mocked/replayed snapshots covering Single-Ticker, Head-to-Head, HITL #1 resume, targeted debate retry, and HITL #2 escalation (`uv run pytest`).

---

## Phase 4 — Observability & DeepEval Benchmark

**Goal:** Full tracing/cost visibility and a reproducible ablation benchmark on frozen market snapshots.

- [ ] **4.1 Observability Wiring**
  - Instrument FastAPI/LangGraph/HTTP calls with **Pydantic Logfire** + **LangSmith** tracing alongside TensorZero gateway telemetry (per-node latency, tokens, retry counts, verification rate).
- [ ] **4.2 Finalize DeepEval Suite & Frozen Snapshots**
  - Lock down the 15–20 ticker list (Single + Compare) and record frozen snapshots (`RECORD` mode).
- [ ] **4.3 3-Arm Ablation Benchmark (`evals/`)**
  - Run `Single-Agent Baseline` vs `Multi-Agent (No Verifier)` vs `Multi-Agent + Two-Layer Verifier` in `REPLAY` + `auto_approve=True` mode.
  - Measure deterministic citation/numeric accuracy + DeepEval faithfulness/hallucination/synthesis rubrics and save comparison report.
- [ ] **Phase 4 Verification:**
  - Traces visible in Logfire & LangSmith; ablation summary table generated reproducibly from frozen snapshots.

---

## Phase 5 — Async FastAPI Backend

**Goal:** Production-ready REST + SSE API exposing the LangGraph engine, HITL resume flows, Redis rate limiting, and PostgreSQL report history.

- [ ] **5.1 PostgreSQL Report Persistence (`capital_compass/db/`)**
  - SQLAlchemy async models + Alembic migrations for saved research runs and reports.
- [ ] **5.2 Core Endpoints & SSE Streaming (`capital_compass/api/`)**
  - `POST /api/research/start` (starts run, streams live node progress & HITL interrupt payloads via SSE).
  - `POST /api/research/{thread_id}/resume` (resumes HITL #1 or HITL #2 via LangGraph `Command(resume=...)`).
  - `GET /api/reports` & `GET /api/reports/{id}` (saved report history + Markdown/PDF export).
  - `GET /api/health` (checks Postgres, Redis, TensorZero).
- [ ] **5.3 Redis Rate Limiting & Error Handling**
  - Per-IP rate limiting middleware using Redis and structured error responses.
- [ ] **Phase 5 Verification:**
  - FastAPI `TestClient` / `httpx.AsyncClient` integration tests for SSE stream, HITL resume, rate limiting, and report persistence (`uv run pytest`).

---

## Phase 6 — React Frontend (Built Last)

**Goal:** Polished, interactive web UI consuming the FastAPI SSE stream, HITL modals, charts, and cited report dashboard.

- [ ] **6.1 App Shell, Mode Toggle & History Sidebar**
  - Single-Ticker vs Head-to-Head input form, ticker autocomplete, peer chips, and saved reports sidebar.
- [ ] **6.2 Live SSE Execution & HITL Modals**
  - Real-time node status timeline (showing targeted fact-checker retries live).
  - Interactive modals for HITL #1 (edit peers / custom focus question) and HITL #2 (escalation action).
- [ ] **6.3 Final Report Dashboard**
  - Verdict & Confidence header + telemetry pill (latency, verification rate, tokens).
  - 1Y interactive price chart (single or normalized `%` compare overlay) + peer comparison table.
  - Side-by-side Bull/Bear (or A vs B) cards with clickable `[1]` Evidence Store citation popovers + Markdown/PDF export.
- [ ] **Phase 6 Verification:**
  - Full end-to-end manual run in browser for both Single-Ticker and Head-to-Head modes, including HITL #1 peer edit and report reload from history.
