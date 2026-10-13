from pathlib import Path

import pytest

from aise.core import AgentRunner, AgentSpec, Completion, Message, ModelRole, ScriptedLLM
from aise.core.errors import PromptNotFoundError, PromptVariableError
from aise.core.prompts import PromptLibrary


def test_package_demo_prompt_substitutes_project_name() -> None:
    rendered = PromptLibrary().render("demo/echo", {"project_name": "todo-app"})

    assert "todo-app" in rendered
    assert "${project_name}" not in rendered


def test_nested_prompt_name_maps_to_subdirectory(tmp_path: Path) -> None:
    (tmp_path / "requirements").mkdir()
    (tmp_path / "requirements" / "analyst.md").write_text("Analyse ${what}.")

    rendered = PromptLibrary(tmp_path).render("requirements/analyst", {"what": "the brief"})

    assert rendered == "Analyse the brief."


def test_unused_variables_are_ignored(tmp_path: Path) -> None:
    (tmp_path / "plain.md").write_text("No placeholders here.")

    rendered = PromptLibrary(tmp_path).render("plain", {"extra": "ignored"})

    assert rendered == "No placeholders here."


def test_escaped_dollar_stays_literal(tmp_path: Path) -> None:
    (tmp_path / "price.md").write_text("Costs $$5 for ${who}.")

    rendered = PromptLibrary(tmp_path).render("price", {"who": "you"})

    assert rendered == "Costs $5 for you."


def test_missing_prompt_file_raises_with_path(tmp_path: Path) -> None:
    with pytest.raises(PromptNotFoundError, match=r"nope\.md"):
        PromptLibrary(tmp_path).render("nope", {})


def test_missing_variable_raises_with_its_name(tmp_path: Path) -> None:
    (tmp_path / "greet.md").write_text("Hello ${name}, welcome to ${project}.")

    with pytest.raises(PromptVariableError, match="project"):
        PromptLibrary(tmp_path).render("greet", {"name": "Ada"})


def test_prompt_names_cannot_escape_the_prompt_directory(tmp_path: Path) -> None:
    (tmp_path / "secret.md").write_text("outside")
    library_root = tmp_path / "prompts"
    library_root.mkdir()

    with pytest.raises(PromptNotFoundError):
        PromptLibrary(library_root).render("../secret", {})


async def test_runner_passes_prompt_vars_and_fails_early_when_one_is_missing(
    tmp_path: Path,
) -> None:
    (tmp_path / "scoped.md").write_text("You work on ${project_name}.")
    llm = ScriptedLLM(
        [Completion(message=Message(role="assistant", content="ok"), model="scripted/test")]
    )
    runner = AgentRunner(llm, prompts=PromptLibrary(tmp_path))
    agent = AgentSpec(name="scoped", prompt="scoped", role=ModelRole.FAST)

    with pytest.raises(PromptVariableError):
        await runner.run(agent, "hello")
    assert llm.calls == []

    await runner.run(agent, "hello", project_name="todo-app")
    assert llm.calls[0].messages[0].content == "You work on todo-app."


def test_unescaped_dollar_is_reported_with_a_hint(tmp_path: Path) -> None:
    (tmp_path / "price.md").write_text("Costs $5.")

    with pytest.raises(PromptVariableError, match=r"\$\$"):
        PromptLibrary(tmp_path).render("price", {})
