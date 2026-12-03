'''Unit tests for HabitService creation, tick and undo rules.'''

from datetime import date

import pytest

from habit_tracker.model import Habit
from habit_tracker.service import HabitService


class FixedClock:
    def __init__(self, today):
        self.today_value = today

    def today(self):
        return self.today_value


class InMemoryHabitRepository:
    def __init__(self):
        self.habits = []
        self.next_id = 1

    def add(self, habit):
        stored = Habit(
            self.next_id,
            habit.name,
            habit.created_on,
            habit.completions,
        )
        self.next_id += 1
        self.habits.append(stored)
        return stored

    def find_by_name(self, name):
        normalized = name.strip().casefold()
        for habit in self.habits:
            if habit.normalized_name() == normalized:
                return habit
        return None

    def find_by_id(self, habit_id):
        for habit in self.habits:
            if habit.id == habit_id:
                return habit
        return None

    def update(self, habit):
        for index, existing in enumerate(self.habits):
            if existing.id == habit.id:
                self.habits[index] = Habit(
                    habit.id,
                    habit.name,
                    habit.created_on,
                    habit.completions,
                )
                return

    def list_all(self):
        return list(self.habits)

    def delete(self, habit_id):
        remaining = []
        for habit in self.habits:
            if habit.id != habit_id:
                remaining.append(habit)
        self.habits = remaining


def seed_habit(repository, name, created_on, completions):
    repository.add(Habit(0, name, created_on, list(completions)))
    return repository.find_by_name(name)


@pytest.fixture
def clock():
    return FixedClock(date(2024, 1, 10))


# @trace -> D-13, D-16, REQ-1, REQ-2, UC-2, class:HabitService, sequence:create-habit
def test_create_habit_allows_distinct_name_after_existing(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    seed_habit(repository, 'read 20 minutes', date(2024, 1, 1), [])
    seed_habit(repository, 'meditate', date(2024, 1, 2), [])
    seed_habit(repository, 'drink water', date(2024, 1, 3), [])
    service = HabitService(repository, clock)

    # Act
    summary = service.create_habit('go for a run')

    # Assert
    assert summary.name == 'go for a run'
    names = [item.name for item in service.list_habits()]
    assert len(names) == 4
    assert names.count('read 20 minutes') == 1
    assert names.count('go for a run') == 1


# @trace -> D-13, D-16, REQ-2, UC-2, class:HabitService, sequence:create-habit
def test_create_habit_rejects_duplicate_ignoring_case_and_spaces(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    seed_habit(repository, 'read 20 minutes', date(2024, 1, 1), [])
    service = HabitService(repository, clock)

    # Act and Assert
    with pytest.raises(ValueError, match='Habit name already exists'):
        service.create_habit('Read 20 Minutes')
    with pytest.raises(ValueError, match='Habit name already exists'):
        service.create_habit('  READ 20 MINUTES  ')

    summaries = service.list_habits()
    assert len(summaries) == 1
    assert summaries[0].name == 'read 20 minutes'


# @trace -> D-13, D-16, REQ-2, UC-2, class:HabitService, sequence:create-habit
def test_create_habit_rejects_empty_and_whitespace_names(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    service = HabitService(repository, clock)

    # Act and Assert
    with pytest.raises(ValueError, match='Habit name must not be empty'):
        service.create_habit('')
    with pytest.raises(ValueError, match='Habit name must not be empty'):
        service.create_habit('   ')

    summaries = service.list_habits()
    assert len(summaries) == 0


# @trace -> D-13, D-16, D-30, REQ-1, REQ-2, UC-2, class:HabitSummary
def test_create_habit_trims_and_returns_zero_streak_summary(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    service = HabitService(repository, clock)

    # Act
    summary = service.create_habit('  read 20 minutes  ')

    # Assert
    assert summary.name == 'read 20 minutes'
    assert summary.done_today is False
    assert summary.current_streak == 0
    assert summary.longest_streak == 0
    summaries = service.list_habits()
    assert len(summaries) == 1
    assert summaries[0].name == 'read 20 minutes'


# @trace -> D-18, D-5, REQ-9, UC-3, class:HabitService, sequence:tick-habit
def test_tick_habit_rejects_non_today_dates_without_changing_completions(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    habit = seed_habit(repository, 'read 20 minutes', date(2024, 1, 1), [])
    habit_id = habit.id
    service = HabitService(repository, clock)

    # Act and Assert
    with pytest.raises(ValueError, match='Only today can be ticked'):
        service.tick_habit(habit_id, date(2024, 1, 9))
    with pytest.raises(ValueError, match='Only today can be ticked'):
        service.tick_habit(habit_id, date(2024, 1, 11))

    stored = repository.find_by_id(habit_id)
    assert stored.completions == []


# @trace -> D-18, D-19, REQ-3, UC-3, class:HabitService, sequence:tick-habit
def test_tick_habit_today_records_completion_and_summary(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    habit = seed_habit(repository, 'read 20 minutes', date(2024, 1, 1), [])
    habit_id = habit.id
    service = HabitService(repository, clock)

    # Act
    summary = service.tick_habit(habit_id, clock.today())

    # Assert
    assert summary.done_today is True
    assert summary.current_streak == 1
    stored = repository.find_by_id(habit_id)
    assert stored.completions == [date(2024, 1, 10)]


# @trace -> D-18, REQ-8, UC-4, class:HabitService, sequence:undo-tick
def test_undo_habit_rejects_past_date_without_changing_completions(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    habit = seed_habit(
        repository,
        'read 20 minutes',
        date(2024, 1, 1),
        [date(2024, 1, 9)],
    )
    habit_id = habit.id
    service = HabitService(repository, clock)

    # Act and Assert
    with pytest.raises(ValueError, match="Only today's tick can be undone"):
        service.undo_habit(habit_id, date(2024, 1, 9))

    stored = repository.find_by_id(habit_id)
    assert stored.completions == [date(2024, 1, 9)]


# @trace -> D-18, REQ-8, UC-4, class:HabitService, sequence:undo-tick
def test_undo_habit_today_recomputes_streaks(clock):
    # Arrange
    repository = InMemoryHabitRepository()
    habit = seed_habit(
        repository,
        'read 20 minutes',
        date(2024, 1, 1),
        [date(2024, 1, 8), date(2024, 1, 9), date(2024, 1, 10)],
    )
    habit_id = habit.id
    service = HabitService(repository, clock)

    # Act
    summary = service.undo_habit(habit_id, clock.today())

    # Assert
    assert summary.done_today is False
    assert summary.current_streak == 2
    assert summary.longest_streak == 2
    stored = repository.find_by_id(habit_id)
    assert stored.completions == [date(2024, 1, 8), date(2024, 1, 9)]
