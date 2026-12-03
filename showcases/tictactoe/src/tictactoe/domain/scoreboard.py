"""The running score across completed games: X wins, O wins and draws."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import GameResult


# @trace -> class:ScoreBoard, UC-5, REQ-10, REQ-13
# @trace -> class:ScoreBoard, UC-6, REQ-11, REQ-12
# @trace -> class:ScoreBoard, UC-7, REQ-13
@dataclass
class ScoreBoard:
    """Totals of X wins, O wins and draws that span completed games."""

    x_wins: int = 0
    o_wins: int = 0
    draws: int = 0

    # @trace -> class:ScoreBoard, UC-5, REQ-10
    # @trace -> class:ScoreBoard, UC-6, REQ-12
    # @trace -> REQ-5, REQ-6, REQ-7, REQ-8, UC-3
    def record_result(self, result: GameResult) -> None:
        """Increase exactly one counter for the declared game result."""
        if result is GameResult.X_WINS:
            self.x_wins += 1
        elif result is GameResult.O_WINS:
            self.o_wins += 1
        elif result is GameResult.DRAW:
            self.draws += 1

    # @trace -> class:ScoreBoard, UC-6, REQ-11
    def to_dict(self) -> dict:
        """Return the counters as a plain dictionary for storage."""
        return {
            "x_wins": self.x_wins,
            "o_wins": self.o_wins,
            "draws": self.draws,
        }

    # @trace -> class:ScoreBoard, UC-6, REQ-11
    # @trace -> class:ScoreBoard, UC-7, REQ-13
    # @trace -> REQ-1, REQ-10, REQ-12, REQ-2, REQ-5, UC-1, UC-5
    @classmethod
    def from_dict(cls, data: dict) -> "ScoreBoard":
        """Build a ScoreBoard from stored data, defaulting missing counters to 0."""
        return cls(
            x_wins=int(data.get("x_wins", 0)),
            o_wins=int(data.get("o_wins", 0)),
            draws=int(data.get("draws", 0)),
        )
