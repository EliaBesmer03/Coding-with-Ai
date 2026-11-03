from aise.phases.design.model import DesignModel

from ..design.conftest import AGENT, REQUIREMENTS, context, says, todo_model


def model() -> DesignModel:
    return todo_model()


__all__ = ["AGENT", "REQUIREMENTS", "context", "model", "says", "todo_model"]
