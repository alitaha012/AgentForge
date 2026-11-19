
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> str:

    root = Path(__file__).resolve().parent.parent
    path = Path(os.getenv("AGENTFORGE_ENV_FILE", "").strip() or root / ".env")
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ[key] = value
    return str(path)


ENV_FILE = _load_dotenv()


def int_env(name: str, default: int) -> int:

    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def bool_env(name: str, default: bool = False) -> bool:

    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def str_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def list_env(name: str, default: str = "") -> list:

    return [p.strip() for p in os.getenv(name, default).split(",") if p.strip()]



PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATA_DIR = PROJECT_ROOT / "data"

def path_env(name: str, default: Path) -> Path:
 
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


DB_PATH = str(path_env("AGENTFORGE_DB",
                       PROJECT_ROOT / "backend" / "agentforge.db"))
TEAMS_DIR = path_env("AGENTFORGE_TEAMS_DIR", PROJECT_ROOT / "teams")
SECRETS_DIR = path_env("AGENTFORGE_SECRETS_DIR", PROJECT_ROOT / ".secrets")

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
