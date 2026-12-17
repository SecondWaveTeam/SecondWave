"""Unit and API tests for T-02: Union models and GET /api/activities."""

from __future__ import annotations

from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
import pytest

from app.activities import ACTIVITIES
from app.main import create_app
from app.models import (
    ActivityConfig,
    FocusConfig,
    FocusTracksRequest,
    GymConfig,
    GymTracksRequest,
    RunConfig,
    RunTracksRequest,
    TracksRequest,
)

tracks_request_adapter = TypeAdapter(TracksRequest)
activity_config_adapter = TypeAdapter(ActivityConfig)


def test_activity_configs_validate_as_discriminated_union() -> None:
    parsed = [activity_config_adapter.validate_python(cfg.model_dump()) for cfg in ACTIVITIES]
    assert len(parsed) == 3
    assert isinstance(parsed[0], FocusConfig)
    assert isinstance(parsed[1], GymConfig)
    assert isinstance(parsed[2], RunConfig)


def test_tracks_request_union_accepts_valid_payloads() -> None:
    focus = tracks_request_adapter.validate_python({"activity": "focus", "exclude_ids": ["1"]})
    gym = tracks_request_adapter.validate_python({"activity": "gym"})
    run_default = tracks_request_adapter.validate_python({"activity": "run"})
    run_fast = tracks_request_adapter.validate_python(
        {"activity": "run", "bpm_preset": "fast", "exclude_ids": ["a", "b"], "limit": 10}
    )

    assert isinstance(focus, FocusTracksRequest)
    assert focus.exclude_ids == ["1"]
    assert isinstance(gym, GymTracksRequest)
    assert isinstance(run_default, RunTracksRequest)
    assert run_default.bpm_preset == "medium"
    assert isinstance(run_fast, RunTracksRequest)
    assert run_fast.bpm_preset == "fast"
    assert run_fast.limit == 10


@pytest.mark.parametrize(
    "payload",
    [
        {"activity": "focus", "bpm_preset": "medium"},
        {"activity": "gym", "bpm_preset": "easy"},
        {"activity": "run", "bpm_preset": "ultra"},
        {"activity": "yoga"},
        {"activity": "focus", "unknown_field": 123},
    ],
)
def test_tracks_request_union_rejects_invalid_payloads(payload: dict) -> None:
    with pytest.raises(ValidationError):
        tracks_request_adapter.validate_python(payload)


def test_get_activities_endpoint_returns_three_typed_modes() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/api/activities")

    assert response.status_code == 200
    data = response.json()
    activities = data["activities"]
    assert [item["activity"] for item in activities] == ["focus", "gym", "run"]

    focus, gym, run = activities
    assert focus["provider"] == "jamendo"
    assert focus["instrumental"] is True
    assert focus["brown_noise_enabled"] is True
    assert [(p["work_min"], p["break_min"]) for p in focus["timer_presets"]] == [
        (25, 5),
        (50, 10),
    ]

    assert gym["provider"] == "audius"
    assert gym["moods"] == ["Energizing", "Aggressive"]
    assert gym["rest_presets_sec"] == [60, 90, 120]

    assert run["provider"] == "audius"
    assert run["default_bpm"] == "medium"
    assert run["bpm_presets"]["easy"]["min_bpm"] == 145
    assert run["bpm_presets"]["easy"]["max_bpm"] == 160
    assert run["bpm_presets"]["medium"]["min_bpm"] == 160
    assert run["bpm_presets"]["medium"]["max_bpm"] == 175
    assert run["bpm_presets"]["fast"]["min_bpm"] == 175
    assert run["bpm_presets"]["fast"]["max_bpm"] is None
    assert [(p["run_min"], p["walk_min"]) for p in run["interval_presets_min"]] == [
        (1, 1),
        (3, 1),
        (5, 1),
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"activity": "focus", "bpm_preset": "medium"},
        {"activity": "gym", "bpm_preset": "fast"},
        {"activity": "unknown"},
    ],
)
def test_post_tracks_rejects_invalid_union_with_422_envelope(payload: dict) -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.post("/api/tracks", json=payload)

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]["errors"]
