"""Framework-agnostic domain exceptions for Second Wave."""

from __future__ import annotations

from typing import Any

from app.models import ActivityId, ErrorCode


class AppError(Exception):
    def __init__(
        self,
        *,
        code: ErrorCode,
        status_code: int,
        message: str,
        actions: list[str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.actions = actions or []
        self.details = details


class CatalogUnavailableError(AppError):
    def __init__(
        self,
        message: str = "Каталог музыки временно недоступен. Попробуйте ещё раз.",
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            code=ErrorCode.CATALOG_UNAVAILABLE,
            status_code=503,
            message=message,
            actions=["retry"],
            details=details,
        )


class EmptyResultsError(AppError):
    def __init__(self, *, activity: ActivityId) -> None:
        if activity == "run":
            message = "По выбранному темпу не нашлось подходящих треков. Попробуйте повторить или сменить BPM."
            actions = ["retry", "change_bpm"]
        else:
            message = "По выбранному занятию сейчас не нашлось подходящих треков. Попробуйте повторить."
            actions = ["retry"]
        super().__init__(
            code=ErrorCode.EMPTY_RESULTS,
            status_code=404,
            message=message,
            actions=actions,
            details={"activity": activity},
        )


class QueueExhaustedError(AppError):
    def __init__(self, *, activity: ActivityId) -> None:
        super().__init__(
            code=ErrorCode.QUEUE_EXHAUSTED,
            status_code=409,
            message="Уникальные треки для этой сессии закончились. Начните новую сессию.",
            actions=["new_session"],
            details={"activity": activity},
        )


class InvalidAudioUrlError(AppError):
    def __init__(
        self,
        message: str = "Запрошенный URL аудиопотока не разрешён.",
        *,
        status_code: int = 403,
    ) -> None:
        super().__init__(
            code=ErrorCode.INVALID_AUDIO_URL,
            status_code=status_code,
            message=message,
            actions=[],
        )
