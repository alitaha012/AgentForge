"""Every setting the app reads from the environment, in one place.

Scattered `os.getenv` calls make it impossible to answer "what can I
configure?" without reading the whole codebase. A module can still read its
own variable where that is clearer, but anything another feature might care
about is named here.
"""
from __future__ import annotations

import os
from pathlib import Path


def int_env(name: str, default: int) -> int:
    """An integer setting, falling back to the default if it is not a number."""
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def bool_env(name: str, default: bool = False) -> bool:
    """A yes/no setting. "1", "true", "yes" and "on" all mean yes."""
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def str_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def list_env(name: str, default: str = "") -> list:
    """A comma-separated setting, with blanks dropped."""
    return [p.strip() for p in os.getenv(name, default).split(",") if p.strip()]


# ---------------------------------------------------------------- where things live
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATA_DIR = PROJECT_ROOT / "data"

DB_PATH = os.getenv("AGENTFORGE_DB", str(PROJECT_ROOT / "backend" / "agentforge.db"))
TEAMS_DIR = Path(os.getenv("AGENTFORGE_TEAMS_DIR", str(PROJECT_ROOT / "teams")))
SECRETS_DIR = Path(os.getenv("AGENTFORGE_SECRETS_DIR",
                             str(PROJECT_ROOT / ".secrets")))

# ---------------------------------------------------------------- http
COOKIE_NAME = "agentforge_session"
ALLOW_ORIGINS = list_env("AGENTFORGE_ALLOW_ORIGINS",
                         "http://127.0.0.1:8000,http://localhost:8000")
COOKIE_SECURE = bool_env("AGENTFORGE_COOKIE_SECURE", False)
TRUST_PROXY = bool_env("AGENTFORGE_TRUST_PROXY", False)

# ---------------------------------------------------------------- limits
SESSION_TTL_DAYS = int_env("AGENTFORGE_SESSION_TTL_DAYS", 30)
UPLOAD_MAX_MB = int_env("AGENTFORGE_UPLOAD_MAX_MB", 25)
WORKSPACE_MAX_MB = int_env("AGENTFORGE_WORKSPACE_MAX_MB", 200)
WORKSPACE_MAX_FILES = int_env("AGENTFORGE_WORKSPACE_MAX_FILES", 500)

LOGIN_FREE_TRIES = int_env("AGENTFORGE_LOGIN_FREE_TRIES", 5)
LOGIN_BASE_LOCK_S = int_env("AGENTFORGE_LOGIN_LOCK_S", 60)
LOGIN_MAX_LOCK_S = int_env("AGENTFORGE_LOGIN_MAX_LOCK_S", 900)
LOGIN_WINDOW_S = int_env("AGENTFORGE_LOGIN_WINDOW_S", 3600)
