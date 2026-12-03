"""Unit tests for GameController: gameplay, score recording and identifier resolution."""

from tictactoe.domain.enums import GameResult, PlayerMark
from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.controller import GameController


class StubRepository:
    """Deterministic in-memory stand-in for GameRepository's public operations."""

    def __init__(self, stored_score: ScoreBoard | None = None, stored_game: Game | None = None) -> None:
        self._stored_score = stored_score if stored_score is not None else ScoreBoard()
        self._stored_game = stored_game
        self.saved_scores: list[ScoreBoard] = []
        self.saved_games: list[Game] = []

    def load_score(self, identifier: str) -> ScoreBoard:
        return self._stored_score

    def save_score(self, score: ScoreBoard, identifier: str) -> None:
        self._stored_score = score
        self.saved_scores.append(score)

    def load_game(self, identifier: str) -> Game | None:
        return self._stored_game

    def save_game(self, game: Game, identifier: str) -> None:
        self._stored_game = game
        self.saved_games.append(game)


def _scoreboard(x_wins: int, o_wins: int, draws: int) -> ScoreBoard:
    """Build a scoreboard carrying the given counters."""
    board = ScoreBoard()
    board.x_wins = x_wins
    board.o_wins = o_wins
    board.draws = draws
    return board


def _play_x_win(controller: GameController) -> None:
    """Drive the controller's game to an X win over the top row."""
    controller.select_cell(0, 0)
    controller.select_cell(1, 0)
    controller.select_cell(0, 1)
    controller.select_cell(1, 1)
    controller.select_cell(0, 2)


def test_draw_result_message_announces_draw():
    # @trace -> D-10, REQ-7, UC-3, class:GameController
    # arrange
    controller = GameController(
        game=Game(),
        score=ScoreBoard(),
        repository=StubRepository(),
        cookie_value="browser-a",
    )

    # act
    message = controller.result_message(GameResult.DRAW)

    # assert
    assert "draw" in message.lower()
    assert "X wins" not in message
    assert "O wins" not in message


def test_new_game_clears_board_resets_x_and_keeps_score():
    # @trace -> D-6, REQ-10, REQ-9, UC-4, class:GameController, sequence:new-game
    # arrange
    repository = StubRepository(stored_score=_scoreboard(1, 2, 3))
    controller = GameController(Game(), ScoreBoard(), repository, "browser-a")
    controller.start()
    # play a game to an X win (top row) on the controller's own game
    assert controller.game.place_mark(0, 0) is True
    assert controller.game.place_mark(1, 0) is True
    assert controller.game.place_mark(0, 1) is True
    assert controller.game.place_mark(1, 1) is True
    assert controller.game.place_mark(0, 2) is True
    assert controller.game.result == GameResult.X_WINS

    # act
    controller.new_game()

    # assert
    for row in range(3):
        for col in range(3):
            assert controller.game.board.get_cell(row, col) is None
    assert controller.game.current_player == PlayerMark.X
    assert controller.score.x_wins == 1
    assert controller.score.o_wins == 2
    assert controller.score.draws == 3


def test_resolve_identifier_generates_new_identifier_when_no_cookie():
    # @trace -> CON-4, D-14, REQ-11, UC-6, UC-7, class:GameController, sequence:clear-storage, sequence:play-game
    # arrange
    first_controller = GameController(Game(), ScoreBoard(), StubRepository(), None)
    second_controller = GameController(Game(), ScoreBoard(), StubRepository(), None)

    # act
    first_identifier = first_controller.identifier
    second_identifier = second_controller.identifier

    # assert
    assert len(first_identifier) > 0
    assert len(second_identifier) > 0
    assert first_identifier != second_identifier


def test_resolve_identifier_reuses_existing_cookie_value():
    # @trace -> CON-4, D-14, REQ-11, UC-6, class:GameController
    # arrange
    controller = GameController(Game(), ScoreBoard(), StubRepository(), "browser-a")

    # act
    identifier = controller.identifier

    # assert
    assert identifier == "browser-a"


def test_result_recorded_exactly_once_when_game_ends():
    # @trace -> D-12, D-19, REQ-10, REQ-8, UC-3, UC-5, class:GameController, class:ScoreBoard, sequence:see-game-result
    # arrange
    controller = GameController(Game(), ScoreBoard(), StubRepository(), "browser-a")
    controller.start()

    # act
    assert controller.select_cell(0, 0) is True
    assert controller.select_cell(1, 0) is True
    assert controller.select_cell(0, 1) is True
    assert controller.select_cell(1, 1) is True
    winning_move_accepted = controller.select_cell(0, 2)
    later_click_one = controller.select_cell(2, 2)
    later_click_two = controller.select_cell(2, 1)

    # assert
    assert winning_move_accepted is True
    assert later_click_one is False
    assert later_click_two is False
    assert controller.score.x_wins == 1
    assert controller.score.o_wins == 0
    assert controller.score.draws == 0


