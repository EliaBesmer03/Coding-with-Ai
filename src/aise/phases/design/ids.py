"""Stable use case (UC-n) and decision (D-n) IDs: the code numbers them, never the LLM.

Same policy as requirement IDs: an existing ID is kept, everything else is numbered above the
highest number ever used in any version of design/design.json."""

import re

from aise.phases.design.model import DESIGN_FILE, DesignModel
from aise.store import Workspace

_ID = re.compile(r'"id"\s*:\s*"(UC|D)-([1-9][0-9]*)"')


def highest_design_ids(workspace: Workspace) -> dict[str, int]:
    versions = [
        workspace.read_at(c.sha, DESIGN_FILE) for c in workspace.history(DESIGN_FILE, limit=1000)
    ]
    if (workspace.root / DESIGN_FILE).exists():
        versions.append(workspace.read(DESIGN_FILE))
    highest: dict[str, int] = {}
    for text in versions:
        for prefix, number in _ID.findall(text or ""):
            highest[prefix] = max(highest.get(prefix, 0), int(number))
    return highest


def _numbering(
    ids: list[str], existing: set[str], prefix: str, highest: dict[str, int]
) -> tuple[list[str], dict[str, str]]:
    """Final IDs in order, and each proposed ID (first occurrence) mapped to its final ID."""
    existing = {i for i in existing if re.fullmatch(rf"{prefix}-[1-9][0-9]*", i)}
    counter = highest.get(prefix, 0)
    for kept in existing:
        counter = max(counter, int(kept.split("-")[1]))
    final: list[str] = []
    mapping: dict[str, str] = {}
    for proposed in ids:
        if proposed in existing and proposed not in final:
            assigned = proposed
        else:
            counter += 1
            assigned = f"{prefix}-{counter}"
        final.append(assigned)
        mapping.setdefault(proposed, assigned)
    return final, mapping


def assign_design_ids(
    model: DesignModel, previous: DesignModel | None, highest: dict[str, int]
) -> DesignModel:
    """A copy of `model` with final UC-n / D-n IDs; references to use cases follow."""
    result = model.model_copy(deep=True)
    old_use_cases = {u.id for u in previous.use_cases} if previous else set()
    old_decisions = {d.id for d in previous.decisions} if previous else set()

    use_case_ids, renamed = _numbering(
        [u.id for u in result.use_cases], old_use_cases, "UC", highest
    )
    for use_case, final in zip(result.use_cases, use_case_ids, strict=True):
        use_case.id = final
    decision_ids, _ = _numbering([d.id for d in result.decisions], old_decisions, "D", highest)
    for decision, final in zip(result.decisions, decision_ids, strict=True):
        decision.id = final

    for sequence in result.sequences:
        sequence.use_case = renamed.get(sequence.use_case, sequence.use_case)
    for decision in result.decisions:
        decision.elements = [renamed.get(e, e) for e in decision.elements]
    return result
