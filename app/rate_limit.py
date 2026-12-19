"""Lightweight stdlib-only in-memory sliding-window rate limiter."""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import math
import os
import secrets
import threading
import time

from fastapi import Request

from app.errors import AppError
from app.models import ErrorCode

DEFAULT_TRACKS_RATE_LIMIT_PER_MIN = 60
DEFAULT_AUDIO_RATE_LIMIT_PER_MIN = 300
DEFAULT_TRUSTED_PROXY_HOPS = 1
DEFAULT_WINDOW_SEC = 60.0
DEFAULT_MAX_KEYS = 4096
RATE_LIMITED_MESSAGE = "Слишком много запросов. Подождите немного и попробуйте снова."

_PROCESS_SALT: bytes = secrets.token_bytes(16)


class RateLimitExceededError(AppError):
    def __init__(self, *, retry_after: int) -> None:
        self.retry_after = max(1, int(retry_after))
        super().__init__(
            code=ErrorCode.RATE_LIMITED,
            status_code=429,
            message=RATE_LIMITED_MESSAGE,
            actions=["retry"],
            details=None,
        )


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after: int = 0


class SlidingWindowRateLimiter:
    """In-memory per-key sliding-window rate limiter with bounded memory."""

    # ponytail: single-process memory state; sufficient for one Amvera container,
    # upgrade to shared Redis/gateway limiting if scaled to multiple workers/replicas.
    def __init__(
        self,
        *,
        limit: int,
        window_sec: float = DEFAULT_WINDOW_SEC,
        max_keys: int = DEFAULT_MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 0:
            raise ValueError("limit must be >= 0")
        if window_sec <= 0:
            raise ValueError("window_sec must be > 0")
        if max_keys < 1:
            raise ValueError("max_keys must be >= 1")
        self._limit = limit
        self._window_sec = float(window_sec)
        self._max_keys = max_keys
        self._clock = clock
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def window_sec(self) -> float:
        return self._window_sec

    @property
    def max_keys(self) -> int:
        return self._max_keys

    @property
    def bucket_count(self) -> int:
        with self._lock:
            return len(self._buckets)

    def check(self, key: str) -> RateLimitDecision:
        if self._limit == 0:
            return RateLimitDecision(allowed=True, retry_after=0)

        with self._lock:
            now = self._clock()
            cutoff = now - self._window_sec
            bucket = self._buckets.get(key)

            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= self._limit:
                    remaining = (bucket[0] + self._window_sec) - now
                    return RateLimitDecision(
                        allowed=False,
                        retry_after=max(1, math.ceil(remaining)),
                    )
                bucket.append(now)
                self._buckets.move_to_end(key)
                return RateLimitDecision(allowed=True, retry_after=0)

            if len(self._buckets) >= self._max_keys:
                self._prune_and_evict(cutoff)

            self._buckets[key] = deque([now])
            return RateLimitDecision(allowed=True, retry_after=0)

    def _prune_and_evict(self, cutoff: float) -> None:
        # OrderedDict stays sorted by each bucket's newest timestamp (monotonic clock),
        # so expired entries are always at the front and pruning stops at the first active one.
        while self._buckets:
            oldest_key, oldest_timestamps = next(iter(self._buckets.items()))
            if not oldest_timestamps or oldest_timestamps[-1] <= cutoff:
                del self._buckets[oldest_key]
            else:
                break

        while len(self._buckets) >= self._max_keys:
            self._buckets.popitem(last=False)


def parse_rate_limit_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    if value < 0:
        return default
    return value


def _extract_client_ip(
    request: Request,
    *,
    trusted_proxy_hops: int = DEFAULT_TRUSTED_PROXY_HOPS,
) -> str:
    if trusted_proxy_hops > 0:
        forwarded_entries: list[str] = []
        for header_value in request.headers.getlist("x-forwarded-for"):
            for part in header_value.split(","):
                candidate = part.strip()
                if candidate:
                    forwarded_entries.append(candidate)
        if forwarded_entries:
            # Right-side trusted hop selection: reverse proxies append the peer IP on the right,
            # preventing clients from spoofing rate-limit keys by prepending fake leftmost values.
            if len(forwarded_entries) >= trusted_proxy_hops:
                return forwarded_entries[-trusted_proxy_hops]
            return forwarded_entries[0]

    if request.client and request.client.host:
        host = request.client.host.strip()
        if host:
            return host
    return "unknown"


def hash_client_key(raw_ip: str, *, salt: bytes | None = None) -> str:
    effective_salt = _PROCESS_SALT if salt is None else salt
    digest = hashlib.sha256(effective_salt + b":" + raw_ip.encode("utf-8", errors="ignore"))
    return digest.hexdigest()


def client_key_from_request(
    request: Request,
    *,
    salt: bytes | None = None,
    trusted_proxy_hops: int = DEFAULT_TRUSTED_PROXY_HOPS,
) -> str:
    return hash_client_key(
        _extract_client_ip(request, trusted_proxy_hops=trusted_proxy_hops),
        salt=salt,
    )
