"""Stable requirement IDs: the code numbers requirements, never the LLM."""

import re

from aise.phases.requirements.models import Draft
from aise.store import Workspace
from aise.store.requirements import FILE, Requirement, RequirementsDoc

PREFIX = {"functional": "REQ", "non-functional": "NFR", "constraint": "CON"}
_HEADING = re.compile(r"^##\s+(REQ|NFR|CON)-(\d+)\b", re.MULTILINE)


def highest_used(workspace: Workspace) -> dict[str, int]:
    """Highest number per prefix in any version of requirements.md (deleted ones count too)."""
    versions = [workspace.read_at(c.sha, FILE) for c in workspace.history(FILE, limit=1000)]
    if (workspace.root / FILE).exists():
        versions.append(workspace.read(FILE))
    highest: dict[str, int] = {}
    for text in versions:
        for prefix, number in _HEADING.findall(text or ""):
            highest[prefix] = max(highest.get(prefix, 0), int(number))
    return highest


def assign_ids(
    draft: Draft, previous: RequirementsDoc | None, highest: dict[str, int], project: str
) -> RequirementsDoc:
    """Keep a valid existing ID (same prefix, not used twice); number everything else above
    the highest number ever used for its prefix."""
    existing = {r.id for r in previous.requirements} if previous else set()
    counters = dict(highest)
    for requirement_id in existing:
        prefix, number = requirement_id.split("-")
        counters[prefix] = max(counters.get(prefix, 0), int(number))
    taken: set[str] = set()
    requirements = []
    for item in draft.requirements:
        prefix = PREFIX[item.type]
        keep = item.existing_id
        valid = keep is not None and keep in existing and keep.startswith(f"{prefix}-")
        if keep is not None and valid and keep not in taken:
            requirement_id = keep
        else:
            counters[prefix] = counters.get(prefix, 0) + 1
            requirement_id = f"{prefix}-{counters[prefix]}"
        taken.add(requirement_id)
        requirements.append(
            Requirement(
                id=requirement_id,
                title=item.title,
                type=item.type,
                priority=item.priority,
                source=item.source,
                description=item.description,
                acceptance=item.acceptance,
            )
        )
    return RequirementsDoc(
        project=previous.project if previous else project,
        version=previous.version if previous else 0,
        requirements=requirements,
        open_questions=draft.open_questions,
    )
