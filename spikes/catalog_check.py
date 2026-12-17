#!/usr/bin/env python3
"""Phase 0 / D1 catalog contract & availability checker for Second Wave.

Queries Jamendo API v3 (Focus) and Audius API v1 (Gym, Running 3 BPM presets),
validates response contracts and streamability (via HEAD, never downloading audio),
and optionally exports sanitized reference JSON fixtures for unit tests.

Usage:
    python spikes/catalog_check.py
    python spikes/catalog_check.py --save-fixtures tests/fixtures
    python spikes/catalog_check.py --env-file /path/to/.env --stream-sample 3
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from dotenv import load_dotenv
import httpx

JAMENDO_TRACKS_URL = "https://api.jamendo.com/v3.0/tracks/"
AUDIUS_SEARCH_URL = "https://api.audius.co/v1/tracks/search"
AUDIUS_STREAM_URL_TEMPLATE = "https://api.audius.co/v1/tracks/{track_id}/stream"
AUDIUS_WEB_BASE = "https://audius.co"

MIN_UNIQUE_TRACKS = 10

GYM_MOODS = ("Energizing", "Aggressive")
GYM_GENRES = (
    "Electronic",
    "Hip-Hop/Rap",
    "Rock",
    "Metal",
    "Techno",
    "Trap",
    "Hardstyle",
    "Dubstep",
    "Drum & Bass",
)
RUN_GENRES = (
    "Electronic",
    "Hip-Hop/Rap",
    "Drum & Bass",
    "House",
    "Techno",
    "Trap",
    "Dubstep",
    "Hardstyle",
    "Rock",
    "Pop",
    "Trance",
)

SENSITIVE_QUERY_KEYS = frozenset({"client_id", "signature", "token", "from"})


@dataclass(frozen=True)
class QueryProfile:
    key: str
    label: str
    provider: str
    fixture_name: str
    bpm_min: float | None = None
    bpm_max: float | None = None


PROFILES: tuple[QueryProfile, ...] = (
    QueryProfile(
        key="focus",
        label="Фокус (Jamendo)",
        provider="jamendo",
        fixture_name="jamendo_focus.json",
    ),
    QueryProfile(
        key="gym",
        label="Зал (Audius)",
        provider="audius",
        fixture_name="audius_gym.json",
    ),
    QueryProfile(
        key="run_easy",
        label="Бег — Лёгкий 145–160 BPM (Audius)",
        provider="audius",
        fixture_name="audius_run_easy.json",
        bpm_min=145.0,
        bpm_max=160.0,
    ),
    QueryProfile(
        key="run_medium",
        label="Бег — Средний 160–175 BPM (Audius)",
        provider="audius",
        fixture_name="audius_run_medium.json",
        bpm_min=160.0,
        bpm_max=175.0,
    ),
    QueryProfile(
        key="run_fast",
        label="Бег — Быстрый 175–190+ BPM (Audius)",
        provider="audius",
        fixture_name="audius_run_fast.json",
        bpm_min=175.0,
        bpm_max=None,
    ),
)
PROFILES_BY_KEY = {p.key: p for p in PROFILES}


@dataclass
class TrackSummary:
    id: str
    title: str
    artist: str
    audio_url: str
    track_url: str
    provider: str
    license: str
    duration: int | None
    bpm: float | None
    genre: str | None
    mood: str | None


@dataclass
class StreamProbe:
    track_id: str
    status_code: int | None
    redirect_host: str | None
    latency_ms: float
    ok: bool
    error: str | None = None


@dataclass
class CheckResult:
    key: str
    label: str
    provider: str
    http_status: int | None
    latency_ms: float
    raw_count: int
    valid_unique_count: int
    params: dict[str, Any]
    missing_fields_count: int
    bpm_out_of_range_count: int
    stream_probes: list[StreamProbe]
    tracks: list[TrackSummary]
    warnings: list[str]
    error: str | None = None

    @property
    def passed(self) -> bool:
        if self.error is not None or self.http_status != 200:
            return False
        if self.bpm_out_of_range_count > 0:
            return False
        if self.valid_unique_count < MIN_UNIQUE_TRACKS:
            return False
        if self.stream_probes and not any(p.ok for p in self.stream_probes):
            return False
        return True


def _resolve_main_repo_root(start: Path) -> Path | None:
    """Resolve main repository root even when running inside a git worktree."""
    for candidate in (start, *start.parents):
        dot_git = candidate / ".git"
        if dot_git.is_dir():
            return candidate
        if dot_git.is_file():
            text = dot_git.read_text(encoding="utf-8", errors="ignore").strip()
            if text.startswith("gitdir:"):
                gitdir = Path(text.split(":", 1)[1].strip())
                if not gitdir.is_absolute():
                    gitdir = (candidate / gitdir).resolve()
                # Worktree gitdir is <main_repo>/.git/worktrees/<name>
                if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                    return gitdir.parent.parent.parent
    return None


def discover_env_file(explicit_path: Path | None) -> Path | None:
    if explicit_path is not None:
        return explicit_path

    search_roots = [Path.cwd(), Path(__file__).resolve().parent]
    checked: set[Path] = set()
    for root in search_roots:
        for parent in (root, *root.parents):
            env_path = parent / ".env"
            if env_path not in checked:
                checked.add(env_path)
                if env_path.is_file():
                    return env_path
        main_root = _resolve_main_repo_root(root)
        if main_root is not None:
            env_path = main_root / ".env"
            if env_path not in checked:
                checked.add(env_path)
                if env_path.is_file():
                    return env_path
    return None


def _sanitize_url(value: str, secret: str | None) -> str:
    if secret and secret in value:
        value = value.replace(secret, "REDACTED")
    parsed = urlparse(value)
    if not parsed.scheme or not parsed.query:
        return value
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    changed = False
    sanitized_pairs: list[tuple[str, str]] = []
    for k, v in pairs:
        if k.lower() in SENSITIVE_QUERY_KEYS or (secret and secret in v):
            sanitized_pairs.append((k, "REDACTED"))
            changed = True
        else:
            sanitized_pairs.append((k, v))
    if not changed:
        return value
    return urlunparse(parsed._replace(query=urlencode(sanitized_pairs)))


_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_SENSITIVE_KV_RE = re.compile(
    r"(?i)(\b(?:client_id|signature|token|from)=)([^&\s\"'<>]+)"
)


def sanitize_text(value: str, secret: str | None) -> str:
    if secret and secret in value:
        value = value.replace(secret, "REDACTED")
    value = _URL_RE.sub(lambda m: _sanitize_url(m.group(0), secret), value)
    return _SENSITIVE_KV_RE.sub(r"\1REDACTED", value)


def sanitize_value(obj: Any, secret: str | None) -> Any:
    if isinstance(obj, dict):
        return {k: sanitize_value(v, secret) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_value(item, secret) for item in obj]
    if isinstance(obj, str):
        if obj.startswith(("http://", "https://")):
            return _sanitize_url(obj, secret)
        return sanitize_text(obj, secret)
    return obj


def _parse_json_object(resp: httpx.Response) -> tuple[dict[str, Any] | None, str | None]:
    try:
        payload = resp.json()
    except ValueError:
        content_type = resp.headers.get("content-type", "unknown").split(";", 1)[0].strip()
        return None, f"Invalid JSON response (content-type={content_type})"
    if not isinstance(payload, dict):
        return None, f"Unexpected JSON payload type: {type(payload).__name__}"
    return payload, None


def _probe_stream(client: httpx.Client, track_id: str, audio_url: str) -> StreamProbe:
    t0 = time.perf_counter()
    try:
        # HEAD only, without following redirects or downloading audio bodies.
        resp = client.head(audio_url, follow_redirects=False)
        dt_ms = (time.perf_counter() - t0) * 1000
        location = resp.headers.get("location", "")
        redirect_host = urlparse(location).netloc if location else None
        ok = resp.status_code in (200, 206, 301, 302, 303, 307, 308)
        return StreamProbe(
            track_id=track_id,
            status_code=resp.status_code,
            redirect_host=redirect_host,
            latency_ms=round(dt_ms, 1),
            ok=ok,
            error=None if ok else f"Unexpected HTTP {resp.status_code}",
        )
    except httpx.HTTPError as exc:
        dt_ms = (time.perf_counter() - t0) * 1000
        return StreamProbe(
            track_id=track_id,
            status_code=None,
            redirect_host=None,
            latency_ms=round(dt_ms, 1),
            ok=False,
            error=type(exc).__name__,
        )


def _check_jamendo_focus(
    client: httpx.Client,
    profile: QueryProfile,
    client_id: str,
    limit: int,
    stream_sample: int,
) -> tuple[CheckResult, dict[str, Any] | None]:
    public_params = {
        "format": "json",
        "vocalinstrumental": "instrumental",
        "fuzzytags": "ambient+lofi+chillout",
        "speed": "low+medium",
        "groupby": "artist_id",
        "audioformat": "mp32",
        "order": "popularity_total",
        "limit": limit,
    }
    request_params = {**public_params, "client_id": client_id}

    t0 = time.perf_counter()
    try:
        resp = client.get(JAMENDO_TRACKS_URL, params=request_params)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    except httpx.HTTPError as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=None,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=f"Request failed: {type(exc).__name__}",
            ),
            None,
        )

    if resp.status_code != 200:
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=f"HTTP {resp.status_code}",
            ),
            None,
        )

    payload, parse_error = _parse_json_object(resp)
    if parse_error is not None or payload is None:
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=sanitize_text(parse_error or "Invalid JSON response", client_id),
            ),
            None,
        )

    headers = payload.get("headers")
    if not isinstance(headers, dict):
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error="Missing or invalid 'headers' object in Jamendo response",
            ),
            None,
        )

    if headers.get("status") != "success":
        raw_err = f"Jamendo API error code={headers.get('code')}: {headers.get('error_message')}"
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=sanitize_text(raw_err, client_id),
            ),
            None,
        )

    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error="Missing or invalid 'results' list in Jamendo response",
            ),
            None,
        )
    seen_ids: set[str] = set()
    tracks: list[TrackSummary] = []
    missing_fields_count = 0
    warnings: list[str] = []

    for item in raw_results:
        if not isinstance(item, dict):
            missing_fields_count += 1
            continue
        track_id = str(item.get("id") or "").strip()
        title = str(item.get("name") or "").strip()
        artist = str(item.get("artist_name") or "").strip()
        audio_url = str(item.get("audio") or "").strip()
        track_url = str(item.get("shareurl") or "").strip()
        license_url = str(item.get("license_ccurl") or "").strip()

        if not all((track_id, title, artist, audio_url, track_url, license_url)):
            missing_fields_count += 1
            continue
        if track_id in seen_ids:
            continue
        seen_ids.add(track_id)

        duration = item.get("duration")
        tracks.append(
            TrackSummary(
                id=track_id,
                title=title,
                artist=artist,
                audio_url=audio_url,
                track_url=track_url,
                provider="jamendo",
                license=license_url,
                duration=int(duration) if isinstance(duration, (int, float)) else None,
                bpm=None,
                genre=None,
                mood=None,
            )
        )

    if headers.get("next") and client_id in str(headers.get("next")):
        warnings.append(
            "Jamendo echoes client_id in headers.next — must never be logged or forwarded to client."
        )

    probes = [
        _probe_stream(client, t.id, t.audio_url) for t in tracks[: max(0, stream_sample)]
    ]
    failed_probes = [p for p in probes if not p.ok]
    if failed_probes:
        details = ", ".join(f"{p.track_id} ({p.status_code or p.error})" for p in failed_probes)
        warnings.append(
            f"{len(failed_probes)}/{len(probes)} sampled stream HEAD probes failed: {details}."
        )

    return (
        CheckResult(
            key=profile.key,
            label=profile.label,
            provider=profile.provider,
            http_status=resp.status_code,
            latency_ms=latency_ms,
            raw_count=len(raw_results),
            valid_unique_count=len(tracks),
            params=public_params,
            missing_fields_count=missing_fields_count,
            bpm_out_of_range_count=0,
            stream_probes=probes,
            tracks=tracks,
            warnings=warnings,
        ),
        payload,
    )


def _build_audius_params(
    profile: QueryProfile, limit: int
) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    query_pairs: list[tuple[str, str]] = [("sort_method", "popular"), ("limit", str(limit))]
    public_params: dict[str, Any] = {"sort_method": "popular", "limit": limit}

    if profile.key == "gym":
        for mood in GYM_MOODS:
            query_pairs.append(("mood", mood))
        for genre in GYM_GENRES:
            query_pairs.append(("genre", genre))
        public_params["mood"] = list(GYM_MOODS)
        public_params["genre"] = list(GYM_GENRES)
    else:
        if profile.bpm_min is not None:
            query_pairs.append(("bpm_min", str(int(profile.bpm_min))))
            public_params["bpm_min"] = int(profile.bpm_min)
        if profile.bpm_max is not None:
            query_pairs.append(("bpm_max", str(int(profile.bpm_max))))
            public_params["bpm_max"] = int(profile.bpm_max)
        for genre in RUN_GENRES:
            query_pairs.append(("genre", genre))
        public_params["genre"] = list(RUN_GENRES)

    return query_pairs, public_params


def _check_audius(
    client: httpx.Client,
    profile: QueryProfile,
    limit: int,
    stream_sample: int,
) -> tuple[CheckResult, dict[str, Any] | None]:
    query_pairs, public_params = _build_audius_params(profile, limit)

    t0 = time.perf_counter()
    try:
        resp = client.get(AUDIUS_SEARCH_URL, params=query_pairs)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    except httpx.HTTPError as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=None,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=f"Request failed: {type(exc).__name__}",
            ),
            None,
        )

    if resp.status_code != 200:
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=f"HTTP {resp.status_code}",
            ),
            None,
        )

    payload, parse_error = _parse_json_object(resp)
    if parse_error is not None or payload is None:
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error=sanitize_text(parse_error or "Invalid JSON response", None),
            ),
            None,
        )

    raw_results = payload.get("data")
    if not isinstance(raw_results, list):
        return (
            CheckResult(
                key=profile.key,
                label=profile.label,
                provider=profile.provider,
                http_status=resp.status_code,
                latency_ms=latency_ms,
                raw_count=0,
                valid_unique_count=0,
                params=public_params,
                missing_fields_count=0,
                bpm_out_of_range_count=0,
                stream_probes=[],
                tracks=[],
                warnings=[],
                error="Missing or invalid 'data' list in Audius response",
            ),
            None,
        )
    seen_ids: set[str] = set()
    tracks: list[TrackSummary] = []
    missing_fields_count = 0
    bpm_out_of_range_count = 0
    non_streamable_count = 0
    extreme_duration_count = 0

    for item in raw_results:
        if not isinstance(item, dict):
            missing_fields_count += 1
            continue
        is_streamable = (
            item.get("is_streamable") is True
            and item.get("is_stream_gated") is False
            and (item.get("access") or {}).get("stream") is True
        )
        if not is_streamable:
            non_streamable_count += 1
            continue

        track_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        artist = str((item.get("user") or {}).get("name") or "").strip()
        permalink = str(item.get("permalink") or "").strip()
        track_url = f"{AUDIUS_WEB_BASE}{permalink}" if permalink.startswith("/") else ""
        audio_url = AUDIUS_STREAM_URL_TEMPLATE.format(track_id=track_id) if track_id else ""

        if not all((track_id, title, artist, audio_url, track_url)):
            missing_fields_count += 1
            continue
        if track_id in seen_ids:
            continue

        raw_bpm = item.get("bpm")
        bpm = (
            float(raw_bpm)
            if isinstance(raw_bpm, (int, float)) and not isinstance(raw_bpm, bool)
            else None
        )
        if profile.bpm_min is not None:
            if bpm is None or bpm < profile.bpm_min or (
                profile.bpm_max is not None and bpm > profile.bpm_max
            ):
                bpm_out_of_range_count += 1
                continue

        seen_ids.add(track_id)

        raw_dur = item.get("duration")
        duration = int(raw_dur) if isinstance(raw_dur, (int, float)) else None
        if duration is not None and (duration < 90 or duration > 600):
            extreme_duration_count += 1

        tracks.append(
            TrackSummary(
                id=track_id,
                title=title,
                artist=artist,
                audio_url=audio_url,
                track_url=track_url,
                provider="audius",
                license=str(item.get("license") or "Audius Stream"),
                duration=duration,
                bpm=bpm,
                genre=item.get("genre"),
                mood=item.get("mood"),
            )
        )

    warnings: list[str] = []
    if non_streamable_count:
        warnings.append(f"Filtered out {non_streamable_count} gated/non-streamable tracks.")
    if extreme_duration_count:
        warnings.append(
            f"{extreme_duration_count} tracks have duration <90s or >600s (stem drops / DJ sets); consider duration filtering in T-03."
        )
    if bpm_out_of_range_count:
        warnings.append(f"{bpm_out_of_range_count} tracks had BPM outside requested bounds.")

    probes = [
        _probe_stream(client, t.id, t.audio_url) for t in tracks[: max(0, stream_sample)]
    ]
    failed_probes = [p for p in probes if not p.ok]
    if failed_probes:
        details = ", ".join(f"{p.track_id} ({p.status_code or p.error})" for p in failed_probes)
        warnings.append(
            f"{len(failed_probes)}/{len(probes)} sampled stream HEAD probes failed: {details}."
        )

    return (
        CheckResult(
            key=profile.key,
            label=profile.label,
            provider=profile.provider,
            http_status=resp.status_code,
            latency_ms=latency_ms,
            raw_count=len(raw_results),
            valid_unique_count=len(tracks),
            params=public_params,
            missing_fields_count=missing_fields_count,
            bpm_out_of_range_count=bpm_out_of_range_count,
            stream_probes=probes,
            tracks=tracks,
            warnings=warnings,
        ),
        payload,
    )


def _save_sanitized_fixture(
    fixtures_dir: Path,
    filename: str,
    payload: dict[str, Any],
    secret: str | None,
    fixture_limit: int | None = None,
) -> Path:
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    trimmed = dict(payload)
    if fixture_limit is not None and fixture_limit > 0:
        if isinstance(trimmed.get("results"), list):
            trimmed["results"] = trimmed["results"][:fixture_limit]
            if isinstance(trimmed.get("headers"), dict):
                trimmed["headers"] = {
                    **trimmed["headers"],
                    "results_count": len(trimmed["results"]),
                }
        elif isinstance(trimmed.get("data"), list):
            trimmed["data"] = trimmed["data"][:fixture_limit]
    sanitized = sanitize_value(trimmed, secret)
    serialized = json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n"
    if secret and secret in serialized:
        raise RuntimeError(f"Refusing to write fixture {filename}: secret leaked after sanitization")
    out_path = fixtures_dir / filename
    out_path.write_text(serialized, encoding="utf-8")
    return out_path


def _print_summary(results: list[CheckResult], secret: str | None = None) -> None:
    print(f"{'Mode':<12} {'Provider':<8} {'HTTP':<5} {'Latency':>8} {'Valid/Raw':>10} {'Streams':>8} {'Status':<6}")
    print("-" * 66)
    for r in results:
        http_str = str(r.http_status) if r.http_status is not None else "ERR"
        stream_str = (
            f"{sum(1 for p in r.stream_probes if p.ok)}/{len(r.stream_probes)}"
            if r.stream_probes
            else "skip"
        )
        status = "PASS" if r.passed else "FAIL"
        print(
            f"{r.key:<12} {r.provider:<8} {http_str:<5} {r.latency_ms:>6.0f}ms "
            f"{r.valid_unique_count:>4}/{r.raw_count:<5} {stream_str:>8} {status:<6}"
        )
        if r.error:
            print(f"  ERROR: {sanitize_text(r.error, secret)}")
        for w in r.warnings:
            print(f"  WARN:  {sanitize_text(w, secret)}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify Jamendo API v3 (Focus) and Audius API v1 (Gym / Running BPM) contracts and availability."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Optional path to .env containing JAMENDO_CLIENT_ID (auto-discovered if omitted).",
    )
    parser.add_argument(
        "--activity",
        choices=("all", *PROFILES_BY_KEY.keys()),
        default="all",
        help="Which activity preset to check (default: all).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Number of tracks to request per query (default: 25).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="HTTP timeout in seconds (default: 15.0).",
    )
    parser.add_argument(
        "--stream-sample",
        type=int,
        default=3,
        help="Number of stream URLs per mode to verify via HTTP HEAD without downloading audio (0 to skip; default: 3).",
    )
    parser.add_argument(
        "--save-fixtures",
        type=Path,
        default=None,
        help="Directory to write sanitized raw JSON fixtures (e.g., tests/fixtures).",
    )
    parser.add_argument(
        "--fixture-limit",
        type=int,
        default=15,
        help="Max tracks to keep per saved fixture file (0 keeps all; default: 15).",
    )
    parser.add_argument(
        "--json-summary",
        type=Path,
        default=None,
        help="Optional path to write sanitized structured summary JSON.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    env_file = discover_env_file(args.env_file)
    if env_file is not None:
        load_dotenv(env_file, override=False)

    selected_profiles = (
        list(PROFILES) if args.activity == "all" else [PROFILES_BY_KEY[args.activity]]
    )

    jamendo_client_id = os.environ.get("JAMENDO_CLIENT_ID", "").strip()
    needs_jamendo = any(p.provider == "jamendo" for p in selected_profiles)
    if needs_jamendo and not jamendo_client_id:
        print(
            "ERROR: JAMENDO_CLIENT_ID is not set in environment or .env file.",
            file=sys.stderr,
        )
        return 2

    results: list[CheckResult] = []
    transport = httpx.HTTPTransport(retries=2)
    with httpx.Client(timeout=args.timeout, transport=transport) as client:
        for profile in selected_profiles:
            if profile.provider == "jamendo":
                result, raw_payload = _check_jamendo_focus(
                    client, profile, jamendo_client_id, args.limit, args.stream_sample
                )
            else:
                result, raw_payload = _check_audius(
                    client, profile, args.limit, args.stream_sample
                )
            results.append(result)

            if args.save_fixtures is not None and raw_payload is not None and result.passed:
                _save_sanitized_fixture(
                    args.save_fixtures,
                    profile.fixture_name,
                    raw_payload,
                    jamendo_client_id or None,
                    fixture_limit=args.fixture_limit,
                )

    _print_summary(results, secret=jamendo_client_id or None)

    if args.json_summary is not None:
        summary_data = [
            {**asdict(r), "passed": r.passed} for r in results
        ]
        sanitized_summary = sanitize_value(summary_data, jamendo_client_id or None)
        serialized = json.dumps(sanitized_summary, ensure_ascii=False, indent=2) + "\n"
        if jamendo_client_id and jamendo_client_id in serialized:
            raise RuntimeError("Refusing to write summary JSON: secret leaked")
        args.json_summary.parent.mkdir(parents=True, exist_ok=True)
        args.json_summary.write_text(serialized, encoding="utf-8")

    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
