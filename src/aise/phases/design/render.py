"""DesignModel → Mermaid views. Pure and deterministic; every view is generated, never written
by an LLM.

Model text is untrusted (LLM output), so nothing from it reaches a view unsanitised:
identifiers are reduced to `[A-Za-z0-9_]` (plus a suffix for Mermaid keywords), labels are
collapsed to one line with Mermaid entity codes for `" # % ; < > { } | ``, and class-diagram
text keeps only plain characters. A label can therefore never start a statement, close a
block or open a `%%{…}%%` directive."""

import re
from collections.abc import Iterable

from aise.phases.design.model import (
    DESIGN_FILE,
    Component,
    DesignClass,
    DesignModel,
    Node,
    Operation,
    Relation,
    Sequence,
    UseCase,
)
from aise.store.trace import TRACE_ID

USE_CASE_VIEW = "design/use-case.mmd"
CLASS_VIEW = "design/class.mmd"
COMPONENT_VIEW = "design/component.mmd"
DEPLOYMENT_VIEW = "design/deployment.mmd"
GENERATED = f"  %% generated from {DESIGN_FILE}; edit the model, not this file"

_KEYWORDS = {
    "end", "graph", "flowchart", "subgraph", "click", "style", "classdef", "linkstyle", "class",
    "direction", "default", "call", "callback", "href", "participant", "actor", "note", "loop",
    "alt", "else", "opt", "par", "and", "rect", "critical", "break", "option", "activate",
    "deactivate", "autonumber", "title", "acctitle", "accdescr", "link", "links", "box",
    "create", "destroy", "over", "namespace", "cssclass",
}  # fmt: skip
_ENTITIES = {c: f"#{ord(c)};" for c in '#"%;<>{}|`'}
_VISIBILITY = {"public": "+", "private": "-", "protected": "#", "package": "~"}
_ARROWS = {
    "association": "-->",
    "aggregation": "o--",
    "composition": "*--",
    "dependency": "..>",
}
_STEP_ARROWS = {"call": "->>", "return": "-->>", "async": "-)"}


def ident(name: str) -> str:
    """A Mermaid-safe identifier for a model name (same name → same identifier everywhere);
    names that can start a statement get a suffix when they are Mermaid keywords."""
    result = member(name)
    return result + "_" if result.lower() in _KEYWORDS else result


def member(name: str) -> str:
    """Identifier for attribute, operation and parameter names (never start a statement)."""
    result = re.sub(r"\W", "_", name, flags=re.ASCII)
    return "_" + result if not result or result[0].isdigit() else result


def label(text: str) -> str:
    """One-line label text, safe inside quotes and after `:` in sequence messages."""
    return "".join(_ENTITIES.get(c, c) for c in " ".join(text.split()))


def plain(text: str) -> str:
    """Class-diagram text (types, labels, multiplicities): plain characters only; Python
    generics become Mermaid generics (`list[Task]` → `list~Task~`)."""
    text = text.replace("[", "~").replace("]", "~")
    return " ".join(re.sub(r"[^A-Za-z0-9_ ,.*~?=+-]", " ", text).split())


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "sequence"


def _id_key(trace_id: str) -> tuple[str, int, str]:
    prefix, _, number = trace_id.partition("-")
    return (prefix, int(number) if number.isdigit() else 0, trace_id)


def _trace_ids(ids: Iterable[str], use_cases: bool = False) -> list[str]:
    valid = {i for i in ids if TRACE_ID.match(i) and i.startswith("UC-") == use_cases}
    return sorted(valid, key=_id_key)


def _tag(element: str, ids: list[str]) -> list[str]:
    return [f"  %% @trace {element} -> {', '.join(ids)}"] if ids else []


def render(model: DesignModel) -> dict[str, str]:
    """Every view of the model: path → Mermaid text."""
    views = {
        USE_CASE_VIEW: _use_case_view(model),
        CLASS_VIEW: _class_view(model),
        COMPONENT_VIEW: _component_view(model),
        DEPLOYMENT_VIEW: _deployment_view(model),
    }
    actors = {ident(a.name) for a in model.actors}
    for path, name, sequence in sequence_views(model):
        views[path] = _sequence_view(sequence, name, actors)
    return views


