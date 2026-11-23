"""Code ↔ design drift (P7): pure and deterministic; it never calls a model or writes files.

Design → code comes from P4's alignment checks; code → design is the reverse comparison (public
classes, operations and attributes in the code that the class diagram does not show). Items that
already existed when the code phase was approved are reported separately as `accepted`, so the
drift list shows what changed since, for example after a hand edit.
"""

import tomllib
from collections.abc import Mapping

from pydantic import ValidationError

from aise.adapters import ClassModel, CodeModel, LanguageAdapter
from aise.phases.codegen import CodePlan, CodePlanContractError, check_code, load_plan
from aise.phases.codegen.render import RuntimeContractError
from aise.phases.design.model import DesignModel, DesignModelError, load_model, parse_model
from aise.phases.maintenance.models import CodeDrift, DriftItem, Repair
from aise.store import Workspace
from aise.store.requirements import RequirementsDoc, parse

SYNCABLE = {
    "class-missing",
    "attribute-missing",
    "attribute-visibility",
    "attribute-type",
    "operation-missing",
    "operation-visibility",
    "operation-signature",
    "class-extra",
    "operation-extra",
    "attribute-extra",
}
ALIGNMENT = SYNCABLE | {
    "class-external",
    "operation-duplicate",
    "attribute-duplicate",
    "duplicate-design-class",
    "stereotype-mismatch",
    "relation-missing",
    "class-component",
    "component-import",
    "sequence-call",
    "async-target",
    "missing-planned-file",
    "unplanned-source",
    "trace-tag",
}
_EXCEPTION_BASES = ("Exception", "Error", "Warning")


def code_design_drift(
    workspace: Workspace, adapter: LanguageAdapter, approved_sha: str | None = None
) -> CodeDrift:
    """Drift of the working tree; `approved_sha` (the code approval) marks pre-existing items."""
    try:
        design = load_model(workspace)
        plan = load_plan(workspace)
        requirements = workspace.requirements()
    except (DesignModelError, CodePlanContractError, RuntimeContractError, ValueError) as exc:
        item = DriftItem(
            layer="design_code",
            rule="inputs-unreadable",
            subject="project",
            message=f"design or code plan cannot be read: {exc}"[:500],
            repair=["code_follows_design"],
        )
        return CodeDrift(in_sync=False, items=[item])
    if design is None:
        return CodeDrift(in_sync=True)
    files = _source(workspace)
    current = drift_items(design, plan, requirements, files, adapter)
    current += _trace_items(workspace)
    baseline: set[tuple[str, str, str]] = set()
    if approved_sha is not None:
        baseline = {item.key() for item in _items_at(workspace, adapter, approved_sha)}
    new = [item for item in current if item.key() not in baseline]
    accepted = [
        item.model_copy(update={"accepted": True}) for item in current if item.key() in baseline
    ]
    return CodeDrift(in_sync=not new, items=new, accepted=accepted, baseline_sha=approved_sha)


def drift_items(
    design: DesignModel,
    plan: CodePlan,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    adapter: LanguageAdapter,
) -> list[DriftItem]:
    model = adapter.code_model(files)
    items: list[DriftItem] = []
    for finding in check_code(plan, design, requirements, files, model):
        if finding.severity != "error" or finding.rule not in ALIGNMENT:
            continue
        subject = (
            f"class:{finding.element}"
            if finding.element
            else (finding.design_ref or finding.path or finding.rule)
        )
        items.append(
            DriftItem(
                layer="design_code",
                rule=finding.rule,
                subject=subject,
                message=finding.message,
                path=finding.path,
                repair=_repair(finding.rule),
            )
        )
    items += reverse_items(design, model)
    return _unique(items)


