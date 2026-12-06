#!/usr/bin/env python3
"""T-01 spike CLI: verify Yandex Music access, audio URLs, TTL/CORS, and wave isolation."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ENV_KEY = "YANDEX_MUSIC_TOKEN"
DEFAULT_STATION = "user:onyourwave"


def load_token(env_file: Path | None = None) -> str:
    """Load YANDEX_MUSIC_TOKEN from .env (if present) and environment."""
    try:
        from dotenv import load_dotenv

        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)
    except ImportError:
        pass

    token = os.environ.get(ENV_KEY, "").strip()
    if not token:
        raise RuntimeError(
            f"Переменная {ENV_KEY} не задана. Запустите scripts/get_yandex_token.py "
            "или укажите токен в .env."
        )
    return token


def sanitize_url(url: str) -> str:
    """Redact path/query from signed audio URLs so secrets are never logged."""
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return "<redacted-url>"
    return f"{parsed.scheme}://{parsed.netloc}/<redacted>"


_URL_RE = re.compile(r"https?://[^\s'\"<>]+")


def sanitize_error_message(exc: BaseException) -> str:
    """Redact any URLs embedded in exception messages (e.g. requests.HTTPError)."""
    raw = str(exc)
    return _URL_RE.sub(lambda m: sanitize_url(m.group(0)), raw)


def _init_client(env_file: Path | None = None) -> Any:
    from yandex_music import Client

    token = load_token(env_file)
    return Client(token).init()


def _track_to_meta(track: Any) -> dict[str, Any]:
    artists = [
        getattr(artist, "name", "")
        for artist in (getattr(track, "artists", None) or [])
        if getattr(artist, "name", "")
    ]
    return {
        "id": str(getattr(track, "id", "")),
        "title": getattr(track, "title", "") or "",
        "artists": artists,
    }


def _fetch_direct_audio_url(client: Any, track_id: str) -> str:
    """Fetch a direct audio URL for track_id without calling play_audio/feedback."""
    tracks = client.tracks([track_id])
    if not tracks:
        raise RuntimeError(f"Трек {track_id} не найден.")
    track = tracks[0]
    download_infos = track.get_download_info(get_direct_links=True)
    if not download_infos:
        raise RuntimeError(f"Для трека {track_id} не получены ссылки на скачивание.")
    # Prefer mp3 with highest bitrate if available
    mp3_infos = [d for d in download_infos if getattr(d, "codec", "") == "mp3"]
    candidates = mp3_infos or download_infos
    best = max(candidates, key=lambda d: getattr(d, "bitrate_in_kbps", 0) or 0)
    direct_link = getattr(best, "direct_link", None) or best.get_direct_link()
    if not direct_link:
        raise RuntimeError(f"Не удалось получить прямую ссылку для трека {track_id}.")
    return str(direct_link)


def _probe_audio_url(url: str, origin: str = "http://localhost:8000") -> dict[str, Any]:
    """Inspect HTTP status and CORS/range headers via HEAD and GET Range requests."""
    import requests

    headers = {"Origin": origin}
    head_resp = requests.head(url, headers=headers, timeout=15, allow_redirects=True)
    range_resp = requests.get(
        url,
        headers={**headers, "Range": "bytes=0-1023"},
        timeout=15,
        allow_redirects=True,
    )
    return {
        "url_host": sanitize_url(url),
        "head_status": head_resp.status_code,
        "head_cors_origin": head_resp.headers.get("Access-Control-Allow-Origin"),
        "head_content_type": head_resp.headers.get("Content-Type"),
        "head_accept_ranges": head_resp.headers.get("Accept-Ranges"),
        "range_status": range_resp.status_code,
        "range_cors_origin": range_resp.headers.get("Access-Control-Allow-Origin"),
        "range_content_type": range_resp.headers.get("Content-Type"),
        "range_accept_ranges": range_resp.headers.get("Accept-Ranges"),
        "range_bytes_received": len(range_resp.content),
    }


def cmd_check_access(args: argparse.Namespace) -> int:
    client = _init_client(args.env_file)
    account = getattr(client.me, "account", None)
    plus = getattr(client.me, "plus", None)
    status = {
        "ok": True,
        "uid": getattr(account, "uid", None),
        "login": getattr(account, "login", None),
        "plus_active": bool(getattr(plus, "has_plus", False)),
        "region": getattr(account, "region", None),
    }
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


def cmd_check_audio(args: argparse.Namespace) -> int:
    client = _init_client(args.env_file)
    track_id = args.track_id
    if not track_id:
        station_tracks = client.rotor_station_tracks(DEFAULT_STATION)
        sequence = getattr(station_tracks, "sequence", None) or []
        if not sequence:
            raise RuntimeError(f"Станция {DEFAULT_STATION} вернула пустую выдачу.")
        track_id = str(sequence[0].track.id)

    direct_url = _fetch_direct_audio_url(client, track_id)
    initial_probe = _probe_audio_url(direct_url, origin=args.origin)
    result: dict[str, Any] = {
        "track_id": track_id,
        "origin_tested": args.origin,
        "initial": initial_probe,
    }

    if args.ttl_wait_minutes > 0:
        print(
            f"Ожидание {args.ttl_wait_minutes} мин перед повторной проверкой TTL...",
            file=sys.stderr,
        )
        time.sleep(args.ttl_wait_minutes * 60)
        result["after_wait_minutes"] = args.ttl_wait_minutes
        result["after_wait"] = _probe_audio_url(direct_url, origin=args.origin)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_snapshot_wave(args: argparse.Namespace) -> int:
    client = _init_client(args.env_file)
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    last_track_id: str | None = None

    while len(collected) < args.count:
        station_tracks = client.rotor_station_tracks(
            args.station,
            queue=last_track_id,
        )
        sequence = getattr(station_tracks, "sequence", None) or []
        if not sequence:
            break
        added_in_batch = 0
        for item in sequence:
            track = getattr(item, "track", None)
            if track is None:
                continue
            meta = _track_to_meta(track)
            if meta["id"] and meta["id"] not in seen_ids:
                seen_ids.add(meta["id"])
                collected.append(meta)
                last_track_id = meta["id"]
                added_in_batch += 1
                if len(collected) >= args.count:
                    break
        if added_in_batch == 0:
            break

    payload = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "station": args.station,
        "requested_count": args.count,
        "count": len(collected),
        "tracks": collected,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Сохранено {len(collected)} треков в {args.out}")
    return 0


def cmd_simulate_isolated(args: argparse.Namespace) -> int:
    import requests

    track_ids: list[str] = []
    if args.snapshot:
        data = json.loads(args.snapshot.read_text(encoding="utf-8"))
        track_ids.extend(str(t["id"]) for t in data.get("tracks", []) if t.get("id"))
    if args.track_ids:
        track_ids.extend(args.track_ids)

    if not track_ids:
        raise RuntimeError("Укажите --track-ids или --snapshot с непустым списком треков.")

    if args.limit is not None:
        track_ids = track_ids[: args.limit]

    client = _init_client(args.env_file)
    summary = {
        "requested": len(track_ids),
        "urls_fetched": 0,
        "bytes_downloaded": 0,
        "play_audio_called": False,
        "feedback_called": False,
        "errors": [],
    }

    for tid in track_ids:
        try:
            url = _fetch_direct_audio_url(client, tid)
            summary["urls_fetched"] += 1
            if not args.no_download and args.range_bytes > 0:
                end_byte = args.range_bytes - 1
                resp = requests.get(
                    url,
                    headers={"Range": f"bytes=0-{end_byte}"},
                    timeout=15,
                )
                resp.raise_for_status()
                summary["bytes_downloaded"] += len(resp.content)
        except Exception as exc:
            summary["errors"].append(
                {"track_id": tid, "error": sanitize_error_message(exc)}
            )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not summary["errors"] else 1


def compare_track_lists(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare two track metadata lists and return overlap/Jaccard/added/removed."""
    before_map = {str(t["id"]): t for t in before if t.get("id")}
    after_map = {str(t["id"]): t for t in after if t.get("id")}

    before_ids = set(before_map)
    after_ids = set(after_map)

    overlap_ids = sorted(before_ids & after_ids)
    union_ids = before_ids | after_ids
    jaccard = len(overlap_ids) / len(union_ids) if union_ids else 1.0

    added = [after_map[tid] for tid in sorted(after_ids - before_ids)]
    removed = [before_map[tid] for tid in sorted(before_ids - after_ids)]

    return {
        "before_count": len(before_ids),
        "after_count": len(after_ids),
        "overlap_count": len(overlap_ids),
        "union_count": len(union_ids),
        "jaccard": round(jaccard, 4),
        "overlap_ids": overlap_ids,
        "added": added,
        "removed": removed,
    }


