"""Traceability: `@trace` tags in artefacts → an index of which element realises which ID.

Defined IDs: requirements (REQ/NFR/CON, from requirements.md), use cases (UC, from tags in
design/use-case.mmd whose element is the UC id) and design decisions (D-n, from the decision
log in design/design.json). Every tagged diagram element is also addressable as
`<diagram>:<element>`, e.g. `class:TaskService`.
"""

import json
import re
from typing import Protocol

from pydantic import BaseModel

from aise.store.models import ArtifactKind

USE_CASE_DIAGRAM = "design/use-case.mmd"
TRACE_ID = re.compile(r"^(REQ|NFR|CON|UC|D)-[1-9][0-9]*$")
ELEMENT_ADDRESS = re.compile(r"^[a-z][a-z0-9-]*:[A-Za-z_][\w.-]*$")
_MERMAID_TAG = re.compile(r"^\s*%%\s*@trace\b(?P<body>.*)$")
# words that start a Mermaid statement; a model name equal to one is rendered with a `_` suffix
MERMAID_KEYWORDS = frozenset({
    "end", "graph", "flowchart", "subgraph", "click", "style", "classdef", "linkstyle", "class",
    "direction", "default", "call", "callback", "href", "participant", "actor", "note", "loop",
    "alt", "else", "opt", "par", "and", "rect", "critical", "break", "option", "activate",
    "deactivate", "autonumber", "title", "acctitle", "accdescr", "link", "links", "box",
    "create", "destroy", "over", "namespace", "cssclass",
})  # fmt: skip
_TAG_BODY = re.compile(r"^\s*(?P<element>\S+?)\s*->\s*(?P<ids>.*?)\s*$")
_FILE_TAG = re.compile(r"@trace\b(?P<body>.*)$")
_COMMENT_END = re.compile(r"\s*(?:#\}|-->|\*/|--\}|%\}\s*)$")
_REQUIREMENT_HEADING = re.compile(r"^##\s+(?P<id>(REQ|NFR|CON)-[1-9][0-9]*)\b")
_KIND_ORDER = [
    ArtifactKind.REQUIREMENTS,
    ArtifactKind.DIAGRAM,
    ArtifactKind.CODE,
    ArtifactKind.TEST,
    ArtifactKind.DEPLOYMENT,
    ArtifactKind.DOC,
]


class TraceRef(BaseModel):
    path: str
    kind: ArtifactKind
    element: str | None  # e.g. "class:TaskService"; None for a file-level tag
    line: int
    ids: list[str]  # trace IDs or element addresses this element realises


# (element, line, ids): plain tuples so extractors (python-adapter) need not import the store
ExtractedTag = tuple[str | None, int, list[str]]


class TraceExtractor(Protocol):
    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]: ...


class Coverage(BaseModel):
    id: str
    design: bool
    code: bool
    test: bool

    @property
    def missing(self) -> list[str]:
        return [name for name in ("design", "code", "test") if not getattr(self, name)]


class TraceIssue(BaseModel):
    path: str
    line: int
    message: str


