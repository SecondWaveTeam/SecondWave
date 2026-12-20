"""Deterministic offline Playwright E2E test for the Second Wave P1 user flow.

Playwright is intentionally NOT listed in requirements.txt so the default offline
suite skips this test gracefully when Playwright or Chromium is unavailable.
"""

from __future__ import annotations

import importlib.util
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
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest

playwright_sync_api = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright не установлен: для E2E выполните pip install playwright && playwright install chromium",
)

Error = playwright_sync_api.Error
Route = playwright_sync_api.Route
sync_playwright = playwright_sync_api.sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
INSTALL_HINT = (
    "Playwright Chromium не установлен: для E2E выполните "
    "pip install playwright && playwright install chromium"
)

MOCK_TRACKS_BY_ACTIVITY: dict[str, list[dict[str, Any]]] = {
    "focus": [
        {
            "id": "e2e-focus-1",
            "title": "Still Paper (Instrumental)",
            "artist": "Marek Solis",
            "audio_url": "https://prod-1.jamendo.example/stream/e2e-focus-1.wav",
            "track_url": "https://www.jamendo.com/track/000001",
            "provider": "jamendo",
            "license": "CC BY 3.0",
            "duration_sec": 180,
            "bpm": None,
        },
    ],
    "gym": [
        {
            "id": "e2e-gym-1",
            "title": "Iron Cadence",
            "artist": "Klangwerk",
            "audio_url": "https://prod-1.audius.example/stream/e2e-gym-1.wav",
            "track_url": "https://audius.co/klangwerk/iron-cadence",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 180,
            "bpm": None,
        },
    ],
    "run": [
        {
            "id": "e2e-run-1",
            "title": "Sprint Cadence 182",
            "artist": "Nordic Stride",
            "audio_url": "https://prod-1.audius.example/stream/e2e-run-1.wav",
            "track_url": "https://audius.co/nordicstride/sprint-cadence-182",
            "provider": "audius",
            "license": "Audius Standard",
            "duration_sec": 180,
            "bpm": 182.0,
        },
    ],
}


def _build_silent_wav(duration_sec: int = 2, sample_rate: int = 8000) -> bytes:
    """Build a tiny valid mono 8-bit unsigned PCM silent WAV buffer."""
    data_size = duration_sec * sample_rate
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate,
        1,
        8,
        b"data",
        data_size,
    )
    return header + (b"\x80" * data_size)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str, proc: subprocess.Popen[bytes], timeout_sec: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"uvicorn exited prematurely with code {proc.returncode}: {stderr}")
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for FastAPI at {base_url}: {last_err}")


def _uvicorn_command(port: int) -> list[str]:
    if importlib.util.find_spec("uvicorn") is not None:
        return [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ]
    uv_bin = shutil.which("uv")
    if uv_bin is None:
        pytest.skip("Для запуска E2E-сервера нужен uvicorn или uv.")
    return [
        uv_bin,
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


@contextmanager
def _local_server() -> Iterator[str]:
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["YM_ID"] = ""
    env["YM_COUNTER_ID"] = ""
    env["JAMENDO_CLIENT_ID"] = ""

    proc = subprocess.Popen(
        _uvicorn_command(port),
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_server(base_url, proc)
        yield base_url
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def _fulfill_audio_route(route: Any, wav_data: bytes) -> None:
    total = len(wav_data)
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
                chunk = wav_data[start : end + 1]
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
        body=wav_data,
    )


def _assert_no_horizontal_overflow(page: Any, label: str) -> None:
    overflow = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
    )
    assert overflow["scrollWidth"] <= overflow["innerWidth"], (
        f"[{label}] Horizontal overflow detected: {overflow}"
    )


