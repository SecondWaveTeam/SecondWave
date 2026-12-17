"""External music catalog providers for Second Wave."""

from app.providers.audius import AudiusProvider
from app.providers.base import TrackProvider
from app.providers.jamendo import JamendoProvider

__all__ = ["AudiusProvider", "JamendoProvider", "TrackProvider"]
