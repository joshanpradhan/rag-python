"""Per-user rate limiting and answer caching (in-process).
With several API replicas, move both to Redis so all replicas share the counters and cache."""
from __future__ import annotations

import time
from collections import OrderedDict
from threading import Lock


class RateLimiter:
    """Token bucket: `per_minute` requests, refilled continuously."""

    def __init__(self, per_minute: int):
        self.rate = per_minute / 60.0
        self.capacity = float(per_minute)
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens < 1:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1, now)
            return True


class TTLCache:
    def __init__(self, ttl_seconds: int, max_items: int = 5000):
        self.ttl, self.max_items = ttl_seconds, max_items
        self._data: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: tuple) -> dict | None:
        with self._lock:
            item = self._data.get(key)
            if not item or item[0] < time.monotonic():
                self._data.pop(key, None)
                return None
            return item[1]

    def set(self, key: tuple, value: dict) -> None:
        if self.ttl <= 0:
            return
        with self._lock:
            self._data[key] = (time.monotonic() + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_items:
                self._data.popitem(last=False)
