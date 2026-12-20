"""P1 end-to-end API, static UI security, and timer unit tests (T-04..T-06)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import create_app
from app.providers.audius import AudiusProvider
from app.providers.jamendo import JamendoProvider
from app.services import TrackService

ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
STATIC_DIR = ROOT / "app" / "static"
TEMPLATES_DIR = ROOT / "app" / "templates"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _make_mocked_client() -> TestClient:
    jamendo_fixture = _load_fixture("jamendo_focus.json")
    audius_fixtures = {
        "gym": _load_fixture("audius_gym.json"),
        "easy": _load_fixture("audius_run_easy.json"),
        "medium": _load_fixture("audius_run_medium.json"),
        "fast": _load_fixture("audius_run_fast.json"),
    }

    def jamendo_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=jamendo_fixture)

    def audius_handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if "bpm_min" in params:
            bpm_min = int(params["bpm_min"])
            if bpm_min == 145:
                payload = audius_fixtures["easy"]
            elif bpm_min == 160:
                payload = audius_fixtures["medium"]
            else:
                payload = audius_fixtures["fast"]
        else:
            payload = audius_fixtures["gym"]
        return httpx.Response(200, json=payload)

    app = create_app()
    jamendo_http = httpx.AsyncClient(transport=httpx.MockTransport(jamendo_handler))
    audius_http = httpx.AsyncClient(transport=httpx.MockTransport(audius_handler))
    service = TrackService(
        providers={
            "jamendo": JamendoProvider(client_id="secret-jamendo-test-key", client=jamendo_http),
            "audius": AudiusProvider(client=audius_http),
        }
    )
    app.dependency_overrides[app.state.get_track_service_dep] = lambda: service
    return TestClient(app)


def test_health_and_static_assets_served() -> None:
    with _make_mocked_client() as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        landing = client.get("/")
        assert landing.status_code == 200
        assert landing.headers.get("cache-control") == "no-cache"
        assert "Second Wave" in landing.text
        assert 'href="/app"' in landing.text
        assert "/static/analytics.js" in landing.text
        assert "/static/favicon.svg" in landing.text

        player = client.get("/app")
        assert player.status_code == 200
        assert player.headers.get("cache-control") == "no-cache"
        assert "Second Wave" in player.text
        assert "/static/analytics.js" in player.text
        assert "/static/timers.js" in player.text
        assert "/static/audio-engine.js" in player.text
        assert "/static/app.js" in player.text
        assert "/static/styles.css" in player.text
        assert "/static/favicon.svg" in player.text

        privacy = client.get("/privacy")
        assert privacy.status_code == 200
        assert privacy.headers.get("cache-control") == "no-cache"
        assert "Политика обработки данных и cookie" in privacy.text
        assert "/static/analytics.js" in privacy.text

        favicon = client.get("/favicon.svg")
        assert favicon.status_code == 200
        assert "image/svg+xml" in favicon.headers.get("content-type", "")
        assert "#0447ff" in favicon.text and "#ff4704" in favicon.text

        assert client.get("/static/index.html").status_code == 404

        for asset in (
            "analytics.js",
            "timers.js",
            "audio-engine.js",
            "app.js",
            "styles.css",
            "landing.css",
            "landing.js",
            "favicon.svg",
        ):
            resp = client.get(f"/static/{asset}")
            assert resp.status_code == 200
            assert len(resp.text) > 100

        for binary_asset in (
            "assets/og-cover.png",
            "assets/screen-focus-desktop.png",
            "assets/screen-gym-desktop.png",
            "assets/screen-run-desktop.png",
            "assets/screen-focus-desktop-dark.png",
            "assets/screen-gym-desktop-dark.png",
            "assets/screen-run-desktop-dark.png",
            "assets/screen-focus-mobile.png",
            "assets/screen-gym-mobile.png",
            "assets/screen-run-mobile.png",
            "assets/screen-focus-mobile-dark.png",
            "assets/screen-gym-mobile-dark.png",
            "assets/screen-run-mobile-dark.png",
        ):
            resp = client.get(f"/static/{binary_asset}")
            assert resp.status_code == 200
            assert len(resp.content) > 1000


def test_landing_and_privacy_invariants() -> None:
    with _make_mocked_client() as client:
        landing = client.get("/")
        assert landing.status_code == 200
        html = landing.text

        for marker in (
            'property="og:title"',
            'property="og:description"',
            'property="og:image"',
            "/static/assets/og-cover.png",
            'name="twitter:card"',
            'href="/static/favicon.svg"',
            'href="/static/landing.css"',
            'src="/static/landing.js"',
            'href="/app"',
            'data-analytics-open-player="hero"',
            'data-analytics-open-player="modes"',
            'data-analytics-open-player="pricing"',
            'role="tablist"',
            'data-mode="focus"',
            'data-mode="gym"',
            'data-mode="run"',
            ">Фокус</button>",
            ">Зал</button>",
            ">Бег</button>",
            "/static/assets/screen-focus-desktop.png",
            "/static/assets/screen-focus-desktop-dark.png",
            "/static/assets/screen-focus-mobile.png",
            "/static/assets/screen-focus-mobile-dark.png",
            'data-preview-card="focus"',
            'data-preview-card="gym"',
            'data-preview-card="run"',
            'data-focus-preset="25-5"',
            'data-focus-preset="50-10"',
            'data-focus-preset="custom"',
            'id="preview-noise-toggle"',
            'id="preview-noise-volume"',
            'id="preview-focus-cue"',
            'data-gym-sec="60"',
            'data-gym-sec="90"',
            'data-gym-sec="120"',
            'id="preview-gym-cue"',
            'data-run-bpm="easy"',
            'data-run-bpm="medium"',
            'data-run-bpm="fast"',
            'data-run-interval="1-1"',
            'data-run-interval="3-1"',
            'data-run-interval="5-1"',
            'id="preview-run-cue"',
            'section-heading-wide',
            'href="/privacy"',
            'data-analytics-feedback="landing"',
            "https://t.me/TapaemHamsterCombat",
        ):
            assert marker in html, f"Missing landing marker: {marker}"

        assert 'data-analytics-open-player="header"' not in html
        assert "header-cta" not in html
        assert "footer-note" not in html
        assert "Учебный некоммерческий проект" not in html

        faq_items = re.findall(r'<details class="faq-item">', html)
        assert len(faq_items) == 6, f"Expected 6 FAQ items, got {len(faq_items)}"

        # No UTM duplication on internal /app links
        app_links = re.findall(r'href="(/app[^"]*)"', html)
        assert app_links
        for href in app_links:
            assert "utm_" not in href, f"Unexpected UTM param on internal link: {href}"

        privacy = client.get("/privacy")
        assert privacy.status_code == 200
        phtml = privacy.text
        for marker in (
            "Яндекс Метрика",
            "ym-disable-keys",
            "sessionStorage",
            "@TapaemHamsterCombat",
            "без регистрации",
            "базы данных",
            'data-analytics-feedback="privacy"',
            'href="/static/landing.css"',
            'src="/static/landing.js"',
        ):
            assert marker in phtml, f"Missing privacy marker: {marker}"

        app_page = client.get("/app")
        assert app_page.status_code == 200
        ahtml = app_page.text
        for marker in (
            'property="og:title"',
            'property="og:description"',
            'property="og:url"',
            'property="og:image"',
            "/app",
            "/static/assets/og-cover.png",
            'name="twitter:card" content="summary_large_image"',
        ):
            assert marker in ahtml, f"Missing /app OG marker: {marker}"
        assert "{{PUBLIC_BASE_URL}}" not in ahtml


def test_frontend_has_no_secrets_trackers_or_yandex_refs() -> None:
    forbidden = (
        "JAMENDO_CLIENT_ID",
        "secret-jamendo-test-key",
        "fonts.googleapis.com",
        "googletagmanager.com",
        "google-analytics.com",
        "music.yandex.ru",
        "yandex-music",
        "localStorage",
    )
    text_suffixes = {".html", ".css", ".js", ".svg"}
    checked = 0
    for base_dir in (STATIC_DIR, TEMPLATES_DIR):
        for path in base_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in text_suffixes:
                continue
            content = path.read_text(encoding="utf-8")
            checked += 1
            for token in forbidden:
                assert token not in content, f"Forbidden token {token!r} found in {path.relative_to(ROOT)}"
    assert checked >= 8


def test_frontend_contains_required_p1_controls_and_fr_elements() -> None:
    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    # FR-001: 3 activities + Run BPM presets
    for marker in (
        'data-activity="focus"',
        'data-activity="gym"',
        'data-activity="run"',
        'data-bpm="easy"',
        'data-bpm="medium"',
        'data-bpm="fast"',
        'id="bpm-pending-hint"',
    ):
        assert marker in html
    # FR-004: Timers & brown noise & pause warning
    for marker in (
        'data-work="25" data-break="5"',
        'data-work="50" data-break="10"',
        'id="focus-custom-work"',
        'id="focus-custom-break"',
        'id="btn-focus-apply"',
        'data-sec="60"',
        'data-sec="90"',
        'data-sec="120"',
        'data-run="1" data-walk="1"',
        'data-run="3" data-walk="1"',
        'data-run="5" data-walk="1"',
        'id="noise-volume"',
        'id="pause-warning"',
    ):
        assert marker in html
    # FR-005, FR-006, FR-007: Confirmation modal, CC-BY attribution, strict error banner
    assert "Сбросить таймер и переключить занятие?" in html
    assert 'id="track-attribution"' in html
    assert 'id="track-link"' in html
    assert 'id="seek-slider"' in html
    assert 'id="error-banner"' in html

    # All 7 <input> elements must disable Webvisor key logging
    inputs = re.findall(r"<input\b[^>]*>", html)
    assert len(inputs) == 7
    for inp in inputs:
        assert "ym-disable-keys" in inp, f"Missing ym-disable-keys on {inp}"

    # Footer links to /privacy
    assert 'href="/privacy"' in html

    # Default audio levels: music 50%, brown noise off (0)
    assert re.search(r'<input[^>]*id="music-volume"[^>]*value="50"', html)
    assert 'id="music-volume-val">50%<' in html
    assert re.search(r'<input[^>]*id="noise-volume"[^>]*value="0"', html)


def test_ym_id_env_validation_and_injection(monkeypatch: pytest.MonkeyPatch) -> None:
    # Unset -> no Metrica script
    monkeypatch.delenv("YM_ID", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    with TestClient(create_app()) as client:
        for route in ("/", "/app", "/privacy"):
            resp = client.get(route)
            assert resp.status_code == 200
            assert "mc.yandex.ru" not in resp.text
            assert "__SW_YM_ID__" not in resp.text

    # Invalid values -> rejected, not injected (including non-ASCII digits)
    for bad_id in ("123<script>", "abc", "1234", "1234567890123", "١٢٣٤٥"):
        monkeypatch.setenv("YM_ID", bad_id)
        with TestClient(create_app()) as client:
            for route in ("/", "/app", "/privacy"):
                resp = client.get(route)
                assert resp.status_code == 200
                assert "mc.yandex.ru" not in resp.text
                assert "<script>alert" not in resp.text
                assert bad_id not in resp.text

    # Invalid PUBLIC_BASE_URL -> falls back to default without injection
    monkeypatch.setenv("YM_ID", "98765432")
    for bad_url in (
        'https://evil.example/" onclick="x',
        "https://user:pass@evil.example",
        "https://@evil.example",
        "https://evil.example?a=1",
        "https://evil.example#top",
        "https://evil.example/a&b",
        "https://evil.example?",
        "https://evil.example#",
    ):
        monkeypatch.setenv("PUBLIC_BASE_URL", bad_url)
        with TestClient(create_app()) as client:
            landing = client.get("/")
            assert landing.status_code == 200
            assert "https://second-wave-dksl.mia0.amvera.tech/" in landing.text
            assert "evil.example" not in landing.text

    # Valid YM_ID & PUBLIC_BASE_URL -> injected cleanly on /, /app, /privacy
    monkeypatch.setenv("YM_ID", "98765432")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.org/")
    with TestClient(create_app()) as client:
        assert client.get("/static/index.html").status_code == 404
        for route in ("/", "/app", "/privacy"):
            resp = client.get(route)
            assert resp.status_code == 200
            assert "mc.yandex.ru/metrika/tag.js" in resp.text
            assert 'window.__SW_YM_ID__ = "98765432";' in resp.text
            assert "webvisor:true" in resp.text
            assert "https://mc.yandex.ru/watch/98765432" in resp.text
        assert 'content="https://example.org/"' in client.get("/").text
        assert 'content="https://example.org/privacy"' in client.get("/privacy").text


def test_p1_end_to_end_session_flow_dedup_and_exhaustion() -> None:
    with _make_mocked_client() as client:
        acts = client.get("/api/activities")
        assert acts.status_code == 200
        ids = [a["activity"] for a in acts.json()["activities"]]
        assert ids == ["focus", "gym", "run"]

        # Focus: verify CC-BY attribution fields and zero duplicates on refill
        first = client.post("/api/tracks", json={"activity": "focus", "limit": 5})
        assert first.status_code == 200
        first_tracks = first.json()["tracks"]
        assert len(first_tracks) == 5
        for tr in first_tracks:
            assert tr["provider"] == "jamendo"
            assert tr["artist"] and tr["title"]
            assert tr["track_url"].startswith("https://")
            assert "secret-jamendo-test-key" not in json.dumps(tr)

        seen = [tr["id"] for tr in first_tracks]
        second = client.post(
            "/api/tracks",
            json={"activity": "focus", "exclude_ids": seen, "limit": 50},
        )
        assert second.status_code == 200
        second_tracks = second.json()["tracks"]
        second_ids = [tr["id"] for tr in second_tracks]
        assert set(seen).isdisjoint(set(second_ids))

        # Exhausting all unique tracks returns 409 queue_exhausted (FR-007)
        all_seen = seen + second_ids
        exhausted = client.post(
            "/api/tracks",
            json={"activity": "focus", "exclude_ids": all_seen, "limit": 5},
        )
        assert exhausted.status_code == 409
        err = exhausted.json()["error"]
        assert err["code"] == "queue_exhausted"
        assert "new_session" in err["actions"]

        # Gym and Run BPM presets work cleanly
        gym = client.post("/api/tracks", json={"activity": "gym", "limit": 5})
        assert gym.status_code == 200
        assert len(gym.json()["tracks"]) > 0

        for preset in ("easy", "medium", "fast"):
            run = client.post(
                "/api/tracks",
                json={"activity": "run", "bpm_preset": preset, "limit": 5},
            )
            assert run.status_code == 200
            assert run.json()["bpm_preset"] == preset
            assert len(run.json()["tracks"]) > 0


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for JS timer unit tests")
def test_js_timers_logic_with_drift_correction_and_validation() -> None:
    timers_path = (STATIC_DIR / "timers.js").as_posix()
    script = f"""
