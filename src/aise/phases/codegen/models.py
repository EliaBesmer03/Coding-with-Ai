"""Public, validated contracts for the P4 code-generation phase.

Every model can be produced by an LLM or loaded from a proposal, so this module is a trust
boundary: unknown fields and ambiguous values are rejected before internal code uses them.
"""

import keyword
import re
from pathlib import PurePosixPath
from typing import Annotated, Literal

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_PROJECT_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
_SCRIPT_CALLABLE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
    r":[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$"
)
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TRACE_LOOKALIKE = re.compile(r"^(?:req|nfr|con|uc|d)-[1-9][0-9]*$")


class ContractModel(BaseModel):
    """Strict base for all model-produced codegen contracts."""

    model_config = ConfigDict(extra="forbid", validate_default=True)


def _single_line(value: str, label: str) -> str:
    stripped = value.strip()
    if not stripped or any(character in stripped for character in "\n\r\x00"):
        raise ValueError(f"{label} must be a non-empty single-line string")
    return stripped


def _unique(values: list[str], label: str) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must not contain duplicates")
    return values


def _plain_relative_path(value: str) -> str:
    if not value or "\\" in value or "\x00" in value or value.startswith("/"):
        raise ValueError("path must be a plain relative POSIX path")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("path must be a plain relative POSIX path")
    path = PurePosixPath(value)
    if any(part.casefold() == ".git" for part in path.parts):
        raise ValueError("path must not point into a git directory")
    return path.as_posix()


def _package_name(requirement: str) -> str:
    return canonicalize_name(Requirement(requirement).name)


class Dependency(ContractModel):
    requirement: str
    reason: str
    design_refs: list[str] = Field(default_factory=list)

    @field_validator("requirement")
    @classmethod
    def _registry_requirement(cls, value: str) -> str:
        text = _single_line(value, "dependency requirement")
        try:
            parsed = Requirement(text)
        except InvalidRequirement as exc:
            raise ValueError("dependency must be a valid registry PEP 508 requirement") from exc
        if parsed.url is not None:
            raise ValueError("dependency must use a registry, not a URL, VCS or local path")
        rendered = str(parsed)
        name = canonicalize_name(parsed.name)
        if _TRACE_LOOKALIKE.fullmatch(name):
            raise ValueError(
                "dependency requirement must be a package name, not a requirement/trace ID"
            )
        return name + rendered[len(parsed.name) :]

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _single_line(value, "dependency reason")

    @field_validator("design_refs")
    @classmethod
    def _design_refs(cls, values: list[str]) -> list[str]:
        cleaned = [_single_line(value, "design reference") for value in values]
        return _unique(cleaned, "design_refs")


def served_entrypoint(entrypoint: list[str], port: int | None) -> list[str]:
    """The command a container runs: uvicorn binds 127.0.0.1:8000 by default (tic-tac-toe
    walkthrough: P6's probe was refused, and after a port change the server still listened on
    8000), so its host and port are stated. The approved plan itself stays unchanged."""
    if not entrypoint or PurePosixPath(entrypoint[0]).name != "uvicorn" or port is None:
        return list(entrypoint)
    arguments = list(entrypoint)
    if not any(item == "--host" or item.startswith("--host=") for item in arguments):
        arguments += ["--host", "0.0.0.0"]
    if not any(item == "--port" or item.startswith("--port=") for item in arguments):
        arguments += ["--port", str(port)]
    return arguments


class RuntimeSpec(ContractModel):
    entrypoint: list[str] = Field(min_length=1)
    port: int | None = Field(default=None, ge=1, le=65535)
    required_env: list[str] = Field(default_factory=list)

    @field_validator("entrypoint")
    @classmethod
    def _entrypoint(cls, values: list[str]) -> list[str]:
        return [_single_line(value, "entrypoint argument") for value in values]

    @field_validator("required_env")
    @classmethod
    def _required_env(cls, values: list[str]) -> list[str]:
        cleaned = [_single_line(value, "environment variable name") for value in values]
        for value in cleaned:
            if not _ENV_NAME.fullmatch(value):
                raise ValueError(
                    "environment variable names must use uppercase letters, digits and underscores"
                )
        return _unique(cleaned, "required_env")


class PathContract(ContractModel):
    path: str

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _plain_relative_path(value)


class PlannedFile(PathContract):
    component: str
    purpose: str
    kind: Literal["python", "resource"]
    design_elements: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)

    @field_validator("component", "purpose")
    @classmethod
    def _text_fields(cls, value: str, info: object) -> str:
        label = getattr(info, "field_name", "value")
        return _single_line(value, str(label))

    @field_validator("design_elements", "requirements", "use_cases")
    @classmethod
    def _references(cls, values: list[str], info: object) -> list[str]:
        label = str(getattr(info, "field_name", "references"))
        cleaned = [_single_line(value, label) for value in values]
        return _unique(cleaned, label)


class GenerationUnit(ContractModel):
    component: str
    depends_on: list[str] = Field(default_factory=list)
    files: list[PlannedFile] = Field(min_length=1)

    @field_validator("component")
    @classmethod
    def _component(cls, value: str) -> str:
        return _single_line(value, "component")

    @field_validator("depends_on")
    @classmethod
    def _dependencies(cls, values: list[str]) -> list[str]:
        cleaned = [_single_line(value, "component dependency") for value in values]
        return _unique(cleaned, "depends_on")


