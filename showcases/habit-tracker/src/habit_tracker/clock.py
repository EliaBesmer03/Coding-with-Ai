"""Application clock for the habit tracker.

# @trace -> class:AppClock, UC-1, UC-2, UC-3, UC-4, UC-6, REQ-3, REQ-4, REQ-5, REQ-8, REQ-9
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENVIRONMENT_VARIABLE_NAME = "HABITS_TIMEZONE"
DEFAULT_TIME_ZONE_NAME = "Europe/Zurich"


# @trace -> class:AppClock, UC-1, UC-2, UC-3, UC-4, UC-6, REQ-3, REQ-4, REQ-5, REQ-8, REQ-9
class AppClock:
    """Single source of the app time zone and of today's app-local date."""

    # @trace -> class:AppClock, UC-1, UC-2, UC-3, UC-4, UC-6, REQ-3, REQ-4, REQ-5, REQ-8, REQ-9
    def __init__(self, time_zone_name: str, time_zone: ZoneInfo) -> None:
        self.__time_zone_name: str = time_zone_name
        self.__time_zone: ZoneInfo = time_zone

    # @trace -> class:AppClock, UC-6, REQ-4, REQ-9
    @classmethod
    def from_environment(cls, environ: dict[str, str]) -> AppClock:
        """Read HABITS_TIMEZONE once and validate it, defaulting to Europe/Zurich."""
        time_zone_name = environ.get(ENVIRONMENT_VARIABLE_NAME, DEFAULT_TIME_ZONE_NAME)
        try:
            time_zone = ZoneInfo(time_zone_name)
        except (ZoneInfoNotFoundError, ValueError, KeyError, OSError):
            raise ValueError(
                f"Invalid {ENVIRONMENT_VARIABLE_NAME} value: {time_zone_name!r}"
            ) from None
        return cls(time_zone_name, time_zone)

    # @trace -> class:AppClock, UC-1, UC-2, UC-3, UC-4, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-11
    def today(self) -> date:
        """Return the current calendar date in the app time zone."""
        return self.now().date()

    # @trace -> class:AppClock, UC-3, UC-4, REQ-4, REQ-9
    def now(self) -> datetime:
        """Return the current time in the app time zone."""
        return datetime.now(self.__time_zone)
