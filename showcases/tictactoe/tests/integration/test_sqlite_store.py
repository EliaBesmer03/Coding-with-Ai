from tictactoe.service.sqlite_store import SqliteStore


# @trace -> CON-4, D-16, REQ-11, UC-6, class:SqliteStore, node:AppContainer
def test_ensure_schema_creates_file_and_table(tmp_path):
    # Arrange
    db_path = tmp_path / "volume" / "tictactoe.db"

    # Act
    store = SqliteStore(str(db_path))
    unknown = store.get_item("unknown", "browser-a")
    store.set_item("score", "7", "browser-a")
    stored = store.get_item("score", "browser-a")

    # Assert
    assert db_path.is_file()
    assert unknown is None
    assert stored == "7"


# @trace -> CON-4, D-14, D-7, REQ-11, UC-6, UC-7, class:SqliteStore
def test_items_scoped_by_identifier(tmp_path):
    # Arrange
    store = SqliteStore(str(tmp_path / "tictactoe.db"))

    # Act
    store.set_item("score", "a", "browser-a")
    store.set_item("score", "b", "browser-b")

    # Assert
    score_a = store.get_item("score", "browser-a")
    score_b = store.get_item("score", "browser-b")
    score_unknown = store.get_item("score", "browser-c")
    assert score_a == "a"
    assert score_b == "b"
    assert score_unknown is None


# @trace -> CON-4, D-13, REQ-12, UC-6, class:SqliteStore
def test_remove_item_deletes_only_matching_row(tmp_path):
    # Arrange
    store = SqliteStore(str(tmp_path / "tictactoe.db"))
    store.set_item("game", "unfinished-game", "browser-a")
    store.set_item("game", "unfinished-game", "browser-b")

    # Act
    store.remove_item("game", "browser-a")

    # Assert
    removed = store.get_item("game", "browser-a")
    remaining = store.get_item("game", "browser-b")
    assert removed is None
    assert remaining == "unfinished-game"
