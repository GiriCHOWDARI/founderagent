"""
A tiny, thread-safe in-memory store for actions awaiting human approval.

This is the backing data for the review UI (index.html / React dashboard).
In production this would be a real table (Postgres/SQLite) so it survives
a restart -- flagged explicitly in the README as the next upgrade, same
as the Redis-for-dedup note elsewhere in this project.
"""

import itertools
import threading
from datetime import datetime

_lock = threading.Lock()
_id_counter = itertools.count(1)
_actions: dict[int, dict] = {}


def add_pending_action(summary: str, risk_level: str, source_id: str,
                        agent_source: str = "DLP Email Agent") -> int:
    with _lock:
        action_id = next(_id_counter)
        _actions[action_id] = {
            "id": action_id,
            "summary": summary,
            "risk_level": risk_level,   # "low" | "medium" | "high"
            "source_id": source_id,
            "agent_source": agent_source,  # which agent raised this -- lets one
                                            # dashboard show a multi-agent review queue
            "status": "pending",        # "pending" | "approved" | "rejected"
            "created_at": datetime.utcnow().isoformat(),
        }
        return action_id


def list_actions() -> list[dict]:
    with _lock:
        # newest first
        return sorted(_actions.values(), key=lambda a: a["id"], reverse=True)


def set_decision(action_id: int, decision: str) -> dict | None:
    """decision: 'approved' or 'rejected'"""
    with _lock:
        action = _actions.get(action_id)
        if not action:
            return None
        action["status"] = decision
        action["decided_at"] = datetime.utcnow().isoformat()
        return action
