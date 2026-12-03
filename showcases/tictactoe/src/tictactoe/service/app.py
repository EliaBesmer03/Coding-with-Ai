"""FastAPI application serving the tic-tac-toe board on TCP port 8001."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from tictactoe.domain.enums import PlayerMark
from tictactoe.domain.game import Game
from tictactoe.domain.scoreboard import ScoreBoard
from tictactoe.service.controller import GameController
from tictactoe.service.repository import GameRepository
from tictactoe.service.sqlite_store import SqliteStore

# @trace -> UC-1, UC-5, REQ-1, REQ-11, CON-1, CON-4
_UI_DIR: Path = Path(__file__).resolve().parent.parent / "ui"
_TEMPLATE_ENV: Environment = Environment(
    loader=FileSystemLoader(str(_UI_DIR / "templates")),
    autoescape=select_autoescape(["html"]),
)

COOKIE_NAME: str = "tictactoe_id"
_SCORE_KEY: str = "tictactoe.score"
_GAME_KEY: str = "tictactoe.game"
_DEFAULT_DB_PATH: str = "/data/tictactoe.db"


# @trace -> UC-1, UC-5, UC-6, UC-7, REQ-11, REQ-12, REQ-13, CON-4
# @trace -> class:GameRepository, class:SqliteStore
# @trace -> D-14
# @trace -> D-15
# @trace -> D-16
# @trace -> D-20
# @trace -> D-21
def _get_repository() -> GameRepository:
    """Build the repository lazily so importing the app never touches /data."""
    db_path = os.environ.get("TICTACTOE_DB_PATH", _DEFAULT_DB_PATH)
    return GameRepository(SqliteStore(db_path), _SCORE_KEY, _GAME_KEY)


# @trace -> UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, REQ-12, CON-4
# @trace -> class:GameController, class:Game, class:ScoreBoard, class:GameRepository
# @trace -> D-15, D-22
def _build_controller(cookie_value: str | None) -> GameController:
    """Build a controller without loading or discarding stored game state yet."""
    return GameController(Game(), ScoreBoard(), _get_repository(), cookie_value)


# @trace -> UC-1, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-10, REQ-11, REQ-12, CON-4
# @trace -> class:GameController, class:Game, class:ScoreBoard
# @trace -> class:GameRepository, class:SqliteStore
# @trace -> node:AppContainer, node:Browser
# @trace -> UC-2, UC-3, UC-4, REQ-3, REQ-9
# @trace -> class:Board
# @trace -> REQ-13
# @trace -> CON-1
# @trace -> CON-3
# @trace -> REQ-4
# @trace -> REQ-5
# @trace -> REQ-6
# @trace -> REQ-7
# @trace -> REQ-8
# @trace -> class:Game
# @trace -> class:GameResult
# @trace -> class:PlayerMark
# @trace -> class:GameRepository
# @trace -> class:GameController
# @trace -> class:ScoreBoard
def _new_controller(cookie_value: str | None) -> GameController:
    controller = _build_controller(cookie_value)
    controller.start()
    return controller


# @trace -> UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10
# @trace -> REQ-11, REQ-12, REQ-13, CON-1, CON-4
# @trace -> class:Game, class:ScoreBoard, class:GameController, class:PlayerMark
def _render(controller: GameController) -> HTMLResponse:
    game: Game = controller.game
    score: ScoreBoard = controller.score
    cells: list[list[PlayerMark | None]] = [
        [game.board.get_cell(row, col) for col in range(3)] for row in range(3)
    ]
    result = game.result
    result_message = ""
    if result is not None:
        result_message = controller.result_message(result)
    template = _TEMPLATE_ENV.get_template("index.html")
    html = template.render(
        score=score,
        result=result,
        result_message=result_message,
        current_player=game.current_player,
        cells=cells,
    )
    return HTMLResponse(content=html)


# @trace -> UC-1, UC-5, UC-6, UC-7, REQ-11, REQ-12, CON-4
# @trace -> class:GameController
# @trace -> node:Browser
def _attach_identifier(response: HTMLResponse, controller: GameController) -> None:
    response.set_cookie(
        COOKIE_NAME, controller.identifier, httponly=True, samesite="lax"
    )


# @trace -> UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, REQ-10, REQ-11, REQ-12, REQ-13, CON-1, CON-3, CON-4
# @trace -> class:GameController, class:GameRepository, class:SqliteStore
# @trace -> node:AppContainer, node:Browser
app = FastAPI(title="Tic-Tac-Toe")


# @trace -> UC-1, UC-5, UC-6, UC-7, REQ-1, REQ-2, REQ-10, REQ-11, REQ-12, REQ-13, CON-1, CON-4
# @trace -> class:GameController, class:ScoreBoard, class:GameRepository
@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    controller = _new_controller(request.cookies.get(COOKIE_NAME))
    if controller.game.is_over():
        controller.new_game()
    response = _render(controller)
    _attach_identifier(response, controller)
    return response


# @trace -> UC-2, UC-3, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-11, CON-4
# @trace -> class:GameController, class:Game, class:GameRepository, class:SqliteStore
# @trace -> D-22
@app.post("/select", response_class=HTMLResponse)
def select(
    request: Request, row: int = Form(...), col: int = Form(...)
) -> HTMLResponse:
    controller = _build_controller(request.cookies.get(COOKIE_NAME))
    controller.select_cell(row, col)
    response = _render(controller)
    _attach_identifier(response, controller)
    return response


# @trace -> UC-4, REQ-2, REQ-9, REQ-10, REQ-11, CON-4
# @trace -> class:GameController, class:Game, class:GameRepository, class:SqliteStore
@app.post("/new-game", response_class=HTMLResponse)
def new_game(request: Request) -> HTMLResponse:
    controller = _new_controller(request.cookies.get(COOKIE_NAME))
    controller.new_game()
    response = _render(controller)
    _attach_identifier(response, controller)
    return response
