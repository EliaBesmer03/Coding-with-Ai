"""Pure validation and ordering of a code-generation plan."""

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import PurePosixPath

from aise.adapters.codemodel import CodeModel
from aise.phases.codegen.models import (
    CodeContract,
    CodeFinding,
    CodePlan,
    Dependency,
    GenerationUnit,
)
from aise.phases.design.checks import component_cycle
from aise.phases.design.model import DesignModel
from aise.store.requirements import RequirementsDoc

_LATER_PHASE_DIRECTORIES = {"deploy", "docs", "tests"}
_NON_GENERATED_NAMES = {
    "docker-compose.yaml",
    "docker-compose.yml",
    "dockerfile",
    "compose.yaml",
    "compose.yml",
    "pyproject.toml",
    "readme.md",
}


def check_plan(
    plan: CodePlan, design: DesignModel, requirements: RequirementsDoc
) -> list[CodeFinding]:
    """Return deterministic errors for a plan that cannot safely drive generation."""
    findings = [
        *_check_paths(plan),
        *_check_components(plan, design),
        *_check_references(plan, design, requirements),
        *_check_class_coverage(plan, design),
        *_check_component_dependencies(plan, design),
        *_check_runtime(plan),
        *_check_dependency_justification(plan, design, requirements),
    ]
    return sorted(
        findings,
        key=lambda item: (
            item.rule,
            item.path or "",
            item.design_ref or "",
            item.element or "",
            item.message,
        ),
    )


# Packages a library needs at run time without the code importing them (end-to-end run: FastAPI
# forms without python-multipart failed every web test at setup).
_IMPLICIT_DEPENDENCIES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\bfrom fastapi\b[^\n]*\b(?:Form|File|UploadFile)\b"),
        "python-multipart>=0.0.9",
        "FastAPI needs it to parse form data (Form, File, UploadFile).",
    ),
    (
        re.compile(r"\bJinja2Templates\b"),
        "jinja2>=3.1",
        "fastapi.templating.Jinja2Templates renders templates with it.",
    ),
)


def add_implicit_dependencies(plan: CodePlan, files: Mapping[str, str]) -> CodePlan:
    """The plan with the run-time packages the source needs but never imports itself."""
    source = "\n".join(text for path, text in files.items() if path.endswith(".py"))
    present = {_dependency_name(item.requirement) for item in plan.dependencies}
    added = [
        Dependency(requirement=requirement, reason=reason)
        for pattern, requirement, reason in _IMPLICIT_DEPENDENCIES
        if pattern.search(source) and _dependency_name(requirement) not in present
    ]
    if not added:
        return plan
    return plan.model_copy(update={"dependencies": [*plan.dependencies, *added]})