const assert = require('assert');
const {{
  formatClock,
  validateFocusIntervals,
  validateRunIntervals,
  FocusTimer,
  GymRestTimer,
  RunIntervalTimer,
}} = require({json.dumps(timers_path)});

// 1. formatClock
assert.strictEqual(formatClock(0), '00:00');
assert.strictEqual(formatClock(65), '01:05');
assert.strictEqual(formatClock(3661), '01:01:01');

// 2. FocusTimer 25/5 & 50/10 auto-cycling with drift-corrected Date.now()
let now = 1000000;
const focusCues = [];
const ft = new FocusTimer({{ workMin: 25, breakMin: 5, now: () => now, onCue: (e) => focusCues.push(e) }});
assert.strictEqual(ft.getSnapshot().formatted, '25:00');
ft.start();
now += 25 * 60 * 1000 + 2000; // 2s overshoot simulating throttled tab
let snap = ft.tick();
assert.strictEqual(snap.phase, 'break');
assert.strictEqual(snap.completedWorkCycles, 1);
assert.strictEqual(focusCues.length, 1);
assert.strictEqual(focusCues[0].phase, 'break');
assert(Math.abs(snap.remainingSec - (5 * 60 - 2)) < 0.01);

now += 5 * 60 * 1000; // finish break -> back to work
snap = ft.tick();
assert.strictEqual(snap.phase, 'work');
assert.strictEqual(focusCues.length, 2);

