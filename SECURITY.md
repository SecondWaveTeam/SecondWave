# Самопроверка безопасности — Second Wave (MVP / P1)

Дата проверки: **2026-12-20**. Все пункты ниже заполнены по результатам фактической проверки кода, истории Git, запуска автотестов и независимой проверки прода `https://second-wave-dksl.mia0.amvera.tech/` (подробный чек-лист по 11 разделам курса см. в [docs/security-checklist.md](docs/security-checklist.md)).

---

## 1. Ключи и секреты

- **Где хранятся:** единственный секрет сервиса — `JAMENDO_CLIENT_ID` (для запросов к Jamendo API v3 в режиме «Фокус»). Локально хранится только в `.env`, на продакшене — в переменных окружения Amvera (`https://second-wave-dksl.mia0.amvera.tech/`). Владелец ключа — Денис, владелец проекта на Amvera — Максим.
- **`.env` в `.gitignore`:** да (`.gitignore` содержит `.env`, `.env.*`, `!.env.example`). В `.env.example` лежит только пустое имя переменной `JAMENDO_CLIENT_ID=`.
- **Проверка истории Git (`git grep` и `git log -p`):** проверено по текущему дереву и всей истории коммитов (`git log -p -S "JAMENDO_CLIENT_ID="`) — реальных ключей и токенов в истории нет; встречаются только заглушки (`<ваш_ключ>`, `...`) в документации.
- **Видимость в коде браузера и ответах API:**
  - `JAMENDO_CLIENT_ID` используется только на сервере в `app/providers/jamendo.py`.
  - В `app/main.py` подключён фильтр логов `_RedactSecretsFilter`, который маскирует `client_id`, `token`, `api_key`, `secret`, `authorization` в логах (покрыто регрессионными тестами `test_fr007_catalog_unavailable_and_no_secret_leak`, `test_jamendo_headers_next_secret_never_leaks_in_response_or_logs`, `test_redact_secrets_filter_scrubs_all_secret_params_in_msg_and_args`).
  - Тест `test_frontend_has_no_secrets_trackers_or_yandex_refs` проверяет все файлы `app/static/` и `app/templates/` на отсутствие `JAMENDO_CLIENT_ID`, Google-трекеров, Google Fonts и `localStorage`. `sessionStorage` используется только для скрытия плашки уведомления о cookie (без `localStorage`).

---

## 2. Проверка ввода на вредный текст (ИИ-функции в P1 нет)

В MVP осознанно нет встроенной LLM-функции (см. [docs/ai-feature.md](docs/ai-feature.md)), поэтому вместо атак prompt injection проведена фактическая проверка пользовательских полей ввода и API-параметров на вредный ввод (`<script>alert(1)</script>`) и защита аудиопрокси от SSRF:

1. **Пользовательские поля ввода таймеров (`app/static/timers.js`):**
   - **Что ввели:** `<script>alert(1)</script>` в валидаторы `validateRunIntervals("<script>alert(1)</script>", "1")` (Бег) и `validateFocusIntervals("<script>alert(1)</script>", "5")` (Фокус).
   - **Что получили:** `{ ok: false, error: 'Введите положительные числа минут для бега и шага.' }` и `{ ok: false, error: 'Введите положительные числа минут для работы и перерыва.' }`. Вредоносная строка отклонена до старта таймера и не попадает в DOM как HTML.
2. **Рендер данных в DOM (`app/static/app.js`):**
   - Проверены `app/static/` и `app/templates/` на `innerHTML`, `outerHTML`, `document.write`, `eval(`. Вхождений `innerHTML` — `0`: все текстовые поля трека (исполнитель, название) и сообщения об ошибках выводятся через `textContent`, а ссылки атрибуции — через валидируемый `href` с `rel="noopener noreferrer"`.
3. **API-валидация (`POST /api/tracks`):**
   - **Что ввели:** `{"activity": "<script>alert(1)</script>", "exclude_ids": ["<script>alert(1)</script>"]}`.
   - **Что получили:** `422 Unprocessable Entity` (`application/json`, `error.code == "validation_error"`, Pydantic v2 `extra="forbid"` + discriminated union).
