"""Ingest validation and per-token sliding-window rate limiting."""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any

MAX_PAYLOAD_BYTES = 256 * 1024
MAX_BATCH_EVENTS = 100
MAX_BATCH_MISTAKES = 50
MISTAKE_CATEGORIES = frozenset({
    "untested-output", "wrong-contract", "unsafe-shortcut", "vacuous-check",
    "process-violation", "scope-creep", "security", "regression",
})
MISTAKE_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
_MISTAKE_TEXT_CAPS = {"agent": 64, "model": 128, "task": 128, "caught_by": 128, "check_added": 256, "description": 2000}


class SlidingWindowRateLimiter:
    """In-memory per-token sliding-window rate limiter."""

    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True


def validate_ingest_payload(payload: Any) -> list[dict[str, Any]]:
    """Validate batch structure, size, and required fields for POST /api/v1/ingest."""
    if not isinstance(payload, dict):
        raise ValueError("Ingest payload must be a JSON object")
    events = payload.get("events")
    if events is None and "mistakes" in payload:
        events = []
    if not isinstance(events, list):
        raise ValueError("'events' must be a list")
    if len(events) > MAX_BATCH_EVENTS:
        raise ValueError(f"Batch exceeds max size ({MAX_BATCH_EVENTS} events)")

    validated: list[dict[str, Any]] = []
    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            raise ValueError(f"events[{idx}] must be an object")
        if not str(ev.get("event_id") or "").strip():
            raise ValueError(f"events[{idx}].event_id is required")
        if not str(ev.get("event_type") or "").strip():
            raise ValueError(f"events[{idx}].event_type is required")
        cost = ev.get("cost_usd")
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(float(cost)) or float(cost) < 0.0:
                raise ValueError(f"events[{idx}].cost_usd must be a finite non-negative number")
        validated.append(ev)
    return validated


def validate_mistakes(payload: Any) -> list[dict[str, Any]]:
    """Validate the optional 'mistakes' list of an ingest payload. Absent means none."""
    if not isinstance(payload, dict):
        raise ValueError("Ingest payload must be a JSON object")
    items = payload.get("mistakes")
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError("'mistakes' must be a list")
    if len(items) > MAX_BATCH_MISTAKES:
        raise ValueError(f"Batch exceeds max size ({MAX_BATCH_MISTAKES} mistakes)")
    out: list[dict[str, Any]] = []
    for idx, m in enumerate(items):
        if not isinstance(m, dict):
            raise ValueError(f"mistakes[{idx}] must be an object")
        for key in ("mistake_id", "ts", "category"):
            if not isinstance(m.get(key), str) or not m[key].strip():
                raise ValueError(f"mistakes[{idx}].{key} is required")
        if len(m["mistake_id"]) > 128 or len(m["ts"]) > 64:
            raise ValueError(f"mistakes[{idx}] id or ts too long")
        if m["category"] not in MISTAKE_CATEGORIES:
            raise ValueError(f"mistakes[{idx}].category is not a known category")
        if m.get("severity", "medium") not in MISTAKE_SEVERITIES:
            raise ValueError(f"mistakes[{idx}].severity is not a known severity")
        for key, cap in _MISTAKE_TEXT_CAPS.items():
            val = m.get(key)
            if val is not None and (not isinstance(val, str) or len(val) > cap):
                raise ValueError(f"mistakes[{idx}].{key} must be text up to {cap} characters")
        files = m.get("files")
        if files is not None and (not isinstance(files, list) or len(files) > 20 or any(not isinstance(f, str) or len(f) > 300 for f in files)):
            raise ValueError(f"mistakes[{idx}].files must be up to 20 short strings")
        out.append(m)
    return out
