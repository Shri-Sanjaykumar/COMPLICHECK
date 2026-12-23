"""Thread-safe in-memory sliding-window rate limiter for authentication endpoints."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException, status

_ATTEMPTS: Dict[str, Deque[float]] = defaultdict(deque)
_LOCK = threading.Lock()
_MAX_TRACKED_KEYS = 10_000


def _prune_stale_locked(cutoff: float) -> None:
    if len(_ATTEMPTS) <= _MAX_TRACKED_KEYS:
        return
    stale = [k for k, q in _ATTEMPTS.items() if not q or q[-1] < cutoff]
    for k in stale:
        _ATTEMPTS.pop(k, None)


def check_login_rate_limit(key: str, max_attempts: int = 10, window_seconds: int = 60) -> None:
    now = time.monotonic()
    cutoff = now - window_seconds
    with _LOCK:
        _prune_stale_locked(cutoff)
        q = _ATTEMPTS[key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed login attempts. Try again in {window_seconds} seconds.",
            )


def record_failed_login(key: str) -> None:
    with _LOCK:
        _ATTEMPTS[key].append(time.monotonic())


def clear_login_attempts(key: str) -> None:
    with _LOCK:
        _ATTEMPTS.pop(key, None)
