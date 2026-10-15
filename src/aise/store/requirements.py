"""requirements.md ↔ RequirementsDoc. `render` writes the canonical format; `parse` accepts it
plus common hand-edit variations and reports problems with their line number."""

import json
import re
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from aise.store.errors import ArtifactFormatError

RequirementType = Literal["functional", "non-functional", "constraint"]
Priority = Literal["must", "should", "could", "wont"]

TYPE_BY_PREFIX: dict[str, RequirementType] = {
    "REQ": "functional",
    "NFR": "non-functional",
    "CON": "constraint",
}
ID_PATTERN = r"^(REQ|NFR|CON)-[1-9][0-9]*$"
FILE = "requirements.md"

# id runs to the first space/':'/'·'; a hyphen or en dash only separates between spaces
_HEADING = re.compile(
    r"^##\s+(?P<id>[^\s:·]+)(?:\s*[·:]\s*|\s+[\u2013-]\s+|\s+)?(?P<title>.*?)\s*$"
)
_FIELD = re.compile(r"^[-*]\s+(?P<key>[A-Za-z][\w-]*)\s*:\s*(?P<value>.*?)\s*$")
_ITEM = re.compile(r"^[-*]\s+(?:\[[ xX]\]\s+)?(?P<text>.+?)\s*$")
_ACCEPTANCE = re.compile(r"^\*\*acceptance:?\*\*:?\s*$", re.IGNORECASE)


class Requirement(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=1)
    type: RequirementType
    priority: Priority
    source: str | None = None
    description: str = ""
    acceptance: list[str] = []

    @model_validator(mode="after")
    def _type_matches_prefix(self) -> Self:
        expected = TYPE_BY_PREFIX[self.id.split("-")[0]]
        if self.type != expected:
            raise ValueError(f"{self.id} must have type '{expected}', not '{self.type}'")
        return self


class RequirementsDoc(BaseModel):
    project: str
    version: int = 0
    requirements: list[Requirement] = []
    open_questions: list[str] = []

    def get(self, requirement_id: str) -> Requirement | None:
        return next((r for r in self.requirements if r.id == requirement_id), None)


def render(doc: RequirementsDoc) -> str:
    lines = ["---", f"project: {doc.project}", f"version: {doc.version}", "---"]
    for r in doc.requirements:
        lines += ["", f"## {r.id} · {r.title}", f"- type: {r.type}", f"- priority: {r.priority}"]
        if r.source is not None:
            lines.append(f"- source: {json.dumps(r.source, ensure_ascii=False)}")
        if r.description:
            lines += ["", r.description]
        if r.acceptance:
            lines += ["", "**Acceptance**", *(f"- {item}" for item in r.acceptance)]
    if doc.open_questions:
        lines += ["", "## Open questions", *(f"- {q}" for q in doc.open_questions)]
    return "\n".join(lines) + "\n"


def parse(text: str, path: str = FILE) -> RequirementsDoc:
    return _Parser(text.splitlines(), path).parse()


class _Section:
    def __init__(self, line: int, requirement_id: str, title: str) -> None:
        self.line = line
        self.id = requirement_id
        self.title = title
        self.fields: dict[str, str] = {}
        self.description: list[str] = []
        self.acceptance: list[str] = []
        self.mode: Literal["fields", "description", "acceptance"] = "fields"