def test_select_after_game_over_leaves_board_and_turn_unchanged():
    # @trace -> D-11, REQ-8, UC-3, class:GameController, sequence:place-mark
    # arrange
    controller = GameController(Game(), ScoreBoard(), StubRepository(), "browser-a")
    controller.start()
    _play_x_win(controller)
    assert controller.game.result == GameResult.X_WINS
    player_before_click = controller.game.current_player

    # act
    accepted = controller.select_cell(2, 2)

    # assert
    assert accepted is False
    assert controller.game.board.get_cell(2, 2) is None
    assert controller.game.current_player == player_before_click


def test_select_cell_places_current_mark_and_switches_turn():
    # @trace -> D-15, REQ-3, REQ-5, UC-1, UC-2, class:GameController, sequence:place-mark
    # arrange
    controller = GameController(Game(), ScoreBoard(), StubRepository(), "browser-a")
    controller.start()

    # act
    first_accepted = controller.select_cell(0, 0)
    mark_after_first_move = controller.game.board.get_cell(0, 0)
    player_after_first_move = controller.game.current_player
    second_accepted = controller.select_cell(1, 1)
    mark_after_second_move = controller.game.board.get_cell(1, 1)
    player_after_second_move = controller.game.current_player

    # assert
    assert first_accepted is True
    assert mark_after_first_move == PlayerMark.X
    assert player_after_first_move == PlayerMark.O
    assert second_accepted is True
    assert mark_after_second_move == PlayerMark.O
    assert player_after_second_move == PlayerMark.X


def test_select_occupied_cell_leaves_board_and_turn_unchanged():
    # @trace -> D-11, REQ-4, UC-2, class:GameController, sequence:place-mark
    # arrange
    controller = GameController(Game(), ScoreBoard(), StubRepository(), "browser-a")
    controller.start()
    assert controller.select_cell(0, 0) is True
    assert controller.game.current_player == PlayerMark.O

    # act
    accepted = controller.select_cell(0, 0)

    # assert
    assert accepted is False
    assert controller.game.board.get_cell(0, 0) == PlayerMark.X
    assert controller.game.current_player == PlayerMark.O


def test_start_loads_stored_score_for_identifier():
    # @trace -> REQ-10, REQ-11, UC-5, UC-6, class:GameController, class:GameRepository, sequence:view-score
    # arrange
    repository = StubRepository(stored_score=_scoreboard(5, 6, 7))
    controller = GameController(Game(), ScoreBoard(), repository, "browser-a")

    # act
    controller.start()

    # assert
    assert controller.score.x_wins == 5
    assert controller.score.o_wins == 6
    assert controller.score.draws == 7


def test_start_loads_unfinished_game_with_next_player():
    # @trace -> D-7, REQ-11, REQ-2, UC-6, class:GameController, sequence:resume-game
    # arrange
    unfinished = Game()
    unfinished.board.place_mark(0, 0, PlayerMark.X)
    unfinished.current_player = PlayerMark.O
    repository = StubRepository(stored_game=unfinished)
    controller = GameController(Game(), ScoreBoard(), repository, "browser-a")

    # act
    controller.start()

    # assert
    assert controller.game.board.get_cell(0, 0) == PlayerMark.X
    assert controller.game.current_player == PlayerMark.O
    for row in range(3):
        for col in range(3):
            if row == 0 and col == 0:
                continue
            assert controller.game.board.get_cell(row, col) is None


def test_start_without_stored_game_shows_empty_board_and_x():
    # @trace -> D-13, REQ-12, REQ-2, UC-6, class:GameController, sequence:resume-game
    # arrange
    repository = StubRepository(stored_score=_scoreboard(0, 0, 0), stored_game=None)
    controller = GameController(Game(), ScoreBoard(), repository, None)

    # act
    controller.start()

    # assert start state: empty board with X and no result
    assert controller.game.result is None
    assert controller.game.current_player == PlayerMark.X
    for row in range(3):
        for col in range(3):
            assert controller.game.board.get_cell(row, col) is None

    # act: first move
    accepted = controller.select_cell(0, 0)

    # assert after move: X placed and turn switches to O
    assert accepted is True
    assert controller.game.board.get_cell(0, 0) == PlayerMark.X
    assert controller.game.current_player == PlayerMark.O


def test_winner_result_message_names_winning_mark():
    # @trace -> D-10, REQ-6, UC-3, class:GameController
    # arrange
    controller = GameController(
        game=Game(),
        score=ScoreBoard(),
        repository=StubRepository(),
        cookie_value="browser-a",
    )

    # act
    x_message = controller.result_message(GameResult.X_WINS)
    o_message = controller.result_message(GameResult.O_WINS)

    # assert
    assert "X" in x_message
    assert "O" not in x_message
    assert "O" in o_message
    assert "X" not in o_message
    assert x_message != o_message
