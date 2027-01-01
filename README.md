<p align="center">
  <img src="assets/logo.png" alt="Capital Compass Logo" width="460">
</p>

<h1 align="center">Capital Compass v2 🧭</h1>

<p align="center">
  <strong>A multi-agent equity research and verification platform built with LangGraph, LangChain v1, TensorZero, Redis, PostgreSQL, FastAPI, and React.</strong>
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

**Capital Compass v2** is a clean, readable multi-agent equity research platform that runs a **Single-Ticker Deep Dive** with automatic sector peer benchmarking, Human-in-the-Loop plan approval, parallel specialist research, Bull vs. Bear adversarial debate, and Two-Layer Fact-Checking with targeted retries.

> **Current Status:** Phases 1–5 implemented (**52 backend tests passing**, React production build verified). Ready for end-to-end browser verification & Phase 6 evals. See [`PLAN.md`](PLAN.md) for the live checklist.

---

## System Architecture

```mermaid
flowchart LR
    USER["User (React UI)"]
    API["1-File FastAPI<br/>SSE Streaming + Redis + Postgres"]
    TZ["TensorZero<br/>LLM Gateway"]

    subgraph GRAPH["LangGraph Multi-Agent Engine (AsyncPostgresSaver)"]
        P["1a. Planner<br/>Validate ticker & fetch peers"]
        HITL{{"1b. Plan Approval<br/>interrupt(): Edit Peers / Focus"}}
        R["2. Parallel Research<br/>Fundamentals, News, Web (create_agent)"]
        D["3. Parallel Debate<br/>Bull vs Bear"]
        V["4. Two-Layer Fact-Checker<br/>Python ID Check + LLM Judge"]
        S["5. Senior Synthesizer<br/>Cited Verdict & Memo"]

        P --> HITL --> R --> D --> V
        V -->|"Targeted retry (max 2x)"| D
        V -->|"Verified (or auto-flag at max retries)"| S
    end

    USER <-->|"SSE Progress + HITL Resume"| API
    API <--> GRAPH
    GRAPH <--> TZ
```

---

## Key Architectural Highlights

- **Hybrid Workflow + Agent Pattern:**
  - **Deterministic Fetch → LLM Synthesis** for `yfinance` fundamentals/peer medians (`fundamentals_node`) and Finnhub company news (`news_node`).
  - **LangChain v1 `create_agent` ReAct Loop** for open-ended web research (`web_research_node`) using `ToolCallLimitMiddleware` (max 3 Tavily searches), `ModelCallLimitMiddleware`, and `ToolStrategy(ResearchBrief)`.
- **Evidence Store & Citation Grounding:** Every fetched fact receives a short, ticker-prefixed Evidence ID (`FIN-NVDA-PE`, `PEER-NVDA-MEDIAN-PE`, `NEWS-NVDA-01`, `WEB-NVDA-01`) used for Stage 4 citation verification and frontend clickable citations.
- **HITL Without Duplicate I/O:** Stage 1 separates `planner_node` (Finnhub + LLM) from `plan_approval_node` (`interrupt(..., response_schema=HITLPlanDecision)`) so resuming never re-fetches peers or re-runs the LLM.
- **Fail-Open Redis Cache & Graceful Degradation:** Async Redis TTL caching (`6h` fundamentals/peers, `1h` news/web) that fails open if Redis is down, plus structured `SourceStatus` degradation instead of crashing runs.
- **Config-Driven LLM Gateway (`TensorZero`):** Routes `fast_model` and `strong_model` tiers through `config/tensorzero.toml` for a 1-line swap between OpenCode Go and Google Gemini.

---

## Build Roadmap

| Phase | Scope | Status |
| :--- | :--- | :---: |
| **Phase 1** | Foundation, `uv` setup, Docker Compose (Postgres, Redis, TensorZero), LLM gateway wrapper | ✅ Done |
| **Phase 2** | Flat Pydantic schemas, fail-open Redis cache, `yfinance`/`Finnhub`/`Tavily` clients, Evidence Store | ✅ Done |
| **Phase 3** | LangGraph Multi-Agent Engine (`state`, `planner` + HITL, parallel `research`, `debate`, `fact_checker`, `synthesizer`, `builder` + `AsyncPostgresSaver`) | ✅ Done |
| **Phase 4** | Minimal 1-file FastAPI backend (`api.py`: SSE streaming, `/resume`, Postgres report history, `/health`) | ✅ Done |
| **Phase 5** | Polished React UI (ticker input, history sidebar, live SSE timeline, HITL peer modal, 1Y chart, peer table, Bull/Bear citation cards) | 🚧 Ready for Browser Verification |
| **Phase 6** | Lightweight evaluations (revisited after core app & UI) | 📋 Deferred |

For architecture notes and the detailed build checklist, see [`docs/V2_ARCHITECTURE_CONTEXT.md`](docs/V2_ARCHITECTURE_CONTEXT.md) and [`PLAN.md`](PLAN.md).

---

## Local Setup & Testing

### Prerequisites
- Python **3.13+**, [`uv`](https://docs.astral.sh/uv/), **Node.js 22+**, and Docker Desktop

### 1. Install Dependencies & Configure `.env`
```bash
git clone https://github.com/ChidambaraRaju/capital-compass.git
cd capital-compass
uv sync
cp .env.example .env
cd frontend && npm install && cd ..
```

### 2. Start Local Infrastructure, Backend & React UI
```bash
# 1. Start Postgres, Redis, and TensorZero Gateway
docker compose up -d

# 2. Start FastAPI backend (http://localhost:8000)
uv run python -m capital_compass.api

# 3. Start React frontend (http://localhost:5173)
cd frontend && npm run dev
```

### 3. Run Tests
```bash
# Fast offline unit tests (no Docker or API keys required)
uv run pytest tests/unit/ -v

# Live integration smoke test (requires running Docker stack + API keys in .env)
uv run pytest tests/integration/ -m live -v
```

---

## License

Distributed under the **MIT License**. See [`LICENSE`](LICENSE) for details.