def _format_track_line(track: dict[str, Any]) -> str:
    artists = ", ".join(track.get("artists") or []) or "Unknown"
    title = track.get("title") or "Untitled"
    return f"- `{track.get('id', '')}` — {artists} — {title}"


def format_comparison_markdown(
    result: dict[str, Any],
    before_label: str = "before",
    after_label: str = "after",
) -> str:
    """Format snapshot comparison as a markdown summary."""
    lines = [
        f"### Сравнение срезов: `{before_label}` → `{after_label}`",
        "",
        "| Метрика | Значение |",
        "| --- | --- |",
        f"| Треков до | {result['before_count']} |",
        f"| Треков после | {result['after_count']} |",
        f"| Совпадений (overlap) | {result['overlap_count']} |",
        f"| Индекс Жаккара | {result['jaccard']:.4f} |",
        f"| Добавлено | {len(result['added'])} |",
        f"| Исчезло | {len(result['removed'])} |",
    ]
    if result["added"]:
        lines.append("")
        lines.append("#### Новые треки (added)")
        lines.extend(_format_track_line(t) for t in result["added"])
    if result["removed"]:
        lines.append("")
        lines.append("#### Исчезнувшие треки (removed)")
        lines.extend(_format_track_line(t) for t in result["removed"])
    return "\n".join(lines)


