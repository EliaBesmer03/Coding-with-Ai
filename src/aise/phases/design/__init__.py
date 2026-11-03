"""design (P2): approved requirements → structured design model + Mermaid views (SPEC-design.md)."""

from aise.phases.design.agent import DesignAgent
from aise.phases.design.checks import STAGES, Finding, Stage, check
from aise.phases.design.ids import assign_design_ids, highest_design_ids
from aise.phases.design.model import DesignModel, DesignModelError, load_model, model_text
from aise.phases.design.render import element_index, render

__all__ = [
    "STAGES",
    "DesignAgent",
    "DesignModel",
    "DesignModelError",
    "Finding",
    "Stage",
    "assign_design_ids",
    "check",
    "element_index",
    "highest_design_ids",
    "load_model",
    "model_text",
    "render",
]
