# Проверка каталогов Jamendo API v3 и Audius API v1 (T-01 / D3)

- **Дата прогона:** 2026-12-17
- **Скрипт:** [spikes/catalog_check.py](../../spikes/catalog_check.py)
- **Среда прогона:** локальная машина (с активным VPN). Проверка доступности напрямую с РФ-IP без VPN (`D1`) выполняется этим же скриптом после деплоя на Timeweb Cloud / Amvera в `T-06`.
- **Эталонные санитизированные фикстуры (по 15 треков, без секретов и токенов):** `tests/fixtures/jamendo_focus.json`, `tests/fixtures/audius_gym.json`, `tests/fixtures/audius_run_easy.json`, `tests/fixtures/audius_run_medium.json`, `tests/fixtures/audius_run_fast.json`.

---

## 1. Сводка live-прогона (5 запросов)

Во всех 5 режимах запрашивалось `limit=25` треков и выполнялась проверка доступности аудиопотока через `HTTP HEAD` (без скачивания и кэширования аудио) для первых 3 треков каждого режима.

| Режим | Провайдер | HTTP | Задержка API | Валидных уникальных / всего | Пропуски обязательных полей | Выход за BPM | Stream `HEAD` (3 трека) | Итог контракта |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **Фокус** | Jamendo v3 | 200 | 1856 мс | 25 / 25 | 0 | — | 2/3 (`200`, один `404`) | PASS (с предупреждением) |
| **Зал** | Audius v1 | 200 | 465 мс | 25 / 25 | 0 | — | 3/3 (`302 → creatornode.audius.co`) | PASS |
| **Бег — Лёгкий (145–160 BPM)** | Audius v1 | 200 | 140 мс | 25 / 25 | 0 | 0 | 3/3 (`302 → creatornode.audius.co`) | PASS |
| **Бег — Средний (160–175 BPM)** | Audius v1 | 200 | 119 мс | 25 / 25 | 0 | 0 | 3/3 (`302 → creatornode.audius.co`) | PASS |
| **Бег — Быстрый (175–190+ BPM)** | Audius v1 | 200 | 121 мс | 25 / 25 | 0 | 0 | 3/3 (`302 → creatornode.audius.co`) | PASS |

### Проверка обязательных полей контракта (`FR-006`, `TrackItem`)

- **Jamendo API v3 (`GET https://api.jamendo.com/v3.0/tracks/`):** у всех 25 треков присутствуют `id`, `name` (`title`), `artist_name` (`artist`), `audio` (`audio_url`), `shareurl` (`track_url`, кликабельная страница трека) и `license_ccurl` (`license`, ссылка на Creative Commons).
- **Audius API v1 (`GET https://api.audius.co/v1/tracks/search`):** у всех 25 треков в каждом из 4 режимов пройдена проверка стриминга (`is_streamable=true`, `is_stream_gated=false`, `access.stream=true`), присутствуют `id`, `title`, `user.name` (`artist`), `permalink` (`https://audius.co{permalink}`), стабильный URL потока `https://api.audius.co/v1/tracks/{id}/stream` (отдаёт `302` на контент-ноду без протухающих подписей в клиенте) и `bpm` строго в запрошенном диапазоне.

---

## 2. Подтверждённые параметры фильтров (для T-02 / T-03)

- **Фокус (Jamendo API v3):**
  ```text
  GET https://api.jamendo.com/v3.0/tracks/
  format=json&vocalinstrumental=instrumental&fuzzytags=ambient+lofi+chillout&speed=low+medium&groupby=artist_id&audioformat=mp32&order=popularity_total&limit=25
  (+ client_id из JAMENDO_CLIENT_ID)
  ```
- **Зал (Audius API v1):**
  ```text
  GET https://api.audius.co/v1/tracks/search
  sort_method=popular&limit=25
  &mood=Energizing&mood=Aggressive
  &genre=Electronic&genre=Hip-Hop/Rap&genre=Rock&genre=Metal&genre=Techno&genre=Trap&genre=Hardstyle&genre=Dubstep&genre=Drum & Bass
  ```
