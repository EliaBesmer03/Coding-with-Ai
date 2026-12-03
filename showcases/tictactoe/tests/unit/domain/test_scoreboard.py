"""Unit tests for the ScoreBoard entity: counters, recording results and serialization."""

from tictactoe.domain.enums import GameResult
from tictactoe.domain.scoreboard import ScoreBoard


# @trace -> REQ-11, REQ-13, UC-5, class:ScoreBoard
def test_from_dict_defaults_missing_counters_to_zero():
    # Arrange: an empty stored-data mapping.
    data = {}

    # Act: build the scoreboard from the empty mapping.
    scoreboard = ScoreBoard.from_dict(data)

    # Assert: every counter defaults to 0.
    assert scoreboard.x_wins == 0
    assert scoreboard.o_wins == 0
    assert scoreboard.draws == 0


# @trace -> D-6, REQ-10, UC-5, class:ScoreBoard
def test_initial_score_is_zero():
    # Arrange: a brand new scoreboard before any result is recorded.
    scoreboard = ScoreBoard()

    # Act: inspect the three counters.
    x_wins = scoreboard.x_wins
    o_wins = scoreboard.o_wins
    draws = scoreboard.draws

    # Assert: all three counters start at 0.
    assert x_wins == 0
    assert o_wins == 0
    assert draws == 0


# @trace -> D-6, REQ-10, UC-5, class:ScoreBoard
def test_record_result_increments_only_matching_counter():
    # Arrange: one fresh scoreboard per result kind.
    x_scoreboard = ScoreBoard()
    o_scoreboard = ScoreBoard()
    draw_scoreboard = ScoreBoard()

    # Act: record exactly one result on each scoreboard.
    x_scoreboard.record_result(GameResult.X_WINS)
    o_scoreboard.record_result(GameResult.O_WINS)
    draw_scoreboard.record_result(GameResult.DRAW)

    # Assert: X_WINS increases only the X-wins counter.
    assert x_scoreboard.x_wins == 1
    assert x_scoreboard.o_wins == 0
    assert x_scoreboard.draws == 0

    # Assert: O_WINS increases only the O-wins counter.
    assert o_scoreboard.x_wins == 0
    assert o_scoreboard.o_wins == 1
    assert o_scoreboard.draws == 0

    # Assert: DRAW increases only the draws counter.
    assert draw_scoreboard.x_wins == 0
    assert draw_scoreboard.o_wins == 0
    assert draw_scoreboard.draws == 1


# @trace -> D-7, REQ-11, UC-5, UC-6, class:ScoreBoard
def test_to_dict_from_dict_round_trip():
    # Arrange: a scoreboard with the oracle counters X wins = 2, O wins = 3, draws = 4.
    scoreboard = ScoreBoard(x_wins=2, o_wins=3, draws=4)

    # Act: serialize it and rebuild a scoreboard from the serialized mapping.
    serialized = scoreboard.to_dict()
    restored = ScoreBoard.from_dict(serialized)

    # Assert: the serialized mapping carries the same counters.
    assert serialized == {"x_wins": 2, "o_wins": 3, "draws": 4}

    # Assert: the reconstructed scoreboard reports the original counters.
    assert restored.x_wins == 2
    assert restored.o_wins == 3
    assert restored.draws == 4
