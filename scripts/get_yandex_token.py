#!/usr/bin/env python3
"""Interactive helper to obtain a Yandex Music OAuth token and save it to .env."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

OAUTH_URL = (
    "https://oauth.yandex.ru/authorize"
    "?response_type=token&client_id=23cabbbdc6cd418abb4b39c32c41195d"
)
ENV_KEY = "YANDEX_MUSIC_TOKEN"


def extract_token(raw_input: str) -> str:
    """Extract OAuth access_token from a redirect URL or validate a raw token."""
    value = raw_input.strip()
    if not value:
        raise ValueError("Пустой ввод: ожидается URL редиректа или OAuth-токен.")

    if "access_token=" in value or value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        for part in (parsed.fragment, parsed.query):
            if not part:
                continue
            params = parse_qs(part)
            tokens = params.get("access_token")
            if tokens and tokens[0].strip():
                return tokens[0].strip()
        raise ValueError(
            "В переданном URL не найден параметр access_token."
        )

    if any(ch.isspace() for ch in value):
        raise ValueError("Токен не должен содержать пробелы.")

    return value


def upsert_env_var(env_path: Path, key: str, value: str) -> None:
    """Insert or update KEY=value in a .env file while preserving other lines."""
    target_prefix = f"{key}="
    new_line = f"{key}={value}"

    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    updated = False
    result_lines: list[str] = []
    for line in lines:
        stripped = line.lstrip()
        if not stripped.startswith("#") and stripped.startswith(target_prefix):
            if not updated:
                result_lines.append(new_line)
                updated = True
            # Drop any duplicate occurrences of the same key
        else:
            result_lines.append(line)

    if not updated:
        result_lines.append(new_line)

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(result_lines) + "\n", encoding="utf-8")
    os.chmod(env_path, 0o600)


def verify_token(token: str) -> dict[str, object]:
    """Verify the token against Yandex Music API and return sanitized account info."""
    from yandex_music import Client

    client = Client(token).init()
    account = getattr(client.me, "account", None)
    plus = getattr(client.me, "plus", None)
    return {
        "uid": getattr(account, "uid", None),
        "login": getattr(account, "login", None),
        "plus_active": bool(getattr(plus, "has_plus", False)),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Получить OAuth-токен Яндекс Музыки и сохранить его в .env."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Путь к .env файлу (по умолчанию: .env).",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Не открывать ссылку авторизации в браузере автоматически.",
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Не проверять токен через yandex-music API после ввода.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    print("1. Откройте ссылку авторизации Яндекс Музыки:")
    print(f"   {OAUTH_URL}")
    if not args.no_open:
        answer = input("Открыть ссылку в браузере по умолчанию? [Y/n]: ").strip().lower()
        if answer in ("", "y", "yes", "д", "да"):
            webbrowser.open(OAUTH_URL)

    print(
        "\n2. После входа скопируйте полный URL из адресной строки браузера "
        "(содержит #access_token=...) или сам токен."
    )
    raw = getpass.getpass("Вставьте URL или токен (ввод скрыт): ")

    try:
        token = extract_token(raw)
    except ValueError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    if not args.skip_verify:
        try:
            info = verify_token(token)
        except Exception as exc:
            print(f"Не удалось проверить токен через API: {exc}", file=sys.stderr)
            return 1
        print(
            "Токен подтверждён: "
            f"uid={info['uid']}, login={info['login']}, plus={info['plus_active']}"
        )

    upsert_env_var(args.env_file, ENV_KEY, token)
    print(f"Токен сохранён в {args.env_file} ({ENV_KEY}=***). Файл .env не коммитится.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
