# Задачи реализации MVP — Second Wave (P1)

Основание: [spec.md](spec.md), [architecture.md](architecture.md), [plan.md](plan.md), [ADR-0006](adr/0006-pivot-to-legal-activity-player.md).

Семь задач по истории P1. **Текущий статус:** `T-02`, `T-03`, `T-04` и `T-05` выполнены (stateless FastAPI-бэкенд с rate limit, клиентский Web Audio движок с перемоткой и выравниванием громкости, 3 встроенных таймера с ручным вводом в Фокусе и Беге и адаптивный один экран готовы); `T-01` выполнена технически (скрипт, 5 фикстур и сводная таблица `D3` в `catalog-check.md` готовы, остаётся оценка 5 режимов); в `T-06` готовы `README.md`, `SECURITY.md`, `docs/security-checklist.md`, `docs/deploy.md`, `scripts/deploy.sh`, `tests/test_p1.py`, `tests/test_rate_limit.py`, `tests/test_e2e_p1.py` (80 оффлайн-тестов + 1 Playwright E2E = 81 тест), `Dockerfile`, `amvera.yml` и проверена работа `https://second-wave-dksl.mia0.amvera.tech/` из РФ без VPN — остаются финальный редеплой и ручная проверка `D2` (реальный iPhone); в `T-07` готов гайд `docs/research/user-testing-guide.md`.

---

## Фаза 0. Проверка каталогов

### T-01 — [ ] Проверить контракты и качество выдачи Jamendo API v3 и Audius API v1

**Что сделать:** написать короткий проверочный скрипт на `httpx`, который локально запрашивает метаданные и проверяет структуру ответов:
- **Jamendo API v3** (Фокус: `vocalinstrumental=instrumental`, `speed`, `fuzzytags`, `groupby=artist_id`, наличие исполнителя, названия, URL потока и ссылки CC-BY);
- **Audius API v1** (Зал: `mood=Energizing`/`Aggressive`; Бег: 3 диапазона BPM `145–160`, `160–175`, `175–190+`).

Вручную прослушать по 10 треков на каждое занятие и сохранить эталонные JSON-фиксации для тестов. *(На рабочей машине всегда включён VPN, поэтому доступность именно с РФ-IP без VPN проверяется этим же скриптом на сервере Timeweb Cloud / Amvera в `T-06`.)*

**Какие файлы:** `spikes/catalog_check.py`, `docs/research/catalog-check.md`.

**Готово, когда:** зафиксированы рабочие параметры фильтров, наличие ≥ 10 уникальных треков в каждом режиме (включая все 3 BPM-пресета Бега) и ручная оценка качества (`D3`); секрет `JAMENDO_CLIENT_ID` не попал в репозиторий и отчёт.

**Зависит от:** получения бесплатного `JAMENDO_CLIENT_ID` в `.env`. **Требования:** FR-002, FR-006, D3, ADR-0006.

**Статус:** скрипт `spikes/catalog_check.py`, 5 санитизированных JSON-фикстур (`tests/fixtures/`) и отчёт `docs/research/catalog-check.md` готовы и прошли ревью; задача остаётся открытой до ручного прослушивания треков (`D3`) командой.

---

## Фаза 1. Каркас сервиса и Union-модели

### T-02 — [x] Поднять stateless FastAPI и типизированные Union-модели 3 режимов

**Что сделать:** создать минимальный stateless FastAPI-сервис (`app/main.py`) и типизированные Pydantic-модели (`app/models.py`):
- discriminated union конфигураций `ActivityConfig = FocusConfig | GymConfig | RunConfig` (у каждого режима строго свои поля, без `json`-мешков и лишних nullable-полей);
- discriminated union запросов `TracksRequest = FocusTracksRequest | GymTracksRequest | RunTracksRequest` (поле `bpm_preset` только у `RunTracksRequest`, общее поле `exclude_ids: list[str]`);
- модель ответа `TrackItem` и структурированные коды ошибок `FR-007`;
- модуль конфигурации `app/activities.py` с 3 режимами (**Фокус / Зал / Бег**) и эндпоинт `GET /api/activities`.

