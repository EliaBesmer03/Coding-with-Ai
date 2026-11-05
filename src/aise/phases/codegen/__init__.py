"""P4 code generation: public contracts shared with testing, deployment and maintenance."""

from aise.phases.codegen.agent import CodeAgent
from aise.phases.codegen.checks import check_code
from aise.phases.codegen.edits import AppliedCode, EditConflictError, apply_edits
from aise.phases.codegen.models import (
    AddFile,
    CodeContract,
    CodeFinding,
    CodePlan,
    DeleteFile,
    Dependency,
    FileEdit,
    GeneratedFile,
    GenerationUnit,
    PlannedFile,
    ReplaceFile,
    RuntimeSpec,
)
from aise.phases.codegen.planning import check_plan
from aise.phases.codegen.render import (
    CodePlanContractError,
    load_plan,
    load_runtime,
    render_pyproject,
    render_readme,
)

__all__ = [
    "AddFile",
    "AppliedCode",
    "CodeAgent",
    "CodeContract",
    "CodeFinding",
    "CodePlan",
    "CodePlanContractError",
    "DeleteFile",
    "Dependency",
    "EditConflictError",
    "FileEdit",
    "GeneratedFile",
    "GenerationUnit",
    "PlannedFile",
    "ReplaceFile",
    "RuntimeSpec",
    "apply_edits",
    "check_code",
    "check_plan",
    "load_plan",
    "load_runtime",
    "render_pyproject",
    "render_readme",
]
