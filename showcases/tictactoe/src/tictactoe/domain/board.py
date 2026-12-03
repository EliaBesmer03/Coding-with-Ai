"""The 3x3 board entity: cell access, occupancy checks, placement and line detection."""

from __future__ import annotations

from .enums import PlayerMark

_BOARD_SIZE: int = 3
_CELL_COUNT: int = _BOARD_SIZE * _BOARD_SIZE

_WINNING_LINES: tuple[tuple[int, int, int], ...] = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)


# @trace -> class:Board, UC-2, REQ-3, REQ-4
# @trace -> class:Board, UC-3, REQ-6, REQ-7
# @trace -> class:Board, UC-4, REQ-9
class Board:
    """The 3x3 grid of cells holding PlayerMark values or nothing."""

    def __init__(self) -> None:
        self.__cells: list[PlayerMark | None] = [None] * _CELL_COUNT

    # @trace -> class:Board, UC-2, REQ-3, REQ-4
    def get_cell(self, row: int, col: int) -> PlayerMark | None:
        """Return the mark stored in the given cell, or None when it is empty."""
        return self.__cells[self.__index(row, col)]

    # @trace -> class:Board, UC-2, REQ-3, REQ-4
    # @trace -> REQ-5, REQ-6, REQ-7, REQ-8, UC-3
    def is_empty(self, row: int, col: int) -> bool:
        """Return True when the given cell holds no mark."""
        return self.__cells[self.__index(row, col)] is None

    # @trace -> class:Board, UC-2, REQ-3, REQ-4
    # @trace -> REQ-5, REQ-6, REQ-7, REQ-8, UC-3
    def place_mark(self, row: int, col: int, mark: PlayerMark) -> bool:
        """Store the mark in an empty cell and report whether placement succeeded."""
        if not self.is_empty(row, col):
            return False
        self.__cells[self.__index(row, col)] = mark
        return True

    # @trace -> class:Board, UC-3, REQ-6
    # @trace -> REQ-3, REQ-4, REQ-5, REQ-7, REQ-8, UC-2
    def winning_mark(self) -> PlayerMark | None:
        """Return the mark that completed a row, column or diagonal, if any."""
        for first, second, third in _WINNING_LINES:
            mark = self.__cells[first]
            if mark is None:
                continue
            if mark == self.__cells[second] and mark == self.__cells[third]:
                return mark
        return None

    # @trace -> class:Board, UC-3, REQ-7
    # @trace -> REQ-3, REQ-4, REQ-5, REQ-6, REQ-8, UC-2
    def is_full(self) -> bool:
        """Return True when all nine cells hold a mark."""
        return all(cell is not None for cell in self.__cells)

    # @trace -> class:Board, UC-4, REQ-9
    # @trace -> class:Board, UC-6, REQ-11, REQ-12
    # @trace -> REQ-1, REQ-10, REQ-13, REQ-2, REQ-5, UC-1, UC-7
    def reset(self) -> None:
        """Clear all nine cells."""
        self.__cells = [None] * _CELL_COUNT

    @staticmethod
    def __index(row: int, col: int) -> int:
        return row * _BOARD_SIZE + col