ft.setPreset(50, 10);
assert.strictEqual(ft.getSnapshot().formatted, '50:00');
assert.strictEqual(ft.isActive(), false);

assert.strictEqual(validateFocusIntervals(0, 5).ok, false);
assert.strictEqual(validateFocusIntervals(25, 0).ok, false);
assert.strictEqual(validateFocusIntervals(200, 5).ok, false);
assert.strictEqual(validateFocusIntervals(40, 8).ok, true);
ft.setPreset(40, 8);
assert.strictEqual(ft.getSnapshot().formatted, '40:00');

// 3. GymRestTimer 60 / 90 / 120 sec
const gymCues = [];
const gt = new GymRestTimer({{ now: () => now, onCue: (e) => gymCues.push(e) }});
gt.start(60);
now += 30 * 1000;
assert.strictEqual(gt.tick().formatted, '00:30');
now += 31 * 1000;
const gDone = gt.tick();
assert.strictEqual(gDone.running, false);
assert.strictEqual(gDone.formatted, '00:00');
assert.strictEqual(gymCues.length, 1);
assert.strictEqual(gymCues[0].durationSec, 60);

// 4. RunIntervalTimer presets + custom validation + total elapsed
assert.strictEqual(validateRunIntervals(0, 1).ok, false);
assert.strictEqual(validateRunIntervals(-2, 1).ok, false);
assert.strictEqual(validateRunIntervals(3, 0).ok, false);
assert.strictEqual(validateRunIntervals('abc', 1).ok, false);
assert.strictEqual(validateRunIntervals(200, 1).ok, false);
assert.strictEqual(validateRunIntervals(4, 2).ok, true);