class CodePlan(ContractModel):
    package: str
    project_name: str
    version: str = "0.1.0"
    dependencies: list[Dependency] = Field(default_factory=list)
    runtime: RuntimeSpec
    script_name: str | None = None
    script_callable: str | None = None
    units: list[GenerationUnit] = Field(min_length=1)

    @field_validator("package")
    @classmethod
    def _package(cls, value: str) -> str:
        normalized = _single_line(value, "package").replace("-", "_").lower()
        if (
            not normalized.isascii()
            or not normalized.isidentifier()
            or keyword.iskeyword(normalized)
        ):
            raise ValueError("package must be a valid non-keyword Python identifier")
        return normalized

    @field_validator("project_name", "script_name")
    @classmethod
    def _distribution_names(cls, value: str | None, info: object) -> str | None:
        if value is None:
            return None
        label = (
            "project name" if getattr(info, "field_name", "") == "project_name" else "script name"
        )
        text = _single_line(value, label)
        if not _PROJECT_NAME.fullmatch(text):
            raise ValueError(f"{label} must contain only letters, digits, '.', '_' or '-'")
        return canonicalize_name(text)

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        text = _single_line(value, "version")
        try:
            return str(Version(text))
        except InvalidVersion as exc:
            raise ValueError("version must be a valid PEP 440 version") from exc

    @field_validator("script_callable")
    @classmethod
    def _script_callable(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = _single_line(value, "script callable")
        if not _SCRIPT_CALLABLE.fullmatch(text):
            raise ValueError("script callable must look like 'package.module:function'")
        return text

    @model_validator(mode="after")
    def _consistent_contract(self) -> "CodePlan":
        if (self.script_name is None) != (self.script_callable is None):
            raise ValueError("script_name and script_callable must be configured together")
        dependency_names = [_package_name(item.requirement) for item in self.dependencies]
        for name in dependency_names:
            if dependency_names.count(name) > 1:
                raise ValueError(f"duplicate dependency after normalisation: {name}")
        components = [unit.component for unit in self.units]
        if len(components) != len(set(components)):
            raise ValueError("generation units must not repeat a component")
        return self


class CodeContract(ContractModel):
    component: str
    modules: list[str] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    public_functions: list[str] = Field(default_factory=list)


class GeneratedFile(PathContract):
    content: str


class CodeFinding(ContractModel):
    rule: str
    severity: Literal["error", "warning"]
    message: str
    path: str | None = None
    element: str | None = None
    design_ref: str | None = None

    @field_validator("rule", "message")
    @classmethod
    def _required_text(cls, value: str, info: object) -> str:
        return _single_line(value, str(getattr(info, "field_name", "value")))

    @field_validator("path")
    @classmethod
    def _optional_path(cls, value: str | None) -> str | None:
        return _plain_relative_path(value) if value is not None else None


class AddFile(PathContract):
    op: Literal["add"] = "add"
    content: str
    expected_absent: Literal[True] = True


class HashedFileEdit(PathContract):
    expected_sha256: str

    @field_validator("expected_sha256")
    @classmethod
    def _expected_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if not _SHA256.fullmatch(normalized):
            raise ValueError("expected_sha256 must contain exactly 64 hexadecimal characters")
        return normalized


class ReplaceFile(HashedFileEdit):
    op: Literal["replace"] = "replace"
    content: str


class DeleteFile(HashedFileEdit):
    op: Literal["delete"] = "delete"


FileEdit = Annotated[AddFile | ReplaceFile | DeleteFile, Field(discriminator="op")]


class CodeRevision(ContractModel):
    kind: Literal["code"] = "code"
    explanation: str = Field(min_length=1, max_length=4_000)
    impact: str = Field(min_length=1, max_length=4_000)
    plan: CodePlan
    edits: list[FileEdit] = Field(default_factory=list, max_length=200)


class DesignRevisionRequired(ContractModel):
    kind: Literal["design"] = "design"
    explanation: str = Field(min_length=1, max_length=4_000)
    blocking_ref: str

    @field_validator("blocking_ref")
    @classmethod
    def _blocking_ref(cls, value: str) -> str:
        return _single_line(value, "blocking reference")


Revision = Annotated[CodeRevision | DesignRevisionRequired, Field(discriminator="kind")]


class RevisionOutlineFile(PathContract):
    op: Literal["add", "replace", "delete"]
    change: str = Field(min_length=1, max_length=2_000)


class RevisionOutline(ContractModel):
    """A code revision without file contents: written file by file when one answer would be
    too long for the model (tic-tac-toe walkthrough)."""

    explanation: str = Field(min_length=1, max_length=4_000)
    impact: str = Field(min_length=1, max_length=4_000)
    plan: CodePlan
    files: list[RevisionOutlineFile] = Field(min_length=1, max_length=60)


class RevisionDecision(ContractModel):
    decision: Revision


class CodeProposalPayload(ContractModel):
    plan: CodePlan
    edits: list[FileEdit] = Field(min_length=1, max_length=200)
    design_sha256: str
    impact: str = Field(min_length=1, max_length=4_000)
    findings: list[CodeFinding] = Field(default_factory=list)

    @field_validator("design_sha256")
    @classmethod
    def _design_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if not _SHA256.fullmatch(normalized):
            raise ValueError("design_sha256 must contain exactly 64 hexadecimal characters")
        return normalized
