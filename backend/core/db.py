"""The one SQLite connection, its schema, and its write lock.

Every feature keeps its own queries in its own `repository.py`; this module
owns nothing but the connection they share and the tables they live in. The
schema is in one place on purpose: a table is usually read by the feature
that owns it and joined by the admin view, so splitting the DDL per feature
would hide those joins rather than explain them.
"""
from __future__ import annotations

import sqlite3
import threading
import uuid

from ..config import DB_PATH

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, created REAL, messages TEXT
);
CREATE TABLE IF NOT EXISTS specs (
  id TEXT PRIMARY KEY, session_id TEXT, version INTEGER, spec TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS teams (
  id TEXT PRIMARY KEY, session_id TEXT, name TEXT, spec TEXT,
  runtime TEXT, runtime_ref TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, team_id TEXT, message TEXT, answer TEXT,
  created REAL, finished REAL
);
CREATE TABLE IF NOT EXISTS trace (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL,
  agent TEXT, kind TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, username TEXT UNIQUE, pwd TEXT,
  created REAL, last_login REAL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT, created REAL, expires REAL,
  last_used REAL, agent TEXT, ip TEXT
);
CREATE INDEX IF NOT EXISTS ix_auth_user ON auth_sessions(user_id);
-- One row per piece of work a team finished. A run that dies part-way can be
-- resumed from these instead of paying for the same agent calls twice. The
-- key is a hash of (agent, instruction), so a retry that asks the same agent
-- for the same thing is recognised, and a retry that asks something new is
-- not.
CREATE TABLE IF NOT EXISTS run_steps (
  run_id TEXT, step_key TEXT, agent TEXT, instruction TEXT,
  result TEXT, created REAL,
  PRIMARY KEY (run_id, step_key)
);
CREATE INDEX IF NOT EXISTS ix_steps_run ON run_steps(run_id);
-- Failed sign-in attempts, kept per bucket (a username, or an address).
-- On disk rather than in memory so a restart is not a way to clear a
-- lockout, and so the admin can see that one happened at all.
CREATE TABLE IF NOT EXISTS login_fails (
  bucket TEXT PRIMARY KEY, kind TEXT, fails INTEGER,
  first_at REAL, last_at REAL, locked_until REAL
);
"""

# Added after the first release: widen existing tables in place.
_MIGRATIONS = [
    "ALTER TABLE sessions ADD COLUMN user_id TEXT",
    "ALTER TABLE teams ADD COLUMN user_id TEXT",
    "ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0",
    "ALTER TABLE users ADD COLUMN allowed_toolsets TEXT",
    "ALTER TABLE runs ADD COLUMN user_id TEXT",
    "ALTER TABLE runs ADD COLUMN status TEXT",
    "ALTER TABLE runs ADD COLUMN agent_calls INTEGER DEFAULT 0",
    "ALTER TABLE auth_sessions ADD COLUMN last_used REAL",
    "ALTER TABLE auth_sessions ADD COLUMN agent TEXT",
    "ALTER TABLE auth_sessions ADD COLUMN ip TEXT",
]


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


# Workers run concurrently, so several threads commit on this one connection.
# sqlite3 is built serialized, but two interleaved write+commit pairs can still
# raise under contention; this makes each write atomic from Python's side.
LOCK = threading.RLock()

DB = _connect()
DB.executescript(_SCHEMA)
for _stmt in _MIGRATIONS:
    try:
        DB.execute(_stmt)
    except sqlite3.OperationalError:
        pass  # column already present
DB.commit()


def nid() -> str:
    """A short id. Unique enough for one instance, short enough to read out."""
    return uuid.uuid4().hex[:12]
