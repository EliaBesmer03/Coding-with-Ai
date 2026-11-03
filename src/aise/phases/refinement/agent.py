"""P3: the design refinement agent (see SPEC-design-refinement.md).

A change request becomes a proposal: planner → edits → apply → checks → (problems? planner
once more) → proposal with explanation and impact. Nothing is committed until the developer
accepts; accepting re-applies the edits to the current model.
"""

import re

from pydantic import BaseModel

from aise.core import AgentSpec, ModelRole
from aise.phases.design.agent import DesignAgent, decision_log, design_json
from aise.phases.design.checks import Finding, check
from aise.phases.design.ids import highest_design_ids
from aise.phases.design.model import DesignModel, load_model
from aise.phases.design.render import render
from aise.phases.refinement.apply import Applied, apply
from aise.phases.refinement.edits import (
    Edit,
    EditList,
    RenameActor,
    RenameClass,
    RenameComponent,
)
from aise.phases.refinement.impact import elements, impact
from aise.store import Workspace
from aise.store.requirements import RequirementsDoc
from aise.store.requirements import render as render_requirements
from aise.workflow import (
    GateError,
    Phase,
    PhaseContext,
    PhaseOutcome,
    Proposal,
    ProposalOption,
    new_proposal,
)

PLANNER = AgentSpec(name="design-planner", prompt="refinement/plan", role=ModelRole.REASONING)
REVIEWER = AgentSpec(name="design-reviewer", prompt="refinement/review", role=ModelRole.REASONING)
MAX_SUGGESTIONS = 5
_FOCUS = re.compile(r"^\s*\[focus:\s*(?P<address>[^\]\s]+)\s*\]\s*")


class EditPlan(BaseModel):
    edits: list[Edit] = []
    explanation: str = ""  # why these edits, for the developer


class Suggestion(BaseModel):
    title: str
    rationale: str  # why this improves the design, for the developer
    finding: str = ""  # the problem it fixes (rule or short description)
    edits: list[Edit] = []


class Suggestions(BaseModel):
    suggestions: list[Suggestion] = []


class RefiningDesignAgent(DesignAgent):
    """P2's draft and discuss; revisions are proposals of edits (P3)."""

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        model = load_model(ctx.workspace)
        if model is None:  # nothing to refine yet: draft with the instruction as context
            return await super().revise(ctx, instruction)
        focus, request = _focus(instruction)
        requirements = ctx.workspace.requirements()
        highest = highest_design_ids(ctx.workspace)
        task = _plan_task(requirements, model, request, focus)

        name = ctx.workspace.info.name
        plan = await ctx.runner.run_structured(PLANNER, task, EditPlan, project_name=name)
        applied = apply(model, plan.edits, highest)
        problems = _problems(model, applied, requirements)
        if problems:
            retry = (
                f"{task}\n\nYour previous edits:\n{EditList(edits=plan.edits).model_dump_json()}"
                "\n\nThey caused these problems. Return the complete corrected list of edits:\n"
                + "\n".join(f"- {p}" for p in problems)
            )
            plan = await ctx.runner.run_structured(PLANNER, retry, EditPlan, project_name=name)
            applied = apply(model, plan.edits, highest)
            problems = _problems(model, applied, requirements)

        if not applied.succeeded:
            reason = plan.explanation or "the planner found no applicable edit"
            return PhaseOutcome(summary=f"No change proposed: {reason}" + _listed(problems))
        edits = [plan.edits[i] for i in applied.succeeded]
        result = impact(model, applied.model, requirements, ctx.phases, _renames(edits))
        text = "\n".join([result.text(), "Edits:", *(f"- {e}" for e in applied.effects)]) + _listed(
            problems, "Remaining problems"
        )
        option = ProposalOption(
            title=request[:80],
            explanation=plan.explanation,
            impact_text=text,
            payload={"edits": EditList(edits=edits).model_dump(mode="json")["edits"]},
        )
        noun = "change" if len(edits) == 1 else "changes"
        summary = f"Proposed {len(edits)} {noun} to the design (accept or discard):\n{text}"
        proposal = new_proposal(ctx.workspace, Phase.DESIGN, summary, [option])
        return PhaseOutcome(summary=summary, proposal=proposal)

    async def review(self, ctx: PhaseContext) -> PhaseOutcome:
        """Self-review: up to five improvement suggestions, each an option of one proposal."""
        model = load_model(ctx.workspace)
        if model is None:
            return PhaseOutcome(summary="There is no design to review yet.")
        requirements = ctx.workspace.requirements()
        highest = highest_design_ids(ctx.workspace)
        task = _context_task(requirements, model)
        result = await ctx.runner.run_structured(
            REVIEWER, task, Suggestions, project_name=ctx.workspace.info.name
        )
        options: list[ProposalOption] = []
        dropped: list[str] = []
        for suggestion in result.suggestions[:MAX_SUGGESTIONS]:
            applied = apply(model, suggestion.edits, highest)
            problems = _problems(model, applied, requirements)
            if problems or not applied.succeeded:
                dropped.append(f"{suggestion.title} ({'; '.join(problems) or 'no edits'})")
                continue
            change = impact(
                model, applied.model, requirements, ctx.phases, _renames(suggestion.edits)
            )
            explanation = suggestion.rationale
            if suggestion.finding:
                explanation = f"{suggestion.finding}: {explanation}"
            options.append(
                ProposalOption(
                    title=suggestion.title,
                    explanation=explanation,
                    impact_text="\n".join(
                        [change.text(), "Edits:", *(f"- {e}" for e in applied.effects)]
                    ),
                    payload={
                        "edits": EditList(edits=suggestion.edits).model_dump(mode="json")["edits"]
                    },
                )
            )
        note = ""
        if dropped:
            noun = "suggestion" if len(dropped) == 1 else "suggestions"
            note = f"\nDropped {len(dropped)} {noun} that did not apply cleanly:\n" + "\n".join(
                f"- {d}" for d in dropped
            )
        if not options:
            return PhaseOutcome(summary="Review found no improvements to propose." + note)
        summary = f"Review: {len(options)} suggestions, each can be accepted on its own:\n" + (
            "\n".join(f"- {o.title}: {o.explanation}" for o in options)
        )
        proposal = new_proposal(ctx.workspace, Phase.DESIGN, summary + note, options)
        return PhaseOutcome(summary=summary + note, proposal=proposal)

    def preview(
        self, workspace: Workspace, proposal: Proposal, option: int
    ) -> list[tuple[str, str, str]]:
        return preview(workspace, proposal.options[option])

    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome:
        """Apply the option's edits to the CURRENT model; refuse if they no longer fit."""
        model = load_model(ctx.workspace)
        if model is None:
            raise GateError("this proposal no longer applies: there is no design any more")
        chosen = proposal.options[option]
        edits = EditList.model_validate({"edits": chosen.payload.get("edits", [])}).edits
        applied = apply(model, edits, highest_design_ids(ctx.workspace))
        if applied.errors:
            raise GateError(
                "this proposal no longer applies to the current design: "
                + "; ".join(applied.errors)
            )
        commit = self._save(ctx, applied.model, model, f"Refine design: {chosen.title[:60]}")
        summary = "Applied: " + "; ".join(applied.effects)
        return PhaseOutcome(summary=summary, commit=commit)


