"""Traceability and design conformance, shown instead of enforced (C2, C5).

The design conformance and trace rules only advise since the walkthroughs (see
phases/codegen/advisory.py). This module makes them visible: every requirement with its design,
code and tests on the overview, and the places where the code deviates from the approved design,
with one request that aligns them.
"""

from dataclasses import dataclass, field

from aise.phases.codegen.advisory import ADVISORY_CODE_RULES
from aise.phases.codegen.checks import check_code_and_types
from aise.phases.codegen.models import CodeFinding
from aise.phases.codegen.render import load_plan
from aise.phases.design import DesignModelError, load_model
from aise.store import ArtifactKind
from aise.store.errors import ArtifactFormatError
from aise.web.projects import Project
from aise.workflow import Phase, Status


@dataclass(frozen=True)
class TraceRow:
    id: str
    title: str
    design: bool
    code: bool
    test: bool


@dataclass(frozen=True)
class Conformance:
    rows: list[TraceRow] = field(default_factory=list)
    deviations: list[str] = field(default_factory=list)  # code that deviates from the design

    @property
    def covered(self) -> int:
        return sum(row.design and row.code and row.test for row in self.rows)


def code_findings(project: Project) -> list[CodeFinding]:
    """P4's checks over the current source (empty before the code exists or when unreadable)."""
    workflow = project.workflow
    if workflow.status().phases[Phase.CODE].status is Status.NOT_STARTED:
        return []
    workspace = workflow.workspace
    try:
        plan = load_plan(workspace)
        design = load_model(workspace)
        if design is None:
            return []
        files = {  # the same source set the code agent checks on approval
            path: workspace.read(path)
            for path in workspace.files()
            if path.startswith("src/") or path in {"README.md", "pyproject.toml"}
        }
        return check_code_and_types(
            plan, design, workspace.requirements(), files, workflow.adapter.code_model(files)
        )
    except (ValueError, DesignModelError, ArtifactFormatError, OSError):
        return []


def _text(item: CodeFinding) -> str:
    return f"{item.rule} ({item.element or item.path}): {item.message}"


def code_errors(project: Project) -> list[str]:
    return [_text(item) for item in code_findings(project) if item.severity == "error"]


def conformance(project: Project) -> Conformance:
    workspace = project.workflow.workspace
    try:
        requirements = workspace.requirements().requirements
    except (ArtifactFormatError, ValueError, OSError):
        return Conformance()
    index = workspace.trace_index()
    rows = []
    for requirement in requirements:
        kinds = {ref.kind for ref in index.realisations(requirement.id)}
        rows.append(
            TraceRow(
                requirement.id,
                requirement.title,
                design=ArtifactKind.DIAGRAM in kinds,
                code=ArtifactKind.CODE in kinds,
                test=ArtifactKind.TEST in kinds,
            )
        )
    deviations = [
        _text(item)
        for item in code_findings(project)
        if item.severity == "warning" and item.rule in ADVISORY_CODE_RULES
    ]
    return Conformance(rows, deviations)


def align_instruction(deviations: list[str]) -> str:
    listed = "\n".join(f"- {item}" for item in deviations[:40])
    return (
        "Make the code follow the approved design at exactly these places, changing as little "
        f"else as possible; keep the behaviour the tests check:\n{listed}"
    )
