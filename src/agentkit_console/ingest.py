"""Ingest validation and per-token sliding-window rate limiting."""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any

MAX_PAYLOAD_BYTES = 256 * 1024
MAX_BATCH_EVENTS = 100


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