def cmd_compare_snapshots(args: argparse.Namespace) -> int:
    before_data = json.loads(args.before.read_text(encoding="utf-8"))
    after_data = json.loads(args.after.read_text(encoding="utf-8"))

    result = compare_track_lists(
        before_data.get("tracks", []),
        after_data.get("tracks", []),
    )
    print(
        format_comparison_markdown(
            result,
            before_label=args.before.name,
            after_label=args.after.name,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="T-01 spike CLI для проверки доступа, аудиоссылок и изоляции Яндекс Музыки."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="Путь к .env файлу (по умолчанию: .env в текущей директории).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_access = sub.add_parser("check-access", help="Проверить OAuth-токен и статус аккаунта.")
    p_access.set_defaults(func=cmd_check_access)

    p_audio = sub.add_parser(
        "check-audio",
        help="Получить прямую аудиоссылку (без play_audio), проверить CORS/Range и TTL.",
    )
    p_audio.add_argument("--track-id", default=None, help="ID трека (по умолчанию — первый из Моей волны).")
    p_audio.add_argument("--origin", default="http://localhost:8000", help="Origin-заголовок для проверки CORS.")
    p_audio.add_argument(
        "--ttl-wait-minutes",
        type=float,
        default=0.0,
        help="Подождать N минут и повторно проверить ту же ссылку (например, 15 или 30).",
    )
    p_audio.set_defaults(func=cmd_check_audio)

    p_snap = sub.add_parser("snapshot-wave", help="Сохранить срез треков Моей волны в JSON.")
    p_snap.add_argument("--count", type=int, default=20, help="Количество треков в срезе (по умолчанию: 20).")
    p_snap.add_argument("--station", default=DEFAULT_STATION, help=f"Станция (по умолчанию: {DEFAULT_STATION}).")
    p_snap.add_argument("--out", type=Path, required=True, help="Путь к выходному JSON-файлу.")
    p_snap.set_defaults(func=cmd_snapshot_wave)

    p_sim = sub.add_parser(
        "simulate-isolated",
        help="Запросить прямые аудиоссылки (и опционально первые N байт) без play_audio/feedback.",
    )
    p_sim.add_argument("--track-ids", nargs="*", default=[], help="Список ID треков.")
    p_sim.add_argument("--snapshot", type=Path, default=None, help="JSON-снимок, откуда взять ID треков.")
    p_sim.add_argument("--limit", type=int, default=None, help="Ограничить число обрабатываемых треков.")
    p_sim.add_argument(
        "--range-bytes",
        type=int,
        default=65536,
        help="Сколько байт скачать по Range-запросу (по умолчанию: 65536).",
    )
    p_sim.add_argument("--no-download", action="store_true", help="Только получить URL, не скачивать байты.")
    p_sim.set_defaults(func=cmd_simulate_isolated)

    p_cmp = sub.add_parser("compare-snapshots", help="Сравнить два JSON-снимка Моей волны.")
    p_cmp.add_argument("--before", type=Path, required=True, help="Снимок до прослушивания.")
    p_cmp.add_argument("--after", type=Path, required=True, help="Снимок после прослушивания.")
    p_cmp.set_defaults(func=cmd_compare_snapshots)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"Ошибка: {sanitize_error_message(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