def sequence_views(model: DesignModel) -> list[tuple[str, str, Sequence]]:
    """(view path, unique slug, sequence) for every sequence, in a stable order."""
    taken: set[str] = set()
    result = []
    for sequence in sorted(model.sequences, key=lambda s: (slug(s.name), s.use_case, s.name)):
        name, number = slug(sequence.name), 1
        while (name if number == 1 else f"{name}-{number}") in taken:
            number += 1
        name = name if number == 1 else f"{name}-{number}"
        taken.add(name)
        result.append((f"design/sequence-{name}.mmd", name, sequence))
    return result


def element_index(model: DesignModel) -> dict[str, dict[str, str]]:
    """For every view: Mermaid identifier → element address (click targets in the web app)."""
    actors = {a.name for a in model.actors}
    classes = {c.name for c in model.classes}
    components = {c.name for c in model.components}
    index = {
        USE_CASE_VIEW: {f"a_{ident(a.name)}": f"actor:{a.name}" for a in model.actors}
        | {ident(u.id): u.id for u in model.use_cases},
        CLASS_VIEW: {ident(c.name): f"class:{c.name}" for c in model.classes},
        COMPONENT_VIEW: {f"c_{ident(c.name)}": f"component:{c.name}" for c in model.components},
        DEPLOYMENT_VIEW: {},
    }
    for node in model.nodes:
        index[DEPLOYMENT_VIEW][f"n_{ident(node.name)}"] = f"node:{node.name}"
        for hosted in node.hosts:
            index[DEPLOYMENT_VIEW][f"n_{ident(node.name)}__{ident(hosted)}"] = f"component:{hosted}"
    for path, _, sequence in sequence_views(model):
        names = [*sequence.participants]
        for step in sequence.steps:
            names += [step.source, step.target]
        entries: dict[str, str] = {}
        for name in names:
            kind = (
                "actor" if name in actors
                else "class" if name in classes
                else "component" if name in components
                else None
            )  # fmt: skip
            if kind is not None:
                entries.setdefault(ident(name), f"{kind}:{name}")
        index[path] = entries
    return index


def _text(lines: list[str]) -> str:
    return "\n".join(lines) + "\n"


def _use_case_view(model: DesignModel) -> str:
    lines = ["flowchart LR", GENERATED]
    for actor in sorted(model.actors, key=lambda a: a.name):
        lines.append(f'  a_{ident(actor.name)}(("{label(actor.name)}"))')
    use_cases: list[UseCase] = sorted(model.use_cases, key=lambda u: _id_key(u.id))
    for use_case in use_cases:
        lines.append(f'  {ident(use_case.id)}(["{label(f"{use_case.id}: {use_case.name}")}"])')
        if TRACE_ID.match(use_case.id) and use_case.id.startswith("UC-"):
            lines += _tag(use_case.id, _trace_ids(use_case.requirements))
    for use_case in use_cases:
        for actor_name in sorted(set(use_case.actors)):
            lines.append(f"  a_{ident(actor_name)} --- {ident(use_case.id)}")
    return _text(lines)


def _participants(sequence: Sequence) -> list[str]:
    names = [*sequence.participants]
    for step in sequence.steps:
        names += [step.source, step.target]
    return list(dict.fromkeys(ident(n) for n in names))


def _class_view(model: DesignModel) -> str:
    lines = ["classDiagram", GENERATED]
    in_use_cases: dict[str, set[str]] = {}
    for sequence in model.sequences:
        for participant in _participants(sequence):
            in_use_cases.setdefault(participant, set()).add(sequence.use_case)
    for cls in sorted(model.classes, key=lambda c: c.name):
        lines += _class_block(cls)
        name = ident(cls.name)
        ids = _trace_ids(cls.requirements) + _trace_ids(in_use_cases.get(name, ()), True)
        lines += _tag(name, ids)
    for relation in sorted(model.relations, key=lambda r: r.model_dump_json()):
        lines.append(_relation(relation))
    return _text(lines)


