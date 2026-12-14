"""
A tiny, thread-safe in-memory tracker of each agent's run history.

Fixes 2 of this project's own documented limitations:
  - "No alerting if the scheduler silently stops" -- record_run() is called
    after every scheduled AND manual run (success or failure), so
    GET /api/scheduler-status can tell you the last time each agent
    actually ran, and flags one as "stale" if it's overdue by more than
    2x its expected interval -- a simple heartbeat, no external service
    needed.
  - "No durable log/metrics pipeline" / "manual-trigger errors are
    invisible to the caller" -- the last N run results (ok/failed, when,
    what error if any) are kept here and exposed over the same endpoint,
    so you don't have to go spelunking in Catalyst's log API (which has
    been unreliable for this project) to know whether the last run
    actually worked.

Same intentional simplicity as pending_store.py: in-memory, resets on
restart. Production would be the same Redis/Postgres upgrade noted
there.
"""

import threading
from collections import deque
from datetime import datetime, timezone

_lock = threading.Lock()

# One entry per agent: last run time, status, and a short rolling history.
_status: dict[str, dict] = {}

# How often each agent is *expected* to run, in seconds -- used only to
# decide when a "last run" is stale enough to flag. Updated by
# webhook_server.py at startup from its own env-configured intervals.
_expected_interval_seconds: dict[str, int] = {}


def set_expected_interval(agent_name: str, seconds: int) -> None:
    with _lock:
        _expected_interval_seconds[agent_name] = seconds


def record_run(agent_name: str, status: str, detail: str = "", trigger: str = "scheduler") -> None:
    """status: 'ok' or 'failed'. trigger: 'scheduler' or 'manual'."""
    now = datetime.now(timezone.utc).isoformat()
    with _lock:
        entry = _status.setdefault(agent_name, {
            "last_run_at": None,
            "last_status": None,
            "consecutive_failures": 0,
            "history": deque(maxlen=10),
        })
        entry["last_run_at"] = now
        entry["last_status"] = status
        entry["consecutive_failures"] = 0 if status == "ok" else entry["consecutive_failures"] + 1
        entry["history"].appendleft({
            "at": now, "status": status, "detail": detail, "trigger": trigger,
        })


def get_status() -> dict:
    """Returns a plain-JSON-serializable snapshot for the REST API."""
    now = datetime.now(timezone.utc)
    with _lock:
        out = {}
        for name, entry in _status.items():
            stale = False
            if entry["last_run_at"]:
                age_seconds = (now - datetime.fromisoformat(entry["last_run_at"])).total_seconds()
                expected = _expected_interval_seconds.get(name)
                if expected and age_seconds > expected * 2:
                    stale = True
            out[name] = {
                "last_run_at": entry["last_run_at"],
                "last_status": entry["last_status"],
                "consecutive_failures": entry["consecutive_failures"],
                "stale": stale,
                "recent_history": list(entry["history"]),
            }
        return out
