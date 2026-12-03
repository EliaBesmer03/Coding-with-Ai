"""Unit tests for the sign-up behaviour of the ChatController."""

from __future__ import annotations

import pytest

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class _PassThroughProvider(TranslationProvider):
    """Deterministic stand-in for the external translation boundary."""

    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        return text


NAME_50_CHARS = "a" * 50
NAME_51_CHARS = "a" * 51


def build_controller(tmp_path, supported_languages=None) -> ChatController:
    return ChatController(
        UserRepository(str(tmp_path / "users.db")),
        GroupRepository(str(tmp_path / "groups.db")),
        MessageRepository(str(tmp_path / "messages.db")),
        TranslationService(_PassThroughProvider()),
        RealtimeHub(),
        supported_languages,
    )


@pytest.fixture
def controller(tmp_path):
    return build_controller(tmp_path)


# @trace -> D-15, D-6, D-7, REQ-1, REQ-10, UC-1, sequence:sign-up
def test_sign_up_creates_user_with_assigned_id(controller):
    # arrange
    name = "Jonas"
    language = "de"

    # act
    user = controller.sign_up(name, language)

    # assert
    assert user is not None
    assert user.name == "Jonas"
    assert user.language == "de"
    assert isinstance(user.id, int)
    assert user.id > 0
    resumed = controller.resume_session(user.id)
    assert resumed is not None
    assert resumed.id == user.id
    assert resumed.name == "Jonas"
    assert resumed.language == "de"


# @trace -> D-16, D-31, REQ-1, UC-1, sequence:sign-up
def test_sign_up_rejects_blank_name(controller):
    # arrange
    empty_name = ""
    whitespace_name = "   "

    # act
    empty_result = controller.sign_up(empty_name, "en")
    whitespace_result = controller.sign_up(whitespace_name, "en")

    # assert
    assert empty_result is None
    assert whitespace_result is None
    assert controller.resume_session(1) is None
    assert controller.resume_session(2) is None


# @trace -> D-16, REQ-1, UC-1, sequence:sign-up
def test_sign_up_rejects_missing_or_unknown_language(tmp_path):
    # arrange
    controller = build_controller(tmp_path, ["en", "de", "fr"])

    # act
    missing_language = controller.sign_up("Nina", "")
    unoffered_language = controller.sign_up("Nina", "xx")

    # assert
    assert missing_language is None
    assert unoffered_language is None
    assert controller.resume_session(1) is None
    assert controller.resume_session(2) is None


# @trace -> D-16, D-31, REQ-1, UC-1, sequence:sign-up
def test_sign_up_rejects_name_over_50_chars(controller):
    # arrange
    too_long_name = NAME_51_CHARS
    accepted_name = NAME_50_CHARS

    # act
    too_long = controller.sign_up(too_long_name, "en")
    accepted = controller.sign_up(accepted_name, "en")

    # assert
    assert too_long is None
    assert accepted is not None
    assert accepted.name == NAME_50_CHARS
    assert accepted.language == "en"
    assert accepted.id > 0
    assert controller.resume_session(accepted.id) is not None


# @trace -> D-15, REQ-1, UC-1, UC-2, sequence:resume-session, sequence:sign-up
def test_sign_up_trims_and_stores_language(controller):
    # arrange
    raw_name = "  Sara  "
    language = "fr"

    # act
    user = controller.sign_up(raw_name, language)

    # assert
    assert user is not None
    assert user.name == "Sara"
    assert user.language == "fr"
    resumed = controller.resume_session(user.id)
    assert resumed is not None
    assert resumed.name == "Sara"
    assert resumed.language == "fr"


# @trace -> D-15, D-6, REQ-10, UC-1, sequence:sign-up
def test_two_users_same_display_name_get_distinct_ids(controller):
    # arrange
    display_name = "Alex"
    language = "en"

    # act
    first_user = controller.sign_up(display_name, language)
    second_user = controller.sign_up(display_name, language)

    # assert
    assert first_user is not None
    assert second_user is not None
    assert first_user.name == "Alex"
    assert second_user.name == "Alex"
    assert first_user.id != second_user.id
    assert first_user.id > 0
    assert second_user.id > 0
    first_resumed = controller.resume_session(first_user.id)
    second_resumed = controller.resume_session(second_user.id)
    assert first_resumed is not None
    assert second_resumed is not None
    assert first_resumed.id == first_user.id
    assert second_resumed.id == second_user.id
    assert first_resumed.name == "Alex"
    assert second_resumed.name == "Alex"
