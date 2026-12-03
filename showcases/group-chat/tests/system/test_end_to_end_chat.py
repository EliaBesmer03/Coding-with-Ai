import html
import json
from functools import partial
from html.parser import HTMLParser

from fastapi.testclient import TestClient

from group_chat import web
from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.chat_service.wiring import build_controller as build_product_controller
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class _FormControls(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.options: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name.lower(): (value or "") for name, value in attrs}
        tag_name = tag.lower()
        self.tags.append((tag_name, attributes))
        if tag_name == "option":
            self.options.append(attributes)


def parse_form_controls(page: str) -> tuple[list[tuple[str, dict[str, str]]], list[dict[str, str]]]:
    parser = _FormControls()
    parser.feed(page)
    return parser.tags, parser.options


class RecordingTranslationProvider(TranslationProvider):
    def __init__(self, translations=None):
        self.translations = dict(translations or {})
        self.calls = []

    def translate(self, text, source_language, target_language):
        self.calls.append((text, source_language, target_language))
        return self.translations.get((text, source_language, target_language))


def make_controller(tmp_path, provider=None, languages=None):
    database_path = str(tmp_path / "chat.sqlite3")
    user_database_path = str(tmp_path / "users.sqlite3")
    user_repository = UserRepository(user_database_path)
    group_repository = GroupRepository(database_path)
    message_repository = MessageRepository(database_path)
    translation_service = TranslationService(provider or RecordingTranslationProvider())
    realtime_hub = RealtimeHub()
    return ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
        supported_languages=languages or ["en", "de", "fr"],
    )


def install_controller(monkeypatch, controller):
    web.app.state.controller = controller
    monkeypatch.setattr(web, "build_controller", lambda: controller)


def sign_up(client, name="Alice", language="en"):
    return client.post(
        "/signup",
        data={"name": name, "language": language},
        follow_redirects=False,
    )


def create_group(client, name):
    return client.post("/groups", data={"name": name}, follow_redirects=False)


def group_id_from(response):
    return int(response.headers["location"].rstrip("/").split("/")[-1])


def collect_sse_events(response, expected_events):
    expected = set(expected_events)
    events = []
    current = {}
    for line in response.iter_lines():
        text = line.decode("utf-8") if isinstance(line, bytes) else line
        if text == "":
            if current:
                events.append(current)
                current = {}
                if expected.issubset({event.get("event") for event in events}):
                    break
            continue
        if text.startswith("event: "):
            current["event"] = text[len("event: "):]
        elif text.startswith("data: "):
            current["data"] = json.loads(text[len("data: "):])
    return events


