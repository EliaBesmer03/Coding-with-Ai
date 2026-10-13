"""System prompts as Markdown files; `${name}` is filled per run, `$$` is a literal `$`."""

from collections.abc import Mapping
from pathlib import Path
from string import Template

from aise.core.errors import PromptNotFoundError, PromptVariableError

PACKAGE_PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


class PromptLibrary:
    def __init__(self, root: Path = PACKAGE_PROMPTS) -> None:
        self._root = root.resolve()

    def render(self, name: str, variables: Mapping[str, str]) -> str:
        path = (self._root / f"{name}.md").resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            raise PromptNotFoundError(f"prompt '{name}' not found at {path}")
        try:
            return Template(path.read_text()).substitute(variables)
        except KeyError as exc:
            raise PromptVariableError(
                f"prompt '{name}' needs variable {exc.args[0]!r}, got: {sorted(variables)}"
            ) from exc
        except ValueError as exc:
            raise PromptVariableError(
                f"prompt '{name}' has an invalid placeholder ({exc}); write $$ for a literal $"
            ) from exc
