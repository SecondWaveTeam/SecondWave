# Архитектура MVP — Second Wave (P1)

## Выбор стека (P1)

**Стек:** Python + FastAPI + `httpx` + HTML/CSS/ванильный JS + Web Audio API / `<audio>` (один **stateless** сервис, без БД, без серверных сессий и без авторизации; деплой на **Timeweb Cloud** или **Amvera** в РФ).

**Почему:** Команда уже знает Python и FastAPI (`ADR-0001`), отсутствие БД, аккаунтов и серверных сессий убирает хранение ПДн и утечки памяти (`ADR-0006`, `ADR-0007`), а единый клиентский аудиодвижок на Web Audio API решает главную продуктовую боль — конфликты встроенного таймера и фонового шума с музыкой в одном media-канале.

---

## Компоненты и распределение ответственности

| Часть | Технология | Что делает в P1 |
|---|---|---|
| **Бэкенд (stateless)** | Python + FastAPI + `httpx` + Pydantic | Отдаёт статику одного экрана (`GET /`, `/static/*`), healthcheck (`GET /api/health`), типизированный конфиг 3 занятий (`GET /api/activities`) и пачки уникальных треков (`POST /api/tracks` с фильтрацией по `exclude_ids`, rate limit и строгим режимом ошибок `FR-007`). Проксирует аудиопотоки через same-origin `GET /api/audio` **без кэширования** (`Cache-Control: no-store`, HTTPS allowlist Jamendo/Audius + redirect-only `.r2.cloudflarestorage.com`, rate limit — для CORS с Web Audio и чтобы не передавать IP браузера напрямую на зарубежные CDN). Состояние сессий на сервере не хранится. |
| **Адаптер каталогов (`TrackProvider`)** | Единый интерфейс на бэкенде | **Фокус → Jamendo API v3** (`vocalinstrumental=instrumental`, `speed`, `fuzzytags`, `groupby=artist_id`, обязательные поля исполнителя, названия и ссылки CC-BY; ключ `JAMENDO_CLIENT_ID` в `.env`).<br>**Зал / Бег → Audius API v1** (`mood=Energizing/Aggressive`, `genre`; для Бега — `bpm_min`/`bpm_max` по 3 пресетам: `145–160`, `160–175`, `175–190+`; отсеиваются нестримимые/gated треки и треки вне длительности `90–600 с`). |
| **Фронтенд и аудиодвижок** | HTML + CSS + ванильный JS + Web Audio API + `<audio>` | Один экран для телефона и ПК; держит состояние активной вкладки (выбранное занятие, `excludedTrackIds`, счётчик `playedCount`, таймер, громкость шума), которое сбрасывается при завершении, смене занятия или закрытии вкладки (`FR-005`). Единый аудиодвижок микширует музыку (с перцептивной кривой громкости и мягким `DynamicsCompressorNode`), сигналы встроенных таймеров (включая ручной ввод интервалов Фокуса и Бега и кнопку «Тест сигнала») и коричневый шум (Фокус) в одном media-канале, поддерживает перемотку (`#seek-slider`, `MediaSession seekto`), `MediaSession API`, `Screen Wake Lock` на паузе, ограниченный автопропуск до 2 битых CDN-треков и отображает исполнителя, название и ссылку на трек (`FR-006`). |
| **Авторизация** | Отсутствует (`ADR-0006`) | Вход без регистрации, логина, OAuth-токенов и cookie с ПДн. |
| **Хранение данных** | Без БД и без серверных сессий (`ADR-0007`) | Конфиг 3 занятий типизирован в коде бэкенда (`app/activities.py`); текущая очередь и `excludedTrackIds` живут в памяти вкладки браузера. |
| **Хостинг** | **Amvera Cloud** | Контейнер FastAPI (`https://second-wave-dksl.mia0.amvera.tech/`, кластер `mia0`, без БД/ПДн — 152-ФЗ по локализации БД не нарушается; доступ из РФ без VPN подтверждён). |

---

## Поток работы P1

```mermaid
sequenceDiagram
    participant U as Браузер (плеер + таймер + шум + played_ids)
    participant F as FastAPI на Timeweb Cloud / Amvera (stateless TrackProvider)
    participant J as Jamendo API v3 (Фокус, CC-BY)
    participant A as Audius API v1 (Зал / Бег)

    U->>F: 0. GET /api/activities (конфиг 3 занятий)
    F-->>U: FocusConfig | GymConfig | RunConfig
    U->>F: 1. POST /api/tracks (занятие + bpm_preset для Бега, exclude_ids=[])
    alt Фокус
        F->>J: 2a. Запрос инструментальных треков (без вокала)
        J-->>F: 3a. Метаданные (исполнитель, название, ссылка CC-BY, URL потока)
    else Зал / Бег
        F->>A: 2b. Запрос треков по mood / genre / bpm_min..bpm_max (90–600 с)
        A-->>F: 3b. Метаданные (исполнитель, название, ссылка, URL потока)
    end
    F-->>U: 4. Пачка уникальных треков (или строгая ошибка по FR-007)
    U->>F: 5. GET /api/audio?url=... (no-cache стрим с поддержкой Range)
    F-->>U: Аудиопоток (Cache-Control: no-store)
    U->>U: 6. Воспроизведение в Web Audio + сигналы таймера (+ шум в Фокусе) в одном канале
    U->>F: 7. Добор следующей пачки: POST /api/tracks (exclude_ids=excluded_ids)
    U->>U: 8. Завершение / смена занятия / закрытие вкладки → сброс состояния в браузере
```

---

## Типизированная модель данных (Union из 3 режимов)