# @trace -> D-31, REQ-3, UC-3, sequence:create-group
def test_blank_group_name_shows_error_over_http(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        signup_response = sign_up(client, "Alice", "en")

        response = client.post("/groups", data={"name": "   "}, follow_redirects=False)
        page = html.unescape(response.text)

    assert signup_response.status_code == 303
    assert response.status_code == 400
    assert "Enter a group name of 1-50 characters." in page
    assert 'href="/groups/' not in page
    user_id = int(client.cookies.get("user_id"))
    assert controller.list_groups(user_id) == []


# @trace -> D-31, REQ-5, UC-5, sequence:send-message
def test_blank_message_shows_validation_hint(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        sign_up(client, "Alice", "en")
        group_response = create_group(client, "Team")
        group_id = group_id_from(group_response)

        response = client.post(
            f"/groups/{group_id}/messages",
            data={"text": "   "},
            follow_redirects=False,
        )
        location = response.headers["location"]
        view_response = client.get(f"/groups/{group_id}")
        page = html.unescape(view_response.text)

    assert group_response.status_code == 303
    assert response.status_code == 303
    assert location.startswith(f"/groups/{group_id}")
    assert "Message+text+must+be+1-2000+characters" in location
    assert view_response.status_code == 200
    assert 'data-message-id' not in page
    user_id = int(client.cookies.get("user_id"))
    assert controller.open_group(user_id, group_id) == []


# @trace -> CON-2, CON-3, D-25, REQ-1, UC-1, component:ChatUi, node:AppServer
def test_browser_facing_pages_are_served_without_installation(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        page_response = client.get("/")
        tags, options = parse_form_controls(page_response.text)
        signup_response = sign_up(client, "Alice", "en")

    assert page_response.status_code == 200
    input_fields = [attributes for tag, attributes in tags if tag == "input"]
    assert [field.get("name") for field in input_fields] == ["name"]
    language_selects = [
        attributes
        for tag, attributes in tags
        if tag == "select" and attributes.get("name") == "language"
    ]
    assert len(language_selects) == 1
    language_values = {option.get("value") for option in options}
    assert {"en", "de", "fr"}.issubset(language_values)
    assert not any(
        field.get("type", "").lower() in {"password", "email"}
        for field in input_fields
    )
    assert signup_response.status_code == 303
    assert signup_response.headers["location"] == "/groups"


# @trace -> D-30, D-5, REQ-4, REQ-9, UC-4, component:ChatUi, sequence:open-group
def test_conversation_view_shows_history_in_order(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        sign_up(client, "Alice", "en")
        group_response = create_group(client, "Team")
        group_id = group_id_from(group_response)
        first_response = client.post(
            f"/groups/{group_id}/messages",
            data={"text": "First message"},
            follow_redirects=False,
        )
        second_response = client.post(
            f"/groups/{group_id}/messages",
            data={"text": "Second message"},
            follow_redirects=False,
        )
        view_response = client.get(f"/groups/{group_id}")
        page = html.unescape(view_response.text)

    assert group_response.status_code == 303
    assert first_response.status_code == 303
    assert second_response.status_code == 303
    assert view_response.status_code == 200
    assert "Alice" in page
    first_index = page.find("First message")
    second_index = page.find("Second message")
    assert first_index != -1
    assert second_index != -1
    assert first_index < second_index


# @trace -> D-19, D-20, D-26, REQ-7, REQ-8, UC-4, UC-6, UC-7, sequence:receive-new-messages-live
def test_events_endpoint_streams_original_then_translation(tmp_path, monkeypatch):
    provider = RecordingTranslationProvider({("Hallo", "de", "en"): "Hello"})
    controller = make_controller(tmp_path, provider)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as sender_client, TestClient(web.app) as reader_client:
        sign_up(sender_client, "Sender", "de")
        sign_up(reader_client, "Reader", "en")
        group_response = create_group(sender_client, "Team")
        group_id = group_id_from(group_response)
        post_response = sender_client.post(
            f"/groups/{group_id}/messages",
            data={"text": "Hallo"},
            follow_redirects=False,
        )
        with reader_client.stream("GET", f"/groups/{group_id}/events") as response:
            content_type = response.headers["content-type"]
            events = collect_sse_events(response, ["message", "translation"])

    assert group_response.status_code == 303
    assert post_response.status_code == 303
    assert content_type.startswith("text/event-stream")
    assert [event["event"] for event in events[:2]] == ["message", "translation"]
    message_event = [event for event in events if event["event"] == "message"][0]
    translation_event = [event for event in events if event["event"] == "translation"][0]
    assert message_event["data"]["text"] == "Hallo"
    assert message_event["data"]["sender_name"] == "Sender"
    assert translation_event["data"]["text"] == "Hello"
    assert translation_event["data"]["id"] == message_event["data"]["id"]


# @trace -> D-12, D-35, REQ-11, REQ-12, REQ-4, UC-4, UC-8, component:ChatUi
def test_leave_group_removes_group_from_overview(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        sign_up(client, "Alice", "en")
        alpha_response = create_group(client, "Alpha")
        beta_response = create_group(client, "Beta")
        alpha_id = group_id_from(alpha_response)
        leave_response = client.post(f"/groups/{alpha_id}/leave", follow_redirects=False)
        first_view = client.get("/groups")
        first_page = html.unescape(first_view.text)
        second_view = client.get("/groups")
        second_page = html.unescape(second_view.text)

    assert alpha_response.status_code == 303
    assert beta_response.status_code == 303
    assert leave_response.status_code == 303
    assert first_view.status_code == 200
    assert "Beta" in first_page
    assert "Alpha" not in first_page
    assert second_view.status_code == 200
    assert "Beta" in second_page
    assert "Alpha" not in second_page


# @trace -> D-25, REQ-5, UC-5, sequence:send-message
def test_post_message_redirects_back_to_conversation(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        sign_up(client, "Alice", "en")
        group_response = create_group(client, "Team")
        group_id = group_id_from(group_response)
        response = client.post(
            f"/groups/{group_id}/messages",
            data={"text": "hello team"},
            follow_redirects=False,
        )
        view_response = client.get(response.headers["location"])
        page = html.unescape(view_response.text)

    assert group_response.status_code == 303
    assert response.status_code == 303
    assert response.headers["location"] == f"/groups/{group_id}"
    assert view_response.status_code == 200
    assert "hello team" in page


# @trace -> D-25, D-31, REQ-1, UC-1, sequence:sign-up
def test_signup_invalid_shows_error_and_creates_no_user(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        overview_response = client.get("/groups", follow_redirects=False)
        empty_response = client.post(
            "/signup",
            data={"name": "", "language": "en"},
            follow_redirects=False,
        )
        empty_page = html.unescape(empty_response.text)
        whitespace_response = client.post(
            "/signup",
            data={"name": "   ", "language": "en"},
            follow_redirects=False,
        )
        whitespace_page = html.unescape(whitespace_response.text)
        still_anonymous = client.get("/groups", follow_redirects=False)

    assert overview_response.status_code == 303
    assert overview_response.headers["location"] == "/"
    assert empty_response.status_code == 400
    assert "Enter a name of 1-50 characters and choose a language." in empty_page
    assert empty_response.cookies.get("user_id") is None
    assert client.cookies.get("user_id") is None
    assert whitespace_response.status_code == 400
    assert "Enter a name of 1-50 characters and choose a language." in whitespace_page
    assert whitespace_response.cookies.get("user_id") is None
    assert client.cookies.get("user_id") is None
    assert still_anonymous.status_code == 303
    assert still_anonymous.headers["location"] == "/"


# @trace -> CON-3, D-15, REQ-1, UC-1, component:ChatUi
def test_signup_page_has_no_password_or_email_fields(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        response = client.get("/")
        tags, options = parse_form_controls(response.text)

    assert response.status_code == 200
    input_fields = [attributes for tag, attributes in tags if tag == "input"]
    input_names = {field.get("name", "") for field in input_fields}
    assert "name" in input_names
    language_selects = [
        attributes
        for tag, attributes in tags
        if tag == "select" and attributes.get("name") == "language"
    ]
    assert len(language_selects) == 1
    language_values = {option.get("value", "") for option in options}
    assert {"en", "de", "fr"}.issubset(language_values)
    assert "password" not in input_names
    assert "email" not in input_names
    input_types = {field.get("type", "").lower() for field in input_fields}
    assert "password" not in input_types
    assert "email" not in input_types
    assert "verification" not in response.text.lower()


# @trace -> D-32, REQ-10, REQ-2, UC-1, UC-2, sequence:sign-up
def test_signup_sets_resume_cookie_and_redirects(tmp_path, monkeypatch):
    controller = make_controller(tmp_path)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as client:
        response = sign_up(client, "Alice", "fr")
        cookie = response.cookies.get("user_id")
        overview_response = client.get("/groups")
        overview_page = html.unescape(overview_response.text)

    assert response.status_code == 303
    assert response.headers["location"] == "/groups"
    assert cookie is not None
    assert cookie.isdigit()
    assert "Max-Age" in response.headers["set-cookie"]
    assert overview_response.status_code == 200
    assert "Alice" in overview_page
    resumed = controller.resume_session(int(cookie))
    assert resumed is not None
    assert resumed.name == "Alice"
    assert resumed.language == "fr"


# @trace -> CON-1, D-25, D-27, D-34, REQ-6, UC-7, node:AppServer
def test_translation_credentials_never_sent_to_browser(tmp_path, monkeypatch):
    sentinel = "SENTINEL_TRANSLATION_KEY_123"
    endpoint = "https://translation.invalid/secret-endpoint"
    monkeypatch.setenv("TRANSLATION_API_KEY", sentinel)
    monkeypatch.setenv("TRANSLATION_ENDPOINT", endpoint)
    monkeypatch.setenv("GROUP_CHAT_TRANSLATION_API_KEY", sentinel)
    monkeypatch.setenv("GROUP_CHAT_TRANSLATION_ENDPOINT", endpoint)
    monkeypatch.setattr(
        web,
        "build_controller",
        partial(build_product_controller, str(tmp_path / "chat.sqlite3")),
    )

    with TestClient(web.app) as client:
        index_response = client.get("/")
        signup_response = sign_up(client, "Alice", "en")
        group_response = create_group(client, "Team")
        group_id = group_id_from(group_response)
        overview_response = client.get("/groups")
        conversation_response = client.get(f"/groups/{group_id}")
        responses = [index_response, overview_response, conversation_response]

    assert signup_response.status_code == 303
    assert group_response.status_code == 303
    for response in responses:
        body = html.unescape(response.text)
        headers_blob = "\n".join(f"{key}: {value}" for key, value in response.headers.items())
        assert response.status_code == 200
        assert sentinel not in body
        assert sentinel not in headers_blob
        assert endpoint not in body
        assert endpoint not in headers_blob


# @trace -> D-2, D-23, D-25, REQ-11, REQ-6, REQ-9, UC-3, UC-4, UC-5, UC-7, sequence:read-messages-in-own-language
def test_two_users_share_translated_group_conversation(tmp_path, monkeypatch):
    provider = RecordingTranslationProvider({("Hallo", "de", "en"): "Hello"})
    controller = make_controller(tmp_path, provider)
    install_controller(monkeypatch, controller)

    with TestClient(web.app) as german_client, TestClient(web.app) as english_client:
        sign_up(german_client, "Greta", "de")
        sign_up(english_client, "Ellen", "en")
        group_response = create_group(german_client, "Team")
        group_id = group_id_from(group_response)
        post_response = german_client.post(
            f"/groups/{group_id}/messages",
            data={"text": "Hallo"},
            follow_redirects=False,
        )
        english_overview = english_client.get("/groups")
        english_overview_page = html.unescape(english_overview.text)
        english_view = english_client.get(f"/groups/{group_id}")
        english_view_page = html.unescape(english_view.text)
        with english_client.stream("GET", f"/groups/{group_id}/events") as response:
            events = collect_sse_events(response, ["message", "translation"])
        german_view = german_client.get(f"/groups/{group_id}")
        german_page = html.unescape(german_view.text)

    assert group_response.status_code == 303
    assert post_response.status_code == 303
    assert english_overview.status_code == 200
    assert "Team" in english_overview_page
    assert english_view.status_code == 200
    assert "Hallo" in english_view_page
    translation_event = [event for event in events if event["event"] == "translation"][0]
    assert translation_event["data"]["text"] == "Hello"
    assert german_view.status_code == 200
    assert "Hallo" in german_page
    assert "Hello" not in german_page
