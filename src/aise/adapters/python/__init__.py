"""Python implementation of the LanguageAdapter (see SPEC-python-adapter.md)."""

from collections.abc import Mapping

from aise.adapters.codemodel import CodeModel
from aise.adapters.python.structure import build_code_model


class PythonAdapter:
    language = "python"

    def code_model(self, files: Mapping[str, str]) -> CodeModel:
        """Model the project's `src/**/*.py` files; nothing is imported or executed."""
        return build_code_model(files)


__all__ = ["PythonAdapter"]
