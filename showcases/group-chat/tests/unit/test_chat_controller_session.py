"""Unit tests for ChatController session resume behaviour."""

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class _StubTranslationProvider(TranslationProvider):
    """Deterministic translation provider that never contacts the network."""

    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        return None


def _build_controller(tmp_path) -> ChatController:
    user_repository = UserRepository(str(tmp_path / "users.db"))
    group_repository = GroupRepository(str(tmp_path / "groups.db"))
    message_repository = MessageRepository(str(tmp_path / "messages.db"))
    translation_service = TranslationService(_StubTranslationProvider())
    realtime_hub = RealtimeHub()
    return ChatController(
        user_repository,
        group_repository,
        message_repository,
        translation_service,
        realtime_hub,
        ["de", "en", "fr", "es", "it"],
    )


# @trace -> D-1, D-32, REQ-10, REQ-2, UC-2, sequence:resume-session
def test_resume_session_returns_same_name_and_language(tmp_path):
    # arrange
    controller = _build_controller(tmp_path)
    signed_up_user = controller.sign_up("Mia", "en")
    assert signed_up_user is not None
    stored_user_id = signed_up_user.id

    # act
    resumed_user = controller.resume_session(stored_user_id)

    # assert
    assert resumed_user is not None
    assert resumed_user.id == stored_user_id
    assert resumed_user.name == "Mia"
    assert resumed_user.language == "en"


# @trace -> D-32, REQ-2, UC-2, sequence:resume-session
def test_resume_session_unknown_id_returns_none(tmp_path):
    # arrange
    controller = _build_controller(tmp_path)

    # act
    resumed_user = controller.resume_session(4711)

    # assert
    assert resumed_user is None
