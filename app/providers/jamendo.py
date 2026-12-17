"""Jamendo API v3 provider for Focus activity (instrumental, CC-BY)."""

from __future__ import annotations

from typing import Any

import httpx

from app.errors import CatalogUnavailableError
from app.models import FocusTracksRequest, TrackItem, TracksRequest

JAMENDO_TRACKS_URL = "https://api.jamendo.com/v3.0/tracks/"
DEFAULT_FETCH_LIMIT = 25
MAX_FETCH_LIMIT = 100


def _non_empty_str(value: Any) -> str | None:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        text = str(value).strip()
        if text:
            return text
    return None


def _valid_http_url(value: Any) -> str | None:
    text = _non_empty_str(value)
    if text and text.startswith(("https://", "http://")):
        return text
    return None


class JamendoProvider:
    def __init__(
        self,
        client_id: str | None,
        client: httpx.AsyncClient | None = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self._client_id = (client_id or "").strip()
        self._client = client
        self._timeout_sec = timeout_sec

    def _build_params(self, request: FocusTracksRequest) -> dict[str, str]:
        fetch_limit = min(
            max(request.limit + len(request.exclude_ids), DEFAULT_FETCH_LIMIT),
            MAX_FETCH_LIMIT,
        )
        return {
            "client_id": self._client_id,
            "format": "json",
            "vocalinstrumental": "instrumental",
            "fuzzytags": "ambient+lofi+chillout",
            "speed": "low+medium",
            "groupby": "artist_id",
            "audioformat": "mp32",
            "order": "popularity_total",
            "limit": str(fetch_limit),
        }

    async def fetch_tracks(self, request: TracksRequest) -> list[TrackItem]:
        if not isinstance(request, FocusTracksRequest):
            raise ValueError("JamendoProvider supports only FocusTracksRequest")
        if not self._client_id:
            raise CatalogUnavailableError(
                "Каталог «Фокус» временно недоступен. Попробуйте ещё раз."
            )

        params = self._build_params(request)
        try:
            if self._client is not None:
                response = await self._client.get(JAMENDO_TRACKS_URL, params=params)
            else:
                async with httpx.AsyncClient(timeout=self._timeout_sec) as client:
                    response = await client.get(JAMENDO_TRACKS_URL, params=params)
        except httpx.HTTPError as exc:
            # Never attach exc message directly because httpx error strings can include the request URL with client_id.
            raise CatalogUnavailableError(
                "Каталог «Фокус» временно недоступен. Попробуйте ещё раз."
            ) from exc

        if response.status_code != 200:
            raise CatalogUnavailableError(
                "Каталог «Фокус» временно недоступен. Попробуйте ещё раз."
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise CatalogUnavailableError(
                "Каталог «Фокус» вернул некорректный ответ. Попробуйте ещё раз."
            ) from exc

        if not isinstance(payload, dict):
            raise CatalogUnavailableError(
                "Каталог «Фокус» вернул некорректный ответ. Попробуйте ещё раз."
            )

        headers = payload.get("headers")
        if not isinstance(headers, dict) or headers.get("status") != "success":
            raise CatalogUnavailableError(
                "Каталог «Фокус» временно недоступен. Попробуйте ещё раз."
            )

        results = payload.get("results")
        if not isinstance(results, list):
            raise CatalogUnavailableError(
                "Каталог «Фокус» вернул некорректный ответ. Попробуйте ещё раз."
            )

        tracks: list[TrackItem] = []
        for raw in results:
            if not isinstance(raw, dict):
                continue
            item = self._map_track(raw)
            if item is not None:
                tracks.append(item)
        return tracks

    @staticmethod
    def _map_track(raw: dict[str, Any]) -> TrackItem | None:
        track_id = _non_empty_str(raw.get("id"))
        title = _non_empty_str(raw.get("name"))
        artist = _non_empty_str(raw.get("artist_name"))
        audio_url = _valid_http_url(raw.get("audio"))
        track_url = _valid_http_url(raw.get("shareurl"))
        license_url = _non_empty_str(raw.get("license_ccurl"))

        if not all((track_id, title, artist, audio_url, track_url, license_url)):
            return None

        duration_raw = raw.get("duration")
        duration_sec: int | None = None
        if isinstance(duration_raw, (int, float)) and not isinstance(duration_raw, bool):
            if duration_raw >= 1:
                duration_sec = int(duration_raw)

        return TrackItem(
            id=track_id,  # type: ignore[arg-type]
            title=title,  # type: ignore[arg-type]
            artist=artist,  # type: ignore[arg-type]
            audio_url=audio_url,  # type: ignore[arg-type]
            track_url=track_url,  # type: ignore[arg-type]
            provider="jamendo",
            license=license_url,  # type: ignore[arg-type]
            duration_sec=duration_sec,
            bpm=None,
        )
