"""Typed Pydantic v2 models and discriminated unions for Second Wave P1."""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ActivityId = Literal["focus", "gym", "run"]
ProviderId = Literal["jamendo", "audius"]
BpmPreset = Literal["easy", "medium", "fast"]


class ErrorCode(str, Enum):
    CATALOG_UNAVAILABLE = "catalog_unavailable"
    EMPTY_RESULTS = "empty_results"
    QUEUE_EXHAUSTED = "queue_exhausted"
    INVALID_AUDIO_URL = "invalid_audio_url"
    RATE_LIMITED = "rate_limited"
    VALIDATION_ERROR = "validation_error"
    NOT_FOUND = "not_found"
    INTERNAL_SERVER_ERROR = "internal_server_error"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PomodoroPreset(_StrictModel):
    work_min: int = Field(ge=1)
    break_min: int = Field(ge=1)
    label: str = Field(min_length=1)


class BpmRange(_StrictModel):
    min_bpm: int = Field(ge=1)
    max_bpm: int | None = Field(default=None, ge=1)
    label: str = Field(min_length=1)


class IntervalPreset(_StrictModel):
    run_min: int = Field(ge=1)
    walk_min: int = Field(ge=1)
    label: str = Field(min_length=1)


class FocusConfig(_StrictModel):
    activity: Literal["focus"] = "focus"
    label: str = Field(min_length=1)
    provider: Literal["jamendo"] = "jamendo"
    instrumental: bool = True
    timer_presets: list[PomodoroPreset]
    default_timer_preset_index: int = Field(default=0, ge=0)
    brown_noise_enabled: bool = True


class GymConfig(_StrictModel):
    activity: Literal["gym"] = "gym"
    label: str = Field(min_length=1)
    provider: Literal["audius"] = "audius"
    moods: list[str]
    rest_presets_sec: list[int]


class RunConfig(_StrictModel):
    activity: Literal["run"] = "run"
    label: str = Field(min_length=1)
    provider: Literal["audius"] = "audius"
    bpm_presets: dict[BpmPreset, BpmRange]
    default_bpm: BpmPreset = "medium"
    interval_presets_min: list[IntervalPreset]


ActivityConfig = Annotated[
    FocusConfig | GymConfig | RunConfig,
    Field(discriminator="activity"),
]


class ActivitiesResponse(_StrictModel):
    activities: list[ActivityConfig]


class _BaseTracksRequest(_StrictModel):
    exclude_ids: list[str] = Field(default_factory=list)
    limit: int = Field(default=15, ge=1, le=50)


class FocusTracksRequest(_BaseTracksRequest):
    activity: Literal["focus"]


class GymTracksRequest(_BaseTracksRequest):
    activity: Literal["gym"]


class RunTracksRequest(_BaseTracksRequest):
    activity: Literal["run"]
    bpm_preset: BpmPreset = "medium"


TracksRequest = Annotated[
    FocusTracksRequest | GymTracksRequest | RunTracksRequest,
    Field(discriminator="activity"),
]


class TrackItem(_StrictModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    artist: str = Field(min_length=1)
    audio_url: str = Field(min_length=1)
    track_url: str = Field(min_length=1)
    provider: ProviderId
    license: str = Field(min_length=1)
    duration_sec: int | None = Field(default=None, ge=1)
    bpm: float | None = Field(default=None, gt=0)


class TracksResponse(_StrictModel):
    activity: ActivityId
    bpm_preset: BpmPreset | None = None
    tracks: list[TrackItem]


class ErrorDetail(_StrictModel):
    code: ErrorCode
    message: str
    actions: list[str] = Field(default_factory=list)
    details: dict[str, Any] | None = None


class ErrorResponse(_StrictModel):
    error: ErrorDetail
