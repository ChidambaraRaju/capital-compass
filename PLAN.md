# PLAN.md — Capital Compass v2 Phased Build Plan

> **Coding Guidelines:** [AGENTS.md](AGENTS.md)

A lean, interview-ready multi-agent equity research platform built with **LangGraph**, **TensorZero**, **FastAPI**, **PostgreSQL**, **Redis**, and **React**.

Track progress by checking off steps (`[x]`) as each batch is implemented and verified.

---

## Package Layout

```text
capital-compass/
├── AGENTS.md
├── PLAN.md
├── pyproject.toml                  # uv-managed dependencies
├── .env.example
├── docker-compose.yml              # PostgreSQL, Redis, TensorZero Gateway
├── config/
│   └── tensorzero.toml             # fast_model & strong_model (OpenCode Go → Gemini swap)
├── capital_compass/
│   ├── __init__.py
│   ├── config.py                   # Pydantic Settings loading .env
│   ├── llm.py                      # Thin ChatOpenAI wrapper pointing at TensorZero /openai/v1
│   ├── schemas.py                  # Flat Pydantic v2 models (Single-Ticker, Stages 1-5)
│   ├── prompts.py                  # Centralized agent prompts
│   ├── data/
│   │   ├── cache.py                # Fail-open async Redis TTL cache
│   │   ├── evidence_store.py       # Deterministic Evidence ID builders (FIN-, PEER-, NEWS-, WEB-)
│   │   ├── yfinance_client.py      # Async yfinance fundamentals, 1Y OHLCV, peer median math
│   │   ├── finnhub_client.py       # Async Finnhub peers & company news
│   │   └── tavily_client.py        # Async Tavily search + bounded tool wrapper (max 3 calls)
│   ├── graph/
│   │   ├── state.py                # ResearchState TypedDict + merge_dicts / operator.add reducers
│   │   ├── verifier.py             # Layer 1 Python ID checks + Layer 2 LLM grounding judge
│   │   ├── nodes/
│   │   │   ├── planner.py          # Stage 1 Planner + HITL #1 Plan Approval interrupt()
│   │   │   ├── research.py         # Stage 2 Fundamentals, News, and bounded Web Research nodes
│   │   │   ├── debate.py           # Stage 3 Parallel Bull vs Bear debate nodes
│   │   │   ├── fact_checker.py     # Stage 4 Two-Layer Verifier + targeted retry / auto-flag
│   │   │   └── synthesizer.py      # Stage 5 Senior Advisor Synthesizer -> FinalReport
│   │   └── builder.py              # StateGraph wiring + AsyncPostgresSaver
│   └── api.py                      # Phase 4: 1-file FastAPI (SSE, /resume, Postgres reports)
├── frontend/                       # Phase 5: Polished React UI
└── tests/
    ├── unit/
    └── integration/
```

---

## Phase 1 — Foundation & Infrastructure

- [x] **1.1 Clean v1 leftovers & init v2 `pyproject.toml`**
- [x] **1.2 Environment & Settings (`config.py`, `.env.example`, `.gitignore`)**
- [x] **1.3 TensorZero Gateway Config (`config/tensorzero.toml`)**
- [x] **1.4 Local Docker Stack (`docker-compose.yml` — Postgres, Redis, TensorZero)**
- [x] **1.5 LLM Client Wrapper (`capital_compass/llm.py`)**
- [x] **Phase 1 Verification:** Docker stack starts cleanly; `uv run pytest` passes config + live TensorZero smoke test.

---

## Phase 2 — Pydantic Schemas, Data Layer & Evidence Store

- [x] **2.1 Core Pydantic Schemas (`capital_compass/schemas.py`)** — Flat Single-Ticker models for Evidence Store and Stages 1–5.
- [x] **2.2 Redis TTL Cache (`capital_compass/data/cache.py`)** — Fail-open async Redis cache for typed Pydantic outputs (6h fundamentals, 1h news/web).
- [x] **2.3 Market Data Clients (`yfinance_client.py`, `finnhub_client.py`)** — Async fundamentals, 1Y OHLCV, Python peer medians, sector peers, and news with graceful `SourceStatus` degradation.
- [x] **2.4 Tavily Client & Evidence Store (`tavily_client.py`, `evidence_store.py`)** — Bounded `web_search` tool (max 3 calls) + ticker-prefixed Evidence ID builders.
- [x] **Phase 2 Verification:** Unit tests pass for schemas, peer-median math, Redis cache, and graceful API degradation (`uv run pytest tests/unit/`).

---

## Phase 3 — LangGraph Multi-Agent Engine

**Goal:** Clean, readable Single-Ticker multi-agent workflow with `AsyncPostgresSaver` checkpointing, 1 HITL `interrupt()` (Plan Approval), parallel research, Bull vs Bear debate, and Two-Layer Fact-Checking with targeted retries. *(LangSmith tracing works out-of-the-box via `.env`.)*

