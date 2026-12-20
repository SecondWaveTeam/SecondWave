"""Audius API v1 provider for Gym and Run activities."""

from __future__ import annotations

from typing import Any

import httpx

from app.activities import GYM_CONFIG, GYM_GENRES, RUN_CONFIG, RUN_GENRES
from app.errors import CatalogUnavailableError
from app.models import (
    BpmRange,
    GymTracksRequest,
    RunTracksRequest,
    TrackItem,
    TracksRequest,
)

AUDIUS_SEARCH_URL = "https://api.audius.co/v1/tracks/search"
AUDIUS_STREAM_URL_TEMPLATE = "https://api.audius.co/v1/tracks/{track_id}/stream"
AUDIUS_WEB_BASE = "https://audius.co"

MIN_TRACK_DURATION_SEC = 90
MAX_TRACK_DURATION_SEC = 600
DEFAULT_FETCH_LIMIT = 25
MAX_FETCH_LIMIT = 100


def _non_empty_str(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class AudiusProvider:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self._client = client
        self._timeout_sec = timeout_sec

    def _build_params(
        self, request: GymTracksRequest | RunTracksRequest
    ) -> list[tuple[str, str]]:
        # Over-fetch slightly to compensate for DJ-set / short-stem duration filtering.
        fetch_limit = min(
            max(request.limit + len(request.exclude_ids) + 10, DEFAULT_FETCH_LIMIT),
            MAX_FETCH_LIMIT,
        )
        params: list[tuple[str, str]] = [
            ("sort_method", "popular"),
            ("limit", str(fetch_limit)),
        ]
        if isinstance(request, GymTracksRequest):
            for mood in GYM_CONFIG.moods:
                params.append(("mood", mood))
            for genre in GYM_GENRES:
                params.append(("genre", genre))
        else:
            bpm_range = RUN_CONFIG.bpm_presets[request.bpm_preset]
            params.append(("bpm_min", str(bpm_range.min_bpm)))
            if bpm_range.max_bpm is not None:
                params.append(("bpm_max", str(bpm_range.max_bpm)))
            for genre in RUN_GENRES:
                params.append(("genre", genre))
        return params

    async def fetch_tracks(self, request: TracksRequest) -> list[TrackItem]:
        if not isinstance(request, (GymTracksRequest, RunTracksRequest)):
            raise ValueError("AudiusProvider supports only GymTracksRequest and RunTracksRequest")

        params = self._build_params(request)
        try:
            if self._client is not None:
                response = await self._client.get(AUDIUS_SEARCH_URL, params=params)
            else:
                transport = httpx.AsyncHTTPTransport(retries=2)
                async with httpx.AsyncClient(
                    transport=transport,
                    timeout=self._timeout_sec,
                ) as client:
                    response = await client.get(AUDIUS_SEARCH_URL, params=params)
        except httpx.HTTPError as exc:
            raise CatalogUnavailableError(
                "Каталог музыки временно недоступен. Попробуйте ещё раз."
            ) from exc

        if response.status_code != 200:
            raise CatalogUnavailableError(
                "Каталог музыки временно недоступен. Попробуйте ещё раз."
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise CatalogUnavailableError(
                "Каталог музыки вернул некорректный ответ. Попробуйте ещё раз."
            ) from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise CatalogUnavailableError(
                "Каталог музыки вернул некорректный ответ. Попробуйте ещё раз."
            )

        bpm_range: BpmRange | None = (
            RUN_CONFIG.bpm_presets[request.bpm_preset]
            if isinstance(request, RunTracksRequest)
            else None
        )

        ranked_tracks: list[tuple[bool, TrackItem]] = []
        for raw in payload["data"]:
            if not isinstance(raw, dict):
                continue
            item = self._map_track(raw, bpm_range=bpm_range)
            if item is not None:
                is_custom_bpm = raw.get("is_custom_bpm") is True
                ranked_tracks.append((is_custom_bpm, item))
        if bpm_range is not None:
            ranked_tracks.sort(key=lambda pair: not pair[0])
        return [item for _, item in ranked_tracks]

    @staticmethod
    def _map_track(
        raw: dict[str, Any], *, bpm_range: BpmRange | None
    ) -> TrackItem | None:
        if raw.get("is_streamable") is not True:
            return None
        if raw.get("is_stream_gated") is not False:
            return None
        access = raw.get("access")
        if not isinstance(access, dict) or access.get("stream") is not True:
            return None

        duration = raw.get("duration")
        if not _is_number(duration):
            return None
        if not (MIN_TRACK_DURATION_SEC <= duration <= MAX_TRACK_DURATION_SEC):
            return None

        bpm_raw = raw.get("bpm")
        bpm_val: float | None = float(bpm_raw) if _is_number(bpm_raw) and bpm_raw > 0 else None
        if bpm_range is not None:
            if bpm_val is None:
                return None
            if bpm_val < bpm_range.min_bpm:
                return None
            if bpm_range.max_bpm is not None and bpm_val > bpm_range.max_bpm:
                return None

        track_id = _non_empty_str(raw.get("id"))
        title = _non_empty_str(raw.get("title"))
        user = raw.get("user")
        artist = _non_empty_str(user.get("name")) if isinstance(user, dict) else None
        permalink = _non_empty_str(raw.get("permalink"))

        if not all((track_id, title, artist, permalink)):
            return None

        normalized_permalink = permalink if permalink.startswith("/") else f"/{permalink}"  # type: ignore[union-attr]
        license_text = _non_empty_str(raw.get("license")) or "Audius Standard"

        return TrackItem(
            id=track_id,  # type: ignore[arg-type]
            title=title,  # type: ignore[arg-type]
            artist=artist,  # type: ignore[arg-type]
            audio_url=AUDIUS_STREAM_URL_TEMPLATE.format(track_id=track_id),
            track_url=f"{AUDIUS_WEB_BASE}{normalized_permalink}",
            provider="audius",
            license=license_text,
            duration_sec=int(duration),
            bpm=bpm_val,
        )