def _dependency_name(requirement: str) -> str:
    return re.split(r"[<>=!~\[; ]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def ordered_units(plan: CodePlan) -> list[GenerationUnit]:
    """Topologically order local units; raise when callers skipped cycle validation."""
    return [unit for level in unit_levels(plan) for unit in level]


def unit_levels(plan: CodePlan) -> list[list[GenerationUnit]]:
    """Units grouped by dependency level: every unit of a level depends only on earlier levels,
    so the units of one level can be generated concurrently."""
    units = {unit.component: unit for unit in plan.units}
    pending = {
        name: {dependency for dependency in unit.depends_on if dependency in units}
        for name, unit in units.items()
    }
    levels: list[list[GenerationUnit]] = []
    while pending:
        ready = sorted(name for name, dependencies in pending.items() if not dependencies)
        if not ready:
            raise ValueError("generation units contain a dependency cycle")
        levels.append([units[name] for name in ready])
        for name in ready:
            pending.pop(name)
        for dependencies in pending.values():
            dependencies.difference_update(ready)
    return levels


def code_contract(unit: GenerationUnit, model: CodeModel) -> CodeContract:
    """Public surface of one generated unit, without source or unrelated component internals."""
    paths = {file.path for file in unit.files if file.kind == "python"}
    modules = [module for module in model.modules if module.path in paths]
    return CodeContract(
        component=unit.component,
        modules=sorted(module.name for module in modules),
        classes=sorted(cls.qualname for module in modules for cls in module.classes),
        public_functions=sorted(
            f"{module.name}.{function.qualname}"
            for module in modules
            for function in module.functions
            if function.visibility == "public"
        ),
    )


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


def _check_paths(plan: CodePlan) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    files = [file for unit in plan.units for file in unit.files]
    counts = Counter(file.path for file in files)
    for path, count in sorted(counts.items()):
        if count > 1:
            found.append(_error("duplicate-path", f"planned path appears {count} times", path=path))

    prefix = f"src/{plan.package}/"
    for file in files:
        if not file.path.startswith(prefix):
            found.append(
                _error(
                    "path-outside-package",
                    f"planned files must stay under {prefix}",
                    path=file.path,
                )
            )
            continue
        relative = PurePosixPath(file.path).relative_to(PurePosixPath(prefix))
        lowered_parts = {part.casefold() for part in relative.parts[:-1]}
        filename = relative.name.casefold()
        if (
            lowered_parts & _LATER_PHASE_DIRECTORIES
            or filename in _NON_GENERATED_NAMES
            or (filename.startswith("test_") and filename.endswith(".py"))
        ):
            found.append(
                _error(
                    "phase-owned-file",
                    "P4 plans only runtime source/resources; tests, documentation, deployment "
                    "and deterministic project metadata belong to their owning phase",
                    path=file.path,
                )
            )
    return found


def _check_components(plan: CodePlan, design: DesignModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    components = {component.name: component for component in design.components}
    local = {name for name, component in components.items() if component.kind != "external"}
    unit_names = [unit.component for unit in plan.units]

    for name, count in sorted(Counter(unit_names).items()):
        if count > 1:
            found.append(
                _error(
                    "duplicate-component",
                    f"component {name} has {count} generation units",
                    element=f"component:{name}",
                )
            )
    for name in sorted(local - set(unit_names)):
        found.append(
            _error(
                "missing-component",
                f"approved internal component {name} has no generation unit",
                element=f"component:{name}",
            )
        )
    for unit in plan.units:
        component = components.get(unit.component)
        if component is None:
            found.append(
                _error(
                    "unknown-component",
                    f"generation unit refers to unknown component {unit.component}",
                    element=f"component:{unit.component}",
                )
            )
        elif component.kind == "external":
            found.append(
                _error(
                    "external-component-source",
                    f"external component {unit.component} must not be generated as local source",
                    element=f"component:{unit.component}",
                )
            )
        for file in unit.files:
            if file.component != unit.component:
                found.append(
                    _error(
                        "file-component",
                        f"file declares component {file.component}, "
                        f"but its unit is {unit.component}",
                        path=file.path,
                        element=f"component:{unit.component}",
                        design_ref=f"component:{file.component}",
                    )
                )
    return found


def normalize_design_refs(
    plan: CodePlan, design: DesignModel, requirements: RequirementsDoc
) -> CodePlan:
    """Prefix bare approved design names so the strict reference gate stays meaningful.

    Models occasionally emit ``Task`` instead of ``class:Task``. Rewriting only names that
    resolve unambiguously to one approved kind keeps unknown or ambiguous refs failing the gate.
    """
    candidates: dict[str, str] = {}
    ambiguous: set[str] = set()
    for prefix, names in (
        ("class", [item.name for item in design.classes]),
        ("component", [item.name for item in design.components]),
        ("actor", [item.name for item in design.actors]),
        ("sequence", [item.name for item in design.sequences]),
    ):
        for name in names:
            if name in candidates and candidates[name] != f"{prefix}:{name}":
                ambiguous.add(name)
                continue
            candidates[name] = f"{prefix}:{name}"
    for name in ambiguous:
        candidates.pop(name, None)
    # Exact IDs are already valid; these only fix prefixed/underscored model variants.
    exact = {
        **{item.id: item.id for item in design.use_cases},
        **{item.id: item.id for item in design.decisions},
        **{item.id: item.id for item in requirements.requirements},
    }
    variants: dict[str, str] = {}
    for use_case in design.use_cases:
        variants[f"use_case:{use_case.id}"] = use_case.id
        variants[f"use-case:{use_case.id}"] = use_case.id
    for decision in design.decisions:
        variants[f"decision:{decision.id}"] = decision.id
    for requirement in requirements.requirements:
        variants[f"requirement:{requirement.id}"] = requirement.id
    variants.update(exact)
    changed = False
    units = []
    for unit in plan.units:
        files = []
        for file in unit.files:
            normalized = [
                variants.get(ref, candidates.get(ref, ref)) for ref in file.design_elements
            ]
            if normalized != file.design_elements:
                changed = True
                file = file.model_copy(update={"design_elements": normalized})
            files.append(file)
        if files != unit.files:
            changed = True
            unit = unit.model_copy(update={"files": files})
        units.append(unit)
    dependencies = [
        dependency.model_copy(
            update={
                "design_refs": [
                    variants.get(ref, candidates.get(ref, ref)) for ref in dependency.design_refs
                ]
            }
        )
        for dependency in plan.dependencies
    ]
    if dependencies != plan.dependencies:
        changed = True
    return (
        plan.model_copy(update={"units": units, "dependencies": dependencies}) if changed else plan
    )


def normalize_component_dependencies(plan: CodePlan, design: DesignModel) -> CodePlan:
    """Add approved dependencies the planner omitted, including external components.

    External components have no generation unit, so models sometimes drop them from a
    consumer's ``depends_on``. The approved design remains authoritative; unexpected
    dependencies are left untouched for ``check_plan`` to reject.
    """
    components = {component.name: component for component in design.components}
    changed = False
    units = []
    for unit in plan.units:
        component = components.get(unit.component)
        if component is None or component.kind == "external":
            units.append(unit)
            continue
        missing = [name for name in component.depends_on if name not in unit.depends_on]
        if missing:
            changed = True
            unit = unit.model_copy(update={"depends_on": [*unit.depends_on, *missing]})
        units.append(unit)
    ordered = _dependency_order(units)
    if ordered != units:
        changed = True
    return plan.model_copy(update={"units": ordered}) if changed else plan


def _dependency_order(units: list[GenerationUnit]) -> list[GenerationUnit]:
    """Providers before consumers, otherwise in the planner's order (tic-tac-toe walkthrough:
    a plan listing a consumer first was refused three times although generation follows the
    dependencies anyway). A cycle is left as it is for check_plan to report."""
    names = {unit.component for unit in units}
    placed: list[GenerationUnit] = []
    pending = list(units)
    while pending:
        done = {unit.component for unit in placed}
        ready = next(
            (
                unit
                for unit in pending
                if all(dep in done or dep not in names for dep in unit.depends_on)
            ),
            None,
        )
        if ready is None:
            return units
        placed.append(ready)
        pending.remove(ready)
    return placed


def _known_design_refs(design: DesignModel) -> set[str]:
    refs = {f"actor:{item.name}" for item in design.actors}
    refs |= {item.id for item in design.use_cases}
    refs |= {f"use-case:{item.id}" for item in design.use_cases}
    refs |= {f"class:{item.name}" for item in design.classes}
    refs |= {f"sequence:{item.name}" for item in design.sequences}
    refs |= {f"component:{item.name}" for item in design.components}
    refs |= {f"node:{item.name}" for item in design.nodes}
    refs |= {item.id for item in design.decisions}
    return refs


def _check_references(
    plan: CodePlan, design: DesignModel, requirements: RequirementsDoc
) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    known_design = _known_design_refs(design)
    known_requirements = {item.id for item in requirements.requirements}
    known_use_cases = {item.id for item in design.use_cases}
    for unit in plan.units:
        for file in unit.files:
            for reference in file.design_elements:
                if reference not in known_design:
                    found.append(
                        _error(
                            "unknown-design-ref",
                            f"planned file refers to unknown design element {reference}",
                            path=file.path,
                            design_ref=reference,
                        )
                    )
            for requirement in file.requirements:
                if requirement not in known_requirements:
                    found.append(
                        _error(
                            "unknown-requirement",
                            f"planned file refers to unknown requirement {requirement}",
                            path=file.path,
                            design_ref=requirement,
                        )
                    )
            for use_case in file.use_cases:
                if use_case not in known_use_cases:
                    found.append(
                        _error(
                            "unknown-use-case",
                            f"planned file refers to unknown use case {use_case}",
                            path=file.path,
                            design_ref=use_case,
                        )
                    )
    return found


def _check_class_coverage(plan: CodePlan, design: DesignModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    assignments: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for unit in plan.units:
        for file in unit.files:
            for reference in file.design_elements:
                if reference.startswith("class:"):
                    assignments[reference.removeprefix("class:")].append(
                        (file.path, file.kind, unit.component)
                    )

    approved_components: dict[str, set[str]] = defaultdict(set)
    for design_component in design.components:
        for class_name in design_component.classes:
            approved_components[class_name].add(design_component.name)

    external_components = {item.name for item in design.components if item.kind == "external"}
    for cls in sorted(design.classes, key=lambda item: item.name):
        assigned = assignments.get(cls.name, [])
        reference = f"class:{cls.name}"
        owners = approved_components.get(cls.name, set())
        # an 'external' class inside one of the app's own components is the app's wrapper
        # around a library (tic-tac-toe walkthrough: SqliteStore around sqlite3), not a
        # third-party system: it is generated like any local class
        local_wrapper = bool(owners) and not owners & external_components
        if cls.stereotype == "external" and not local_wrapper:
            for path, _, planned_component in assigned:
                found.append(
                    _error(
                        "external-class-source",
                        f"external class {cls.name} must not be generated as local source",
                        path=path,
                        element=f"component:{planned_component}",
                        design_ref=reference,
                    )
                )
            continue
        python_assignments = [item for item in assigned if item[1] == "python"]
        if len(python_assignments) != 1:
            found.append(
                _error(
                    "class-coverage",
                    f"{reference} must be assigned to exactly one planned Python file "
                    f"(found {len(python_assignments)})",
                    design_ref=reference,
                )
            )
        for path, kind, planned_component in assigned:
            # a template or stylesheet may serve a class that one Python file implements
            if kind != "python" and len(python_assignments) != 1:
                found.append(
                    _error(
                        "class-resource",
                        f"{reference} cannot be implemented by a resource file",
                        path=path,
                        design_ref=reference,
                    )
                )
            expected = approved_components.get(cls.name, set())
            if planned_component not in expected:
                names = ", ".join(sorted(expected)) or "no approved component"
                found.append(
                    _error(
                        "class-component",
                        f"{reference} belongs to {names}, not {planned_component}",
                        path=path,
                        element=f"component:{planned_component}",
                        design_ref=reference,
                    )
                )
    return found


def _check_component_dependencies(plan: CodePlan, design: DesignModel) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    components = {component.name: component for component in design.components}
    units = {unit.component: unit for unit in plan.units}
    for name, unit in units.items():
        component = components.get(name)
        if component is None or component.kind == "external":
            continue
        expected, actual = set(component.depends_on), set(unit.depends_on)
        if expected != actual:
            details = [*(f"missing {item}" for item in sorted(expected - actual))]
            details += [f"unexpected {item}" for item in sorted(actual - expected)]
            found.append(
                _error(
                    "component-dependencies",
                    "generation dependencies differ from the approved design: "
                    + ", ".join(details),
                    element=f"component:{name}",
                )
            )

    cycle = component_cycle(design)
    if cycle:
        found.append(
            _error(
                "component-cycle",
                "approved component dependencies contain a cycle: " + " -> ".join(cycle),
                element=f"component:{cycle[0]}",
            )
        )

    positions = {unit.component: index for index, unit in enumerate(plan.units)}
    for unit in plan.units:
        for dependency in unit.depends_on:
            if dependency in positions and positions[dependency] > positions[unit.component]:
                found.append(
                    _error(
                        "generation-order",
                        f"{dependency} must be generated before {unit.component}",
                        element=f"component:{unit.component}",
                        design_ref=f"component:{dependency}",
                    )
                )
    return found


def _module_for(path: str, package: str) -> str | None:
    prefix = PurePosixPath("src") / package
    candidate = PurePosixPath(path)
    try:
        relative = candidate.relative_to(prefix)
    except ValueError:
        return None
    if candidate.suffix != ".py":
        return None
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join([package, *parts])


def _check_runtime(plan: CodePlan) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    python_files = {
        file.path for unit in plan.units for file in unit.files if file.kind == "python"
    }
    modules = {
        module for path in python_files if (module := _module_for(path, plan.package)) is not None
    }

    required_inits: set[str] = set()
    root = PurePosixPath("src") / plan.package
    for path in python_files:
        candidate = PurePosixPath(path)
        if not candidate.is_relative_to(root):
            continue
        parent = candidate.parent
        while parent.is_relative_to(root):
            required_inits.add((parent / "__init__.py").as_posix())
            if parent == root:
                break
            parent = parent.parent
    for path in sorted(required_inits - python_files):
        found.append(
            _error("missing-package-init", "Python package directory needs __init__.py", path=path)
        )

    callable_module = plan.script_callable.partition(":")[0] if plan.script_callable else None
    if callable_module is not None and callable_module not in modules:
        found.append(
            _error(
                "invalid-entrypoint",
                f"script callable module {callable_module} is not provided by a planned file",
                design_ref=callable_module,
            )
        )

    entrypoint = plan.runtime.entrypoint
    provided = False
    if len(entrypoint) >= 3 and entrypoint[0] in {"python", "python3"} and entrypoint[1] == "-m":
        provided = entrypoint[2] in modules
    elif plan.script_name is not None and entrypoint[0] == plan.script_name:
        provided = callable_module in modules
    elif len(entrypoint) >= 2 and entrypoint[0] in {"python", "python3"}:
        provided = entrypoint[1] in python_files
    if not provided:
        provided = any(argument.partition(":")[0] in modules for argument in entrypoint[1:])
    if not provided:
        found.append(
            _error(
                "invalid-entrypoint",
                "runtime entrypoint is not provided by a planned module or resource "
                f"(entrypoint={entrypoint!r}, planned modules={sorted(modules)!r})",
            )
        )
    return found


def _check_dependency_justification(
    plan: CodePlan, design: DesignModel, requirements: RequirementsDoc
) -> list[CodeFinding]:
    found: list[CodeFinding] = []
    # the planner prompt asks for requirement, decision or component evidence
    known = _known_design_refs(design) | {item.id for item in requirements.requirements}
    for dependency in plan.dependencies:
        tied = [
            reference
            for reference in dependency.design_refs
            if reference in known
            and (reference.startswith("component:") or reference.startswith("D-"))
        ]
        if not tied:
            found.append(
                _error(
                    "dependency-justification",
                    f"{dependency.requirement} must cite a known component or decision",
                    design_ref=dependency.requirement,
                )
            )
        for reference in dependency.design_refs:
            if reference not in known:
                found.append(
                    _error(
                        "unknown-design-ref",
                        f"dependency refers to unknown design element {reference}",
                        design_ref=reference,
                    )
                )
    return found
