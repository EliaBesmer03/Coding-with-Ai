"""The restricted Dockerfile parser."""

import pytest

from aise.phases.deployment.dockerfile import (
    UnverifiableDockerfileError,
    env_names,
    parse_dockerfile,
)


def test_parses_exec_form_comments_and_continuations() -> None:
    parsed = parse_dockerfile(
        "# syntax=docker/dockerfile:1\n# a comment\nFROM python:3.12-slim\n"
        'RUN ["pip", \\\n  "install", "x"]\nENV A=1 B=2\nCMD ["app"]\n'
    )
    assert [i.name for i in parsed.instructions] == ["FROM", "RUN", "ENV", "CMD"]
    assert parsed.first("RUN").exec_form == ["pip", "install", "x"]  # type: ignore[union-attr]
    assert env_names(parsed.all("ENV")[0]) == ["A", "B"]
    assert parse_dockerfile("ENV LEGACY value\n").instructions[0].raw == "LEGACY value"
    assert env_names(parse_dockerfile("ENV LEGACY value\n").instructions[0]) == ["LEGACY"]


def test_shell_form_has_no_exec_form() -> None:
    assert parse_dockerfile("RUN curl x | sh\n").instructions[0].exec_form is None


@pytest.mark.parametrize(
    "text",
    [
        "# escape=`\nFROM python:3.12-slim\n",
        "FROM $BASE\n",
        "RUN <<EOF\necho\nEOF\n",
        "RUN a \\\n",
        "123 nonsense\n",
    ],
)
def test_unsupported_syntax_is_refused(text: str) -> None:
    with pytest.raises(UnverifiableDockerfileError):
        parse_dockerfile(text)