class TraceIndex(BaseModel):
    refs: list[TraceRef]
    definitions: dict[str, TraceRef]
    issues: list[TraceIssue]

    def where(self, trace_id: str) -> list[TraceRef]:
        """Everything that realises `trace_id`, in artefact-flow order (design → code → test)."""
        return sorted((r for r in self.refs if trace_id in r.ids), key=_flow_order)

    def ids_of(self, path: str, element: str | None = None) -> list[str]:
        if element is not None:
            matching = [r for r in self.refs if r.path == path and r.element == element]
            return list(dict.fromkeys(i for r in matching for i in r.ids))
        return sorted({i for r in self.refs if r.path == path for i in r.ids})

    def realisations(self, trace_id: str) -> list[TraceRef]:
        """Direct and indirect realisers: REQ-2 ← class:TaskService ← code tagged with it."""
        found: list[TraceRef] = []
        frontier = [trace_id]
        seen = {trace_id}
        while frontier:
            target = frontier.pop()
            for ref in self.refs:
                if target in ref.ids and ref not in found:
                    found.append(ref)
                    for name in (ref.element, _defined_id(ref)):
                        if name and name not in seen:
                            seen.add(name)
                            frontier.append(name)
        return sorted(found, key=_flow_order)

    def uncovered(self) -> list[Coverage]:
        """Requirements that lack a design element, code or a test (directly or indirectly)."""
        gaps = []
        for trace_id, definition in self.definitions.items():
            if definition.kind is not ArtifactKind.REQUIREMENTS:
                continue
            kinds = {ref.kind for ref in self.realisations(trace_id)}
            coverage = Coverage(
                id=trace_id,
                design=ArtifactKind.DIAGRAM in kinds,
                code=ArtifactKind.CODE in kinds,
                test=ArtifactKind.TEST in kinds,
            )
            if coverage.missing:
                gaps.append(coverage)
        return sorted(gaps, key=lambda c: c.id)

    def definition(self, trace_id: str) -> TraceRef | None:
        return self.definitions.get(trace_id)

    def dangling(self) -> list[TraceRef]:
        """Refs that point at IDs or elements nobody defines (only the unknown ids kept)."""
        known = self.known_ids()
        result = []
        for ref in self.refs:
            unknown = [i for i in ref.ids if i not in known]
            if unknown:
                result.append(ref.model_copy(update={"ids": unknown}))
        return sorted(result, key=_flow_order)

    def known_ids(self) -> set[str]:
        """Defined IDs, concrete element addresses and canonical sequence aliases."""
        known = set(self.definitions) | {r.element for r in self.refs if r.element}
        known |= {
            f"sequence:{ref.element.split(':', 1)[1]}"
            for ref in self.refs
            if ref.path.startswith("design/sequence-") and ref.element and ":" in ref.element
        }
        return {item for item in known if item is not None}


def diagram_refs(path: str, text: str) -> tuple[list[TraceRef], list[TraceIssue]]:
    diagram = path.removeprefix("design/").removesuffix(".mmd")
    refs: list[TraceRef] = []
    issues: list[TraceIssue] = []
    for number, line in enumerate(text.splitlines(), start=1):
        tag = _MERMAID_TAG.match(line)
        if not tag:
            continue
        parsed = parse_tag_body(tag["body"])
        if isinstance(parsed, str):
            issues.append(TraceIssue(path=path, line=number, message=parsed))
            continue
        element, ids = parsed
        refs.append(
            TraceRef(
                path=path,
                kind=ArtifactKind.DIAGRAM,
                element=f"{diagram}:{model_name(element)}",
                line=number,
                ids=ids,
            )
        )
    return refs, issues


def model_name(element: str) -> str:
    """The model name behind a diagram identifier: `Note_` → `Note` (Mermaid keyword suffix)."""
    head, dot, rest = element.partition(".")
    if head.endswith("_") and head[:-1].lower() in MERMAID_KEYWORDS:
        head = head[:-1]
    return head + dot + rest


def parse_tag_body(body: str) -> tuple[str, list[str]] | str:
    """`<element> -> ID, ID` → (element, ids), or an error message."""
    match = _TAG_BODY.match(body)
    if not match:
        return f"malformed @trace tag, expected '@trace <element> -> ID, ...': {body.strip()!r}"
    ids = validate_ids([i.strip() for i in match["ids"].split(",")])
    return (match["element"], ids) if isinstance(ids, list) else ids


def validate_ids(ids: list[str]) -> list[str] | str:
    ids = [i for i in ids if i]
    if not ids:
        return "@trace tag lists no ids"
    invalid = [i for i in ids if not (TRACE_ID.match(i) or ELEMENT_ADDRESS.match(i))]
    if invalid:
        return (
            f"@trace tag has invalid ids {invalid} (expected REQ-n, UC-n, D-n or diagram:Element)"
        )
    return ids


def file_level_refs(
    path: str, kind: ArtifactKind, text: str
) -> tuple[list[TraceRef], list[TraceIssue]]:
    """Fallback when no extractor knows the language: `@trace -> IDs` anywhere in a line."""
    refs: list[TraceRef] = []
    issues: list[TraceIssue] = []
    for number, line in enumerate(text.splitlines(), start=1):
        tag = _FILE_TAG.search(line)
        if not tag:
            continue
        before, arrow, after = tag["body"].partition("->")
        if not arrow or before.strip():
            message = f"malformed @trace tag, expected '@trace -> ID, ...': {line.strip()!r}"
            issues.append(TraceIssue(path=path, line=number, message=message))
            continue
        ids = validate_ids([i.strip() for i in _COMMENT_END.sub("", after).split(",")])
        if isinstance(ids, str):
            issues.append(TraceIssue(path=path, line=number, message=ids))
            continue
        refs.append(TraceRef(path=path, kind=kind, element=None, line=number, ids=ids))
    return refs, issues


