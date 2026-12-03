"""GameController: gameplay, one-time score recording and SQLite persistence."""

from __future__ import annotations

import uuid

from tictactoe.domain.enums import GameResult
from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.repository import GameRepository


# @trace -> class:GameController, UC-1, REQ-1, REQ-2, REQ-5, CON-1
# @trace -> class:GameController, UC-2, REQ-3, REQ-4, REQ-5
# @trace -> class:GameController, UC-3, REQ-6, REQ-7, REQ-8
# @trace -> class:GameController, UC-4, REQ-2, REQ-9, REQ-10
# @trace -> class:GameController, UC-5, REQ-10, REQ-13
# @trace -> class:GameController, UC-6, REQ-11, REQ-12, CON-4
# @trace -> class:GameController, UC-7, REQ-13, CON-4
class GameController:
    """Coordinates gameplay, score recording and repository persistence."""

    # @trace -> REQ-1, REQ-10, REQ-11, REQ-12, REQ-13, REQ-2, REQ-5, UC-1, UC-5, UC-6, UC-7
    def __init__(
        self,
        game: Game,
        score: ScoreBoard,
        repository: GameRepository,
        cookie_value: str | None,
    ) -> None:
        self.game: Game = game
        self.score: ScoreBoard = score
        self.repository: GameRepository = repository
        self.__cookie_value: str | None = cookie_value
        self.identifier: str = self.resolve_identifier(cookie_value)

    # @trace -> class:GameController, UC-1, REQ-1, REQ-2, REQ-5, CON-1, CON-4
    # @trace -> class:GameController, UC-5, REQ-10, REQ-13
    # @trace -> class:GameController, UC-6, REQ-11, REQ-12
    # @trace -> class:GameController, UC-7, REQ-13
    # @trace -> REQ-9, UC-4
    # @trace -> REQ-3, REQ-4, REQ-6, REQ-7, REQ-8, UC-2, UC-3
    def start(self) -> None:
        """Resolve the identifier, load the score and restore or reset the board."""
        self.identifier = self.resolve_identifier(self.__cookie_value)
        self.score = self.repository.load_score(self.identifier)
        stored: Game | None = self.repository.load_game(self.identifier)
        if stored is not None and not stored.is_over():
            self.game = stored
            return
        self.game.reset()
        self.repository.save_game(self.game, self.identifier)

    # @trace -> class:GameController, UC-2, REQ-3, REQ-4, REQ-5, REQ-8
    # @trace -> class:GameController, UC-3, REQ-6, REQ-7, REQ-8, REQ-10
    # @trace -> class:GameController, UC-1, UC-5, REQ-1, REQ-11, CON-4
    # @trace -> REQ-2, REQ-9, UC-4
    # @trace -> REQ-12, REQ-13, UC-6, UC-7
    def select_cell(self, row: int, col: int) -> bool:
        """Place the current mark in an empty cell and persist the resulting state."""
        self.score = self.repository.load_score(self.identifier)
        stored: Game | None = self.repository.load_game(self.identifier)
        if stored is None:
            self.game.reset()
        else:
            self.game = stored

        if self.game.is_over():
            return False

        if not self.game.place_mark(row, col):
            return False

        if self.game.is_over():
            result: GameResult = self.game.result
            message: str = self.result_message(result)
            self.score.record_result(result)
            self.repository.save_score(self.score, self.identifier)
            self.repository.save_game(self.game, self.identifier)
            return message != ""

        self.repository.save_game(self.game, self.identifier)
        return True

    # @trace -> class:GameController, UC-4, REQ-2, REQ-9, REQ-10
    # @trace -> class:GameController, UC-6, REQ-11, REQ-12, CON-4
    # @trace -> REQ-1, REQ-13, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, UC-1, UC-2, UC-3, UC-7
    def new_game(self) -> None:
        """Clear the board and begin a new game with X to move."""
        self.game.reset()
        self.repository.save_game(self.game, self.identifier)

    # @trace -> class:GameController, UC-3, REQ-5, REQ-6, REQ-7, REQ-8
    def result_message(self, result: GameResult) -> str:
        """Return the display text for a declared game result."""
        if result is GameResult.X_WINS:
            return "X wins!"
        if result is GameResult.O_WINS:
            return "O wins!"
        if result is GameResult.DRAW:
            return "It is a draw!"
        return ""

    # @trace -> class:GameController, UC-1, REQ-1, REQ-2, REQ-5, CON-1
    # @trace -> class:GameController, UC-5, REQ-10, REQ-11, REQ-13
    # @trace -> class:GameController, UC-6, REQ-11, REQ-12, CON-4
    # @trace -> class:GameController, UC-7, REQ-13, CON-4
    def resolve_identifier(self, cookie_value: str | None) -> str:
        """Return the browser identifier from the cookie, generating one when absent."""
        if cookie_value:
            return cookie_value
        return uuid.uuid4().hex
