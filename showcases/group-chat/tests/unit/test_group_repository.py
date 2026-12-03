"""Unit tests for the SQLite-backed GroupRepository."""
from group_chat.domain.entities import Group
from group_chat.storage.repositories import GroupRepository


# @trace -> D-7, REQ-3, UC-3, class:GroupRepository
def test_group_add_assigns_id_and_get_returns_group(tmp_path):
    # arrange
    repository = GroupRepository(str(tmp_path / "groups.db"))
    group = Group("Design")

    # act
    stored = repository.add(group)
    fetched = repository.get(stored.id)

    # assert
    assert stored.name == "Design"
    assert stored.id > 0
    assert fetched is not None
    assert fetched.id == stored.id
    assert fetched.name == "Design"


# @trace -> D-33, REQ-11, UC-4, class:GroupRepository
def test_list_all_returns_every_group(tmp_path):
    # arrange
    repository = GroupRepository(str(tmp_path / "groups.db"))
    repository.add(Group("Alpha"))
    repository.add(Group("Beta"))
    repository.add(Group("Gamma"))

    # act
    groups = repository.list_all()

    # assert
    assert len(groups) == 3
    assert {group.name for group in groups} == {"Alpha", "Beta", "Gamma"}