class _Parser:
    def __init__(self, lines: list[str], path: str) -> None:
        self.lines = lines
        self.path = path

    def fail(self, line: int, message: str) -> ArtifactFormatError:
        return ArtifactFormatError(self.path, line, message)

    def parse(self) -> RequirementsDoc:
        meta, body_start = self._front_matter()
        requirements: list[Requirement] = []
        open_questions: list[str] = []
        section: _Section | None = None
        in_questions = False

        for number, line in enumerate(self.lines[body_start:], start=body_start + 1):
            stripped = line.strip()
            if stripped.startswith("## "):
                if section:
                    requirements.append(self._finish(section))
                section, in_questions = None, False
                if stripped[3:].strip().casefold() == "open questions":
                    in_questions = True
                    continue
                section = self._heading(number, stripped)
                if any(r.id == section.id for r in requirements):
                    raise self.fail(number, f"duplicate requirement id {section.id}")
            elif in_questions:
                if stripped:
                    open_questions.append(self._item(number, stripped))
            elif section:
                self._section_line(section, number, line)
            elif stripped and not stripped.startswith("# "):
                raise self.fail(number, f"stray text outside a requirement section: {stripped!r}")
        if section:
            requirements.append(self._finish(section))

        return RequirementsDoc(
            project=meta["project"],
            version=int(meta["version"]),
            requirements=requirements,
            open_questions=open_questions,
        )

    def _front_matter(self) -> tuple[dict[str, str], int]:
        if not self.lines or self.lines[0].strip() != "---":
            raise self.fail(1, "file must start with a '---' front-matter block")
        meta: dict[str, str] = {}
        for number, line in enumerate(self.lines[1:], start=2):
            if line.strip() == "---":
                if "project" not in meta:
                    raise self.fail(number, "front-matter needs 'project'")
                meta.setdefault("version", "0")
                return meta, number
            key, sep, value = line.partition(":")
            key, value = key.strip(), value.strip()
            if not sep or key not in ("project", "version"):
                raise self.fail(number, f"unknown front-matter line {line.strip()!r}")
            if key == "version" and not value.isdigit():
                raise self.fail(number, f"version must be a number, got {value!r}")
            meta[key] = value
        raise self.fail(len(self.lines), "front-matter block is not closed with '---'")

    def _heading(self, number: int, stripped: str) -> _Section:
        match = _HEADING.match(stripped)
        if not match or not re.match(ID_PATTERN, match["id"]):
            raise self.fail(
                number, f"expected '## REQ-n · Title' (or NFR-n, CON-n), got {stripped!r}"
            )
        title = (match["title"] or "").strip()
        if not title:
            raise self.fail(number, f"{match['id']} has no title")
        return _Section(number, match["id"], title)

    def _section_line(self, section: _Section, number: int, line: str) -> None:
        stripped = line.strip()
        if _ACCEPTANCE.match(stripped):
            section.mode = "acceptance"
            return
        if section.mode == "acceptance":
            if stripped:
                section.acceptance.append(self._item(number, stripped))
            return
        field = _FIELD.match(stripped) if section.mode == "fields" else None
        if field:
            self._field(section, number, field["key"].lower(), field["value"])
            return
        if stripped or section.description:
            section.mode = "description"
            section.description.append(line.rstrip())

    def _field(self, section: _Section, number: int, key: str, value: str) -> None:
        if key == "type":
            expected = TYPE_BY_PREFIX[section.id.split("-")[0]]
            if value != expected:
                raise self.fail(number, f"{section.id} must have type '{expected}', not {value!r}")
        elif key == "priority":
            if value not in ("must", "should", "could", "wont"):
                raise self.fail(number, f"priority must be must/should/could/wont, not {value!r}")
        elif key == "source":
            if value.startswith('"'):
                try:
                    value = json.loads(value)
                except json.JSONDecodeError as exc:
                    raise self.fail(number, f"source is not a valid quoted string: {exc}") from exc
        else:
            raise self.fail(number, f"unknown field {key!r} (allowed: type, priority, source)")
        section.fields[key] = value

    def _item(self, number: int, stripped: str) -> str:
        match = _ITEM.match(stripped)
        if not match:
            raise self.fail(number, f"expected a list item '- ...', got {stripped!r}")
        return match["text"]

    def _finish(self, section: _Section) -> Requirement:
        for required in ("type", "priority"):
            if required not in section.fields:
                raise self.fail(section.line, f"{section.id} is missing '- {required}: ...'")
        return Requirement.model_validate(
            {
                "id": section.id,
                "title": section.title,
                **section.fields,
                "description": "\n".join(section.description).strip(),
                "acceptance": section.acceptance,
            }
        )
