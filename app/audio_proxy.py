"""SSRF-safe no-cache streaming proxy for Jamendo and Audius audio URLs."""

from __future__ import annotations

from collections.abc import AsyncIterator
import ipaddress
from urllib.parse import urljoin, urlparse

import httpx

from app.errors import CatalogUnavailableError, InvalidAudioUrlError

ALLOWED_EXACT_HOSTS: frozenset[str] = frozenset(
    {
        "api.audius.co",
        "mp3d.jamendo.com",
        "mp3l.jamendo.com",
        "mp3s.jamendo.com",
    }
)

ALLOWED_HOST_SUFFIXES: tuple[str, ...] = (
    ".storage.jamendo.com",
    ".audius.co",
)

# Storage CDN hosts reachable only via redirect from a trusted provider host
ALLOWED_REDIRECT_HOST_SUFFIXES: tuple[str, ...] = (
    ".r2.cloudflarestorage.com",
)

ALLOWED_BINARY_CONTENT_TYPES: frozenset[str] = frozenset({"application/octet-stream"})

REDIRECT_STATUS_CODES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5
STREAM_CHUNK_SIZE = 65536


def _is_allowed_content_type(content_type: str) -> bool:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not media_type:
        return True
    return media_type.startswith("audio/") or media_type in ALLOWED_BINARY_CONTENT_TYPES


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True


def is_allowed_audio_host(hostname: str, *, allow_redirect_hosts: bool = False) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host or _is_ip_literal(host):
        return False
    if host in ALLOWED_EXACT_HOSTS:
        return True
    suffixes = (
        ALLOWED_HOST_SUFFIXES + ALLOWED_REDIRECT_HOST_SUFFIXES
        if allow_redirect_hosts
        else ALLOWED_HOST_SUFFIXES
    )
    return any(host.endswith(suffix) and len(host) > len(suffix) for suffix in suffixes)


def validate_audio_url(url: str, *, allow_redirect_hosts: bool = False) -> str:
    candidate = (url or "").strip()
    if not candidate:
        raise InvalidAudioUrlError("Не указан URL аудиопотока.", status_code=400)

    try:
        parsed = urlparse(candidate)
        port = parsed.port
    except ValueError as exc:
        raise InvalidAudioUrlError(
            "Некорректный URL аудиопотока.",
            status_code=400,
        ) from exc

    if parsed.scheme != "https":
        raise InvalidAudioUrlError(
            "Разрешены только HTTPS-ссылки на аудиопотоки провайдеров.",
            status_code=400,
        )
    if parsed.username is not None or parsed.password is not None:
        raise InvalidAudioUrlError(
            "URL аудиопотока не должен содержать учётные данные.",
            status_code=400,
        )
    if port not in (None, 443):
        raise InvalidAudioUrlError(
            "Недопустимый порт в URL аудиопотока.",
            status_code=403,
        )

    hostname = parsed.hostname or ""
    if not is_allowed_audio_host(hostname, allow_redirect_hosts=allow_redirect_hosts):
        raise InvalidAudioUrlError(
            "Хост аудиопотока не входит в список разрешённых провайдеров.",
            status_code=403,
        )
    return candidate


async def open_audio_stream(
    client: httpx.AsyncClient,
    url: str,
    *,
    range_header: str | None = None,
) -> tuple[int, dict[str, str], AsyncIterator[bytes]]:
    """Open a validated no-cache streaming response, checking every redirect hop."""
    current_url = validate_audio_url(url)
    upstream_headers: dict[str, str] = {"Accept-Encoding": "identity"}
    if range_header:
        upstream_headers["Range"] = range_header

    response: httpx.Response | None = None
    for _ in range(MAX_REDIRECTS + 1):
        req = client.build_request("GET", current_url, headers=upstream_headers)
        try:
            response = await client.send(req, stream=True, follow_redirects=False)
        except httpx.HTTPError as exc:
            raise CatalogUnavailableError(
                "Не удалось подключиться к аудиопотоку. Попробуйте ещё раз."
            ) from exc

        if response.status_code in REDIRECT_STATUS_CODES:
            location = response.headers.get("location")
            await response.aclose()
            response = None
            if not location:
                raise CatalogUnavailableError(
                    "Аудиопоток вернул некорректный редирект. Попробуйте ещё раз."
                )
            next_url = urljoin(current_url, location)
            current_url = validate_audio_url(next_url, allow_redirect_hosts=True)
            continue

        break
    else:
        raise CatalogUnavailableError(
            "Слишком много перенаправлений при загрузке аудиопотока."
        )

    assert response is not None
    if response.status_code >= 400:
        await response.aclose()
        raise CatalogUnavailableError(
            "Не удалось загрузить аудиопоток. Попробуйте ещё раз."
        )

    raw_content_type = response.headers.get("content-type", "")
    if raw_content_type and not _is_allowed_content_type(raw_content_type):
        await response.aclose()
        raise CatalogUnavailableError(
            "Аудиопоток вернул недопустимый тип контента. Попробуйте ещё раз."
        )

    safe_content_type = raw_content_type.strip() or "audio/mpeg"
    out_headers: dict[str, str] = {
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Content-Type": safe_content_type,
    }
    content_encoding = response.headers.get("content-encoding", "").strip().lower()
    is_encoded = bool(content_encoding and content_encoding != "identity")
    for header_name, out_name in (
        ("content-length", "Content-Length"),
        ("content-range", "Content-Range"),
        ("accept-ranges", "Accept-Ranges"),
    ):
        if header_name == "content-length" and is_encoded:
            continue
        value = response.headers.get(header_name)
        if value:
            out_headers[out_name] = value

    async def _body_iter() -> AsyncIterator[bytes]:
        try:
            async for chunk in response.aiter_bytes(chunk_size=STREAM_CHUNK_SIZE):
                yield chunk
        finally:
            await response.aclose()

    return response.status_code, out_headers, _body_iter()
