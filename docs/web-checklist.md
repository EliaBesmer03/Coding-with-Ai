# web-shell: manual browser checklist

Automated tests cover the HTTP side (routes, SSE, security, escaping). These steps check what
only a real browser can show: Mermaid rendering, CodeMirror, HTMX swaps, the CSP in practice.
Run once per checkpoint and before the demo. Tick the boxes in a copy or note the date below.

## Setup

```bash
uv run aise serve --stand-in --workspaces /tmp/aise-check
```

Open <http://127.0.0.1:8000> in Chrome (or Safari). Keep the developer console open
(View → Developer → JavaScript Console).

## Checklist

**Start page and live workflow (Checkpoint A)**
- [x] The page loads without errors in the console; the "stand-in agents" banner is visible.
- [x] Create a project "Todo" → you land on its page with five phases in the rail.
- [x] Click **Start** on Requirements → the activity log shows "requirements → working", then a
      commit, then "requirements → in review"; the rail updates without a page reload.
- [x] Click **Approve** → Design gets a **Start** button.
- [x] Send a chat message → it appears with "thinking…", then the reply (or a readable error if no
      model is configured).

**Artefacts (Checkpoint B)**
- [x] Requirements tab shows a card for REQ-1; clicking **REQ-1** opens the trace panel.
- [x] After approving Design, the Diagrams tab shows the class diagram **rendered** (not only the
      source text). No CSP errors about `eval`/`Function` in the console.
- [x] Click **edit** on the diagram → CodeMirror opens on the left, preview on the right; typing
      `+due: date` into the class re-renders the preview within a second.
- [x] Save → a notice "Saved … as commit …"; the rail shows later approved phases as stale.
- [x] Open `src/app/task.py` in the Code tab → Python highlighting and line numbers; the trace tags
      under the editor link to the trace panel.
- [ ] Edit `src/app/task.py` in VS Code, switch back to the browser → the sync notice reports the
      file and the design shows "drift suspected".

**History, review, export (Checkpoint C)**
- [ ] History tab lists commits with authors; opening one shows a side-by-side diff with the
      changed lines highlighted.
- [ ] On a phase in review, **Review changes** shows the artefacts as approved vs now.
- [ ] Start page → **Export** → notice with the target folder.
- [ ] Turn off Wi-Fi and reload: everything above still works (no CDN).

**Design phase (P2, real agent: `aise serve` without `--stand-in`)**
- [ ] After approving the requirements, start the design phase → the Diagrams tab shows the
      use case, class, one sequence per use case, component and deployment diagrams, in that
      order, each rendered by Mermaid without an error box.
- [ ] Below the diagrams the decision log lists D-1, D-2, …; clicking an affected element
      (e.g. `class:Task`) opens the trace panel.
- [ ] In the chat, "Why is Task an entity?" gets an answer that cites a decision (D-n).

**Design refinement (P3, real agent)**
- [ ] Hovering over a class, actor, use case, component or node in a diagram shows a pointer;
      clicking `Task` in the class diagram opens the comment box with `class:Task`
      (also try a sequence participant and a deployment node).
- [ ] *Ask* answers inside the box without changing a file (History shows no artefact commit).
- [ ] *Request change* ("Call it TodoItem and add a priority") → the rail shows "proposal
      pending", the Diagrams tab shows the proposal with explanation, impact and one
      side-by-side diff per changed diagram; Approve is not offered meanwhile.
- [ ] *Accept* updates all affected diagrams; an approved code phase turns stale.
      *Discard* leaves everything as it was.
- [ ] *Review design* lists up to five suggestions; accepting two one after another works.

**Code generation (P4, real `CodeAgent` with deterministic seeded inputs)**
- [x] The Code tab lists every generated source and metadata file and renders a side-by-side
      source diff for a pending revision, including its explanation and impact.
- [x] Clicking **REQ-1** follows the trace through `use-case:UC-1`, `class:Task` and the generated
      `src/todo/domain.py`; the code link opens the generated source.
- [x] **Accept** commits the proposed source change, removes both the proposal panel and pending
      badge, and offers **Approve** only after the decision is complete.
- [x] **Discard all** removes the proposal without changing `src/todo/service.py`, then offers
      **Approve** for the unchanged reviewed code.
- [x] Proposal accept/discard, source inspection and trace navigation produce no browser-console
      errors or warnings. The live browser pass caught and fixed a stale proposal/rail refresh.

**Errors are visible**
- [ ] Stop the server and click a button → a toast says the server cannot be reached.
- [ ] Click *Approve* on a phase whose predecessor is not approved (e.g. via a stale tab) →
      a toast shows the refusal instead of nothing happening.

## Runs

| Date | Browser | Who | Result / notes |
|---|---|---|---|
| 2026-11-05 | Codex in-app browser | Codex | P4 pass: draft diff, trace, accept and discard; console clean. |
