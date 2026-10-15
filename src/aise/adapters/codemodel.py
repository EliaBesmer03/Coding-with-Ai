"""Language-neutral model of a code base: the ground truth compared against UML diagrams."""

from typing import Literal

from pydantic import BaseModel

Visibility = Literal["public", "protected", "private"]
FunctionKind = Literal["function", "method", "staticmethod", "classmethod", "property"]


class Import(BaseModel):
    module: str  # "todo.repository" or "fastapi"
    names: list[str]  # ["TaskRepository"]; [] for "import x"
    internal: bool  # the module belongs to this project
    line: int


class Param(BaseModel):
    name: str  # "*args" / "**kwargs" keep their stars
    annotation: str | None  # source text of the hint


class Call(BaseModel):
    expression: str  # source text, e.g. "self.repo.save(task)"
    target: str | None  # resolved "todo.repository.TaskRepository.save", or None
    line: int


class Function(BaseModel):
    name: str
    qualname: str  # within the module: "TaskService.complete" or "create_service"
    params: list[Param]  # without self/cls
    returns: str | None
    decorators: list[str]
    kind: FunctionKind
    visibility: Visibility
    is_async: bool
    calls: list[Call] = []
    line: int


class Attribute(BaseModel):
    name: str
    annotation: str | None
    scope: Literal["class", "instance"]
    visibility: Visibility
    line: int


class Relation(BaseModel):
    kind: Literal["inheritance", "association", "dependency"]
    source: str  # class qualname
    target: str  # project class qualname
    via: str
    multiplicity: Literal["1", "0..1", "*"] | None = None


class ClassModel(BaseModel):
    name: str
    qualname: str  # "todo.service.TaskService"
    module: str
    bases: list[str]
    is_dataclass: bool
    is_abstract: bool
    is_enum: bool
    attributes: list[Attribute]
    methods: list[Function]
    line: int


class ModuleModel(BaseModel):
    path: str  # workspace-relative, "src/todo/service.py"
    name: str  # "todo.service"
    imports: list[Import]
    functions: list[Function]
    classes: list[ClassModel]


class ParseIssue(BaseModel):
    path: str
    line: int
    message: str


class CodeModel(BaseModel):
    modules: list[ModuleModel]
    relations: list[Relation] = []
    issues: list[ParseIssue] = []

    def classes(self) -> list[ClassModel]:
        return [c for m in self.modules for c in m.classes]

    def find_class(self, name: str) -> ClassModel | None:
        """By qualname, or by simple name (first match)."""
        classes = self.classes()
        return next((c for c in classes if c.qualname == name), None) or next(
            (c for c in classes if c.name == name), None
        )
