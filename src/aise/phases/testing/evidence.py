"""Authenticate persisted P5 evidence against git history and current files.

Everything here is read-only: the approval guard, the evidence-consuming revise actions and the
web view share these checks so "current evidence" means the same thing everywhere.
"""

from aise.phases.codegen import CodePlanContractError, load_plan
from aise.phases.testing.models import CompletedExecution, MutationReport, RunSequence, TestPlan
from aise.phases.testing.render import (
    DEFECT_PROOF_FILE,
    MUTATION_FILE,
    PLAN_FILE,
    REPORT_FILE,
    render_run,
)
from aise.phases.testing.staging import canonical_sha256, fingerprint, input_fingerprints
from aise.store import ArtifactKind, Commit, Workspace
from aise.workflow import GateError, Phase

CODE_AGENT = f"{Phase.CODE}-agent"
_METADATA = frozenset({PLAN_FILE, REPORT_FILE, MUTATION_FILE, DEFECT_PROOF_FILE})


def current_test_files(workspace: Workspace) -> dict[str, str]:
    """Every current test file that enters the tests fingerprint (P5 metadata excluded)."""
    return {
        path: workspace.read(path)
        for path in workspace.files(ArtifactKind.TEST)
        if path not in _METADATA
    }


def current_tests_sha256(workspace: Workspace) -> str:
    return fingerprint(
        {path: content.encode() for path, content in current_test_files(workspace).items()}
    )


def newest_commit(workspace: Workspace, *paths: str) -> Commit | None:
    """The newest commit touching any of `paths`, found through path-filtered history.

    Path-filtered history is not bounded by unrelated workflow-state commits, so evidence stays
    reachable however many questions, status changes or proposals follow it.
    """
    newest: Commit | None = None
    for path in paths:
        found = workspace.history(path, limit=1)
        if not found:
            continue
        if newest is None or workspace.is_ancestor(newest.sha, found[0].sha):
            newest = found[0]
    return newest


def authenticate_report(workspace: Workspace, sequence: RunSequence) -> Commit:
    """Return the agent commit holding exactly the current report, or refuse."""
    evidence = newest_commit(workspace, REPORT_FILE)
    if evidence is None:
        raise GateError("the test evidence commit cannot be authenticated")
    if evidence.author.kind != "agent":
        raise GateError("the current test report was changed by a developer after its run")
    current = workspace.read(REPORT_FILE)
    if workspace.read_at(evidence.sha, REPORT_FILE) != current:
        raise GateError(f"{REPORT_FILE} changed after the authenticated test evidence")
    if current.encode() != render_run(sequence).encode():
        raise GateError("the test report does not match its persisted evidence")
    return evidence


def authenticate_evidence(workspace: Workspace, plan: TestPlan, sequence: RunSequence) -> Commit:
    """Authenticate the report commit and every input it binds from git history.

    The plan need not be rewritten in the report commit: a re-run of an unchanged suite records
    only the report. The plan's newest commit must instead be an agent commit at or before the
    evidence commit, with the bytes the evidence commit saw, and the report's own plan hash binds
    its content. Managed test files changed after the evidence must not come from a developer.
    """
    evidence = authenticate_report(workspace, sequence)
    plan_commit = newest_commit(workspace, PLAN_FILE)
    if plan_commit is None:
        raise GateError("the test plan has no authenticated commit")
    if plan_commit.author.kind != "agent":
        raise GateError("the test plan was changed by a developer after its run")
    if not workspace.is_ancestor(plan_commit.sha, evidence.sha):
        raise GateError("the test plan changed after the authenticated test evidence")
    if workspace.read_at(evidence.sha, PLAN_FILE) != workspace.read(PLAN_FILE):
        raise GateError(f"{PLAN_FILE} changed after the authenticated test evidence")
    for managed in plan.managed_files:
        latest = newest_commit(workspace, managed.path)
        if latest is None:
            raise GateError(f"test file {managed.path} has no committed history")
        if workspace.is_ancestor(latest.sha, evidence.sha):
            continue
        if latest.author.kind == "developer":
            raise GateError(
                f"test file {managed.path} was changed by a developer after the final run"
            )
        if workspace.read_at(evidence.sha, managed.path) != workspace.read(managed.path):
            raise GateError(f"test file {managed.path} was changed after the final run")
    return evidence


def accepted_code_fix_commit(workspace: Workspace, report_commit: Commit) -> Commit:
    """The accepted P4 commit that introduced the current source after a failed report.

    The newest commit touching the source fingerprint inputs (`src/**`, `pyproject.toml`) must
    come strictly after the report commit and be authored by the code agent; anything else would
    bind the re-run to the wrong or to an unaccepted product change.
    """
    latest = newest_commit(workspace, "src", "pyproject.toml")
    if latest is None or workspace.is_ancestor(latest.sha, report_commit.sha):
        raise GateError("no approved code change has been recorded since the failed run")
    if latest.author.kind != "agent" or latest.author.name != CODE_AGENT:
        raise GateError(
            "the newest source change after the failed run is not an accepted code-phase fix"
        )
    return latest


def final_evidence_problem(
    workspace: Workspace, plan: TestPlan, sequence: RunSequence
) -> str | None:
    """Why the persisted evidence is not current passing approval evidence, or None.

    This is the fingerprint and git-authentication half of the approval guard. It never writes;
    the guard additionally revalidates approved P4 inputs and run evidence structure.
    """
    final_id = sequence.final_full_run_id
    if final_id is None:
        return "test approval requires a completed passing full test run"
    final = sequence.runs[-1]
    if final.id != final_id or final.kind != "full":
        return "the final full test run is not the last linked record"
    execution = final.execution
    if (
        not isinstance(execution, CompletedExecution)
        or execution.report.status != "passed"
        or any(item.severity == "error" for item in final.findings)
    ):
        return "the final full test run is not passing or has invalid evidence"
    if final.source_commit_sha is None:
        return "the final full test run has no source commit"
    try:
        inputs = input_fingerprints(workspace, load_plan(workspace))
        tests_sha256 = current_tests_sha256(workspace)
    except (OSError, ValueError, CodePlanContractError) as exc:
        return f"current test inputs cannot be fingerprinted: {exc}"
    if plan.inputs != inputs:
        return "the current test plan is stale: approved inputs changed"
    if final.source_sha256 != plan.inputs.source_sha256:
        return "test evidence is stale because the source changed"
    if final.plan_sha256 != canonical_sha256(plan):
        return "test evidence is stale because the test plan changed"
    if final.tests_sha256 != tests_sha256:
        return "test evidence is stale because the test files changed"
    try:
        authenticate_evidence(workspace, plan, sequence)
    except GateError as exc:
        return str(exc)
    except (OSError, ValueError) as exc:
        return f"test evidence cannot be authenticated: {exc}"
    return None


def mutation_report_is_current(
    workspace: Workspace,
    plan: TestPlan,
    report: MutationReport,
) -> bool:
    """True only when the mutation evidence was produced for the current plan, suite and source."""
    try:
        tests_sha256 = current_tests_sha256(workspace)
        inputs = input_fingerprints(workspace, load_plan(workspace))
    except (OSError, ValueError, CodePlanContractError):
        return False
    return (
        plan.inputs == inputs
        and report.plan_sha256 == canonical_sha256(plan)
        and report.tests_sha256 == tests_sha256
        and report.source_sha256 == plan.inputs.source_sha256
    )
