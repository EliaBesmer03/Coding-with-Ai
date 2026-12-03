"""Shared domain types for the habit tracker.

This module depends on nothing but the Python standard library so that both the
domain logic and the persistence boundary can use the same ``Habit`` entity and
``HabitSummary`` view value.
"""

from __future__ import annotations

from datetime import date, timedelta


# @trace -> class:Habit, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
# @trace -> class:Habit, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
# @trace -> class:Habit, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
# @trace -> class:Habit, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
class Habit:
    """A single habit with a fixed name, creation date and completion dates.

    A habit keeps its name for its whole life (no renaming), remembers the
    app-local calendar date on which it was created, and stores exactly the set
    of calendar dates on which it was completed. A day is either completed or
    not, so at most one completion exists per date. Streaks are computed on
    read from the stored dates and apply the automatic weekly joker: in each
    Monday-start calendar week at most one missed day is covered when it
    directly follows a completed or joker-covered day of the active streak; a
    covered day counts in the streak span and length, a joker never starts a
    streak, and no joker state is ever stored.
    """

    # @trace -> class:Habit, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
    def __init__(
        self,
        id: int,
        name: str,
        created_on: date,
        completions: list[date],
    ) -> None:
        """Rebuild a habit from its identifier, name, creation date and dates.

        The constructor is also used to rehydrate persisted habits, so the
        supplied completion dates are kept as they are; duplicates are removed
        and the dates are kept in ascending order.
        """
        self.__id: int = id
        self.__name: str = name
        self.__created_on: date = created_on
        self.__completions: list[date] = sorted(set(completions))

    @property
    def id(self) -> int:
        """Return the stable identity of this habit."""
        return self.__id

    @property
    def name(self) -> str:
        """Return the fixed, already trimmed name of this habit."""
        return self.__name

    @property
    def created_on(self) -> date:
        """Return the app-local calendar date on which this habit was created."""
        return self.__created_on

    @property
    def completions(self) -> list[date]:
        """Return a copy of the completion dates in ascending order."""
        return list(self.__completions)

    # @trace -> class:Habit, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
    # @trace -> class:Habit, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    # @trace -> class:Habit, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    def is_done_on(self, day: date) -> bool:
        """Return whether this habit is completed on the given calendar date."""
        if day < self.__created_on:
            return False
        return day in self.__completions

    # @trace -> class:Habit, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
    def normalized_name(self) -> str:
        """Return the name used for case-insensitive uniqueness comparison."""
        return self.__name.strip().casefold()

    # @trace -> class:Habit, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    def tick(self, day: date) -> None:
        """Record a completion for the given day, at most once per day."""
        if day < self.__created_on:
            raise ValueError(
                f"Cannot tick {day.isoformat()}: habit was created on "
                f"{self.__created_on.isoformat()}"
            )
        if day in self.__completions:
            return
        self.__completions.append(day)
        self.__completions.sort()

    # @trace -> class:Habit, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    def undo(self, day: date) -> None:
        """Remove the completion recorded for the given day, if any."""
        if day in self.__completions:
            self.__completions.remove(day)

    # @trace -> class:Habit, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
    # @trace -> class:Habit, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    # @trace -> class:Habit, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    def current_streak(self, today: date) -> int:
        """Return the joker-aware streak ending today or, if today is unticked, yesterday.

        Today only counts as the end of the streak when it is completed; while
        it is still in progress it is neither a missed nor a covered day. If the
        relevant end day is neither completed nor covered, the streak is 0.
        """
        if today in self.__counted_days():
            end_day = today
        else:
            end_day = today - timedelta(days=1)
        if end_day < self.__created_on:
            return 0
        return self.__streak_ending_on(end_day)

    # @trace -> class:Habit, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
    # @trace -> class:Habit, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    # @trace -> class:Habit, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    def longest_streak(self, today: date) -> int:
        """Return the longest joker-aware run of completed or covered days.

        Days are walked from the creation date; a missed day is covered only
        when it directly follows a completed or covered day of the active run
        and its Monday-start week has not used the joker yet in that run. The
        in-progress today neither adds a covered day nor breaks a run.
        """
        completed = self.__counted_days()
        longest = 0
        run = 0
        used_weeks: set[tuple[int, int]] = set()
        day = self.__created_on
        while day <= today:
            if day in completed:
                run += 1
            elif day == today:
                break
            else:
                week = day.isocalendar()[:2]
                if run > 0 and week not in used_weeks:
                    used_weeks.add(week)
                    run += 1
                else:
                    run = 0
                    used_weeks.clear()
            if run > longest:
                longest = run
            day += timedelta(days=1)
        return longest

    def __streak_ending_on(self, end_day: date) -> int:
        """Return the length of the active run that ends on *end_day*, else 0."""
        completed = self.__counted_days()
        run = 0
        used_weeks: set[tuple[int, int]] = set()
        day = self.__created_on
        while day <= end_day:
            if day in completed:
                run += 1
            else:
                week = day.isocalendar()[:2]
                if run > 0 and week not in used_weeks:
                    used_weeks.add(week)
                    run += 1
                else:
                    run = 0
                    used_weeks.clear()
            day += timedelta(days=1)
        return run

    def __counted_days(self) -> set[date]:
        """Return the completion dates that may count, never before creation."""
        return {day for day in self.__completions if day >= self.__created_on}


# @trace -> class:HabitSummary, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
# @trace -> class:HabitSummary, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
# @trace -> class:HabitSummary, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
# @trace -> class:HabitSummary, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
class HabitSummary:
    """Read-only view of a habit with its today status and computed streaks."""

    id: int
    name: str
    done_today: bool
    current_streak: int
    longest_streak: int

    # @trace -> class:HabitSummary, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
    # @trace -> class:HabitSummary, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
    # @trace -> class:HabitSummary, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    # @trace -> class:HabitSummary, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    def __init__(
        self,
        id: int,
        name: str,
        done_today: bool,
        current_streak: int,
        longest_streak: int,
    ) -> None:
        """Create the immutable-style summary handed to the habit list view."""
        self.id = id
        self.name = name
        self.done_today = done_today
        self.current_streak = current_streak
        self.longest_streak = longest_streak

    # @trace -> class:HabitSummary, UC-1, REQ-5, REQ-6, REQ-7, REQ-11
    # @trace -> class:HabitSummary, UC-2, REQ-1, REQ-2, REQ-7, REQ-11
    # @trace -> class:HabitSummary, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-9
    # @trace -> class:HabitSummary, UC-4, REQ-5, REQ-6, REQ-7, REQ-8
    @staticmethod
    def HabitSummary(
        id: int,
        name: str,
        done_today: bool,
        current_streak: int,
        longest_streak: int,
    ) -> "HabitSummary":
        """Build the read-only summary value from a habit and its computed streaks."""
        return HabitSummary(
            id,
            name,
            done_today,
            current_streak,
            longest_streak,
        )

    def __repr__(self) -> str:
        """Return a developer-facing representation of this summary."""
        return (
            "HabitSummary("
            f"id={self.id!r}, name={self.name!r}, done_today={self.done_today!r}, "
            f"current_streak={self.current_streak!r}, "
            f"longest_streak={self.longest_streak!r})"
        )
