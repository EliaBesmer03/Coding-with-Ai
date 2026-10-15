import pytest

from todo.repository import InMemoryTaskRepository
from todo.service import TaskService


# @trace -> UC-1, REQ-1
def test_add_task() -> None:
    service = TaskService(InMemoryTaskRepository())
    task = service.add("Buy milk")
    assert task.title == "Buy milk"
    assert service.count == 1


# @trace -> REQ-1
def test_empty_title_is_rejected() -> None:
    with pytest.raises(ValueError):
        TaskService(InMemoryTaskRepository()).add("   ")


# @trace -> UC-2, REQ-2
def test_complete_task() -> None:
    service = TaskService(InMemoryTaskRepository())
    service.add("Buy milk")
    assert service.complete(1).done is True


@pytest.mark.parametrize(("text", "expected"), [("Buy Milk", "buy-milk"), ("a  b", "a-b")])
def test_normalise(text: str, expected: str) -> None:
    assert TaskService.normalise(text) == expected
