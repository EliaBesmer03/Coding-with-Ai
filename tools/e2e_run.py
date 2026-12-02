"""Unattended end-to-end run: one project from its description through P1-P7.

The script clicks what a developer would click: on every page it asks the Next step card
(`next_step`, the same function the UI renders) and performs its primary action, answers
questions with "keep it simple", sends diagnosed product defects to code, and finally runs one
maintenance change. Every card it meets is logged with time and tone; a red card counts as a
stop. The result is a Markdown report under docs/eval/.

    uv run python tools/e2e_run.py                 # real models (costs budget, ~1 h)
    uv run python tools/e2e_run.py --stand-in      # stand-in agents, free, checks the script

It uses its own workspace folder (workspaces-e2e/) and app instance, so a running aise server
and its projects are not touched.
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from aise.web.app import Settings, create_app
from aise.web.nextstep import Action, NextStep
from aise.web.projects import Project, ProjectRegistry
from aise.web.routes.workspace import next_step
from aise.workflow import Phase, Status

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8000"


@dataclass(frozen=True)
class Case:
    project: str
    description: str
    change: str
    answer: str


CASES = {
    "notes": Case(
        project="Notes",
        description=(
            "A small web app for my notes. I can write a note with a title, a text and one or "
            "more tags, see all notes newest first, filter the list by a tag, and delete a note. "
            "My notes should still be there after the app restarts."
        ),
        change="Notes can be pinned; pinned notes are always shown at the top of the list.",
        answer=(
            "Keep it as simple as possible: one user, no login, used locally; choose the "
            "smallest option that satisfies the description."
        ),
    ),
    # the larger showcase: several users, real time, an external API (course: "something that
    # stresses your environment ... document what failed and why")
    "group-chat": Case(
        project="Group chat",
        description=(
            "A real-time group chat in the browser where several users write in their own "
            "language and every message is automatically translated into each reader's language "
            "using an external translation API."
        ),
        change=(
            "A member can leave a group; after leaving, the group's new messages are no longer "
            "shown to them and the group disappears from their group list."
        ),
        answer=(
            "Users sign up with a name and pick their language; groups are created by any user; "
            "history is kept; if the translation API fails, the original text is shown. Keep "
            "everything else as simple as possible."
        ),
    ),
}
CASE = CASES["notes"]
MAX_ACTIONS_PER_PAGE = 25
STUCK_REPEATS = 3


@dataclass
class Event:
    at: float
    page: str
    tone: str
    title: str
    action: str
    seconds: float  # how long the action took (model calls, test runs)


@dataclass
class Run:
    started: float = field(default_factory=time.monotonic)
    events: list[Event] = field(default_factory=list)
    phase_seconds: dict[str, float] = field(default_factory=dict)
    outcome: str = "running"

    def log(self, page: str, step: NextStep, action: str, seconds: float) -> None:
        event = Event(time.monotonic() - self.started, page, step.tone, step.title, action, seconds)
        self.events.append(event)
        minutes = event.at / 60
        print(f"[{minutes:6.1f} min] {page:<12} {step.tone:<8} {step.title[:70]} -> {action}")
        sys.stdout.flush()


class Driver:
    def __init__(self, client: TestClient, slug: str, run: Run, deadline: float) -> None:
        self.client = client
        self.slug = slug
        self.run = run
        self.deadline = deadline

    @property
    def project(self) -> Project:
        registry: ProjectRegistry = self.client.app.state.projects  # type: ignore[attr-defined]
        return registry.get(self.slug)

    def wait(self) -> None:
        self.client.portal.call(self.project.wait)  # type: ignore[union-attr]

    def post(self, path: str, data: dict[str, object] | None = None) -> int:
        response = self.client.post(path, data=data or {})  # type: ignore[arg-type]
        self.wait()
        return response.status_code

    def drive_phase(self, phase: Phase) -> bool:
        """Follow the card of one phase until it is approved (True) or stuck (False)."""
        started = time.monotonic()
        repeats = 0
        last = ""
        for _ in range(MAX_ACTIONS_PER_PAGE):
            if time.monotonic() > self.deadline:
                self.run.outcome = "time limit"
                return False
            state = self.project.workflow.status().phases[phase]
            step = next_step(self.project, phase.value)
            if (
                state.status is Status.APPROVED
                and state.proposal_id is None
                and (step is None or step.tone in ("done", "idle"))
            ):
                self.run.phase_seconds[phase.value] = (
                    self.run.phase_seconds.get(phase.value, 0) + time.monotonic() - started
                )
                return True
            if step is None:
                return False
            key = f"{step.tone}|{step.title}"
            repeats = repeats + 1 if key == last and step.tone == "error" else 0
            last = key
            if repeats >= STUCK_REPEATS:
                self.run.log(phase.value, step, "STUCK (same red card three times)", 0)
                self.run.outcome = f"stuck in {phase.value}"
                return False
            began = time.monotonic()
            label = self.act(phase, step)
            self.run.log(phase.value, step, label, time.monotonic() - began)
            if label == "no action":
                self.run.outcome = f"no action offered in {phase.value}"
                return False
        self.run.outcome = f"too many actions in {phase.value}"
        return False

    def act(self, phase: Phase, step: NextStep) -> str:
        # a card without a primary action may still offer a quiet one (e.g. "Try again")
        action = step.action or (step.secondary[0] if step.secondary else None)
        if action is None:
            return "no action"
        base = f"/p/{self.slug}"
        if action.kind == "post":
            code = self.post(action.target)
            if action.target.endswith("/deploy/fix-code") and code < 400:
                self.drive_phase(Phase.CODE)  # the fix arrives as a code proposal
            return f"{action.label} ({code})"
        if action.kind == "link" and action.target.startswith("#proposal-"):
            code = self.post(f"{base}/phases/{phase.value}/proposal/accept/0")
            return f"Accept proposal ({code})"
        if action.kind == "compose" and action.target == "answer":
            questions = self.project.workflow.status().phases[phase].questions
            data = {
                "mode": "answer",
                "message": CASE.answer,
                "answers": [CASE.answer] * len(questions),
            }
            code = self.post(f"{base}/conversation/{phase.value}", data)
            return f"Answer {len(questions)} question(s) ({code})"
        if action.kind == "compose" and action.target == "change":
            return self.correct(phase, step)
        if action.kind == "link":
            return f"link {action.target} (not followed)"
        return "no action"

    def correct(self, phase: Phase, step: NextStep) -> str:
        """A red card that asks for a correction: send a diagnosed product defect to code,
        otherwise describe the correction the diagnoses recommend."""
        base = f"/p/{self.slug}"
        if phase is Phase.TESTS:
            diagnosis = self._code_diagnosis()
            if diagnosis is not None:
                code = self.post(
                    f"{base}/phases/tests/tests/send-to-code", {"diagnosis_id": diagnosis}
                )
                if code < 400:
                    self.drive_phase(Phase.CODE)
                    return f"Send {diagnosis} to code ({code})"
        if phase is Phase.DEPLOYMENT:
            return f"Regenerate the deployment ({self.post(f'{base}/phases/deployment/update')})"
        message = "Correct this as the diagnoses and findings above recommend."
        code = self.post(
            f"{base}/conversation/{phase.value}", {"mode": "change", "message": message}
        )
        return f"Describe correction ({code})"

    def _code_diagnosis(self) -> str | None:
        report = self.project.workflow.workspace.root / "tests" / "aise-report.json"
        if not report.is_file():
            return None
        runs = json.loads(report.read_text()).get("runs", [])
        if not runs:
            return None
        for diagnosis in runs[-1].get("diagnoses", []):
            if diagnosis.get("recommendation", {}).get("owner") == "code":
                return str(diagnosis["id"])
        return None

    def drive_change(self, describe: bool = True) -> bool:
        """P7: describe the change on the overview, then follow the maintenance card
        (describe=False continues the change that is already open)."""
        base = f"/p/{self.slug}"
        started = time.monotonic()
        if describe:
            self.post(f"{base}/conversation/project", {"mode": "change", "message": CASE.change})
        for _ in range(MAX_ACTIONS_PER_PAGE * 2):
            if time.monotonic() > self.deadline:
                self.run.outcome = "time limit"
                return False
            step = next_step(self.project, "maintenance")
            if step is None:
                return False
            action: Action | None = step.action
            if step.tone == "idle" and action is not None and action.kind == "compose":
                self.run.phase_seconds["maintenance"] = time.monotonic() - started
                return True  # no open change any more: it was closed
            began = time.monotonic()
            if action is None:
                self.run.log("maintenance", step, "no action", 0)
                self.run.outcome = "no action offered in maintenance"
                return False
            if action.kind == "link" and "?phase=" in action.target:
                phase = Phase(action.target.split("?phase=", 1)[1])
                label = f"drive {phase.value}"
                ok = self.drive_phase(phase)
                self.run.log("maintenance", step, label, time.monotonic() - began)
                if not ok:
                    return False
                continue
            if action.kind == "compose" and action.target == "answer":
                change_questions = step.items
                data = {
                    "mode": "answer",
                    "message": CASE.answer,
                    "answers": [CASE.answer] * len(change_questions),
                }
                code = self.post(f"{base}/conversation/project", data)
                self.run.log("maintenance", step, f"Answer ({code})", time.monotonic() - began)
                continue
            if action.kind == "post":
                code = self.post(action.target)
                self.run.log(
                    "maintenance", step, f"{action.label} ({code})", time.monotonic() - began
                )
                if step.tone == "done":
                    self.run.phase_seconds["maintenance"] = time.monotonic() - started
                    return True
                continue
            self.run.log("maintenance", step, "unexpected action", 0)
            return False
        self.run.outcome = "too many maintenance actions"
        return False


def report(run: Run, stand_in: bool, slug: str) -> Path:
    stops = [e for e in run.events if e.tone == "error"]
    total = (time.monotonic() - run.started) / 60
    lines = [
        f"# End-to-end run: {CASE.project} ({'stand-in agents' if stand_in else 'live models'})",
        "",
        f"- Date: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Outcome: **{run.outcome}**, total {total:.1f} min, {len(run.events)} actions, "
        f"{len(stops)} red cards (stops)",
        f"- Description: {CASE.description}",
        f"- Maintenance change: {CASE.change}",
        f"- Workspace: `workspaces-e2e/{slug}`",
        "",
        "## Time per phase",
        "",
        "| Phase | Minutes |",
        "|---|---|",
        *(f"| {phase} | {seconds / 60:.1f} |" for phase, seconds in run.phase_seconds.items()),
        "",
        "## Stops (red cards)",
        "",
        *(
            [f"- {e.at / 60:.1f} min, {e.page}: {e.title} → {e.action}" for e in stops]
            or ["- none"]
        ),
        "",
        "## Every action",
        "",
        "| min | page | card | action | took (s) |",
        "|---|---|---|---|---|",
        *(
            f"| {e.at / 60:.1f} | {e.page} | {e.tone}: {e.title[:80]} | {e.action} | "
            f"{e.seconds:.0f} |"
            for e in run.events
        ),
    ]
    kind = "standin" if stand_in else "live"
    label = slug.rsplit("-", 2)[0]
    path = ROOT / "docs" / "eval" / f"e2e-{datetime.now():%Y-%m-%d-%H%M}-{label}-{kind}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stand-in", action="store_true", help="stand-in agents, no model calls")
    parser.add_argument("--minutes", type=float, default=150, help="time limit")
    parser.add_argument("--workspaces", type=Path, default=ROOT / "workspaces-e2e")
    parser.add_argument("--case", choices=sorted(CASES), default="notes")
    parser.add_argument("--resume", metavar="SLUG", help="continue the open change of a project")
    args = parser.parse_args()
    global CASE
    CASE = CASES[args.case]
    args.workspaces.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        workspaces=args.workspaces,
        showcases=args.workspaces / "showcases",
        stand_in=args.stand_in,
    )
    run = Run()
    deadline = time.monotonic() + args.minutes * 60
    name = f"{CASE.project} {datetime.now():%m%d-%H%M}"
    with TestClient(
        create_app(settings), base_url=ORIGIN, headers={"Origin": ORIGIN}, follow_redirects=False
    ) as client:
        if args.resume:
            slug = args.resume
        else:
            data = {"name": name, "description": CASE.description}
            response = client.post("/projects", data=data)
            slug = str(response.headers["location"]).removeprefix("/p/")
        print(f"project {slug} in {args.workspaces}")
        driver = Driver(client, slug, run, deadline)
        if args.resume:
            ok = driver.drive_change(describe=False)
        else:
            ok = all(driver.drive_phase(phase) for phase in Phase)
            if ok:
                ok = driver.drive_change()
        if ok:
            run.outcome = "complete: P1-P7 approved and the change closed"
        path = report(run, args.stand_in, slug)
    print(f"\n{run.outcome} — report: {path}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
