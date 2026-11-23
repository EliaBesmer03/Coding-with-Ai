'''FastAPI application wiring for the group chat application.'''
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.middleware.sessions import SessionMiddleware

from .controller import ChatController
from .models import DisplayedMessage, Group, MembershipError, User
from .repositories import (
    DuplicateNameError,
    GroupNotFoundError,
    GroupRepository,
    MessageRepository,
    UnknownUserError,
    UserRepository,
)
from .session import AuthenticationError, Session
from .stream import MessageStream
from .translation import HttpTranslationApi, TranslationService

DATABASE_PATH = os.environ.get('GROUP_CHAT_DATABASE', 'group_chat.sqlite3')
TRANSLATION_ENDPOINT = os.environ.get(
    'TRANSLATION_API_URL',
    'https://api.example.com/v1/translate',
)
TRANSLATION_API_KEY = os.environ.get('TRANSLATION_API_KEY')
try:
    SECRET_KEY = os.environ['SESSION_SECRET']
except KeyError as error:
    raise RuntimeError('SESSION_SECRET must be set') from error
SECURE_COOKIES = os.environ.get('GROUP_CHAT_SECURE_COOKIES', '0') == '1'

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    group_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS memberships (
    group_id TEXT NOT NULL REFERENCES groups(group_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    group_id TEXT NOT NULL REFERENCES groups(group_id) ON DELETE CASCADE,
    sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    source_language TEXT NOT NULL,
    sent_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_group_seq ON messages(group_id, seq);
'''


def initialize_database(database_path: str) -> None:
    '''Create the durable schema for users, groups, memberships, and messages.'''
    connection = sqlite3.connect(database_path)
    try:
        with connection:
            connection.executescript(SCHEMA)
    finally:
        connection.close()


initialize_database(DATABASE_PATH)

user_repository = UserRepository(DATABASE_PATH)
group_repository = GroupRepository(DATABASE_PATH)
message_repository = MessageRepository(DATABASE_PATH)
translation_service = TranslationService(
    HttpTranslationApi(TRANSLATION_ENDPOINT, TRANSLATION_API_KEY)
)
message_stream = MessageStream(translation_service)
controller = ChatController(
    user_repository,
    group_repository,
    message_repository,
    translation_service,
    message_stream,
)

app = FastAPI(title='Group Chat')
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    https_only=SECURE_COOKIES,
    same_site='lax',
)


def _session(request: Request) -> Session:
    '''Adapt the framework session to the application Session entity.'''
    return Session(request.session, user_repository.get)


def _csrf_token(request: Request) -> str:
    '''Return the session CSRF token, creating it on first use.'''
    token = request.session.get('csrf_token')
    if not isinstance(token, str) or token == '':
        token = secrets.token_urlsafe(32)
        request.session['csrf_token'] = token
    return token


def _require_csrf(request: Request) -> None:
    '''Reject state-changing requests without a matching CSRF token.'''
    expected = request.session.get('csrf_token')
    supplied = request.headers.get('x-csrf-token', '')
    if not isinstance(expected, str) or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail='invalid CSRF token')


def _group_payload(group: Group) -> dict[str, Any]:
    return {
        'group_id': group.group_id,
        'member_ids': [member.user_id for member in group.members],
    }


def _displayed_payload(displayed: DisplayedMessage) -> dict[str, Any]:
    message = displayed.message
    return {
        'message_id': message.message_id,
        'group_id': message.group_id,
        'sender_id': message.sender_id,
        'sender_name': message.sender.name,
        'sent_at': message.sent_at.isoformat(),
        'text': displayed.text,
        'language': displayed.language,
        'note': displayed.note,
        'source_text': message.text,
        'source_language': message.source_language,
    }


def _status(displayed: DisplayedMessage, reader: User) -> str:
    '''Classify a presentation as provisional or final for the reader.'''
    if displayed.note is not None:
        return 'final'
    if displayed.language == reader.language:
        return 'final'
    return 'provisional'


async def _sse(
    iterator: AsyncIterator[DisplayedMessage],
    reader: User,
) -> AsyncIterator[str]:
    '''Serialize streamed presentations as server-sent events.'''
    try:
        yield 'event: ready\ndata: ready\n\n'
        async for displayed in iterator:
            payload = _displayed_payload(displayed)
            payload['status'] = _status(displayed, reader)
            yield 'data: ' + json.dumps(payload) + '\n\n'
    finally:
        aclose = getattr(iterator, 'aclose', None)
        if aclose is not None:
            await aclose()


# @trace -> class:ChatController, UC-1, REQ-1, CON-2
@app.get('/', response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    '''Serve the same-origin browser page with its CSRF token.'''
    return HTMLResponse(PAGE.replace('__CSRF__', _csrf_token(request)))


# @trace -> class:ChatController, UC-1, REQ-1, CON-2
@app.post('/api/signup')
async def sign_up(request: Request) -> JSONResponse:
    '''Register a user and log the browser session in.'''
    _require_csrf(request)
    body = await request.json()
    name = str(body.get('name', '')).strip()
    language = str(body.get('language', '')).strip()
    if name == '' or language == '':
        raise HTTPException(status_code=400, detail='name and language are required')
    try:
        user = await controller.sign_up(_session(request), name, language)
    except DuplicateNameError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return JSONResponse(
        {'user_id': user.user_id, 'name': user.name, 'language': user.language}
    )


# @trace -> class:ChatController, UC-2, REQ-2, CON-2
@app.post('/api/groups')
async def create_group(request: Request) -> JSONResponse:
    '''Create a group for the logged-in user.'''
    _require_csrf(request)
    try:
        group = await controller.create_group(_session(request))
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    return JSONResponse(_group_payload(group))


# @trace -> class:ChatController, UC-2, REQ-2, CON-2
@app.get('/api/groups')
async def list_groups(request: Request) -> JSONResponse:
    '''List the groups of the logged-in user.'''
    try:
        groups = await controller.list_groups(_session(request))
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    return JSONResponse({'groups': [_group_payload(group) for group in groups]})


# @trace -> class:ChatController, UC-3, REQ-3, CON-2
@app.post('/api/groups/{group_id}/join')
async def join_group(group_id: str, request: Request) -> JSONResponse:
    '''Join a group and return its reader-specific history.'''
    _require_csrf(request)
    try:
        displayed = await controller.join_group(_session(request), group_id)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GroupNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except UnknownUserError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except MembershipError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return JSONResponse(
        {'messages': [_displayed_payload(item) for item in displayed]}
    )


# @trace -> class:ChatController, UC-5, REQ-5, REQ-6, REQ-7, CON-1, CON-2
@app.get('/api/groups/{group_id}/messages')
async def open_group(group_id: str, request: Request) -> JSONResponse:
    '''Return the last 100 messages rendered for the reader's language.'''
    try:
        displayed = await controller.open_group(_session(request), group_id)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GroupNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except UnknownUserError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except MembershipError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return JSONResponse(
        {'messages': [_displayed_payload(item) for item in displayed]}
    )


# @trace -> class:ChatController, UC-4, REQ-4, NFR-1, CON-2
@app.post('/api/groups/{group_id}/messages')
async def send_message(group_id: str, request: Request) -> JSONResponse:
    '''Persist a message and publish it to online members.'''
    _require_csrf(request)
    body = await request.json()
    text = str(body.get('text', ''))
    if text.strip() == '':
        raise HTTPException(status_code=400, detail='text is required')
    try:
        message = await controller.send_message(_session(request), group_id, text)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GroupNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except UnknownUserError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except MembershipError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return JSONResponse(
        {
            'message_id': message.message_id,
            'group_id': message.group_id,
            'sender_id': message.sender_id,
            'sent_at': message.sent_at.isoformat(),
        }
    )


# @trace -> class:ChatController, UC-5, REQ-5, NFR-1, CON-2
@app.get('/api/groups/{group_id}/stream')
async def subscribe_messages(group_id: str, request: Request) -> StreamingResponse:
    '''Open the server-sent-event stream of reader-specific presentations.'''
    session = _session(request)
    try:
        reader = session.require_user()
        iterator = await controller.subscribe_messages(session, group_id)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GroupNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except UnknownUserError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except MembershipError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return StreamingResponse(
        _sse(iterator, reader),
        media_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection': 'keep-alive',
        },
    )


PAGE = '''<!DOCTYPE html>
<html lang='en'>
<head>
<meta charset='utf-8'>
<title>Group Chat</title>
<style>
body { font-family: system-ui, sans-serif; margin: 2rem; }
section { margin-bottom: 2rem; }
#messages li { margin: 0.25rem 0; }
.note { color: #b00020; font-size: 0.85em; margin-left: 0.5rem; }
.provisional { opacity: 0.65; }
</style>
</head>
<body>
<h1>Group Chat</h1>
<section>
<h2>Sign up</h2>
<form id='signup-form'>
<input id='signup-name' placeholder='Name' required>
<input id='signup-language' placeholder='Language, e.g. en' required>
<button type='submit'>Sign up</button>
</form>
<p id='signup-status'></p>
</section>
<section>
<h2>Groups</h2>
<button id='create-group' type='button'>Create group</button>
<button id='refresh-groups' type='button'>Refresh</button>
<ul id='group-list'></ul>
<form id='join-form'>
<input id='join-group-id' placeholder='Group id' required>
<button type='submit'>Join group</button>
</form>
</section>
<section>
<h2 id='chat-title'>No group open</h2>
<ul id='messages'></ul>
<form id='send-form'>
<input id='send-text' placeholder='Message' required>
<button type='submit'>Send</button>
</form>
</section>
<script>
const CSRF = '__CSRF__';
let currentGroup = null;
let stream = null;
const presentations = new Map();

async function api(path, options) {
  const opts = options || {};
  const headers = Object.assign({'Content-Type': 'application/json'}, opts.headers || {});
  if (opts.method && opts.method !== 'GET') { headers['X-CSRF-Token'] = CSRF; }
  const response = await fetch(path, Object.assign({}, opts, {headers: headers}));
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || response.statusText);
  }
  return response.json();
}

function render() {
  const list = document.getElementById('messages');
  list.textContent = '';
  const entries = Array.from(presentations.values());
  entries.sort(function (a, b) {
    if (a.sent_at < b.sent_at) { return -1; }
    if (a.sent_at > b.sent_at) { return 1; }
    return 0;
  });
  entries.forEach(function (entry) {
    const item = document.createElement('li');
    if (entry.status === 'provisional') { item.className = 'provisional'; }
    const label = document.createElement('strong');
    label.textContent = entry.sender_name + ': ';
    item.appendChild(label);
    item.appendChild(document.createTextNode(entry.text));
    if (entry.note) {
      const note = document.createElement('span');
      note.className = 'note';
      note.textContent = entry.note;
      item.appendChild(note);
    }
    list.appendChild(item);
  });
}

function merge(payload) {
  const existing = presentations.get(payload.message_id);
  if (existing && existing.status === 'final' && payload.status === 'provisional') { return; }
  presentations.set(payload.message_id, payload);
  render();
}

function openStream(groupId) {
  if (stream) { stream.close(); }
  return new Promise(function (resolve, reject) {
    let settled = false;
    const source = new EventSource('/api/groups/' + encodeURIComponent(groupId) + '/stream');
    stream = source;
    source.addEventListener('ready', function () {
      if (!settled) { settled = true; resolve(); }
    });
    source.onmessage = function (event) {
      merge(JSON.parse(event.data));
    };
    source.onerror = function () {
      if (!settled) { settled = true; reject(new Error('live stream connection failed')); }
    };
  });
}

async function openGroup(groupId) {
  currentGroup = groupId;
  document.getElementById('chat-title').textContent = 'Group ' + groupId;
  presentations.clear();
  render();
  await openStream(groupId);
  const data = await api('/api/groups/' + encodeURIComponent(groupId) + '/messages');
  data.messages.forEach(function (entry) {
    const existing = presentations.get(entry.message_id);
    if (existing && existing.status === 'final') { return; }
    merge(Object.assign({}, entry, {status: 'final'}));
  });
}

document.getElementById('signup-form').addEventListener('submit', async function (event) {
  event.preventDefault();
  const name = document.getElementById('signup-name').value;
  const language = document.getElementById('signup-language').value;
  try {
    const user = await api('/api/signup', {
      method: 'POST',
      body: JSON.stringify({name: name, language: language})
    });
    document.getElementById('signup-status').textContent = 'Signed in as ' + user.name;
  } catch (error) {
    document.getElementById('signup-status').textContent = 'Sign-up failed: ' + error.message;
  }
});

document.getElementById('create-group').addEventListener('click', async function () {
  try {
    const group = await api('/api/groups', {method: 'POST', body: '{}'});
    await openGroup(group.group_id);
  } catch (error) {
    window.alert('Create group failed: ' + error.message);
  }
});

document.getElementById('refresh-groups').addEventListener('click', async function () {
  const list = document.getElementById('group-list');
  list.textContent = '';
  try {
    const data = await api('/api/groups');
    data.groups.forEach(function (group) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = group.group_id;
      button.addEventListener('click', function () { openGroup(group.group_id); });
      item.appendChild(button);
      list.appendChild(item);
    });
  } catch (error) {
    window.alert('List groups failed: ' + error.message);
  }
});

document.getElementById('join-form').addEventListener('submit', async function (event) {
  event.preventDefault();
  const groupId = document.getElementById('join-group-id').value;
  try {
    const data = await api('/api/groups/' + encodeURIComponent(groupId) + '/join', {
      method: 'POST',
      body: '{}'
    });
    presentations.clear();
    data.messages.forEach(function (entry) {
      merge(Object.assign({}, entry, {status: 'final'}));
    });
    await openGroup(groupId);
  } catch (error) {
    window.alert('Join group failed: ' + error.message);
  }
});

document.getElementById('send-form').addEventListener('submit', async function (event) {
  event.preventDefault();
  if (!currentGroup) { return; }
  const input = document.getElementById('send-text');
  const text = input.value;
  try {
    await api('/api/groups/' + encodeURIComponent(currentGroup) + '/messages', {
      method: 'POST',
      body: JSON.stringify({text: text})
    });
    input.value = '';
  } catch (error) {
    window.alert('Send failed: ' + error.message);
  }
});
</script>
</body>
</html>
'''
