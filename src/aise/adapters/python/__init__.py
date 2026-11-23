"""Python implementation of the LanguageAdapter (see SPEC-python-adapter.md)."""

from collections.abc import Mapping
from pathlib import Path

from aise.adapters.base import (
    DeploymentFacts,
    DockerfileOptions,
    ProjectSpec,
    TestExecutionError,
    TestReport,
)
from aise.adapters.codemodel import CodeModel
from aise.adapters.python.facts import deployment_facts
from aise.adapters.python.structure import build_code_model
from aise.adapters.python.templates import dockerfile_template
from aise.adapters.python.testing import run_pytest
from aise.adapters.python.traces import extract_tags
from aise.adapters.sandbox import Sandbox, SandboxLike


class PythonAdapter:
    language = "python"

    def __init__(self, sandbox: SandboxLike | None = None) -> None:
        self.sandbox = sandbox or Sandbox()

    def code_model(self, files: Mapping[str, str]) -> CodeModel:
        """Model the project's `src/**/*.py` files; nothing is imported or executed."""
        return build_code_model(files)

    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]:
        """`@trace` tags with the definition they belong to (artifact-store TraceExtractor)."""
        return extract_tags(text)

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport:
        """Run the workspace's tests in the Docker sandbox; nothing runs on the host."""
        return await run_pytest(
            self.sandbox, root, select, timeout_s, branch_coverage=branch_coverage
        )

    def dockerfile_template(
        self, project: ProjectSpec, options: DockerfileOptions | None = None
    ) -> str:
        """deploy/Dockerfile: slim, non-root, exec-form only, deterministic."""
        return dockerfile_template(project, options)

    def deployment_facts(self, files: Mapping[str, str]) -> DeploymentFacts:
        """Env reads, literal GET routes and absolute path literals (`ast` only)."""
        return deployment_facts(files)


__all__ = ["PythonAdapter", "TestExecutionError"]