const runCues = [];
const rt = new RunIntervalTimer({{ runMin: 3, walkMin: 1, now: () => now, onCue: (e) => runCues.push(e) }});
rt.start();
now += 3 * 60 * 1000;
let rSnap = rt.tick();
assert.strictEqual(rSnap.phase, 'walk');
assert.strictEqual(rSnap.formattedElapsed, '03:00');
assert.strictEqual(runCues[0].phase, 'walk');
now += 1 * 60 * 1000;
rSnap = rt.tick();
assert.strictEqual(rSnap.phase, 'run');
assert.strictEqual(rSnap.completedIntervals, 1);
assert.strictEqual(rSnap.formattedElapsed, '04:00');

console.log('ALL_JS_TIMER_TESTS_PASSED');
"""
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node timer tests failed:\n{res.stderr}\n{res.stdout}"
    assert "ALL_JS_TIMER_TESTS_PASSED" in res.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for JS analytics unit tests")
def test_js_analytics_active_session_tracker_and_error_allowlist() -> None:
    analytics_path = (STATIC_DIR / "analytics.js").as_posix()
    script = f"""
const assert = require('assert');
const {{
  ERROR_CODE_ALLOWLIST,
  ActiveSessionTracker,
  normalizeErrorCode,
  sanitizeParams,
  trackGoal,
}} = require({json.dumps(analytics_path)});

// 1. Allowlist has exact 10 known codes and rejects arbitrary values
assert.strictEqual(ERROR_CODE_ALLOWLIST.length, 10);
assert.strictEqual(normalizeErrorCode('rate_limited'), 'rate_limited');
assert.strictEqual(normalizeErrorCode('autoplay_blocked'), 'autoplay_blocked');
assert.strictEqual(normalizeErrorCode('https://secret.example/?token=123'), 'audio_stream_error');
assert.strictEqual(normalizeErrorCode('unexpected', 'catalog_unavailable'), 'catalog_unavailable');
assert.strictEqual(normalizeErrorCode(null, 'not_in_list'), 'audio_stream_error');

// 1b. sanitizeParams filters keys, truncates strings to 64 chars, and defaults playback_error
const longVal = 'x'.repeat(80);
assert.deepStrictEqual(
  sanitizeParams('open_player', {{
    source: '  ' + longVal + '  ',
    activity: 'focus',
    track_url: 'https://example.org/secret',
    email: 'user@example.org',
    page: 'landing',
  }}),
  {{
    source: 'x'.repeat(64),
    activity: 'focus',
    page: 'landing',
  }}
);
assert.deepStrictEqual(
  sanitizeParams('playback_error', {{ activity: 'run' }}),
  {{ activity: 'run', error_code: 'audio_stream_error' }}
);
assert.deepStrictEqual(
  sanitizeParams('playback_error', undefined),
  {{ error_code: 'audio_stream_error' }}
);
assert.deepStrictEqual(
  sanitizeParams('playback_error', {{ error_code: 'bogus_code', activity: 'gym' }}),
  {{ error_code: 'audio_stream_error', activity: 'gym' }}
);
assert.strictEqual(sanitizeParams('open_player', {{ secret: 'nope' }}), undefined);

