"""P1: the requirements phase agent (see SPEC-requirements.md).

Control flow is plain Python; three LLM agents only produce structured outputs:
analyst (blocking questions) → writer (draft) → checks + critic → writer once more → save.
"""

from aise.core import AgentSpec, Message, ModelRole
from aise.phases.requirements.checks import check
from aise.phases.requirements.ids import assign_ids, highest_used
from aise.phases.requirements.models import Analysis, Draft, Finding, Review
from aise.store.requirements import RequirementsDoc, render
from aise.workflow import Phase, PhaseContext, PhaseOutcome

QUESTION_MARKER = "[blocking questions]"  # marks question rounds in the phase conversation

ANALYST = AgentSpec(
    name="requirements-analyst", prompt="requirements/analyst", role=ModelRole.REASONING
)
WRITER = AgentSpec(
    name="requirements-writer", prompt="requirements/writer", role=ModelRole.REASONING
)
CRITIC = AgentSpec(
    name="requirements-critic", prompt="requirements/critic", role=ModelRole.REASONING
)
DISCUSS = AgentSpec(
    name="requirements-agent", prompt="requirements/discuss", role=ModelRole.REASONING
)


class RequirementsAgent:
    phase = Phase.REQUIREMENTS

    def __init__(self, max_question_rounds: int = 2) -> None:
        self.max_question_rounds = max_question_rounds

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        return await self._first_draft(ctx, new_answer=None)

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        previous = ctx.workspace.requirements()
        if not previous.requirements:  # still answering the blocking questions
            return await self._first_draft(ctx, new_answer=instruction)
        answers = _answers(ctx.conversation, instruction)
        task = (
            f"{_brief(ctx.workspace.info.description, answers[:-1])}\n\n"
            "Current requirements (set existing_id for every requirement you keep or change):\n"
            f"{render(previous)}\n\nChange requested by the developer:\n{instruction}"
        )
        doc, remaining = await self._write_reviewed(ctx, task, previous, [], answers)
        commit = ctx.workspace.save_requirements(
            doc, ctx.author, f"Revise requirements: {instruction[:60]}"
        )
        before, after = {r.id for r in previous.requirements}, {r.id for r in doc.requirements}
        summary = (
            f"Revised the requirements: {len(after)} in total, "
            f"added {len(after - before)}, removed {len(before - after)}."
        )
        return PhaseOutcome(summary=summary + _remaining(remaining), commit=commit)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        """Answer about the current requirements; never changes anything."""
        doc = ctx.workspace.requirements()
        task = (
            f"{_brief(ctx.workspace.info.description, _answers(ctx.conversation, None))}\n\n"
            f"Current requirements:\n{render(doc)}\n\nThe developer asks:\n{message}"
        )
        result = await ctx.runner.run(DISCUSS, task, project_name=ctx.workspace.info.name)
        return result.output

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

        carry_over = [q.text for q in analysis.blocking]  # question rounds used up
        doc, remaining = await self._write_reviewed(ctx, task, None, carry_over, answers)
        reason = f"Draft requirements ({len(doc.requirements)} requirements)"
        commit = ctx.workspace.save_requirements(doc, ctx.author, reason)
        summary = (
            f"Wrote {len(doc.requirements)} requirements"
            f" and {len(doc.open_questions)} open questions."
        )
        return PhaseOutcome(summary=summary + _remaining(remaining), commit=commit)

    async def _write_reviewed(
        self,
        ctx: PhaseContext,
        task: str,
        previous: RequirementsDoc | None,
        carry_over: list[str],
        answers: list[str],
    ) -> tuple[RequirementsDoc, list[Finding]]:
        """Writer → checks + critic → (if anything was found) writer once more → checks."""
        name = ctx.workspace.info.name
        sources = "\n".join([ctx.workspace.info.description, *answers])
        highest = highest_used(ctx.workspace)

        def finish(draft: Draft) -> RequirementsDoc:
            for question in carry_over:
                if question not in draft.open_questions:
                    draft.open_questions.append(question)
            return assign_ids(draft, previous, highest, ctx.workspace.info.slug)

        draft = await ctx.runner.run_structured(WRITER, task, Draft, project_name=name)
        doc = finish(draft)
        review_task = f"{task}\n\nDraft to review:\n{render(doc)}"
        review = await ctx.runner.run_structured(CRITIC, review_task, Review, project_name=name)
        findings = [*check(doc, sources), *review.findings]
        if not findings:
            return doc, []

        improve = (
            f"{task}\n\nYour previous draft:\n{draft.model_dump_json(indent=1)}\n\n"
            "Fix these findings and return the complete improved draft:\n"
            + "\n".join(f"- {_describe(f)}: {f.message}" for f in findings)
        )
        improved = await ctx.runner.run_structured(WRITER, improve, Draft, project_name=name)
        doc = finish(improved)
        return doc, check(doc, sources)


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


def _describe(finding: Finding) -> str:
    return f"{finding.rule} ({finding.requirement_id})" if finding.requirement_id else finding.rule


def _remaining(findings: list[Finding]) -> str:
    if not findings:
        return ""
    noun = "issue" if len(findings) == 1 else "issues"
    lines = "\n".join(f"- {_describe(f)}: {f.message}" for f in findings)
    return f"\n{len(findings)} {noun} remaining after review:\n{lines}"
