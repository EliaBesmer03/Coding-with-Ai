"""Traceability: `@trace` tags in artefacts → an index of which element realises which ID.

Defined IDs: requirements (REQ/NFR/CON, from requirements.md) and use cases (UC, from tags
in design/use-case.mmd whose element is the UC id). Every tagged diagram element is also
addressable as `<diagram>:<element>`, e.g. `class:TaskService`.
"""

import re

from pydantic import BaseModel

from aise.store.models import ArtifactKind

USE_CASE_DIAGRAM = "design/use-case.mmd"
TRACE_ID = re.compile(r"^(REQ|NFR|CON|UC)-[1-9][0-9]*$")
ELEMENT_ADDRESS = re.compile(r"^[a-z][a-z0-9-]*:[A-Za-z_][\w.-]*$")
_MERMAID_TAG = re.compile(r"^\s*%%\s*@trace\b(?P<body>.*)$")
_TAG_BODY = re.compile(r"^\s*(?P<element>\S+?)\s*->\s*(?P<ids>.*?)\s*$")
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

    def definition(self, trace_id: str) -> TraceRef | None:
        return self.definitions.get(trace_id)

    def dangling(self) -> list[TraceRef]:
        """Refs that point at IDs or elements nobody defines (only the unknown ids kept)."""
        known = set(self.definitions) | {r.element for r in self.refs if r.element}
        result = []
        for ref in self.refs:
            unknown = [i for i in ref.ids if i not in known]
            if unknown:
                result.append(ref.model_copy(update={"ids": unknown}))
        return sorted(result, key=_flow_order)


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
                element=f"{diagram}:{element}",
                line=number,
                ids=ids,
            )
        )
    return refs, issues


def parse_tag_body(body: str) -> tuple[str, list[str]] | str:
    """`<element> -> ID, ID` → (element, ids), or an error message."""
    match = _TAG_BODY.match(body)
    if not match:
        return f"malformed @trace tag, expected '@trace <element> -> ID, ...': {body.strip()!r}"
    ids = [i.strip() for i in match["ids"].split(",") if i.strip()]
    if not ids:
        return f"@trace tag for {match['element']!r} lists no ids"
    invalid = [i for i in ids if not (TRACE_ID.match(i) or ELEMENT_ADDRESS.match(i))]
    if invalid:
        return f"@trace tag has invalid ids {invalid} (expected REQ-n, UC-n or diagram:Element)"
    return match["element"], ids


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


def _flow_order(ref: TraceRef) -> tuple[int, int, str, int]:
    use_case_first = 0 if ref.path == USE_CASE_DIAGRAM else 1
    return (_KIND_ORDER.index(ref.kind), use_case_first, ref.path, ref.line)
