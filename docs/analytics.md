# Аналитика, воронка и приватность — Second Wave (P1)

Документ описывает семантическую воронку в Яндекс Метрике, точный инвариант активации `active_session_3m`, правила UTM-разметки, настройки приватности (152-ФЗ) и чек-лист безопасности витрины. Реализация: [`app/main.py`](../app/main.py), [`app/static/analytics.js`](../app/static/analytics.js), [`app/static/app.js`](../app/static/app.js), [`app/templates/privacy.html`](../app/templates/privacy.html).

## 1. Воронка продукта

```text
pageview (/ или /app)
  └─ open_player          (только при переходе с лендинга или /privacy в /app)
       └─ playback_started (фактическое воспроизведение <audio>, не клик Play)
            └─ timer_started     (запуск таймера в Фокусе, Зале или Беге)
                 └─ active_session_3m (180 с реального воспроизведения при идущем таймере)

Параллельные диагностические цели:
  • playback_error  (строгий баннер ошибки FR-007 с кодом из фиксированного списка)
  • feedback_click  (переход в Telegram обратной связи @TapaemHamsterCombat)
```

Прямые входы на `/app` не проходят через `open_player` — при расчёте конверсии их анализируем отдельно от трафика с лендинга `/`. Общую активацию считаем как уникальные посетители с `active_session_3m`, делённые на уникальных посетителей из сопоставимой выборки.

## 2. Семантические цели Яндекс Метрики

Все события отправляются через `ym(YM_ID, "reachGoal", goalName, safeParams)` из [`app/static/analytics.js`](../app/static/analytics.js). Допустимые ключи параметров жёстко ограничены белым списком `SAFE_PARAM_KEYS = ["source", "activity", "error_code", "page"]` (строки обрезаются до 64 символов). Персональные данные, URL треков, названия и IP в события не передаются.

| Идентификатор цели | Когда срабатывает | Разрешённые параметры | Персональные данные |
|---|---|---|---|
| `open_player` | Клик по ссылке перехода в плеер (`/app`) | `source`: `"header"`, `"hero"`, `"modes"`, `"pricing"`, `"privacy"` | Нет |
| `playback_started` | Первое событие реального воспроизведения (`<audio>` `playing`) внутри активной сессии; не чаще раза за сессию | `activity`: `"focus"`, `"gym"`, `"run"` | Нет |
| `timer_started` | Пользователь запускает или возобновляет с паузы таймер (Фокус — Старт/возобновление, Зал — пресет `60`/`90`/`120`, Бег — Старт/возобновление) | `activity`: `"focus"`, `"gym"`, `"run"` | Нет |
| `active_session_3m` | Набралось **180 секунд** реального воспроизведения при одновременно запущенном таймере в одной непрерывной сессии; не чаще раза за сессию | `activity`: `"focus"`, `"gym"`, `"run"` | Нет |
| `playback_error` | Показан строгий баннер ошибки (`FR-007`) | `activity`: `"focus"`, `"gym"`, `"run"`; `error_code`: только из белого списка (10 кодов ниже) | Нет |
| `feedback_click` | Клик по ссылке обратной связи в Telegram (`@TapaemHamsterCombat`) | `page`: `"landing"`, `"player"`, `"privacy"` | Нет |

Фиксированный белый список `error_code` (`ERROR_CODE_ALLOWLIST` в `app/static/analytics.js`):
`catalog_unavailable`, `empty_results`, `queue_exhausted`, `invalid_audio_url`, `rate_limited`, `validation_error`, `not_found`, `internal_server_error`, `autoplay_blocked`, `audio_stream_error`. Любое неизвестное значение автоматически приводится к `audio_stream_error`.

## 3. Инвариант активации `active_session_3m`

Цель `active_session_3m` реализуется классом `ActiveSessionTracker` в [`app/static/analytics.js`](../app/static/analytics.js) и опрашивается раз в 250 мс в `renderTimers()` ([`app/static/app.js`](../app/static/app.js)):

