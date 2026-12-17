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

## 3. Технические находки и риски для T-03 / T-04

1. **Утечка `client_id` в ответе Jamendo:** поле `headers.next` в JSON-ответе Jamendo дословно включает `client_id=...`, а `audio` содержит токен `from=...`. В `T-03` нельзя логировать сырой ответ Jamendo или пробрасывать `headers.next` на фронтенд.
2. **Битые аудиофайлы на CDN Jamendo:** трек `2034080` (*StimiBeats — Music Soothe - Meditation Music*) присутствует в выдаче `/v3.0/tracks/`, но его поток возвращает `HTTP 404` как для `mp32`, так и для `mp31` (остальные проверенные треки — `15655`, `1593988`, `29862`, `946` — отвечают `200 OK`). Клиентский плеер (`T-04`/`T-05`) должен обрабатывать `error`-событие `<audio>` в соответствии с `FR-007`.
3. **Обрывы keep-alive у шлюза Audius:** в одном из прогонов `api.audius.co` закрыл переиспользуемое соединение с `httpx.RemoteProtocolError`. Добавление транспортного ретрая (`httpx.HTTPTransport(retries=2)`) устранило сбой — стоит учесть в клиенте `T-03`.
4. **Длительность треков в Audius:** среди популярных результатов встречаются 55–87-минутные DJ-сеты (например, `W6BN0`, `6xNml`, `D7KyD`) и короткие 57–61-секундные stem-дропы (`7YmNr`, `gb7zd`). В `T-03` имеет смысл отсеивать треки короче 90 с и длиннее 600 с на стороне адаптера (в выдаче остаётся 18–24 валидных трека на запрос).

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

## 5. Ручная проверка качества выдачи (`D3` — по 10 треков на режим)

**Критерий успеха из `spec.md`:** ≤ 2 пропусков из 10 треков (≤ 20%) из-за несоответствия занятию; в «Фокусе» нет треков с вокалом и рекламных вставок.

**Статус ручного прослушивания (`D3`):** ожидает прослушивания командой (отметить `[x]` = подходит или `[-]` = пропуск + короткая причина).

### 5.1. Фокус (Jamendo API v3, instrumental)