Обновить `requirements.txt` (`fastapi`, `uvicorn`, `httpx`, `python-dotenv`, `pytest`).

**Какие файлы:** `app/main.py`, `app/models.py`, `app/activities.py`, `requirements.txt`, `tests/test_models.py`.

**Готово, когда:** сервис запускается локально; `GET /api/activities` отдаёт 3 типизированных режима; `pytest tests/test_models.py` подтверждает строгую валидацию Union-моделей (вкл. отклонение неизвестных занятий и `bpm_preset` вне `run`).

**Зависит от:** T-01 (подтверждённые параметры фильтров). **Требования:** FR-001, FR-002, ADR-0001, ADR-0007.

---

## Фаза 2. Адаптер каталогов (`TrackProvider`)

### T-03 — [x] Реализовать `TrackProvider` (Jamendo + Audius), `POST /api/tracks` и строгий режим ошибок

**Что сделать:** реализовать единый интерфейс `TrackProvider` (`app/providers/base.py`) и два адаптера:
- `app/providers/jamendo.py` — запросы к Jamendo API v3 для «Фокуса» (`vocalinstrumental=instrumental`, `groupby=artist_id`, обязательные `artist`, `title`, `track_url`, `audio_url`, `license`);
- `app/providers/audius.py` — запросы к Audius API v1 для «Зала» (`mood`/`genre`) и «Бега» (`bpm_min`/`bpm_max` для `145–160`, `160–175`, `175–190+`).

Подключить stateless ручку `POST /api/tracks` (фильтрует выдачу по `exclude_ids`, возвращает пачку уникальных треков и логирует `tracks_fetched` / `tracks_error` без IP и секретов) и no-cache прокси `GET /api/audio` с `Cache-Control: no-store` и строгим allowlist хостов провайдеров (защита от SSRF). Реализовать строгий режим `FR-007`: при ошибке провайдера, пустой выдаче или исчерпании уникальных треков (`all(id in exclude_ids)`) возвращать структурированный код ошибки (`catalog_unavailable`, `empty_results`, `queue_exhausted`) без скрытых фоллбэков и без повторов.

**Какие файлы:** `app/providers/__init__.py`, `app/providers/base.py`, `app/providers/jamendo.py`, `app/providers/audius.py`, `app/services.py`, `app/errors.py`, `app/audio_proxy.py`, `app/rate_limit.py`, `app/main.py`, `tests/test_providers.py`, `tests/test_rate_limit.py`.

**Готово, когда:** `pytest tests/test_providers.py` на замоканных ответах подтверждает фильтры, обязательную CC-BY ссылку для Jamendo, исключение всех `exclude_ids`, строгие коды ошибок `FR-007`, `no-store` + allowlist для `/api/audio` и отсутствие утечки `JAMENDO_CLIENT_ID` в ответах и логах.

**Зависит от:** T-01, T-02. **Требования:** FR-002, FR-003, FR-006, FR-007, ADR-0006, ADR-0007.