4. **Защита аудиопрокси `GET /api/audio` от SSRF и открытых редиректов:**
   - **Что ввели:** `GET /api/audio?url=https://evil.example.com/<script>alert(1)</script>`, а также `http://`, `file:///etc/passwd`, `127.0.0.1`, `169.254.169.254`, `localhost`, прямой запрос к `*.r2.cloudflarestorage.com` и открытый редирект с доверенного хоста.
   - **Что получили:** `400`/`403` (`error.code == "invalid_audio_url"`). Разрешены только HTTPS-хосты провайдеров (Jamendo/Audius); домен `.r2.cloudflarestorage.com` допускается **только** на шаге редиректа от доверенного хоста Audius (прямые клиентские запросы к R2 блокируются с `403`). Ответ всегда идёт с `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` и проверкой `Content-Type` (`audio/*` / `application/octet-stream`). Покрыто 24 тест-кейсами в `tests/test_providers.py`.

---

## 3. Авторизация и данные пользователей

- **Как устроен вход:** регистрации и авторизации в P1 нет (`ADR-0006`, `ADR-0007`). Пользователь открывает сервис и сразу запускает поток.
- **Почему это допустимо:** сервис полностью **stateless** и не хранит никаких пользовательских данных — нет БД, аккаунтов, профилей, истории прослушиваний, платёжных данных и персональных настроек на сервере. Текущая очередь треков и таймер живут только в памяти открытой вкладки браузера и сбрасываются при её закрытии (`FR-005`). Соответственно, класс атак IDOR (доступ пользователя А к данным пользователя Б через подмену `id`) конструктивно невозможен: на сервере нет сущностей, принадлежащих пользователям.
- **Логи и зависимости:** в продакшене `uvicorn` запускается с `--no-access-log` (`Dockerfile`, `amvera.yml`), чтобы не сохранять IP-адреса пользователей. Прогон `pip-audit --local` по зависимостям из `requirements.txt` на 2026-12-19: **0 известных уязвимостей**.

---

## 4. Найденные проблемы и план закрытия

| Находка | Статус | Что сделано / план |
|---|---|---|
| Утечка `client_id` в `headers.next` Jamendo и логах `httpx` | **Исправлено** | `_RedactSecretsFilter` в `app/main.py`, сырые ответы Jamendo не пробрасываются на клиент; 3 регрессионных теста. |
| 2-хоповый редирект Audius → Cloudflare R2 в `/api/audio` | **Исправлено** | Добавлен redirect-only allowlist `.r2.cloudflarestorage.com` с блокировкой прямых запросов к R2 (`403`); регрессионный тест `test_audio_proxy_follows_two_hop_audius_r2_redirect`. |
| Отсутствие rate limit на `POST /api/tracks` и `GET /api/audio` (риск выжечь квоту Jamendo или положить контейнер при наплыве) | **Исправлено** | In-memory скользящее окно (`app/rate_limit.py`, `429 rate_limited`, `Retry-After`) с обезличенными ключами без логирования IP; тесты в `tests/test_rate_limit.py`. |
| Проверка на боевом стенде Amvera (`main` / `amvera/master`) | **Частично закрыто (20.12)** | Независимой проверкой прода на актуальном релизе `main` / `amvera/master` (20.12.2026) подтверждены `GET /api/health` (`200`, `766 ms`), отсутствие секретов и `innerHTML` в `/static/*` и `POST /api/tracks`, отклонение `<script>` (`422`) и 8 SSRF-проб (`400`/`403`, прямой R2 → `403`). Осталось: ручной перезапуск в панели Amvera с замером `< 30 с` и проверка Push Protection в GitHub. |
| Подключение Яндекс Метрики перед запуском на Product Radar | **Подключено через `YM_ID`** | `YM_ID` подключается через переменную окружения (валидация `^\d{5,12}$`), добавлены `/`, `/app`, `/privacy`, `PUBLIC_BASE_URL`, класс `ym-disable-keys` на всех 7 `<input>` и плашка cookie на `sessionStorage` ([docs/analytics.md](docs/analytics.md)). Осталось: подтвердить живые хиты в интерфейсе Метрики и убедиться, что запись полей ввода в Вебвизоре отключена. |