def extracted_refs(
    path: str, kind: ArtifactKind, tags: list[tuple[str | None, int, list[str]]]
) -> tuple[list[TraceRef], list[TraceIssue]]:
    refs: list[TraceRef] = []
    issues: list[TraceIssue] = []
    for element, line, raw_ids in tags:
        ids = validate_ids(raw_ids)
        if isinstance(ids, str):
            issues.append(TraceIssue(path=path, line=line, message=ids))
            continue
        refs.append(TraceRef(path=path, kind=kind, element=element, line=line, ids=ids))
    return refs, issues


def requirement_definitions(path: str, text: str) -> dict[str, TraceRef]:
    definitions = {}
    for number, line in enumerate(text.splitlines(), start=1):
        heading = _REQUIREMENT_HEADING.match(line.strip())
        if heading:
            definitions[heading["id"]] = TraceRef(
                path=path,
                kind=ArtifactKind.REQUIREMENTS,
                element=heading["id"],
                line=number,
                ids=[],
            )
    return definitions


def use_case_definitions(refs: list[TraceRef]) -> dict[str, TraceRef]:
    definitions = {}
    for ref in refs:
        name = (ref.element or "").removeprefix("use-case:")
        if ref.path == USE_CASE_DIAGRAM and name.startswith("UC-") and TRACE_ID.match(name):
            definitions[name] = ref
    return definitions


def design_definitions(path: str, text: str) -> dict[str, TraceRef]:
    """Decision and deployment-node addresses from the structured design model.

    Invalid JSON is ignored here because the design phase owns that error. Decisions define
    bare `D-n` ids; nodes and components define their `node:Name`/`component:Name` references,
    including components that own no tagged diagram element.
    """
    try:
        model = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(model, dict):
        return {}
    lines = text.splitlines()
    definitions: dict[str, TraceRef] = {}

    def add(identifier: str, element: str, needle: str) -> None:
        line = next(
            (
                number
                for number, value in enumerate(lines, start=1)
                if value.strip().startswith(needle)
            ),
            1,
        )
        definitions[identifier] = TraceRef(
            path=path,
            kind=ArtifactKind.DIAGRAM,
            element=element,
            line=line,
            ids=[],
        )

    decisions = model.get("decisions")
    for item in decisions if isinstance(decisions, list) else []:
        decision_id = item.get("id") if isinstance(item, dict) else None
        if (
            isinstance(decision_id, str)
            and decision_id.startswith("D-")
            and TRACE_ID.match(decision_id)
        ):
            add(decision_id, f"decision:{decision_id}", f'"id": "{decision_id}"')
    nodes = model.get("nodes")
    for item in nodes if isinstance(nodes, list) else []:
        name = item.get("name") if isinstance(item, dict) else None
        if isinstance(name, str) and ELEMENT_ADDRESS.match(f"node:{name}"):
            add(f"node:{name}", f"node:{name}", f'"name": "{name}"')
    components = model.get("components")
    for item in components if isinstance(components, list) else []:
        name = item.get("name") if isinstance(item, dict) else None
        if isinstance(name, str) and ELEMENT_ADDRESS.match(f"component:{name}"):
            add(f"component:{name}", f"component:{name}", f'"name": "{name}"')
    return definitions


def _defined_id(ref: TraceRef) -> str | None:
    """The UC id a use-case element defines, so realisations can follow UC-1 → REQ-1."""
    name = (ref.element or "").removeprefix("use-case:")
    return (
        name
        if ref.path == USE_CASE_DIAGRAM and name.startswith("UC-") and TRACE_ID.match(name)
        else None
    )


def _flow_order(ref: TraceRef) -> tuple[int, int, str, int]:
    use_case_first = 0 if ref.path == USE_CASE_DIAGRAM else 1
    return (_KIND_ORDER.index(ref.kind), use_case_first, ref.path, ref.line)
