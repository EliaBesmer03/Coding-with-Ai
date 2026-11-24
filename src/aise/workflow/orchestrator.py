"""The orchestrator agent: turns the developer's chat into work for the phase agents.

Its tools call the same internals as the UI actions, so gates and locks apply equally.
There is deliberately no approve tool and no tool that writes files.
"""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from pydantic import BaseModel

from aise.core import AgentSpec, ModelRole, Tool
from aise.workflow.errors import GateError
from aise.workflow.phases import Phase, Status

if TYPE_CHECKING:
    from aise.workflow.workflow import Workflow

PROMPT = "workflow/orchestrator"


class ChatReply(BaseModel):
    text: str
    actions: list[str]  # tools that ran, e.g. "change_phase(design)" or "... failed"


class _NoArgs(BaseModel):
    pass


class _AskArgs(BaseModel):
    phase: Phase
    message: str


class _ChangeArgs(BaseModel):
    phase: Phase
    instruction: str


class _AnswerArgs(BaseModel):
    phase: Phase
    answers: str


class _TraceArgs(BaseModel):
    id: str


def orchestrator_agent(workflow: "Workflow", actions: list[str]) -> AgentSpec:
    async def get_status(_: _NoArgs) -> str:
        lines = []
        for phase, state in workflow.state.phases.items():
            line = f"{phase}: {state.status}"
            if state.questions:
                line += f" (open questions: {'; '.join(state.questions)})"
            if state.stale_reason:
                line += f" (stale since {state.stale_reason.phase} changed)"
            if state.drift_suspected:
                line += f" (drift suspected: {', '.join(state.drift_suspected.files)})"
            if state.last_error:
                line += f" (last error: {state.last_error})"
            lines.append(line)
        return "\n".join(lines)

    async def ask_phase(args: _AskArgs) -> str:
        return await workflow._ask(args.phase, args.message)

    async def change_phase(args: _ChangeArgs) -> str:
        outcome = await workflow._revise(args.phase, args.instruction)
        return _with_stale(workflow, outcome.summary)

    async def answer_questions(args: _AnswerArgs) -> str:
        state = workflow.state.phases[args.phase]
        if state.status is Status.NEEDS_INPUT:
            asked = "\n".join(f"- {q}" for q in state.questions)
            instruction = f"Answers to your questions:\n{asked}\n\n{args.answers}"
        elif state.status in (Status.IN_REVIEW, Status.STALE):
            # Non-blocking open questions are listed in the artefact itself, not in the state.
            instruction = f"Answers to the open questions in your document:\n\n{args.answers}"
        else:
            raise GateError(f"{args.phase} has nothing to answer (it is {state.status})")
        outcome = await workflow._revise(args.phase, instruction)
        return _with_stale(workflow, outcome.summary)

    async def trace(args: _TraceArgs) -> str:
        index = workflow.workspace.trace_index()
        definition = index.definition(args.id)
        lines = [f"{args.id} defined in {definition.path}:{definition.line}"] if definition else []
        lines += [
            f"{ref.path}:{ref.line} {ref.element or '(file)'}" for ref in index.where(args.id)
        ]
        return "\n".join(lines) or f"nothing references {args.id}"

    def tool(
        name: str,
        description: str,
        args: type[BaseModel],
        handler: Callable[..., Awaitable[str]],
        label: Callable[[BaseModel], str] = lambda _: "",
    ) -> Tool:
        async def recorded(arguments: BaseModel) -> str:
            action = f"{name}({label(arguments)})"
            try:
                result = await handler(arguments)
            except Exception:
                actions.append(f"{action} failed")
                raise
            actions.append(action)
            return result

        return Tool(name=name, description=description, args=args, handler=recorded)

    def phase_of(args: BaseModel) -> str:
        return str(getattr(args, "phase", ""))

    return AgentSpec(
        name="orchestrator",
        prompt=PROMPT,
        role=ModelRole.REASONING,
        max_steps=8,
        tools=[
            tool(
                "get_status",
                "Status of every phase, open questions, stale/drift marks.",
                _NoArgs,
                get_status,
            ),
            tool(
                "ask_phase",
                "Ask a phase agent a question (why, explain, alternatives). Changes nothing.",
                _AskArgs,
                ask_phase,
                phase_of,
            ),
            tool(
                "change_phase",
                "Have a phase agent change its artefacts as instructed. "
                "Approved later phases become stale.",
                _ChangeArgs,
                change_phase,
                phase_of,
            ),
            tool(
                "answer_questions",
                "Pass the developer's answers to a phase's questions: the blocking ones of a "
                "phase waiting for input, or the open questions listed in a phase's document "
                "(e.g. requirements.md) while it is in review.",
                _AnswerArgs,
                answer_questions,
                phase_of,
            ),
            tool(
                "trace",
                "Where a requirement (REQ-n), use case (UC-n) or design element "
                "is defined and realised.",
                _TraceArgs,
                trace,
                lambda a: str(getattr(a, "id", "")),
            ),
        ],
    )


def _with_stale(workflow: "Workflow", summary: str) -> str:
    stale = [str(p) for p, s in workflow.state.phases.items() if s.status is Status.STALE]
    waiting = [str(p) for p, s in workflow.state.phases.items() if s.proposal_id]
    text = f"{summary}\nPhases now stale (need review): {', '.join(stale) or 'none'}"
    if waiting:
        text += (
            f"\nProposal ready for {', '.join(waiting)}, waiting for the developer to accept or "
            "discard it in the UI (you cannot do this)."
        )
    return text
