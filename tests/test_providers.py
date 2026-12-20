"""Offline unit and integration tests for T-03: TrackProvider, POST /api/tracks, FR-007, and /api/audio."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.errors import CatalogUnavailableError
from app.main import _RedactSecretsFilter, create_app
from app.models import (
    FocusTracksRequest,
    GymTracksRequest,
    RunTracksRequest,
    TrackItem,
)
from app.providers.audius import (
    AUDIUS_SEARCH_URL,
    MAX_TRACK_DURATION_SEC,
    MIN_TRACK_DURATION_SEC,
    AudiusProvider,
)
from app.providers.jamendo import JAMENDO_TRACKS_URL, JamendoProvider
from app.services import TrackService

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SECRET_SENTINEL = "SUPER_SECRET_JAMENDO_CLIENT_ID_987654321"


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Unit tests: JamendoProvider
# ---------------------------------------------------------------------------


def test_jamendo_provider_maps_fixture_and_sends_verified_filters() -> None:
    fixture = _load_fixture("jamendo_focus.json")
    captured_params: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(JAMENDO_TRACKS_URL)
        captured_params.update(dict(request.url.params))
        return httpx.Response(200, json=fixture)

    async def _run() -> list[TrackItem]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = JamendoProvider(client_id=SECRET_SENTINEL, client=client)
            return await provider.fetch_tracks(FocusTracksRequest(activity="focus", limit=15))

    tracks = asyncio.run(_run())

    assert captured_params["vocalinstrumental"] == "instrumental"
    assert captured_params["fuzzytags"] == "ambient+lofi+chillout"
    assert captured_params["speed"] == "low+medium"
    assert captured_params["groupby"] == "artist_id"
    assert captured_params["audioformat"] == "mp32"
    assert captured_params["order"] == "popularity_total"
    assert captured_params["client_id"] == SECRET_SENTINEL

    assert len(tracks) == 15
    for track in tracks:
        assert track.provider == "jamendo"
        assert track.artist
        assert track.title
        assert track.audio_url.startswith("https://")
        assert track.track_url.startswith("https://www.jamendo.com/track/")
        assert "creativecommons.org" in track.license


def test_jamendo_provider_skips_incomplete_metadata() -> None:
    payload = {
        "headers": {"status": "success", "code": 0},
        "results": [
            {
                "id": "1",
                "name": "Valid Track",
                "artist_name": "Artist",
                "audio": "https://prod-1.storage.jamendo.com/?trackid=1",
                "shareurl": "https://www.jamendo.com/track/1",
                "license_ccurl": "http://creativecommons.org/licenses/by-nc/3.0/",
                "duration": 180,
            },
            {
                # Missing shareurl (mandatory CC-BY link)
                "id": "2",
                "name": "No Share URL",
                "artist_name": "Artist",
                "audio": "https://prod-1.storage.jamendo.com/?trackid=2",
                "shareurl": "",
                "license_ccurl": "http://creativecommons.org/licenses/by-nc/3.0/",
            },
        ],
    }

    async def _run() -> list[TrackItem]:
        transport = httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = JamendoProvider(client_id="key", client=client)
            return await provider.fetch_tracks(FocusTracksRequest(activity="focus"))

    tracks = asyncio.run(_run())
    assert [t.id for t in tracks] == ["1"]


def test_jamendo_provider_missing_client_id_raises_catalog_unavailable() -> None:
    provider = JamendoProvider(client_id=None)
    with pytest.raises(CatalogUnavailableError):
        asyncio.run(provider.fetch_tracks(FocusTracksRequest(activity="focus")))


# ---------------------------------------------------------------------------
# Unit tests: AudiusProvider
# ---------------------------------------------------------------------------


def test_audius_provider_gym_filters_duration_and_sends_moods() -> None:
    fixture = _load_fixture("audius_gym.json")
    captured_params: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(AUDIUS_SEARCH_URL)
        captured_params.extend(request.url.params.multi_items())
        return httpx.Response(200, json=fixture)

    async def _run() -> list[TrackItem]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = AudiusProvider(client=client)
            return await provider.fetch_tracks(GymTracksRequest(activity="gym", limit=15))

    tracks = asyncio.run(_run())

    moods = [v for k, v in captured_params if k == "mood"]
    assert moods == ["Energizing", "Aggressive"]
    assert ("sort_method", "popular") in captured_params

    # Fixture contains 55-73 min DJ sets that must be excluded by 90..600s filter
    assert len(tracks) > 0
    assert len(tracks) < len(fixture["data"])
    for track in tracks:
        assert track.provider == "audius"
        assert track.duration_sec is not None
        assert MIN_TRACK_DURATION_SEC <= track.duration_sec <= MAX_TRACK_DURATION_SEC
        assert track.audio_url == f"https://api.audius.co/v1/tracks/{track.id}/stream"
        assert track.track_url.startswith("https://audius.co/")


@pytest.mark.parametrize(
    ("preset", "fixture_name", "expected_min", "expected_max"),
    [
        ("easy", "audius_run_easy.json", 145, 160),
        ("medium", "audius_run_medium.json", 160, 175),
        ("fast", "audius_run_fast.json", 175, None),
    ],
)
def test_audius_provider_run_bpm_presets_and_duration_filter(
    preset: str,
    fixture_name: str,
    expected_min: int,
    expected_max: int | None,
) -> None:
    fixture = _load_fixture(fixture_name)
    captured_params: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(dict(request.url.params))
        return httpx.Response(200, json=fixture)

    async def _run() -> list[TrackItem]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = AudiusProvider(client=client)
            return await provider.fetch_tracks(
                RunTracksRequest(activity="run", bpm_preset=preset)  # type: ignore[arg-type]
            )

    tracks = asyncio.run(_run())

    assert captured_params["bpm_min"] == str(expected_min)
    if expected_max is None:
        assert "bpm_max" not in captured_params
    else:
        assert captured_params["bpm_max"] == str(expected_max)

    assert len(tracks) > 0
    for track in tracks:
        assert track.bpm is not None
        assert track.bpm >= expected_min
        if expected_max is not None:
            assert track.bpm <= expected_max
        assert track.duration_sec is not None
        assert MIN_TRACK_DURATION_SEC <= track.duration_sec <= MAX_TRACK_DURATION_SEC


def test_audius_provider_rejects_ungated_false_or_out_of_range_bpm() -> None:
    payload = {
        "data": [
            {
                "id": "ok1",
                "title": "Valid Run Track",
                "user": {"name": "Runner"},
                "permalink": "/runner/valid",
                "duration": 200,
                "bpm": 168.0,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
            {
                "id": "gated",
                "title": "Gated",
                "user": {"name": "Runner"},
                "permalink": "/runner/gated",
                "duration": 200,
                "bpm": 168.0,
                "is_streamable": True,
                "is_stream_gated": True,
                "access": {"stream": True},
            },
            {
                "id": "wrong_bpm",
                "title": "Too Slow",
                "user": {"name": "Runner"},
                "permalink": "/runner/slow",
                "duration": 200,
                "bpm": 120.0,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
            {
                "id": "too_short",
                "title": "Stem Drop",
                "user": {"name": "Runner"},
                "permalink": "/runner/short",
                "duration": 57,
                "bpm": 165.0,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
        ]
    }

    async def _run() -> list[TrackItem]:
        transport = httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = AudiusProvider(client=client)
            return await provider.fetch_tracks(RunTracksRequest(activity="run", bpm_preset="medium"))

    tracks = asyncio.run(_run())
    assert [t.id for t in tracks] == ["ok1"]


def test_audius_provider_prioritizes_custom_bpm_preserving_order() -> None:
    payload = {
        "data": [
            {
                "id": "auto1",
                "title": "Auto BPM 1",
                "user": {"name": "A"},
                "permalink": "/a/auto1",
                "duration": 200,
                "bpm": 184.6,
                "is_custom_bpm": False,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
            {
                "id": "custom1",
                "title": "Custom BPM 1",
                "user": {"name": "B"},
                "permalink": "/b/custom1",
                "duration": 200,
                "bpm": 176.0,
                "is_custom_bpm": True,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
            {
                "id": "auto2",
                "title": "Auto BPM 2",
                "user": {"name": "C"},
                "permalink": "/c/auto2",
                "duration": 200,
                "bpm": 178.2,
                "is_custom_bpm": False,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
            {
                "id": "custom2",
                "title": "Custom BPM 2",
                "user": {"name": "D"},
                "permalink": "/d/custom2",
                "duration": 200,
                "bpm": 180.0,
                "is_custom_bpm": True,
                "is_streamable": True,
                "is_stream_gated": False,
                "access": {"stream": True},
            },
        ]
    }

    async def _run() -> list[TrackItem]:
        transport = httpx.MockTransport(lambda _req: httpx.Response(200, json=payload))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = AudiusProvider(client=client)
            return await provider.fetch_tracks(RunTracksRequest(activity="run", bpm_preset="fast"))

    tracks = asyncio.run(_run())
    assert [t.id for t in tracks] == ["custom1", "custom2", "auto1", "auto2"]


# ---------------------------------------------------------------------------
# Integration tests: POST /api/tracks, deduplication, FR-007, logging, secrets
# ---------------------------------------------------------------------------


def _build_test_client(
    *,
    jamendo_handler: Any | None = None,
    audius_handler: Any | None = None,
    audio_handler: Any | None = None,
    jamendo_client_id: str | None = SECRET_SENTINEL,
) -> tuple[TestClient, list[httpx.AsyncClient]]:
    app = create_app()
    clients: list[httpx.AsyncClient] = []

    j_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            jamendo_handler or (lambda _req: httpx.Response(200, json=_load_fixture("jamendo_focus.json")))
        )
    )
    a_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            audius_handler or (lambda _req: httpx.Response(200, json=_load_fixture("audius_gym.json")))
        )
    )
    p_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            audio_handler or (lambda _req: httpx.Response(200, content=b"audio-bytes", headers={"content-type": "audio/mpeg"}))
        )
    )
    clients.extend([j_client, a_client, p_client])

    service = TrackService(
        providers={
            "jamendo": JamendoProvider(client_id=jamendo_client_id, client=j_client),
            "audius": AudiusProvider(client=a_client),
        }
    )
    app.dependency_overrides[app.state.get_track_service_dep] = lambda: service
    app.dependency_overrides[app.state.get_audio_client_dep] = lambda: p_client

    return TestClient(app), clients


def test_post_tracks_deduplication_and_structured_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="second_wave.tracks")
    client, async_clients = _build_test_client()
    try:
        with client:
            first = client.post("/api/tracks", json={"activity": "focus", "limit": 5})
            assert first.status_code == 200
            first_ids = [t["id"] for t in first.json()["tracks"]]
            assert len(first_ids) == 5
            assert len(set(first_ids)) == 5

            second = client.post(
                "/api/tracks",
                json={"activity": "focus", "limit": 5, "exclude_ids": first_ids},
            )
            assert second.status_code == 200
            second_ids = [t["id"] for t in second.json()["tracks"]]
            assert len(second_ids) == 5
            assert set(first_ids).isdisjoint(second_ids)
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    # Verify structured non-PII diagnostic logs
    events = [json.loads(r.message) for r in caplog.records if r.name == "second_wave.tracks"]
    assert len(events) == 2
    assert events[0]["event"] == "tracks_fetched"
    assert events[0]["activity"] == "focus"
    assert "bpm_preset" not in events[0]
    assert events[0]["excluded_count"] == 0
    assert events[0]["returned_count"] == 5
    assert events[1]["excluded_count"] == 5
    assert events[1]["returned_count"] == 5
    for record_text in (r.message for r in caplog.records):
        assert SECRET_SENTINEL not in record_text
        assert "127.0.0.1" not in record_text


def test_post_tracks_run_logs_bpm_preset(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="second_wave.tracks")
    client, async_clients = _build_test_client(
        audius_handler=lambda _req: httpx.Response(200, json=_load_fixture("audius_run_medium.json"))
    )
    try:
        with client:
            resp = client.post("/api/tracks", json={"activity": "run", "bpm_preset": "medium", "limit": 5})
            assert resp.status_code == 200
            assert resp.json()["bpm_preset"] == "medium"
            assert len(resp.json()["tracks"]) == 5
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    events = [json.loads(r.message) for r in caplog.records if r.name == "second_wave.tracks"]
    assert events[-1]["event"] == "tracks_fetched"
    assert events[-1]["activity"] == "run"
    assert events[-1]["bpm_preset"] == "medium"


def test_fr007_catalog_unavailable_and_no_secret_leak(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="second_wave.tracks")

    def failing_jamendo(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"Connection failed for {request.url}")

    client, async_clients = _build_test_client(jamendo_handler=failing_jamendo)
    try:
        with client:
            resp = client.post("/api/tracks", json={"activity": "focus"})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 503
    body = resp.json()
    assert body["error"]["code"] == "catalog_unavailable"
    assert "retry" in body["error"]["actions"]
    assert SECRET_SENTINEL not in resp.text

    events = [json.loads(r.message) for r in caplog.records if r.name == "second_wave.tracks"]
    assert events[-1]["event"] == "tracks_error"
    assert events[-1]["error_code"] == "catalog_unavailable"
    for record in caplog.records:
        assert SECRET_SENTINEL not in record.getMessage()


def test_jamendo_headers_next_secret_never_leaks_in_response_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fixture = _load_fixture("jamendo_focus.json")
    fixture["headers"]["next"] = f"https://api.jamendo.com/v3.0/tracks?client_id={SECRET_SENTINEL}&offset=25"

    client, async_clients = _build_test_client(
        jamendo_handler=lambda _req: httpx.Response(200, json=fixture)
    )
    try:
        with client:
            resp = client.post("/api/tracks", json={"activity": "focus", "limit": 5})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 200
    assert SECRET_SENTINEL not in resp.text
    for record in caplog.records:
        assert SECRET_SENTINEL not in record.getMessage()


def test_fr007_empty_results_for_run_suggests_change_bpm(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="second_wave.tracks")
    client, async_clients = _build_test_client(
        audius_handler=lambda _req: httpx.Response(200, json={"data": []})
    )
    try:
        with client:
            resp = client.post("/api/tracks", json={"activity": "run", "bpm_preset": "fast"})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 404
    body = resp.json()
    assert body["error"]["code"] == "empty_results"
    assert body["error"]["actions"] == ["retry", "change_bpm"]

    events = [json.loads(r.message) for r in caplog.records if r.name == "second_wave.tracks"]
    assert events[-1]["event"] == "tracks_error"
    assert events[-1]["error_code"] == "empty_results"


def test_fr007_queue_exhausted_returns_409_without_repeats(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="second_wave.tracks")
    fixture = _load_fixture("jamendo_focus.json")
    all_ids = [item["id"] for item in fixture["results"]]

    client, async_clients = _build_test_client()
    try:
        with client:
            resp = client.post("/api/tracks", json={"activity": "focus", "exclude_ids": all_ids})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 409
    body = resp.json()
    assert body["error"]["code"] == "queue_exhausted"
    assert body["error"]["actions"] == ["new_session"]

    events = [json.loads(r.message) for r in caplog.records if r.name == "second_wave.tracks"]
    assert events[-1]["event"] == "tracks_error"
    assert events[-1]["error_code"] == "queue_exhausted"


# ---------------------------------------------------------------------------
# Integration tests: GET /api/audio (no-cache + SSRF protection)
# ---------------------------------------------------------------------------


def test_audio_proxy_streams_with_no_store_and_forwards_range() -> None:
    seen_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(
            {
                "range": request.headers.get("range", ""),
                "accept-encoding": request.headers.get("accept-encoding", ""),
            }
        )
        return httpx.Response(
            206,
            content=b"0123456789",
            headers={
                "content-type": "audio/mpeg",
                "content-range": "bytes 0-9/100",
                "accept-ranges": "bytes",
            },
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://prod-1.storage.jamendo.com/?trackid=15655&format=mp32"},
                headers={"Range": "bytes=0-9"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 206
    assert resp.content == b"0123456789"
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["pragma"] == "no-cache"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-range"] == "bytes 0-9/100"
    assert seen_headers == [{"range": "bytes=0-9", "accept-encoding": "identity"}]


def test_audio_proxy_follows_allowed_audius_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.audius.co":
            return httpx.Response(
                302,
                headers={"location": "https://creatornode.audius.co/tracks/cidstream/abc"},
            )
        if request.url.host == "creatornode.audius.co":
            return httpx.Response(200, content=b"mp3-stream", headers={"content-type": "audio/mpeg"})
        return httpx.Response(500)

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://api.audius.co/v1/tracks/agVo1/stream"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 200
    assert resp.content == b"mp3-stream"
    assert resp.headers["cache-control"] == "no-store"


def test_audio_proxy_follows_two_hop_audius_r2_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.audius.co":
            return httpx.Response(
                302,
                headers={"location": "https://creatornode.audius.co/tracks/cidstream/abc"},
            )
        if request.url.host == "creatornode.audius.co":
            return httpx.Response(
                307,
                headers={"location": "https://validator.abc123.r2.cloudflarestorage.com/blob/track.mp3"},
            )
        if request.url.host == "validator.abc123.r2.cloudflarestorage.com":
            return httpx.Response(200, content=b"r2-mp3-stream", headers={"content-type": "audio/mpeg"})
        return httpx.Response(500)

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://api.audius.co/v1/tracks/agVo1/stream"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 200
    assert resp.content == b"r2-mp3-stream"
    assert resp.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("bad_url", "expected_status"),
    [
        ("http://prod-1.storage.jamendo.com/?trackid=1", 400),
        ("file:///etc/passwd", 400),
        ("https://user:pass@prod-1.storage.jamendo.com/a.mp3", 400),
        ("https://api.audius.co:99999/a.mp3", 400),
        ("https://api.audius.co:abc/a.mp3", 400),
        ("https://[bad/a.mp3", 400),
        ("https://evil.example.com/audio.mp3", 403),
        ("https://evil-audius.co/audio.mp3", 403),
        ("https://127.0.0.1/secret", 403),
        ("https://169.254.169.254/latest/meta-data/", 403),
        ("https://localhost/audio.mp3", 403),
        ("https://prod-1.storage.jamendo.com:8443/a.mp3", 403),
        ("https://validator.abc123.r2.cloudflarestorage.com/track.mp3", 403),
    ],
)
def test_audio_proxy_rejects_ssrf_urls(bad_url: str, expected_status: int) -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, content=b"should-not-run")

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get("/api/audio", params={"url": bad_url})
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == expected_status
    assert resp.json()["error"]["code"] == "invalid_audio_url"
    assert called is False


def test_audio_proxy_rejects_ssrf_via_open_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.audius.co":
            return httpx.Response(
                302,
                headers={"location": "https://169.254.169.254/latest/meta-data/"},
            )
        raise AssertionError("Proxy must not follow redirect to disallowed host")

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://api.audius.co/v1/tracks/agVo1/stream"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "invalid_audio_url"


class _TrackingStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], closed_counter: list[int]) -> None:
        self._chunks = chunks
        self._closed_counter = closed_counter

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk

    async def aclose(self) -> None:
        self._closed_counter[0] += 1


@pytest.mark.parametrize("bad_content_type", ["text/html; charset=utf-8", "application/javascript"])
def test_audio_proxy_rejects_non_audio_content_type_and_closes_upstream(
    bad_content_type: str,
) -> None:
    closed = [0]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=_TrackingStream([b"<html><script>alert(1)</script></html>"], closed),
            headers={"content-type": bad_content_type},
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://prod-1.storage.jamendo.com/?trackid=15655&format=mp32"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "catalog_unavailable"
    assert closed[0] == 1


def test_audio_proxy_omits_content_length_when_upstream_sends_content_encoding() -> None:
    import gzip

    raw_audio = b"mp3-audio-payload" * 50
    compressed = gzip.compress(raw_audio)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=compressed,
            headers={
                "content-type": "audio/mpeg",
                "content-encoding": "gzip",
                "content-length": str(len(compressed)),
            },
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://prod-1.storage.jamendo.com/?trackid=15655&format=mp32"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 200
    assert resp.content == raw_audio
    assert "content-length" not in resp.headers
    assert resp.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("upstream_status", [404, 500])
def test_audio_proxy_maps_upstream_errors_to_503_and_closes_response(
    upstream_status: int,
) -> None:
    closed = [0]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            upstream_status,
            stream=_TrackingStream([b"upstream error"], closed),
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://prod-1.storage.jamendo.com/?trackid=2034080&format=mp32"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "catalog_unavailable"
    assert closed[0] == 1


def test_audio_proxy_rejects_redirect_limit_overflow_and_closes_hops() -> None:
    closed = [0]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            stream=_TrackingStream([], closed),
            headers={"location": "https://creatornode.audius.co/tracks/cidstream/loop"},
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://api.audius.co/v1/tracks/agVo1/stream"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "catalog_unavailable"
    assert closed[0] == 6


def test_audio_proxy_closes_streams_on_redirect_and_normal_completion() -> None:
    closed = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.audius.co":
            return httpx.Response(
                302,
                stream=_TrackingStream([], closed),
                headers={"location": "https://creatornode.audius.co/tracks/cidstream/ok"},
            )
        return httpx.Response(
            200,
            stream=_TrackingStream([b"chunk1-", b"chunk2"], closed),
            headers={"content-type": "audio/mpeg"},
        )

    client, async_clients = _build_test_client(audio_handler=handler)
    try:
        with client:
            resp = client.get(
                "/api/audio",
                params={"url": "https://api.audius.co/v1/tracks/agVo1/stream"},
            )
    finally:
        for ac in async_clients:
            asyncio.run(ac.aclose())

    assert resp.status_code == 200
    assert resp.content == b"chunk1-chunk2"
    assert resp.headers["x-content-type-options"] == "nosniff"
    # 1 redirect response + 1 final streamed response both closed deterministically
    assert closed[0] == 2


# ---------------------------------------------------------------------------
# Unit tests: _RedactSecretsFilter
# ---------------------------------------------------------------------------


def test_redact_secrets_filter_scrubs_all_secret_params_in_msg_and_args() -> None:
    log_filter = _RedactSecretsFilter()

    # Tuple args containing non-str httpx.URL with from= and client_id=, plus plain str and int
    url_arg = httpx.URL(
        "https://prod-1.storage.jamendo.com/?trackid=1&from=SECRET_FROM&client_id=SECRET_CID&token=SECRET_TOK&signature=SECRET_SIG"
    )
    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="GET %s %s status=%d client_id=MSG_SECRET from=MSG_FROM",
        args=(url_arg, "https://api.jamendo.com/?from=STR_FROM", 200),
        exc_info=None,
    )
    assert log_filter.filter(record) is True
    formatted = record.getMessage()
    for leaked in ("SECRET_FROM", "SECRET_CID", "SECRET_TOK", "SECRET_SIG", "MSG_SECRET", "MSG_FROM", "STR_FROM"):
        assert leaked not in formatted
    assert "client_id=REDACTED" in formatted
    assert "from=REDACTED" in formatted
    assert "token=REDACTED" in formatted
    assert "signature=REDACTED" in formatted
    assert "status=200" in formatted

    # Dict args containing non-str httpx.URL
    dict_record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="url=%(u)s code=%(c)d",
        args={"u": httpx.URL("https://api.jamendo.com/?from=DICT_FROM&client_id=DICT_CID"), "c": 200},
        exc_info=None,
    )
    assert log_filter.filter(dict_record) is True
    dict_formatted = dict_record.getMessage()
    assert "DICT_FROM" not in dict_formatted
    assert "DICT_CID" not in dict_formatted
    assert "from=REDACTED" in dict_formatted
    assert "client_id=REDACTED" in dict_formatted