// 1c. trackGoal safe no-op when window / __SW_YM_ID__ / window.ym are missing or invalid
assert.strictEqual(trackGoal('open_player', {{ source: 'hero' }}), false);
const ymCalls = [];
global.window = {{ __SW_YM_ID__: '١٢٣٤٥', ym: (...args) => ymCalls.push(args) }};
assert.strictEqual(trackGoal('open_player', {{ source: 'hero' }}), false);
global.window = {{ __SW_YM_ID__: '1234', ym: (...args) => ymCalls.push(args) }};
assert.strictEqual(trackGoal('open_player', {{ source: 'hero' }}), false);
global.window = {{ __SW_YM_ID__: '12345678' }};
assert.strictEqual(trackGoal('open_player', {{ source: 'hero' }}), false);
global.window = {{
  __SW_YM_ID__: '12345678',
  ym: (...args) => ymCalls.push(args),
}};
assert.strictEqual(
  trackGoal('playback_error', {{ activity: 'focus', track_url: 'https://evil.example' }}),
  true
);
assert.strictEqual(ymCalls.length, 1);
assert.deepStrictEqual(ymCalls[0], [
  12345678,
  'reachGoal',
  'playback_error',
  {{ activity: 'focus', error_code: 'audio_stream_error' }},
]);
delete global.window;

// 2. ActiveSessionTracker: 180s threshold, fires once, dt clamped to 2.0s
const tracker = new ActiveSessionTracker('focus');
let t = 10000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);
assert.strictEqual(tracker.elapsedSec, 0);

// Clock rollback (negative dt) does not subtract elapsed time
tracker.elapsedSec = 5;
t -= 60 * 1000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);
assert.strictEqual(tracker.elapsedSec, 5);
tracker.elapsedSec = 0;
t = 10000;
tracker.reset('focus');
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);

// Non-finite nowMs clears lastTickMs and never poisons elapsedSec
for (const badNow of [NaN, Infinity, -Infinity]) {{
  assert.strictEqual(tracker.tick({{ nowMs: badNow, isPlaying: true, isTimerRunning: true }}), false);
  assert.strictEqual(Number.isFinite(tracker.elapsedSec), true);
  assert.strictEqual(tracker.lastTickMs, null);
}}
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);

// Background-tab jump of 5 minutes clamps to 2.0s
t += 5 * 60 * 1000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);
assert.strictEqual(tracker.elapsedSec, 2);

// Pause does not accumulate time and clears lastTickMs
t += 60 * 1000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: false, isTimerRunning: true }}), false);
assert.strictEqual(tracker.elapsedSec, 2);

// Resume sets baseline without counting gap
t += 30 * 1000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);
assert.strictEqual(tracker.elapsedSec, 2);

// Non-running timer (e.g., between Gym rest intervals) pauses accumulation without resetting
t += 500;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: false }}), false);
assert.strictEqual(tracker.elapsedSec, 2);

// Multiple Gym rest timers accumulate in the same session
tracker.activity = 'gym';
let firedCount = 0;
for (let i = 0; i < 180; i += 1) {{
  t += 1000;
  if (tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }})) {{
    firedCount += 1;
  }}
}}
assert.strictEqual(firedCount, 1);
assert.strictEqual(tracker.fired, true);
assert(tracker.elapsedSec >= 180);

// Subsequent ticks never fire again
t += 1000;
assert.strictEqual(tracker.tick({{ nowMs: t, isPlaying: true, isTimerRunning: true }}), false);

// Reset clears state completely
tracker.reset('run');
assert.strictEqual(tracker.activity, 'run');
assert.strictEqual(tracker.elapsedSec, 0);
assert.strictEqual(tracker.fired, false);
assert.strictEqual(tracker.lastTickMs, null);
assert.strictEqual(tracker.started, false);

console.log('ALL_JS_ANALYTICS_TESTS_PASSED');
"""
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node analytics tests failed:\n{res.stderr}\n{res.stdout}"
    assert "ALL_JS_ANALYTICS_TESTS_PASSED" in res.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for JS audio engine unit tests")
def test_js_audio_engine_playback_state_and_error_suppression() -> None:
    engine_path = (STATIC_DIR / "audio-engine.js").as_posix()
    script = f"""
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');

function createFakeAudio() {{
  const listeners = new Map();
  let srcVal = '';
  const el = {{
    paused: true,
    ended: false,
    seeking: false,
    readyState: 0,
    volume: 1,
    duration: 180,
    currentTime: 0,
    crossOrigin: '',
    preload: '',
    playImpl: async () => {{ el.paused = false; }},
    addEventListener(type, fn) {{
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    }},
    dispatch(type) {{
      for (const fn of (listeners.get(type) || [])) fn();
    }},
    getAttribute(name) {{
      return name === 'src' && srcVal ? srcVal : null;
    }},
    removeAttribute(name) {{
      if (name === 'src') srcVal = '';
    }},
    load() {{}},
    play() {{
      return el.playImpl();
    }},
    pause() {{
      el.paused = true;
      el.dispatch('pause');
    }},
  }};
  Object.defineProperty(el, 'src', {{
    get: () => srcVal,
    set: (v) => {{ srcVal = String(v); }},
    enumerable: true,
  }});
  return el;
}}

