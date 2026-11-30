"""Live-evaluation regressions: planner paths, untraceable refs and name-mangled private access."""

import hashlib
import json
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.core import Completion, Message, ScriptedLLM
from aise.phases.testing import TestAgent
from aise.phases.testing.agent import TestEdit, _forbidden_private_api_text

from .test_agent_draft import (
    clean_reviews,
    context,
    generated_files,
    planning_output,
    prompt,
    reviewed_candidate,
    says,
)

PROMPTS = Path(__file__).parents[3] / "src/aise/prompts/testing"


def raw(payload: object) -> Completion:
    return Completion(
        message=Message(role="assistant", content=json.dumps(payload)),
        model="scripted",
    )


@pytest.mark.asyncio
async def test_planner_src_target_file_is_repaired_inside_the_structured_call(
    tmp_path: Path,
) -> None:
    """group-chat 2026-11-09: a src/ target_file crashed the planner outside the repair loop."""
    invalid = planning_output().model_dump(mode="json")
    invalid["scenarios"][0]["target_file"] = "src/todo/service.py"
    llm = ScriptedLLM(
        [raw(invalid), says(planning_output()), *(says(item) for item in generated_files())]
    )

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert draft.ready
    first = prompt(llm, 0)
    assert "pytest file under tests/" in first
    repair = llm.calls[1].messages[-1].content or ""
    assert "path must stay under tests/" in repair
    assert llm.calls[1].role.value == "reasoning"
    assert len(llm.calls) == 2 + len(generated_files())


@pytest.mark.asyncio
async def test_planner_automation_contract_errors_are_repaired_inside_the_structured_call(
    tmp_path: Path,
) -> None:
    invalid = planning_output().model_dump(mode="json")
    invalid["scenarios"][0]["test_name"] = None
    llm = ScriptedLLM(
        [raw(invalid), says(planning_output()), *(says(item) for item in generated_files())]
    )

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert draft.ready
    assert "automated scenarios require test_name" in (llm.calls[1].messages[-1].content or "")


@pytest.mark.asyncio
async def test_untraceable_actor_reference_gets_the_one_plan_correction(tmp_path: Path) -> None:
    """library-web 2026-11-07: actor:Librarian was a required test trace no tag could satisfy."""
    with_actor = planning_output()
    with_actor.scenarios[2].design_refs = [*with_actor.scenarios[2].design_refs, "actor:User"]
    llm = ScriptedLLM(
        [says(with_actor), says(planning_output()), *(says(item) for item in generated_files())]
    )

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert draft.ready
    inventory = prompt(llm, 0).split("Approved test inventory:\n", 1)[1].split("\n\n", 1)[0]
    assert "actor:User" not in inventory
    assert "class:TaskService" in inventory
    correction = prompt(llm, 1)
    assert "untraceable-reference" in correction
    assert "actor:User" in correction
    assert len(llm.calls) == 2 + len(generated_files())


@pytest.mark.asyncio
async def test_untraceable_reference_left_after_correction_stops_before_writers(
    tmp_path: Path,
) -> None:
    with_actor = planning_output()
    with_actor.scenarios[2].design_refs = [*with_actor.scenarios[2].design_refs, "actor:User"]
    llm = ScriptedLLM([says(with_actor), says(with_actor)])

    draft = await TestAgent()._generate(context(tmp_path, llm))

    assert not draft.ready
    assert [item.rule for item in draft.findings] == ["untraceable-reference"]
    assert draft.findings[0].trace_ref == "actor:User"
    assert len(llm.calls) == 2


def test_forbidden_private_api_text_names_name_mangled_attributes() -> None:
    code = PythonAdapter().code_model(
        {
            "src/chat/models.py": (
                "class Group:\n"
                "    __member_ids: set[str]\n\n"
                "    def __init__(self) -> None:\n"
                "        self.__member_ids = set()\n\n"
                "    def __enqueue(self) -> None:\n"
                "        return None\n\n"
                "    def require_member(self, user_id: str) -> None:\n"
                "        return None\n"
            )
        }
    )

    text = _forbidden_private_api_text(code.modules)

    assert "Group._Group__member_ids" in text
    assert "Group._Group__enqueue" in text
    assert "Group.__init__" not in text
    assert "Group.require_member" not in text


@pytest.mark.asyncio
async def test_name_mangled_private_access_is_repaired_by_the_one_editor_call(
    tmp_path: Path,
) -> None:
    """group-chat 2026-11-10: `_Group__member_ids` must be an editor-repairable finding."""
    generated = generated_files()
    generated[0] = generated[0].model_copy(
        update={
            "content": generated[0].content.replace(
                "    assert repository.get(task.id) == task\n",
                "    assert task.id in repository._TaskRepository__tasks\n",
            )
        }
    )
    repaired = generated_files()[0]
    edit = TestEdit(
        path=generated[0].path,
        expected_sha256=hashlib.sha256(generated[0].content.encode()).hexdigest(),
        content=repaired.content,
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in clean_reviews()),
            says(edit),
        ]
    )

    draft = await reviewed_candidate(TestAgent(), context(tmp_path, llm))

    assert draft.ready
    editor_prompt = prompt(llm, 7)
    assert "private-api" in editor_prompt
    assert "_TaskRepository__tasks" in editor_prompt
    assert "name-mangled" in editor_prompt
    assert len(llm.calls) == 8


def test_writer_and_editor_prompts_forbid_name_mangled_access() -> None:
    for name in ("write.md", "edit.md"):
        text = (PROMPTS / name).read_text()
        assert "name-mangled" in text
        assert "_Group__member_ids" in text
        assert "class diagram" in text


def test_planner_prompt_explains_trace_bound_references() -> None:
    text = (PROMPTS / "plan.md").read_text()

    assert "`actor:` references are not traceable" in text
    assert "becomes a required `@trace` id" in text


@pytest.mark.asyncio
async def test_post_generation_findings_name_the_spent_repair(tmp_path: Path) -> None:
    generated = generated_files()
    generated[0] = generated[0].model_copy(
        update={
            "content": (
                "# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
                "def test_add_task():\n    assert eval('1') == 1\n"  # unsafe: blocks
            )
        }
    )
    edit = TestEdit(
        path=generated[0].path,
        expected_sha256=hashlib.sha256(generated[0].content.encode()).hexdigest(),
        content=generated[0].content,
    )
    llm = ScriptedLLM(
        [
            says(planning_output()),
            *(says(item) for item in generated),
            *(says(item) for item in clean_reviews()),
            says(edit),
        ]
    )

    outcome = await TestAgent().draft(context(tmp_path, llm))

    assert outcome.questions
    assert all("one permitted test-only repair" in item for item in outcome.questions)
    assert not any("before generation" in item for item in outcome.questions)


@pytest.mark.asyncio
async def test_planner_receives_compact_code_model(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(planning_output()), *(says(item) for item in generated_files())])
    ctx = context(tmp_path, llm)

    await TestAgent()._generate(ctx)

    sent = prompt(llm, 0)
    code_section = sent.split("Approved CodeModel:\n", 1)[1].split("\n\n", 1)[0]
    assert code_section.startswith('{"modules":')
    assert "\n" not in code_section
