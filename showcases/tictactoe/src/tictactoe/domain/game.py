"""One tic-tac-toe game: it owns the board, the next mark and the declared result."""

from __future__ import annotations

from dataclasses import dataclass, field

from .board import Board
from .enums import GameResult, PlayerMark


# @trace -> class:Game, UC-1, REQ-1, REQ-2, REQ-5
# @trace -> class:Game, UC-2, REQ-3, REQ-4, REQ-5
# @trace -> class:Game, UC-3, REQ-6, REQ-7, REQ-8, REQ-5
# @trace -> class:Game, UC-4, REQ-2, REQ-9
@dataclass
class Game:
    """One game of tic-tac-toe with turn order, result and reset."""

    board: Board = field(default_factory=Board)
    current_player: PlayerMark = PlayerMark.X
    result: GameResult | None = None

    # @trace -> class:Game, UC-2, REQ-3, REQ-4, REQ-5
    # @trace -> class:Game, UC-3, REQ-6, REQ-7, REQ-8, REQ-5
    def place_mark(self, row: int, col: int) -> bool:
        """Place the current player's mark on an empty cell and report success."""
        if self.is_over():
            return False
        if not self.board.is_empty(row, col):
            return False
        if not self.board.place_mark(row, col, self.current_player):
            return False
        winner = self.board.winning_mark()
        if winner is not None:
            if winner is PlayerMark.X:
                self.result = GameResult.X_WINS
            else:
                self.result = GameResult.O_WINS
            return True
        if self.board.is_full():
            self.result = GameResult.DRAW
            return True
        if self.current_player is PlayerMark.X:
            self.current_player = PlayerMark.O
        else:
            self.current_player = PlayerMark.X
        return True

    # @trace -> class:Game, UC-2, REQ-4, REQ-5
    # @trace -> class:Game, UC-3, REQ-8, REQ-5
    # @trace -> REQ-3, REQ-6, REQ-7
    def is_over(self) -> bool:
        """Return True once a win or a draw has been declared."""
        return self.result is not None

    # @trace -> class:Game, UC-1, REQ-2, REQ-5
    # @trace -> class:Game, UC-4, REQ-2, REQ-9
    # @trace -> REQ-1, REQ-10, REQ-11, REQ-12, REQ-13, UC-6, UC-7
    # @trace -> REQ-3, REQ-4, UC-2
    def reset(self) -> None:
        """Clear the board, drop the result and let X move again."""
        self.board.reset()
        self.current_player = PlayerMark.X
        self.result = None