def preview(workspace: Workspace, option: ProposalOption) -> list[tuple[str, str, str]]:
    """(view path, current text, text after accepting) for every view the option changes.
    Empty if the edits no longer apply."""
    model = load_model(workspace)
    if model is None:
        return []
    edits = EditList.model_validate({"edits": option.payload.get("edits", [])}).edits
    applied = apply(model, edits, highest_design_ids(workspace))
    if applied.errors:
        return []
    before, after = render(model), render(applied.model)
    return [
        (path, before.get(path, ""), after.get(path, ""))
        for path in [*before, *(p for p in after if p not in before)]
        if before.get(path) != after.get(path)
    ]


def _focus(instruction: str) -> tuple[str | None, str]:
    match = _FOCUS.match(instruction)
    if not match:
        return None, instruction.strip()
    return match["address"], instruction[match.end() :].strip()


def _context_task(requirements: RequirementsDoc, model: DesignModel) -> str:
    """Requirements, design, decision log and known problems."""
    rest = model.model_copy(update={"decisions": []})
    parts = [
        f"Approved requirements:\n{render_requirements(requirements)}",
        f"Current design:\n{design_json(rest)}",
        f"Decision log:\n{decision_log(model.decisions)}",
    ]
    findings = check(model, requirements)
    if findings:
        parts.append("Known problems of the current design:\n" + _lines(findings))
    return "\n\n".join(parts)


def _plan_task(
    requirements: RequirementsDoc, model: DesignModel, request: str, focus: str | None
) -> str:
    parts = [_context_task(requirements, model)]
    if focus:
        element = elements(model).get(focus)
        detail = f":\n{element}" if element else " (not found in the model)"
        parts.append(f"The developer points at {focus}{detail}")
    parts.append(f"Change requested by the developer:\n{request}")
    return "\n\n".join(parts)


def _lines(findings: list[Finding]) -> str:
    return "\n".join(f"- {f.rule} ({f.element}): {f.message}" for f in findings)


def _problems(before: DesignModel, applied: Applied, requirements: RequirementsDoc) -> list[str]:
    """Edits that failed plus error findings the change introduced."""
    known = {(f.rule, f.element) for f in check(before, requirements) if f.severity == "error"}
    new = [
        f for f in check(applied.model, requirements)
        if f.severity == "error" and (f.rule, f.element) not in known
    ]  # fmt: skip
    return [*applied.errors, *(f"{f.rule} ({f.element}): {f.message}" for f in new)]


def _listed(problems: list[str], title: str = "Problems") -> str:
    return f"\n{title}:\n" + "\n".join(f"- {p}" for p in problems) if problems else ""


def _renames(edits: list[Edit]) -> list[tuple[str, str]]:
    renames = []
    for edit in edits:
        match edit:
            case RenameClass(old=old, new=new):
                renames.append((f"class:{old}", f"class:{new}"))
            case RenameActor(old=old, new=new):
                renames.append((f"actor:{old}", f"actor:{new}"))
            case RenameComponent(old=old, new=new):
                renames.append((f"component:{old}", f"component:{new}"))
    return renames
