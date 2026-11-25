from pathlib import Path

from aise.core import ScriptedLLM
from aise.phases.design import DesignAgent, Finding, load_model
from aise.phases.design.agent import BehaviourOutput, CriticReview
from aise.phases.design.model import Step

from .conftest import context, says, stage_outputs, todo_model


def prompts(llm: ScriptedLLM) -> list[str]:
    """Which agent answered each call, from the role its system prompt names."""
    roles = {
        "use case designer": "use case",
        "domain designer": "domain",
        "behaviour designer": "behaviour",
        "software architect": "architect",
        "design critic": "critic",
    }
    found = []
    for call in llm.calls:
        role = (call.messages[0].content or "").removeprefix("You are the ").split(" of aise")[0]
        found.append(roles[role])
    return found


def broken_behaviour() -> BehaviourOutput:
    output = stage_outputs(todo_model())[2]
    assert isinstance(output, BehaviourOutput)
    broken = output.model_copy(deep=True)
    broken.sequences[1].steps.append(
        Step(source="TaskService", target="Task", message="archive(reason)")
    )
    return broken


async def test_clean_design_is_reviewed_once_and_not_regenerated(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(o) for o in [*stage_outputs(todo_model()), CriticReview()]])

    outcome = await DesignAgent().draft(context(tmp_path, llm))

    assert prompts(llm) == ["use case", "domain", "behaviour", "architect", "critic"]
    assert "remaining" not in outcome.summary
    critic_task = llm.calls[4].messages[-1].content or ""
    assert "Design to review" in critic_task and "TaskRepository" in critic_task


async def test_unknown_operation_regenerates_behaviour_and_architecture_only(
    tmp_path: Path,
) -> None:
    use_cases, domain, behaviour, architecture = stage_outputs(todo_model())
    llm = ScriptedLLM(
        [
            says(o)
            for o in [
                use_cases,
                domain,
                broken_behaviour(),
                architecture,
                CriticReview(),
                behaviour,
                architecture,
            ]
        ]
    )
    ctx = context(tmp_path, llm)

    outcome = await DesignAgent().draft(ctx)

    assert prompts(llm) == [
        "use case", "domain", "behaviour", "architect", "critic", "behaviour", "architect",
    ]  # fmt: skip
    fix_task = llm.calls[5].messages[-1].content or ""
    assert "unknown-operation" in fix_task and "archive(reason)" in fix_task
    saved = load_model(ctx.workspace)
    assert saved is not None
    assert saved.sequences == todo_model().sequences
    assert "remaining" not in outcome.summary


async def test_findings_that_survive_the_regeneration_are_listed(tmp_path: Path) -> None:
    use_cases, domain, _, architecture = stage_outputs(todo_model())
    llm = ScriptedLLM(
        [
            says(o)
            for o in [
                use_cases,
                domain,
                broken_behaviour(),
                architecture,
                CriticReview(),
                broken_behaviour(),
                architecture,
                broken_behaviour(),  # the second, targeted repair fails too
                architecture,
            ]
        ]
    )

    outcome = await DesignAgent().draft(context(tmp_path, llm))

    assert outcome.commit is not None  # saved anyway; the developer decides
    assert "1 issue remaining after review" in outcome.summary
    assert "- unknown-operation (sequence:complete-task): " in outcome.summary


async def test_critic_findings_regenerate_from_their_stage(tmp_path: Path) -> None:
    outputs = stage_outputs(todo_model())
    critique = CriticReview(
        findings=[
            Finding(
                rule="critic",
                element="class:TaskRepository",
                message="Repository duplicates the service",
                stage="domain",
            ),
            Finding(rule="critic", message="Consider undo", stage=None),
        ]
    )
    llm = ScriptedLLM([says(o) for o in [*outputs, critique, *outputs[1:]]])

    outcome = await DesignAgent().draft(context(tmp_path, llm))

    assert prompts(llm)[5:] == ["domain", "behaviour", "architect"]
    domain_fix = llm.calls[5].messages[-1].content or ""
    assert "Repository duplicates the service" in domain_fix
    assert "Consider undo" not in domain_fix
    behaviour_fix = llm.calls[6].messages[-1].content or ""
    assert "consistent with the earlier stages" in behaviour_fix
    assert "remaining" not in outcome.summary


async def test_findings_no_stage_can_fix_are_reported_without_regeneration(
    tmp_path: Path,
) -> None:
    critique = CriticReview(findings=[Finding(rule="critic", message="Consider undo")])
    llm = ScriptedLLM([says(o) for o in [*stage_outputs(todo_model()), critique]])

    outcome = await DesignAgent().draft(context(tmp_path, llm))

    assert len(llm.calls) == 5
    assert "- critic: Consider undo" in outcome.summary


async def test_errors_that_survive_the_first_repair_get_a_second_targeted_one(
    tmp_path: Path,
) -> None:
    """Found in the habit-tracker walkthrough: a component cycle and an unknown operation
    survived the one repair round; the design went to review with a note in the chat, and the
    developer had to ask for the fix. Remaining errors now get one more, targeted round."""
    use_cases, domain, behaviour, architecture = stage_outputs(todo_model())
    llm = ScriptedLLM(
        [
            says(o)
            for o in [
                use_cases,
                domain,
                broken_behaviour(),
                architecture,
                CriticReview(),
                broken_behaviour(),
                architecture,
                behaviour,
                architecture,
            ]
        ]
    )
    ctx = context(tmp_path, llm)

    outcome = await DesignAgent().draft(ctx)

    assert prompts(llm)[-4:] == ["behaviour", "architect", "behaviour", "architect"]
    second = llm.calls[7].messages[-1].content or ""
    assert "unknown-operation" in second and "still" in second
    assert "remaining" not in outcome.summary


async def test_a_design_with_errors_cannot_be_approved(tmp_path: Path) -> None:
    import pytest

    from aise.workflow import GateError

    use_cases, domain, _, architecture = stage_outputs(todo_model())
    llm = ScriptedLLM(
        [
            says(o)
            for o in [
                use_cases, domain, broken_behaviour(), architecture, CriticReview(),
                broken_behaviour(), architecture, broken_behaviour(), architecture,
            ]
        ]
    )  # fmt: skip
    ctx = context(tmp_path, llm)
    agent = DesignAgent()
    await agent.draft(ctx)

    with pytest.raises(GateError, match="unknown-operation"):
        agent.validate_approval(ctx)
