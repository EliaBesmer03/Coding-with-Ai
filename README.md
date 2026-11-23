# aise: AI-assisted software engineering environment

`aise` is a multi-agent, LLM-based environment that accompanies a developer through a software
project: **requirements → UML design → design refinement → code → tests → deployment →
maintenance**. Every phase shows what the agents produced, lets the developer discuss and edit
it, and waits for explicit approval before the next phase starts. The developer stays in
control; the agents assist.

Built for the course *Coding with AI* (University of St. Gallen, WS 2026).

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

A chat **orchestrator agent** routes the developer's requests to one **phase agent** per phase.
Each phase agent is plain Python control flow around several small LLM agents with one job each
(for example *analyst → writer → critic* in P1, *planner → writer → reviewer → editor* in P4/P5).
Agents return Pydantic-validated structured output; deterministic checks (AST, trace IDs,
diagram consistency) run between LLM steps. All artefacts live in a per-project **git
workspace**, linked by traceability IDs (`REQ-…` → diagram element → code → test). Generated
code and tests only ever run inside a hardened **Docker sandbox**.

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
docs/            architecture, evaluation reports, browser checklist
SPEC*.md         project-wide spec and one spec per module
CAPABILITY-MAP.md  module index and build order
tasks/           current plan and task list (archive/ holds finished modules)
```

## Showcase projects

| Size | Project | What it stresses |
|---|---|---|
| Small | `todo-cli`: command-line to-do list | baseline end to end |
| Medium | `library-web`: library management, SQLite, web UI, roles | persistence, several components |
| Larger | `group-chat`: multi-user chat with live updates and a translation API | real-time (SSE), external API, multiple nodes |

Generated artefacts (requirements, diagrams, code) for each showcase are under
[tests/phases/testing/eval/sources/](tests/phases/testing/eval/sources/).
