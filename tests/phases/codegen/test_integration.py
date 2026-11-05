from aise.phases.codegen import CodeAgent
from aise.web.agents import phase_agents
from aise.workflow import Phase


def test_normal_web_mode_registers_real_codegen_and_keeps_later_standins() -> None:
    agents, standins = phase_agents(stand_in=False)

    assert isinstance(agents[Phase.CODE], CodeAgent)
    assert Phase.CODE not in standins
    assert Phase.TESTS in standins
    assert Phase.DEPLOYMENT in standins


def test_explicit_standin_mode_keeps_codegen_on_the_demo_agent() -> None:
    agents, standins = phase_agents(stand_in=True)

    assert not isinstance(agents[Phase.CODE], CodeAgent)
    assert Phase.CODE in standins
