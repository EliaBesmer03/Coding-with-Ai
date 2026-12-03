"""Unit tests for the Habit domain entity."""

from datetime import date

from habit_tracker.model import Habit


# @trace -> D-26, D-31, D-32, REQ-5, UC-1, class:Habit
def test_current_streak_applies_weekly_joker_rule():
    # Case: covered first miss in the week (REQ-5#5)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 4)) == 3

    # Case: second miss in the same week breaks the streak (REQ-5#6)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 5)) == 0

    # Case: two misses break the streak (REQ-5#7)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1)])
    assert habit.current_streak(date(2024, 1, 4)) == 0

    # Case: completed again after a covered miss (REQ-5#8)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 3)])
    assert habit.current_streak(date(2024, 1, 3)) == 3

    # Case: cross-week Monday miss is covered (REQ-5#9)
    habit = Habit(1, "Read", date(2024, 1, 7), [date(2024, 1, 7)])
    assert habit.current_streak(date(2024, 1, 9)) == 2

    # Case: Monday miss outside an active streak does not consume the joker (REQ-5#10)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 4)) == 2

    # Case: two-week joker usage (REQ-5#11)
    habit = Habit(1, "Read", date(2024, 1, 5), [date(2024, 1, 5), date(2024, 1, 8)])
    assert habit.current_streak(date(2024, 1, 10)) == 2

    # Case: single completion (REQ-5#12)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 2)) == 1

    # Case: no streak can start (REQ-5#13)
    habit = Habit(1, "Read", date(2024, 1, 1), [])
    assert habit.current_streak(date(2024, 1, 3)) == 0

    # Case: 23:59/00:01 boundary (REQ-5#14)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 3)) == 2
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    assert habit.current_streak(date(2024, 1, 4)) == 3


# @trace -> D-31, D-32, REQ-5, UC-1, class:Habit
def test_current_streak_counts_consecutive_completed_days():
    # completed today and the two previous days
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 8), date(2024, 1, 9), date(2024, 1, 10)])
    assert habit.current_streak(date(2024, 1, 10)) == 3

    # completed yesterday and the two days before, not today
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 7), date(2024, 1, 8), date(2024, 1, 9)])
    assert habit.current_streak(date(2024, 1, 10)) == 3

    # completed only today
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 10)])
    assert habit.current_streak(date(2024, 1, 10)) == 1

    # never completed
    habit = Habit(1, "Read", date(2024, 1, 1), [])
    assert habit.current_streak(date(2024, 1, 10)) == 0


# @trace -> D-26, D-31, D-32, REQ-6, UC-1, class:Habit
def test_longest_streak_applies_joker_and_today_rollover():
    # Case 1: three consecutive completions
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)])
    longest = habit.longest_streak(date(2024, 1, 4))
    current = habit.current_streak(date(2024, 1, 4))
    assert longest == 3
    assert longest >= current

    # Case 2: never completed
    habit = Habit(1, "Read", date(2024, 1, 1), [])
    longest = habit.longest_streak(date(2024, 1, 4))
    current = habit.current_streak(date(2024, 1, 4))
    assert longest == 0
    assert longest >= current

    # Case 3: single completion, evaluated before the next day has ended
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1)])
    longest = habit.longest_streak(date(2024, 1, 2))
    current = habit.current_streak(date(2024, 1, 2))
    assert longest == 1
    assert longest >= current

    # Case 5: retroactive joker coverage (2024-01-02 covered)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 3)])
    longest = habit.longest_streak(date(2024, 1, 4))
    current = habit.current_streak(date(2024, 1, 4))
    assert longest == 3
    assert longest >= current

    # Case 6: second miss in the same week breaks the streak
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 3), date(2024, 1, 5)])
    longest = habit.longest_streak(date(2024, 1, 5))
    current = habit.current_streak(date(2024, 1, 5))
    assert longest == 3
    assert longest >= current

    # Case 7: today in progress is not evaluated as a missed day
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    longest = habit.longest_streak(date(2024, 1, 5))
    current = habit.current_streak(date(2024, 1, 5))
    assert longest == 3
    assert current == 0
    assert longest >= current

    # Case 8: two consecutive joker weeks
    habit = Habit(1, "Read", date(2024, 1, 6), [date(2024, 1, 6), date(2024, 1, 9)])
    longest = habit.longest_streak(date(2024, 1, 9))
    current = habit.current_streak(date(2024, 1, 9))
    assert longest == 4
    assert longest >= current

    # Case 9: single completion, evaluated before the trailing day has ended
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 2)])
    longest = habit.longest_streak(date(2024, 1, 3))
    current = habit.current_streak(date(2024, 1, 3))
    assert longest == 1
    assert longest >= current

    # Case 10: longest streak changes after today has ended
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 2)])
    longest_jan3 = habit.longest_streak(date(2024, 1, 3))
    current_jan3 = habit.current_streak(date(2024, 1, 3))
    assert longest_jan3 == 2
    assert longest_jan3 >= current_jan3
    longest_jan4 = habit.longest_streak(date(2024, 1, 4))
    current_jan4 = habit.current_streak(date(2024, 1, 4))
    assert longest_jan4 == 3
    assert longest_jan4 >= current_jan4

    # Case 11: pre-joker history gains coverage without storing the joker day
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 1), date(2024, 1, 3)])
    longest = habit.longest_streak(date(2024, 1, 4))
    current = habit.current_streak(date(2024, 1, 4))
    assert longest == 3
    assert longest >= current
    assert date(2024, 1, 2) not in habit.completions
    assert habit.completions == [date(2024, 1, 1), date(2024, 1, 3)]

    # Case 12: joker cannot start a streak from nothing
    habit = Habit(1, "Read", date(2024, 1, 1), [])
    longest = habit.longest_streak(date(2024, 1, 3))
    current = habit.current_streak(date(2024, 1, 3))
    assert longest == 0
    assert longest >= current


# @trace -> D-13, D-16, REQ-2, UC-2, class:Habit
def test_normalized_name_trims_and_casefolds():
    habit = Habit(1, "  Read 20 Minutes  ", date(2024, 1, 1), [])
    assert habit.normalized_name() == "read 20 minutes"


# @trace -> D-19, D-7, REQ-3, UC-3, class:Habit
def test_tick_is_idempotent_per_day():
    today = date(2024, 1, 10)
    habit = Habit(1, "Read", date(2024, 1, 1), [])
    habit.tick(today)
    habit.tick(today)
    assert habit.is_done_on(today) is True
    assert habit.completions == [date(2024, 1, 10)]


# @trace -> D-7, REQ-8, UC-4, class:Habit
def test_undo_removes_completion_for_day():
    today = date(2024, 1, 10)
    habit = Habit(1, "Read", date(2024, 1, 1), [date(2024, 1, 10)])
    habit.undo(today)
    assert habit.is_done_on(today) is False
    assert habit.completions == []
