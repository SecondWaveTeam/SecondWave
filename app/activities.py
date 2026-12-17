"""Static typed configuration for the 3 P1 activities (Focus, Gym, Run)."""

from __future__ import annotations

from app.models import (
    ActivityConfig,
    ActivityId,
    BpmRange,
    FocusConfig,
    GymConfig,
    IntervalPreset,
    PomodoroPreset,
    RunConfig,
)

GYM_GENRES: tuple[str, ...] = (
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

RUN_GENRES: tuple[str, ...] = (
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

FOCUS_CONFIG = FocusConfig(
    activity="focus",
    label="Фокус",
    provider="jamendo",
    instrumental=True,
    timer_presets=[
        PomodoroPreset(work_min=25, break_min=5, label="25 / 5 мин"),
        PomodoroPreset(work_min=50, break_min=10, label="50 / 10 мин"),
    ],
    default_timer_preset_index=0,
    brown_noise_enabled=True,
)

GYM_CONFIG = GymConfig(
    activity="gym",
    label="Зал",
    provider="audius",
    moods=["Energizing", "Aggressive"],
    rest_presets_sec=[60, 90, 120],
)

RUN_CONFIG = RunConfig(
    activity="run",
    label="Бег",
    provider="audius",
    bpm_presets={
        "easy": BpmRange(min_bpm=145, max_bpm=160, label="Лёгкий (145–160 BPM)"),
        "medium": BpmRange(min_bpm=160, max_bpm=175, label="Средний (160–175 BPM)"),
        "fast": BpmRange(min_bpm=175, max_bpm=None, label="Быстрый (175–190+ BPM)"),
    },
    default_bpm="medium",
    interval_presets_min=[
        IntervalPreset(run_min=1, walk_min=1, label="1 / 1 мин"),
        IntervalPreset(run_min=3, walk_min=1, label="3 / 1 мин"),
        IntervalPreset(run_min=5, walk_min=1, label="5 / 1 мин"),
    ],
)

ACTIVITIES: tuple[ActivityConfig, ...] = (FOCUS_CONFIG, GYM_CONFIG, RUN_CONFIG)
ACTIVITIES_BY_ID: dict[ActivityId, ActivityConfig] = {
    cfg.activity: cfg for cfg in ACTIVITIES
}
