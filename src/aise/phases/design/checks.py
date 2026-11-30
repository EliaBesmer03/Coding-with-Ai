"""Deterministic consistency rules over the design model (pure, no LLM).

Every finding names the pipeline stage that has to fix it, so the review round regenerates only
that stage and the ones after it."""

import keyword
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel

from aise.phases.design.model import Decision, DesignClass, DesignModel, Sequence
from aise.phases.design.render import render
from aise.store.requirements import RequirementsDoc

Stage = Literal["usecases", "domain", "behaviour", "architecture"]
STAGES: tuple[Stage, ...] = ("usecases", "domain", "behaviour", "architecture")

_ADDRESS_STAGE: dict[str, Stage] = {
    "actor": "usecases",
    "use-case": "usecases",
    "class": "domain",
    "sequence": "behaviour",
    "component": "architecture",
    "node": "architecture",
}
_EXPLAINED = ("entity", "service")  # stereotypes that need a requirement or a use case
_CALL = re.compile(r"^\s*(?P<name>[^(\s]+)\s*\(")


class Finding(BaseModel):
    rule: str  # check rule id, or "critic"
    element: str | None = None  # "UC-1", "class:Task", "sequence:add-task", a view path, …
    message: str
    severity: Literal["error", "warning"] = "warning"
    stage: Stage | None = None  # None: no stage can fix it (hand edits)


def check(
    model: DesignModel, requirements: RequirementsDoc, files: Mapping[str, str] | None = None
) -> list[Finding]:
    """All findings; `files` (path → text of the design/*.mmd files) enables hand-edit checks."""
    found = [
        *_uncovered(model, requirements),
        *_unknown_references(model, requirements),
        *_unknown_operations(model),
        *_unexplained_classes(model),
        *_duplicates(model),
        *_invalid_identifiers(model),
        *_use_cases_without_sequence(model),
        *_unassigned_classes(model),
        *_duplicate_decisions(model),
        *_orphans(model),
        *_component_dependencies(model),
        *_component_cycles(model),
        *_external_boundaries(model),
        *_logic_in_browser(model),
    ]
    if files is not None:
        found += _hand_edits(model, files)
    return found


def _uncovered(model: DesignModel, requirements: RequirementsDoc) -> Iterator[Finding]:
    listed = {r for use_case in model.use_cases for r in use_case.requirements}
    for requirement in requirements.requirements:
        if requirement.type == "functional" and requirement.id not in listed:
            yield Finding(
                rule="uncovered-requirement",
                element=requirement.id,
                message=f"{requirement.id} ({requirement.title}) is listed by no use case",
                severity="error",
                stage="usecases",
            )


def _unknown(element: str, stage: Stage | None, what: str) -> Finding:
    return Finding(
        rule="unknown-reference",
        element=element,
        message=f"{element} refers to {what}, which does not exist",
        severity="error",
        stage=stage,
    )