**Реализованный контракт API:**
- `GET /api/health` → `200` `{"status": "ok"}`.
- `GET /api/activities` → `200` `{"activities": [FocusConfig, GymConfig, RunConfig]}`.
- `POST /api/tracks` → `200` `{"activity", "bpm_preset", "tracks": [TrackItem, ...]}` (вход: `{"activity": "focus"|"gym"|"run", "bpm_preset"?: "easy"|"medium"|"fast", "exclude_ids": [...], "limit": 15}`; защищён rate limit).
- Единый формат ошибок `{"error": {"code", "message", "actions", "details"}}`: `400`/`403 invalid_audio_url`, `404 not_found`, `404 empty_results` (`["retry", "change_bpm"]` для `run`, `["retry"]` иначе), `409 queue_exhausted` (`["new_session"]`), `422 validation_error`, `429 rate_limited` (`Retry-After`, `["retry"]`), `500 internal_server_error`, `503 catalog_unavailable` (`actions: ["retry"]`).
- `GET /api/audio?url=<https-url>` → `200`/`206` стриминг с `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, поддержкой `Range`, проверкой `Content-Type` (`audio/*`, `application/octet-stream`), rate limit и HTTPS allowlist хостов провайдеров (плюс redirect-only `.r2.cloudflarestorage.com` для 2-го хопа Audius).
- Статика `app/static/` и `GET /` подключены в `app/main.py` в рамках `T-05`.

---

## Фаза 3. Аудиодвижок и интерфейс

### T-04 — [x] Реализовать клиентский Web Audio движок и логику встроенных таймеров

**Что сделать:** реализовать модули на ванильном JS:
- `app/static/audio-engine.js`: `AudioContext` + `<audio>` (`crossOrigin="anonymous"`), перцептивная кривая громкости (`v²`) + мягкий `DynamicsCompressorNode`, синтез звуковых сигналов таймера (мягкий для Фокуса, отчётливый для Зала и Бега) в одном media-канале поверх музыки без паузы и залипания громкости, генератор коричневого шума с независимой громкостью (по умолчанию выключен), перемотка (`seekTo`), `MediaSession API` (Play/Pause/Next/`seekto`, метаданные трека) и `Screen Wake Lock` на паузе;
- `app/static/timers.js`: чистая логика трёх таймеров — Фокус (`25/5` дефолт, `50/10` и ручной ввод «работа / перерыв», автопереключение циклов без паузы музыки/шума), Зал (отдых `60 / 90 / 120 с`), Бег (пресеты `1/1`, `3/1`, `5/1` мин + ручной ввод «бег / шаг» в минутах + общий отсчёт пробежки).

**Какие файлы:** `app/static/audio-engine.js`, `app/static/timers.js`.

**Готово, когда:** на ПК и доступных мобильных браузерах музыка, сигналы всех трёх таймеров и коричневый шум воспроизводятся в одном потоке без пауз и падения громкости; циклы Фокуса переключаются автоматически; таймеры работают с коррекцией по `Date.now()` (не «плывут» при троттлинге вкладки).

**Зависит от:** T-02. **Требования:** FR-003, FR-004, ADR-0001, ADR-0006.

---

### T-05 — [x] Собрать один экран Second Wave

**Что сделать:** сверстать адаптивный один экран (`app/static/index.html`, `app/static/styles.css`, `app/static/app.js`) для телефона и ПК:
- клиентское состояние активной сессии (`activity`, `bpmPreset`, `queue`, `playedTrackIds`), которое сбрасывается при завершении, смене занятия или закрытии вкладки (`FR-005`) и передаёт `exclude_ids: playedTrackIds` при доборе через `POST /api/tracks`;
- выбор 3 занятий (**Фокус / Зал / Бег**) и старт за ≤ 3 действия без регистрации;
- для Бега — переключатель 3 BPM-пресетов (по умолчанию `160–175`), пресеты интервалов `1/1`, `3/1`, `5/1` и два поля ввода («бег» и «шаг» в минутах);
- для Зала — кнопки отдыха `60 / 90 / 120 с` в один тап;
- для Фокуса — переключатель `25/5` / `50/10` и ползунок фонового шума;
- плеер (Пауза/Старт, Следующий трек, интерактивный ползунок перемотки `#seek-slider`, громкость) + кнопки «Тест сигнала» во всех режимах + отображение исполнителя, названия и кликабельной ссылки на трек (`FR-006`);
- подтверждение «Сбросить таймер и переключить занятие?» при смене занятия во время активного таймера (`FR-005`);
- строгие состояния ошибок (`FR-007`) с автопропуском до 2 битых CDN-треков (ошибка на 3-й подряд неудаче), раздельным счётчиком `playedCount` и `excludedTrackIds`, кнопкой «Повторить», предложением сменить BPM при пустой выдаче, «Начать новую сессию» при исчерпании очереди; предупреждение об ограничении мобильного браузера на паузе (`FR-004`).

**Какие файлы:** `app/static/index.html`, `app/static/styles.css`, `app/static/app.js`, `app/main.py` (подключение `GET /`, `/static/*` и `GET /api/health`).

**Готово, когда:** полный путь P1 проходит на ПК и телефоне без перезагрузки страницы; все сценарии приёмки 1–4 из `spec.md` воспроизводятся руками.

**Зависит от:** T-03, T-04. **Требования:** FR-001–FR-007.

---

## Фаза 4. Деплой, приёмка (РФ-IP и iPhone) и проверка гипотезы

### T-06 — [ ] Развернуть на Timeweb Cloud (или Amvera), проверить РФ-IP, iPhone и сквозные тесты P1

**Что сделать:**
1. Развернуть FastAPI за HTTPS на **Timeweb Cloud** (основной вариант) или **Amvera** с пробросом `JAMENDO_CLIENT_ID` через переменные окружения, без кэширования аудио и без хранения логов с IP/ПДн.
2. Прогнать `spikes/catalog_check.py` прямо с развёрнутого РФ-сервера без VPN — зафиксировать реальную доступность Jamendo и Audius (`D1`) и при необходимости активировать no-cache `/api/audio`.
3. Написать и прогнать сквозные тесты (Playwright + замоканные Jamendo/Audius) и интеграционные тесты API по [test_plan.md](test_plan.md).
4. Проверить задеплоенный MVP на **реальном iPhone (iOS Safari)** в режиме Mute и при блокировке экрана (`D2`), зафиксировать результат в `docs/research/mobile-audio.md`.

**Какие файлы:** `README.md`, `SECURITY.md`, `tests/test_p1.py`, `tests/test_rate_limit.py`, `Dockerfile`, `.dockerignore`, `amvera.yml`, `scripts/deploy.sh`, `docs/deploy.md`, `docs/security-checklist.md`, `docs/ai-feature.md`, `docs/research/mobile-audio.md`.

**Готово, когда:** сервис открывается по публичной HTTPS-ссылке из РФ без VPN; `D1` и `D2` проверены и зафиксированы; `pytest tests/` и сквозной тест проходят.

**Зависит от:** T-05. **Требования:** FR-001–FR-007, D1, D2, ADR-0006.

**Статус:** готовы `README.md`, `SECURITY.md`, расширенный `docs/security-checklist.md` (11 разделов), `docs/deploy.md`, `scripts/deploy.sh`, 80 оффлайн-тестов + 1 Playwright E2E = 81 тест (`tests/test_models.py`, `tests/test_providers.py`, `tests/test_p1.py`, `tests/test_rate_limit.py`, `tests/test_e2e_p1.py`), конфиги деплоя (`Dockerfile`, `.dockerignore`, `amvera.yml`) и протокол `docs/research/mobile-audio.md`; стенд `https://second-wave-dksl.mia0.amvera.tech/` (`mia0`) проверен из РФ без VPN. Задача остаётся открытой до финального редеплоя актуального релиза и проверки `D2` (реальный iPhone).

---

### T-07 — [ ] Провести сравнительный тест с 5 пользователями и запуск на Product Radar

**Что сделать:** провести сравнительный тест на задеплоенном MVP с 5 пользователями (привычный способ запуска и прохождения сессии vs Second Wave: число шагов и время до старта, переключения между приложениями, сбои звука после таймера, доля неподходящих треков в сессии из 10 треков и готовность использовать повторно) + короткие интервью. Зафиксировать результаты и опубликовать релиз на Product Radar.

**Какие файлы:** `docs/research/user-testing-guide.md`, `docs/research/p1-results.md`; отдельной правкой обновить статусы гипотезы и `D1–D4` в `docs/spec.md`.

**Готово, когда:** результаты всех 5 прогонов сопоставлены с критериями успеха из `spec.md` (отрицательный или неопределённый результат не скрывается), статусы гипотезы обновлены.

**Зависит от:** T-06. **Требования:** критерии успеха и проверка гипотезы из `spec.md`.

**Статус:** подготовлен гайд `docs/research/user-testing-guide.md`; проведение 5 прогонов и оформление `docs/research/p1-results.md` ждут закрытия `T-06`.
