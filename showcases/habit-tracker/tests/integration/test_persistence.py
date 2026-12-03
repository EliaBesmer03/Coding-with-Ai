from datetime import date

from habit_tracker.model import Habit
from habit_tracker.repository import HabitRepository
from habit_tracker.service import HabitService


class FixedClock:
    def __init__(self, today_value: date) -> None:
        self.today_value = today_value

    def today(self) -> date:
        return self.today_value


# @trace -> D-10, D-24, D-27, REQ-7, UC-2, class:HabitRepository
def test_add_stores_new_habit_with_own_id_and_leaves_input_unchanged(tmp_path):
    # Arrange
    repository = HabitRepository(str(tmp_path / 'habits.db'))
    habit = Habit(0, 'Read', date(2024, 1, 1), [])

    # Act
    repository.add(habit)
    stored = repository.find_by_name('Read')

    # Assert
    assert stored is not None
    assert stored.name == 'Read'
    assert stored.id > 0
    assert habit.id == 0
    assert habit.name == 'Read'


# @trace -> D-22, D-24, REQ-10, UC-5, class:HabitRepository
def test_delete_removes_habit_and_completions_after_reload(tmp_path):
    # Arrange
    path = str(tmp_path / 'habits.db')
    repository = HabitRepository(path)
    read_habit = Habit(
        0,
        'Read',
        date(2024, 1, 1),
        [date(2024, 1, 1), date(2024, 1, 2)],
    )
    run_habit = Habit(0, 'Run', date(2024, 1, 1), [])
    repository.add(read_habit)
    repository.add(run_habit)
    stored_read = repository.find_by_name('Read')
    assert stored_read is not None

    # Act
    repository.delete(stored_read.id)
    reloaded_repository = HabitRepository(path)
    loaded = reloaded_repository.load()

    # Assert
    assert [habit.name for habit in loaded] == ['Run']
    assert loaded[0].completions == []
    assert reloaded_repository.find_by_name('Read') is None


# @trace -> D-28, D-8, REQ-7, UC-1, class:Habit, class:HabitRepository
def test_load_rehydrates_habits_with_completions_and_creation_date(tmp_path):
    # Arrange
    path = str(tmp_path / 'habits.db')
    first_repository = HabitRepository(path)
    habit = Habit(
        0,
        'Read',
        date(2024, 1, 1),
        [date(2024, 1, 1), date(2024, 1, 3)],
    )
    first_repository.add(habit)
    second_repository = HabitRepository(path)

    # Act
    loaded = second_repository.load()

    # Assert
    assert len(loaded) == 1
    rehydrated = loaded[0]
    assert rehydrated.name == 'Read'
    assert rehydrated.created_on == date(2024, 1, 1)
    assert rehydrated.completions == [date(2024, 1, 1), date(2024, 1, 3)]


# @trace -> D-22, D-26, REQ-10, UC-2, UC-5, class:HabitService
def test_recreate_deleted_name_starts_with_zero_streaks(tmp_path):
    # Arrange
    clock = FixedClock(date(2024, 1, 10))
    repository = HabitRepository(str(tmp_path / 'habits.db'))
    habit = Habit(
        0,
        'read 20 minutes',
        date(2024, 1, 1),
        [date(2024, 1, 8), date(2024, 1, 9), date(2024, 1, 10)],
    )
    repository.add(habit)
    service = HabitService(repository, clock)
    stored = repository.find_by_name('read 20 minutes')
    assert stored is not None

    # Act
    service.delete_habit(stored.id)
    summary = service.create_habit('read 20 minutes')

    # Assert
    assert summary.name == 'read 20 minutes'
    assert summary.current_streak == 0
    assert summary.longest_streak == 0
