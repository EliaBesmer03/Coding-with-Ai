from pathlib import Path

from aise.core import AgentRunner, ScriptedLLM
from aise.store import Author
from aise.web.standin import stand_in_agents
from aise.workflow import Phase, Workflow

DEVELOPER = Author(kind="developer", name="Ada", email="ada@example.org")


async def test_stand_in_artefacts_stay_valid_after_revisions(tmp_path: Path) -> None:
    workflow = Workflow.create(
        tmp_path / "demo",
        name="Demo",
        description="demo",
        agents=stand_in_agents(),
        runner=AgentRunner(ScriptedLLM([])),
        developer=DEVELOPER,
    )
    for phase in Phase:
        await workflow.start(phase)
        await workflow.revise(phase, "Tasks need a due date")
        await workflow.revise(phase, "and a priority")
        await workflow.approve(phase)

    doc = workflow.workspace.requirements()
    index = workflow.workspace.trace_index()
    assert doc.requirements[0].acceptance[-2:] == ["Tasks need a due date", "and a priority"]
    assert index.issues == []
    assert index.uncovered() == []
