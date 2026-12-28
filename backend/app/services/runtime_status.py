"""Safe, in-process runtime status for external Gemini calls.

Health/dashboard endpoints report whether Gemini is *configured* separately from
the outcome of the most recent live request. No prompts, audio bytes, keys or
provider payloads are stored here.
"""

import threading
from datetime import datetime, timezone
from typing import Any

_lock = threading.Lock()
_sequence = 0
_last_success_seq = 0
_last_failure_seq = 0
_state: dict[str, Any] = {
    "last_success_at": None,
    "last_success_kind": None,
    "last_failure_at": None,
    "last_failure_kind": None,
    "last_failure_category": None,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_gemini_success(kind: str) -> None:
    global _sequence, _last_success_seq
    with _lock:
        _sequence += 1
        _last_success_seq = _sequence
        _state["last_success_at"] = _now()
        _state["last_success_kind"] = kind


def record_gemini_failure(kind: str, category: str) -> None:
    global _sequence, _last_failure_seq
    with _lock:
        _sequence += 1
        _last_failure_seq = _sequence
        _state["last_failure_at"] = _now()
        _state["last_failure_kind"] = kind
        _state["last_failure_category"] = category


def gemini_runtime_snapshot() -> dict[str, Any]:
    with _lock:
        snapshot = dict(_state)
        success_seq = _last_success_seq
        failure_seq = _last_failure_seq

    if success_seq == 0 and failure_seq == 0:
        state = "no_calls_yet"
    elif failure_seq > success_seq:
        state = "failed"
    else:
        state = "ok"
    return {"state": state, **snapshot}


def reset_gemini_runtime_status() -> None:
    """Test helper: clear in-process status between test cases."""
    global _sequence, _last_success_seq, _last_failure_seq
    with _lock:
        _sequence = 0
        _last_success_seq = 0
        _last_failure_seq = 0
        for key in _state:
            _state[key] = None
