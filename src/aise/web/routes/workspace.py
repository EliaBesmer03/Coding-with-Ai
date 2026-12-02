"""The project screen: pipeline on the left, one page per phase in the middle (next-step card +
artefact), and that page's conversation with one composer on the right."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from aise.phases import maintenance
from aise.phases.deployment import REGENERATE_INSTRUCTION
from aise.phases.design import DesignModelError, check, load_model
from aise.store.errors import ArtifactFormatError
from aise.store.trace import ELEMENT_ADDRESS, TRACE_ID
from aise.web.app import render
from aise.web.conformance import align_instruction, code_errors, conformance
from aise.web.deployment import deployment_view
from aise.web.nextstep import CHECK_FAILURE, Action, NextStep, change_progress, phase_step
from aise.web.overview import tiles
from aise.web.projects import Project, ProjectError, ProjectRegistry
from aise.web.testing import suite_correction, testing_view
from aise.web.views import activity, rail
from aise.workflow import GateError, Phase, Status, WorkflowError
from aise.workflow.phases import can_revise, can_start

router = APIRouter(prefix="/p/{slug}")

PAGES = ["overview", *(phase.value for phase in Phase), "maintenance", "history"]
TABS = {
    "requirements": "requirements",
    "design": "diagrams",
    "code": "code",
    "tests": "tests",
    "deployment": "deploy",
    "maintenance": "maintenance",
}
Mode = Literal["ask", "change", "answer"]


def project_of(request: Request, slug: str) -> Project:
    registry: ProjectRegistry = request.app.state.projects
    return registry.get(slug)


def page_of(name: str) -> str:
    if name not in PAGES:
        raise ProjectError(404, f"There is no page '{name}'.")
    return name


def focus_page(project: Project) -> str:
    """Where the developer most likely wants to be: the running phase, the phase an open change
    waits for, the first phase that is not approved, or maintenance when everything is."""
    states = project.workflow.status().phases
    working = next((p for p, s in states.items() if s.status is Status.WORKING), None)
    if working is not None:
        return working.value
    progress = change_progress(project.workflow)
    if progress is not None:
        return progress.waiting_in or "maintenance"
    first = next((p for p, s in states.items() if s.status is not Status.APPROVED), None)
    return first.value if first is not None else "maintenance"


@router.get("")
async def project_page(request: Request, slug: str, phase: str | None = None) -> Response:
    project = project_of(request, slug)
    page = page_of(phase) if phase else "overview"
    return render(
        request,
        "project.html",
        info=project.workflow.workspace.info,
        page=page,
        tab=TABS.get(page),
        phases=rail(project),
        progress=change_progress(project.workflow),
        step=next_step(project, page),
        tiles=tiles(project) if page == "overview" else [],
        conformance=conformance(project) if page == "overview" else None,
        **conversation_context(project, page),
    )


@router.get("/step/{name}")
async def step_card(request: Request, slug: str, name: str) -> Response:
    project, page = project_of(request, slug), page_of(name)
    return render(
        request,
        "partials/next_step.html",
        project=project,
        page=page,
        step=next_step(project, page),
    )


@router.get("/tiles")
async def overview_tiles(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    return render(
        request,
        "partials/overview.html",
        project=project,
        tiles=tiles(project),
        conformance=conformance(project),
    )


@router.get("/banner")
async def change_banner(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    return render(
        request,
        "partials/change_banner.html",
        project=project,
        progress=change_progress(project.workflow),
    )


@router.get("/conversation/{name}")
async def conversation(request: Request, slug: str, name: str) -> Response:
    project = project_of(request, slug)
    return conversation_response(request, project, thread_of(name))


@router.get("/composer/{name}")
async def composer(request: Request, slug: str, name: str) -> Response:
    project = project_of(request, slug)
    return render(
        request, "partials/composer.html", **conversation_context(project, thread_of(name))
    )


@router.post("/conversation/{name}")
async def send(
    request: Request,
    slug: str,
    name: str,
    mode: Annotated[str, Form()] = "",
    message: Annotated[str, Form()] = "",
    refs: Annotated[list[str] | None, Form()] = None,
    answers: Annotated[list[str] | None, Form()] = None,
) -> Response:
    """The one composer: ask (changes nothing), change (revision or new change), answer."""
    project, thread = project_of(request, slug), thread_of(name)
    if mode not in ("ask", "change", "answer"):
        raise ProjectError(400, "Choose Ask, Change or Answer.")
    text = _with_refs(message.strip(), refs or [])
    if thread == "project":
        _send_to_project(project, mode, text, message.strip(), answers or [])
    else:
        _send_to_phase(project, Phase(thread), mode, text, message.strip(), answers or [])
    return conversation_response(request, project, thread, 202)


@router.post("/phases/{name}/retry")
async def retry(request: Request, slug: str, name: str) -> Response:
    """Repeat the phase's last request after a failure (or start it again)."""
    project, phase = project_of(request, slug), _phase(name)
    states = project.workflow.status().phases
    if states[phase].status is Status.NOT_STARTED:
        _refuse(can_start(states, phase))
        project.run(lambda: project.workflow.start(phase), f"Starting the {phase}")
        return _rail(request, project, 202)
    last = next(
        (
            entry.content
            for entry in reversed(project.workflow.conversations.entries(phase))
            # an accept is a decision on a proposal, not a request (tic-tac-toe walkthrough:
            # replaying it made the test agent write a different, weaker revision)
            if entry.role == "user" and not entry.content.startswith("Accept proposal:")
        ),
        None,
    )
    if last is None:  # e.g. a first draft that stopped on its own checks
        last = f"Generate the {phase} again from the approved inputs."
    _refuse(can_revise(states, phase))
    project.run(lambda: project.workflow.revise(phase, last), f"Trying the {phase} again")
    return _rail(request, project, 202)


