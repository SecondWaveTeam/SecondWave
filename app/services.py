"""Stateless track-fetching service with deduplication and non-PII structured logging."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.activities import ACTIVITIES_BY_ID
from app.errors import (
    AppError,
    CatalogUnavailableError,
    EmptyResultsError,
    QueueExhaustedError,
)
from app.models import (
    ProviderId,
    RunTracksRequest,
    TrackItem,
    TracksRequest,
    TracksResponse,
)
from app.providers.base import TrackProvider

logger = logging.getLogger("second_wave.tracks")


def _emit_event(level: int, payload: dict[str, Any]) -> None:
    logger.log(level, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


class TrackService:
    def __init__(self, providers: dict[ProviderId, TrackProvider]) -> None:
        self._providers = providers

    async def get_tracks(self, request: TracksRequest) -> TracksResponse:
        started = time.perf_counter()
        config = ACTIVITIES_BY_ID[request.activity]
        provider = self._providers.get(config.provider)
        if provider is None:
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            self._log_error(request.activity, "catalog_unavailable", latency_ms)
            raise CatalogUnavailableError()

        try:
            raw_tracks = await provider.fetch_tracks(request)
        except AppError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            self._log_error(request.activity, exc.code.value, latency_ms)
            raise

        unique_candidates: list[TrackItem] = []
        seen_ids: set[str] = set()
        for track in raw_tracks:
            if track.id not in seen_ids:
                seen_ids.add(track.id)
                unique_candidates.append(track)

        if not unique_candidates:
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            self._log_error(request.activity, "empty_results", latency_ms)
            raise EmptyResultsError(activity=request.activity)

        exclude_set = set(request.exclude_ids)
        filtered = [t for t in unique_candidates if t.id not in exclude_set]
        if not filtered:
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            self._log_error(request.activity, "queue_exhausted", latency_ms)
            raise QueueExhaustedError(activity=request.activity)

        batch = filtered[: request.limit]
        latency_ms = round((time.perf_counter() - started) * 1000, 1)

        event_payload: dict[str, Any] = {
            "event": "tracks_fetched",
            "activity": request.activity,
            "excluded_count": len(exclude_set),
            "returned_count": len(batch),
            "latency_ms": latency_ms,
        }
        if isinstance(request, RunTracksRequest):
            event_payload["bpm_preset"] = request.bpm_preset
        _emit_event(logging.INFO, event_payload)

        return TracksResponse(
            activity=request.activity,
            bpm_preset=request.bpm_preset if isinstance(request, RunTracksRequest) else None,
            tracks=batch,
        )

    @staticmethod
    def _log_error(activity: str, error_code: str, latency_ms: float) -> None:
        _emit_event(
            logging.WARNING,
            {
                "event": "tracks_error",
                "activity": activity,
                "error_code": error_code,
                "latency_ms": latency_ms,
            },
        )
