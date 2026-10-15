"""P1: the requirements phase agent (see SPEC-requirements.md).

Control flow is plain Python; three LLM agents only produce structured outputs:
analyst (blocking questions) → writer (draft) → assign_ids → save.
"""

from aise.core import AgentSpec, Message, ModelRole
from aise.phases.requirements.ids import assign_ids, highest_used
from aise.phases.requirements.models import Analysis, Draft
from aise.workflow import Phase, PhaseContext, PhaseOutcome

QUESTION_MARKER = "[blocking questions]"  # marks question rounds in the phase conversation

ANALYST = AgentSpec(
    name="requirements-analyst", prompt="requirements/analyst", role=ModelRole.REASONING
)
WRITER = AgentSpec(
    name="requirements-writer", prompt="requirements/writer", role=ModelRole.REASONING
)


class RequirementsAgent:
    phase = Phase.REQUIREMENTS

    def __init__(self, max_question_rounds: int = 2) -> None:
        self.max_question_rounds = max_question_rounds

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return await self._first_draft(ctx, new_answer=None)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        if not ctx.workspace.requirements().requirements:  # still answering questions
            return await self._first_draft(ctx, new_answer=instruction)
        raise NotImplementedError("revising an existing document")  # Task 5

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        raise NotImplementedError("discuss")  # Task 5

    async def _first_draft(self, ctx: PhaseContext, new_answer: str | None) -> PhaseOutcome:
        answers = _answers(ctx.conversation, new_answer)
        task = _brief(ctx.workspace.info.description, answers)
        name = ctx.workspace.info.name

        analysis = await ctx.runner.run_structured(ANALYST, task, Analysis, project_name=name)
        rounds = sum(
            1
            for m in ctx.conversation
            if m.role == "assistant" and QUESTION_MARKER in (m.content or "")
        )
        if analysis.blocking and rounds < self.max_question_rounds:
            lines = [f"- {q.text}" + (f" ({q.why})" if q.why else "") for q in analysis.blocking]
            summary = f"{QUESTION_MARKER} I need these answers before writing requirements:\n"
            return PhaseOutcome(
                summary=summary + "\n".join(lines),
                questions=[q.text for q in analysis.blocking],
            )

        draft = await ctx.runner.run_structured(WRITER, task, Draft, project_name=name)
        for question in analysis.blocking:  # question rounds used up: keep them visible
            if question.text not in draft.open_questions:
                draft.open_questions.append(question.text)
        doc = assign_ids(draft, None, highest_used(ctx.workspace), ctx.workspace.info.slug)
        reason = f"Draft requirements ({len(doc.requirements)} requirements)"
        commit = ctx.workspace.save_requirements(doc, ctx.author, reason)
        summary = (
            f"Wrote {len(doc.requirements)} requirements"
            f" and {len(doc.open_questions)} open questions."
        )
        return PhaseOutcome(summary=summary, commit=commit)


def _answers(conversation: list[Message], new_answer: str | None) -> list[str]:
    answers = [m.content for m in conversation if m.role == "user" and m.content]
    return [*answers, new_answer] if new_answer else answers


def _brief(description: str, answers: list[str]) -> str:
    parts = [f"Description from the developer:\n{description}"]
    if answers:
        parts.append(
            "Answers and remarks from the developer:\n" + "\n".join(f"- {a}" for a in answers)
        )
    return "\n\n".join(parts)
