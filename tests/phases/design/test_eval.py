"""Live evaluation of P2 (-m live): drafts a design for each showcase requirement set with the
configured model and writes docs/eval/design-<date>-<model>.md. Hard expectations are asserted
after the report.

Rerun selected cases (e.g. after a free-tier quota reset):
    AISE_EVAL_CASES=library-web uv run pytest -m live tests/phases/design/test_eval.py
"""

import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent
from aise.core.llm import create_runner
from aise.phases.design import DesignAgent, check, load_model
from aise.store import Author, Workspace
from aise.workflow import PhaseContext

from .eval.cases import CASES, Case

pytestmark = pytest.mark.live
REPORTS = Path(__file__).parents[3] / "docs" / "eval"


@dataclass
class Result:
    case: Case
    use_cases: int = 0
    classes: list[str] = field(default_factory=list)
    sequences: int = 0
    components: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    calls: int = 0
    seconds: float = 0.0
    error: str | None = None


async def run_case(case: Case, root: Path, models: Counter[str]) -> Result:
    result = Result(case)

    def count(event: AgentEvent) -> None:
        if event.kind == "model_call":
            result.calls += 1
        if event.kind == "message" and event.payload.get("model"):
            models[str(event.payload["model"])] += 1

    workspace = Workspace.create(root / case.name, name=case.name, description=case.description)
    workspace.save_requirements(
        case.requirements, Author(kind="developer", name="eval"), "Approved requirements"
    )
    ctx = PhaseContext(
        workspace=workspace,
        runner=create_runner(events=count),
        adapter=PythonAdapter(),
        conversation=[],
        author=Author(kind="agent", name="design-agent"),
    )
    started = time.monotonic()
    try:
        await DesignAgent().draft(ctx)
    except Exception as exc:  # reported, not hidden
        result.error = repr(exc)
        result.seconds = time.monotonic() - started
        return result
    result.seconds = time.monotonic() - started
    model = load_model(workspace)
    assert model is not None
    result.use_cases = len(model.use_cases)
    result.classes = [c.name for c in model.classes]
    result.sequences = len(model.sequences)
    result.components = [c.name for c in model.components]
    result.decisions = [f"{d.id} {d.title}" for d in model.decisions]
    for finding in check(model, workspace.requirements()):
        text = f"{finding.rule} ({finding.element})"
        (result.errors if finding.severity == "error" else result.warnings).append(text)
    return result


def selected_cases() -> list[Case]:
    wanted = {n.strip() for n in os.environ.get("AISE_EVAL_CASES", "").split(",") if n.strip()}
    return [c for c in CASES if not wanted or c.name in wanted]


def write_report(results: list[Result], models: Counter[str], partial: bool) -> Path:
    main_model = models.most_common(1)[0][0] if models else "unknown"
    safe = main_model.replace("/", "-").replace(":", "-")
    suffix = "-partial-" + "-".join(r.case.name for r in results) if partial else ""
    path = REPORTS / f"design-{date.today().isoformat()}-{safe}{suffix}.md"
    REPORTS.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# P2 eval: design agent ({date.today().isoformat()})",
        "",
        "Models used (answers per model): "
        + ", ".join(f"{m} x{n}" for m, n in models.most_common()),
        "",
        "| Case | Use cases | Classes | Sequences | Components | Decisions | Errors after"
        " review | Warnings | LLM calls | Seconds |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.case.name} | {r.use_cases} | {len(r.classes)} | {r.sequences}"
            f" | {len(r.components)} | {len(r.decisions)} | {', '.join(r.errors) or 'none'}"
            f" | {len(r.warnings)} | {r.calls} | {r.seconds:.0f} |"
        )
    lines += ["", "## Details", ""]
    for r in results:
        lines.append(f"### {r.case.name} ({r.case.note})")
        lines.append("")
        if r.error:
            lines += [f"- error: `{r.error[:300]}`", ""]
            continue
        lines.append(f"- classes: {', '.join(r.classes) or 'none'}")
        lines.append(f"- components: {', '.join(r.components) or 'none'}")
        lines.append(f"- decisions: {'; '.join(r.decisions) or 'none'}")
        lines.append(f"- warnings: {', '.join(r.warnings) or 'none'}")
        lines.append("")
    path.write_text("\n".join(lines) + "\n")
    return path


async def test_design_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = [await run_case(case, tmp_path, models) for case in cases]
    report = write_report(results, models, partial=len(cases) < len(CASES))
    print(f"\neval report: {report}")

    for r in results:
        assert r.error is None, f"{r.case.name}: {r.error}"
        assert r.errors == [], f"{r.case.name}: {r.errors}"
        assert r.use_cases > 0 and r.classes and r.sequences > 0, r.case.name
