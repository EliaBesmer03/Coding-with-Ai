'''FastAPI web application for the browser chat UI.'''

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user import User
from group_chat.chat_service.wiring import build_controller

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / 'templates'
STATIC_DIR = BASE_DIR / 'static'
USER_COOKIE = 'user_id'
COOKIE_MAX_AGE = 60 * 60 * 24 * 365

DEFAULT_LANGUAGES: tuple[str, ...] = (
    'en',
    'de',
    'fr',
    'es',
    'it',
    'pt',
    'nl',
    'pl',
    'ru',
    'tr',
    'ja',
    'zh',
)
LANGUAGE_LABELS: dict[str, str] = {
    'en': 'English',
    'de': 'Deutsch',
    'fr': 'Francais',
    'es': 'Espanol',
    'it': 'Italiano',
    'pt': 'Portugues',
    'nl': 'Nederlands',
    'pl': 'Polski',
    'ru': 'Russkiy',
    'tr': 'Turkce',
    'ja': 'Japanese',
    'zh': 'Chinese',
}


# @trace -> CON-2, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7, UC-8
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.controller = build_controller()
    yield


app = FastAPI(title='Group Chat', lifespan=lifespan)
app.mount('/static', StaticFiles(directory=str(STATIC_DIR)), name='static')
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _controller(request: Request) -> ChatController:
    controller = getattr(request.app.state, 'controller', None)
    if controller is None:
        controller = build_controller()
        request.app.state.controller = controller
    return controller


def _cookie_user_id(request: Request) -> int | None:
    raw = request.cookies.get(USER_COOKIE)
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _current_user(request: Request) -> User | None:
    user_id = _cookie_user_id(request)
    if user_id is None:
        return None
    return _controller(request).resume_session(user_id)


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _message_view(message: Any) -> dict[str, Any]:
    message_id_value = _field(message, 'id', 0)
    try:
        message_id = int(message_id_value)
    except (TypeError, ValueError):
        message_id = 0
    original_text = str(_field(message, 'text', ''))
    translated_value = _field(message, 'translated_text', None)
    translated_text = str(translated_value) if translated_value else None
    created_value = _field(message, 'created_at', None)
    if isinstance(created_value, datetime):
        created_at = created_value.isoformat()
    elif created_value is None:
        created_at = ''
    else:
        created_at = str(created_value)
    return {
        'id': message_id,
        'sender_name': str(_field(message, 'sender_name', '')),
        'original_text': original_text,
        'text': translated_text if translated_text else original_text,
        'translated_text': translated_text,
        'created_at': created_at,
        'source_language': str(_field(message, 'source_language', '')),
    }


def _languages(controller: ChatController) -> list[dict[str, str]]:
    raw = getattr(controller, 'supported_languages', DEFAULT_LANGUAGES)
    if isinstance(raw, dict):
        codes: Iterable[Any] = raw.keys()
    elif isinstance(raw, (list, tuple, set, frozenset)):
        codes = raw
    else:
        codes = DEFAULT_LANGUAGES
    return [
        {'code': str(code), 'label': LANGUAGE_LABELS.get(str(code), str(code))}
        for code in codes
    ]


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
    )


def _sse(event_name: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False)
    newline = chr(10)
    return 'event: ' + event_name + newline + 'data: ' + data + newline + newline


async def _event_stream(
    controller: ChatController,
    group_id: int,
    user_id: int,
) -> AsyncIterator[str]:
    seen: set[int] = set()
    translated_seen: set[int] = set()
    try:
        yield 'retry: 2000' + chr(10) + chr(10)
        while True:
            messages = controller.open_group(user_id, group_id)
            if messages is None:
                break
            for message in messages:
                view = _message_view(message)
                message_id = view['id']
                if message_id not in seen:
                    seen.add(message_id)
                    yield _sse('message', view)
                # @trace -> UC-7, REQ-6, REQ-8, NFR-1, D-20, D-21, D-29
                if message_id not in translated_seen:
                    translated = await asyncio.to_thread(
                        controller.translate_message, message_id, user_id
                    )
                    if translated:
                        translated_seen.add(message_id)
                        translated_view = dict(view)
                        translated_view['original_text'] = view['original_text']
                        translated_view['text'] = translated
                        translated_view['translated_text'] = translated
                        yield _sse('translation', translated_view)
            await asyncio.sleep(1.0)
    finally:
        controller.unsubscribe(group_id, user_id)


