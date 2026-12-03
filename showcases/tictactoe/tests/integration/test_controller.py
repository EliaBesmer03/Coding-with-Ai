"""Integration tests for GameController score persistence across game starts."""

from __future__ import annotations

import pytest

from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.controller import GameController
from tictactoe.service.repository import GameRepository
from tictactoe.service.sqlite_store import SqliteStore


# @trace -> D-9, REQ-10, REQ-13, UC-4, UC-5, class:GameController, sequence:new-game
def test_new_game_keeps_existing_nonzero_score_across_reload(tmp_path: pytest.TempPathFactory) -> None:
    # Arrange: a temporary SQLite file, a repository over it and a stored nonzero score.
    database_file = tmp_path / "game-data.sqlite3"
    storage = SqliteStore(str(database_file))
    repository = GameRepository(storage, "score", "game")
    stored_score = ScoreBoard(x_wins=2, o_wins=1, draws=1)
    repository.save_score(stored_score, "browser-a")

    first_controller = GameController(
        game=Game(),
        score=ScoreBoard(),
        repository=repository,
        cookie_value="browser-a",
    )

    # Act: start the game for the browser, start a new game, then reload as the same browser.
    first_controller.start()
    first_controller.new_game()

    second_controller = GameController(
        game=Game(),
        score=ScoreBoard(),
        repository=repository,
        cookie_value="browser-a",
    )
    second_controller.start()

    # Assert: starting a new game did not reset any counter, and a reload keeps the score.
    assert first_controller.score.x_wins == 2
    assert first_controller.score.o_wins == 1
    assert first_controller.score.draws == 1
    assert second_controller.score.x_wins == 2
    assert second_controller.score.o_wins == 1
    assert second_controller.score.draws == 1