def _class_block(cls: DesignClass) -> list[str]:
    lines = [f"  class {ident(cls.name)} {{", f"    <<{cls.stereotype}>>"]
    for attribute in cls.attributes:
        visibility = _VISIBILITY[attribute.visibility]
        lines.append(f"    {visibility}{member(attribute.name)}: {plain(attribute.type)}")
    lines += [f"    {_operation(op)}" for op in cls.operations]
    return [*lines, "  }"]


def _operation(op: Operation) -> str:
    parameters = ", ".join(f"{member(p.name)}: {plain(p.type)}" for p in op.parameters)
    returns = f" {plain(op.returns)}" if op.returns and plain(op.returns) else ""
    return f"{_VISIBILITY[op.visibility]}{member(op.name)}({parameters}){returns}"


def _relation(relation: Relation) -> str:
    source, target = ident(relation.source), ident(relation.target)
    source_end = f' "{plain(relation.source_multiplicity)}"' if relation.source_multiplicity else ""
    target_end = f' "{plain(relation.target_multiplicity)}"' if relation.target_multiplicity else ""
    if relation.kind in ("inheritance", "realization"):  # parent on the left, arrow at parent
        arrow = "<|--" if relation.kind == "inheritance" else "<|.."
        line = f"  {target}{target_end} {arrow}{source_end} {source}"
    else:
        line = f"  {source}{source_end} {_ARROWS[relation.kind]}{target_end} {target}"
    text = plain(relation.label)
    return f"{line} : {text}" if text else line


def _sequence_view(sequence: Sequence, name: str, actors: set[str]) -> str:
    lines = ["sequenceDiagram", GENERATED]
    for participant in _participants(sequence):
        keyword = "actor" if participant in actors else "participant"
        lines.append(f"  {keyword} {participant}")
    for step in sequence.steps:
        source, target = ident(step.source), ident(step.target)
        message = label(step.message)
        if step.condition:
            message = f"[{label(step.condition)}] {message}"
        if step.kind == "note":
            over = source if source == target else f"{source},{target}"
            lines.append(f"  Note over {over}: {message}")
        else:
            lines.append(f"  {source}{_STEP_ARROWS[step.kind]}{target}: {message}")
    lines += _tag(name, _trace_ids([sequence.use_case], True))
    return _text(lines)


def _component_shape(component: Component, text: str) -> str:
    if component.kind == "database":
        return f'[("{text}")]'
    if component.kind == "external":
        return f'{{{{"{text}"}}}}'
    return f'["{text}"]'


def _summary(*parts: str) -> str:
    return " · ".join(label(p) for p in parts if p.strip())


def _component_view(model: DesignModel) -> str:
    lines = ["flowchart TB", GENERATED]
    components = sorted(model.components, key=lambda c: c.name)
    for component in components:
        text = _summary(component.name, component.kind, component.technology)
        classes = sorted(set(component.classes))
        if classes:
            text += "<br/>" + ", ".join(label(c) for c in classes)
        lines.append(f"  c_{ident(component.name)}{_component_shape(component, text)}")
        lines += _tag(ident(component.name), [f"class:{ident(c)}" for c in classes])
    for component in components:
        for dependency in sorted(set(component.depends_on)):
            lines.append(f"  c_{ident(component.name)} --> c_{ident(dependency)}")
    return _text(lines)


def _deployment_view(model: DesignModel) -> str:
    lines = ["flowchart LR", GENERATED]
    nodes: list[Node] = sorted(model.nodes, key=lambda n: n.name)
    for node in nodes:
        node_id = f"n_{ident(node.name)}"
        text = _summary(node.name, node.kind, node.technology)
        hosts = sorted(set(node.hosts))
        if not hosts:
            lines.append(f'  {node_id}["{text}"]')
            continue
        lines.append(f'  subgraph {node_id}["{text}"]')
        lines += [f'    {node_id}__{ident(h)}["{label(h)}"]' for h in hosts]
        lines.append("  end")
        lines += _tag(ident(node.name), [f"component:{ident(h)}" for h in hosts])
    for node in nodes:
        for link in sorted(node.connects_to, key=lambda k: (k.node, k.protocol)):
            arrow = f'-->|"{label(link.protocol)}"|' if link.protocol.strip() else "-->"
            lines.append(f"  n_{ident(node.name)} {arrow} n_{ident(link.node)}")
    return _text(lines)
