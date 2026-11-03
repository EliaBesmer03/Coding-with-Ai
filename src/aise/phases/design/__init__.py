"""design (P2): approved requirements → structured design model + Mermaid views (SPEC-design.md)."""

from aise.phases.design.ids import assign_design_ids, highest_design_ids
from aise.phases.design.model import DesignModel, DesignModelError, load_model, model_text
from aise.phases.design.render import render

__all__ = [
    "DesignModel",
    "DesignModelError",
    "assign_design_ids",
    "highest_design_ids",
    "load_model",
    "model_text",
    "render",
]
