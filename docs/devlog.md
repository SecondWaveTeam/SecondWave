# Журнал действий агента — Second Wave (18.12.2026)

Ветка: `feat/mvp-frontend-and-deploy` (ответвлена от `feat/mvp-backend` @ `230bf9c`).

## Хронология выполненных действий

1. **11:40 — Подготовка окружения и клонирование репозитория**
   - Склонирован репозиторий `https://github.com/SecondWaveTeam/SecondWave` (ветка `feat/mvp-backend`).
   - Прочитаны `AGENTS.md`, `docs/tasks.md`, `docs/architecture.md`, `docs/plan.md`, `docs/test_plan.md`, `app/main.py`, `app/models.py`, `app/activities.py`.
   - Создана ветка `feat/mvp-frontend-and-deploy`.
   - Запущен базовый прогон существующих тестов: `uv run --with-requirements requirements.txt pytest -v tests/` → **48 passed**.

2. **11:42 — Реализация T-04 (Web Audio движок и таймеры)**
   - Создан `app/static/timers.js`: классы `FocusTimer` (`25/5`, `50/10`, автопереключение циклов), `GymRestTimer` (`60 / 90 / 120 с`), `RunIntervalTimer` (`1/1`, `3/1`, `5/1` + ручной ввод с `validateRunIntervals` + общий отсчёт пробежки), коррекция дрейфа по `Date.now()`.
   - Создан `app/static/audio-engine.js`: единый `AudioContext` + `<audio crossorigin="anonymous">` через `/api/audio?url=...`, синтез сигналов таймера (`focus` мягкий двойной синус, `gym`/`run` 3-импульсный сигнал) с ограниченным ducking и гарантированным возвратом громкости, генератор коричневого шума (выключен по умолчанию), `MediaSession API`, `Screen Wake Lock`.

3. **11:44 — Реализация T-05 (Один экран Second Wave и статика в FastAPI)**
   - Обновлён `app/main.py`: подключена раздача `app/static` (`/static` + `GET /`) и добавлен `GET /api/health`.
   - Созданы `app/static/index.html`, `app/static/styles.css`, `app/static/app.js`: выбор 3 занятий, BPM-пресеты Бега, таймеры всех 3 режимов, клиентское состояние сессии только в памяти вкладки (`playedTrackIds` → `exclude_ids`), обязательная атрибуция `FR-006`, модальное подтверждение смены занятия `FR-005`, предупреждение Wake Lock `FR-004`, строгий баннер ошибок `FR-007`.

4. **11:45 — Реализация технической части T-06 (тесты, деплой, документация курса)**
   - Создан `tests/test_p1.py`: проверки `/api/health`, раздачи статики, отсутствия секретов/Google-трекеров/Яндекса/`localStorage`, наличия элементов `FR-001`–`FR-007`, сквозной дедупликации и `409 queue_exhausted`, а также JS-юнит-тесты `timers.js` через Node.js.
   - Созданы `Dockerfile` (Python 3.12-slim, `USER appuser`, `--no-access-log`), `.dockerignore`, `amvera.yml`.
   - Созданы `docs/deploy.md`, `docs/ai-feature.md`, `docs/research/mobile-audio.md`; обновлены статусы в `docs/tasks.md`.
   - Первый прогон `pytest` поймал упоминание слова `localStorage` в шапке комментария `app/static/app.js` — комментарий исправлен, повторный прогон `pytest -v tests/` → **53 passed**, `node --check` → **PASS**.

5. **11:48 — Безопасность и фиксация коммитов T-04, T-05, T-06**
   - Создан `docs/security-checklist.md` и добавлен раздел `## Безопасность` в `AGENTS.md`.
   - Повторно прогнаны тесты: **53 passed**.
   - Сделаны коммиты:
     - `4037756` — `feat(frontend): implement Web Audio engine, timers, and single-screen UI (T-04, T-05)`
     - `03450db` — `feat(deploy,tests): add P1 tests, deploy configs, and security/course docs (T-06)`

6. **11:53 — Проверка `amvera.yml` и локальный запуск сервера**
   - Сверена схема `amvera.yml` с документацией `docs.amvera.ru` (`meta`, `build.requirementsPath`, `run.command`, `run.containerPort`).
   - Проверен `requirements.txt` (`fastapi`, `uvicorn`, `httpx`, `python-dotenv`, `pytest`).
   - Запущен локальный `uvicorn` на `http://127.0.0.1:8000` для ручной прогонки пользователем.

7. **12:01 — Исправление живого бага 2-хопового редиректа Audius → Cloudflare R2**
   - Выявлена причина `403 invalid_audio_url` при стриминге Audius: цепочка `api.audius.co` (`302`) → `creatornode.audius.co` (`307`) → `validator.<id>.r2.cloudflarestorage.com` (`200 audio/mpeg`).
   - Обновлён `app/audio_proxy.py`: добавлен `ALLOWED_REDIRECT_HOST_SUFFIXES = (".r2.cloudflarestorage.com",)` только для шагов редиректа (`allow_redirect_hosts=True`); прямые клиентские запросы к R2 по-прежнему блокируются (`403`).
   - В `tests/test_providers.py` добавлены регрессионные тесты `test_audio_proxy_follows_two_hop_audius_r2_redirect` и кейс блокировки прямого R2-запроса (`403`).
   - Прогон `pytest -v tests/` → **55 passed**.
   - Коммит `b2b29dd` — `fix(audio-proxy): allow 2-hop Audius redirect to Cloudflare R2 storage while blocking direct R2 requests`.
   - Локальный сервер перезапущен, пользователь подтвердил успешное воспроизведение.

