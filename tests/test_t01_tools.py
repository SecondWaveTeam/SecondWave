"""Offline unit tests for T-01 token helper and isolation spike utilities."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.get_yandex_token import extract_token, upsert_env_var
from spikes.isolation import (
    compare_track_lists,
    format_comparison_markdown,
    sanitize_error_message,
    sanitize_url,
)


class TestExtractToken:
    def test_extracts_from_fragment_redirect_url(self) -> None:
        url = (
            "https://music.yandex.ru/#access_token=y0_AgAAAA_test_token_123"
            "&token_type=bearer&expires_in=31536000"
        )
        assert extract_token(url) == "y0_AgAAAA_test_token_123"

    def test_extracts_from_query_redirect_url(self) -> None:
        url = "https://music.yandex.ru/?access_token=y0_query_token&foo=bar"
        assert extract_token(url) == "y0_query_token"

    def test_accepts_raw_token_with_surrounding_whitespace(self) -> None:
        assert extract_token("  y0_raw_token_abc  \n") == "y0_raw_token_abc"

    def test_rejects_empty_input(self) -> None:
        with pytest.raises(ValueError):
            extract_token("   ")

    def test_rejects_url_without_access_token(self) -> None:
        with pytest.raises(ValueError):
            extract_token("https://music.yandex.ru/#error=access_denied")

    def test_rejects_raw_token_with_spaces(self) -> None:
        with pytest.raises(ValueError):
            extract_token("not a valid token")


class TestUpsertEnvVar:
    def test_creates_new_env_file(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        upsert_env_var(env_file, "YANDEX_MUSIC_TOKEN", "secret_1")
        assert env_file.read_text(encoding="utf-8") == "YANDEX_MUSIC_TOKEN=secret_1\n"

    def test_updates_existing_key_and_preserves_other_lines(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text(
            "# Comment line\n"
            "OTHER_VAR=keep_me\n"
            "YANDEX_MUSIC_TOKEN=old_token\n"
            "ANOTHER=123\n",
            encoding="utf-8",
        )
        upsert_env_var(env_file, "YANDEX_MUSIC_TOKEN", "new_token")
        assert env_file.read_text(encoding="utf-8") == (
            "# Comment line\n"
            "OTHER_VAR=keep_me\n"
            "YANDEX_MUSIC_TOKEN=new_token\n"
            "ANOTHER=123\n"
        )

    def test_appends_key_when_missing(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text("FOO=bar\n", encoding="utf-8")
        upsert_env_var(env_file, "YANDEX_MUSIC_TOKEN", "tok_2")
        assert env_file.read_text(encoding="utf-8") == (
            "FOO=bar\nYANDEX_MUSIC_TOKEN=tok_2\n"
        )

    def test_deduplicates_existing_keys_and_sets_0600_mode(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text(
            "YANDEX_MUSIC_TOKEN=old_1\n"
            "OTHER=keep\n"
            "YANDEX_MUSIC_TOKEN=old_2\n",
            encoding="utf-8",
        )
        upsert_env_var(env_file, "YANDEX_MUSIC_TOKEN", "fresh_token")
        assert env_file.read_text(encoding="utf-8") == (
            "YANDEX_MUSIC_TOKEN=fresh_token\nOTHER=keep\n"
        )
        assert (env_file.stat().st_mode & 0o777) == 0o600


class TestCompareSnapshots:
    def test_identical_lists(self) -> None:
        tracks = [
            {"id": "1", "title": "Track A", "artists": ["Artist 1"]},
            {"id": "2", "title": "Track B", "artists": ["Artist 2"]},
        ]
        result = compare_track_lists(tracks, tracks)
        assert result["before_count"] == 2
        assert result["after_count"] == 2
        assert result["overlap_count"] == 2
        assert result["jaccard"] == 1.0
        assert result["added"] == []
        assert result["removed"] == []

    def test_partial_overlap(self) -> None:
        before = [
            {"id": "1", "title": "A", "artists": ["X"]},
            {"id": "2", "title": "B", "artists": ["Y"]},
        ]
        after = [
            {"id": "2", "title": "B", "artists": ["Y"]},
            {"id": "3", "title": "C", "artists": ["Z"]},
        ]
        result = compare_track_lists(before, after)
        assert result["overlap_count"] == 1
        assert result["union_count"] == 3
        assert result["jaccard"] == pytest.approx(1 / 3, rel=1e-3)
        assert [t["id"] for t in result["added"]] == ["3"]
        assert [t["id"] for t in result["removed"]] == ["1"]

        md = format_comparison_markdown(result, "before.json", "after.json")
        assert "`before.json` → `after.json`" in md
        assert "| Совпадений (overlap) | 1 |" in md
        assert "`3` — Z — C" in md
        assert "`1` — X — A" in md

    def test_disjoint_lists(self) -> None:
        before = [{"id": "1", "title": "A", "artists": []}]
        after = [{"id": "2", "title": "B", "artists": []}]
        result = compare_track_lists(before, after)
        assert result["overlap_count"] == 0
        assert result["jaccard"] == 0.0

    def test_empty_lists(self) -> None:
        result = compare_track_lists([], [])
        assert result["before_count"] == 0
        assert result["after_count"] == 0
        assert result["jaccard"] == 1.0


class TestSanitizeUrl:
    def test_redacts_path_and_query_preserving_host(self) -> None:
        signed = "https://s123vla.storage.yandex.net/get-mp3/secret_sign/12345?token=abc"
        assert sanitize_url(signed) == "https://s123vla.storage.yandex.net/<redacted>"

    def test_redacts_signed_url_inside_exception_message(self) -> None:
        signed = "https://s123vla.storage.yandex.net/get-mp3/secret_sign/12345?token=abc"
        exc = RuntimeError(f"403 Client Error: Forbidden for url: {signed}")
        sanitized = sanitize_error_message(exc)
        assert "secret_sign" not in sanitized
        assert "token=abc" not in sanitized
        assert "https://s123vla.storage.yandex.net/<redacted>" in sanitized
