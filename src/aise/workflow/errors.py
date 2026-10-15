class WorkflowError(Exception):
    """Base class for workflow errors."""


class GateError(WorkflowError):
    """The operation is not allowed in the current phase state; the message says why."""


class WorkflowBusyError(WorkflowError):
    """Another operation is still running for this workspace."""