- **Порог:** `ACTIVE_SESSION_THRESHOLD_SEC = 180` секунд накопленного времени.
- **Ограничение шага:** приращение `dt` на каждом тике ограничивается `MAX_TICK_DT_SEC = 2.0` секунды, чтобы скачки фоновой вкладки или спящего режима не вызывали ложное срабатывание.
- **Условие реального воспроизведения** (`AudioEngine.isActuallyPlaying()`): одновременно `Boolean(audio.src)`, `!audio.paused`, `!audio.ended`, `!audio.seeking`, `audio.readyState >= 3` и `!this._buffering`.
- **Условие идущего таймера** (`isAnyTimerRunning()`): хотя бы один из таймеров (`focusTimer.running`, `gymTimer.running`, `runTimer.running`) сейчас отсчитывает время.
- **Что НЕ добавляет время:** пауза музыки, буферизация/зависание, перемотка ползунка, тестовый сигнал (`playCue`) и работа только коричневого шума без воспроизведения трека.
- **Несколько подходов в «Зале»:** пауза между запусками таймеров отдыха (`60`/`90`/`120` с) приостанавливает накопление (`lastTickMs = null`), но **не сбрасывает** уже накопленные секунды внутри одной сессии.
- **Сброс:** `endSession()` и переключение занятия (`applyActivitySwitch()`) полностью сбрасывают счётчик, `lastTickMs` и флаг `fired`.
- **Частота:** срабатывает не более одного раза за непрерывную сессию (`fired = true`).

Логика покрыта автотестом `test_js_analytics_active_session_tracker_and_error_allowlist` в [`tests/test_p1.py`](../tests/test_p1.py).

## 4. UTM-разметка и переходы `/` → `/app`

Ссылки на лендинг `/` для внешних каналов:

| Канал | `utm_source` | `utm_medium` | `utm_campaign` | `utm_content` |
|---|---|---|---|---|
| Учебный чат (с разрешения админа) | `telegram` | `chat` | `launch_dec26` | — |
| Личные приглашения | `direct_msg` | `dm` | `launch_dec26` | — |
| Собственные каналы | `telegram` | `own_channel` | `launch_dec26` | — |
| Профильные сообщества | `telegram` | `community` | `launch_dec26` | `focus` / `gym` / `run` |
| Product Radar (карточка) | `productradar` | `card` | `launch_dec26` | — |
| Product Radar (Telegram-пост) | `productradar` | `tg_post` | `launch_dec26` | — |
| Хабр («Покажи свой стартап») | `habr` | `startup_thread` | `launch_dec26` | — |
| Тестовый прогон команды (исключать) | любая | любая | `qa_dec26` | — |

Правила разметки:
- **Без персональных данных:** в UTM запрещено передавать имена, ники Telegram, ID участников, email или телефон.
- **Без дублирования UTM на `/` → `/app`:** ссылки внутри сайта ведут на чистые `/app` и `/app?activity=focus|gym|run`. Лендинг и плеер живут на одном домене, поэтому cookie Яндекс Метрики (`_ym_*`) автоматически сохраняет единый визит и исходный источник без перезаписи.
- **Исключение QA-трафика:** тестовые прогоны команды помечаются `utm_campaign=qa_dec26` и обязательно исключаются фильтрами/сегментами в отчётах Яндекс Метрики (как и отдельные сопровождаемые сессии `T-07`).

## 5. Настройка Яндекс Метрики и соответствие 152-ФЗ

- **Переменная окружения `YM_ID`:** необязательный числовой идентификатор счётчика (строго ASCII-цифры `^[0-9]{5,12}$`). При отсутствии или невалидном значении [`app/main.py`](../app/main.py) не вставляет код счётчика в HTML, а вызовы `trackGoal()` работают как безопасные заглушки (no-op).
- **Переменная `PUBLIC_BASE_URL`:** абсолютный адрес площадки для тегов Open Graph (по умолчанию `https://second-wave-dksl.mia0.amvera.tech`, проверяется на схему `http`/`https` и отсутствие `userinfo`, query, fragment, `&` и опасных символов).
- **Настройка в кабинете Метрики (обязательно перед публичным запуском):**
  1. Включить Вебвизор с параметром **«отключить запись содержимого полей ввода»** (настройка конфиденциальности в интерфейсе Метрики).
  2. Настроить 6 целей с типом **JavaScript-событие** и точными идентификаторами из раздела 2 (`open_player`, `playback_started`, `timer_started`, `active_session_3m`, `playback_error`, `feedback_click`).
  3. Добавить фильтр/сегмент, исключающий `utm_campaign=qa_dec26`.
