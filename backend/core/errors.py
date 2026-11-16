"""Turning a runtime failure into something the user can act on."""
from __future__ import annotations


def runtime_hint(e: Exception) -> str:
    """Read a Hermes failure and say what to do about it.

    A bare 500 sends the person to the server log. Most of these failures
    have one obvious fix, so the message carries it.
    """
    msg = str(e).strip()
    low = msg.lower()
    if "source-update" in low or "hermes_bootstrap" in low or "resolving python" in low:
        return ("Hermes is part-way through a self-update and cannot answer yet. "
                "Run `hermes update` in a terminal, wait for it to finish, check "
                "`hermes -z \"ok\"` works, then try again.\n\n" + msg[:400])
    if "not found" in low and "hermes" in low:
        return ("The hermes command was not found. Check it is on PATH for the "
                "shell that started this app, or set HERMES_CLI_BIN.\n\n" + msg[:300])
    if "exceeded" in low and "timeout" not in low:
        return msg[:500]
    if "timed out" in low or "exceeded" in low:
        return ("Hermes did not answer in time. Raise HERMES_CLI_TIMEOUT, or check "
                "whether it is waiting on something in a terminal.\n\n" + msg[:300])
    if "budget" in low:
        return msg[:300]
    return "Hermes call failed: " + msg[:500]
