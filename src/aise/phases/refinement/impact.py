"""What a design change touches: elements, views, requirements, and phases that become stale.
Pure; used to explain a proposal before the developer accepts it."""

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel

from aise.phases.design.model import DesignModel
from aise.phases.design.render import render
from aise.store.requirements import RequirementsDoc
from aise.workflow import Phase, PhaseState, Status


class Impact(BaseModel):
    added: list[str] = []  # element addresses: class:Task, UC-3, node:Laptop, D-2, …
    changed: list[str] = []
    renamed: list[tuple[str, str]] = []
    removed: list[str] = []
    views: list[str] = []  # design/*.mmd paths whose rendering changes (or appear/disappear)
    requirements: list[str] = []  # requirements whose design elements change
    stale_phases: list[Phase] = []  # approved phases after design that accepting makes stale

    @property
    def empty(self) -> bool:
        return not (self.added or self.changed or self.renamed or self.removed or self.views)

    def text(self) -> str:
        if self.empty:
            return "No change to the design."
        lines = []
        for label, items in (
            ("Added", self.added),
            ("Renamed", [f"{old} → {new}" for old, new in self.renamed]),
            ("Changed", self.changed),
            ("Removed", self.removed),
            ("Diagrams", self.views),
            ("Requirements affected", self.requirements),
            ("Becomes stale on accept", [p.value for p in self.stale_phases]),
        ):
            if items:
                lines.append(f"{label}: {', '.join(items)}")
        return "\n".join(lines)


def elements(model: DesignModel) -> dict[str, dict[str, Any]]:
    """Every addressable element of the model with its content."""
    result: dict[str, dict[str, Any]] = {}
    for kind, items in (
        ("actor", model.actors),
        ("class", model.classes),
        ("sequence", model.sequences),
        ("component", model.components),
        ("node", model.nodes),
    ):
        for item in items:
            result[f"{kind}:{item.name}"] = item.model_dump()
    for use_case in model.use_cases:
        result[use_case.id] = use_case.model_dump()
    for decision in model.decisions:
        result[decision.id] = decision.model_dump()
    return result


def impact(
    before: DesignModel,
    after: DesignModel,
    requirements: RequirementsDoc,
    states: Mapping[Phase, PhaseState],
    renames: Iterable[tuple[str, str]] = (),
) -> Impact:
    """`renames`: (old, new) addresses known from the edits; others are guessed when an
    element reappears unchanged under a new name."""
    old, new = elements(before), elements(after)
    removed = [a for a in old if a not in new]
    added = [a for a in new if a not in old]
    renamed = [(o, n) for o, n in renames if o in removed and n in added]
    for o in removed:
        for n in added:
            known = any(o == r[0] or n == r[1] for r in renamed)
            same_kind = o.split(":")[0] == n.split(":")[0]
            if not known and same_kind and _without_name(old[o]) == _without_name(new[n]):
                renamed.append((o, n))
    removed = [a for a in removed if all(a != o for o, _ in renamed)]
    added = [a for a in added if all(a != n for _, n in renamed)]
    changed = [a for a in new if a in old and new[a] != old[a]]

    old_views, new_views = render(before), render(after)
    views = [p for p in {**old_views, **new_views} if old_views.get(p) != new_views.get(p)]

    touched = [*added, *changed, *removed, *(o for o, _ in renamed), *(n for _, n in renamed)]
    affected = {r for address in touched for r in _requirements(address, old, new, before, after)}
    known_ids = [r.id for r in requirements.requirements]
    result = Impact(
        added=added,
        changed=changed,
        renamed=renamed,
        removed=removed,
        views=views,
        requirements=[r for r in known_ids if r in affected],
    )
    if not result.empty:
        later = list(Phase)[list(Phase).index(Phase.DESIGN) + 1 :]
        result.stale_phases = [
            p for p in later if p in states and states[p].status is Status.APPROVED
        ]
    return result


def _without_name(content: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in content.items() if k != "name"}


def _requirements(
    address: str,
    old: dict[str, dict[str, Any]],
    new: dict[str, dict[str, Any]],
    before: DesignModel,
    after: DesignModel,
) -> set[str]:
    found: set[str] = set()
    for content, model in ((old.get(address), before), (new.get(address), after)):
        if content is None:
            continue
        found |= set(content.get("requirements", []))
        if address.startswith("sequence:"):  # a sequence realises its use case
            use_case = next((u for u in model.use_cases if u.id == content["use_case"]), None)
            found |= set(use_case.requirements) if use_case else set()
    return found
