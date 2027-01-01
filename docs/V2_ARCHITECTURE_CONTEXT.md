# Capital Compass v2 — Architecture & Session Context

> **Purpose of this document:** Persistent high-level context for continuing development cleanly across sessions. For the phase-by-phase build checklist and exact next step, see [PLAN.md](../PLAN.md). For coding rules, see [AGENTS.md](../AGENTS.md).

---

## 1. Project Goal & Philosophy

- **Portfolio & Learning First:** Build a clean, readable, interview-ready multi-agent equity research platform where every file is small enough (~50–215 lines) to read and explain line by line.
- **No Overengineering:** Keep the impressive AI Engineering core (LangGraph parallel research, LangChain v1 `create_agent` + middleware, Bull vs Bear adversarial debate, Two-Layer Fact-Checker with targeted retries, HITL `interrupt()` + `AsyncPostgresSaver`, TensorZero gateway) while dropping unnecessary enterprise bloat (no Head-to-Head compare branching, no HITL #2 escalation, no SQLAlchemy/Alembic ORM, no Redis rate limiting, no Logfire, no snapshot record/replay).

---

## 2. Current Tech Stack & Decisions

| Area | Decision |
| :--- | :--- |
| **Research Scope** | **Single-Ticker Deep Dive** with automatic sector peer benchmarking (`yfinance` + Python-computed peer medians). |
| **Data Providers (Hybrid Pattern)** | • **`yfinance`** *(Deterministic Fetch → LLM Synthesis)* — 10 core metrics (`debtToEquity` normalized to ratio), 1Y OHLCV history, Python peer medians.<br>• **Finnhub** *(Deterministic Fetch → LLM Synthesis)* — Sector peers (`/stock/peers`) & 30d company news (`/company-news`), using `X-Finnhub-Token` header with bounded retries and graceful degradation.<br>• **Tavily** *(LangChain v1 `create_agent` ReAct loop)* — Bounded `web_search` tool + `ToolCallLimitMiddleware` (max 3 searches) + `ModelCallLimitMiddleware` + `ToolStrategy(ResearchBrief)`. |
| **Evidence Store & Grounding** | Run-scoped `dict[str, EvidenceItem]` keyed by ticker-prefixed IDs (`FIN-NVDA-PE`, `PEER-NVDA-MEDIAN-PE`, `NEWS-NVDA-01`, `WEB-NVDA-01`) powering Stage 4 citation verification and frontend clickable citation popovers. |
| **LLM Gateway** | **TensorZero** (`config/tensorzero.toml`) via OpenAI-compatible `/openai/v1` (`tensorzero::function_name::<fn>`). Two tiers (`fast_model`, `strong_model`) initially routed to OpenCode Go (`deepseek-v4.1-flash`), ready for 1-line `routing` swap to Google Gemini. |
| **Caching & Persistence** | **Docker Compose** running:<br>• **Redis 7** — Fail-open async TTL cache (`RedisCache`: 6h fundamentals/peers, 1h news/web).<br>• **PostgreSQL 16** — LangGraph `AsyncPostgresSaver` (checkpointing + HITL resume) + a simple `reports` table via `psycopg` (no Alembic/ORM). |
| **Observability** | **LangSmith** automatically enabled via `.env` (`get_settings()` exports `LANGSMITH_*` to `os.environ` when `LANGSMITH_TRACING=true`). |
| **Backend & Frontend** | • **Phase 4:** Minimal 1-file async FastAPI (`capital_compass/api.py`) with SSE streaming, HITL `/resume`, saved reports endpoints, and `/health`.<br>• **Phase 5:** Polished **React UI** (ticker input, history sidebar, live agent timeline showing retries, HITL peer-editor modal, 1Y price chart, peer table, Bull vs Bear cards with clickable citations).<br>• **Phase 6:** Lightweight evals revisited after the core app and UI are complete. |

---

## 3. LangGraph Multi-Agent Workflow (Single-Ticker + 1 HITL)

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

### Key LangGraph Design Notes
- **Stage 1 Split (`planner` → `plan_approval`):** `interrupt()` re-executes its node from line 1 on `Command(resume=...)`. Keeping Finnhub + Planner LLM I/O inside `planner_node` and isolating `interrupt(..., response_schema=HITLPlanDecision)` inside `plan_approval_node` prevents duplicate API/LLM calls on resume. `auto_approve=True` bypasses the interrupt.
- **Stage 2 Parallel Research (`fundamentals_node`, `news_node`, `web_research_node`):** 3 concurrent branches sharing `ResearchState` via `merge_dicts` (`evidence_store`) and `operator.add` (`degraded_sources`). Uses `functools.partial` in `StateGraph.add_node` (no custom factory wrappers).
- **Stage 3 Adversarial Debate (`bull_node`, `bear_node`):** Parallel Bull vs Bear returning `{"debate_arguments": {side: arg}}`. On targeted Stage 4 retries, only the failing side(s) re-run with exact `VerificationIssue` feedback + previous draft, overwriting only their key via `merge_dicts`.
- **Stage 4 Two-Layer Fact-Checker (`verifier.py`, `fact_checker.py`):**
  - Layer 1 (Python, 0 LLM cost): Verify every cited `evidence_id` exists in the Evidence Store (no `NumericClaim` extraction — keeps prompts clean and avoids scale-mismatch false retries).
  - Layer 2 (LLM Judge via `fast_model`): Audit each claim's facts, numbers, and framing against its cited evidence cards.
  - Routing via LangGraph `Command[Literal["bull", "bear", "synthesizer"]]`: pass → `synthesizer`; fail (`retry_count < 2`) → re-run ONLY `failing_sides`; unresolved at `retry_count >= 2` → drop unverified claims, append warning, proceed cleanly to `synthesizer`.
- **Stage 5 Senior Advisor Synthesizer & `builder.py` (`synthesizer.py`, `builder.py`):** Weighs verified Bull/Bear arguments + briefs + warnings to produce flat `FinalReport` (filtering out any invalid Evidence IDs), wired with `build_research_graph()` and pooled `postgres_checkpointer()` (`AsyncPostgresSaver`).

---

## 4. Current Progress Snapshot

- **Done:** Phases 1–4 and **Phase 5.1–5.3** (`frontend/`: Vite + React 19 + TypeScript + Tailwind v4 + Recharts in an editorial ivory-paper + obsidian-sidebar finance theme — `Sidebar`, visual multi-stage `AgentTimeline`, `HitlPlanModal`, `PriceChartAndPeers` with `1M/3M/6M/1Y` chart + peer table, and `ReportDashboard` with KPI strip, conviction ring, Bull/Bear debate cards, slide-over Evidence Store drawer, and Markdown export). Backend: **52 tests passing** (`uv run --no-sync pytest tests/unit/ -v`); Frontend: `npm run build` passes cleanly.
- **Next Step:** Complete **Phase 5 Verification** (full end-to-end browser run & any final UI polish), then **Phase 6** (lightweight evaluation script).
