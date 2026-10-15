"""Python implementation of the LanguageAdapter (see SPEC-python-adapter.md)."""

from collections.abc import Mapping

from aise.adapters.codemodel import CodeModel
from aise.adapters.python.structure import build_code_model
from aise.adapters.python.traces import extract_tags


class PythonAdapter:
    language = "python"

    def code_model(self, files: Mapping[str, str]) -> CodeModel:
        """Model the project's `src/**/*.py` files; nothing is imported or executed."""
        return build_code_model(files)

    def extract(self, path: str, text: str) -> list[tuple[str | None, int, list[str]]]:
        """`@trace` tags with the definition they belong to (artifact-store TraceExtractor)."""
        return extract_tags(text)


__all__ = ["PythonAdapter"]