- **Бег — Лёгкий (145–160 BPM, Audius API v1):** `bpm_min=145`, `bpm_max=160`, `sort_method=popular`, `genre=[Electronic, Hip-Hop/Rap, Drum & Bass, House, Techno, Trap, Dubstep, Hardstyle, Rock, Pop, Trance]`.
- **Бег — Средний (160–175 BPM, по умолчанию, Audius API v1):** `bpm_min=160`, `bpm_max=175`, те же `sort_method` и `genre`.
- **Бег — Быстрый (175–190+ BPM, Audius API v1):** `bpm_min=175` (без верхней границы `bpm_max`), те же `sort_method` и `genre`.

---

## 3. Технические находки и их учёт в `T-03`

1. **Утечка `client_id` в ответе Jamendo *(учтено в `T-03`)*:** поле `headers.next` в JSON-ответе Jamendo дословно включает `client_id=...`, а `audio` содержит токен `from=...`. В `app/providers/jamendo.py` и `app/main.py` сырой ответ не логируется и не пробрасывается на фронтенд, добавлен `_RedactSecretsFilter` с регрессионными тестами.
2. **Битые аудиофайлы на CDN Jamendo:** трек `2034080` (*StimiBeats — Music Soothe - Meditation Music*) присутствует в выдаче `/v3.0/tracks/`, но его поток возвращает `HTTP 404` как для `mp32`, так и для `mp31` (остальные проверенные треки — `15655`, `1593988`, `29862`, `946` — отвечают `200 OK`). Клиентский плеер (`T-04`/`T-05`) должен обрабатывать `error`-событие `<audio>` в соответствии с `FR-007`.
3. **Обрывы keep-alive у шлюза Audius *(учтено в `T-03`)*:** в одном из прогонов `api.audius.co` закрыл переиспользуемое соединение с `httpx.RemoteProtocolError`. В `app/main.py` и `app/providers/audius.py` подключён транспортный ретрай (`retries=2`).
4. **Длительность треков в Audius *(учтено в `T-03`)*:** среди популярных результатов встречаются 55–87-минутные DJ-сеты (например, `W6BN0`, `6xNml`, `D7KyD`) и короткие 57–61-секундные stem-дропы (`7YmNr`, `gb7zd`). В `app/providers/audius.py` включён фильтр длительности `90–600 с` (в выдаче остаётся 18–24 валидных трека на запрос).

---

## 4. Как запустить проверку повторно (в т.ч. для D1 на РФ-сервере)

```bash
# Локально (скрипт сам найдёт .env в корне репозитория)
python spikes/catalog_check.py

# На сервере Timeweb Cloud / Amvera (JAMENDO_CLIENT_ID берётся из окружения)
JAMENDO_CLIENT_ID=... python spikes/catalog_check.py --stream-sample 3

# Обновить санитизированные фикстуры для тестов
python spikes/catalog_check.py --save-fixtures tests/fixtures --fixture-limit 15
```

Код возврата `0` означает, что все выбранные режимы вернули HTTP `200`, ≥ 10 уникальных валидных треков с обязательными полями и живой аудиопоток.

---

## 5. Проверка качества выдачи по режимам (`D3`)

**Критерий успеха из `spec.md`:** каждый режим тянет подходящую по характеру и ритму музыку (≤ 20% пропусков в сессии из 10 треков; в «Фокусе» нет вокала и рекламы). Фикстуры с примерами выдачи сохранены в `tests/fixtures/*.json`.

| Режим | Провайдер и фильтр | Статус проверки `D3` | Заметка / вывод |
|---|---|---|---|
| **Фокус** | Jamendo v3 (`instrumental`, `ambient+lofi+chillout`, `low+medium`) | `[ ]` ожидает оценки | Проверить отсутствие вокала и рекламы |
| **Зал** | Audius v1 (`Energizing`/`Aggressive`, длительность `90–600 с`) | `[ ]` ожидает оценки | Проверить энергичность и отсутствие длинных миксов |
| **Бег — Лёгкий** | Audius v1 (`145–160 BPM`, длительность `90–600 с`) | `[ ]` ожидает оценки | Проверить соответствие спокойному темпу бега |
| **Бег — Средний** | Audius v1 (`160–175 BPM`, дефолт, длительность `90–600 с`) | `[ ]` ожидает оценки | Проверить ровный беговой ритм |
| **Бег — Быстрый** | Audius v1 (`175–190+ BPM`, длительность `90–600 с`) | `[ ]` ожидает оценки | Проверить высокий темп и энергичность |