8. **12:04 — Остановка сервера и добавление перемотки трека (ползунок)**
   - Остановлен фоновый процесс локального `uvicorn`.
   - В `app/static/index.html`, `styles.css`, `audio-engine.js`, `app.js` добавлен интерактивный `<input type="range" id="seek-slider">`, метод `seekTo(seconds)` и обработчик `MediaSession` `seekto`.
   - Добавлена проверка `#seek-slider` в `tests/test_p1.py`.
   - Прогоны `node --check` и `pytest -v tests/` → **55 passed**.
   - Коммит `478481c` — `feat(frontend): add interactive seek slider and MediaSession seekto support`.

9. **12:09 — Инструкция по 5 пользовательским прогонам, журнал и публикация ветки**
   - Создана инструкция `docs/research/user-testing-guide.md` для проведения 5 сравнительных пользовательских прогонов (`T-07`).
   - Создан данный файл `log.md`.
   - Закоммичено (`c7a64ed`) и запушено в `origin/feat/mvp-frontend-and-deploy`.

10. **12:14 — Создание и настройка проекта на Amvera**
    - В личном кабинете Amvera (`dksl`) создан проект-приложение `second-wave` (`https://cloud.amvera.ru/projects/applications/mia0/~/dksl/second-wave`), тариф `Пробный` (`0.1 CPU`, `133.12 MB RAM`, `1 GB disk`).
    - Подключён встроенный Git Amvera: `https://git.mia0.amvera.ru/dksl/second-wave`.
    - Включён публичный HTTPS-домен: `https://second-wave-dksl.mia0.amvera.tech/`.
    - Осталось за пользователем: выполнить `git push amvera feat/mvp-frontend-and-deploy:master` (с авторизацией `dksl`), добавить секрет `JAMENDO_CLIENT_ID` во вкладке «Переменные» и проверить доступность из РФ без VPN (проект создан в кластере `Miami-0` / `mia0`).

11. **12:46 — Успешная сборка и запуск на Amvera**
    - После `git push amvera feat/mvp-frontend-and-deploy:master` (`c7a64ed`) контейнер собрался и запустился (`Реплик: 1 / 1`, `Uvicorn running on http://0.0.0.0:8000`).
    - Подтверждён публичный HTTPS URL: `https://second-wave-dksl.mia0.amvera.tech/` (`GET /api/health` → `200 {"status":"ok"}`, `GET /api/activities` → `200`, SSRF-запрос к `127.0.0.1` → `403`).

12. **12:58 — Диагностика и фикс битого трека #1 в Jamendo (`404` на стороне CDN)**
    - После добавления `JAMENDO_CLIENT_ID` и рестарта контейнера `POST /api/tracks` для «Фокуса» заработал (`200 OK`), но первый трек выдачи Jamendo (`2034080`) возвращал `404 Not Found` на `prod-1.storage.jamendo.com`, тогда как треки #2 (`15655`) и #3 (`1593988`) отдавали `206 Partial Content` (`audio/mpeg`) через `/api/audio`.
    - В `app/static/app.js` добавлен автоматический пропуск битых треков (`consecutiveTrackFailures < 3` → до 2 автопропусков, строгая ошибка на 3-й подряд неудаче; с разделением `NotAllowedError` и обрыва потока). Проверено `node --check` и `pytest -v tests/` (**55 passed**). Коммит `da8985e` (на момент записи на Amvera был задеплоен предыдущий коммит `c7a64ed`).
    - *Обновление (2026-12-19):* подтверждена работа `https://second-wave-dksl.mia0.amvera.tech/` из РФ без VPN — остаёмся на `mia0` (БД и ПДн отсутствуют по `ADR-0007`, требования 152-ФЗ по локализации БД не нарушаются); журнал перенесён из корня (`log.md`) в `docs/devlog.md`.


### 2026-12-19
22. **Правки по итогам тестирования на ПК и телефоне (`app/static/app.js`, `app/static/audio-engine.js`, `app/static/timers.js`, `app/static/index.html`, `tests/test_p1.py`):**
    - Разделены `excludedTrackIds` (дедупликация, включая авто-пропущенные битые треки) и счётчик `playedCount` (увеличивается только после фактического запуска воспроизведения); добавлена защита от гонки при двойном клике на «Следующий трек».
    - В `AudioEngine` добавлена перцептивная кривая громкости (`v²`, дефолт снижен с `85%` до `70%`, максимум `100%` сохранён на `1.0`) и мягкий `DynamicsCompressorNode` перед `masterGain` для выравнивания громкости между треками и устройствами.
    - Добавлена настройка пользовательских интервалов таймера Фокуса («Работа / Перерыв (мин)») с валидацией `validateFocusIntervals` и юнит-тестами.
    - Проверено `node --check` по всем JS-файлам и `pytest -v tests/` (**55 passed**).
