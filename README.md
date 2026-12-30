<p align="center">
  <img src="assets/logo.png" alt="Capital Compass Logo" width="460">
</p>

<h1 align="center">Capital Compass v2 🧭</h1>

<p align="center">
  <strong>A multi-agent equity research and verification platform built with LangGraph, TensorZero, Redis, PostgreSQL, and FastAPI.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.13+">
  <img src="https://img.shields.io/badge/LangGraph-Multi--Agent-FF6F00?style=for-the-badge" alt="LangGraph">
  <img src="https://img.shields.io/badge/TensorZero-LLM%20Gateway-6366F1?style=for-the-badge" alt="TensorZero">
  <img src="https://img.shields.io/badge/uv-Managed-DE5FE9?style=for-the-badge" alt="uv">
  <img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" alt="MIT License">
</p>

---

## Overview

**Capital Compass v2** is a ground-up rebuild of Capital Compass into a production-style, multi-agent equity research platform supporting two modes:

1. **Single-Ticker Deep Dive** — fundamentals, automatic sector peer benchmarking, recent news sentiment, targeted web research, Bull vs. Bear adversarial debate, fact-checking, and a structured `Invest / Hold / Avoid` verdict.
2. **Head-to-Head Peer Comparison** (e.g., `NVDA` vs `AMD`) — parallel research across both tickers, Advocate A vs. Advocate B debate, dimension-by-dimension comparison, and an evidence-cited winner verdict.

