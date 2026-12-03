'''Unit tests for AppClock time zone behaviour.'''

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import habit_tracker.clock as clock


class _FixedDateTime:
    '''Deterministic replacement for the datetime class used by AppClock.now.'''

    def __init__(self, instant: datetime) -> None:
        self.instant = instant

    def now(self, tzinfo=None) -> datetime:
        if tzinfo is None:
            return self.instant.replace(tzinfo=None)
        return self.instant.astimezone(tzinfo)


class _RecordingZoneInfo:
    '''Records which time zone names AppClock asks ZoneInfo to load.'''

    def __init__(self) -> None:
        self.names: list[str] = []

    def __call__(self, name: str) -> ZoneInfo:
        self.names.append(name)
        return ZoneInfo(name)


# @trace -> D-12, D-25, REQ-4, UC-6, class:AppClock
def test_from_environment_defaults_to_europe_zurich_when_unset(monkeypatch):
    # Arrange
    recorder = _RecordingZoneInfo()
    fixed_now = datetime(2024, 1, 1, 22, 59, tzinfo=ZoneInfo('UTC'))
    provider = _FixedDateTime(fixed_now)
    monkeypatch.setattr(clock, 'ZoneInfo', recorder)
    monkeypatch.setattr(clock, 'datetime', provider)

    # Act
    app_clock = clock.AppClock.from_environment({})
    actual_today = app_clock.today()

    # Assert
    assert actual_today == date(2024, 1, 1)
    assert recorder.names == ['Europe/Zurich']


# @trace -> D-12, D-25, REQ-4, UC-6, class:AppClock
def test_from_environment_rejects_empty_time_zone():
    # Arrange
    environ = {'HABITS_TIMEZONE': ''}

    # Act / Assert
    with pytest.raises(ValueError) as excinfo:
        clock.AppClock.from_environment(environ)
    message = str(excinfo.value)

    # Assert
    assert 'HABITS_TIMEZONE' in message
    assert "''" in message


# @trace -> D-12, D-25, REQ-4, UC-6, class:AppClock
def test_from_environment_rejects_invalid_iana_time_zone():
    # Arrange
    invalid_values = ('Europe/Nowhere', 'UTC+2')

    # Act / Assert
    for invalid_value in invalid_values:
        with pytest.raises(ValueError) as excinfo:
            clock.AppClock.from_environment({'HABITS_TIMEZONE': invalid_value})
        message = str(excinfo.value)
        assert invalid_value in message
        assert 'HABITS_TIMEZONE' in message


# @trace -> D-12, D-25, REQ-4, UC-3, class:AppClock
def test_today_uses_new_york_date_when_zurich_is_next_day(monkeypatch):
    # Arrange
    app_clock = clock.AppClock.from_environment({'HABITS_TIMEZONE': 'America/New_York'})
    fixed_now = datetime(2024, 1, 2, 1, 0, tzinfo=ZoneInfo('UTC'))
    provider = _FixedDateTime(fixed_now)
    monkeypatch.setattr(clock, 'datetime', provider)

    # Act
    actual_today = app_clock.today()

    # Assert
    assert actual_today == date(2024, 1, 1)


# @trace -> D-12, D-25, REQ-4, UC-3, class:AppClock
def test_today_uses_zurich_date_at_midnight_boundaries(monkeypatch):
    # Arrange
    before_midnight_clock = clock.AppClock.from_environment(
        {'HABITS_TIMEZONE': 'Europe/Zurich'}
    )
    after_midnight_clock = clock.AppClock.from_environment(
        {'HABITS_TIMEZONE': 'Europe/Zurich'}
    )
    before_provider = _FixedDateTime(
        datetime(2024, 1, 1, 22, 59, tzinfo=ZoneInfo('UTC'))
    )
    after_provider = _FixedDateTime(
        datetime(2024, 1, 1, 23, 1, tzinfo=ZoneInfo('UTC'))
    )

    # Act
    monkeypatch.setattr(clock, 'datetime', before_provider)
    before_date = before_midnight_clock.today()
    monkeypatch.setattr(clock, 'datetime', after_provider)
    after_date = after_midnight_clock.today()

    # Assert
    assert before_date == date(2024, 1, 1)
    assert after_date == date(2024, 1, 2)
