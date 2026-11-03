"""Live evaluation of P3 (-m live): one change request per showcase design, with the configured
model; writes docs/eval/refinement-<date>-<model>.md. Hard expectations are asserted after the
report.

The showcase designs are fixtures in eval/designs/<case>.json. A missing fixture is recorded
once by running the P2 draft on the P2 eval requirements (costs ~9 calls per case); later runs
only spend the P3 calls (1 or 2 per case).

    AISE_EVAL_CASES=todo-cli uv run pytest -m live tests/phases/refinement/test_eval.py
"""

import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent
from aise.core.llm import create_runner
from aise.phases.design import DesignAgent, check, load_model, model_text, render
from aise.phases.design.model import DESIGN_FILE, parse_model
from aise.phases.refinement import RefiningDesignAgent
from aise.store import Author, FileChange, Workspace
from aise.workflow import PhaseContext

from ..design.eval.cases import CASES as DESIGN_CASES
from ..design.eval.cases import Case

pytestmark = pytest.mark.live
REPORTS = Path(__file__).parents[3] / "docs" / "eval"
DESIGNS = Path(__file__).parent / "eval" / "designs"
CHANGES = {
    "todo-cli": "Rename Task to TodoItem and give every item a priority (low, normal, high) "
    "that the list is sorted by.",
    "library-web": "Members can reserve a book that is currently lent; when it is returned, "
    "the first reservation becomes a loan.",
    "group-chat": "Show who has read a message: every member's client reports the messages it "
    "displayed, and senders see the readers.",
}


@dataclass
class Result:
    case: Case
    change: str
    recorded: bool = False
    proposed: bool = False
    edits: list[str] = field(default_factory=list)
    views: list[str] = field(default_factory=list)
    errors_after: list[str] = field(default_factory=list)
    accepted: bool = False
    calls: int = 0  # all LLM calls (incl. recording the design)
    p3_calls: int = 0
    seconds: float = 0.0
    error: str | None = None


def context(workspace: Workspace, count: Callable[[AgentEvent], None]) -> PhaseContext:
    return PhaseContext(
        workspace=workspace,
        runner=create_runner(events=count),
        adapter=PythonAdapter(),
        conversation=[],
        author=Author(kind="agent", name="design-agent"),
    )


async def run_case(case: Case, root: Path, models: Counter[str]) -> Result:
    result = Result(case, CHANGES[case.name])

    def count(event: AgentEvent) -> None:
        if event.kind == "model_call":
            result.calls += 1
        if event.kind == "message" and event.payload.get("model"):
            models[str(event.payload["model"])] += 1

    workspace = Workspace.create(root / case.name, name=case.name, description=case.description)
    workspace.save_requirements(case.requirements, Author(kind="developer", name="eval"), "req")
    fixture = DESIGNS / f"{case.name}.json"
    started = time.monotonic()
    try:
        if not fixture.exists():  # record the showcase design once (P2)
            await DesignAgent().draft(context(workspace, count))
            saved = load_model(workspace)
            assert saved is not None
            fixture.write_text(model_text(saved))
            result.recorded = True
        else:
            design = parse_model(fixture.read_text())
            files = {DESIGN_FILE: model_text(design), **render(design)}
            changes = [FileChange(path=p, content=c) for p, c in files.items()]
            workspace.save(changes, Author(kind="agent", name="design-agent"), "design")
        calls_before = result.calls
        ctx = context(workspace, count)
        agent = RefiningDesignAgent()
        outcome = await agent.revise(ctx, result.change)
        result.p3_calls = result.calls - calls_before
        if outcome.proposal is not None:
            result.proposed = True
            result.edits = _edits(outcome.proposal.options[0].impact_text)
            result.views = [p for p, _, _ in agent.preview(workspace, outcome.proposal, 0)]
            accepted = await agent.accept(ctx, outcome.proposal, 0)
            result.accepted = accepted.commit is not None
            model = load_model(workspace)
            assert model is not None
            result.errors_after = [
                f"{f.rule} ({f.element})"
                for f in check(model, workspace.requirements())
                if f.severity == "error"
            ]
    except Exception as exc:  # reported, not hidden
        result.error = repr(exc)
    result.seconds = time.monotonic() - started
    return result


def _edits(impact_text: str) -> list[str]:
    """The '- …' lines under 'Edits:' (not the remaining problems after them)."""
    lines = impact_text.splitlines()
    start = lines.index("Edits:") + 1 if "Edits:" in lines else len(lines)
    edits = []
    for line in lines[start:]:
        if not line.startswith("- "):
            break
        edits.append(line[2:])
    return edits


def selected_cases() -> list[Case]:
    wanted = {n.strip() for n in os.environ.get("AISE_EVAL_CASES", "").split(",") if n.strip()}
    return [c for c in DESIGN_CASES if not wanted or c.name in wanted]


def write_report(results: list[Result], models: Counter[str], partial: bool) -> Path:
    main_model = models.most_common(1)[0][0] if models else "unknown"
    safe = main_model.replace("/", "-").replace(":", "-")
    suffix = "-partial-" + "-".join(r.case.name for r in results) if partial else ""
    path = REPORTS / f"refinement-{date.today().isoformat()}-{safe}{suffix}.md"
    REPORTS.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# P3 eval: design refinement ({date.today().isoformat()})",
        "",
        "Models used (answers per model): "
        + ", ".join(f"{m} x{n}" for m, n in models.most_common()),
        "",
        "| Case | Design recorded now | Proposal | Edits | Changed views | Accepted"
        " | Errors after accept | P3 LLM calls | All LLM calls | Seconds |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.case.name} | {'yes' if r.recorded else 'no'} | {'yes' if r.proposed else 'no'}"
            f" | {len(r.edits)} | {len(r.views)} | {'yes' if r.accepted else 'no'}"
            f" | {', '.join(r.errors_after) or 'none'} | {r.p3_calls} | {r.calls}"
            f" | {r.seconds:.0f} |"
        )
    lines += ["", "## Details", ""]
    for r in results:
        lines += [f"### {r.case.name}", "", f"Change: {r.change}", ""]
        if r.error:
            lines += [f"- error: `{r.error[:300]}`", ""]
            continue
        lines += [f"- {e}" for e in r.edits] or ["- no edits"]
        lines += ["", f"Views: {', '.join(r.views) or 'none'}", ""]
    path.write_text("\n".join(lines) + "\n")
    return path


async def test_refinement_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = [await run_case(case, tmp_path, models) for case in cases]
    report = write_report(results, models, partial=len(cases) < len(DESIGN_CASES))
    print(f"\neval report: {report}")

    for r in results:
        assert r.error is None, f"{r.case.name}: {r.error}"
        assert r.proposed and r.accepted, r.case.name
        assert r.errors_after == [], f"{r.case.name}: {r.errors_after}"
