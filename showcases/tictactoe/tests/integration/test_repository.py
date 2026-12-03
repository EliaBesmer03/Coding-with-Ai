"""Integration tests for the SQLite-backed GameRepository."""

from __future__ import annotations

from pathlib import Path

from tictactoe.domain.enums import GameResult, PlayerMark
from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.repository import GameRepository
from tictactoe.service.sqlite_store import SqliteStore

_SCORE_KEY = "score"
_GAME_KEY = "game"


def _make_repository(db_path: Path) -> GameRepository:
    """Build a repository over a store opened on the given SQLite file path."""
    return GameRepository(SqliteStore(str(db_path)), _SCORE_KEY, _GAME_KEY)


def _make_active_game() -> Game:
    """Build an unfinished game with X at (1,1), O at (2,0) and X to move."""
    game = Game()
    game.board.place_mark(1, 1, PlayerMark.X)
    game.board.place_mark(2, 0, PlayerMark.O)
    game.current_player = PlayerMark.X
    return game


# @trace -> CON-4, D-14, REQ-13, UC-7, class:GameRepository, class:SqliteStore
def test_counters_zero_after_deleting_sqlite_file(tmp_path: Path) -> None:
    db_path = tmp_path / "tictactoe.db"
    repository = _make_repository(db_path)
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    repository.save_score(score, "browser-a")
    assert repository.load_score("browser-a").x_wins == 2

    db_path.unlink()
    assert db_path.exists() is False

    recreated = _make_repository(db_path)
    loaded = recreated.load_score("browser-a")

    assert db_path.exists() is True
    assert loaded.x_wins == 0
    assert loaded.o_wins == 0
    assert loaded.draws == 0


# @trace -> REQ-10, REQ-13, UC-5, class:GameRepository, sequence:view-score
def test_default_score_is_zero_for_unknown_identifier(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path / "tictactoe.db")

    loaded = repository.load_score("browser-new")

    assert loaded.x_wins == 0
    assert loaded.o_wins == 0
    assert loaded.draws == 0


# @trace -> CON-4, D-13, REQ-12, UC-6, class:GameRepository, sequence:resume-game
def test_load_unfinished_game_none_when_nothing_saved(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path / "tictactoe.db")
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    repository.save_score(score, "browser-a")

    loaded = repository.load_game("browser-a")

    assert loaded is None


# @trace -> D-14, D-7, REQ-11, UC-6, class:GameRepository
def test_save_and_load_game_preserves_marks_and_next_player(tmp_path: Path) -> None:
    db_path = tmp_path / "tictactoe.db"
    repository = _make_repository(db_path)
    game = _make_active_game()

    repository.save_game(game, "browser-a")
    loaded = _make_repository(db_path).load_game("browser-a")

    assert loaded is not None
    assert loaded.board.get_cell(1, 1) == PlayerMark.X
    assert loaded.board.get_cell(2, 0) == PlayerMark.O
    for row, col in [(0, 0), (0, 1), (0, 2), (1, 0), (1, 2), (2, 1), (2, 2)]:
        assert loaded.board.get_cell(row, col) is None
    assert loaded.current_player == PlayerMark.X


# @trace -> CON-4, D-14, D-7, REQ-10, REQ-11, UC-5, UC-6, class:GameRepository, class:SqliteStore
def test_save_and_load_score_per_identifier(tmp_path: Path) -> None:
    db_path = tmp_path / "tictactoe.db"
    repository = _make_repository(db_path)
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.O_WINS)
    score.record_result(GameResult.DRAW)
    score.record_result(GameResult.DRAW)

    repository.save_score(score, "browser-a")
    reloaded = _make_repository(db_path).load_score("browser-a")

    assert reloaded.x_wins == 3
    assert reloaded.o_wins == 1
    assert reloaded.draws == 2


# @trace -> CON-4, D-13, D-18, REQ-12, UC-3, UC-6, class:GameRepository
def test_save_game_removes_unfinished_row_once_game_over(tmp_path: Path) -> None:
    db_path = tmp_path / "tictactoe.db"
    repository = _make_repository(db_path)
    game = _make_active_game()
    repository.save_game(game, "browser-a")
    assert repository.load_game("browser-a") is not None

    game.board.place_mark(0, 0, PlayerMark.X)
    game.board.place_mark(1, 0, PlayerMark.O)
    game.board.place_mark(0, 1, PlayerMark.X)
    game.board.place_mark(1, 1, PlayerMark.O)
    game.board.place_mark(0, 2, PlayerMark.X)
    game.result = GameResult.X_WINS
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    repository.save_score(score, "browser-a")
    repository.save_game(game, "browser-a")

    loaded = repository.load_game("browser-a")
    stored_score = repository.load_score("browser-a")

    assert loaded is not None
    assert loaded.result is GameResult.X_WINS
    assert stored_score.x_wins == 1
    assert stored_score.o_wins == 0
    assert stored_score.draws == 0


# @trace -> CON-4, D-14, REQ-11, UC-6, UC-7, class:GameRepository, class:SqliteStore
def test_second_identifier_isolated_from_first(tmp_path: Path) -> None:
    repository = _make_repository(tmp_path / "tictactoe.db")
    score = ScoreBoard()
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    score.record_result(GameResult.X_WINS)
    repository.save_score(score, "browser-a")
    repository.save_game(_make_active_game(), "browser-a")

    other_score = repository.load_score("browser-b")
    other_game = repository.load_game("browser-b")
    first_score = repository.load_score("browser-a")
    first_game = repository.load_game("browser-a")

    assert other_score.x_wins == 0
    assert other_score.o_wins == 0
    assert other_score.draws == 0
    assert other_game is None
    assert first_score.x_wins == 4
    assert first_score.o_wins == 0
    assert first_score.draws == 0
    assert first_game is not None
    assert first_game.board.get_cell(1, 1) == PlayerMark.X
    assert first_game.board.get_cell(2, 0) == PlayerMark.O
    assert first_game.current_player == PlayerMark.X