> **Status:** **Phases 1 & 2 complete; Phase 3 in progress** (Batch 3.1 state, reducers, and centralized prompts done). See the [Build Roadmap](#build-roadmap) and [`PLAN.md`](PLAN.md) for full progress.

---

## System Architecture

```mermaid
flowchart LR
    USER["User (React UI)<br/>Single or Head-to-Head"]
    API["FastAPI Backend<br/>SSE Streaming + Redis + Postgres"]
    TZ["TensorZero<br/>LLM Gateway"]

    subgraph GRAPH["LangGraph Multi-Agent Engine (AsyncPostgresSaver)"]
        P["1. Planner<br/>Validate tickers & peers"]
        HITL1{{"HITL #1: interrupt()<br/>Approve / Edit Peers"}}
        R["2. Parallel Research<br/>Fundamentals + Peers, News, Web"]
        D["3. Adversarial Debate<br/>Bull vs Bear / A vs B"]
        V["4. Two-Layer Fact-Checker<br/>Python Math/ID + LLM Judge"]
        HITL2{{"HITL #2: interrupt()<br/>Exception Escalation"}}
        S["5. Senior Synthesizer<br/>Cited Verdict & Memo"]

        P --> HITL1 --> R --> D --> V
        V -->|"Targeted retry (max 2x)"| D
        V -->|"Verified"| S
        V -->|"Unresolved / degraded"| HITL2 --> S
    end

    USER <-->|"SSE Progress + HITL Resume"| API
    API <--> GRAPH
    GRAPH <--> TZ
```

---

## Key Architectural Highlights

- **Hybrid Deterministic + Agentic Data Layer:**
  - **`yfinance` (`YFinanceClient`)** — deterministic extraction of 10 core financial metrics, 1Y OHLCV history, and plain-Python peer median & 1Y return calculations (no LLM math).
  - **Finnhub (`FinnhubClient`)** — async HTTP client for `/stock/peers` and `/company-news` with bounded exponential-backoff retries on transient errors (`429`/`5xx`).
  - **Tavily (`TavilyClient` via `langchain-tavily`)** — official LangChain `TavilySearch` wrapped in a bounded `@tool` enforcing a hard **max-3-search budget** per run.
- **Evidence Store & Citation Grounding:** Every fetched fact is deterministically registered under a short, ticker-prefixed ID (`FIN-NVDA-PE`, `PEER-NVDA-MEDIAN-PE`, `NEWS-NVDA-01`, `WEB-NVDA-01`) with raw `numeric_value` preserved for Stage 4 Layer 1 numeric verification.
- **Fail-Open Redis Cache + Frozen Snapshots:**
  - **`LIVE` mode (default):** Async Redis TTL cache (`6h` fundamentals/peers, `1h` news/web) that fails open to live fetches if Redis is unavailable.
  - **`RECORD` / `REPLAY` mode:** Saves and replays frozen JSON market snapshots on disk for fast offline integration tests and reproducible DeepEval ablation benchmarks.
- **Graceful Degradation:** External API timeouts or failures return a structured `SourceStatus(status="degraded" | "failed")` instead of crashing the pipeline.
- **Config-Driven LLM Gateway (`TensorZero`):** Routes `fast_model` and `strong_model` tiers through `config/tensorzero.toml` so switching providers (OpenCode Go → Google Gemini API) is a 1-line config change.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Language & Tooling** | Python 3.13+, `uv`, `pytest`, `pytest-asyncio` |
| **Schemas & Settings** | Pydantic v2 (`TypeAdapter`), `pydantic-settings` |
| **Orchestration** | LangGraph (async, `Send()` fan-out, `interrupt()`, `AsyncPostgresSaver`) |
| **LLM Gateway** | TensorZero (`/openai/v1` via `langchain-openai`) |
| **Market & Web Data** | `yfinance`, Finnhub (`httpx`), Tavily (`langchain-tavily`) |
| **Caching & Storage** | Redis 7 (`redis.asyncio`), PostgreSQL 16 (Docker Compose) |
| **Observability & Evals** | Pydantic Logfire, LangSmith, DeepEval *(Phase 4)* |
| **API & Frontend** | Async FastAPI + SSE streaming *(Phase 5)*, React UI *(Phase 6)* |

---

## Build Roadmap

| Phase | Scope | Status |
| :--- | :--- | :---: |
| **Phase 1** | Foundation, `uv` setup, Docker Compose (Postgres, Redis, TensorZero), LLM client smoke test | ✅ Done |
| **Phase 2** | Core Pydantic schemas, fail-open Redis cache, Snapshot record/replay, `yfinance`/`Finnhub`/`Tavily` clients, Evidence Store | ✅ Done |
| **Phase 3** | LangGraph Multi-Agent Engine (Planner + HITL #1, Parallel Research, Debate, Two-Layer Fact-Checker + HITL #2, Synthesizer) | 🚧 In Progress (3.1 done) |
| **Phase 4** | Logfire + LangSmith observability & 3-arm DeepEval ablation benchmark on frozen snapshots | 📋 Planned |
| **Phase 5** | Async FastAPI backend, SSE streaming, HITL `/resume`, Redis rate limiting, Postgres report history | 📋 Planned |
| **Phase 6** | React Frontend (Single/Compare dashboard, live SSE progress, HITL modals, 1Y charts, clickable citations) | 📋 Planned |

For detailed architecture notes and checklist tracking, see [`docs/V2_ARCHITECTURE_CONTEXT.md`](docs/V2_ARCHITECTURE_CONTEXT.md) and [`PLAN.md`](PLAN.md).

---

## Project Structure

```text
capital-compass/
├── AGENTS.md
├── PLAN.md
├── pyproject.toml
├── docker-compose.yml                  # PostgreSQL 16, Redis 7, TensorZero Gateway
├── config/
│   └── tensorzero.toml                 # fast_model & strong_model gateway routing
├── docs/
│   └── V2_ARCHITECTURE_CONTEXT.md      # Architecture & design decisions
├── capital_compass/
│   ├── config.py                       # Typed Pydantic Settings (.env)
│   ├── llm.py                          # ChatOpenAI wrapper -> TensorZero /openai/v1
│   ├── prompts.py                      # Centralized Stage 1-5 agent prompts
│   ├── schemas.py                      # Flat Pydantic v2 models for all 5 stages
│   ├── data/                           # Async data layer, caching, snapshots & Evidence Store
│   │   ├── cache.py
│   │   ├── snapshots.py
│   │   ├── yfinance_client.py
│   │   ├── finnhub_client.py
│   │   ├── tavily_client.py
│   │   └── evidence_store.py
│   └── graph/                          # LangGraph multi-agent engine (Phase 3)
│       └── state.py                    # ResearchState, worker states & parallel-safe reducers
└── tests/
    ├── unit/                           # Fast offline unit tests
    └── integration/                    # Live TensorZero / Docker smoke tests
```

---

## Local Setup & Testing

### Prerequisites
- Python **3.13+**
- [`uv`](https://docs.astral.sh/uv/)
- Docker Desktop (for local PostgreSQL, Redis, and TensorZero)

### 1. Install Dependencies
```bash
git clone https://github.com/ChidambaraRaju/capital-compass.git
cd capital-compass
uv sync
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your API keys:
```bash
cp .env.example .env
```

Key variables:
- `OPENCODE_GO_API_KEY` (or `GEMINI_API_KEY`) — used by TensorZero Gateway
- `FINNHUB_API_KEY` — sector peers & company news
- `TAVILY_API_KEY` — web research search tool
- `DATA_MODE` — `live` (default), `record`, or `replay`

### 3. Start Local Infrastructure
```bash
docker compose up -d
```

### 4. Run Tests
```bash
# Fast offline unit tests (no Docker or API keys required)
uv run pytest tests/unit/ -v

# Live integration tests (requires running Docker stack + API keys in .env)
uv run pytest tests/integration/ -m live -v
```

---

## License

Distributed under the **MIT License**. See [`LICENSE`](LICENSE) for details.
