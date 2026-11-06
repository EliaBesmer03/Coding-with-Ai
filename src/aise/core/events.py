"""Event sinks (JSONL log, fan-out) and secret redaction for agent events."""

import os
from pathlib import Path

from aise.core.types import AgentEvent, EventSink

SECRET_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
MIN_SECRET_LENGTH = 8


class JsonlEventSink:
    """Appends each event as one JSON line, so a run can be replayed or analysed later."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path

    def __call__(self, event: AgentEvent) -> None:
        with self._path.open("a", encoding="utf-8") as log:
            log.write(event.model_dump_json() + "\n")


def fan_out(*sinks: EventSink) -> EventSink:
    def emit(event: AgentEvent) -> None:
        for sink in sinks:
            sink(event)

    return emit


def redact_secrets(event: AgentEvent) -> AgentEvent:
    """Replace values of secret-looking environment variables anywhere in the event."""
    raw = event.model_dump_json()
    redacted = redact_secret_values(raw)
    return event if redacted == raw else AgentEvent.model_validate_json(redacted)


def redact_secret_values(value: str) -> str:
    """Remove configured secret values from arbitrary text before it leaves a trust boundary."""
    redacted = value
    for secret in _secrets_in_environment():
        redacted = redacted.replace(secret, "***")
    return redacted


def _secrets_in_environment() -> list[str]:
    return [
        value
        for name, value in os.environ.items()
        if name.upper().endswith(SECRET_ENV_SUFFIXES) and len(value) >= MIN_SECRET_LENGTH
    ]