def _code_problems(project: Project) -> list[str]:
    return code_errors(project)


@router.post("/phases/{name}/fix")
async def fix(request: Request, slug: str, name: str) -> Response:
    """Let the phase repair the problems it reported itself (no text from the developer)."""
    project, phase = project_of(request, slug), _phase(name)
    problems = blocking_problems(project, phase)
    if not problems:
        raise ProjectError(409, f"The {phase} has no open problems to fix.")
    _refuse(can_revise(project.workflow.status().phases, phase))
    listed = "\n".join(f"- {problem}" for problem in problems)
    instruction = (
        f"Fix exactly these problems that the {phase} checks reported, changing as little else "
        f"as possible:\n{listed}"
    )
    project.run(lambda: project.workflow.revise(phase, instruction), f"Fixing the {phase}")
    return _rail(request, project, 202)


@router.post("/phases/{name}/align")
async def align(request: Request, slug: str, name: str) -> Response:
    """Ask the code phase to follow the design where it deviates (one click, C2)."""
    project = project_of(request, slug)
    if _phase(name) is not Phase.CODE:
        raise ProjectError(404, "Only the code can be aligned with the design.")
    deviations = conformance(project).deviations
    if not deviations:
        raise ProjectError(409, "The code follows the approved design.")
    _refuse(can_revise(project.workflow.status().phases, Phase.CODE))
    instruction = align_instruction(deviations)
    project.run(
        lambda: project.workflow.revise(Phase.CODE, instruction),
        "Aligning the code with the design",
    )
    return _rail(request, project, 202)


@router.post("/phases/{name}/deploy/fix-code")
async def deploy_fix_code(request: Request, slug: str, name: str) -> Response:
    """Send the code fix the latest deployment diagnosis asks for (one click)."""
    project = project_of(request, slug)
    if _phase(name) is not Phase.DEPLOYMENT:
        raise ProjectError(404, "Only the deployment has verification diagnoses.")
    workflow = project.workflow
    deploy = deployment_view(
        workflow.workspace,
        workflow.adapter,
        workflow.proposal(Phase.DEPLOYMENT),
        busy=project.busy(),
        can_revise=True,
        code_can_revise=can_revise(workflow.status().phases, Phase.CODE) is None,
    )
    diagnosis = next((d for d in deploy.diagnoses if d.code_request is not None), None)
    if diagnosis is None:
        raise ProjectError(409, "No deployment diagnosis asks the code to change.")
    _refuse(can_revise(workflow.status().phases, Phase.CODE))
    project.run(lambda: workflow.send_to_code(diagnosis.id, Phase.DEPLOYMENT), "Fixing the code")
    return _rail(request, project, 202)


@router.post("/phases/{name}/fix-tests")
async def fix_tests(request: Request, slug: str, name: str) -> Response:
    """Send the correction the failure diagnoses recommend for the tests (one click)."""
    project = project_of(request, slug)
    if _phase(name) is not Phase.TESTS:
        raise ProjectError(404, "Only the tests phase has failure diagnoses.")
    workflow = project.workflow
    _refuse(can_revise(workflow.status().phases, Phase.TESTS))
    view = testing_view(workflow.workspace, workflow.proposal(Phase.TESTS), busy=project.busy())
    instruction = suite_correction(view.diagnoses)
    if instruction is None:
        raise ProjectError(409, "No diagnosis of the latest run blames the tests.")
    project.run(lambda: workflow.revise(Phase.TESTS, instruction), "Fixing the tests")
    return _rail(request, project, 202)


