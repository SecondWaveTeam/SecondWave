# Second Wave — исследование пользовательских болей после pivot

- **Дата сбора:** 16 декабря 2026 года
- **Основание:** [ADR-0006](../adr/0006-pivot-to-legal-activity-player.md), [spec.md](../spec.md)
- **Источники:** публичные обсуждения на Reddit и отзывы в US App Store (2024–2026), а также подтверждённые ранее кейсы засорения рекомендаций.

---

## 1. Зал и интервальные тренировки: конфликты таймеров с музыкой

1. **После сигнала таймера громкость музыки залипает на минимуме (audio ducking bug):**
   - [r/fitbod (2024-03-21)](https://reddit.com/r/fitbod/comments/1bked4u/does_fitbod_mess_woth_anyone_elses_music_volume): *«When the timer 'ding' goes off it turns the spotify music down for a sec and then it usually returns - but very often the music will stay a bit muted, even though volume is maxed. Decreasing and increasing volume doesn't help - max stays low. Annoying bug.»*
   - [r/Gravl (2024-08-02)](https://reddit.com/r/Gravl/comments/1eiaw13/audio_issue_after_timer_bell_sound) — аналогичные жалобы на падение громкости после сигнала отдыха.
   - [r/Boostcamp](https://reddit.com/r/Boostcamp/comments/1jl8m01/bug_with_audio_volume) — баг с громкостью аудио после таймера.

2. **Таймер отдыха ставит музыку на паузу после каждого подхода:**
   - [r/Hevy (2024-08-12)](https://reddit.com/r/Hevy/comments/1eqb9lk/hevy_app_timer_stops_spotify_every_set): *«Trying this app out and every time my set timer goes off, my music stops like 1 second later. EVERYTIME. Any suggestions?»*
   - [r/crossfit (2026-06-12)](https://reddit.com/r/crossfit/comments/1u3unu1/i_built_a_crossfit_timer_for_apple_tv): *«The one thing that always killed the vibe: every interval timer app I tried would pause or duck the music the second a beep fired... The main thing it does: the beeps layer on top of your music without touching the volume, so whatever's playing just keeps playing.»*

3. **Сигнал таймера не слышно без постоянного взгляда на экран:**
   - [r/MacroFactor (2026-01-23)](https://reddit.com/r/MacroFactor/comments/1qky9b4/macrofactor_workouts_feedback_make_the_rest_timer): *«The biggest thing you could to make the UX of MacroFactor Workouts better for me is make the rest timer "noisier". I am always seeming to miss it unless I'm watching my phone carefully.»*

---

## 2. Фокус (работа, учёба, кодинг): подписки, монотонность, вокал, реклама и несколько вкладок

1. **Дорогие подписки и агрессивные апселлы в сервисах для фокуса (Endel, Brain.fm, Noisli):**
   - [Endel, App Store US (дек 2026)](https://apps.apple.com/us/app/endel-focus-sleep-sounds/id1346247457?see-all=reviews): *«I'm already a paying customer. I open this app to focus, and the first thing it does is interrupt me with a sales pitch»*
   - [Brain.fm, App Store US (нояб 2026)](https://apps.apple.com/us/app/brain-fm-focus-sleep-music/id1110684238?see-all=reviews): *«it really doesn’t justify a monthly fee as the music doesn’t change»*
   - [r/adhdwomen (авг 2026)](https://reddit.com/r/adhdwomen/comments/1vul10m/endel_vs_brain_fm_vs_calm_i_paid_for_all_to_see): *«brain fm… it's too repetitive and loops. if you need something to use everyday, i'd skip it»*

2. **Вокал и внезапная реклама выбивают из рабочего потока:**
   - [r/FanFiction](https://reddit.com/r/FanFiction/comments/zedaf7/do_you_listen_to_musicvideos_while_writing): *«I’ve noticed that lyrics distract me when I am working and it’s much easier for me to focus if it’s something that doesn’t have words to it.»*
   - [r/pomodoro (2026-03-29)](https://reddit.com/r/pomodoro/comments/1s6hjur/i_couldnt_find_a_clean_nondistracting_432hz_deep): *«I found that most "study with me" or "lofi" videos on YouTube either have distracting melodies or insert sudden, loud mid-roll ads that completely destroy my flow state.»*

3. **Приходится держать несколько вкладок ради фона и музыки:**
   - [r/h3h3productions (2026-07-17)](https://reddit.com/r/h3h3productions/comments/1uyzn0l/h3_podcast_for_workstudyfocus): *«You could open two tabs. One of the pod and the other for the music.»*

---

## 3. Бег: неточный ритм (BPM) и ручные костыли

1. **Заявленный и реальный BPM в готовых и AI-плейлистах не совпадают:**
   - [r/truespotify (2026-01-26)](https://reddit.com/r/truespotify/comments/1qnqn95/spotifys_ai_generated_playlist_are_bs_most_of): *«Spotify's AI generated playlist are BS! Most of these songs are not in 150 bpm... I googled some of these songs + BPM and they don't fit the theme of the playlist»*
   - [r/running](https://reddit.com/r/running/comments/ldcbe2/what_is_the_best_way_to_find_music_that_has_the): *«I have found several spotify playlists listed as 160-180 that actually have a lot of 130bpm songs.»*

2. **Ритм музыки напрямую влияет на темп бега, а простые интервальные сигналы поверх музыки востребованы:**
   - [r/runcommunity (2026-06-14)](https://reddit.com/r/runcommunity/comments/1u5modt/anyone_elses_running_playlist_messes_with_their): *«Yea it can definitely affect your pace... when I’m trying to go faster I’d typically search for higher cadence 170 BPM songs»*
   - [r/XXRunning (2025-08-01)](https://reddit.com/r/XXRunning/comments/1meuwxc/best_app_for_custom_intervals): *«Simple interval timer. It beeps and not voice cues. Free and will work over music player and podcast apps.»*

---

## 4. Засорение повседневных рекомендаций в основном стриминге (подтверждено ранее)

- [Яндекс Музыка, бег](https://yandexmusic.userecho.ru/communities/45/topics/71-rezhim-inkognito-bez-vliyaniya-na-rekomendatsii): *«в моей волне только такое направление и предлагалось»*
- [Spotify Community, зал](https://community.spotify.com/t5/Your-Library/How-to-ignore-a-playlist-from-contributing-to-your-music/td-p/5420602): *«weaving its way through ALL recommendations that Spotify is giving me (Daily Mix, Discover Weekly, etc.)»*
- [Reddit r/spotify, фокус](https://www.reddit.com/r/spotify/comments/96134v/i_listened_to_a_lot_of_lofi_beats_to_help_focus/): *«but DW won't stop giving me lofi beats.»*