def _unknown_references(model: DesignModel, requirements: RequirementsDoc) -> Iterator[Finding]:
    requirement_ids = {r.id for r in requirements.requirements}
    actors = {a.name for a in model.actors}
    use_cases = {u.id for u in model.use_cases}
    classes = {c.name for c in model.classes}
    components = {c.name for c in model.components}
    nodes = {n.name for n in model.nodes}
    sequences = {s.name for s in model.sequences}
    participants = actors | classes | components

    for use_case in model.use_cases:
        for actor in use_case.actors:
            if actor not in actors:
                yield _unknown(use_case.id, "usecases", f"actor '{actor}'")
        for requirement in use_case.requirements:
            if requirement not in requirement_ids:
                yield _unknown(use_case.id, "usecases", f"requirement {requirement}")
    for cls in model.classes:
        for requirement in cls.requirements:
            if requirement not in requirement_ids:
                yield _unknown(f"class:{cls.name}", "domain", f"requirement {requirement}")
    for relation in model.relations:
        for end in (relation.source, relation.target):
            if end not in classes:
                yield _unknown(f"class:{relation.source}", "domain", f"class '{end}'")
    for sequence in model.sequences:
        element = f"sequence:{sequence.name}"
        if sequence.use_case not in use_cases:
            yield _unknown(element, "behaviour", f"use case {sequence.use_case}")
        for name in _participant_names(sequence):
            if name not in participants:
                yield _unknown(element, "behaviour", f"participant '{name}'")
    for component in model.components:
        element = f"component:{component.name}"
        for cls_name in component.classes:
            if cls_name not in classes:
                yield _unknown(element, "architecture", f"class '{cls_name}'")
        for dependency in component.depends_on:
            if dependency not in components:
                yield _unknown(element, "architecture", f"component '{dependency}'")
    for node in model.nodes:
        element = f"node:{node.name}"
        for hosted in node.hosts:
            if hosted not in components:
                yield _unknown(element, "architecture", f"component '{hosted}'")
        for link in node.connects_to:
            if link.node not in nodes:
                yield _unknown(element, "architecture", f"node '{link.node}'")

    known: dict[str, set[str]] = {
        "actor": actors,
        "use-case": use_cases,
        "class": classes,
        "sequence": sequences,
        "component": components,
        "node": nodes,
    }
    for decision in model.decisions:
        for address in decision.elements:
            if address in requirement_ids:
                continue  # a requirement the decision serves is a valid trace element
            kind, _, name = address.partition(":") if ":" in address else ("use-case", "", address)
            if name not in known.get(kind, set()):
                yield _unknown(decision.id, _ADDRESS_STAGE.get(kind), f"'{address}'")
        for requirement in decision.requirements:
            if requirement not in requirement_ids:
                yield _unknown(decision.id, "usecases", f"requirement {requirement}")


def _participant_names(sequence: Sequence) -> list[str]:
    names = [*sequence.participants]
    for step in sequence.steps:
        names += [step.source, step.target]
    return list(dict.fromkeys(names))


def _operations(cls: DesignClass, model: DesignModel) -> set[str]:
    """Operation names of a class including inherited/realised ones."""
    by_name = {c.name: c for c in model.classes}
    names: set[str] = set()
    pending, seen = [cls.name], set()
    while pending:
        current = pending.pop()
        if current in seen or current not in by_name:
            continue
        seen.add(current)
        names |= {op.name for op in by_name[current].operations}
        pending += [
            r.target
            for r in model.relations
            if r.source == current and r.kind in ("inheritance", "realization")
        ]
    return names


def _unknown_operations(model: DesignModel) -> Iterator[Finding]:
    classes = {c.name: c for c in model.classes}
    for sequence in model.sequences:
        for step in sequence.steps:
            target = classes.get(step.target)
            if step.kind not in ("call", "async") or target is None:
                continue
            match = _CALL.match(step.message)
            name = match["name"] if match else step.message.strip()
            if name in (target.name, "__init__") or name in _operations(target, model):
                continue
            yield Finding(
                rule="unknown-operation",
                element=f"sequence:{sequence.name}",
                message=(
                    f"step '{step.message}' calls {target.name}.{name}, "
                    f"but {target.name} has no operation '{name}'"
                ),
                severity="error",
                stage="behaviour",
            )


def _unexplained_classes(model: DesignModel) -> Iterator[Finding]:
    in_sequences = {n for s in model.sequences for n in _participant_names(s)}
    for cls in model.classes:
        if cls.stereotype in _EXPLAINED and not cls.requirements and cls.name not in in_sequences:
            yield Finding(
                rule="class-without-requirement",
                element=f"class:{cls.name}",
                message=f"{cls.name} ({cls.stereotype}) is explained by no requirement or use case",
                stage="domain",
            )


def _duplicates(model: DesignModel) -> Iterator[Finding]:
    groups: list[tuple[str, list[str], Stage]] = [
        ("class", [c.name for c in model.classes], "domain"),
        ("component", [c.name for c in model.components], "architecture"),
        ("node", [n.name for n in model.nodes], "architecture"),
    ]
    for kind, names, stage in groups:
        for name, count in Counter(names).items():
            if count > 1:
                yield Finding(
                    rule="duplicate-name",
                    element=f"{kind}:{name}",
                    message=f"{count} {kind}s are called '{name}'",
                    severity="error",
                    stage=stage,
                )


def _is_identifier(name: str) -> bool:
    return name.isascii() and name.isidentifier() and not keyword.iskeyword(name)


