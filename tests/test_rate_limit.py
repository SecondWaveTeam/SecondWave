"""Offline unit and integration tests for in-memory rate limiting."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.providers.audius import AudiusProvider
from app.providers.jamendo import JamendoProvider
from app.rate_limit import (
    DEFAULT_AUDIO_RATE_LIMIT_PER_MIN,
    DEFAULT_TRACKS_RATE_LIMIT_PER_MIN,
    DEFAULT_TRUSTED_PROXY_HOPS,
    RATE_LIMITED_MESSAGE,
    SlidingWindowRateLimiter,
    parse_rate_limit_env,
)
from app.services import TrackService

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _build_client(
    *,
    jamendo_handler: Any | None = None,
    audio_handler: Any | None = None,
) -> tuple[TestClient, Any, list[httpx.AsyncClient]]:
    app = create_app()
    j_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            jamendo_handler
            or (lambda _req: httpx.Response(200, json=_load_fixture("jamendo_focus.json")))
        )
    )
    a_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json=_load_fixture("audius_gym.json"))
        )
    )
    p_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            audio_handler
            or (
                lambda _req: httpx.Response(
                    200,
                    content=b"audio-bytes",
                    headers={"content-type": "audio/mpeg"},
                )
            )
        )
    )
    service = TrackService(
        providers={
            "jamendo": JamendoProvider(client_id="test-client-id", client=j_client),
            "audius": AudiusProvider(client=a_client),
        }
    )
    app.dependency_overrides[app.state.get_track_service_dep] = lambda: service
    app.dependency_overrides[app.state.get_audio_client_dep] = lambda: p_client
    return TestClient(app), app, [j_client, a_client, p_client]


# ---------------------------------------------------------------------------
# Unit tests: SlidingWindowRateLimiter & env parsing
# ---------------------------------------------------------------------------


def test_sliding_window_allows_up_to_limit_blocks_and_recovers() -> None:
    clock = _FakeClock(start=100.0)
    limiter = SlidingWindowRateLimiter(limit=3, window_sec=60.0, clock=clock)

    assert limiter.check("client-a").allowed is True
    clock.advance(10.0)
    assert limiter.check("client-a").allowed is True
    clock.advance(10.0)
    assert limiter.check("client-a").allowed is True

    # At t=120, oldest request was at t=100 -> expires at t=160 -> retry_after=40
    blocked = limiter.check("client-a")
    assert blocked.allowed is False
    assert blocked.retry_after == 40

    # At t=159.2, remaining is 0.8s -> retry_after rounds up to 1
    clock.advance(39.2)
    still_blocked = limiter.check("client-a")
    assert still_blocked.allowed is False
    assert still_blocked.retry_after == 1

    # At t=160.0, oldest timestamp expires -> 1 slot opens
    clock.advance(0.8)
    assert limiter.check("client-a").allowed is True
    # Next request is blocked again until t=170.0 (second request was at t=110.0)
    blocked_again = limiter.check("client-a")
    assert blocked_again.allowed is False
    assert blocked_again.retry_after == 10


def test_sliding_window_bounds_memory_with_pruning_and_eviction() -> None:
    clock = _FakeClock(start=500.0)
    limiter = SlidingWindowRateLimiter(limit=2, window_sec=60.0, max_keys=3, clock=clock)

    assert limiter.check("k1").allowed is True
    clock.advance(5.0)
    assert limiter.check("k2").allowed is True
    clock.advance(5.0)
    assert limiter.check("k3").allowed is True
    assert limiter.bucket_count == 3

    # Flood with new keys while all buckets are still active: oldest is evicted, cap holds
    for idx in range(10):
        clock.advance(1.0)
        assert limiter.check(f"flood-{idx}").allowed is True
        assert limiter.bucket_count <= 3

    # At t=579 (cutoff=519): flood-7 (518) and flood-8 (519) are expired, flood-9 (520) is active
    clock.advance(59.0)
    assert limiter.check("active-newest").allowed is True
    assert list(limiter._buckets.keys()) == ["flood-9", "active-newest"]

    # Fill to max_keys (3), then insert another key after flood-9 expires -> flood-9 pruned, active keys kept
    clock.advance(10.0)  # t=589 (cutoff=529): flood-9 (520) is now expired
    assert limiter.check("fresh-1").allowed is True
    assert limiter.bucket_count == 3
    assert limiter.check("fresh-2").allowed is True
    assert list(limiter._buckets.keys()) == ["active-newest", "fresh-1", "fresh-2"]


def test_sliding_window_zero_limit_disables_limiting() -> None:
    clock = _FakeClock(start=10.0)
    limiter = SlidingWindowRateLimiter(limit=0, window_sec=60.0, clock=clock)

    for _ in range(50):
        decision = limiter.check("any-client")
        assert decision.allowed is True
        assert decision.retry_after == 0
    assert limiter.bucket_count == 0


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        (None, 30),
        ("", 30),
        ("   ", 30),
        ("abc", 30),
        ("12.5", 30),
        ("-1", 30),
        ("0", 0),
        ("45", 45),
        (" 7 ", 7),
    ],
)
def test_parse_rate_limit_env_handles_valid_and_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    raw_value: str | None,
    expected: int,
) -> None:
    if raw_value is None:
        monkeypatch.delenv("RATE_LIMIT_TRACKS_PER_MIN", raising=False)
    else:
        monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", raw_value)

    assert parse_rate_limit_env("RATE_LIMIT_TRACKS_PER_MIN", 30) == expected


# ---------------------------------------------------------------------------
# Integration tests: POST /api/tracks & GET /api/audio
# ---------------------------------------------------------------------------


def test_post_tracks_rate_limit_returns_429_envelope_and_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "2")
    upstream_calls = 0

    def jamendo_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(200, json=_load_fixture("jamendo_focus.json"))

    client, app, async_clients = _build_client(jamendo_handler=jamendo_handler)
    clock = _FakeClock(start=200.0)
    app.state.tracks_rate_limiter = SlidingWindowRateLimiter(limit=2, window_sec=60.0, clock=clock)

    try:
        with client:
            r1 = client.post("/api/tracks", json={"activity": "focus", "limit": 3})
            r2 = client.post("/api/tracks", json={"activity": "focus", "limit": 3})
            r3 = client.post("/api/tracks", json={"activity": "focus", "limit": 3})

            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429
            assert upstream_calls == 2
            assert int(r3.headers["retry-after"]) == 60
            assert r3.json() == {
                "error": {
                    "code": "rate_limited",
                    "message": RATE_LIMITED_MESSAGE,
                    "actions": ["retry"],
                    "details": None,
                }
            }

            # Advance past window -> same client recovers
            clock.advance(60.0)
            r4 = client.post("/api/tracks", json={"activity": "focus", "limit": 3})
            assert r4.status_code == 200
            assert upstream_calls == 3
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())


def test_post_tracks_rate_limit_reads_env_and_handles_invalid_and_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Invalid env falls back to defaults
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "invalid")
    monkeypatch.setenv("RATE_LIMIT_AUDIO_PER_MIN", "-10")
    monkeypatch.setenv("RATE_LIMIT_TRUSTED_PROXY_HOPS", "nope")
    app_default = create_app()
    assert app_default.state.tracks_rate_limiter.limit == DEFAULT_TRACKS_RATE_LIMIT_PER_MIN
    assert app_default.state.audio_rate_limiter.limit == DEFAULT_AUDIO_RATE_LIMIT_PER_MIN
    assert app_default.state.trusted_proxy_hops == DEFAULT_TRUSTED_PROXY_HOPS

    # Zero disables rate limiting: exceeds default limit (30) with zero buckets allocated
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "0")
    client, app, async_clients = _build_client()
    assert app.state.tracks_rate_limiter.limit == 0
    try:
        with client:
            for _ in range(DEFAULT_TRACKS_RATE_LIMIT_PER_MIN + 5):
                resp = client.post("/api/tracks", json={"activity": "focus", "limit": 2})
                assert resp.status_code == 200
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())
    assert app.state.tracks_rate_limiter.bucket_count == 0


def test_get_audio_rate_limit_returns_429_and_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RATE_LIMIT_AUDIO_PER_MIN", "2")
    upstream_calls = 0

    def audio_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(
            200,
            content=b"mp3-data",
            headers={"content-type": "audio/mpeg"},
        )

    client, _app, async_clients = _build_client(audio_handler=audio_handler)
    url = "https://prod-1.storage.jamendo.com/?trackid=15655&format=mp32"
    try:
        with client:
            r1 = client.get("/api/audio", params={"url": url})
            r2 = client.get("/api/audio", params={"url": url})
            r3 = client.get("/api/audio", params={"url": url})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
    assert upstream_calls == 2
    assert int(r3.headers["retry-after"]) >= 1
    assert r3.json() == {
        "error": {
            "code": "rate_limited",
            "message": RATE_LIMITED_MESSAGE,
            "actions": ["retry"],
            "details": None,
        }
    }


def test_tracks_and_audio_maintain_independent_quotas_for_same_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_AUDIO_PER_MIN", "2")
    audio_url = "https://prod-1.storage.jamendo.com/?trackid=15655&format=mp32"
    headers = {"X-Forwarded-For": "203.0.113.55"}

    client, _app, async_clients = _build_client()
    try:
        with client:
            # Exhaust /api/tracks quota for client
            assert client.post("/api/tracks", json={"activity": "focus", "limit": 2}, headers=headers).status_code == 200
            assert client.post("/api/tracks", json={"activity": "focus", "limit": 2}, headers=headers).status_code == 200
            assert client.post("/api/tracks", json={"activity": "focus", "limit": 2}, headers=headers).status_code == 429

            # Same client still has full /api/audio quota
            assert client.get("/api/audio", params={"url": audio_url}, headers=headers).status_code == 200
            assert client.get("/api/audio", params={"url": audio_url}, headers=headers).status_code == 200
            assert client.get("/api/audio", params={"url": audio_url}, headers=headers).status_code == 429

            # Reverse check for another client: exhausting /api/audio leaves /api/tracks open
            other_headers = {"X-Forwarded-For": "198.51.100.88"}
            assert client.get("/api/audio", params={"url": audio_url}, headers=other_headers).status_code == 200
            assert client.get("/api/audio", params={"url": audio_url}, headers=other_headers).status_code == 200
            assert client.get("/api/audio", params={"url": audio_url}, headers=other_headers).status_code == 429
            assert client.post("/api/tracks", json={"activity": "focus", "limit": 2}, headers=other_headers).status_code == 200
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())


def test_x_forwarded_for_prevents_leftmost_spoofing_handles_empty_segments_and_hides_ips(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_TRUSTED_PROXY_HOPS", "1")

    real_ip_a = "203.0.113.10"
    real_ip_b = "198.51.100.7"
    spoof_1 = "192.0.2.1"
    spoof_2 = "192.0.2.2"
    spoof_3 = "192.0.2.3"

    client, app, async_clients = _build_client()
    try:
        with client:
            # Rotating fake leftmost X-Forwarded-For values behind 1 trusted proxy maps to same bucket
            r1 = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": f"{spoof_1}, {real_ip_a}"},
            )
            # Multiple X-Forwarded-For header lines also resolve to the rightmost trusted hop
            r2 = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers=[
                    ("X-Forwarded-For", f"{spoof_2}, {spoof_3}"),
                    ("X-Forwarded-For", f" , {real_ip_a} , "),
                ],
            )
            blocked_a = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": f"192.0.2.99, {real_ip_a}"},
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert blocked_a.status_code == 429
            assert blocked_a.json()["error"]["code"] == "rate_limited"
            assert app.state.tracks_rate_limiter.bucket_count == 1

            # Leading/trailing/repeated commas still resolve real_ip_b instead of falling back to proxy IP
            ok_b = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": f", , {real_ip_b}, "},
            )
            assert ok_b.status_code == 200
            assert app.state.tracks_rate_limiter.bucket_count == 2

            # Request without X-Forwarded-For falls back to request.client.host ("testclient"), distinct from A & B
            ok_fallback = client.post("/api/tracks", json={"activity": "focus", "limit": 2})
            assert ok_fallback.status_code == 200
            assert app.state.tracks_rate_limiter.bucket_count == 3
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    # Raw IPs must never appear in responses, headers, logs, or in-memory limiter keys
    bucket_keys = list(app.state.tracks_rate_limiter._buckets.keys())
    for raw_ip in (real_ip_a, real_ip_b, spoof_1, spoof_2, spoof_3):
        assert raw_ip not in blocked_a.text
        assert raw_ip not in str(dict(blocked_a.headers))
        assert all(raw_ip not in key for key in bucket_keys)
        for record in caplog.records:
            assert raw_ip not in record.getMessage()


def test_trusted_proxy_hops_zero_ignores_x_forwarded_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RATE_LIMIT_TRACKS_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_TRUSTED_PROXY_HOPS", "0")

    client, app, async_clients = _build_client()
    try:
        with client:
            r1 = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": "203.0.113.1"},
            )
            r2 = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": "198.51.100.2"},
            )
            r3 = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 2},
                headers={"X-Forwarded-For": "192.0.2.3"},
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429
            assert app.state.tracks_rate_limiter.bucket_count == 1
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())
