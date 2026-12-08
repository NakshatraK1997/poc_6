"""Idempotency-Key support for the agent and analysis POSTs (api-design.md section 12).

Same key + same request within 10 minutes returns the original response; the same key with a different request is rejected (422).
Kept in memory: it protects against double submits and retries, not against restarts (documented limitation; single process).
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any

from app.errors import unprocessable

TTL_SECONDS = 600
MAX_ENTRIES = 1000


class IdempotencyCache:
    def __init__(self, clock=time.monotonic) -> None:
        self._data: dict[str, tuple[float, str, Any]] = {}
        self._lock, self._clock = threading.Lock(), clock

    @staticmethod
    def fingerprint(path: str, body: Any) -> str:
        return hashlib.sha256(json.dumps([path, body], sort_keys=True, default=str).encode()).hexdigest()

    def lookup(self, key: str | None, fingerprint: str) -> Any | None:
        if not key:
            return None
        with self._lock:
            now = self._clock()
            self._data = {k: v for k, v in self._data.items() if now - v[0] < TTL_SECONDS}
            hit = self._data.get(key)
        if hit is None:
            return None
        if hit[1] != fingerprint:
            raise unprocessable("idempotency.key_reused", "this Idempotency-Key was already used for a different request", "Idempotency-Key")
        return hit[2]

    def store(self, key: str | None, fingerprint: str, response: Any) -> None:
        if not key:
            return
        with self._lock:
            if len(self._data) >= MAX_ENTRIES:
                self._data.pop(next(iter(self._data)))
            self._data[key] = (self._clock(), fingerprint, response)