def _invalid_identifiers(model: DesignModel) -> Iterator[Finding]:
    for cls in model.classes:
        names = [("class", cls.name)]
        names += [("attribute", a.name) for a in cls.attributes]
        for op in cls.operations:
            names.append(("operation", op.name))
            names += [("parameter", p.name) for p in op.parameters]
        for what, name in names:
            if not _is_identifier(name):
                yield Finding(
                    rule="invalid-identifier",
                    element=f"class:{cls.name}",
                    message=f"{what} name '{name}' is not a valid identifier",
                    severity="error",
                    stage="domain",
                )


def _use_cases_without_sequence(model: DesignModel) -> Iterator[Finding]:
    covered = {s.use_case for s in model.sequences}
    for use_case in model.use_cases:
        if use_case.id not in covered:
            yield Finding(
                rule="use-case-without-sequence",
                element=use_case.id,
                message=f"{use_case.id} ({use_case.name}) has no sequence diagram",
                stage="behaviour",
            )


def _unassigned_classes(model: DesignModel) -> Iterator[Finding]:
    if not model.components:
        return
    assigned = {c for component in model.components for c in component.classes}
    for cls in model.classes:
        if cls.name not in assigned:
            yield Finding(
                rule="unassigned-class",
                element=f"class:{cls.name}",
                message=f"{cls.name} belongs to no component",
                stage="architecture",
            )


