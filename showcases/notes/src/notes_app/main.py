from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from notes_app.service.note_service import NoteService
from notes_app.storage.note_repository import NoteRepository
from notes_app.ui.note_controller import NoteController

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / 'templates'))


def _build_repository() -> NoteRepository:
    data_file = Path(os.environ.get('NOTES_DATA_FILE', '/data/notes.json'))
    try:
        data_file.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        data_file = Path.cwd() / 'notes.json'
        data_file.parent.mkdir(parents=True, exist_ok=True)
    return NoteRepository(str(data_file))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    repository = _build_repository()
    service = NoteService(repository)
    app.state.controller = NoteController(service)
    yield


# @trace -> class:NoteController, UC-1, REQ-1, REQ-2, REQ-6, CON-1
# @trace -> class:NoteController, UC-2, REQ-3, REQ-6, CON-1
# @trace -> class:NoteController, UC-3, REQ-4, REQ-3, CON-1
# @trace -> class:NoteController, UC-4, REQ-5, REQ-6, CON-1
# @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
app = FastAPI(title='Notes', lifespan=lifespan)
app.mount('/static', StaticFiles(directory=str(BASE_DIR / 'static')), name='static')


@app.get('/', response_class=HTMLResponse)
async def read_notes(request: Request, tag: str | None = None) -> HTMLResponse:
    controller: NoteController = request.app.state.controller
    active_tag = tag if tag else None
    if active_tag is None:
        notes = controller.show_notes(None)
    else:
        notes = controller.show_notes(active_tag)

    if notes:
        empty_state_message: str | None = None
    elif active_tag is not None:
        empty_state_message = f"No notes carry the tag '{active_tag}'."
    else:
        empty_state_message = 'No notes yet.'

    return templates.TemplateResponse(
        request=request,
        name='index.html',
        context={
            'notes': notes,
            'active_tag': active_tag,
            'validation_message': None,
            'empty_state_message': empty_state_message,
        },
    )


@app.post('/notes', response_class=HTMLResponse)
async def submit_note(
    request: Request,
    title: str = Form(...),
    text: str = Form(...),
    tags: str = Form(''),
) -> HTMLResponse:
    controller: NoteController = request.app.state.controller
    tag_values = [part.strip() for part in tags.split(',') if part.strip()]
    validation_message = controller.create_note(title, text, tag_values)
    notes = controller.show_notes(None)
    return templates.TemplateResponse(
        request=request,
        name='index.html',
        context={
            'notes': notes,
            'active_tag': None,
            'validation_message': validation_message or None,
            'empty_state_message': 'No notes yet.' if not notes else None,
        },
    )


@app.post('/notes/{note_id}/delete')
async def remove_note(request: Request, note_id: int) -> RedirectResponse:
    controller: NoteController = request.app.state.controller
    controller.delete_note(note_id)
    return RedirectResponse(url='/', status_code=303)


# @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
@app.post('/notes/{note_id}/pin')
async def pin_note(
    request: Request,
    note_id: int,
    tag: str = Form(''),
) -> RedirectResponse:
    controller: NoteController = request.app.state.controller
    controller.pin_note(note_id)
    target = '/' if not tag else f'/?tag={quote(tag)}'
    return RedirectResponse(url=target, status_code=303)


# @trace -> class:NoteController, UC-5, REQ-7, REQ-3, REQ-4, REQ-6
@app.post('/notes/{note_id}/unpin')
async def unpin_note(
    request: Request,
    note_id: int,
    tag: str = Form(''),
) -> RedirectResponse:
    controller: NoteController = request.app.state.controller
    controller.unpin_note(note_id)
    target = '/' if not tag else f'/?tag={quote(tag)}'
    return RedirectResponse(url=target, status_code=303)
