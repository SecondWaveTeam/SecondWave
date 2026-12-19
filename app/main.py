"""Stateless FastAPI application for Second Wave P1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
import logging
import os
import re

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.activities import ACTIVITIES
from app.audio_proxy import open_audio_stream
from app.errors import AppError
from app.models import (
    ActivitiesResponse,
    ErrorCode,
    ErrorDetail,
    ErrorResponse,
    TracksRequest,
    TracksResponse,
)
from app.providers.audius import AudiusProvider
from app.providers.jamendo import JamendoProvider
from app.rate_limit import (
    DEFAULT_AUDIO_RATE_LIMIT_PER_MIN,
    DEFAULT_TRACKS_RATE_LIMIT_PER_MIN,
    DEFAULT_TRUSTED_PROXY_HOPS,
    DEFAULT_WINDOW_SEC,
    RateLimitExceededError,
    SlidingWindowRateLimiter,
    client_key_from_request,
    parse_rate_limit_env,
)
from app.services import TrackService

logger = logging.getLogger("second_wave.app")
_SECRET_QUERY_RE = re.compile(r"(client_id|from|token|signature)=[^&\s\"']+", re.IGNORECASE)


class _RedactSecretsFilter(logging.Filter):
    @staticmethod
    def _redact_arg(arg: object) -> object:
        if isinstance(arg, str):
            return _SECRET_QUERY_RE.sub(r"\1=REDACTED", arg)
        text = str(arg)
        if _SECRET_QUERY_RE.search(text):
            return _SECRET_QUERY_RE.sub(r"\1=REDACTED", text)
        return arg

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SECRET_QUERY_RE.sub(r"\1=REDACTED", record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(self._redact_arg(arg) for arg in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: self._redact_arg(v) for k, v in record.args.items()}
        return True


def _configure_safe_logging() -> None:
    """Prevent httpx/httpcore from logging Jamendo client_id in request URLs."""
    for logger_name in ("httpx", "httpcore"):
        ext_logger = logging.getLogger(logger_name)
        ext_logger.setLevel(logging.WARNING)
        if not any(isinstance(f, _RedactSecretsFilter) for f in ext_logger.filters):
            ext_logger.addFilter(_RedactSecretsFilter())


def _error_json(
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    actions: list[str] | None = None,
    details: dict | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            actions=actions or [],
            details=details,
        )
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(), headers=headers)


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        headers = (
            {"Retry-After": str(exc.retry_after)}
            if isinstance(exc, RateLimitExceededError)
            else None
        )
        return _error_json(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            actions=exc.actions,
            details=exc.details,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", ""),
                "type": err.get("type", ""),
            }
            for err in exc.errors()
        ]
        return _error_json(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            message="Некорректные параметры запроса.",
            details={"errors": safe_errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INTERNAL_SERVER_ERROR
        return _error_json(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_error:%s", type(exc).__name__)
        return _error_json(
            status_code=500,
            code=ErrorCode.INTERNAL_SERVER_ERROR,
            message="Внутренняя ошибка сервиса. Попробуйте ещё раз.",
            actions=["retry"],
        )


def create_app() -> FastAPI:
    load_dotenv(override=False)
    _configure_safe_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        jamendo_client = httpx.AsyncClient(timeout=10.0)
        audius_client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(retries=2),
            timeout=10.0,
        )
        audio_client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(retries=1),
            timeout=httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0),
        )

        jamendo_provider = JamendoProvider(
            client_id=os.getenv("JAMENDO_CLIENT_ID"),
            client=jamendo_client,
        )
        audius_provider = AudiusProvider(client=audius_client)

        app.state.track_service = TrackService(
            providers={
                "jamendo": jamendo_provider,
                "audius": audius_provider,
            }
        )
        app.state.audio_client = audio_client
        try:
            yield
        finally:
            await jamendo_client.aclose()
            await audius_client.aclose()
            await audio_client.aclose()

    app = FastAPI(
        title="Second Wave",
        version="0.1.0",
        lifespan=lifespan,
    )
    _register_exception_handlers(app)

    app.state.tracks_rate_limiter = SlidingWindowRateLimiter(
        limit=parse_rate_limit_env("RATE_LIMIT_TRACKS_PER_MIN", DEFAULT_TRACKS_RATE_LIMIT_PER_MIN),
        window_sec=DEFAULT_WINDOW_SEC,
    )
    app.state.audio_rate_limiter = SlidingWindowRateLimiter(
        limit=parse_rate_limit_env("RATE_LIMIT_AUDIO_PER_MIN", DEFAULT_AUDIO_RATE_LIMIT_PER_MIN),
        window_sec=DEFAULT_WINDOW_SEC,
    )
    app.state.trusted_proxy_hops = parse_rate_limit_env(
        "RATE_LIMIT_TRUSTED_PROXY_HOPS", DEFAULT_TRUSTED_PROXY_HOPS
    )

    def get_track_service(request: Request) -> TrackService:
        return request.app.state.track_service

    def get_audio_client(request: Request) -> httpx.AsyncClient:
        return request.app.state.audio_client

    async def enforce_tracks_rate_limit(request: Request) -> None:
        limiter: SlidingWindowRateLimiter = request.app.state.tracks_rate_limiter
        key = client_key_from_request(
            request,
            trusted_proxy_hops=request.app.state.trusted_proxy_hops,
        )
        decision = limiter.check(key)
        if not decision.allowed:
            raise RateLimitExceededError(retry_after=decision.retry_after)

    async def enforce_audio_rate_limit(request: Request) -> None:
        limiter: SlidingWindowRateLimiter = request.app.state.audio_rate_limiter
        key = client_key_from_request(
            request,
            trusted_proxy_hops=request.app.state.trusted_proxy_hops,
        )
        decision = limiter.check(key)
        if not decision.allowed:
            raise RateLimitExceededError(retry_after=decision.retry_after)

    @app.get("/api/health")
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/activities", response_model=ActivitiesResponse)
    async def list_activities() -> ActivitiesResponse:
        return ActivitiesResponse(activities=list(ACTIVITIES))

    @app.post(
        "/api/tracks",
        response_model=TracksResponse,
        dependencies=[Depends(enforce_tracks_rate_limit)],
    )
    async def fetch_tracks(
        body: TracksRequest,
        service: TrackService = Depends(get_track_service),
    ) -> TracksResponse:
        return await service.get_tracks(body)

    @app.get("/api/audio", dependencies=[Depends(enforce_audio_rate_limit)])
    async def proxy_audio(
        url: str = Query(..., min_length=1),
        range_header: str | None = Header(default=None, alias="Range"),
        client: httpx.AsyncClient = Depends(get_audio_client),
    ) -> StreamingResponse:
        status_code, headers, body_iter = await open_audio_stream(
            client,
            url,
            range_header=range_header,
        )
        return StreamingResponse(
            body_iter,
            status_code=status_code,
            headers=headers,
        )

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/", include_in_schema=False)
        async def serve_index() -> FileResponse:
            return FileResponse(
                static_dir / "index.html",
                headers={"Cache-Control": "no-cache"},
            )

    app.state.get_track_service_dep = get_track_service
    app.state.get_audio_client_dep = get_audio_client
    return app


app = create_app()
