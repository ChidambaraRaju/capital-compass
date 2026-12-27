# AGENTS.md — Capital Compass v2 Coding Guidelines

Follow these rules on every change in this repository. For architecture and stack decisions, see `docs/V2_ARCHITECTURE_CONTEXT.md`; for the phase-by-phase build checklist, see `PLAN.md`.

1. **Portfolio & Learning First:** The owner will read **every single line of code** written in this project and ask questions along the way. Write code as if someone is reading it closely to understand and explain it in interviews.
2. **Do Not Overcomplicate or Overengineer:**
   - Avoid unnecessary design patterns, deep inheritance hierarchies, generic factory wrappers, or premature abstractions.
   - Prefer plain functions, clear Pydantic models, and straightforward control flow over "clever" code.
   - Only add dependencies and files that directly serve the current phase.
3. **Keep Code Clean and Readable:**
   - Use descriptive names for files, functions, graph nodes, and state fields.
   - Keep functions small and focused on one clear job.
   - Add brief, helpful comments only where business logic or LangGraph mechanics (e.g., `Send`, `interrupt`, reducers) aren't immediately obvious.
4. **Incremental Delivery:**
   - Work phase-by-phase according to `PLAN.md` (and check off steps as they are verified).
   - Keep each step testable and runnable before moving to the next.
5. **Config-Driven Provider Switching:**
   - Never hardcode provider-specific logic inside agents. Keep model configuration in `tensorzero.toml` and `.env` so switching from OpenCode Go to Google Gemini requires minimal config changes.
6. **Deterministic Math & Guardrails in Python:**
   - Keep financial arithmetic (peer medians, ratio calculations, Layer 1 numeric tolerance checks), evidence ID verification, and hard HITL escalation triggers (`retry_count >= 2`, degraded data sources) in plain, unit-testable Python functions—never rely solely on an LLM for math or safety gates.
7. **Strict Schemas & No Silent Failures:**
   - Every agent node must return a typed Pydantic model, and errors must be surfaced clearly—never swallow exceptions with bare `except: pass`.
8. **Keep Prompts Readable & Centralized:**
   - Store agent prompts cleanly in a dedicated `prompts.py` module rather than scattering long prompt strings across node functions.
9. **No Secrets in Code:**
   - Load all keys and connection strings from `.env` via `config.py`. Never hardcode credentials, and always keep `.env.example` up to date when adding new environment variables.
10. **Small Batches & Brief Walkthroughs:**
    - Build in small, reviewable batches and briefly explain what each new/changed file does so the owner can inspect the code and ask questions along the way.
11. **Verify Before Moving On:**
    - Run a quick test or verification command after each step rather than leaving untested code.
12. **Use `uv` Throughout the Project:**
    - Always use `uv` for Python environment management, dependency installation (`uv add`, `uv sync`), and running scripts/tests (`uv run ...`) — do not use `pip` or raw `python` directly.
13. **Follow Official Latest LangChain / LangGraph Docs:**
    - Always refer to the official LangChain & LangGraph documentation (via the local `docs-langchain` and `reference-langchain` MCP servers) before implementing anything, and follow the latest LangChain / LangGraph version APIs throughout the project.
