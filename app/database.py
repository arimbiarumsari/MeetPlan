"""SQLite persistence for the integrated MeetPlan MVP."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    organizer_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    duration_minutes INTEGER NOT NULL DEFAULT 60 CHECK(duration_minutes > 0),
    final_time TEXT,
    final_location TEXT,
    final_activity TEXT,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK(status IN ('draft', 'active', 'finalized', 'cancelled')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_members (
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'invited'
        CHECK(status IN ('invited', 'joined', 'declined')),
    joined_at TEXT,
    PRIMARY KEY(event_id, user_id)
);

CREATE TABLE IF NOT EXISTS availability (
    availability_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    slot TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('available', 'tentative', 'busy')),
    updated_at TEXT NOT NULL,
    UNIQUE(event_id, user_id, slot)
);

CREATE TABLE IF NOT EXISTS time_candidates (
    candidate_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    slot TEXT NOT NULL,
    score REAL NOT NULL,
    available_count INTEGER NOT NULL,
    tentative_count INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK(status IN ('proposed', 'selected', 'rejected')),
    UNIQUE(event_id, slot)
);

CREATE TABLE IF NOT EXISTS polls (
    poll_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    poll_type TEXT NOT NULL CHECK(poll_type IN ('location', 'activity', 'time')),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'closed')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS poll_options (
    option_id TEXT PRIMARY KEY,
    poll_id TEXT NOT NULL REFERENCES polls(poll_id) ON DELETE CASCADE,
    label TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS votes (
    poll_id TEXT NOT NULL REFERENCES polls(poll_id) ON DELETE CASCADE,
    option_id TEXT NOT NULL REFERENCES poll_options(option_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    voted_at TEXT NOT NULL,
    PRIMARY KEY(poll_id, user_id)
);

CREATE TABLE IF NOT EXISTS cancel_requests (
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    is_cancel INTEGER NOT NULL CHECK(is_cancel IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(event_id, user_id)
);

CREATE TABLE IF NOT EXISTS selected_places (
    event_id TEXT PRIMARY KEY REFERENCES events(event_id) ON DELETE CASCADE,
    osm_id TEXT NOT NULL,
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    map_url TEXT NOT NULL,
    selected_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_organizer ON events(organizer_id);
CREATE INDEX IF NOT EXISTS idx_members_user ON event_members(user_id);
CREATE INDEX IF NOT EXISTS idx_availability_event ON availability(event_id);
CREATE INDEX IF NOT EXISTS idx_candidates_event ON time_candidates(event_id);
CREATE INDEX IF NOT EXISTS idx_polls_event ON polls(event_id);

CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_event ON messages(event_id, message_id);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('invite', 'cancelled', 'chat')),
    actor_name TEXT NOT NULL DEFAULT '',
    message_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, read_at, notification_id);
"""


def database_path() -> Path:
    return Path(os.getenv("MEETPLAN_DB", "data/meetplan.db"))


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def transaction():
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def migrate_poll_types() -> None:
    """Older databases only allow location/activity polls; rebuild the table once to allow time polls.

    SQLite cannot alter a CHECK constraint, so this follows the documented table rebuild with
    foreign keys disabled. Existing polls, options and votes are preserved.
    """
    path = database_path()
    if not path.exists():
        return
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        row = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'polls'").fetchone()
        if not row or "'time'" in row[0]:
            return
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                """CREATE TABLE polls_new (
                    poll_id TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    poll_type TEXT NOT NULL CHECK(poll_type IN ('location', 'activity', 'time')),
                    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'closed')),
                    created_at TEXT NOT NULL
                )"""
            )
            connection.execute("INSERT INTO polls_new SELECT poll_id, event_id, title, poll_type, status, created_at FROM polls")
            connection.execute("DROP TABLE polls")
            connection.execute("ALTER TABLE polls_new RENAME TO polls")
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()


def initialize() -> None:
    migrate_poll_types()
    with transaction() as connection:
        connection.executescript(SCHEMA)
        columns = {row[1] for row in connection.execute('PRAGMA table_info(availability)')}
        if 'end_slot' not in columns:
            connection.execute('ALTER TABLE availability ADD COLUMN end_slot TEXT')