@app.get('/')
# @trace -> UC-1, UC-2, REQ-1, REQ-2, CON-2, CON-3
def index(request: Request) -> Response:
    if _current_user(request) is not None:
        return RedirectResponse(url='/groups', status_code=303)
    controller = _controller(request)
    return _render(
        request,
        'signup.html',
        {'languages': _languages(controller), 'error': None},
    )


@app.post('/signup')
# @trace -> UC-1, UC-2, REQ-1, REQ-2, CON-2, CON-3
# @trace -> D-16, sequence:sign-up
def signup(
    request: Request,
    name: str = Form(''),
    language: str = Form(''),
) -> Response:
    controller = _controller(request)
    user = controller.sign_up(name, language)
    if user is None:
        return _render(
            request,
            'signup.html',
            {
                'languages': _languages(controller),
                'error': 'Enter a name of 1-50 characters and choose a language.',
            },
            status_code=400,
        )
    response = RedirectResponse(url='/groups', status_code=303)
    response.set_cookie(
        USER_COOKIE,
        str(user.id),
        max_age=COOKIE_MAX_AGE,
        httponly=False,
        samesite='lax',
    )
    return response


@app.get('/groups')
# @trace -> UC-3, UC-4, REQ-3, REQ-4, REQ-11
def groups(request: Request) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    group_items = controller.list_groups(user.id)
    return _render(
        request,
        'groups.html',
        {
            'user': user,
            'groups': group_items,
            'error': request.query_params.get('error'),
        },
    )


@app.post('/groups')
# @trace -> UC-3, REQ-3
def create_group(request: Request, name: str = Form(...)) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    group = controller.create_group(user.id, name)
    if group is None:
        return _render(
            request,
            'groups.html',
            {
                'user': user,
                'groups': controller.list_groups(user.id),
                'error': 'Enter a group name of 1-50 characters.',
            },
            status_code=400,
        )
    return RedirectResponse(url='/groups/' + str(group.id), status_code=303)


@app.get('/groups/{group_id}')
# @trace -> UC-4, UC-5, UC-6, UC-7, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, NFR-1, NFR-2
def group(request: Request, group_id: int) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    group_items = controller.list_groups(user.id) or []
    selected = next(
        (
            item
            for item in group_items
            if int(_field(item, 'id', -1)) == group_id
        ),
        None,
    )
    if selected is None:
        return RedirectResponse(url='/groups?error=Group+not+found', status_code=303)
    loaded_messages = controller.open_group(user.id, group_id)
    if loaded_messages is None:
        return RedirectResponse(url='/groups?error=Group+not+found', status_code=303)
    message_views = [_message_view(message) for message in loaded_messages]
    return _render(
        request,
        'group.html',
        {
            'user': user,
            'group': selected,
            'group_id': group_id,
            'messages': message_views,
            'error': request.query_params.get('error'),
        },
    )


@app.post('/groups/{group_id}/messages')
# @trace -> UC-5, REQ-5
def post_message(
    request: Request,
    group_id: int,
    text: str = Form(...),
) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    message = controller.send_message(user.id, group_id, text)
    if message is None:
        return RedirectResponse(
            url='/groups/' + str(group_id) + '?error=Message+text+must+be+1-2000+characters',
            status_code=303,
        )
    return RedirectResponse(url='/groups/' + str(group_id), status_code=303)


@app.post('/groups/{group_id}/leave')
# @trace -> UC-8, REQ-12
def leave_group(request: Request, group_id: int) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    left = controller.leave_group(user.id, group_id)
    if not left:
        return RedirectResponse(url='/groups?error=Group+not+found', status_code=303)
    return RedirectResponse(url='/groups', status_code=303)


@app.get('/groups/{group_id}/events')
# @trace -> UC-6, UC-7, REQ-6, REQ-7, REQ-8, NFR-1, NFR-2
def group_events(request: Request, group_id: int) -> Response:
    user = _current_user(request)
    if user is None:
        return RedirectResponse(url='/', status_code=303)
    controller = _controller(request)
    if controller.open_group(user.id, group_id) is None:
        return RedirectResponse(url='/groups?error=Group+not+found', status_code=303)
    controller.subscribe(group_id, user.id)
    return StreamingResponse(
        _event_stream(controller, group_id, user.id),
        media_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
        },
    )