def test_e2e_p1_landing_to_player_flow() -> None:
    wav_data = _build_silent_wav(duration_sec=2)
    console_errors: list[str] = []
    page_errors: list[str] = []
    dialogs: list[str] = []
    tracks_requests: list[dict[str, Any]] = []

    with _local_server() as base_url:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--autoplay-policy=no-user-gesture-required"],
                )
            except Error as exc:
                if "Executable doesn't exist" in str(exc):
                    pytest.skip(INSTALL_HINT)
                raise

            try:
                context = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    device_scale_factor=1,
                    locale="ru-RU",
                    color_scheme="light",
                )

                def route_handler(route: Any) -> None:
                    url = route.request.url
                    if url.startswith(f"{base_url}/api/tracks") and route.request.method == "POST":
                        payload = route.request.post_data_json or {}
                        tracks_requests.append(payload)
                        activity = payload.get("activity", "focus")
                        body = {
                            "activity": activity,
                            "bpm_preset": payload.get("bpm_preset") if activity == "run" else None,
                            "tracks": MOCK_TRACKS_BY_ACTIVITY[activity],
                        }
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps(body, ensure_ascii=False),
                        )
                        return
                    if url.startswith(f"{base_url}/api/audio"):
                        _fulfill_audio_route(route, wav_data)
                        return
                    if url.startswith(base_url) or url.startswith("data:") or url.startswith("blob:"):
                        route.continue_()
                        return
                    route.abort()

                context.route("**/*", route_handler)
                page = context.new_page()
                page.on(
                    "console",
                    lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
                )
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                def on_dialog(dialog: Any) -> None:
                    dialogs.append(f"{dialog.type}: {dialog.message}")
                    dialog.dismiss()

                page.on("dialog", on_dialog)

                # 1. Landing page: toggle dark theme and open player
                page.goto(f"{base_url}/", wait_until="networkidle")
                _assert_no_horizontal_overflow(page, "landing-mobile")

                page.locator("#btn-theme-toggle").click()
                page.wait_for_function(
                    "() => document.documentElement.getAttribute('data-theme') === 'dark'",
                    timeout=5000,
                )

                hero_cta = page.locator('a[data-analytics-open-player="hero"]')
                assert hero_cta.get_attribute("href") == "/app?theme=dark"
                hero_cta.click()
                page.wait_for_url(f"{base_url}/app?theme=dark", timeout=5000)
                assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"

                # 2. Select Run, pick BPM 175–190+, start stream, verify attribution (FR-006)
                page.locator('.tab-btn[data-activity="run"]').click()
                page.locator('#bpm-presets .bpm-btn[data-bpm="fast"]').click()
                assert page.locator('#bpm-presets .bpm-btn[data-bpm="fast"]').get_attribute("aria-pressed") == "true"

                page.locator("#btn-start-session").click()
                page.wait_for_function(
                    "() => document.getElementById('track-title').textContent.trim() === 'Sprint Cadence 182'",
                    timeout=5000,
                )

                assert tracks_requests[-1]["activity"] == "run"
                assert tracks_requests[-1]["bpm_preset"] == "fast"
                assert page.locator("#track-artist").inner_text().strip() == "Nordic Stride"
                track_link = page.locator("#track-link")
                assert track_link.is_visible()
                href = track_link.get_attribute("href") or ""
                assert href.startswith("https://")
                assert track_link.get_attribute("rel") == "noopener noreferrer"

                # 3. Custom Run interval XSS check (live form rejection as plain text)
                page.locator("#btn-run-custom-open").click()
                xss_payload = "<script>alert(1)</script>"
                script_count_before = page.locator("script").count()

                page.locator("#run-custom-run").evaluate(
                    """(el, val) => {
                        el.type = 'text';
                        el.value = val;
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }""",
                    xss_payload,
                )
                page.locator("#btn-run-apply").click()

                run_error = page.locator("#run-custom-error")
                assert run_error.is_visible()
                assert "положительные числа" in run_error.inner_text()
                assert page.locator("script").count() == script_count_before
                assert dialogs == []

                # 4. Reset to valid interval (1/1) and start Run interval timer
                page.locator("#run-custom-run").evaluate(
                    """(el) => {
                        el.type = 'number';
                        el.value = '1';
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }"""
                )
                page.locator("#run-custom-walk").fill("1")
                page.locator("#btn-run-apply").click()
                assert not run_error.is_visible()

                page.locator("#btn-run-toggle").click()
                page.wait_for_function(
                    "() => document.getElementById('run-toggle-label-desktop').textContent.trim() === 'Пауза интервалов'",
                    timeout=5000,
                )

                # 5. Switch to Focus while timer is active -> confirm modal (FR-005)
                page.locator('.tab-btn[data-activity="focus"]').click()
                confirm_modal = page.locator("#confirm-modal")
                assert confirm_modal.is_visible()
                assert "Сбросить таймер и переключить занятие?" in confirm_modal.inner_text()

                page.locator("#btn-confirm-yes").click()
                assert not confirm_modal.is_visible()
                assert page.locator('.tab-btn[data-activity="focus"]').get_attribute("aria-selected") == "true"
                assert not page.locator("#timer-panel-focus").is_hidden()
                assert page.locator("#run-toggle-label-desktop").text_content().strip() == "Старт интервалов"
                assert page.locator("#btn-start-session").is_visible()

                # 6. Switch to Gym tab, verify 60/90/120 presets and start 60 s rest timer
                page.locator('.tab-btn[data-activity="gym"]').click()
                assert page.locator('.tab-btn[data-activity="gym"]').get_attribute("aria-selected") == "true"
                for sec in ("60", "90", "120"):
                    assert page.locator(f'#gym-presets .pill-btn[data-sec="{sec}"]').is_visible()

                page.locator('#gym-presets .pill-btn[data-sec="60"]').click()
                page.wait_for_function(
                    "() => document.getElementById('gym-status-pill').textContent.trim() === 'Отдых идёт'",
                    timeout=5000,
                )
                assert page.locator("#gym-display").inner_text().strip() != "00:00"

                _assert_no_horizontal_overflow(page, "player-mobile-gym")
                assert console_errors == [], f"Unexpected console.error: {console_errors}"
                assert page_errors == [], f"Unexpected pageerror: {page_errors}"
                assert dialogs == [], f"Unexpected browser dialog: {dialogs}"
            finally:
                browser.close()