def _normalise(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


def _duplicate_decisions(model: DesignModel) -> Iterator[Finding]:
    """Same title, or the same elements with a near-identical decision text."""
    seen: list[Decision] = []
    for decision in model.decisions:
        title = _normalise(decision.title)
        text = _normalise(decision.decision)
        for earlier in seen:
            same_title = title == _normalise(earlier.title)
            same_elements = bool(decision.elements) and set(decision.elements) == set(
                earlier.elements
            )
            similar = SequenceMatcher(None, text, _normalise(earlier.decision)).ratio() > 0.8
            if same_title or (same_elements and similar):
                yield Finding(
                    rule="duplicate-decision",
                    element=decision.id,
                    message=f"{decision.id} repeats {earlier.id} ({earlier.title})",
                )
                break
        seen.append(decision)


def _orphans(model: DesignModel) -> Iterator[Finding]:
    in_use_cases = {a for use_case in model.use_cases for a in use_case.actors}
    for actor in model.actors:
        if actor.name not in in_use_cases:
            yield Finding(
                rule="orphan-element",
                element=f"actor:{actor.name}",
                message=f"actor {actor.name} takes part in no use case",
                stage="usecases",
            )
    if not model.nodes:
        return
    hosted = {h for node in model.nodes for h in node.hosts}
    for component in model.components:
        if component.name not in hosted:
            yield Finding(
                rule="orphan-element",
                element=f"component:{component.name}",
                message=f"component {component.name} runs on no deployment node",
                stage="architecture",
            )


def component_cycle(model: DesignModel) -> list[str]:
    """One dependency cycle between components, e.g. [A, B, A] (canonical start), or []."""
    graph = {component.name: list(component.depends_on) for component in model.components}
    visited: set[str] = set()
    active: list[str] = []

    def visit(name: str) -> list[str]:
        if name in active:
            start = active.index(name)
            return _canonical_cycle([*active[start:], name])
        if name in visited:
            return []
        active.append(name)
        for dependency in sorted(graph.get(name, [])):
            cycle = visit(dependency)
            if cycle:
                return cycle
        active.pop()
        visited.add(name)
        return []

    for name in sorted(graph):
        cycle = visit(name)
        if cycle:
            return cycle
    return []


def _canonical_cycle(cycle: list[str]) -> list[str]:
    body = cycle[:-1]
    start = min(range(len(body)), key=body.__getitem__)
    rotated = [*body[start:], *body[:start]]
    return [*rotated, rotated[0]]


def _component_cycles(model: DesignModel) -> Iterator[Finding]:
    """Components that depend on each other in a cycle cannot be generated in any order (P4
    refuses them), so the design must break the cycle, e.g. with a separate domain component."""
    cycle = component_cycle(model)
    if cycle:
        yield Finding(
            rule="component-cycle",
            element=f"component:{cycle[0]}",
            message="component dependencies form a cycle: "
            + " -> ".join(cycle)
            + "; move the shared classes into their own component or drop one dependency",
            severity="error",
            stage="architecture",
        )


def missing_external_boundaries(model: DesignModel) -> list[tuple[str, str]]:
    """(component, external component) pairs without a local interface between them.

    Generated code talks to an external system only through an interface class of its own
    component that has a relation to a class of the external component."""
    components = {item.name: item for item in model.components}
    stereotypes = {item.name: item.stereotype for item in model.classes}
    missing = []
    for component in model.components:
        if component.kind == "external":
            continue
        local = {name for name in component.classes if stereotypes.get(name) == "interface"}
        for dependency in component.depends_on:
            target = components.get(dependency)
            if target is None or target.kind != "external":
                continue
            if not any(
                relation.source in local and relation.target in target.classes
                for relation in model.relations
            ):
                missing.append((component.name, dependency))
    return missing


def _external_boundaries(model: DesignModel) -> Iterator[Finding]:
    """Found in the tic-tac-toe walkthrough: P4 refused an approved design for this; the rule
    is checked here, where the design can still be repaired."""
    components = {item.name: item for item in model.components}
    for component, dependency in missing_external_boundaries(model):
        external = components[dependency].classes
        towards = f"a class of {dependency} ({', '.join(external)})" if external else dependency
        yield Finding(
            rule="external-boundary",
            element=f"component:{component}",
            message=(
                f"{component} depends on the external {dependency} without a local interface: "
                f"add an interface class to {component} with a relation to {towards}; the "
                "generated code implements that interface"
            ),
            severity="error",
            stage="domain",  # the fix is a new interface class and relation
        )


def _logic_in_browser(model: DesignModel) -> Iterator[Finding]:
    """aise generates Python that runs on the server; a browser only shows the UI the server
    renders. Found in the tic-tac-toe walkthrough: the whole game was designed as TypeScript in
    the browser with localStorage, which no later phase could produce."""
    kinds = {item.name: item.kind for item in model.components}
    for node in model.nodes:
        if node.kind != "browser":
            continue
        for name in node.hosts:
            if kinds.get(name) in (None, "ui", "external"):
                continue
            yield Finding(
                rule="logic-in-browser",
                element=f"component:{name}",
                message=(
                    f"{name} is hosted on the browser node {node.name}, but aise generates "
                    "Python code that runs on the server: host it on the server node; only "
                    "the ui component, whose pages the server renders, is shown in the browser, "
                    "and state that must survive a restart is stored by the server"
                ),
                severity="error",
                stage="architecture",
            )


def _component_dependencies(model: DesignModel) -> Iterator[Finding]:
    """A class that uses a class of another component needs that component dependency.

    Otherwise no code can follow both the class/sequence diagrams and the component diagram
    (P4 rejects the import direction).
    """
    owner = {name: c.name for c in model.components for name in c.classes}
    depends = {c.name: set(c.depends_on) for c in model.components}
    uses: dict[tuple[str, str], str] = {}
    for relation in model.relations:
        uses.setdefault((relation.source, relation.target), f"{relation.kind} relation")
    for sequence in model.sequences:
        for step in sequence.steps:
            if step.kind in ("call", "async"):
                uses.setdefault((step.source, step.target), f"call in sequence {sequence.name}")
    missing: dict[tuple[str, str], list[str]] = {}
    for (source, target), via in uses.items():
        source_component, target_component = owner.get(source), owner.get(target)
        if (
            source_component is None
            or target_component is None
            or source_component == target_component
            or target_component in depends.get(source_component, set())
        ):
            continue
        missing.setdefault((source_component, target_component), []).append(
            f"{source} → {target} ({via})"
        )
    for (source_component, target_component), reasons in sorted(missing.items()):
        yield Finding(
            rule="component-dependency",
            element=f"component:{source_component}",
            message=(
                f"{source_component} must depend on {target_component} in the component "
                f"diagram because " + "; ".join(sorted(reasons)[:3])
            ),
            severity="error",
            stage="architecture",
        )


def _hand_edits(model: DesignModel, files: Mapping[str, str]) -> Iterator[Finding]:
    expected = render(model)
    for path in sorted(files):
        if not path.endswith(".mmd") or files[path] == expected.get(path):
            continue
        reason = "differs from" if path in expected else "is not part of"
        yield Finding(
            rule="hand-edited-view",
            element=path,
            message=f"{path} {reason} the rendering of design/design.json (edited by hand?)",
        )
