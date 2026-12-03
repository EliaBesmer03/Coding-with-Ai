from tictactoe.domain.board import Board
from tictactoe.domain.enums import PlayerMark


# @trace -> D-5, REQ-3, REQ-7, UC-2, UC-3, class:Board
def test_board_starts_empty_and_not_full():
    # Arrange
    board = Board()

    # Act and assert
    for row in range(3):
        for col in range(3):
            assert board.get_cell(row, col) is None
            assert board.is_empty(row, col) is True

    assert board.is_full() is False
    assert board.winning_mark() is None


# @trace -> D-5, REQ-7, UC-3, class:Board
def test_is_full_true_after_nine_non_winning_marks():
    # Arrange
    board = Board()
    placements = (
        (0, 0, PlayerMark.X),
        (0, 1, PlayerMark.O),
        (0, 2, PlayerMark.X),
        (1, 0, PlayerMark.X),
        (1, 1, PlayerMark.O),
        (1, 2, PlayerMark.O),
        (2, 0, PlayerMark.O),
        (2, 1, PlayerMark.X),
        (2, 2, PlayerMark.X),
    )

    # Act
    for row, col, mark in placements:
        assert board.place_mark(row, col, mark) is True

    full = board.is_full()
    winner = board.winning_mark()

    # Assert
    assert full is True
    assert winner is None


# @trace -> D-11, REQ-3, REQ-4, UC-2, class:Board, sequence:place-mark
def test_place_mark_accepts_empty_and_rejects_occupied():
    # Arrange
    board = Board()
    assert board.place_mark(0, 0, PlayerMark.X) is True

    # Act
    rejected = board.place_mark(0, 0, PlayerMark.O)
    accepted = board.place_mark(0, 1, PlayerMark.O)

    # Assert
    assert rejected is False
    assert board.get_cell(0, 0) is PlayerMark.X
    assert board.is_empty(0, 0) is False
    assert accepted is True
    assert board.get_cell(0, 1) is PlayerMark.O


# @trace -> D-5, REQ-9, UC-4, class:Board
def test_reset_clears_all_cells():
    # Arrange
    board = Board()
    assert board.place_mark(0, 0, PlayerMark.X) is True
    assert board.place_mark(1, 1, PlayerMark.O) is True

    # Act
    board.reset()

    # Assert
    for row in range(3):
        for col in range(3):
            assert board.get_cell(row, col) is None
            assert board.is_empty(row, col) is True


# @trace -> D-5, REQ-6, UC-3, class:Board, sequence:see-game-result
def test_winning_mark_detects_all_rows_columns_and_diagonals():
    # Arrange
    winning_lines = (
        ((0, 0), (0, 1), (0, 2)),
        ((1, 0), (1, 1), (1, 2)),
        ((2, 0), (2, 1), (2, 2)),
        ((0, 0), (1, 0), (2, 0)),
        ((0, 1), (1, 1), (2, 1)),
        ((0, 2), (1, 2), (2, 2)),
        ((0, 0), (1, 1), (2, 2)),
        ((0, 2), (1, 1), (2, 0)),
    )

    # Act and assert
    for line in winning_lines:
        board = Board()
        for row, col in line:
            assert board.place_mark(row, col, PlayerMark.X) is True

        assert board.winning_mark() is PlayerMark.X


# @trace -> REQ-6, UC-3, class:Board
def test_winning_mark_is_none_without_complete_line():
    # Arrange
    board = Board()
    assert board.place_mark(0, 0, PlayerMark.X) is True
    assert board.place_mark(0, 1, PlayerMark.O) is True
    assert board.place_mark(1, 0, PlayerMark.X) is True
    assert board.place_mark(1, 1, PlayerMark.O) is True
    assert board.place_mark(2, 2, PlayerMark.X) is True

    # Act
    winner = board.winning_mark()

    # Assert
    assert winner is None