- **Защита ввода в HTML:** все 7 элементов `<input>` в [`app/templates/index.html`](../app/templates/index.html) помечены классом `ym-disable-keys` (проверяется тестом в `tests/test_p1.py`).
- **Информирование о cookie:** при активном `YM_ID` внизу экрана показывается неблокирующая плашка со ссылкой на [`/privacy`](../app/templates/privacy.html); факт закрытия сохраняется только в `sessionStorage` текущей вкладки (без постоянного хранилища браузера).
- **Без зарубежных трекеров и шрифтов:** на всех страницах (`/`, `/app`, `/privacy`) отсутствуют Google Analytics, GTM, Google Fonts, Hotjar, Clarity, YouTube embed и reCAPTCHA (проверяется автотестом `test_frontend_has_no_secrets_trackers_or_yandex_refs`).
- **Без access-логов IP:** контейнер запускается с `uvicorn ... --no-access-log` (`Dockerfile`, `amvera.yml`).

## 6. Почему нет собственной SQL-таблицы `events`

По принятому [`ADR-0007`](adr/0007-stateless-no-db.md) Second Wave осознанно построен как полностью **stateless-сервис без базы данных**, аккаунтов и серверных сессий. Добавление SQL-таблицы `events` потребовало бы разворачивания и бэкапирования БД, хранения идентификаторов сессий/устройств и дополнительного контура защиты персональных данных без реальной пользы для объёмов P1. Все воронки и цели полностью закрываются обезличенными событиями в Яндекс Метрике.

## 7. Чек-лист безопасности витрины (10 пунктов)

| № | Проверка | Статус | Подтверждение в проекте |
|---|---|---|---|
| 1 | HTTPS/TLS и корректный домен | Выполнено | Встроенный TLS на Amvera (`https://second-wave-dksl.mia0.amvera.tech/`), `PUBLIC_BASE_URL` валидируется в `app/main.py`. |
| 2 | Секреты вне клиента, ответов и Git | Выполнено | `JAMENDO_CLIENT_ID` только в `.env`/Amvera; `_RedactSecretsFilter` в `app/main.py`; тест `test_frontend_has_no_secrets_trackers_or_yandex_refs`. |
| 3 | Отсутствие SQL-/командных инъекций | Выполнено (конструктивно) | БД отсутствует (`ADR-0007`), shell-вызовы из запросов не выполняются. |
| 4 | Валидация ввода и защита от XSS | Выполнено | Pydantic v2 `extra="forbid"`, валидация `YM_ID` (`^[0-9]{5,12}$`, ASCII) и `PUBLIC_BASE_URL` (без `userinfo`/`query`/`fragment`/`&`), рендер данных только через `textContent`, отсутствие `innerHTML` с внешними строками. |
| 5 | Защита прокси `/api/audio` от SSRF и открытых редиректов | Выполнено | HTTPS allowlist Jamendo/Audius; `.r2.cloudflarestorage.com` разрешён только на 2-м хопе редиректа Audius (прямые запросы к R2 → `403`); 24 теста в `tests/test_providers.py`. |
| 6 | Ограничение частоты запросов (rate limit) | Выполнено | Скользящее окно в памяти (`app/rate_limit.py`) для `POST /api/tracks` и `GET /api/audio` (`429 rate_limited`, `Retry-After`) без сохранения IP в логах. |
| 7 | Защитные заголовки ответов | Выполнено | `Cache-Control: no-store` и `X-Content-Type-Options: nosniff` на `/api/audio`, проверка `Content-Type`, `Cache-Control: no-cache` на HTML-страницах. |
| 8 | Авторизация и защита от IDOR | Не применимо (конструктивно) | Регистрации и пользовательских сущностей на сервере нет (`ADR-0006`, `ADR-0007`). |
| 9 | Приватность, 152-ФЗ и гигиена Метрики | Частично (код готов, ждёт настройки кабинета) | Готовы `/privacy`, плашка cookie на `sessionStorage`, `ym-disable-keys` на всех 7 `<input>`, `--no-access-log`, 0 зарубежных трекеров. Остаётся вручную выставить `YM_ID` и отключить запись ввода в панели Метрики. |
| 10 | Гигиена зависимостей и контейнера | Выполнено | `pip-audit --local`: 0 известных уязвимостей (2026-12-19); запуск под непривилегированным `USER appuser` в `Dockerfile`; 0 новых Python-зависимостей для витрины и аналитики. |