def reverse_items(design: DesignModel, model: CodeModel) -> list[DriftItem]:
    """Public code elements the class diagram does not show."""
    designed = {c.name: c for c in design.classes}
    paths = {module.name: module.path for module in model.modules}
    items: list[DriftItem] = []
    for code_class in model.classes():
        path = paths.get(code_class.module)
        if code_class.name not in designed:
            if _is_detail(code_class):
                continue
            items.append(
                DriftItem(
                    layer="code_design",
                    rule="class-extra",
                    subject=f"class:{code_class.name}",
                    message=f"{code_class.qualname} is not in the class diagram",
                    path=path,
                    repair=_repair("class-extra"),
                )
            )
            continue
        approved = designed[code_class.name]
        operations = {visible_name(op.name) for op in approved.operations}
        attributes = {visible_name(attr.name) for attr in approved.attributes}
        for method in code_class.methods:
            name = visible_name(method.name)
            if method.name.startswith("__") or method.visibility != "public":
                continue
            if method.kind == "property":
                if name not in attributes and name not in operations:
                    items.append(_extra_attribute(code_class, name, path))
                continue
            if name not in operations:
                items.append(
                    DriftItem(
                        layer="code_design",
                        rule="operation-extra",
                        subject=f"class:{code_class.name}.{name}",
                        message=f"{code_class.name}.{name}() is not in the class diagram",
                        path=path,
                        repair=_repair("operation-extra"),
                    )
                )
        for attribute in code_class.attributes:
            name = visible_name(attribute.name)
            if attribute.visibility == "public" and name not in attributes:
                items.append(_extra_attribute(code_class, name, path))
    return items


def visible_name(name: str) -> str:
    if name.startswith("__") and name.endswith("__"):
        return name
    return name.lstrip("_")


def _extra_attribute(code_class: ClassModel, name: str, path: str | None) -> DriftItem:
    return DriftItem(
        layer="code_design",
        rule="attribute-extra",
        subject=f"class:{code_class.name}.{name}",
        message=f"{code_class.name}.{name} is not in the class diagram",
        path=path,
        repair=_repair("attribute-extra"),
    )


def _is_detail(code_class: ClassModel) -> bool:
    """Implementation details that a design does not need to show."""
    if code_class.name.startswith("_"):
        return True
    return any(base.split(".")[-1].endswith(_EXCEPTION_BASES) for base in code_class.bases)


def _repair(rule: str) -> list[Repair]:
    if rule in SYNCABLE:
        return ["code_follows_design", "design_follows_code"]
    return ["code_follows_design"]


def _trace_items(workspace: Workspace) -> list[DriftItem]:
    index = workspace.trace_index()
    items = []
    for ref in index.dangling():
        if ref.path.startswith(("src/", "tests/")):
            items.append(
                DriftItem(
                    layer="trace",
                    rule="trace-dangling",
                    subject=ref.path,
                    message=f"line {ref.line} traces to unknown {', '.join(ref.ids)}",
                    path=ref.path,
                    repair=["code_follows_design"],
                )
            )
    return items


def _source(workspace: Workspace) -> dict[str, str]:
    files = {}
    for path in workspace.files():
        if path.startswith("src/"):
            try:
                files[path] = workspace.read(path)
            except UnicodeDecodeError:
                continue
    return files


def _items_at(workspace: Workspace, adapter: LanguageAdapter, sha: str) -> list[DriftItem]:
    """The drift items of the approved commit (design and code as they were approved)."""
    design_text = workspace.read_at(sha, "design/design.json")
    pyproject = workspace.read_at(sha, "pyproject.toml")
    requirements_text = workspace.read_at(sha, "requirements.md")
    if design_text is None or pyproject is None or requirements_text is None:
        return []
    try:
        design = parse_model(design_text)
        plan = _plan_from(pyproject)
        requirements = parse(requirements_text)
    except (DesignModelError, CodePlanContractError, ValueError):
        return []
    files = {}
    for path in workspace.files():
        if path.startswith("src/"):
            text = workspace.read_at(sha, path)
            if text is not None:
                files[path] = text
    return drift_items(design, plan, requirements, files, adapter)


def _plan_from(pyproject: str) -> CodePlan:
    try:
        plan_json = tomllib.loads(pyproject)["tool"]["aise"]["codegen"]["plan"]
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        raise CodePlanContractError(f"no code plan in the approved pyproject.toml: {exc}") from exc
    if not isinstance(plan_json, str):
        raise CodePlanContractError("tool.aise.codegen.plan must be a JSON string")
    try:
        return CodePlan.model_validate_json(plan_json)
    except ValidationError as exc:
        raise CodePlanContractError(f"invalid approved code plan: {exc}") from exc


def _unique(items: list[DriftItem]) -> list[DriftItem]:
    seen: set[tuple[str, str, str]] = set()
    result = []
    for item in items:
        if item.key() not in seen:
            seen.add(item.key())
            result.append(item)
    return result
