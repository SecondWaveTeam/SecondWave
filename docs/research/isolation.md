# T-01: Исследование доступа, аудиоссылок и изоляции воспроизведения

Основание: [tasks.md](../tasks.md) (T-01), [ADR-0002](../adr/0002-playback-isolation-via-yandex-music.md), [ADR-0003](../adr/0003-oauth-token-in-browser.md).

> **Правило безопасности:** никогда не вставляйте в этот документ и не коммитьте OAuth-токены, полные подписанные URL аудиопотоков или персональные данные аккаунта.

## 1. Цель и проверяемые допущения

1. Проверить получение OAuth-токена по схеме ADR-0003 и работу `yandex-music` на тестовом аккаунте.
2. Проверить получение прямой ссылки на аудио, её время жизни (TTL — играет ли через 15 и 30 минут), заголовки CORS/Range и привязку к IP (прямое воспроизведение в браузере vs прокси через бэкенд).
3. Проверить, влияет ли запрос прямой ссылки и скачивание фрагмента аудио **без вызова `play_audio` / feedback** на повседневные рекомендации («Мою волну»), в сравнении с обычным прослушиванием той же подборки.

## 2. Подготовка окружения

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Получить OAuth-токен и сохранить в .env (файл в .gitignore)
python scripts/get_yandex_token.py
```

## 3. Протокол эксперимента

### Шаг 1. Проверка доступа

```bash
python spikes/isolation.py check-access
```

### Шаг 2. Проверка аудиоссылки, CORS/Range и TTL

```bash
# Базовая проверка + проверка TTL через 15 минут
python spikes/isolation.py check-audio --ttl-wait-minutes 15

# Проверка TTL через 30 минут (опционально с конкретным треком)
python spikes/isolation.py check-audio --track-id <TRACK_ID> --ttl-wait-minutes 30
```

Для проверки привязки к IP: запросить ссылку с одной сети/машины и попробовать открыть её с другой сети/устройства (или через мобильный браузер).

### Шаг 3. Сравнение «Моей волны» (изолированное vs обычное прослушивание)

Рекомендуемый объём среза: 20 треков «Моей волны». Для чистоты эксперимента выбирать подборку, заметно отличающуюся по жанру/настроению от обычного профиля тестового аккаунта.

```bash
# 1. Базовый срез до эксперимента
python spikes/isolation.py snapshot-wave --count 20 --out /tmp/wave_before_isolated.json

# 2. Изолированное прослушивание (только прямые ссылки + Range-запросы, без play_audio/feedback)
python spikes/isolation.py simulate-isolated --snapshot /tmp/test_playlist.json

# 3. Срез после изолированного прослушивания
python spikes/isolation.py snapshot-wave --count 20 --out /tmp/wave_after_isolated.json

# 4. Сравнение до/после изолированного прослушивания
python spikes/isolation.py compare-snapshots \
  --before /tmp/wave_before_isolated.json \
  --after /tmp/wave_after_isolated.json

# 5. Контроль: прослушать ту же подборку в официальном приложении/плеере Яндекс Музыки,
#    затем снять новый срез и сравнить
python spikes/isolation.py snapshot-wave --count 20 --out /tmp/wave_after_normal.json
python spikes/isolation.py compare-snapshots \
  --before /tmp/wave_after_isolated.json \
  --after /tmp/wave_after_normal.json
```

## 4. Результаты: доступ, TTL, CORS и прокси

| Проверка | Параметры | Статус / Значение | Вывод |
| --- | --- | --- | --- |
| OAuth-доступ (`check-access`) | `yandex-music` `Client(token).init()` | _TODO_ | _TODO_ |
| Прямая ссылка (0 мин) | `HEAD` / `GET Range: bytes=0-1023` | _TODO_ | _TODO_ |
| TTL 15 мин | `--ttl-wait-minutes 15` | _TODO_ | _TODO_ |
| TTL 30 мин | `--ttl-wait-minutes 30` | _TODO_ | _TODO_ |
| CORS (`Access-Control-Allow-Origin`) | `Origin: http://localhost:8000` | _TODO_ | _TODO_ |
| `Accept-Ranges` / `Content-Type` | `HEAD` / `GET Range` | _TODO_ | _TODO_ |
| Привязка к IP | Разные IP (сервер vs браузер) | _TODO_ | Нужен ли прокси через FastAPI? _TODO_ |

## 5. Результаты: сравнение «Моей волны»

| Сценарий | Треков до | Треков после | Совпадений (overlap) | Жаккар | Наблюдаемый сдвиг жанра/артистов |
| --- | --- | --- | --- | --- | --- |
| Базовый шум (два среза подряд без прослушивания) | 20 | 20 | _TODO_ | _TODO_ | _TODO_ |
| До → после изолированного прослушивания | 20 | 20 | _TODO_ | _TODO_ | _TODO_ |
| До → после обычного прослушивания | 20 | 20 | _TODO_ | _TODO_ | _TODO_ |

## 6. Фактические вызовы API

- В `spikes/isolation.py` используются только:
  - `Client(token).init()`
  - `client.rotor_station_tracks(...)`
  - `client.tracks([...])` → `track.get_download_info(get_direct_links=True)`
  - HTTP `HEAD` / `GET` с заголовком `Range` к CDN аудиофайла
- Методы `play_audio` и `rotor_station_feedback` **не вызываются**.

## 7. Ограничения эксперимента

- «Моя волна» стохастична: даже два среза подряд без прослушивания имеют неполное совпадение — поэтому важно фиксировать базовый шум.
- Проверка выполняется на одном тестовом аккаунте и ограниченном объёме треков; отсутствие сдвига в одном прогоне не доказывает изоляцию на 100%, но позволяет опровергнуть явное загрязнение.
- Поведение CDN (CORS, TTL, привязка к IP) может зависеть от региона и сетевого окружения.

## 8. Решение команды по ADR-0002

- **Статус эксперимента:** `Не проведён` _(обновить после прогона: Проведён / Частично проведён)_
- **Решение:** _TODO: продолжать по ADR-0002 / уточнить ADR-0002 (например, добавить проксирование аудио) / изменить подход_
- **Комментарий:** _TODO_