global.window = {{}};
vm.runInThisContext(fs.readFileSync({json.dumps(engine_path)}, 'utf8'));
const AudioEngine = global.SecondWaveAudioEngine;

(async () => {{
  const errors = [];
  const fakeAudio = createFakeAudio();
  const engine = new AudioEngine({{
    audioElement: fakeAudio,
    onPlayError: (msg) => errors.push(msg),
  }});

  // Initial state: not playing
  assert.strictEqual(engine.isActuallyPlaying(), false);

  // Start valid track and transition through buffering/seeking/play/pause/ended/stopAll
  await engine.playTrack({{ audio_url: 'https://example.org/t1.mp3', title: 'T1', artist: 'A1' }}, 'Фокус');
  assert.strictEqual(engine.isActuallyPlaying(), false); // still buffering, readyState < 3

  fakeAudio.readyState = 4;
  fakeAudio.dispatch('canplay');
  assert.strictEqual(engine.isActuallyPlaying(), true);

  fakeAudio.dispatch('waiting');
  assert.strictEqual(engine.isActuallyPlaying(), false);

  fakeAudio.dispatch('timeupdate');
  assert.strictEqual(engine.isActuallyPlaying(), true);

  fakeAudio.dispatch('stalled');
  assert.strictEqual(engine.isActuallyPlaying(), false);

  fakeAudio.dispatch('canplay');
  assert.strictEqual(engine.isActuallyPlaying(), true);

  fakeAudio.seeking = true;
  fakeAudio.dispatch('seeking');
  assert.strictEqual(engine.isActuallyPlaying(), false);

  fakeAudio.seeking = false;
  fakeAudio.readyState = 2;
  fakeAudio.dispatch('seeked');
  assert.strictEqual(engine.isActuallyPlaying(), false); // still < 3

  fakeAudio.readyState = 3;
  fakeAudio.dispatch('seeked');
  assert.strictEqual(engine.isActuallyPlaying(), true);

  // Mid-playback error after playTrack resolved MUST fire onPlayError exactly once
  fakeAudio.dispatch('error');
  assert.strictEqual(errors.length, 1);

  // Pause & ended
  fakeAudio.pause();
  assert.strictEqual(engine.isActuallyPlaying(), false);

  fakeAudio.paused = false;
  fakeAudio.ended = true;
  fakeAudio.dispatch('ended');
  assert.strictEqual(engine.isActuallyPlaying(), false);

  // stopAll clears state and suppresses spurious error
  engine.stopAll();
  assert.strictEqual(engine.isActuallyPlaying(), false);
  fakeAudio.dispatch('error');
  assert.strictEqual(errors.length, 1);

  // Error emitted DURING playTrack (before rejection) is suppressed (auto-skip path handles it)
  fakeAudio.playImpl = async () => {{
    fakeAudio.dispatch('error');
    const e = new Error('load failed');
    e.name = 'NotSupportedError';
    throw e;
  }};
  await assert.rejects(() => engine.playTrack({{ audio_url: 'https://example.org/bad1.mp3', title: 'B1', artist: 'A' }}, 'Фокус'));
  assert.strictEqual(errors.length, 1);

  // Late error emitted RIGHT AFTER playTrack rejects is also suppressed
  fakeAudio.playImpl = async () => {{
    const e = new Error('load failed');
    e.name = 'NotSupportedError';
    throw e;
  }};
  await assert.rejects(() => engine.playTrack({{ audio_url: 'https://example.org/bad2.mp3', title: 'B2', artist: 'A' }}, 'Фокус'));
  fakeAudio.dispatch('error');
  assert.strictEqual(errors.length, 1);

  // Subsequent NotAllowedError -> resume -> mid-playback error MUST fire onPlayError once
  fakeAudio.playImpl = async () => {{
    const e = new Error('autoplay blocked');
    e.name = 'NotAllowedError';
    throw e;
  }};
  await assert.rejects(() => engine.playTrack({{ audio_url: 'https://example.org/t2.mp3', title: 'T2', artist: 'A' }}, 'Фокус'));
  fakeAudio.playImpl = async () => {{ fakeAudio.paused = false; fakeAudio.ended = false; fakeAudio.readyState = 4; }};
  await engine.resume();
  fakeAudio.dispatch('playing');
  fakeAudio.dispatch('error');
  assert.strictEqual(errors.length, 2);

  console.log('ALL_JS_AUDIO_ENGINE_TESTS_PASSED');
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node audio engine tests failed:\n{res.stderr}\n{res.stdout}"
    assert "ALL_JS_AUDIO_ENGINE_TESTS_PASSED" in res.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for JS audio engine unit tests")
def test_js_audio_engine_defaults_and_cue_ducking() -> None:
    engine_path = (STATIC_DIR / "audio-engine.js").as_posix()
    script = f"""
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');

function createAudioParam(initial = 0) {{
  const events = [];
  const param = {{
    value: initial,
    events,
    cancelScheduledValues(t) {{
      for (let i = events.length - 1; i >= 0; i -= 1) {{
        if (events[i].t >= t) events.splice(i, 1);
      }}
      events.push({{ op: 'cancel', t }});
    }},
    setValueAtTime(v, t) {{
      assert(Number.isFinite(v) && Number.isFinite(t), 'setValueAtTime must use finite numbers');
      param.value = v;
      events.push({{ op: 'set', v, t }});
    }},
    linearRampToValueAtTime(v, t) {{
      assert(Number.isFinite(v) && Number.isFinite(t), 'linearRampToValueAtTime must use finite numbers');
      events.push({{ op: 'linear', v, t }});
    }},
    exponentialRampToValueAtTime(v, t) {{
      assert(Number.isFinite(v) && v > 0 && Number.isFinite(t), 'exponentialRampToValueAtTime must use finite positive value');
      events.push({{ op: 'exp', v, t }});
    }},
    setTargetAtTime(v, t, tc) {{
      assert(Number.isFinite(v) && Number.isFinite(t) && Number.isFinite(tc) && tc > 0);
      param.value = v;
      events.push({{ op: 'target', v, t, tc }});
    }},
  }};
  return param;
}}

function createFakeAudio() {{
  return {{
    paused: true,
    ended: false,
    seeking: false,
    readyState: 0,
    volume: 1,
    crossOrigin: '',
    preload: '',
    addEventListener() {{}},
    getAttribute() {{ return null; }},
    removeAttribute() {{}},
    load() {{}},
    pause() {{}},
  }};
}}

const oscillators = [];
const gainNodes = [];
let ctxTime = 10;

class FakeAudioContext {{
  constructor() {{
    this.state = 'running';
    this.destination = {{ kind: 'destination' }};
  }}
  get currentTime() {{ return ctxTime; }}
  resume() {{ return Promise.resolve(); }}
  createGain() {{
    const node = {{
      kind: 'gain',
      gain: createAudioParam(1),
      connections: [],
      connect(dest) {{ this.connections.push(dest); return dest; }},
    }};
    gainNodes.push(node);
    return node;
  }}
  createDynamicsCompressor() {{
    return {{
      kind: 'compressor',
      threshold: {{ value: 0 }},
      knee: {{ value: 0 }},
      ratio: {{ value: 1 }},
      attack: {{ value: 0 }},
      release: {{ value: 0 }},
      connections: [],
      connect(dest) {{ this.connections.push(dest); return dest; }},
    }};
  }}
  createMediaElementSource() {{
    return {{ kind: 'media', connections: [], connect(dest) {{ this.connections.push(dest); return dest; }} }};
  }}
  createOscillator() {{
    const osc = {{
      type: 'sine',
      frequency: createAudioParam(440),
      connections: [],
      startedAt: null,
      stoppedAt: null,
      connect(dest) {{ this.connections.push(dest); return dest; }},
      start(t) {{ assert(Number.isFinite(t)); this.startedAt = t; }},
      stop(t) {{ assert(Number.isFinite(t) && t > this.startedAt); this.stoppedAt = t; }},
    }};
    oscillators.push(osc);
    return osc;
  }}
}}

global.window = {{ AudioContext: FakeAudioContext }};
vm.runInThisContext(fs.readFileSync({json.dumps(engine_path)}, 'utf8'));
const AudioEngine = global.SecondWaveAudioEngine;

(async () => {{
  const engine = new AudioEngine({{ audioElement: createFakeAudio() }});
  assert.strictEqual(engine.musicVolume, 0.5);
  assert.strictEqual(engine.noiseVolume, 0);

  // 1. Focus cue: 4 sine tones -> masterGain (bypassing musicGain), duck to 0.2x with hold covering full cue
  await engine.playCue('focus');
  const expectedTarget = 0.25; // 0.5^2 perceptual gain
  const expectedDuck = expectedTarget * 0.2;
  assert.strictEqual(oscillators.length, 4);
  for (const osc of oscillators) {{
    assert.strictEqual(osc.type, 'sine');
    assert.strictEqual(osc.connections.length, 1);
    const env = osc.connections[0];
    assert.strictEqual(env.connections[0], engine.masterGain);
    assert.notStrictEqual(env.connections[0], engine.musicGain);
  }}
  const mgEvents = engine.musicGain.gain.events;
  const set0 = mgEvents.find((e) => e.op === 'set' && e.t === 10);
  const rampDown = mgEvents.find((e) => e.op === 'linear' && Math.abs(e.v - expectedDuck) < 1e-6);
  const hold = mgEvents.find((e) => e.op === 'set' && Math.abs(e.v - expectedDuck) < 1e-6 && e.t >= 11.46);
  const rampUp = mgEvents.find((e) => e.op === 'linear' && Math.abs(e.v - expectedTarget) < 1e-6 && e.t > hold.t);
  assert(set0 && Math.abs(set0.v - expectedTarget) < 1e-6);
  assert(rampDown && hold && rampUp);

  // 2. Repeated playCue during active ducking MUST NOT jump back to full targetVol
  ctxTime = 10.5;
  engine.musicGain.gain.value = expectedDuck;
  engine.musicGain.gain.events.length = 0;
  await engine.playCue('run');
  assert.strictEqual(oscillators.length, 10); // 4 focus + 6 run
  const runOscs = oscillators.slice(4);
  let maxEnd = 0;
  for (const osc of runOscs) {{
    assert.strictEqual(osc.type, 'triangle');
    maxEnd = Math.max(maxEnd, osc.stoppedAt);
  }}
  const repeatSet = engine.musicGain.gain.events.find((e) => e.op === 'set' && e.t === 10.5);
  assert(repeatSet && Math.abs(repeatSet.v - expectedDuck) < 1e-6, 'Repeat cue jumped back to full volume');
  const repeatHold = engine.musicGain.gain.events.find((e) => e.op === 'set' && Math.abs(e.v - expectedDuck) < 1e-6 && e.t > 10.5);
  assert(repeatHold && repeatHold.t >= maxEnd - 0.02, 'Hold window must cover last Gym/Run note');

  // 3. setMusicVolume(0) during active ducking cancels scheduled ramps and never unmutes
  ctxTime = 11.0;
  engine.setMusicVolume(0);
  const afterMute = engine.musicGain.gain.events;
  const futureRamps = afterMute.filter((e) => (e.op === 'linear' || e.op === 'set') && e.t >= 11.0);
  assert.strictEqual(futureRamps.length, 0, 'Pending ducking ramps must be cancelled on mute');
  const muteTarget = afterMute.find((e) => e.op === 'target' && e.t === 11.0);
  assert(muteTarget && muteTarget.v === 0, 'Mute must immediately target 0');
  assert.strictEqual(engine.musicVolume, 0);
  assert.strictEqual(engine._duckUntil, 0);

  console.log('ALL_JS_CUE_DUCKING_TESTS_PASSED');
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node cue ducking tests failed:\n{res.stderr}\n{res.stdout}"
    assert "ALL_JS_CUE_DUCKING_TESTS_PASSED" in res.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required for JS landing theme tests")
def test_js_landing_theme_query_propagation() -> None:
    landing_js_path = (STATIC_DIR / "landing.js").as_posix()
    script = f"""
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');

function makeEl(attrs = {{}}) {{
  const map = new Map(Object.entries(attrs));
  const listeners = new Map();
  return {{
    getAttribute: (k) => (map.has(k) ? map.get(k) : null),
    setAttribute: (k, v) => map.set(k, String(v)),
    removeAttribute: (k) => map.delete(k),
    addEventListener: (t, fn) => listeners.set(t, fn),
    click: () => listeners.get('click')?.(),
  }};
}}

const root = makeEl({{ 'data-theme': 'light' }});
const meta = makeEl({{ content: '#fdfcfc' }});
const toggle = makeEl({{ 'aria-label': 'Включить тёмную тему' }});
const anchors = [
  makeEl({{ href: '/' }}),
  makeEl({{ href: '/app' }}),
  makeEl({{ href: '/app?activity=run' }}),
  makeEl({{ href: '/privacy' }}),
  makeEl({{ href: '#modes' }}),
  makeEl({{ href: 'https://www.jamendo.com/' }}),
];

global.document = {{
  documentElement: root,
  getElementById: (id) => ({{ 'meta-theme-color': meta, 'btn-theme-toggle': toggle }}[id] || null),
  querySelectorAll: (sel) => (sel === 'a[href]' ? anchors : []),
}};
global.window = {{
  location: {{ origin: 'https://second-wave.example', search: '?theme=dark' }},
  requestAnimationFrame: (cb) => cb(),
}};

vm.runInThisContext(fs.readFileSync({json.dumps(landing_js_path)}, 'utf8'));

assert.strictEqual(root.getAttribute('data-theme'), 'dark');
assert.strictEqual(anchors[0].getAttribute('href'), '/?theme=dark');
assert.strictEqual(anchors[1].getAttribute('href'), '/app?theme=dark');
assert.strictEqual(anchors[2].getAttribute('href'), '/app?activity=run&theme=dark');
assert.strictEqual(anchors[3].getAttribute('href'), '/privacy?theme=dark');
assert.strictEqual(anchors[4].getAttribute('href'), '#modes');
assert.strictEqual(anchors[5].getAttribute('href'), 'https://www.jamendo.com/');

toggle.click();
assert.strictEqual(root.getAttribute('data-theme'), 'light');
assert.strictEqual(anchors[0].getAttribute('href'), '/');
assert.strictEqual(anchors[1].getAttribute('href'), '/app');
assert.strictEqual(anchors[2].getAttribute('href'), '/app?activity=run');
assert.strictEqual(anchors[3].getAttribute('href'), '/privacy');
assert.strictEqual(anchors[4].getAttribute('href'), '#modes');
assert.strictEqual(anchors[5].getAttribute('href'), 'https://www.jamendo.com/');

console.log('ALL_JS_THEME_PROPAGATION_TESTS_PASSED');
"""
    res = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Node theme propagation test failed:\n{res.stderr}\n{res.stdout}"
    assert "ALL_JS_THEME_PROPAGATION_TESTS_PASSED" in res.stdout
