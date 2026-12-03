import html
import importlib
import json

import pytest
from fastapi.testclient import TestClient

import group_chat.web as web
from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class FakeClock:
    def __init__(self) -> None:
        self._now = 0.0

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class TimeoutProvider(TranslationProvider):
    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock

    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        self._clock.advance(6.0)
        return None


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


# @trace -> D-24, REQ-9, UC-4, component:Storage, node:AppServer
def test_history_survives_server_restart(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / 'chat.db'
    monkeypatch.setenv('CHAT_DATABASE_PATH', str(database_path))
    monkeypatch.setenv('TRANSLATION_API_ENDPOINT', '')

    first_app = web.app
    with TestClient(first_app) as client:
        signup_response = client.post('/signup', data={'name': 'Alice', 'language': 'en'}, follow_redirects=False)
        assert signup_response.status_code == 303
        cookie_value = client.cookies.get('user_id')
        assert cookie_value is not None

        create_response = client.post('/groups', data={'name': 'Team'}, follow_redirects=False)
        assert create_response.status_code == 303
        group_id = int(create_response.headers['location'].rstrip('/').rsplit('/', 1)[-1])

        first_post = client.post(f'/groups/{group_id}/messages', data={'text': 'First stored message'}, follow_redirects=False)
        assert first_post.status_code == 303
        second_post = client.post(f'/groups/{group_id}/messages', data={'text': 'Second stored message'}, follow_redirects=False)
        assert second_post.status_code == 303

        before_restart = client.get(f'/groups/{group_id}')
        assert before_restart.status_code == 200
        before_text = html.unescape(before_restart.text)
        assert 'First stored message' in before_text
        assert 'Second stored message' in before_text
        assert before_text.index('First stored message') < before_text.index('Second stored message')

    importlib.reload(web)
    with TestClient(web.app) as restarted_client:
        restarted_client.cookies.set('user_id', cookie_value)
        after_restart = restarted_client.get(f'/groups/{group_id}')
        assert after_restart.status_code == 200
        after_text = html.unescape(after_restart.text)
        assert 'First stored message' in after_text
        assert 'Second stored message' in after_text
        assert after_text.index('First stored message') < after_text.index('Second stored message')


# @trace -> CON-3, D-15, D-25, REQ-1, REQ-3, REQ-5, UC-1, UC-3, UC-5, sequence:sign-up
def test_no_password_required_for_any_chat_feature(monkeypatch, tmp_path) -> None:
    database_path = tmp_path / 'chat.db'
    monkeypatch.setenv('CHAT_DATABASE_PATH', str(database_path))
    monkeypatch.setenv('TRANSLATION_API_ENDPOINT', '')

    with TestClient(web.app) as client:
        signup_response = client.post('/signup', data={'name': 'Bob', 'language': 'de'}, follow_redirects=False)
        assert signup_response.status_code == 303
        assert client.cookies.get('user_id') is not None

        create_response = client.post('/groups', data={'name': 'Chat'}, follow_redirects=False)
        assert create_response.status_code == 303
        group_id = int(create_response.headers['location'].rstrip('/').rsplit('/', 1)[-1])

        post_response = client.post(f'/groups/{group_id}/messages', data={'text': 'Hello there'}, follow_redirects=False)
        assert post_response.status_code == 303

        page = client.get(f'/groups/{group_id}')
        assert page.status_code == 200
        page_text = html.unescape(page.text)
        assert 'Hello there' in page_text


# @trace -> D-29, D-9, REQ-8, UC-7, sequence:read-messages-in-own-language
def test_translation_timeout_keeps_original_without_error_dialog(tmp_path, fake_clock) -> None:
    database_path = tmp_path / 'chat.db'
    user_database_path = tmp_path / 'users.db'
    provider = TimeoutProvider(fake_clock)
    controller = ChatController(
        UserRepository(str(user_database_path)),
        GroupRepository(str(database_path)),
        MessageRepository(str(database_path)),
        TranslationService(provider),
        RealtimeHub(),
        ['en', 'de'],
    )
    web.app.state.controller = controller

    sender = TestClient(web.app)
    reader = TestClient(web.app)
    try:
        sender_signup = sender.post('/signup', data={'name': 'Sender', 'language': 'de'}, follow_redirects=False)
        assert sender_signup.status_code == 303
        reader_signup = reader.post('/signup', data={'name': 'Reader', 'language': 'en'}, follow_redirects=False)
        assert reader_signup.status_code == 303
        reader_cookie = reader.cookies.get('user_id')
        assert reader_cookie is not None
        reader_id = int(reader_cookie)

        create_response = sender.post('/groups', data={'name': 'Team'}, follow_redirects=False)
        assert create_response.status_code == 303
        group_id = int(create_response.headers['location'].rstrip('/').rsplit('/', 1)[-1])

        post_response = sender.post(f'/groups/{group_id}/messages', data={'text': 'Hallo'}, follow_redirects=False)
        assert post_response.status_code == 303

        stored_messages = controller.open_group(reader_id, group_id)
        assert stored_messages is not None
        assert len(stored_messages) == 1
        message = stored_messages[0]
        assert message.text == 'Hallo'
        assert message.source_language == 'de'

        with reader.stream('GET', f'/groups/{group_id}/events') as response:
            assert response.status_code == 200
            assert response.headers['content-type'].startswith('text/event-stream')
            lines = response.iter_lines()
            assert next(lines) == 'retry: 2000'
            assert next(lines) == ''
            assert next(lines) == 'event: message'
            data_line = next(lines)
            assert data_line.startswith('data: ')
            payload = json.loads(data_line[len('data: '):])
            assert payload['original_text'] == 'Hallo'
            assert payload['text'] == 'Hallo'
            assert payload['translated_text'] is None
            assert 'error' not in payload
            assert next(lines) == ''

        translated = controller.translate_message(message.id, reader_id)
        assert translated is None
        assert fake_clock.now() >= 6.0
    finally:
        sender.close()
        reader.close()
