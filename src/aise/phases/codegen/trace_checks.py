"""Traceability checks over generated in-memory artefacts using the store's real index."""

import ast
import re
from collections.abc import Mapping

from aise.adapters import ClassModel, CodeModel
from aise.adapters.python.traces import extract_tags
from aise.phases.codegen.models import CodeFinding, CodePlan
from aise.phases.design.model import DesignModel
from aise.store import ArtifactKind
from aise.store.requirements import RequirementsDoc
from aise.store.trace import TraceIndex, TraceIssue, TraceRef, extracted_refs, file_level_refs


def trace_findings(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    model: CodeModel,
) -> list[CodeFinding]:
    index = _in_memory_trace_index(plan, design, requirements, files)
    found = [
        _error(
            "trace-tag",
            f"invalid trace tag at line {issue.line}: {issue.message}",
            path=issue.path,
        )
        for issue in index.issues
    ]
    for dangling in index.dangling():
        for trace_id in dangling.ids:
            found.append(
                _error(
                    "trace-dangling",
                    f"trace tag points to unknown id or design address {trace_id}",
                    path=dangling.path,
                    element=trace_id,
                )
            )

    design_classes = {item.name for item in design.classes if item.stereotype != "external"}
    for code_class in model.classes():
        if code_class.name not in design_classes:
            continue
        path = _class_path(code_class, model)
        expected = f"class:{code_class.name}"
        if expected not in index.ids_of(path, code_class.name):
            found.append(
                _error(
                    "trace-class",
                    f"generated design class needs adjacent trace tag for {expected}",
                    path=path,
                    element=code_class.name,
                    design_ref=expected,
                )
            )

    for (path, element), expected_ids in _interaction_trace_requirements(
        design, requirements, model
    ).items():
        missing = sorted(expected_ids - set(index.ids_of(path, element)))
        if missing:
            found.append(
                _error(
                    "trace-interaction",
                    f"interaction method is missing trace ids {missing}",
                    path=path,
                    element=element,
                )
            )

    coverage_targets = [item.id for item in requirements.requirements if item.type == "functional"]
    coverage_targets += [item.id for item in design.use_cases]
    coverage_targets += [
        f"class:{item.name}" for item in design.classes if item.stereotype != "external"
    ]
    for target in sorted(coverage_targets):
        if not any(ref.kind is ArtifactKind.CODE for ref in index.realisations(target)):
            found.append(
                _error(
                    "trace-coverage",
                    f"{target} has no code realisation",
                    element=target,
                    design_ref=target,
                )
            )
    return found


def complete_interaction_traces(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
    model: CodeModel,
) -> dict[str, str]:
    """Add the trace ids an interaction method must carry but lacks, as one extra
    `# @trace -> …` line above its definition. aise derives these ids from the sequences, so no
    model has to guess them (found in the habit-tracker walkthrough: P4 failed on six missing
    ids that neither the writer nor its repair added). Existing tags stay as they are."""
    index = _in_memory_trace_index(plan, design, requirements, files)
    missing_by_file: dict[str, list[tuple[str, list[str]]]] = {}
    for (path, element), expected in _interaction_trace_requirements(
        design, requirements, model
    ).items():
        missing = sorted(expected - set(index.ids_of(path, element)))
        if missing and path.endswith(".py") and path in files:
            missing_by_file.setdefault(path, []).append((element, missing))
    completed = dict(files)
    for path, items in missing_by_file.items():
        completed[path] = _insert_tags(files[path], items)
    return completed


def _insert_tags(text: str, items: list[tuple[str, list[str]]]) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return text
    starts: dict[str, int] = {}

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                qualname = f"{prefix}{node.name}"
                starts[qualname] = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                if isinstance(node, ast.ClassDef):
                    visit(node.body, f"{qualname}.")

    visit(tree.body, "")
    lines = text.splitlines(keepends=True)
    inserts = sorted(
        ((starts[element], ids) for element, ids in items if element in starts), reverse=True
    )
    for line, ids in inserts:
        target = lines[line - 1]
        indent = target[: len(target) - len(target.lstrip())]
        lines.insert(line - 1, f"{indent}# @trace -> {', '.join(ids)}\n")
    return "".join(lines)


