"""Stateless FastAPI application for Second Wave P1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
import logging
import os
import re

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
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
DEFAULT_PUBLIC_BASE_URL = "https://second-wave-dksl.mia0.amvera.tech"
_YM_ID_RE = re.compile(r"^[0-9]{5,12}$", re.ASCII)
_UNSAFE_HTML_CHARS_RE = re.compile(r"""["'<>\\]""")


def _parse_ym_id(raw: str | None) -> str | None:
    if not raw:
        return None
    candidate = raw.strip()
    return candidate if _YM_ID_RE.fullmatch(candidate) else None


def _parse_public_base_url(raw: str | None) -> str:
    if not raw:
        return DEFAULT_PUBLIC_BASE_URL
    candidate = raw.strip().rstrip("/")
    if not candidate or _UNSAFE_HTML_CHARS_RE.search(candidate):
        return DEFAULT_PUBLIC_BASE_URL
    if any(ch.isspace() for ch in candidate) or "&" in candidate:
        return DEFAULT_PUBLIC_BASE_URL
    parsed = urlsplit(candidate)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
        or parsed.query
        or parsed.fragment
        or "?" in candidate
        or "#" in candidate
    ):
        return DEFAULT_PUBLIC_BASE_URL
    return candidate


def _build_ym_head_snippet(ym_id: str) -> str:
    return (
        f'<script>window.__SW_YM_ID__ = "{ym_id}";</script>\n'
        "  <script>\n"
        "    (function(m,e,t,r,i,k,a){\n"
        "      m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};\n"
        "      m[i].l=1*new Date();\n"
        "      for (var j = 0; j < document.scripts.length; j++) {if (document.scripts[j].src === r) { return; }}\n"
        "      k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)\n"
        "    })(window, document, 'script', 'https://mc.yandex.ru/metrika/tag.js', 'ym');\n"
        f"    ym({ym_id}, 'init', {{clickmap:true, trackLinks:true, accurateTrackBounce:true, webvisor:true}});\n"
        "  </script>"
    )


def _build_ym_noscript_snippet(ym_id: str) -> str:
    return (
        f'<noscript><div><img src="https://mc.yandex.ru/watch/{ym_id}" '
        'style="position:absolute; left:-9999px;" alt="" /></div></noscript>'
    )


def _render_html_template(
    template_path: Path,
    *,
    ym_id: str | None,
    public_base_url: str,
) -> HTMLResponse:
    html = template_path.read_text(encoding="utf-8")
    head_snippet = _build_ym_head_snippet(ym_id) if ym_id else ""
    noscript_snippet = _build_ym_noscript_snippet(ym_id) if ym_id else ""
    html = html.replace("<!-- YM_HEAD -->", head_snippet)
    html = html.replace("<!-- YM_NOSCRIPT -->", noscript_snippet)
    html = html.replace("{{PUBLIC_BASE_URL}}", public_base_url)
    return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})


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

    @app.middleware("http")
    async def static_revalidation_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/static/") and path.endswith((".css", ".js")):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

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
    ym_id = _parse_ym_id(os.getenv("YM_ID"))
    public_base_url = _parse_public_base_url(os.getenv("PUBLIC_BASE_URL"))
    app.state.ym_id = ym_id
    app.state.public_base_url = public_base_url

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

    app_dir = Path(__file__).resolve().parent
    static_dir = app_dir / "static"
    templates_dir = app_dir / "templates"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        favicon_path = static_dir / "favicon.svg"
        if favicon_path.is_file():
            @app.get("/favicon.svg", include_in_schema=False)
            async def serve_favicon() -> FileResponse:
                return FileResponse(favicon_path, media_type="image/svg+xml")

    if templates_dir.is_dir():
        landing_path = templates_dir / "landing.html"
        if landing_path.is_file():
            @app.get("/", include_in_schema=False)
            async def serve_landing() -> HTMLResponse:
                return _render_html_template(
                    landing_path,
                    ym_id=ym_id,
                    public_base_url=public_base_url,
                )

        index_path = templates_dir / "index.html"
        if index_path.is_file():
            @app.get("/app", include_in_schema=False)
            async def serve_player() -> HTMLResponse:
                return _render_html_template(
                    index_path,
                    ym_id=ym_id,
                    public_base_url=public_base_url,
                )

        privacy_path = templates_dir / "privacy.html"
        if privacy_path.is_file():
            @app.get("/privacy", include_in_schema=False)
            async def serve_privacy() -> HTMLResponse:
                return _render_html_template(
                    privacy_path,
                    ym_id=ym_id,
                    public_base_url=public_base_url,
                )

    app.state.get_track_service_dep = get_track_service
    app.state.get_audio_client_dep = get_audio_client
    return app


app = create_app()
