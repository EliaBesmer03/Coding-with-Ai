from datetime import date

from habit_tracker.model import Habit
from habit_tracker.repository import HabitRepository
from habit_tracker.service import HabitService


class FixedClock:
    def __init__(self, today: date) -> None:
        self.today_value = today

    def today(self) -> date:
        return self.today_value


# @trace -> D-31, D-9, REQ-5, REQ-6, UC-1, class:HabitService, class:HabitSummary
def test_list_habits_computes_each_habit_streaks_independently(tmp_path):
    # Arrange
    repository = HabitRepository(str(tmp_path / 'habits.db'))
    repository.add(
        Habit(
            1,
            "Habit A",
            date(2024, 1, 1),
            [date(2024, 1, 1), date(2024, 1, 2)],
        )
    )
    repository.add(
        Habit(
            2,
            "Habit B",
            date(2024, 1, 1),
            [date(2024, 1, 1), date(2024, 1, 3)],
        )
    )
    clock = FixedClock(date(2024, 1, 4))
    service = HabitService(repository, clock)

    # Act
    summaries = service.list_habits()

    # Assert
    summaries_by_name = {summary.name: summary for summary in summaries}
    assert len(summaries) == 2
    assert summaries_by_name["Habit A"].current_streak == 3
    assert summaries_by_name["Habit A"].longest_streak == 3
    assert summaries_by_name["Habit B"].current_streak == 3
    assert summaries_by_name["Habit B"].longest_streak == 3
