"""Habit use-case service.

# @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11
"""

from __future__ import annotations

from datetime import date

from habit_tracker.clock import AppClock
from habit_tracker.model import Habit, HabitSummary
from habit_tracker.repository import HabitRepository


# @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11
class HabitService:
    """Orchestrates the habit use cases on top of the repository and the clock."""

    # @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11
    def __init__(self, repository: HabitRepository, clock: AppClock) -> None:
        self.__repository: HabitRepository = repository
        self.__clock: AppClock = clock

    # @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def list_habits(self) -> list[HabitSummary]:
        """Return every habit with its today status and computed streaks."""
        today = self.__clock.today()
        summaries: list[HabitSummary] = []
        for habit in self.__repository.list_all():
            done_today = habit.is_done_on(today)
            current = habit.current_streak(today)
            longest = habit.longest_streak(today)
            summary = HabitSummary(
                habit.id, habit.name, done_today, current, longest
            )
            summaries.append(summary)
        return summaries

    # @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def create_habit(self, name: str) -> HabitSummary:
        """Create a habit with a trimmed, non-empty, unique name."""
        trimmed_name = name.strip()
        if trimmed_name == "":
            raise ValueError("Habit name must not be empty")
        existing = self.__repository.find_by_name(trimmed_name)
        if existing is not None:
            raise ValueError("Habit name already exists")
        today = self.__clock.today()
        habit = Habit(0, trimmed_name, today, [])
        self.__repository.add(habit)
        stored = self.__repository.find_by_name(trimmed_name)
        if stored is None:
            raise ValueError("Habit not found")
        summary = HabitSummary(stored.id, trimmed_name, False, 0, 0)
        return summary

    # @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def tick_habit(self, habit_id: int, completed_on: date) -> HabitSummary:
        """Record a completion for today only; repeated ticks are a no-op."""
        today = self.__clock.today()
        if completed_on != today:
            raise ValueError("Only today can be ticked")
        habit = self.__repository.find_by_id(habit_id)
        if habit is None:
            raise ValueError("Habit not found")
        habit.tick(completed_on)
        self.__repository.update(habit)
        done_today = habit.is_done_on(today)
        current = habit.current_streak(today)
        longest = habit.longest_streak(today)
        summary = HabitSummary(
            habit.id, habit.name, done_today, current, longest
        )
        return summary

    # @trace -> class:HabitService, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def undo_habit(self, habit_id: int, completed_on: date) -> HabitSummary:
        """Remove today's completion only; earlier completions stay untouched."""
        today = self.__clock.today()
        if completed_on != today:
            raise ValueError("Only today's tick can be undone")
        habit = self.__repository.find_by_id(habit_id)
        if habit is None:
            raise ValueError("Habit not found")
        habit.undo(completed_on)
        self.__repository.update(habit)
        done_today = habit.is_done_on(today)
        current = habit.current_streak(today)
        longest = habit.longest_streak(today)
        summary = HabitSummary(
            habit.id, habit.name, done_today, current, longest
        )
        return summary

    # @trace -> class:HabitService, UC-5, REQ-7, REQ-10
    def delete_habit(self, habit_id: int) -> None:
        """Delete a habit together with all of its completions."""
        self.__repository.delete(habit_id)
