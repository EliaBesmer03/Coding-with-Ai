"""P7 developer actions on a workflow: inspect drift and repair it in either direction.

P7 never writes artefacts: design follows code becomes a P3 design proposal (accepted by the
developer through the design agent), code follows design becomes a P4 revision.
"""

from aise.adapters import LanguageAdapter
from aise.phases.design.ids import highest_design_ids
from aise.phases.design.model import load_model
from aise.phases.maintenance.drift import code_design_drift
from aise.phases.maintenance.models import CodeDrift, DriftItem
from aise.phases.maintenance.sync import code_instruction, design_edits_from_code
from aise.phases.refinement.edits import EditList
from aise.workflow import (
    GateError,
    Phase,
    PhaseOutcome,
    ProposalOption,
    Workflow,
    new_proposal,
)

DESIGN_REQUEST = "Make the design follow the code (P7 drift repair)."


def drift(workflow: Workflow, adapter: LanguageAdapter | None = None) -> CodeDrift:
    """Current drift; items present at the code approval are reported as accepted."""
    approved = workflow.state.phases[Phase.CODE].approved_sha
    return code_design_drift(workflow.workspace, adapter or workflow.adapter, approved)


def _selected(report: CodeDrift, subjects: list[str] | None) -> list[DriftItem]:
    items = report.items
    if subjects:
        wanted = set(subjects)
        items = [item for item in items if item.subject in wanted]
    if not items:
        raise GateError("there is no drift to repair")
    return items


async def design_follows_code(
    workflow: Workflow, subjects: list[str] | None = None
) -> PhaseOutcome:
    """Prepare a design proposal whose typed edits make the class diagram match the code."""
    report = drift(workflow)
    items = [i for i in _selected(report, subjects) if "design_follows_code" in i.repair]
    if not items:
        raise GateError("none of these findings can be fixed by changing the design")
    design = load_model(workflow.workspace)
    if design is None:
        raise GateError("there is no design to update")
    source = {
        path: workflow.workspace.read(path)
        for path in workflow.workspace.files()
        if path.startswith("src/")
    }
    model = workflow.adapter.code_model(source)
    sync = design_edits_from_code(design, model, items, highest_design_ids(workflow.workspace))
    if not sync.edits:
        raise GateError("no design edit applies: " + "; ".join(sync.skipped[:5]))
    lines = [
        "Design follows code: the class diagram is updated to what the code does.",
        "Edits:",
        *(f"- {effect}" for effect in sync.effects),
    ]
    if sync.skipped:
        lines += ["Not covered (needs code follows design):", *(f"- {s}" for s in sync.skipped)]
    impact = "\n".join(lines)
    option = ProposalOption(
        title="Design follows code",
        explanation="Computed from the code model; no model was used.",
        impact_text=impact,
        payload={"edits": EditList(edits=sync.edits).model_dump(mode="json")["edits"]},
    )
    proposal = new_proposal(workflow.workspace, Phase.DESIGN, impact, [option])
    await workflow.propose(Phase.DESIGN, proposal, DESIGN_REQUEST)
    return PhaseOutcome(summary=impact, proposal=proposal)


async def code_follows_design(
    workflow: Workflow, subjects: list[str] | None = None
) -> PhaseOutcome:
    """Ask the code agent for a revision that removes the drift (a P4 proposal)."""
    items = _selected(drift(workflow), subjects)
    return await workflow.revise(Phase.CODE, code_instruction(items))


async def settle(workflow: Workflow) -> CodeDrift:
    """Re-check drift; clear the workflow's drift suspicion when code and design agree."""
    report = drift(workflow)
    if report.in_sync:
        await workflow.clear_drift_suspicion("P7: code and design in sync")
    return report
