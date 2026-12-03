"""GameRepository: the score and the stored game in SQLite."""

from __future__ import annotations

import json

from tictactoe.domain.enums import GameResult, PlayerMark
from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.sqlite_store import SqliteStore

_BOARD_SIZE: int = 3
_CELL_COUNT: int = _BOARD_SIZE * _BOARD_SIZE


# @trace -> class:GameRepository, UC-1, REQ-1, REQ-2, REQ-5, CON-1, CON-4
# @trace -> class:GameRepository, UC-2, REQ-3, REQ-4, REQ-5
# @trace -> class:GameRepository, UC-3, REQ-6, REQ-7, REQ-8
# @trace -> class:GameRepository, UC-4, REQ-9, REQ-10
# @trace -> class:GameRepository, UC-5, REQ-10, REQ-13
# @trace -> class:GameRepository, UC-6, REQ-11, REQ-12, REQ-2, REQ-10
# @trace -> class:GameRepository, UC-7, REQ-13, CON-4
# @trace -> D-13, D-18, D-22, REQ-12
class GameRepository:
    """Reads and writes the score and the stored game for one browser identifier."""

    def __init__(self, storage: SqliteStore, score_key: str, game_key: str) -> None:
        self.__storage: SqliteStore = storage
        self.__score_key: str = score_key
        self.__game_key: str = game_key

    # @trace -> class:GameRepository, UC-2, REQ-3, REQ-4, REQ-5
    # @trace -> class:GameRepository, UC-3, REQ-6, REQ-7, REQ-8
    @staticmethod
    def __serialize_game(game: Game) -> str:
        cells: list[str | None] = []
        for row in range(_BOARD_SIZE):
            for col in range(_BOARD_SIZE):
                cell = game.board.get_cell(row, col)
                cells.append(cell.value if cell is not None else None)
        result = game.result
        return json.dumps(
            {
                "cells": cells,
                "current_player": game.current_player.value,
                "result": result.value if result is not None else None,
            }
        )

    # @trace -> class:GameRepository, UC-1, REQ-1, REQ-2, REQ-5, CON-1
    # @trace -> class:GameRepository, UC-6, REQ-11, REQ-12
    @staticmethod
    def __deserialize_game(data: dict) -> Game:
        game = Game()
        cells = data.get("cells")
        if isinstance(cells, list):
            for index, cell in enumerate(cells):
                if cell is None or index >= _CELL_COUNT:
                    continue
                game.board.place_mark(
                    index // _BOARD_SIZE,
                    index % _BOARD_SIZE,
                    PlayerMark(str(cell)),
                )
        player = data.get("current_player")
        if player is not None:
            game.current_player = PlayerMark(str(player))
        result = data.get("result")
        if result is not None:
            game.result = GameResult(str(result))
        return game

    # @trace -> class:GameRepository, UC-1, REQ-1, REQ-2, REQ-5, CON-1
    # @trace -> class:GameRepository, UC-5, REQ-10, REQ-13
    # @trace -> class:GameRepository, UC-6, REQ-11, REQ-12
    # @trace -> class:GameRepository, UC-7, REQ-13, CON-4
    def load_score(self, identifier: str) -> ScoreBoard:
        """Return the stored score for the identifier, or a zero score when none exists."""
        stored = self.__storage.get_item(self.__score_key, identifier)
        if stored is None:
            return ScoreBoard()
        try:
            data = json.loads(stored)
        except json.JSONDecodeError:
            return ScoreBoard()
        if not isinstance(data, dict):
            return ScoreBoard()
        try:
            return ScoreBoard.from_dict(data)
        except (TypeError, ValueError):
            return ScoreBoard()

    # @trace -> class:GameRepository, UC-3, REQ-6, REQ-7, REQ-8, REQ-5
    # @trace -> class:GameRepository, UC-5, REQ-10, REQ-13
    def save_score(self, score: ScoreBoard, identifier: str) -> None:
        """Store the score counters for the identifier."""
        self.__storage.set_item(
            self.__score_key, json.dumps(score.to_dict()), identifier
        )

    # @trace -> class:GameRepository, UC-1, REQ-1, REQ-2, REQ-5, CON-1
    # @trace -> class:GameRepository, UC-6, REQ-11, REQ-12
    # @trace -> class:GameRepository, UC-7, REQ-13, CON-4
    # @trace -> REQ-10
    # @trace -> REQ-3, REQ-4, REQ-6, REQ-7, REQ-8, UC-2, UC-3
    def load_game(self, identifier: str) -> Game | None:
        """Return the stored game for the identifier, including a finished game."""
        stored = self.__storage.get_item(self.__game_key, identifier)
        if stored is None:
            return None
        try:
            data = json.loads(stored)
        except json.JSONDecodeError:
            self.__storage.remove_item(self.__game_key, identifier)
            return None
        if not isinstance(data, dict):
            self.__storage.remove_item(self.__game_key, identifier)
            return None
        try:
            game = self.__deserialize_game(data)
        except (TypeError, ValueError, KeyError):
            self.__storage.remove_item(self.__game_key, identifier)
            return None
        return game

    # @trace -> class:GameRepository, UC-2, REQ-3, REQ-4, REQ-5
    # @trace -> class:GameRepository, UC-3, REQ-6, REQ-7, REQ-8
    # @trace -> class:GameRepository, UC-4, REQ-9, REQ-10
    # @trace -> class:GameRepository, UC-6, REQ-11, REQ-12, CON-4
    # @trace -> REQ-2
    # @trace -> D-13, D-18, D-22, REQ-12
    # @trace -> REQ-1, UC-1
    def save_game(self, game: Game, identifier: str) -> None:
        """Store the game with its current result, including a finished game."""
        self.__storage.set_item(
            self.__game_key, self.__serialize_game(game), identifier
        )
