"""Stored, approved P2/P4 inputs for the P5 live evaluation."""

import os
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from aise.phases.codegen import CodePlan
from aise.phases.codegen.render import CodePlanContractError
from aise.phases.design.model import DesignModel, parse_model
from aise.store.requirements import RequirementsDoc

from ...codegen.eval.cases import CASES as CODEGEN_CASES
from ...design.eval.cases import Case

DESIGNS = Path(__file__).parents[2] / "refinement" / "eval" / "designs"
SOURCES = Path(__file__).parent / "sources"


@dataclass(frozen=True)
class EvalCase:
    """One approved requirements set plus immutable P2 design and P4 source fixtures."""

    source: Case
    design_fixture: Path
    source_fixture: Path

    @property
    def name(self) -> str:
        return self.source.name

    @property
    def description(self) -> str:
        return self.source.description

    @property
    def requirements(self) -> RequirementsDoc:
        return self.source.requirements

    def load_design(self) -> DesignModel:
        if not self.design_fixture.is_file():
            raise FileNotFoundError(
                f"stored P2 design is missing for {self.name}: {self.design_fixture}"
            )
        return parse_model(self.design_fixture.read_text())

    def load_code(self) -> tuple[CodePlan, dict[str, str]]:
        """Load only the committed P4 fixture; never run P1-P4 to fill a gap."""
        if not self.source_fixture.is_dir():
            raise FileNotFoundError(
                f"stored P4 source fixture is missing for {self.name}: {self.source_fixture}"
            )
        plan_file = self.source_fixture / "code-plan.json"
        if not plan_file.is_file():
            raise FileNotFoundError(f"stored P4 code plan is missing: {plan_file}")
        plan = load_plan_from_text(plan_file.read_text())
        files: dict[str, str] = {}
        for path in sorted(self.source_fixture.rglob("*")):
            if not path.is_file() or ".git" in path.parts:
                continue
            relative = path.relative_to(self.source_fixture).as_posix()
            if relative.startswith(("src/", "design/")) or relative in {
                "requirements.md",
                "pyproject.toml",
            }:
                files[relative] = path.read_text()
        return plan, files


def load_plan_from_text(text: str) -> CodePlan:
    try:
        return CodePlan.model_validate_json(text)
    except (ValidationError, ValueError) as exc:
        raise CodePlanContractError(f"stored P4 code plan is invalid: {exc}") from exc


CASES = [
    EvalCase(
        source=case.source,
        design_fixture=DESIGNS / f"{case.name}.json",
        source_fixture=SOURCES / case.name,
    )
    for case in CODEGEN_CASES
]


def selected_cases() -> list[EvalCase]:
    """Apply AISE_EVAL_CASES without changing the canonical showcase order."""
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
