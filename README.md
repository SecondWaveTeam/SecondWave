# Second Wave

Веб-плеер без регистрации для готовой звуковой сессии под конкретное занятие (**Фокус**, **Зал**, **Бег**): подходящая музыка, встроенный таймер и опциональный коричневый шум звучат в едином аудиоканале браузера (Web Audio API) без пауз, залипания громкости и влияния на рекомендации основного стриминга.

- **Стек:** Python 3.12, FastAPI, `httpx`, Pydantic v2, HTML/CSS/Vanilla JS, Web Audio API (`ADR-0001`, `ADR-0006`, `ADR-0007`).
- **Архитектура:** полностью stateless-сервис без БД, регистрации и серверных сессий; состояние текущей вкладки живёт в памяти браузера.
- **Каталоги музыки:** Jamendo API v3 (Фокус, инструментал CC-BY) и Audius API v1 (Зал и Бег с 3 пресетами BPM: `145–160`, `160–175`, `175–190+`).

## Быстрый запуск локально

Требуются Python 3.12+ (или `uv`) и бесплатный ключ `JAMENDO_CLIENT_ID` для режима «Фокус» (режимы «Зал» и «Бег» работают через Audius без ключа).

1. Создайте `.env` из примера и добавьте ключ Jamendo:
   ```bash
   cp .env.example .env
   # Впишите свой JAMENDO_CLIENT_ID в .env
   ```
2. Запустите сервер разработки (через `uv` или виртуальное окружение `pip`):
   ```bash
   # Вариант 1: через uv (рекомендуется)
   uv run --with-requirements requirements.txt uvicorn app.main:app --reload --port 8000

   # Вариант 2: через pip + venv
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8000
   ```
3. Откройте в браузере `http://127.0.0.1:8000`. Проверка готовности API: `GET http://127.0.0.1:8000/api/health` → `{"status":"ok"}`.

## Запуск тестов (одна команда)

Все автотесты работают **оффлайн** на санитизированных фикстурах из `tests/fixtures/*.json` (сеть и реальный `JAMENDO_CLIENT_ID` не требуются; для JS-тестов таймеров в `tests/test_p1.py` используется `node`, при его отсутствии этот тест корректно пропускается):

```bash
uv run --with-requirements requirements.txt pytest -v tests/
```

*(Если используете активированное `.venv` с установленными зависимостями из `requirements.txt`, достаточно `pytest -v tests/`.)*

Что покрывают тесты:
- `tests/test_models.py` — строгая валидация discriminated union моделей 3 режимов и запросов (`422 validation_error`).
- `tests/test_providers.py` — адаптеры Jamendo и Audius (фильтры, BPM-пресеты, длительность `90–600 с`, CC-BY атрибуция `FR-006`), дедупликация `exclude_ids`, строгие коды ошибок `FR-007`, защита прокси `GET /api/audio` (SSRF, 2-хоповый редирект Audius → R2, `Cache-Control: no-store`, `Content-Type`) и редакция секретов в логах (`_RedactSecretsFilter`).
- `tests/test_p1.py` — `/api/health`, раздача статики, отсутствие секретов/сторонних трекеров во фронтенде, наличие элементов `FR-001`–`FR-007`, сквозной поток дедупликации до `409 queue_exhausted` и JS-юнит-тесты таймеров (`app/static/timers.js`).
- `tests/test_rate_limit.py` — защита `POST /api/tracks` и `GET /api/audio` от всплесков трафика (`429 rate_limited`, `Retry-After`, отсутствие IP в логах).

## Документация проекта

- [SECURITY.md](SECURITY.md) — самопроверка безопасности по факту (ключи, вредный ввод, авторизация) и [docs/security-checklist.md](docs/security-checklist.md) — расширенный чек-лист из 11 разделов.
- [docs/deploy.md](docs/deploy.md) — эксплуатация и выкладка на Amvera (`https://second-wave-dksl.mia0.amvera.tech/`), скрипт [scripts/deploy.sh](scripts/deploy.sh).
- [docs/spec.md](docs/spec.md) — спецификация MVP (`P1`, требования `FR-001`–`FR-007`, критерии успеха).
- [docs/architecture.md](docs/architecture.md) и [docs/adr/](docs/adr/) — архитектура и принятые ADR (`ADR-0001`, `ADR-0006`, `ADR-0007`).
- [docs/ai-feature.md](docs/ai-feature.md) — почему в P1 осознанно используется детерминированный подбор без LLM.
- [docs/tasks.md](docs/tasks.md), [docs/test_plan.md](docs/test_plan.md), [docs/devlog.md](docs/devlog.md) — задачи, план тестов и журнал разработки.
