# Spec: AI-SE-Environment (project-wide)

This is the project-wide spec. It defines objective, stack, commands, structure, style,
testing and boundaries that **every module inherits**. Each module has its own
`SPEC-<module-id>.md`; the index of modules is [CAPABILITY-MAP.md](CAPABILITY-MAP.md).

## Objective

Build an LLM-powered, multi-agent software engineering environment (HSG "Coding with AI",
WS 2026). A developer describes the software they want; the environment helps turn it into
requirements → UML design → refined design → code → tests → deployment, and then maintains
all artefacts consistently under change.

**User:** a developer (in the demo: us) who wants to stay in control of what is generated.
Every phase shows its output, lets the developer discuss and edit it, and waits for approval
before moving on.

**Emphasis:** the "wings" (P1–P3, P5–P7) are graded; code generation (P4) is the
baseline and kept proportionate.

## Tech Stack

| Concern | Choice | Why |
|---|---|---|
| Language | Python ≥ 3.12 | One language for agents, backend and generated projects |
| Package/env | `uv` | Fast, lockfile, reproducible |
| LLM access | LiteLLM | Multi-provider (Claude, OpenAI, Gemini, Ollama) with fallback; no single fragile key |
| Orchestration | Own lightweight agent loop (`agent-core`) | Full control, explainable for C4 |
| Data models | Pydantic v2 | Structured LLM output + validation |
| Web | FastAPI + Jinja2 + HTMX + Mermaid.js (CDN) | Lean UI, no JS build step |
| UML | Mermaid (text) | Agents read/write it; browser renders it |
| Generated projects | Python only, behind a `LanguageAdapter` interface | Deterministic `ast`-based drift detection; one test/deploy pipeline |
| Sandbox | Docker | Generated code and tests never run on the host |
| Versioning of artefacts | git (per showcase workspace) | History, diffs, change propagation evidence |

## Commands

```bash
uv sync                                  # install deps (incl. dev)
uv run pytest                            # unit + integration tests (no network, no keys)
uv run pytest -m live                    # tests that call real LLMs (needs keys in .env)
uv run pytest --cov=aise --cov-report=term-missing
uv run ruff check --fix . && uv run ruff format .
uv run mypy src
uv run aise serve --port 8000            # web UI (available from module web-shell on)
```

## Project Structure

```
Project/
├── CAPABILITY-MAP.md        → module index (approved)
├── SPEC.md                  → this file
├── SPEC-<module-id>.md      → one spec per module
├── pyproject.toml
├── .env.example             → provider keys template (never commit .env)
├── config/
│   └── models.toml          → role → model chain (primary + fallbacks)
├── src/aise/
│   ├── core/                → agent-core
│   ├── store/               → artifact-store
│   ├── adapters/python/     → python-adapter
│   ├── workflow/            → workflow
│   ├── web/                 → web-shell (app, templates/, static/)
│   ├── phases/
│   │   ├── requirements/    → P1
│   │   ├── design/          → P2
│   │   ├── refinement/      → P3
│   │   ├── codegen/         → P4
│   │   ├── testing/         → P5
│   │   ├── deployment/      → P6
│   │   └── maintenance/     → P7
│   └── prompts/             → agent system prompts as .md files
├── tests/                   → mirrors src/aise/ (tests/core/, tests/store/, …)
├── showcases/               → generated workspaces: todo/, <medium>/, <larger>/
├── docs/                    → architecture diagram, report notes, decisions (ADRs)
└── tasks/                   → plan.md, todo.md
```

## Code Style

- `ruff` (lint + format, line length 100), `mypy --strict` on `src/`.
- Type hints everywhere; Pydantic models for anything crossing a module boundary.
- `async` for anything that calls an LLM or a subprocess.
- Names: `snake_case` functions/modules, `PascalCase` classes, agent classes end in `Agent`.
- Prompts live in `src/aise/prompts/*.md`, never as long string literals in code.
- No module imports another module's internals; only what its spec declares as public.

```python
class RequirementsAgent:
    """Turns a vague description into structured requirements (P1)."""

    def __init__(self, runner: AgentRunner, store: ArtifactStore) -> None:
        self._runner = runner
        self._store = store

    async def draft(self, description: str) -> RequirementsDraft:
        result = await self._runner.run_structured(
            agent=self.spec,
            task=description,
            output=RequirementsDraft,
        )
        if result.open_questions:
            return result  # ask, don't guess
        self._store.save_requirements(result)
        return result
```

## Testing Strategy

- **Framework:** pytest, pytest-asyncio, pytest-cov.
- **Unit tests** (default run): no network, no API keys. LLM calls go through a scripted fake
  client (`ScriptedLLM` from `agent-core`) that replays canned responses.
- **Integration tests:** module combinations with the fake LLM and real filesystem/git/Docker
  where the module needs it (marked `docker` if Docker is required).
- **Live tests** (`-m live`): small number of smoke tests against real models; run manually,
  never in the default suite.
- **System tests:** the three showcase projects, run end to end; results documented in
  `docs/` (they also feed the report, C6).
- **Coverage:** ≥ 80 % lines on `src/aise/` excluding `web/templates`.
- Bugs get a failing test first (Prove-It pattern).

## Boundaries

- **Always:**
  - Run `pytest`, `ruff` and `mypy` before committing.
  - Route every LLM call through `agent-core` (LiteLLM), never a provider SDK directly.
  - Give every artefact element a traceability ID and keep the links up to date.
  - Run generated code and its tests inside Docker.
  - Wait for explicit developer approval before advancing a phase.
  - Log agent steps (tool calls, model, tokens) so the UI and report can show them.
- **Ask first:**
  - Adding a dependency.
  - Changing module boundaries, the capability map, or a cross-module contract.
  - Changing the on-disk artefact format.
  - Changing default models in `config/models.toml` (cost/quality).
  - Running full showcase pipelines against paid APIs (budget).
- **Never:**
  - Commit `.env`, API keys or other secrets.
  - Execute LLM-generated code on the host.
  - Let agents read/write outside the active project workspace.
  - Skip, delete or weaken failing tests to get green.
  - Auto-advance a phase without approval.

## Success Criteria (system level, maps to grading C1–C7)

1. **C1:** One showcase walks P1 → P7 in the UI; each phase visibly uses the previous phase's
   approved artefacts.
2. **C2:** One requirement change, one design change and one code change each propagate;
   the UI lists which artefacts were updated. Hand-edited code produces a drift report.
3. **C3:** Every phase shows its artefact, accepts chat feedback and direct edits, and shows
   what the agent is doing; LLM/provider errors surface as messages, not crashes.
4. **C4:** `docs/architecture.md` with an agent + artefact-flow diagram; README in repo.
5. **C5:** From any requirement the UI navigates to its diagram elements, code and tests,
   and back.
6. **C6:** Small, medium and larger showcases exist end to end in `showcases/` with
   their artefacts; failures in the larger one are documented.
7. **C7:** A generated test fails on an injected bug and passes after the fix (demoable).

## Open Questions

1. Default models per role: API keys come from the course (providers not yet known);
   `config/models.toml` is finalised when they arrive. Ollama covers live runs until then.
2. Medium and larger showcase topics: to choose before `requirements` is built.

## Decisions

- **Name:** `aise` (package `aise`, CLI `aise`).
- **MCP:** stretch goal, after `testing` is done. Tools stay in-process until then;
  `agent-core` will get an `MCPToolset` adapter so MCP tools become ordinary `Tool`s.
