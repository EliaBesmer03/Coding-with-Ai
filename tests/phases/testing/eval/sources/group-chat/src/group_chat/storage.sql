-- @trace -> REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, UC-1, UC-2, UC-3, UC-4, UC-5, D-14, D-15
-- Storage schema: durable users, language preferences, groups, memberships,
-- and immutable original message history using SQLite in WAL mode.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

-- @trace -> class:User, UC-1, REQ-1
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    language TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_users_name ON users (name);

-- @trace -> class:Group, UC-2, UC-3, REQ-2, REQ-3, D-3
CREATE TABLE IF NOT EXISTS groups (
    group_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- @trace -> class:Group, UC-2, UC-3, REQ-2, REQ-3, D-3
CREATE TABLE IF NOT EXISTS memberships (
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    joined_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (group_id, user_id),
    FOREIGN KEY (group_id) REFERENCES groups (group_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_memberships_user ON memberships (user_id);

-- @trace -> class:Message, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7, D-15
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    source_language TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (group_id) REFERENCES groups (group_id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_messages_group_chronology ON messages (group_id, message_id);
CREATE INDEX IF NOT EXISTS idx_messages_group_created ON messages (group_id, created_at, message_id);

-- @trace -> class:Message, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7, D-15
CREATE TRIGGER IF NOT EXISTS messages_immutable_update
BEFORE UPDATE ON messages
BEGIN
    SELECT RAISE(ABORT, 'messages are immutable');
END;

-- @trace -> class:Message, UC-4, UC-5, REQ-4, REQ-5, REQ-6, REQ-7, D-15
CREATE TRIGGER IF NOT EXISTS messages_immutable_delete
BEFORE DELETE ON messages
BEGIN
    SELECT RAISE(ABORT, 'messages are immutable');
END;
