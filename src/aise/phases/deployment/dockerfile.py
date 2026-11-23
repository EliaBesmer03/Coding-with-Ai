"""A small, restricted Dockerfile parser: comments, line continuations and exec-form JSON.

Unsupported syntax (heredocs, parser directives other than `# syntax`, variable expansion in
`FROM`) raises `UnverifiableDockerfileError`: P6 never guesses what an instruction means.
"""

import json
import re
from dataclasses import dataclass, field

_INSTRUCTION = re.compile(r"^(?P<name>[A-Za-z]+)(?:\s+(?P<args>.*))?$", re.DOTALL)
_DIRECTIVE = re.compile(r"^#\s*(?P<key>[a-zA-Z]+)\s*=")


class UnverifiableDockerfileError(ValueError):
    """The Dockerfile uses syntax the restricted parser does not verify."""


@dataclass(frozen=True)
class Instruction:
    name: str  # upper case: FROM, RUN, ...
    raw: str  # argument text as written (continuations joined)
    exec_form: list[str] | None  # parsed JSON array, if the arguments are one
    line: int


@dataclass
class ParsedDockerfile:
    instructions: list[Instruction] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)

    def all(self, name: str) -> list[Instruction]:
        return [i for i in self.instructions if i.name == name]

    def first(self, name: str) -> Instruction | None:
        found = self.all(name)
        return found[0] if found else None


def parse_dockerfile(text: str) -> ParsedDockerfile:
    parsed = ParsedDockerfile()
    lines = text.splitlines()
    index = 0
    seen_instruction = False
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        number = index + 1
        index += 1
        if not stripped:
            continue
        if stripped.startswith("#"):
            directive = _DIRECTIVE.match(stripped)
            if directive and not seen_instruction and directive["key"].lower() != "syntax":
                raise UnverifiableDockerfileError(
                    f"line {number}: parser directive {directive['key']!r} is not supported"
                )
            parsed.comments.append(stripped[1:].strip())
            continue
        buffer = stripped
        while buffer.endswith("\\"):
            buffer = buffer[:-1].rstrip() + " "
            while index < len(lines) and lines[index].strip().startswith("#"):
                index += 1  # comment lines inside a continuation are ignored by Docker
            if index >= len(lines):
                raise UnverifiableDockerfileError(f"line {number}: dangling line continuation")
            buffer += lines[index].strip()
            index += 1
        match = _INSTRUCTION.match(buffer)
        if not match:
            raise UnverifiableDockerfileError(f"line {number}: not an instruction: {buffer[:60]!r}")
        name = match["name"].upper()
        args = (match["args"] or "").strip()
        if "<<" in args:
            raise UnverifiableDockerfileError(f"line {number}: heredocs are not supported")
        if name == "FROM" and "$" in args:
            raise UnverifiableDockerfileError(
                f"line {number}: variable expansion in FROM is not supported"
            )
        parsed.instructions.append(
            Instruction(name=name, raw=args, exec_form=_exec_form(args), line=number)
        )
        seen_instruction = True
    return parsed


def _exec_form(args: str) -> list[str] | None:
    if not args.startswith("["):
        return None
    try:
        value = json.loads(args)
    except json.JSONDecodeError:
        return None
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    return None


def env_names(instruction: Instruction) -> list[str]:
    """Names set by `ENV a=b c=d` or legacy `ENV a b`."""
    raw = instruction.raw
    if "=" not in raw.split(" ", 1)[0]:
        return [raw.split(" ", 1)[0]] if raw else []
    return [part.split("=", 1)[0] for part in raw.split() if "=" in part]
