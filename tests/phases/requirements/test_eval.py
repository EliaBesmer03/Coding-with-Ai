"""Live evaluation of P1 (-m live): runs every case against the configured model and writes
docs/eval/requirements-<date>-<model>.md. Hard expectations are asserted after the report.

Rerun selected cases (e.g. after a free-tier quota reset):
    AISE_EVAL_CASES=vague-todo,todo-de uv run pytest -m live tests/phases/requirements/test_eval.py
"""

import os
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.core import AgentEvent, Message
from aise.core.llm import create_runner
from aise.phases.requirements import RequirementsAgent, check
from aise.store import Author, Workspace
from aise.workflow import PhaseContext

from .eval.cases import CASES, Case

pytestmark = pytest.mark.live
REPORTS = Path(__file__).parents[3] / "docs" / "eval"
FOLLOW_UP = "No further details; use sensible defaults and list open questions."


@dataclass
class Result:
    case: Case
    question_rounds: int
    questions: list[str]
    requirements: int
    open_questions: int
    findings: list[str]
    invented_sources: int
    calls: int
    seconds: float
    error: str | None = None

    @property
    def asked(self) -> bool:
        return self.question_rounds > 0


async def run_case(case: Case, root: Path, models: Counter[str]) -> Result:
    calls = 0

    def count(event: AgentEvent) -> None:
        nonlocal calls
        if event.kind == "model_call":
            calls += 1
        if event.kind == "message" and event.payload.get("model"):
            models[str(event.payload["model"])] += 1

    workspace = Workspace.create(root / case.name, name=case.name, description=case.description)
    ctx = PhaseContext(
        workspace=workspace,
        runner=create_runner(events=count),
        adapter=PythonAdapter(),
        conversation=[],
        author=Author(kind="agent", name="requirements-agent"),
    )
    agent = RequirementsAgent()
    started = time.monotonic()
    asked: list[str] = []
    rounds = 0
    try:
        outcome = await agent.draft(ctx)
        answers = [case.answers or FOLLOW_UP, FOLLOW_UP]
        while outcome.questions and rounds < 3:
            rounds += 1
            asked += outcome.questions
            ctx.conversation.append(Message(role="assistant", content=outcome.summary))
            answer = answers[min(rounds - 1, 1)]
            outcome = await agent.revise(ctx, answer)
            ctx.conversation.append(Message(role="user", content=answer))
    except Exception as exc:  # reported, not hidden
        return Result(
            case, rounds, asked, 0, 0, [], 0, calls, time.monotonic() - started, repr(exc)
        )
    doc = workspace.requirements()
    sources = "\n".join([case.description, case.answers, FOLLOW_UP])
    findings = check(doc, sources)
    return Result(
        case=case,
        question_rounds=rounds,
        questions=asked,
        requirements=len(doc.requirements),
        open_questions=len(doc.open_questions),
        findings=[f"{f.rule} ({f.requirement_id})" for f in findings],
        invented_sources=sum(f.rule == "unknown-source" for f in findings),
        calls=calls,
        seconds=time.monotonic() - started,
    )


def selected_cases() -> list[Case]:
    wanted = {n.strip() for n in os.environ.get("AISE_EVAL_CASES", "").split(",") if n.strip()}
    return [c for c in CASES if not wanted or c.name in wanted]


def write_report(results: list[Result], models: Counter[str], partial: bool) -> Path:
    main_model = models.most_common(1)[0][0] if models else "unknown"
    safe = main_model.replace("/", "-").replace(":", "-")
    suffix = "-partial-" + "-".join(r.case.name for r in results) if partial else ""
    path = REPORTS / f"requirements-{date.today().isoformat()}-{safe}{suffix}.md"
    REPORTS.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# P1 eval: requirements agent ({date.today().isoformat()})",
        "",
        "Models used (answers per model): "
        + ", ".join(f"{m} x{n}" for m, n in models.most_common()),
        "",
        "| Case | Expected questions | Rounds | Requirements | Open questions"
        " | Findings after review | Invented sources | LLM calls | Seconds |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        expected = {True: "yes", False: "no", None: "either"}[r.case.expect_questions]
        verdict = "" if r.case.expect_questions in (None, r.asked) else " ✗"
        findings = ", ".join(r.findings) or "none"
        lines.append(
            f"| {r.case.name} | {expected}{verdict} | {r.question_rounds} | {r.requirements}"
            f" | {r.open_questions} | {findings} | {r.invented_sources} | {r.calls}"
            f" | {r.seconds:.0f} |"
        )
    lines += ["", "## Questions the analyst asked", ""]
    for r in results:
        lines.append(f"- **{r.case.name}** ({r.case.note}): " + ("; ".join(r.questions) or "none"))
        if r.error:
            lines.append(f"  - error: `{r.error[:300]}`")
    path.write_text("\n".join(lines) + "\n")
    return path


async def test_requirements_eval(tmp_path: Path) -> None:
    models: Counter[str] = Counter()
    cases = selected_cases()
    results = [await run_case(case, tmp_path, models) for case in cases]
    report = write_report(results, models, partial=len(cases) < len(CASES))
    print(f"\neval report: {report}")

    for r in results:
        assert r.error is None, f"{r.case.name}: {r.error}"
        if r.case.expect_questions is not None:
            assert r.asked == r.case.expect_questions, f"{r.case.name}: asked={r.asked}"
        assert r.invented_sources == 0, f"{r.case.name}: {r.findings}"
        assert r.requirements > 0, r.case.name