Отдельной БД и плоских SQL-таблиц в P1 нет (`ADR-0007`). Вместо общих `json`-полей и лишних пустых колонок три режима описываются как **discriminated union** (`FocusConfig | GymConfig | RunConfig` и `FocusTracksRequest | GymTracksRequest | RunTracksRequest` в Pydantic) — у каждого занятия только те поля, которые ему реально принадлежат:

```mermaid
classDiagram
    class ActivityConfig {
        <<Union by activity>>
    }
    class FocusConfig {
        +Literal["focus"] activity
        +str label
        +Literal["jamendo"] provider
        +bool instrumental = true
        +list~PomodoroPreset~ timer_presets
        +int default_timer_preset_index = 0
        +bool brown_noise_enabled = true
    }
    class GymConfig {
        +Literal["gym"] activity
        +str label
        +Literal["audius"] provider
        +list~str~ moods
        +list~int~ rest_presets_sec
    }
    class RunConfig {
        +Literal["run"] activity
        +str label
        +Literal["audius"] provider
        +dict~BpmPreset, BpmRange~ bpm_presets
        +BpmPreset default_bpm = "medium"
        +list~IntervalPreset~ interval_presets_min
    }

    ActivityConfig <|-- FocusConfig
    ActivityConfig <|-- GymConfig
    ActivityConfig <|-- RunConfig

    class TracksRequest {
        <<Union by activity>>
        +list~str~ exclude_ids
        +int limit = 15
    }
    class FocusTracksRequest {
        +Literal["focus"] activity
    }
    class GymTracksRequest {
        +Literal["gym"] activity
    }
    class RunTracksRequest {
        +Literal["run"] activity
        +BpmPreset bpm_preset = "medium"
    }

    TracksRequest <|-- FocusTracksRequest
    TracksRequest <|-- GymTracksRequest
    TracksRequest <|-- RunTracksRequest

    class TrackItem {
        +str id
        +str title
        +str artist
        +str audio_url
        +str track_url
        +ProviderId provider
        +str license
        +int | None duration_sec
        +float | None bpm
    }
```

### Диагностические события (логи бэкенда)

| Событие | Когда фиксируется | Ключевые поля | Что проверяет |
|---|---|---|---|
| `tracks_fetched` | Успешный ответ `POST /api/tracks` | `activity`, `bpm_preset` *(только для run)*, `excluded_count`, `returned_count`, `latency_ms` | Скорость выдачи и отсутствие повторов при доборе |
| `tracks_error` | Сбой провайдера, пустая выдача или исчерпание очереди (`FR-007`) | `activity`, `error_code`, `latency_ms` | Надёжность каталогов и частота отказов |

> Логи не содержат IP-адресов пользователей, секретов (`JAMENDO_CLIENT_ID`) и персональных данных.

---

## Принятые и исторические решения (ADR)

- [ADR-0001: Веб-приложение на FastAPI + ванильный JS вместо расширения и SPA](adr/0001-web-app-fastapi-vanilla-js.md) (`Accepted`)
- [ADR-0002: Изоляция прослушиваний через `yandex-music` и свой `<audio>`-плеер](adr/0002-playback-isolation-via-yandex-music.md) (`Superseded by ADR-0006`)
- [ADR-0003: Авторизация через OAuth-токен Яндекса в браузере](adr/0003-oauth-token-in-browser.md) (`Superseded by ADR-0006`)
- [ADR-0004: Без отдельной БД в P1 (JSON-конфиг + память FastAPI)](adr/0004-no-database-in-p1.md) (`Superseded by ADR-0007`)
- [ADR-0005: Механизм подбора треков под вкус и активность](adr/0005-track-selection-strategy.md) (`Superseded by ADR-0006`)
- [ADR-0006: Отказ от проксирования Яндекс Музыки и переход к легальному веб-плееру под активности](adr/0006-pivot-to-legal-activity-player.md) (`Accepted`)
- [ADR-0007: Полностью stateless-бэкенд и хранение состояния сессии в памяти вкладки браузера](adr/0007-stateless-backend-and-browser-session.md) (`Accepted`)

---

## Что сломается первым при росте

1. **Лимиты и доступность бесплатных каталогов (Jamendo / Audius):** бесплатный некоммерческий план Jamendo ограничен по объёму запросов и запрещает коммерческую монетизацию; при росте нагрузки потребуется диверсификация `TrackProvider` или коммерческая лицензия.
2. **Ограничения мобильных браузеров в фоне на паузе:** в P1 работа таймера на заблокированном экране гарантирована при активном звуке, а на паузе опирается на `Screen Wake Lock`; для энергоэкономичной работы в фоне без звука (P3) потребуется PWA / нативная обёртка.
3. **Персональные настройки и история между визитами (P3–P4):** stateless-модель без хранилища идеальна для P1; когда появятся сохранение настроек и собственные пресеты, часть состояния переедет в `localStorage` браузера.

---

## Технические проверки (текущий статус)

1. **Контракты и качество каталогов (`D3`, Фаза 0):** контракты Jamendo API v3 и Audius API v1 проверены скриптом `spikes/catalog_check.py` (см. [catalog-check.md](research/catalog-check.md)); остаётся сводная оценка качества музыки по 5 режимам.
2. **Доступность из РФ без VPN (`D1`, Фаза 4):** публичный стенд `https://second-wave-dksl.mia0.amvera.tech/` проверен вручную из РФ без VPN (2026-12-19 — открывается и стримит через `/api/audio`); при необходимости фиксируем вывод `spikes/catalog_check.py`.
3. **Мобильный Web Audio на реальном iPhone (`D2`, Фаза 4):** проверить на задеплоенном MVP в iOS Safari микширование сигнала таймера и коричневого шума поверх музыки в Mute и при блокировке экрана (пока играет звук), перемотку (`MediaSession seekto`), а также `Screen Wake Lock` на паузе (см. [mobile-audio.md](research/mobile-audio.md)).