| # | Исполнитель | Название | Длит. | Лицензия | Ссылка (CC-BY) | Оценка D3 (`[ ]` ок / причина пропуска) |
|---:|---|---|---:|---|---|---|
| 1 | StimiBeats | Music Soothe - Meditation Music | 3:36 | CC BY-NC-ND 3.0 | [Открыть](https://www.jamendo.com/track/2034080) | `[ ]` *(прим.: CDN HEAD 404)* |
| 2 | Revolution Void | Invisible Walls | 7:00 | CC BY-NC-ND 3.0 | [Открыть](https://www.jamendo.com/track/15655) | `[ ]` |
| 3 | Joystock | Lofi Chillout Hip Hop Beat | 2:29 | CC BY-NC-ND 3.0 | [Открыть](https://www.jamendo.com/track/1593988) | `[ ]` |
| 4 | Antony Raijekov | Deep blue (2005) | 3:22 | CC BY-NC-ND 3.0 | [Открыть](https://www.jamendo.com/track/29862) | `[ ]` |
| 5 | Alexander Blu | Emptiness | 4:01 | CC BY-NC 3.0 | [Открыть](https://www.jamendo.com/track/946) | `[ ]` |
| 6 | Dj Rostej | Dj Rostej - Long Way | 4:45 | CC BY-NC-SA 3.0 | [Открыть](https://www.jamendo.com/track/1062584) | `[ ]` |
| 7 | HiGhMaS | One Bright Morning | 2:00 | CC BY-NC-ND 2.0 FR | [Открыть](https://www.jamendo.com/track/415590) | `[ ]` |
| 8 | Project Divinity | Hollow City | 2:52 | CC BY-NC-SA 2.5 | [Открыть](https://www.jamendo.com/track/18243) | `[ ]` |
| 9 | Pianochocolate | Flight | 5:06 | CC BY-NC-SA 3.0 | [Открыть](https://www.jamendo.com/track/296235) | `[ ]` |
| 10 | Tryad | Arcadia | 3:40 | CC BY-SA 2.5 | [Открыть](https://www.jamendo.com/track/6581) | `[ ]` |

### 5.2. Зал (Audius API v1, `Energizing` / `Aggressive`)

| # | Исполнитель | Название | Длит. | BPM | Жанр / Mood | Ссылка | Оценка D3 |
|---:|---|---|---:|---:|---|---|---|
| 1 | Steve Aoki | Jenny - Steve Aoki & 3LAU | 2:50 | 128.7 | Electronic / Energizing | [Открыть](https://audius.co/steveaoki/jenny-steve-aoki-3lau) | `[ ]` |
| 2 | Madjin Bea | Do You Right | 3:28 | 99.9 | Electronic / Energizing | [Открыть](https://audius.co/madjinbea/do-you-right-87980) | `[ ]` |
| 3 | mija | MIJA B2B SKRILLEX BONNAROO SUNRISE SET 2014 | 73:36 | 128.4 | Electronic / Energizing | [Открыть](https://audius.co/hi_mija/mija-b2b-skrillex-bonnaroo-sunrise-set-2014) | `[ ]` |
| 4 | kayzo | LOVE TONIGHT KAYZO RMX | 3:10 | 72.6 | Electronic / Energizing | [Открыть](https://audius.co/KayzoMusic/love-tonight-kayzo-rmx-) | `[ ]` |
| 5 | Aluna | Noir Fever Audius Mix 1 | 55:34 | 128.2 | Electronic / Energizing | [Открыть](https://audius.co/alunaaa/noir-fever-audius-mix-1) | `[ ]` |
| 6 | MR•CAR/\\ACK | REMIX CONTEST: LV.4 x Mr. Carmack - Run It | 3:04 | 130.0 | Electronic / Energizing | [Открыть](https://audius.co/mrcarmack/remix-contest-lv4-x-mr-carmack-run-it) | `[ ]` |
| 7 | Emilio Rojas | Apologize | 2:24 | 140.9 | Hip-Hop/Rap / Aggressive | [Открыть](https://audius.co/emiliorojas/apologize-1) | `[ ]` |
| 8 | Subtronics | Subtronics - Obnoxious (FINAL) [ALBUM BONUS TRACK 17] | 1:59 | 72.6 | Dubstep / Aggressive | [Открыть](https://audius.co/Subtronics/subtronics-obnoxious-final-album-bonus-track-17) | `[ ]` |
| 9 | Mike Shinoda | Golden Falcon | 3:19 | 118.0 | Electronic / Energizing | [Открыть](https://audius.co/mikeshinoda/golden-falcon-373163) | `[ ]` |
| 10 | Kap Slap | Run ft. Bella Renee | 3:11 | 126.0 | Electronic / Energizing | [Открыть](https://audius.co/KapSlap/run-ft-bella-renee) | `[ ]` |

### 5.3. Бег — Лёгкий (145–160 BPM, Audius API v1)

| # | Исполнитель | Название | Длит. | BPM | Жанр / Mood | Ссылка | Оценка D3 |
|---:|---|---|---:|---:|---|---|---|
| 1 | Brownies & Lemonade | Paauer \| Baauer B2B Party Favor \| B&L Block Party LA (Live Set) | 87:45 | 151.8 | Electronic / Fiery | [Открыть](https://audius.co/TeamBandL/paauer-%7C-baauer-b2b-party-favor-%7C-bl-block-party-la-live-set-725) | `[ ]` |
| 2 | DIRTY AUDIO | BACK IN BLOOD | 2:38 | 150.1 | Trap / Rowdy | [Открыть](https://audius.co/dirtyaudio/back-in-blood--318571) | `[ ]` |
| 3 | FoxMusic | Falling Down | 2:39 | 150.3 | Electronic / Fiery | [Открыть](https://audius.co/FoxMusic/falling-down-356709) | `[ ]` |
| 4 | KtN | Turn On The Lights REMIX CONTEST | 4:29 | 149.3 | Electronic / Peaceful | [Открыть](https://audius.co/killthenoise/turn-on-the-lights-remix-contest) | `[ ]` |
| 5 | SunShy | April (feat. Isaiah Brown) | 3:01 | 150.1 | Pop / Sentimental | [Открыть](https://audius.co/ColsonXL/april-feat.-isaiah-brown-92034) | `[ ]` |
| 6 | angelbaby | Minted feat. BrandYn | 2:21 | 147.0 | Pop / Upbeat | [Открыть](https://audius.co/angelbaby/minted-feat-brandyn) | `[ ]` |
| 7 | kayzo | KAYZO x WHALES - REPLAY (REMIX CONTEST) | 4:16 | 150.3 | Electronic / Upbeat | [Открыть](https://audius.co/KayzoMusic/kayzo-x-whales-replay-remix-contest) | `[ ]` |
| 8 | Subtronics | gucci flip | 1:43 | 150.9 | Hip-Hop/Rap / Empowering | [Открыть](https://audius.co/Subtronics/gucci-flip--235197) | `[ ]` |
| 9 | angelbaby | the otherside feat. Gino The Ghost | 3:08 | 146.0 | Pop / Cool | [Открыть](https://audius.co/angelbaby/the-otherside-feat-gino-the-ghost) | `[ ]` |
| 10 | angelbaby | view from the moon feat. Stolar | 3:05 | 152.2 | Pop / Easygoing | [Открыть](https://audius.co/angelbaby/view-from-the-moon-feat-stolar) | `[ ]` |

### 5.4. Бег — Средний (160–175 BPM, по умолчанию, Audius API v1)

| # | Исполнитель | Название | Длит. | BPM | Жанр / Mood | Ссылка | Оценка D3 |
|---:|---|---|---:|---:|---|---|---|
| 1 | deadmau5 | deadmau5 - Nextra (Stem Drop) | 1:01 | 166.7 | Electronic / Cool | [Открыть](https://audius.co/deadmau5/deadmau5-nextra-stem-drop-402369) | `[ ]` |
| 2 | noodles | STAY WITH MY TRAGEDIES (Kid Laroi x Panic! at the Disco) | 2:17 | 172.3 | Rock / Other | [Открыть](https://audius.co/noodz/stay-with-my-tragedies-kid-laroi-x-panic-at-the-disco) | `[ ]` |
| 3 | sammie zonana | I Like to Bite | 4:04 | 170.0 | Pop / — | [Открыть](https://audius.co/sammiezonana/i-like-to-bite) | `[ ]` |
| 4 | wuki | Jimmy's Better On Tour [Wukileak] | 2:27 | 161.6 | Electronic / Sentimental | [Открыть](https://audius.co/wuki/jimmys-better-on-tour-wukileak--443365) | `[ ]` |
| 5 | KtN | DAZED AND CONFUSED (KILL THE NOISE FLIP) | 2:09 | 172.3 | Electronic / Romantic | [Открыть](https://audius.co/killthenoise/dazed-and-confused-kill-the-noise-flip--306771) | `[ ]` |
| 6 | Ray Garrison | Crazy Town, Ray Garrison - Leeches | 3:33 | 162.8 | Rock / Fiery | [Открыть](https://audius.co/raygarrison/crazy-town-ray-garrison-leeches) | `[ ]` |
| 7 | Allan Kingdom | Reasons | 2:07 | 162.9 | Hip-Hop/Rap / Energizing | [Открыть](https://audius.co/AllanKingdom/reasons) | `[ ]` |
| 8 | kayzo | STAY KAYZO RMX | 3:02 | 172.3 | Drum & Bass / Upbeat | [Открыть](https://audius.co/KayzoMusic/stay-kayzo-rmx) | `[ ]` |
| 9 | capshun | Juelz & Capshun - FALLEN | 3:30 | 161.6 | Electronic / Energizing | [Открыть](https://audius.co/capshun/juelz-capshun-fallen) | `[ ]` |
| 10 | ⎍ | dnb wtf | 0:57 | 162.4 | Electronic / Gritty | [Открыть](https://audius.co/subrift/dnb-wtf) | `[ ]` |

### 5.5. Бег — Быстрый (175–190+ BPM, Audius API v1)

| # | Исполнитель | Название | Длит. | BPM | Жанр / Mood | Ссылка | Оценка D3 |
|---:|---|---|---:|---:|---|---|---|
| 1 | Piscis el cantante | Lacan? | 4:09 | 184.6 | Pop / Sophisticated | [Открыть](https://audius.co/nicosabasalem/lacan-1) | `[ ]` |
| 2 | Marcoo | Disney MASHUP (Rock Cover) ft. Rebeca Querol | 2:30 | 184.6 | Rock / Energizing | [Открыть](https://audius.co/marcoo/disney-mashup-rock-cover-ft-rebeca-querol) | `[ ]` |
| 3 | College Music | Tennyson - Innerspace | 2:44 | 184.6 | Hip-Hop/Rap / Excited | [Открыть](https://audius.co/collegemusic/tennyson-innerspace-1) | `[ ]` |
| 4 | Caly Bevier | Be Alright | 2:14 | 178.2 | Pop / Fiery | [Открыть](https://audius.co/calybev/be-alright) | `[ ]` |
| 5 | Rachel Flowers | Divided Sky - Phish cover | 13:16 | 184.6 | Rock / Excited | [Открыть](https://audius.co/RFlowersMusic/divided-sky-phish-cover) | `[ ]` |
| 6 | Kronie | PLAYIN HARDER TO GET | 4:06 | 184.6 | Rock / Empowering | [Открыть](https://audius.co/Kronie/playin-harder-to-get--446747) | `[ ]` |
| 7 | Roadrunner.tb | Roadrunner TB feat. Bigg Meezy - I Know | 2:13 | 184.6 | Hip-Hop/Rap / Cool | [Открыть](https://audius.co/roadrunnertb/roadrunner-tb-feat-bigg-meezy-i-know) | `[ ]` |
| 8 | Siavoshᵍᵐ | Broken Up | 5:14 | 178.2 | Rock / Sophisticated | [Открыть](https://audius.co/Siavoshie/broken-up) | `[ ]` |
| 9 | Indus Rush | My Baby Loves to Dance feat. BetaPSI | 3:10 | 178.2 | Rock / Easygoing | [Открыть](https://audius.co/IndusRush/my-baby-loves-to-dance-feat.-betapsi-7217) | `[ ]` |
| 10 | Destinuna | Low Mileage - In Tune | 2:37 | 178.2 | Electronic / Stirring | [Открыть](https://audius.co/destinuna/low-mileage-in-tune) | `[ ]` |