@router.post("/phases/{name}/design-first")
async def ask_design_first(request: Request, slug: str, name: str) -> Response:
    """Send the code agent's request for a design change to the design phase (one click)."""
    project = project_of(request, slug)
    pending = _design_first(project, _phase(name))
    if pending is None:
        raise ProjectError(409, "The code phase is not waiting for a design change.")
    explanation, code_request = pending
    _refuse(can_revise(project.workflow.status().phases, Phase.DESIGN))
    instruction = (
        "The code phase cannot implement this request without a design change.\n"
        f"Request: {code_request}\n"
        f"Code phase: {explanation}\n"
        "Change the design so that the code can implement the request; change nothing else."
    )
    project.run(lambda: project.workflow.revise(Phase.DESIGN, instruction), "Changing the design")
    return _rail(request, project, 202)


@router.post("/phases/{name}/update")
async def update(request: Request, slug: str, name: str) -> Response:
    """Bring a stale phase in line with the upstream change that made it stale."""
    project, phase = project_of(request, slug), _phase(name)
    state = project.workflow.status().phases[phase]
    _refuse(can_revise(project.workflow.status().phases, phase))
    pending = _design_first(project, phase)
    if phase is Phase.DEPLOYMENT:
        instruction = REGENERATE_INSTRUCTION
    elif pending is not None:  # the design now supports the request the code had to defer
        instruction = f"{pending[1]}\nThe approved design has been changed to support this."
    else:
        reason = state.stale_reason
        files = ", ".join(reason.files) if reason else ""
        changed = f"the {reason.phase} ({files})" if reason else "an earlier phase"
        instruction = (
            f"Update the {phase} so that it follows the approved change in {changed}. "
            "Keep everything else as it is."
        )
    project.run(lambda: project.workflow.revise(phase, instruction), f"Updating the {phase}")
    return _rail(request, project, 202)


# --- view helpers ------------------------------------------------------------------------


def thread_of(name: str) -> str:
    """Phase pages talk to their phase agent; maintenance and history to the whole project."""
    if name in ("project", "overview", "maintenance", "history"):
        return "project"
    try:
        return Phase(name).value
    except ValueError as exc:
        raise ProjectError(404, f"There is no conversation '{name}'.") from exc


@dataclass
class Message:
    role: str
    who: str
    text: str
    at: str | None = None


def conversation_context(project: Project, page: str) -> dict[str, Any]:
    thread = thread_of(page)
    workflow = project.workflow
    states = workflow.status().phases
    busy = project.busy()
    messages: list[Message] = []
    questions: list[str] = []
    modes: list[Mode] = []
    note: str | None = None
    if thread == "project":
        for entry in workflow.conversations.entries("orchestrator"):
            messages.append(_message(entry.role, entry.author, entry.content, entry.at))
        if project.pending_message:
            messages.append(Message("user", "you", project.pending_message))
        change = maintenance.open_change(workflow.workspace)
        modes = ["ask"]
        if change is None:
            modes.append("change")
        elif change.questions:
            questions = list(change.questions)
            modes.append("answer")
        note = project.chat_error or project.maintenance_note
    else:
        phase = Phase(thread)
        for entry in workflow.conversations.entries(phase):
            messages.append(_message(entry.role, entry.author, entry.content, entry.at))
        status = states[phase].status
        if status is not Status.NOT_STARTED:
            modes.append("ask")
        if can_revise(states, phase) is None:
            modes.append("change")
        real = [q for q in states[phase].questions if not _not_a_question(q)]
        if status is Status.NEEDS_INPUT and real:
            questions = real
            modes.append("answer")
    default: Mode | None = None
    if questions:
        default = "answer"
    elif (
        thread != "project"
        and "change" in modes
        and states[Phase(thread)].status
        in (
            Status.IN_REVIEW,
            Status.STALE,
        )
    ):
        default = "change"
    elif modes:
        default = modes[0]
    return {
        "project": project,
        "thread": thread,
        "messages": messages,
        "questions": questions,
        "modes": modes,
        "default_mode": default,
        "busy": busy,
        "working": busy,
        "progress_label": project.operation_label,
        "progress_since": project.operation_started.isoformat()
        if project.operation_started
        else None,
        "progress_event": activity(project.last_event).text if project.last_event else None,
        "note": note,
    }


def conversation_response(
    request: Request, project: Project, thread: str, status_code: int = 200
) -> Response:
    return render(
        request,
        "partials/conversation.html",
        status_code,
        **conversation_context(project, thread),
    )


