"""Lightweight in-memory sliding-window rate limiter for authentication endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException, status

_ATTEMPTS: Dict[str, Deque[float]] = defaultdict(deque)


def check_login_rate_limit(key: str, max_attempts: int = 10, window_seconds: int = 60) -> None:
    now = time.monotonic()
    q = _ATTEMPTS[key]
    cutoff = now - window_seconds
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= max_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Try again in {window_seconds} seconds.",
        )


def record_failed_login(key: str) -> None:
    _ATTEMPTS[key].append(time.monotonic())


def clear_login_attempts(key: str) -> None:
    _ATTEMPTS.pop(key, None)
