"""Abstract TrackProvider interface."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.models import TrackItem, TracksRequest


@runtime_checkable
class TrackProvider(Protocol):
    async def fetch_tracks(self, request: TracksRequest) -> list[TrackItem]:
        """Fetch normalized tracks matching the activity request."""
        ...
