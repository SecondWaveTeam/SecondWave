# Чек-лист безопасности — Second Wave (P1)

Основание: требования Пары 13–14, `ADR-0006`, `AGENTS.md`.

| # | Проверка | Статус | Доказательство |
|---|---|---|---|
| 1 | Секрет `JAMENDO_CLIENT_ID` хранится только в `.env` / env платформы, не попадает в Git, ответы API, JS и логи | **Пройдено** | `.env` в `.gitignore`; фильтр `_RedactSecretsFilter` в `app/main.py`; тесты `test_fr007_catalog_unavailable_and_no_secret_leak`, `test_jamendo_headers_next_secret_never_leaks_in_response_or_logs`, `test_redact_secrets_filter_scrubs_all_secret_params_in_msg_and_args`, `test_frontend_has_no_secrets_trackers_or_yandex_refs`. |
| 2 | Защита от SSRF и открытых редиректов в прокси `GET /api/audio` | **Пройдено** | Строгий HTTPS allowlist хостов Jamendo/Audius, проверка каждого редиректа, запрет не-аудио `Content-Type`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`; 17 автотестов в `tests/test_providers.py`. |
| 3 | Отсутствие сбора ПДн, регистрации, OAuth Google/Apple и сторонних Google-скриптов (152-ФЗ, ст. 13.55 КоАП РФ) | **Пройдено** | Stateless-архитектура без БД и аккаунтов (`ADR-0004`, `ADR-0006`); `--no-access-log` в `Dockerfile` и `amvera.yml`; тест `test_frontend_has_no_secrets_trackers_or_yandex_refs`. |
| 4 | Строгая валидация входных данных (отклонение неизвестных полей/занятий и невалидных интервалов) | **Пройдено** | Pydantic `extra="forbid"` + discriminated union `TracksRequest` (`tests/test_models.py`); `validateRunIntervals` (`tests/test_p1.py`). |
| 5 | Контейнер запускается не от `root` | **Пройдено** | `USER appuser` в `Dockerfile`. |
| 6 | Проверка в проде: отсутствие секретов в `F12 → Sources / Network` и работа по HTTPS без VPN | **Ожидает деплоя (`T-06`)** | Выполняется после выкладки на Timeweb Cloud / Amvera (см. `docs/deploy.md`). |
