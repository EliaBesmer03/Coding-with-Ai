from tictactoe.domain.enums import GameResult, PlayerMark
from tictactoe.domain.game import Game


# @trace -> D-3, REQ-7, UC-3, class:Game, sequence:see-game-result
def test_draw_declared_when_board_full_without_winner():
    # Arrange
    game = Game()
    for row, col in (
        (0, 0),
        (0, 1),
        (0, 2),
        (1, 1),
        (1, 0),
        (1, 2),
        (2, 1),
        (2, 0),
    ):
        assert game.place_mark(row, col) is True
    assert game.result is None
    assert game.board.get_cell(2, 2) is None

    # Act
    placed = game.place_mark(2, 2)

    # Assert
    assert placed is True
    assert game.is_over() is True
    assert game.result is GameResult.DRAW
    assert game.result is not GameResult.X_WINS
    assert game.result is not GameResult.O_WINS


# @trace -> D-5, REQ-2, UC-1, class:Game, sequence:play-game
def test_fresh_game_starts_with_x_and_not_over():
    # Arrange
    game = Game()

    # Act and Assert
    assert game.current_player is PlayerMark.X
    assert game.result is None
    assert game.is_over() is False
    for row in range(3):
        for col in range(3):
            assert game.board.get_cell(row, col) is None


# @trace -> D-11, REQ-8, UC-3, class:Game, sequence:place-mark
def test_no_move_allowed_after_game_over():
    # Arrange
    game = Game()
    for row, col in ((0, 0), (1, 0), (0, 1), (1, 1), (0, 2)):
        assert game.place_mark(row, col) is True
    assert game.result is GameResult.X_WINS
    before_cells = tuple(
        game.board.get_cell(row, col) for row in range(3) for col in range(3)
    )
    player_before = game.current_player

    # Act
    placed = game.place_mark(2, 2)

    # Assert
    assert placed is False
    after_cells = tuple(
        game.board.get_cell(row, col) for row in range(3) for col in range(3)
    )
    assert after_cells == before_cells
    assert game.current_player is player_before
    assert game.result is GameResult.X_WINS
    assert game.is_over() is True
    assert game.board.get_cell(2, 2) is None


# @trace -> REQ-6, UC-3, class:Board, class:Game, sequence:see-game-result
def test_o_win_sets_o_wins_result():
    # Arrange
    game = Game()
    for row, col in ((0, 0), (0, 1), (1, 0), (1, 1), (2, 2)):
        assert game.place_mark(row, col) is True
    assert game.current_player is PlayerMark.O

    # Act
    placed = game.place_mark(2, 1)

    # Assert
    assert placed is True
    assert game.is_over() is True
    assert game.result is GameResult.O_WINS


# @trace -> D-11, REQ-4, REQ-5, UC-2, class:Game, sequence:place-mark
def test_occupied_cell_rejected_without_turn_change():
    # Arrange
    game = Game()
    assert game.place_mark(0, 0) is True
    assert game.current_player is PlayerMark.O
    before_cells = tuple(
        game.board.get_cell(row, col) for row in range(3) for col in range(3)
    )

    # Act
    placed = game.place_mark(0, 0)

    # Assert
    assert placed is False
    after_cells = tuple(
        game.board.get_cell(row, col) for row in range(3) for col in range(3)
    )
    assert after_cells == before_cells
    assert after_cells == (
        PlayerMark.X,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    )
    assert game.board.get_cell(0, 0) is PlayerMark.X
    assert game.current_player is PlayerMark.O


# @trace -> D-11, REQ-2, REQ-3, REQ-5, UC-1, UC-2, class:Game, sequence:place-mark
def test_place_mark_places_x_and_switches_turn_to_o():
    # Arrange
    game = Game()

    # Act
    placed = game.place_mark(0, 0)

    # Assert
    assert placed is True
    assert game.board.get_cell(0, 0) is PlayerMark.X
    assert game.current_player is PlayerMark.O


# @trace -> REQ-2, REQ-9, UC-4, class:Game, sequence:new-game
def test_reset_returns_game_to_fresh_x_turn_and_playable():
    # Arrange
    game = Game()
    for row, col in ((0, 0), (1, 0), (0, 1), (1, 1), (0, 2)):
        assert game.place_mark(row, col) is True
    assert game.result is GameResult.X_WINS

    # Act
    game.reset()

    # Assert
    for row in range(3):
        for col in range(3):
            assert game.board.get_cell(row, col) is None
    assert game.result is None
    assert game.is_over() is False
    assert game.current_player is PlayerMark.X

    placed = game.place_mark(0, 0)
    assert placed is True
    assert game.board.get_cell(0, 0) is PlayerMark.X


# @trace -> D-3, REQ-6, UC-3, class:Game, sequence:see-game-result
def test_top_row_x_win_sets_x_wins_result():
    # Arrange
    game = Game()
    for row, col in ((0, 0), (1, 0), (0, 1), (1, 1)):
        assert game.place_mark(row, col) is True
    assert game.current_player is PlayerMark.X

    # Act
    placed = game.place_mark(0, 2)

    # Assert
    assert placed is True
    assert game.is_over() is True
    assert game.result is GameResult.X_WINS