def next_step(project: Project, page: str) -> NextStep | None:
    workflow = project.workflow
    if page == "history":
        return None
    if page == "overview":
        focus = focus_page(project)
        step = next_step(project, focus)
        if step is None or focus == "overview":
            return step
        go = Action(f"Open {focus}", "link", f"/p/{project.slug}?phase={focus}", "secondary")
        return NextStep(
            step.tone,
            step.title,
            None,
            step.items,
            step.raw,
            step.action,
            (*step.secondary, go),
        )
    if page == "maintenance":
        return _maintenance_step(project)
    phase = Phase(page)
    busy = project.busy()
    failing = 0
    test_fix = False
    tests_outdated = False
    deploy_failing = False
    deploy_code_fix = False
    views = {view.phase: view for view in rail(project)}
    if phase is Phase.TESTS and workflow.status().phases[phase].status is not Status.NOT_STARTED:
        view = testing_view(
            workflow.workspace,
            workflow.proposal(phase),
            busy=busy,
            can_revise=views[phase].can_revise,
            phase_status=workflow.status().phases[phase].status.value,
        )
        latest = view.full or view.selected
        if latest is not None:
            failing = sum(1 for test in latest.tests if test.outcome in ("failed", "error"))
        test_fix = views[phase].can_revise and suite_correction(view.diagnoses) is not None
        tests_outdated = view.state == "stale"
    started = workflow.status().phases[phase].status is not Status.NOT_STARTED
    if phase is Phase.DEPLOYMENT and started:
        deploy = deployment_view(
            workflow.workspace,
            workflow.adapter,
            workflow.proposal(phase),
            busy=busy,
            can_revise=views[phase].can_revise,
            code_can_revise=views[Phase.CODE].can_revise,
        )
        deploy_failing = deploy.state == "failing"
        deploy_code_fix = deploy_failing and deploy.can_send_to_code
    return phase_step(
        project.slug,
        workflow,
        phase,
        busy=busy,
        failing_tests=failing,
        deploy_failing=deploy_failing,
        self_review=views[phase].can_self_review,
        problems=tuple(blocking_problems(project, phase)),
        design_first=design_first[0] if (design_first := _design_first(project, phase)) else None,
        test_fix=test_fix,
        tests_outdated=tests_outdated,
        deploy_code_fix=deploy_code_fix,
    )


DESIGN_FIRST = "No code proposal: the approved design must change first at "


def _design_first(project: Project, phase: Phase) -> tuple[str, str] | None:
    """(the code agent's explanation, the code request it could not do) while the code
    phase's last word is that the design must change first."""
    if phase is not Phase.CODE:
        return None
    entries = project.workflow.conversations.entries(Phase.CODE)
    if not entries or entries[-1].role != "assistant":
        return None
    if not entries[-1].content.startswith(DESIGN_FIRST):
        return None
    request = next((e.content for e in reversed(entries[:-1]) if e.role == "user"), "")
    return entries[-1].content.removeprefix("No code proposal: "), request


def blocking_problems(project: Project, phase: Phase) -> list[str]:
    """Check errors the phase itself reports and that block its approval (design, code)."""
    if phase is Phase.CODE:
        return _code_problems(project)
    if phase is not Phase.DESIGN:
        return []
    workspace = project.workflow.workspace
    try:
        model = load_model(workspace)
        if model is None:
            return []
        findings = check(model, workspace.requirements())
    except (DesignModelError, ArtifactFormatError):
        return []
    return [
        f"{finding.rule} ({finding.element}): {finding.message}"
        if finding.element
        else finding.message
        for finding in findings
        if finding.severity == "error"
    ]


def _maintenance_step(project: Project) -> NextStep:
    progress = change_progress(project.workflow)
    base = f"/p/{project.slug}"
    if project.busy():
        return NextStep("working", "aise is working", "Progress is shown on the right.")
    if progress is None:
        return NextStep(
            "idle",
            "Describe a change, a bug or a new requirement",
            "aise asks what is unclear and walks it through every affected phase.",
            action=Action("Describe a change", "compose", "change"),
        )
    change = progress.change
    if change.questions:
        return NextStep(
            "input",
            f"{change.id} needs your answers",
            "Answer on the right.",
            items=tuple(change.questions),
            action=Action("Answer the questions", "compose", "answer"),
        )
    if progress.waiting_in:
        return NextStep(
            "review",
            f"{change.id} waits for the {progress.waiting_in}",
            f"Approve the {progress.waiting_in}, then continue here.",
            action=Action(
                f"Go to {progress.waiting_in}", "link", f"{base}?phase={progress.waiting_in}"
            ),
        )
    if progress.complete:
        return NextStep(
            "done",
            f"Every step of {change.id} is approved",
            None,
            action=Action("Close the change", "post", f"{base}/maintenance/continue"),
        )
    _phase, purpose, _ = progress.steps[progress.active]
    return NextStep(
        "idle",
        f"Next step of {change.id}: {purpose}",
        None,
        action=Action("Run the next step", "post", f"{base}/maintenance/continue"),
    )


