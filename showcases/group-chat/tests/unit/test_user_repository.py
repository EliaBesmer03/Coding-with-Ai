from group_chat.chat_service.user import User
from group_chat.chat_service.user_repository import UserRepository


# @trace -> D-35, REQ-10, REQ-12, UC-8, class:UserRepository
def test_mark_left_records_group_on_user(tmp_path):
    # Arrange
    repository = UserRepository(str(tmp_path / "users.db"))
    first_user = User("Alex", "en")
    second_user = User("Alex", "en")
    stored_first = repository.add(first_user)
    stored_second = repository.add(second_user)
    first_user_id = stored_first.id
    second_user_id = stored_second.id

    # Act
    marked_user = repository.mark_left(first_user_id, 42)
    fetched_first = repository.get(first_user_id)
    fetched_second = repository.get(second_user_id)

    # Assert
    assert first_user_id != second_user_id
    assert marked_user is not None
    assert marked_user.left_group_ids == {42}
    assert fetched_first is not None
    assert fetched_first.id == first_user_id
    assert fetched_first.left_group_ids == {42}
    assert fetched_first.name == "Alex"
    assert fetched_second is not None
    assert fetched_second.id == second_user_id
    assert fetched_second.left_group_ids == set()
    assert fetched_second.name == "Alex"
    assert fetched_second.language == "en"
