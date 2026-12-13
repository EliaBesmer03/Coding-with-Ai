# aise: AI-assisted software engineering environment

`aise` is a multi-agent, LLM-based environment that accompanies a developer through a software
project: **requirements → UML design → design refinement → code → tests → deployment →
maintenance**. Every phase shows what the agents produced, lets the developer discuss and edit
it, and waits for explicit approval before the next phase starts. The developer stays in
control; the agents assist.

Built by Leon Schwendener and Elia Besmer for the course *Coding with AI* (University of St. Gallen).

## Status

| Phase | Module | State |
|---|---|---|
| P1 Requirements | `phases/requirements` | implemented: clarifying questions, IDs, critic loop |
| P2 Design (Mermaid UML) | `phases/design` | implemented: use case, class, sequence, component, deployment |
| P3 Design refinement | `phases/refinement` | implemented: change proposals across all diagrams, self-review |
| P4 Code generation | `phases/codegen` | implemented: code follows the design, alignment checks |
| P5 Testing | `phases/testing` | implemented: tests from use cases/sequences, Docker runs, diagnosis, mutation proof |
| P6 Deployment | `phases/deployment` | implemented: Dockerfile/compose or start scripts from the deployment diagram, verified in Docker (build, start, probes, restart, volume), drift check |
| P7 Maintenance / drift | `phases/maintenance` | implemented: code ↔ design drift with repair in either direction, change intake (ISO 14764 category, version impact), step-by-step propagation through all phases, bug flow with a failing regression test first, change report |

Live evaluation results per phase and showcase are in [docs/eval/](docs/eval/).

## Architecture in one paragraph

Each phase has a **phase agent**: plain Python control flow around several small LLM agents with
one job each (for example *analyst → writer → critic* in P1, *planner → writer → reviewer →
editor* in P4/P5); independent calls (one per test file or component) run in parallel. The
developer works on one page per phase: a **Next step card** computed from the phase state, the
artefacts, and a composer to ask, request a change or answer questions. An **orchestrator
agent** answers project-level questions, and **P7** turns a change request into one approved
phase revision after another. Agents return Pydantic-validated structured output; deterministic
checks (AST, mypy, trace IDs, diagram consistency) run between LLM steps, and only what is
provably broken or unsafe stops a phase; design conformance and traceability are shown and
repairable in one click. All artefacts live in a per-project **git workspace**, linked by
traceability IDs (`REQ-…` → diagram element → code → test). Generated code and tests only ever
run inside a hardened **Docker sandbox**.

Details, diagrams and design rationale: **[docs/architecture.md](docs/architecture.md)**.

## Quick start

Requirements: Python ≥ 3.12, [uv](https://docs.astral.sh/uv/), git, and Docker Desktop with the
compose plugin (needed for running generated tests and verifying deployments; the UI works
without it).

```bash
uv sync                          # install dependencies
cp .env.example .env             # add at least one provider key (see below)
uv run aise serve --port 8000    # open http://127.0.0.1:8000
```

Without any API key you can still explore the UI with stand-in agents:

```bash
uv run aise serve --stand-in
```

### Models

Models are configured per role (`reasoning`, `coding`, `fast`) in
[config/models.toml](config/models.toml) as an ordered chain. The first model whose key is set
and that answers is used; the others are fallbacks. All calls go through
[LiteLLM](https://docs.litellm.ai/), so any provider it supports (OpenRouter, OpenAI, Anthropic,
Gemini, local Ollama, …) can be added without code changes.

The default for all three roles is DeepSeek v4.1 flash via OpenRouter (the course-provided key
with a daily budget), with GPT-6.2 Sol on the same key as fallback. Code and test writers run with
`reasoning_effort = medium`, all other agents with `low`. The reasons are in
[docs/architecture.md §3](docs/architecture.md#3-models).

## Development

```bash
uv run pytest                    # unit + integration tests, no network, no keys
uv run pytest -m docker          # tests that start containers
uv run pytest -m live            # tests that call real LLMs (needs keys, costs money)
uv run ruff check . && uv run ruff format --check .
uv run mypy src                  # strict
```

The default suite uses a scripted fake LLM (`ScriptedLLM`), so it is deterministic and free.

## Repository layout

```
src/aise/
  core/          agent loop, LiteLLM client with fallback, tools, structured output
  store/         workspace (git), artefact kinds, path allowlist, traceability index
  adapters/      LanguageAdapter interface, Python adapter (ast, pytest), Docker sandbox
  workflow/      phase state machine, approval gates, proposals, orchestrator agent
  phases/        one package per phase (requirements, design, refinement, codegen, testing,
                 deployment) and maintenance (P7)
  prompts/       system prompts of all agents as Markdown
  web/           FastAPI + HTMX UI: chat, artefact tabs, Mermaid rendering, trace view
tests/           mirrors src/; showcase fixtures under tests/phases/testing/eval/sources/
config/          models.toml: model chain per role, limits
docs/            architecture, evaluation reports, browser checklist
showcases/       the five finished showcase projects (artefacts + git history)
examples/        small runnable demos of single modules (uv run python examples/<name>.py)
tools/           e2e_run.py (unattended P1-P7 run, report under docs/eval/); editor bundle source
scripts/         build-editor.sh: rebuilds the vendored front-end files (needs Node only there)
SPEC*.md         project-wide spec and one spec per module
CAPABILITY-MAP.md  module index and build order
tasks/           build plans and task lists per module (archive/ holds finished modules,
                 ui-redesign-plan.md the UI restructuring)
```

## Showcase projects

Each one was developed end to end with aise (description → requirements → design → code →
tests → Docker deployment → one maintenance change through P7). The generated artefacts and
the project's full git history (`history.bundle`) are under [showcases/](showcases/); the
comparison of how aise behaved on each size is in
[docs/eval/showcases.md](docs/eval/showcases.md).

| Size | Project | Maintenance change (P7) | Tests | Notes |
|---|---|---|---|---|
| Small | [tictactoe](showcases/tictactoe/): two players, score kept on the server | the score survives a restart (SQLite) | 61 | developed in the UI |
| Small | [notes](showcases/notes/): notes with tags, filter, SQLite | pinned notes on top | 36 | unattended run, [report](docs/eval/e2e-2026-12-02-0946-live.md) |
| Medium | [expenses](showcases/expenses/): amounts, categories, monthly totals, SQLite | recurring monthly expenses | 48 | [walkthrough](docs/eval/walkthrough-expenses-2026-11-25.md) |
| Medium | [habit-tracker](showcases/habit-tracker/): daily ticks, current and longest streak | automatic weekly joker | 44 | [walkthrough](docs/eval/walkthrough-habits-2026-11-28.md) |
| Larger | [group-chat](showcases/group-chat/): real-time chat (SSE), every message translated by an external API | a member can leave a group | 65 | unattended run, [report](docs/eval/e2e-2026-12-02-1733-group-chat-live.md) |

To open a showcase in aise again, clone its history into a folder named after the project's
slug (`slug` in `.aise/project.toml`), e.g. `git clone showcases/notes/history.bundle
workspaces/notes-1202-0919`, and start `uv run aise serve`. To run the app: `docker compose -f
deploy/docker-compose.yml up --build` inside the showcase (see its `deploy/README.md`).

Earlier per-phase evaluation fixtures (`todo-cli`, `library-web`, `group-chat`) with their
generated requirements, diagrams and code are under
[tests/phases/testing/eval/sources/](tests/phases/testing/eval/sources/).