def _not_a_question(question: str) -> bool:
    """P5 reports some states as 'questions' that nobody can answer (habit-tracker walkthrough:
    a code fix was sent as an 'answer' to the tests). They get no Answer mode."""
    return CHECK_FAILURE in question or question.startswith("Review the persisted run evidence")


def _message(role: str, author: str, text: str, at: object) -> Message:
    who = "you" if role == "user" else ("aise" if author in ("", "orchestrator") else author)
    stamp = at.strftime("%H:%M") if hasattr(at, "strftime") else None
    return Message(role, who, text, stamp)


def _with_refs(message: str, refs: list[str]) -> str:
    valid = [ref for ref in refs if TRACE_ID.match(ref) or ELEMENT_ADDRESS.match(ref)]
    return f"[focus: {', '.join(dict.fromkeys(valid))}] {message}" if valid else message


def _send_to_phase(
    project: Project, phase: Phase, mode: str, text: str, plain: str, answers: list[str]
) -> None:
    workflow = project.workflow
    if mode == "answer":
        questions = workflow.status().phases[phase].questions
        if not questions:
            raise ProjectError(409, f"The {phase} has no open questions.")
        instruction = _answers_text(questions, answers, plain)
        _refuse(can_revise(workflow.status().phases, phase))
        project.run(lambda: workflow.revise(phase, instruction), f"Using your answers ({phase})")
        return
    if not plain:
        raise ProjectError(400, "Write your question or the change you want first.")
    if mode == "ask":
        project.run(lambda: workflow.ask(phase, text), f"Answering your question ({phase})")
        return
    _refuse(can_revise(workflow.status().phases, phase))
    project.run(lambda: workflow.revise(phase, text), f"Working on your change ({phase})")


def _send_to_project(
    project: Project, mode: str, text: str, plain: str, answers: list[str]
) -> None:
    workflow = project.workflow
    if mode == "answer":
        change = maintenance.open_change(workflow.workspace)
        if change is None or not change.questions:
            raise ProjectError(409, "There are no open questions about a change.")
        reply = _answers_text(change.questions, answers, plain)
        _p7(project, lambda: maintenance.answer_change(workflow, reply), "Updating the change")
        return
    if not plain:
        raise ProjectError(400, "Write your question or the change you want first.")
    if mode == "ask":
        project.start_chat(text, None)
        return

    async def start() -> str:
        change = await maintenance.start_change(workflow, text)
        follow = "Answer its questions." if change.questions else "Run its next step."
        return f"{change.id} opened ({change.kind}, {change.category}). {follow}"

    _p7(project, start, "Classifying your change")


def _p7(project: Project, work: Callable[[], Awaitable[object]], label: str) -> None:
    async def guarded() -> None:
        try:
            result = await work()
            project.maintenance_note = result if isinstance(result, str) else None
        except (GateError, WorkflowError, ValueError) as exc:
            project.maintenance_note = f"Not done: {exc}"
        finally:
            project.publish("rail")

    project.ensure_idle()
    project.maintenance_note = None
    project.run(guarded, label)


def _answers_text(questions: list[str], answers: list[str], extra: str) -> str:
    lines = ["Answers to your questions:"]
    for index, question in enumerate(questions):
        answer = answers[index].strip() if index < len(answers) else ""
        answer = answer or "(no answer; use your judgement)"
        lines.append(f"{index + 1}. {question}\n   Answer: {answer}")
    if extra:
        lines.append(f"\nAlso: {extra}")
    if not any(a.strip() for a in answers) and not extra:
        raise ProjectError(400, "Write at least one answer first.")
    return "\n".join(lines)


def _phase(name: str) -> Phase:
    try:
        return Phase(name)
    except ValueError as exc:
        raise ProjectError(404, f"There is no phase '{name}'.") from exc


def _refuse(reason: str | None) -> None:
    if reason is not None:
        raise GateError(reason)


def _rail(request: Request, project: Project, status_code: int = 200) -> Response:
    return render(request, "partials/rail.html", status_code, project=project, phases=rail(project))