```text
START → planner → plan_approval (HITL interrupt)
                    ├── cancelled ──► END
                    └── approved ───► [fundamentals, news, web_research]  (parallel)
                                                │
                                          [bull, bear]                    (parallel)
                                                │
                                          fact_checker (Layer 1 Python + Layer 2 LLM)
                                                ├── fail & retry < 2 ──► failing side(s) only
                                                └── pass / max retries ─► synthesizer ──► END
```

- [x] **3.1 State, Reducers & Prompts (`graph/state.py`, `prompts.py`)**
  - Single-ticker `ResearchState` with `merge_dicts` and `operator.add` reducers; clean centralized prompts.
- [x] **3.2 Stage 1: Planner + HITL Plan Approval (`graph/nodes/planner.py`)**
  - Validate ticker, fetch suggested peers via Finnhub, generate focus areas, and pause via `interrupt()` for peer approval/editing + optional custom question (skippable via `auto_approve=True`).
- [x] **3.3 Stage 2: Parallel Research Nodes (`graph/nodes/research.py`)**
  - 3 parallel specialist nodes sharing `ResearchState`:
    - `fundamentals_node` (deterministic `yfinance` fetch + peer medians + LLM synthesis)
    - `news_node` (deterministic Finnhub news fetch + LLM synthesis)
    - `web_research_node` (bounded agentic Tavily tool loop, max 3 searches)
- [x] **3.4 Stage 3: Adversarial Debate (`graph/nodes/debate.py`)**
  - Parallel `bull_node` and `bear_node` citing `evidence_ids` (accepting targeted retry feedback from Stage 4).
- [x] **3.5 Stage 4: Two-Layer Fact-Checker (`graph/verifier.py`, `graph/nodes/fact_checker.py`)**
  - Layer 1 (deterministic Python): verify every cited `evidence_id` exists in the Evidence Store (and every claim has at least one citation).
  - Layer 2 (LLM judge via `fast_model`): audit each claim's facts, numbers, and framing against its cited snippets.
  - Conditional routing: pass → `synthesizer`; fail (`retry_count < 2`) → re-run **only** failing side(s); unresolved at `retry_count >= 2` → drop/flag unverified claims with a warning and proceed to `synthesizer`.
- [x] **3.6 Stage 5: Senior Advisor Synthesizer & Graph Builder (`graph/nodes/synthesizer.py`, `graph/builder.py`)**
  - Produce `FinalReport` (`Invest` / `Hold` / `Avoid`, confidence, summaries, key drivers/risks, warnings).
  - Wire full `StateGraph` with `AsyncPostgresSaver` checkpointing.
- [x] **Phase 3 Verification:**
  - Unit tests for Layer 1 ID checks and every node; end-to-end mocked graph tests covering HITL resume, targeted retry, and max-retry auto-drop (`uv run pytest`).

---

## Phase 4 — Minimal 1-File FastAPI Backend

**Goal:** Single-file async FastAPI server (`capital_compass/api.py`) streaming live LangGraph progress via SSE, resuming HITL interrupts, and persisting saved reports in PostgreSQL (plain `psycopg`, no Alembic/ORM or rate-limiting overhead).

- [x] **4.1 Report Persistence & Endpoints (`capital_compass/api.py`)**
  - Auto-created `reports` table in Postgres via `psycopg`.
  - `POST /api/research/start` (streams live node progress + HITL interrupt payload via SSE).
  - `POST /api/research/{thread_id}/resume` (resumes HITL via `Command(resume=...)` and streams remaining nodes to final report).
  - `GET /api/reports` & `GET /api/reports/{id}` (saved report history).
  - `GET /api/health` (checks Postgres, Redis, TensorZero).
- [x] **Phase 4 Verification:** FastAPI integration tests for SSE stream, HITL resume, and report history (`uv run pytest`).

---

## Phase 5 — Polished React Frontend

**Goal:** Clean, showcase-ready React UI consuming the FastAPI SSE stream, HITL peer-editor modal, interactive charts, and cited report dashboard.

- [x] **5.1 App Shell, Ticker Input & Saved Reports Sidebar**
- [x] **5.2 Live SSE Agent Timeline & HITL Peer Approval Modal**
  - Live per-agent status (including visible Fact-Checker retries) + interactive modal to edit peer chips and add a custom question.
- [x] **5.3 Final Report Dashboard**
  - Editorial masthead with Verdict stamp, SVG Conviction ring, verification rate pill, and degraded-source/dropped-claim warnings.
  - 6-tile Financial KPI strip + interactive price chart (`1M / 3M / 6M / 1Y`) + peer comparison table.
  - Side-by-side Bull vs Bear cards with human-readable clickable citations, right-hand slide-over Evidence Store drawer (with category filters), and Markdown export.
- [ ] **Phase 5 Verification:** End-to-end manual run in browser (start → edit peers in HITL modal → live retries/verdict → reload saved report from history).

---

## Phase 6 — Evaluations (Deferred to the End)

- [ ] Revisit lightweight evaluation script once the core engine, API, and React UI are complete.
