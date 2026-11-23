"""Task domain entity for the todo CLI."""

from __future__ import annotations


# @trace -> class:Task, UC-1, REQ-1
class Task:
    """A task identified by its number, with a nonempty title and open/done state."""

    number: int
    title: str
    is_done: bool

    def __init__(self, number: int, title: str, is_done: bool) -> None:
        """Create a task, rejecting empty or whitespace-only titles.

        Raises:
            ValueError: if the title is empty or whitespace-only.
        """
        if not title or not title.strip():
            raise ValueError("title must not be empty")
        self.number = number
        self.title = title
        self.is_done = is_done

    # @trace -> REQ-3, UC-3
    def mark_done(self) -> None:
        """Mark this task as done."""
        self.is_done = True
