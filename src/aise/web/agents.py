"""Which phase agents the UI uses. Real phase modules register here once they exist."""

from aise.web.standin import stand_in_agents
from aise.workflow import Phase, PhaseAgent


def phase_agents(stand_in: bool) -> tuple[dict[Phase, PhaseAgent], bool]:
    """(agents, using_stand_ins). Until the phase modules are built, every phase uses a
    stand-in agent regardless of `stand_in`; the UI says so with a banner."""
    return stand_in_agents(), True
