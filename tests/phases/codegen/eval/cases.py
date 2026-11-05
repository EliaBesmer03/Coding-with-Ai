"""Stored, approved P2 inputs for the P4 live evaluation."""

import os
from dataclasses import dataclass
from pathlib import Path

from aise.phases.design.model import DesignModel, parse_model
from aise.store.requirements import RequirementsDoc

from ...design.eval.cases import CASES as DESIGN_CASES
from ...design.eval.cases import Case

DESIGNS = Path(__file__).parents[2] / "refinement" / "eval" / "designs"


@dataclass(frozen=True)
class EvalCase:
    """One approved requirement set and its immutable, stored design fixture."""

    source: Case
    design_fixture: Path

    @property
    def name(self) -> str:
        return self.source.name

    @property
    def description(self) -> str:
        return self.source.description

    @property
    def requirements(self) -> RequirementsDoc:
        return self.source.requirements

    @property
    def note(self) -> str:
        return self.source.note

    def load_design(self) -> DesignModel:
        """Load the approved fixture; never fall back to a model-generated design."""
        if not self.design_fixture.is_file():
            raise FileNotFoundError(
                f"stored P2 design is missing for {self.name}: {self.design_fixture}"
            )
        return parse_model(self.design_fixture.read_text())


CASES = [
    EvalCase(source=case, design_fixture=DESIGNS / f"{case.name}.json") for case in DESIGN_CASES
]


def selected_cases() -> list[EvalCase]:
    """Apply AISE_EVAL_CASES while preserving the canonical evaluation order."""
    wanted = {
        name.strip() for name in os.environ.get("AISE_EVAL_CASES", "").split(",") if name.strip()
    }
    available = [case.name for case in CASES]
    unknown = sorted(wanted - set(available))
    if unknown:
        raise ValueError(
            f"unknown AISE_EVAL_CASES: {', '.join(unknown)}; "
            f"available cases: {', '.join(available)}"
        )
    return [case for case in CASES if not wanted or case.name in wanted]
