"""The SQLite connection, the table definitions and a lock shared by all repositories."""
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
-- Memory that belongs to a person (scope 'user', key '') or to a named
-- project of one owner (scope 'project', key = lower-cased project name).
CREATE TABLE IF NOT EXISTS scoped_memory (
  id TEXT PRIMARY KEY, scope TEXT, owner_id TEXT, key TEXT, text TEXT,
  source TEXT, run_id TEXT, created REAL
);
CREATE INDEX IF NOT EXISTS ix_scoped_memory ON scoped_memory(scope, owner_id, key, created);
CREATE TABLE IF NOT EXISTS memory_prefs (user_id TEXT PRIMARY KEY, user_enabled INTEGER DEFAULT 1);
-- Admin changes and additions over the built-in model list.
CREATE TABLE IF NOT EXISTS model_catalogue (
  provider TEXT NOT NULL, model TEXT NOT NULL, label TEXT,
  price_in REAL, price_out REAL, quality INTEGER, enabled INTEGER,
  PRIMARY KEY (provider, model)
);
-- One Telegram bot per team: token, paired chats, polling position.
CREATE TABLE IF NOT EXISTS telegram_link (
  team_id TEXT PRIMARY KEY, token TEXT NOT NULL, bot TEXT, enabled INTEGER DEFAULT 1,
  chats TEXT DEFAULT '[]', offset INTEGER DEFAULT 0, pair_hash TEXT, pair_expires REAL,
  last_error TEXT DEFAULT '', updated REAL
);
-- One Facebook Page per team (Messenger Platform): credentials, linked people.
CREATE TABLE IF NOT EXISTS messenger_link (
  team_id TEXT PRIMARY KEY, page_id TEXT NOT NULL, token TEXT NOT NULL, app_secret TEXT NOT NULL,
  verify_token TEXT NOT NULL, display TEXT, enabled INTEGER DEFAULT 1, people TEXT DEFAULT '[]',
  seen TEXT DEFAULT '[]', pair_hash TEXT, pair_expires REAL, last_error TEXT DEFAULT '', updated REAL
);
-- One Telegram "builder" bot per account: chat to build and run teams.
CREATE TABLE IF NOT EXISTS builder_bot (
  user_id TEXT PRIMARY KEY, token TEXT NOT NULL, bot TEXT, enabled INTEGER DEFAULT 1,
  chats TEXT DEFAULT '[]', offset INTEGER DEFAULT 0, pair_hash TEXT, pair_expires REAL,
  last_error TEXT DEFAULT '', updated REAL
);
CREATE TABLE IF NOT EXISTS run_feedback (
  run_id TEXT PRIMARY KEY, team_id TEXT, user_id TEXT,
  rating INTEGER, comment TEXT, created REAL
);
CREATE INDEX IF NOT EXISTS ix_feedback_team ON run_feedback(team_id, created);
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
-- Short notes a team keeps between runs: things the owner told it to
-- remember, and lasting facts the supervisor chose to keep. Plain text, one
-- row per note, so the owner can read, fix or delete each one.
CREATE TABLE IF NOT EXISTS team_memory (
  id TEXT PRIMARY KEY, team_id TEXT, text TEXT, source TEXT,
  run_id TEXT, created REAL
);
CREATE INDEX IF NOT EXISTS ix_memory_team ON team_memory(team_id, created);
-- Team knowledge base: documents the owner gave a team, cut into passages the
-- team's agents can search. The search index itself (kb_fts) is created by
-- features/knowledge/repository.py, because not every SQLite build has FTS5.
CREATE TABLE IF NOT EXISTS kb_docs (
  id TEXT PRIMARY KEY, team_id TEXT, title TEXT, source TEXT, kind TEXT,
  bytes INTEGER, chunks INTEGER, warnings TEXT, created REAL
);
CREATE INDEX IF NOT EXISTS ix_kbdocs_team ON kb_docs(team_id);
CREATE TABLE IF NOT EXISTS kb_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, team_id TEXT,
  ord INTEGER, section TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS ix_kbchunks_doc ON kb_chunks(doc_id);
