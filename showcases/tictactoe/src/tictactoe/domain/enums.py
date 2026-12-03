"""Enumerations shared by the board, the game, the score and the controller."""

from __future__ import annotations

from enum import Enum


# @trace -> class:PlayerMark, UC-1, REQ-2, REQ-5
# @trace -> class:PlayerMark, UC-2, REQ-3, REQ-4, REQ-5
# @trace -> class:PlayerMark, UC-3, REQ-6
class PlayerMark(str, Enum):
    """The two marks placed on the board; X starts every fresh game."""

    X = "X"
    O = "O"


# @trace -> class:GameResult, UC-3, REQ-6, REQ-7, REQ-8
# @trace -> class:GameResult, UC-5, REQ-10
class GameResult(str, Enum):
    """The declared outcome of a finished game: X wins, O wins or a draw."""

    X_WINS = "x_wins"
    O_WINS = "o_wins"
    DRAW = "draw"