def _in_memory_trace_index(
    plan: CodePlan,
    design: DesignModel,
    requirements: RequirementsDoc,
    files: Mapping[str, str],
) -> TraceIndex:
    refs: list[TraceRef] = []
    issues: list[TraceIssue] = []
    definitions: dict[str, TraceRef] = {}
    for number, requirement in enumerate(requirements.requirements, start=1):
        definitions[requirement.id] = TraceRef(
            path="requirements.md",
            kind=ArtifactKind.REQUIREMENTS,
            element=requirement.id,
            line=number,
            ids=[],
        )
    for number, use_case in enumerate(design.use_cases, start=1):
        ref = TraceRef(
            path="design/use-case.mmd",
            kind=ArtifactKind.DIAGRAM,
            element=f"use-case:{use_case.id}",
            line=number,
            ids=list(use_case.requirements),
        )
        refs.append(ref)
        definitions[use_case.id] = ref
    for number, design_class in enumerate(design.classes, start=1):
        refs.append(
            TraceRef(
                path="design/class.mmd",
                kind=ArtifactKind.DIAGRAM,
                element=f"class:{design_class.name}",
                line=number,
                ids=list(design_class.requirements),
            )
        )
    for number, decision in enumerate(design.decisions, start=1):
        definitions[decision.id] = TraceRef(
            path="design/design.json",
            kind=ArtifactKind.DIAGRAM,
            element=f"decision:{decision.id}",
            line=number,
            ids=list(decision.requirements),
        )
    for number, node in enumerate(design.nodes, start=1):
        definitions[f"node:{node.name}"] = TraceRef(
            path="design/design.json",
            kind=ArtifactKind.DIAGRAM,
            element=f"node:{node.name}",
            line=number,
            ids=[],
        )

    planned_resources = {
        file.path for unit in plan.units for file in unit.files if file.kind == "resource"
    }
    for path in sorted(files):
        if path.endswith(".py"):
            extracted, problems = extracted_refs(path, ArtifactKind.CODE, extract_tags(files[path]))
        elif path in planned_resources:
            extracted, problems = file_level_refs(path, ArtifactKind.CODE, files[path])
        else:
            continue
        refs += extracted
        issues += problems
    return TraceIndex(refs=refs, definitions=definitions, issues=issues)


def _interaction_trace_requirements(
    design: DesignModel, requirements: RequirementsDoc, model: CodeModel
) -> dict[tuple[str, str], set[str]]:
    required: dict[tuple[str, str], set[str]] = {}
    classes = {item.name: item for item in model.classes()}
    local_names = {item.name for item in design.classes if item.stereotype != "external"}
    functional = {item.id for item in requirements.requirements if item.type == "functional"}
    use_cases = {item.id: item for item in design.use_cases}

    def add(code_class: ClassModel, method_name: str, ids: set[str]) -> None:
        method = next(
            (item for item in code_class.methods if _visible_name(item.name) == method_name),
            None,
        )
        if method is None:
            return
        path = _class_path(code_class, model)
        required.setdefault((path, method.qualname), set()).update(ids)

    for sequence in design.sequences:
        use_case = use_cases.get(sequence.use_case)
        expected = {sequence.use_case}
        if use_case is not None:
            expected.update(set(use_case.requirements) & functional)
        for step in sequence.steps:
            if step.kind not in {"call", "async"} or step.target not in local_names:
                continue
            operation = step.message.partition("(")[0].strip()
            target_class = classes.get(step.target)
            if target_class is not None:
                add(target_class, operation, expected)
            source_class = classes.get(step.source) if step.source in local_names else None
            if source_class is None:
                continue
            suffix = f".{step.target}.{operation}"
            for method in source_class.methods:
                if any(
                    (call.target and call.target.endswith(suffix))
                    or (
                        call.target is None
                        and re.search(rf"\.{re.escape(operation)}\s*\(", call.expression)
                    )
                    for call in method.calls
                ):
                    path = _class_path(source_class, model)
                    required.setdefault((path, method.qualname), set()).update(expected)
    return required


def _class_path(code_class: ClassModel, model: CodeModel) -> str:
    return next(module.path for module in model.modules if module.name == code_class.module)


def _visible_name(name: str) -> str:
    return name.lstrip("_")


def _error(
    rule: str,
    message: str,
    *,
    path: str | None = None,
    element: str | None = None,
    design_ref: str | None = None,
) -> CodeFinding:
    return CodeFinding(
        rule=rule,
        severity="error",
        message=message,
        path=path,
        element=element,
        design_ref=design_ref,
    )
