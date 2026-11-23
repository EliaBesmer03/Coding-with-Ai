"""Which phase agents the UI uses: real phase modules where they exist, stand-ins otherwise."""

from aise.phases.codegen import CodeAgent
from aise.phases.deployment import DeploymentAgent
from aise.phases.refinement import RefiningDesignAgent
from aise.phases.requirements import RequirementsAgent
from aise.phases.testing import TestAgent
from aise.web.standin import stand_in_agents
from aise.workflow import Phase, PhaseAgent

REAL_AGENTS: dict[Phase, type[PhaseAgent]] = {
    Phase.REQUIREMENTS: RequirementsAgent,
    Phase.DESIGN: RefiningDesignAgent,  # P2 draft/discuss + P3 proposals
    Phase.CODE: CodeAgent,
    Phase.TESTS: TestAgent,
    Phase.DEPLOYMENT: DeploymentAgent,
}


def phase_agents(stand_in: bool) -> tuple[dict[Phase, PhaseAgent], list[Phase]]:
    """(agents, phases that use stand-ins). `stand_in=True` keeps every phase on a stand-in
    (fast demo without models)."""
    agents = stand_in_agents()
    if not stand_in:
        for phase, agent in REAL_AGENTS.items():
            agents[phase] = agent()
    stand_ins = [p for p in Phase if stand_in or p not in REAL_AGENTS]
    return agents, stand_ins
