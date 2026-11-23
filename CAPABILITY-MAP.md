# Capability Map: AI-SE-Environment

Status: **approved** (2026-10-13)

Multi-agent environment that accompanies a developer through requirements, design,
design refinement, code generation, testing, deployment and maintenance (P1–P7 of
`Project-Requirements-2026.pdf`).

| Module id | Responsibility | Depends on | Spec |
|---|---|---|---|
| `agent-core` | LLM client (LiteLLM, provider fallback), agent loop with tool calling, tool registry, prompt loading, agent event stream | — | [SPEC-agent-core.md](SPEC-agent-core.md) · **done** (cloud check: Gemini free tier; course keys later) |
| `artifact-store` | Project workspace on disk, artefact model (requirements, diagrams, code, tests, deployment), git versioning, traceability IDs (REQ → diagram element → code → test) | — | [SPEC-artifact-store.md](SPEC-artifact-store.md) · **done** |
| `python-adapter` | `LanguageAdapter` interface + Python implementation: structure extraction via `ast`, pytest run + result parsing, Dockerfile template | — | [SPEC-python-adapter.md](SPEC-python-adapter.md) · **done** |
| `workflow` | Phase state machine P1–P7, approval gates (draft → in review → approved), routes requests to the responsible agents | agent-core, artifact-store | [SPEC-workflow.md](SPEC-workflow.md) · **done** |
| `web-shell` | FastAPI backend + HTMX frontend: chat, artefact tabs, Mermaid rendering, approve buttons, live agent activity | workflow | [SPEC-web-shell.md](SPEC-web-shell.md) · **done** (browser checklist pending) |
| `requirements` | **P1** vague description → structured requirements with IDs; asks clarifying questions instead of guessing | workflow | [SPEC-requirements.md](SPEC-requirements.md) · **done** (eval: 4/6 green, rerun pending) |
| `design` | **P2** Mermaid UML (use case, class, sequence/activity, component/deployment); discuss diagrams ("why?", alternatives) | requirements | [SPEC-design.md](SPEC-design.md) · **done** (eval: 3/3 green; browser checklist done) |
| `design-refinement` | **P3** change request → consistent update across all diagrams; self-review (missing classes, uncovered requirements) | design | [SPEC-design-refinement.md](SPEC-design-refinement.md) · **done** (eval: 3/3 green) |
| `codegen` | **P4** code from the approved design; classes and calls mirror the diagrams, with deterministic alignment checks and human-reviewed revisions | design, python-adapter | [SPEC-codegen.md](SPEC-codegen.md) · **done** (eval: 3/3 green; human end-to-end review pending) |
| `testing` | **P5** tests derived from use cases / sequences; run, report, explain failures, propose fix, re-run | codegen | [SPEC-testing.md](SPEC-testing.md) · **implemented** (eval: todo-cli green; library-web/group-chat stop at review; human review pending) |
| `deployment` | **P6** Dockerfile / docker-compose / start script consistent with the component/deployment diagram; verify build + start | codegen | [SPEC-deployment.md](SPEC-deployment.md) · **implemented** (3/3 showcases verified in Docker with stored inputs; live planner eval and human review pending) |
| `maintenance` | **P7** propagate change requests through all artefacts; detect code ↔ diagram drift (AST vs. Mermaid) and repair in either direction | testing, deployment, design-refinement | [SPEC-maintenance.md](SPEC-maintenance.md) · **implemented** (drift + both sync directions + change propagation; showcase changes pending) |

## Build order

```
agent-core, artifact-store, python-adapter   (parallel)
  → workflow
  → web-shell
  → requirements
  → design
  → design-refinement
  → codegen
  → testing, deployment                      (parallel)
  → maintenance
```

Stretch goal (after `testing`): MCP support: `MCPToolset` in `agent-core`, selected tools
of `python-adapter` / `deployment` exposed as MCP servers.

## Rules

- Module ids are stable; never rename them.
- Dependencies point one way. Phase modules never import `web-shell`; the UI imports them.
- The contract between two modules lives in the **provider** module's spec.
- Showcase projects (small / medium / larger) are not modules; they are the system-level
  acceptance tests and live under `showcases/`.
