#!/usr/bin/env python3
"""Capture deterministic Playwright screenshots of Second Wave (/app) and render the 1200x630 OG cover.

Uses the local Python Playwright installation and spawns the FastAPI app on a free
loopback port with mocked catalog/audio routes so no external network calls happen.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, Route, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
MARKETING_DIR = REPO_ROOT / "marketing"
SCREENS_DIR = MARKETING_DIR / "screens"
STATIC_ASSETS_DIR = REPO_ROOT / "app" / "static" / "assets"
COVER_HTML = MARKETING_DIR / "cover.html"
COVER_PNG = MARKETING_DIR / "cover.png"

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")

DEMO_TRACKS: dict[str, list[dict[str, Any]]] = {
    "focus": [
        {
            "id": "demo-focus-1",
            "title": "Still Paper (Instrumental)",
            "artist": "Marek Solis",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-1.wav",
            "track_url": "https://www.jamendo.com/track/000001",
            "provider": "jamendo",
            "license": "CC BY 3.0",
            "duration_sec": 224,
            "bpm": None,
        },
        {
            "id": "demo-focus-2",
            "title": "Morning Desk",
            "artist": "Hanna Lind",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-2.wav",
            "track_url": "https://www.jamendo.com/track/000002",
            "provider": "jamendo",
            "license": "CC BY 3.0",
            "duration_sec": 241,
            "bpm": None,
        },
        {
            "id": "demo-focus-3",
            "title": "Quiet Library Loops",
            "artist": "Tomas Novak",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-3.wav",
            "track_url": "https://www.jamendo.com/track/000003",
            "provider": "jamendo",
            "license": "CC BY 4.0",
            "duration_sec": 212,
            "bpm": None,
        },
        {
            "id": "demo-focus-4",
            "title": "Soft Keys in October",
            "artist": "Elin Berg",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-4.wav",
            "track_url": "https://www.jamendo.com/track/000004",
            "provider": "jamendo",
            "license": "CC BY 3.0",
            "duration_sec": 258,
            "bpm": None,
        },
        {
            "id": "demo-focus-5",
            "title": "Drafting Notes",
            "artist": "Piotr Kowal",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-5.wav",
            "track_url": "https://www.jamendo.com/track/000005",
            "provider": "jamendo",
            "license": "CC BY 3.0",
            "duration_sec": 203,
            "bpm": None,
        },
        {
            "id": "demo-focus-6",
            "title": "Lamp Study No. 4",
            "artist": "Nora Halvorsen",
            "audio_url": "https://prod-1.jamendo.example/stream/demo-focus-6.wav",
            "track_url": "https://www.jamendo.com/track/000006",
            "provider": "jamendo",
            "license": "CC BY 4.0",
            "duration_sec": 236,
            "bpm": None,
        },
    ],
    "gym": [
        {
            "id": "demo-gym-1",
            "title": "Iron Cadence",
            "artist": "Klangwerk",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-1.wav",
            "track_url": "https://audius.co/klangwerk/iron-cadence",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 198,
            "bpm": None,
        },
        {
            "id": "demo-gym-2",
            "title": "Heavy Floor",
            "artist": "Rostov Bass Club",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-2.wav",
            "track_url": "https://audius.co/rostovbass/heavy-floor",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 184,
            "bpm": None,
        },
        {
            "id": "demo-gym-3",
            "title": "Barbell Drive",
            "artist": "Klangwerk",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-3.wav",
            "track_url": "https://audius.co/klangwerk/barbell-drive",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 206,
            "bpm": None,
        },
        {
            "id": "demo-gym-4",
            "title": "Concrete Rep",
            "artist": "Volt Unit",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-4.wav",
            "track_url": "https://audius.co/voltunit/concrete-rep",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 191,
            "bpm": None,
        },
        {
            "id": "demo-gym-5",
            "title": "Warmup Pulse",
            "artist": "Bram Vester",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-5.wav",
            "track_url": "https://audius.co/bramvester/warmup-pulse",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 215,
            "bpm": None,
        },
        {
            "id": "demo-gym-6",
            "title": "Last Set",
            "artist": "Klangwerk",
            "audio_url": "https://prod-1.audius.example/stream/demo-gym-6.wav",
            "track_url": "https://audius.co/klangwerk/last-set",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 177,
            "bpm": None,
        },
    ],
    "run": [
        {
            "id": "demo-run-1",
            "title": "Tempo 168",
            "artist": "Nordic Stride",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-1.wav",
            "track_url": "https://audius.co/nordicstride/tempo-168",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 215,
            "bpm": 168.0,
        },
        {
            "id": "demo-run-2",
            "title": "Embankment 5K",
            "artist": "Vektor Pace",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-2.wav",
            "track_url": "https://audius.co/vektorpace/embankment-5k",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 204,
            "bpm": 166.0,
        },
        {
            "id": "demo-run-3",
            "title": "Green Light Split",
            "artist": "Nordic Stride",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-3.wav",
            "track_url": "https://audius.co/nordicstride/green-light-split",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 228,
            "bpm": 170.0,
        },
        {
            "id": "demo-run-4",
            "title": "Park Loop",
            "artist": "Soren Mika",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-4.wav",
            "track_url": "https://audius.co/sorenmika/park-loop",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 195,
            "bpm": 164.0,
        },
        {
            "id": "demo-run-5",
            "title": "Steady Cadence",
            "artist": "Linus Berg",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-5.wav",
            "track_url": "https://audius.co/linusberg/steady-cadence",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 210,
            "bpm": 172.0,
        },
        {
            "id": "demo-run-6",
            "title": "Final Kilometre",
            "artist": "Nordic Stride",
            "audio_url": "https://prod-1.audius.example/stream/demo-run-6.wav",
            "track_url": "https://audius.co/nordicstride/final-kilometre",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 221,
            "bpm": 171.0,
        },
    ],
}

DEMO_DURATIONS = {
    "demo-focus-1": 224,
    "demo-gym-1": 198,
    "demo-run-1": 215,
}

SEEK_POSITIONS = {
    "focus": 42,
    "gym": 54,
    "run": 38,
}


def build_silent_wav(duration_sec: int, sample_rate: int = 8000) -> bytes:
    """Create a valid mono 8-bit unsigned PCM silent WAV buffer of exact duration."""
    num_samples = duration_sec * sample_rate
    data_size = num_samples
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        1,  # mono
        sample_rate,
        sample_rate,  # byte rate (8-bit mono)
        1,  # block align
        8,  # bits per sample
        b"data",
        data_size,
    )
    return header + (b"\x80" * data_size)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_server(base_url: str, proc: subprocess.Popen[bytes], timeout_sec: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"uvicorn exited prematurely with code {proc.returncode}: {stderr}")
        try:
            with urllib.request.urlopen(f"{base_url}/api/activities", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for FastAPI at {base_url}: {last_err}")


def fulfill_audio_route(route: Route, wav_cache: dict[str, bytes]) -> None:
    url = route.request.url
    wav_key = "demo-focus-1"
    for key in DEMO_DURATIONS:
        if key in url:
            wav_key = key
            break
    data = wav_cache[wav_key]
    total = len(data)
    range_header = route.request.headers.get("range")
    base_headers = {
        "Content-Type": "audio/wav",
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }

    if range_header:
        match = RANGE_RE.search(range_header)
        if match:
            start_s, end_s = match.groups()
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else total - 1
            end = min(end, total - 1)
            if 0 <= start <= end:
                chunk = data[start : end + 1]
                route.fulfill(
                    status=206,
                    headers={
                        **base_headers,
                        "Content-Range": f"bytes {start}-{end}/{total}",
                        "Content-Length": str(len(chunk)),
                    },
                    body=chunk,
                )
                return

    route.fulfill(
        status=200,
        headers={
            **base_headers,
            "Content-Length": str(total),
        },
        body=data,
    )


def assert_clean_page(page: Page, console_errors: list[str], page_errors: list[str], label: str) -> None:
    error_banner = page.locator("#error-banner")
    if error_banner.is_visible():
        msg = page.locator("#error-message").inner_text()
        raise AssertionError(f"[{label}] #error-banner is visible: {msg}")
    if "hidden" not in (error_banner.get_attribute("class") or "").split():
        raise AssertionError(f"[{label}] #error-banner is missing 'hidden' class")

    pause_warning = page.locator("#pause-warning")
    if pause_warning.is_visible():
        raise AssertionError(f"[{label}] #pause-warning is visible unexpectedly")

    if console_errors:
        raise AssertionError(f"[{label}] console.error detected: {console_errors}")
    if page_errors:
        raise AssertionError(f"[{label}] pageerror detected: {page_errors}")

    overflow = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth })"
    )
    if overflow["scrollWidth"] > overflow["clientWidth"]:
        raise AssertionError(f"[{label}] horizontal overflow: {overflow}")


def capture_player_screen(
    browser: Any,
    base_url: str,
    wav_cache: dict[str, bytes],
    activity: str,
    viewport: dict[str, int],
    output_path: Path,
    theme: str = "light",
) -> None:
    label = f"{activity}-{viewport['width']}x{viewport['height']}-{theme}"
    context = browser.new_context(
        viewport=viewport,
        device_scale_factor=1,
        locale="ru-RU",
        color_scheme=theme,
    )
    console_errors: list[str] = []
    page_errors: list[str] = []

    def route_handler(route: Route) -> None:
        url = route.request.url
        if url.startswith(f"{base_url}/api/tracks") and route.request.method == "POST":
            try:
                payload = route.request.post_data_json or {}
            except Exception:
                payload = {}
            req_activity = payload.get("activity", activity)
            tracks = DEMO_TRACKS.get(req_activity, DEMO_TRACKS[activity])
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"tracks": tracks}, ensure_ascii=False),
            )
            return
        if url.startswith(f"{base_url}/api/audio"):
            fulfill_audio_route(route, wav_cache)
            return
        if url.startswith(base_url) or url.startswith("data:") or url.startswith("blob:"):
            route.continue_()
            return
        route.abort()

    context.route("**/*", route_handler)
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    try:
        page.goto(f"{base_url}/app?activity={activity}", wait_until="networkidle")
        page.evaluate("() => document.fonts.ready")

        if theme == "dark":
            page.locator("#btn-theme-toggle").click()
            page.wait_for_function(
                "() => document.documentElement.getAttribute('data-theme') === 'dark' && !document.documentElement.hasAttribute('data-theme-switching')",
                timeout=5000,
            )

        if activity == "run":
            med_btn = page.locator('#bpm-presets .bpm-btn[data-bpm="medium"]')
            if med_btn.get_attribute("aria-pressed") != "true":
                med_btn.click()

        page.locator("#btn-start-session").click()

        page.wait_for_function(
            "() => { const a = document.getElementById('audio-el'); return a && a.readyState >= 1 && Number.isFinite(a.duration) && a.duration > 0; }",
            timeout=10000,
        )
        page.wait_for_function(
            "() => document.getElementById('time-total').textContent.trim() !== '00:00'",
            timeout=5000,
        )

        # Position track mid-way for a realistic active session frame
        seek_sec = SEEK_POSITIONS[activity]
        page.evaluate(
            """(sec) => {
                const a = document.getElementById('audio-el');
                a.currentTime = Math.min(sec, Math.max(0, a.duration - 1));
            }""",
            seek_sec,
        )

        if activity == "focus":
            page.locator("#btn-focus-toggle").click()
            page.wait_for_function(
                "() => document.getElementById('focus-display').textContent.trim() !== '25:00'",
                timeout=5000,
            )
        elif activity == "gym":
            page.locator('#gym-presets .pill-btn[data-sec="90"]').click()
            page.wait_for_function(
                "() => document.getElementById('gym-display').textContent.trim() !== '00:00' && document.getElementById('gym-display').textContent.trim() !== '01:30'",
                timeout=5000,
            )
        elif activity == "run":
            page.locator("#btn-run-toggle").click()
            page.wait_for_function(
                "() => document.getElementById('run-display').textContent.trim() !== '03:00' && document.getElementById('run-elapsed-time').textContent.trim() !== '00:00'",
                timeout=5000,
            )

        # Let CSS transitions, scrubber bar, and timer settle briefly
        page.wait_for_timeout(450)

        assert_clean_page(page, console_errors, page_errors, label)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output_path), full_page=False)
        print(f"Captured {output_path.relative_to(REPO_ROOT)}")
    finally:
        context.close()


def render_og_cover(browser: Any) -> None:
    context = browser.new_context(
        viewport={"width": 1200, "height": 630},
        device_scale_factor=1,
        locale="ru-RU",
        color_scheme="light",
    )
    console_errors: list[str] = []
    page_errors: list[str] = []

    def route_handler(route: Route) -> None:
        url = route.request.url
        if url.startswith("file://") or url.startswith("data:"):
            route.continue_()
            return
        route.abort()

    context.route("**/*", route_handler)
    page = context.new_page()
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    try:
        page.goto(COVER_HTML.as_uri(), wait_until="load")
        page.evaluate("() => document.fonts.ready")
        page.wait_for_function(
            "() => { const img = document.querySelector('img'); return Boolean(img && img.complete && img.naturalWidth > 0); }",
            timeout=5000,
        )
        page.wait_for_timeout(150)

        if console_errors:
            raise AssertionError(f"[og-cover] console.error detected: {console_errors}")
        if page_errors:
            raise AssertionError(f"[og-cover] pageerror detected: {page_errors}")
        overflow = page.evaluate(
            "() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, sh: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight })"
        )
        if overflow["sw"] > overflow["cw"] or overflow["sh"] > overflow["ch"]:
            raise AssertionError(f"[og-cover] overflow detected: {overflow}")

        page.screenshot(path=str(COVER_PNG), full_page=False)
        print(f"Rendered {COVER_PNG.relative_to(REPO_ROOT)}")
    finally:
        context.close()


def main() -> int:
    SCREENS_DIR.mkdir(parents=True, exist_ok=True)
    STATIC_ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    wav_cache = {key: build_silent_wav(dur) for key, dur in DEMO_DURATIONS.items()}
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["YM_ID"] = ""
    env["YM_COUNTER_ID"] = ""
    env["JAMENDO_CLIENT_ID"] = env.get("JAMENDO_CLIENT_ID", "")

    cmd = [
        "uv",
        "run",
        "--with-requirements",
        "requirements.txt",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        wait_for_server(base_url, proc)
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            try:
                desktop = {"width": 1280, "height": 800}
                mobile = {"width": 390, "height": 844}

                for theme in ("light", "dark"):
                    suffix = "-dark" if theme == "dark" else ""
                    for activity in ("focus", "gym", "run"):
                        capture_player_screen(
                            browser,
                            base_url,
                            wav_cache,
                            activity,
                            desktop,
                            SCREENS_DIR / f"{activity}-desktop{suffix}.png",
                            theme=theme,
                        )
                        capture_player_screen(
                            browser,
                            base_url,
                            wav_cache,
                            activity,
                            mobile,
                            SCREENS_DIR / f"{activity}-mobile{suffix}.png",
                            theme=theme,
                        )

                render_og_cover(browser)
            finally:
                browser.close()

        copies = [
            (SCREENS_DIR / "focus-desktop.png", STATIC_ASSETS_DIR / "screen-focus-desktop.png"),
            (SCREENS_DIR / "gym-desktop.png", STATIC_ASSETS_DIR / "screen-gym-desktop.png"),
            (SCREENS_DIR / "run-desktop.png", STATIC_ASSETS_DIR / "screen-run-desktop.png"),
            (SCREENS_DIR / "focus-desktop-dark.png", STATIC_ASSETS_DIR / "screen-focus-desktop-dark.png"),
            (SCREENS_DIR / "gym-desktop-dark.png", STATIC_ASSETS_DIR / "screen-gym-desktop-dark.png"),
            (SCREENS_DIR / "run-desktop-dark.png", STATIC_ASSETS_DIR / "screen-run-desktop-dark.png"),
            (SCREENS_DIR / "focus-mobile.png", STATIC_ASSETS_DIR / "screen-focus-mobile.png"),
            (SCREENS_DIR / "gym-mobile.png", STATIC_ASSETS_DIR / "screen-gym-mobile.png"),
            (SCREENS_DIR / "run-mobile.png", STATIC_ASSETS_DIR / "screen-run-mobile.png"),
            (SCREENS_DIR / "focus-mobile-dark.png", STATIC_ASSETS_DIR / "screen-focus-mobile-dark.png"),
            (SCREENS_DIR / "gym-mobile-dark.png", STATIC_ASSETS_DIR / "screen-gym-mobile-dark.png"),
            (SCREENS_DIR / "run-mobile-dark.png", STATIC_ASSETS_DIR / "screen-run-mobile-dark.png"),
            (COVER_PNG, STATIC_ASSETS_DIR / "og-cover.png"),
        ]
        for src, dst in copies:
            shutil.copy2(src, dst)
            print(f"Copied {src.relative_to(REPO_ROOT)} -> {dst.relative_to(REPO_ROOT)}")

        return 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


if __name__ == "__main__":
    sys.exit(main())
