"""Domain model."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Priority(Enum):
    LOW = 1
    HIGH = 2


# @trace -> class:Task
@dataclass
class Task:
    title: str
    done: bool = False
    priority: Priority = Priority.LOW
    tags: list[str] = field(default_factory=list)

    def complete(self) -> None:  # @trace -> REQ-2
        self.done = True
