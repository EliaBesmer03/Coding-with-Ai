import pytest

from group_chat.chat_service.controller import ChatController
from group_chat.chat_service.user_repository import UserRepository
from group_chat.realtime.hub import RealtimeHub
from group_chat.storage.repositories import GroupRepository, MessageRepository
from group_chat.translation.provider import TranslationProvider
from group_chat.translation.service import TranslationService


class RecordingTranslationProvider(TranslationProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def translate(self, text: str, source_language: str, target_language: str) -> str | None:
        self.calls.append((text, source_language, target_language))
        return "Bonjour le monde"


# @trace -> D-1, D-32, REQ-10, REQ-2, REQ-6, UC-2, UC-7, sequence:resume-session
def test_session_resumes_with_same_identity_after_reload(tmp_path):
    # arrange
    provider = RecordingTranslationProvider()
    controller = ChatController(
        UserRepository(str(tmp_path / "users.db")),
        GroupRepository(str(tmp_path / "groups.db")),
        MessageRepository(str(tmp_path / "messages.db")),
        TranslationService(provider),
        RealtimeHub(),
        ["de", "en", "fr"],
    )
    sender = controller.sign_up("Anna", "de")
    reader = controller.sign_up("Marie", "fr")
    assert sender is not None
    assert reader is not None
    group = controller.create_group(sender.id, "Reise")
    assert group is not None
    message = controller.send_message(sender.id, group.id, "Hallo Welt")
    assert message is not None
    stored_user_id = reader.id

    # act
    resumed_user = controller.resume_session(stored_user_id)
    translated_text = controller.translate_message(message.id, stored_user_id)

    # assert
    assert resumed_user is not None
    assert resumed_user.id == stored_user_id
    assert resumed_user.name == "Marie"
    assert resumed_user.language == "fr"
    assert translated_text == "Bonjour le monde"
    assert provider.calls == [("Hallo Welt", "de", "fr")]