CREATE INDEX IF NOT EXISTS ix_kbchunks_team ON kb_chunks(team_id);
-- Human approval gate: a run that reaches an agent marked "needs approval"
-- writes a pending row here and waits for the owner to decide. On disk so a
-- decision made from another tab or device is seen by the waiting run.
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, run_id TEXT, agent TEXT, instruction TEXT,
  status TEXT, note TEXT, edited TEXT, created REAL, decided REAL
);
CREATE INDEX IF NOT EXISTS ix_approvals_run ON approvals(run_id);
-- Who changed what, and when. Written for every change made through the API.
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, user_id TEXT, username TEXT,
  team_id TEXT, action TEXT, target TEXT, detail TEXT, status INTEGER, ip TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_team ON audit_log(team_id, id);
CREATE INDEX IF NOT EXISTS ix_audit_user ON audit_log(user_id, id);
-- People a team is shared with, and what they may do: viewer (read) or
-- operator (run, cancel and approve). The owner is the teams.user_id column.
CREATE TABLE IF NOT EXISTS team_members (
  team_id TEXT, user_id TEXT, role TEXT, added_by TEXT, created REAL,
  PRIMARY KEY (team_id, user_id)
);
-- Team test suites. A snapshot of the team's agent setup is kept whenever it
-- changes (so a bad edit can be rolled back and a test score can say which
-- setup earned it); test cases are saved messages with pass criteria; a test
-- run is one pass over a team's cases, with its results as JSON.
CREATE TABLE IF NOT EXISTS team_versions (
  id TEXT PRIMARY KEY, team_id TEXT, version INTEGER, spec TEXT,
  created REAL, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_versions_team ON team_versions(team_id, version);
CREATE TABLE IF NOT EXISTS test_cases (
  id TEXT PRIMARY KEY, team_id TEXT, name TEXT, message TEXT,
  criteria TEXT, attempts INTEGER, created REAL
);
CREATE INDEX IF NOT EXISTS ix_cases_team ON test_cases(team_id);
CREATE TABLE IF NOT EXISTS test_runs (
  id TEXT PRIMARY KEY, team_id TEXT, version INTEGER, status TEXT,
  started REAL, finished REAL, summary TEXT, results TEXT
);
CREATE INDEX IF NOT EXISTS ix_testruns_team ON test_runs(team_id, started);
-- External tool servers (MCP) a user has connected. `tools` is the list the
-- server reported the last time it was refreshed, each with an enabled flag.
CREATE TABLE IF NOT EXISTS mcp_servers (
  id TEXT PRIMARY KEY, user_id TEXT, name TEXT, url TEXT,
  header_name TEXT DEFAULT '', header_value TEXT DEFAULT '',
  tools TEXT DEFAULT '[]', refreshed REAL DEFAULT 0,
  last_error TEXT DEFAULT '', created REAL
);
CREATE INDEX IF NOT EXISTS ix_mcp_user ON mcp_servers(user_id);
-- A person's voiceprint, for "answer only me". Only vectors are kept, never
-- the recordings. `vectors` is the enrolment samples as packed float32
-- (samples x dim); the voiceprint is their average.
CREATE TABLE IF NOT EXISTS voiceprints (
  user_id TEXT PRIMARY KEY, model TEXT, dim INTEGER, samples INTEGER,
  vectors BLOB, strictness TEXT DEFAULT 'normal', created REAL, updated REAL
);
-- Failed sign-in attempts, kept per bucket (a username, or an address).
-- On disk rather than in memory so a restart is not a way to clear a
-- lockout, and so the admin can see that one happened at all.
CREATE TABLE IF NOT EXISTS login_fails (
  bucket TEXT PRIMARY KEY, kind TEXT, fails INTEGER,
  first_at REAL, last_at REAL, locked_until REAL
);
"""

_MIGRATIONS = [
    "ALTER TABLE sessions ADD COLUMN user_id TEXT",
    "ALTER TABLE teams ADD COLUMN user_id TEXT",
    "ALTER TABLE teams ADD COLUMN last_scheduled_run REAL DEFAULT 0",
    "ALTER TABLE teams ADD COLUMN webhook_enabled INTEGER DEFAULT 0",
    "ALTER TABLE teams ADD COLUMN webhook_token_hash TEXT",
    "ALTER TABLE teams ADD COLUMN webhook_message TEXT DEFAULT ''",
    "ALTER TABLE teams ADD COLUMN delivery_url TEXT DEFAULT ''",
    "ALTER TABLE teams ADD COLUMN delivery_secret TEXT",
    "ALTER TABLE teams ADD COLUMN delivery_last TEXT DEFAULT ''",
    "ALTER TABLE teams ADD COLUMN approval_agents TEXT DEFAULT ''",
    "ALTER TABLE teams ADD COLUMN active INTEGER DEFAULT 1",
    "ALTER TABLE runs ADD COLUMN source TEXT DEFAULT 'manual'",
    "ALTER TABLE runs ADD COLUMN replay_of TEXT",
    "ALTER TABLE runs ADD COLUMN spec_version INTEGER",
    "ALTER TABLE teams ADD COLUMN memory_enabled INTEGER DEFAULT 1",
    "ALTER TABLE teams ADD COLUMN tests_schedule TEXT DEFAULT ''",
    "ALTER TABLE teams ADD COLUMN tests_last_run REAL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0",
    "ALTER TABLE run_feedback ADD COLUMN status TEXT DEFAULT 'approved'",
    "ALTER TABLE run_feedback ADD COLUMN reviewed REAL",
    "ALTER TABLE users ADD COLUMN allowed_toolsets TEXT",
    "ALTER TABLE runs ADD COLUMN user_id TEXT",
    "ALTER TABLE runs ADD COLUMN status TEXT",
    "ALTER TABLE runs ADD COLUMN agent_calls INTEGER DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN cancel_requested INTEGER DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN stop_reason TEXT",
    "ALTER TABLE runs ADD COLUMN input_tokens INTEGER DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN output_tokens INTEGER DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN cache_read_tokens INTEGER DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN estimated_cost_usd REAL DEFAULT 0",
    "ALTER TABLE runs ADD COLUMN cost_status TEXT",
    "ALTER TABLE auth_sessions ADD COLUMN last_used REAL",
    "ALTER TABLE auth_sessions ADD COLUMN agent TEXT",
    "ALTER TABLE auth_sessions ADD COLUMN ip TEXT",
    "ALTER TABLE teams ADD COLUMN project TEXT DEFAULT ''",
    "ALTER TABLE mcp_servers ADD COLUMN kind TEXT DEFAULT 'mcp'",
]


def _connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


LOCK = threading.RLock()


class _SafeDB:
    """One shared connection used from many request threads.

    Python's commit() checks "is a transaction open?" and then sends COMMIT; a
    second thread committing in between makes the first fail with "cannot
    commit - no transaction is active" (a 500 on, say, opening a session).
    Every statement and commit now takes the same re-entrant lock the
    repositories already use, so each one finishes before the next starts.
    """

    _LOCKED = ("execute", "executemany", "executescript", "commit", "rollback")

    def __init__(self, conn: sqlite3.Connection) -> None:
        object.__setattr__(self, "_c", conn)

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if name in self._LOCKED:
            def locked(*a, **k):
                with LOCK:
                    return attr(*a, **k)
            return locked
        return attr

    def __setattr__(self, name, value):
        setattr(self._c, name, value)

    def __enter__(self):
        LOCK.acquire()
        self._c.__enter__()
        return self

    def __exit__(self, *exc):
        try:
            return self._c.__exit__(*exc)
        finally:
            LOCK.release()


DB = _SafeDB(_connect())

DB.executescript(_SCHEMA)
for _stmt in _MIGRATIONS:
    try:
        DB.execute(_stmt)
    except sqlite3.OperationalError:
        pass
DB.commit()


def nid() -> str:

    return uuid.uuid4().hex[:12]
