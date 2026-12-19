/**
 * Second Wave P1 single-screen UI controller (Vanilla JS).
 * Stateless client session in tab memory only (no persistent browser storage, no PII, FR-001..FR-007).
 */
(function () {
  "use strict";

  const {
    formatClock,
    validateFocusIntervals,
    validateRunIntervals,
    FocusTimer,
    GymRestTimer,
    RunIntervalTimer,
  } = window.SecondWaveTimers;
  const AudioEngine = window.SecondWaveAudioEngine;

  const ACTIVITY_LABELS = { focus: "Фокус", gym: "Зал", run: "Бег" };
  const REFILL_THRESHOLD = 3;
  const MAX_CONSECUTIVE_TRACK_FAILURES = 3;

  const state = {
    activitiesById: {},
    activity: "focus",
    bpmPreset: "medium",
    sessionActive: false,
    loading: false,
    refilling: false,
    queue: [],
    currentTrack: null,
    currentTrackCounted: false,
    excludedTrackIds: new Set(),
    playedCount: 0,
    pendingSwitchActivity: null,
    seeking: false,
    switchingTrack: false,
    consecutiveTrackFailures: 0,
  };

  // DOM elements
  const els = {
    tabs: Array.from(document.querySelectorAll(".tab-btn")),
    runBpmPanel: document.getElementById("run-bpm-panel"),
    bpmBtns: Array.from(document.querySelectorAll("#bpm-presets .pill-btn")),
    btnStartSession: document.getElementById("btn-start-session"),
    btnEndSession: document.getElementById("btn-end-session"),

    errorBanner: document.getElementById("error-banner"),
    errorTitle: document.getElementById("error-title"),
    errorMessage: document.getElementById("error-message"),
    errorActions: document.getElementById("error-actions"),
    pauseWarning: document.getElementById("pause-warning"),

    sessionBadge: document.getElementById("session-badge"),
    queueMeta: document.getElementById("queue-meta"),
    trackTitle: document.getElementById("track-title"),
    trackArtist: document.getElementById("track-artist"),
    trackAttribution: document.getElementById("track-attribution"),
    trackLicense: document.getElementById("track-license"),
    trackLink: document.getElementById("track-link"),
    seekSlider: document.getElementById("seek-slider"),
    timeCurrent: document.getElementById("time-current"),
    timeTotal: document.getElementById("time-total"),
    btnPlayPause: document.getElementById("btn-play-pause"),
    btnNextTrack: document.getElementById("btn-next-track"),
    musicVolume: document.getElementById("music-volume"),
    musicVolumeVal: document.getElementById("music-volume-val"),
    brownNoiseRow: document.getElementById("brown-noise-row"),
    noiseVolume: document.getElementById("noise-volume"),
    noiseVolumeVal: document.getElementById("noise-volume-val"),

    timerPanels: {
      focus: document.getElementById("timer-panel-focus"),
      gym: document.getElementById("timer-panel-gym"),
      run: document.getElementById("timer-panel-run"),
    },
    focusDisplay: document.getElementById("focus-display"),
    focusPhasePill: document.getElementById("focus-phase-pill"),
    focusPresetBtns: Array.from(document.querySelectorAll("#focus-presets .pill-btn")),
    focusCustomWork: document.getElementById("focus-custom-work"),
    focusCustomBreak: document.getElementById("focus-custom-break"),
    btnFocusApply: document.getElementById("btn-focus-apply"),
    focusCustomError: document.getElementById("focus-custom-error"),
    btnFocusToggle: document.getElementById("btn-focus-toggle"),
    btnFocusReset: document.getElementById("btn-focus-reset"),
    btnTestCueFocus: document.getElementById("btn-test-cue-focus"),

    gymDisplay: document.getElementById("gym-display"),
    gymStatusPill: document.getElementById("gym-status-pill"),
    gymPresetBtns: Array.from(document.querySelectorAll("#gym-presets .pill-btn")),
    btnGymReset: document.getElementById("btn-gym-reset"),
    btnTestCueGym: document.getElementById("btn-test-cue-gym"),

    runDisplay: document.getElementById("run-display"),
    runPhasePill: document.getElementById("run-phase-pill"),
    runPresetBtns: Array.from(document.querySelectorAll("#run-presets .pill-btn")),
    runCustomRun: document.getElementById("run-custom-run"),
    runCustomWalk: document.getElementById("run-custom-walk"),
    btnRunApply: document.getElementById("btn-run-apply"),
    runCustomError: document.getElementById("run-custom-error"),
    btnRunToggle: document.getElementById("btn-run-toggle"),
    btnRunReset: document.getElementById("btn-run-reset"),
    btnTestCueRun: document.getElementById("btn-test-cue-run"),

    confirmModal: document.getElementById("confirm-modal"),
    btnConfirmYes: document.getElementById("btn-confirm-yes"),
    btnConfirmCancel: document.getElementById("btn-confirm-cancel"),
    audioEl: document.getElementById("audio-el"),
  };

  // Audio engine
  const audio = new AudioEngine({
    audioElement: els.audioEl,
    onEnded: () => playNextTrack(),
    onNextTrack: () => playNextTrack(),
    onPlayError: (msg) => {
      showError({
        title: "Ошибка воспроизведения",
        message: msg,
        actions: ["retry"],
      });
    },
    onPlayStateChange: (isPlaying) => {
      els.btnPlayPause.textContent = isPlaying ? "Пауза" : "Играть";
      if (isPlaying && state.currentTrack && !state.currentTrackCounted) {
        state.currentTrackCounted = true;
        state.playedCount += 1;
        renderQueueMeta();
      }
      updateWakeLockAndPauseNotice();
    },
  });

  // Timers
  const focusTimer = new FocusTimer({
    workMin: 25,
    breakMin: 5,
    onCue: () => audio.playCue("focus"),
  });

  const gymTimer = new GymRestTimer({
    onCue: () => audio.playCue("gym"),
  });

  const runTimer = new RunIntervalTimer({
    runMin: 3,
    walkMin: 1,
    onCue: () => audio.playCue("run"),
  });

  function isAnyTimerActive() {
    return focusTimer.isActive() || gymTimer.isActive() || runTimer.isActive();
  }

  function isAnyTimerRunning() {
    return focusTimer.running || gymTimer.running || runTimer.running;
  }

  function resetAllTimers() {
    focusTimer.reset();
    gymTimer.reset();
    runTimer.reset();
    renderTimers();
    updateWakeLockAndPauseNotice();
  }

  function updateWakeLockAndPauseNotice() {
    const timerRunning = isAnyTimerRunning();
    const audioActive = audio.isAudioActive();
    const needWakeLock = timerRunning && !audioActive;
    audio.setWakeLockNeeded(needWakeLock);
    els.pauseWarning.classList.toggle("hidden", !needWakeLock);
  }

  // Error banner (FR-007)
  function hideError() {
    els.errorBanner.classList.add("hidden");
    els.errorActions.innerHTML = "";
  }

  function showError({ title, message, actions = [] }) {
    els.errorTitle.textContent = title || "Ошибка каталога";
    els.errorMessage.textContent = message || "Не удалось получить треки.";
    els.errorActions.innerHTML = "";

    const actionLabels = {
      retry: "Повторить",
      change_bpm: "Сменить BPM",
      new_session: "Начать новую сессию",
    };

    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-secondary";
      btn.dataset.action = act;
      btn.textContent = actionLabels[act] || act;
      btn.addEventListener("click", () => handleErrorAction(act));
      els.errorActions.appendChild(btn);
    });

    els.errorBanner.classList.remove("hidden");
  }

  function handleErrorAction(action) {
    hideError();
    if (action === "retry") {
      if (!state.sessionActive || !state.currentTrack) {
        startSession();
      } else {
        refillQueue();
      }
    } else if (action === "change_bpm") {
      const order = ["easy", "medium", "fast"];
      const nextIdx = (order.indexOf(state.bpmPreset) + 1) % order.length;
      setBpmPreset(order[nextIdx]);
      startSession();
    } else if (action === "new_session") {
      endSession();
      startSession();
    }
  }

  // Backend API calls
  async function loadActivities() {
    try {
      const resp = await fetch("/api/activities");
      if (!resp.ok) return;
      const data = await resp.json();
      (data.activities || []).forEach((cfg) => {
        state.activitiesById[cfg.activity] = cfg;
      });
    } catch (_err) {
      // Static defaults in HTML remain usable
    }
  }

  async function requestTracksBatch() {
    const payload = {
      activity: state.activity,
      exclude_ids: Array.from(state.excludedTrackIds),
      limit: 15,
    };
    if (state.activity === "run") {
      payload.bpm_preset = state.bpmPreset;
    }

    const resp = await fetch("/api/tracks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await resp.json().catch(() => null);
    if (!resp.ok) {
      const err = data && data.error ? data.error : {};
      const errObj = new Error(err.message || "Каталог временно недоступен.");
      errObj.code = err.code || "catalog_unavailable";
      errObj.actions = err.actions && err.actions.length ? err.actions : ["retry"];
      throw errObj;
    }
    return data.tracks || [];
  }

  async function startSession() {
    if (state.loading) return;
    hideError();
    state.loading = true;
    els.btnStartSession.disabled = true;
    els.btnStartSession.textContent = "Загружаем треки...";

    try {
      await audio.ensureContext();
      const tracks = await requestTracksBatch();
      state.queue = tracks.filter((t) => !state.excludedTrackIds.has(t.id));
      state.sessionActive = true;
      els.btnStartSession.classList.add("hidden");
      els.btnEndSession.classList.remove("hidden");
      await playNextTrack();
    } catch (err) {
      showError({
        title: "Не удалось запустить поток",
        message: err.message,
        actions: err.actions || ["retry"],
      });
    } finally {
      state.loading = false;
      els.btnStartSession.disabled = false;
      els.btnStartSession.textContent = "Запустить поток";
    }
  }

  async function refillQueue() {
    if (state.refilling || !state.sessionActive) return;
    state.refilling = true;
    try {
      const tracks = await requestTracksBatch();
      const existingIds = new Set(state.queue.map((t) => t.id));
      const fresh = tracks.filter(
        (t) => !state.excludedTrackIds.has(t.id) && !existingIds.has(t.id)
      );
      state.queue.push(...fresh);
      renderQueueMeta();
    } catch (err) {
      showError({
        title: "Очередь не пополнилась",
        message: err.message,
        actions: err.actions || ["retry"],
      });
    } finally {
      state.refilling = false;
    }
  }

  async function playNextTrack(isAutoSkip = false) {
    if (!state.sessionActive) return;
    if (state.switchingTrack && !isAutoSkip) return;
    state.switchingTrack = true;
    els.btnNextTrack.disabled = true;
    hideError();

    try {
      if (state.queue.length === 0) {
        await refillQueue();
      }

      if (state.queue.length === 0) {
        audio.pause();
        els.btnPlayPause.disabled = true;
        els.btnNextTrack.disabled = false;
        return;
      }

      const nextTrack = state.queue.shift();
      state.currentTrack = nextTrack;
      state.currentTrackCounted = false;
      state.excludedTrackIds.add(nextTrack.id);
      renderTrack(nextTrack);
      renderQueueMeta();

      try {
        await audio.playTrack(nextTrack, ACTIVITY_LABELS[state.activity]);
        state.consecutiveTrackFailures = 0;
        if (!state.currentTrackCounted) {
          state.currentTrackCounted = true;
          state.playedCount += 1;
          renderQueueMeta();
        }
        els.btnPlayPause.disabled = false;
        els.btnNextTrack.disabled = false;
      } catch (err) {
        const isAutoplayBlocked = err && err.name === "NotAllowedError";
        if (!isAutoplayBlocked) {
          state.consecutiveTrackFailures += 1;
          if (
            state.consecutiveTrackFailures < MAX_CONSECUTIVE_TRACK_FAILURES &&
            state.queue.length > 0
          ) {
            return await playNextTrack(true);
          }
        }
        showError({
          title: isAutoplayBlocked
            ? "Браузер заблокировал автозапуск"
            : "Не удалось загрузить аудиопоток",
          message: isAutoplayBlocked
            ? "Нажмите «Играть» для запуска звука."
            : "Трек недоступен на стороне каталога. Нажмите «Следующий трек» или «Повторить».",
          actions: ["retry"],
        });
        els.btnPlayPause.disabled = false;
        els.btnNextTrack.disabled = false;
      }

      if (state.queue.length <= REFILL_THRESHOLD) {
        refillQueue();
      }
    } finally {
      if (!isAutoSkip) {
        state.switchingTrack = false;
      }
    }
  }

  function endSession() {
    audio.stopAll();
    resetAllTimers();
    hideError();

    state.sessionActive = false;
    state.queue = [];
    state.currentTrack = null;
    state.currentTrackCounted = false;
    state.excludedTrackIds.clear();
    state.playedCount = 0;
    state.switchingTrack = false;
    state.consecutiveTrackFailures = 0;

    els.noiseVolume.value = "0";
    els.noiseVolumeVal.textContent = "Выкл";
    els.btnStartSession.classList.remove("hidden");
    els.btnEndSession.classList.add("hidden");
    els.btnPlayPause.disabled = true;
    els.btnNextTrack.disabled = true;
    els.btnPlayPause.textContent = "Пауза";

    els.sessionBadge.textContent = "Сессия не запущена";
    els.sessionBadge.classList.remove("live");
    els.queueMeta.textContent = "";
    els.trackTitle.textContent = "Выберите занятие и нажмите «Запустить поток»";
    els.trackArtist.textContent = "—";
    els.trackAttribution.classList.add("hidden");
    state.seeking = false;
    els.seekSlider.value = "0";
    els.seekSlider.disabled = true;
    els.timeCurrent.textContent = "00:00";
    els.timeTotal.textContent = "00:00";
  }

  function renderTrack(track) {
    els.sessionBadge.textContent = `Активна: ${ACTIVITY_LABELS[state.activity]}`;
    els.sessionBadge.classList.add("live");
    els.trackTitle.textContent = track.title;
    els.trackArtist.textContent = track.artist;
    els.trackLicense.textContent = `${track.provider.toUpperCase()} · ${track.license}`;
    els.trackLink.href = track.track_url;
    els.trackAttribution.classList.remove("hidden");
  }

  function renderQueueMeta() {
    if (!state.sessionActive) {
      els.queueMeta.textContent = "";
      return;
    }
    els.queueMeta.textContent = `В очереди: ${state.queue.length} · Прослушано: ${state.playedCount}`;
  }

  // Activity switching with confirmation if timer is active (FR-005)
  function requestActivitySwitch(nextActivity) {
    if (nextActivity === state.activity) return;
    if (isAnyTimerActive()) {
      state.pendingSwitchActivity = nextActivity;
      els.confirmModal.classList.remove("hidden");
      return;
    }
    applyActivitySwitch(nextActivity);
  }

  function applyActivitySwitch(nextActivity) {
    endSession();
    state.activity = nextActivity;

    els.tabs.forEach((btn) => {
      const active = btn.dataset.activity === nextActivity;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });

    els.runBpmPanel.classList.toggle("hidden", nextActivity !== "run");
    els.brownNoiseRow.classList.toggle("hidden", nextActivity !== "focus");

    Object.entries(els.timerPanels).forEach(([key, panel]) => {
      panel.classList.toggle("hidden", key !== nextActivity);
    });

    renderTimers();
  }

  function setBpmPreset(preset) {
    state.bpmPreset = preset;
    els.bpmBtns.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.bpm === preset);
    });
    if (state.sessionActive && state.activity === "run") {
      state.queue = [];
      state.excludedTrackIds.clear();
      playNextTrack();
    }
  }

  // Timer rendering
  function renderTimers() {
    const f = focusTimer.tick();
    els.focusDisplay.textContent = f.formatted;
    const fPhaseLabel = f.phase === "work" ? "Работа" : "Перерыв";
    els.focusPhasePill.textContent = `${fPhaseLabel} · цикл ${f.completedWorkCycles + 1}`;
    els.btnFocusToggle.textContent = f.running ? "Пауза таймера" : "Старт таймера";

    const g = gymTimer.tick();
    els.gymDisplay.textContent = g.formatted;
    els.gymStatusPill.textContent = g.running ? "Отдых идёт" : "Готов";

    const r = runTimer.tick();
    els.runDisplay.textContent = r.formatted;
    const rPhaseLabel = r.phase === "run" ? "Бег" : "Шаг";
    els.runPhasePill.textContent = `${rPhaseLabel} · всего ${r.formattedElapsed}`;
    els.btnRunToggle.textContent = r.running ? "Пауза интервалов" : "Старт интервалов";

    updateWakeLockAndPauseNotice();
  }

  // Event bindings
  els.tabs.forEach((btn) => {
    btn.addEventListener("click", () => requestActivitySwitch(btn.dataset.activity));
  });

  els.bpmBtns.forEach((btn) => {
    btn.addEventListener("click", () => setBpmPreset(btn.dataset.bpm));
  });

  els.btnStartSession.addEventListener("click", () => startSession());
  els.btnEndSession.addEventListener("click", () => endSession());

  els.btnPlayPause.addEventListener("click", async () => {
    if (els.audioEl.paused) {
      await audio.resume();
    } else {
      audio.pause();
    }
  });

  els.btnNextTrack.addEventListener("click", () => playNextTrack());

  els.musicVolume.addEventListener("input", () => {
    const pct = Number(els.musicVolume.value);
    els.musicVolumeVal.textContent = `${pct}%`;
    audio.setMusicVolume(pct / 100);
  });

  els.noiseVolume.addEventListener("input", async () => {
    const pct = Number(els.noiseVolume.value);
    els.noiseVolumeVal.textContent = pct === 0 ? "Выкл" : `${pct}%`;
    await audio.setBrownNoiseVolume(pct / 100);
    updateWakeLockAndPauseNotice();
  });

  // Focus timer controls
  els.focusPresetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      els.focusPresetBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      els.focusCustomWork.value = btn.dataset.work;
      els.focusCustomBreak.value = btn.dataset.break;
      els.focusCustomError.classList.add("hidden");
      focusTimer.setPreset(Number(btn.dataset.work), Number(btn.dataset.break));
      renderTimers();
    });
  });

  els.btnFocusApply.addEventListener("click", () => {
    const check = validateFocusIntervals(els.focusCustomWork.value, els.focusCustomBreak.value);
    if (!check.ok) {
      els.focusCustomError.textContent = check.error;
      els.focusCustomError.classList.remove("hidden");
      return;
    }
    els.focusCustomError.classList.add("hidden");
    els.focusPresetBtns.forEach((b) => b.classList.remove("active"));
    focusTimer.setPreset(check.workMin, check.breakMin);
    renderTimers();
  });

  els.btnFocusToggle.addEventListener("click", async () => {
    await audio.ensureContext();
    if (focusTimer.running) {
      focusTimer.pause();
    } else {
      focusTimer.start();
    }
    renderTimers();
  });

  els.btnFocusReset.addEventListener("click", () => {
    focusTimer.reset();
    renderTimers();
  });

  els.btnTestCueFocus.addEventListener("click", () => audio.playCue("focus"));

  // Gym timer controls
  els.gymPresetBtns.forEach((btn) => {
    btn.addEventListener("click", async () => {
      await audio.ensureContext();
      els.gymPresetBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      gymTimer.start(Number(btn.dataset.sec));
      renderTimers();
    });
  });

  els.btnGymReset.addEventListener("click", () => {
    gymTimer.reset();
    els.gymPresetBtns.forEach((b) => b.classList.remove("active"));
    renderTimers();
  });

  els.btnTestCueGym.addEventListener("click", () => audio.playCue("gym"));

  // Run timer controls
  els.runPresetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      els.runPresetBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      els.runCustomRun.value = btn.dataset.run;
      els.runCustomWalk.value = btn.dataset.walk;
      els.runCustomError.classList.add("hidden");
      runTimer.setIntervals(Number(btn.dataset.run), Number(btn.dataset.walk));
      renderTimers();
    });
  });

  els.btnRunApply.addEventListener("click", () => {
    const check = validateRunIntervals(els.runCustomRun.value, els.runCustomWalk.value);
    if (!check.ok) {
      els.runCustomError.textContent = check.error;
      els.runCustomError.classList.remove("hidden");
      return;
    }
    els.runCustomError.classList.add("hidden");
    els.runPresetBtns.forEach((b) => b.classList.remove("active"));
    runTimer.setIntervals(check.runMin, check.walkMin);
    renderTimers();
  });

  els.btnRunToggle.addEventListener("click", async () => {
    await audio.ensureContext();
    if (runTimer.running) {
      runTimer.pause();
    } else {
      runTimer.start();
    }
    renderTimers();
  });

  els.btnRunReset.addEventListener("click", () => {
    runTimer.reset();
    renderTimers();
  });

  els.btnTestCueRun.addEventListener("click", () => audio.playCue("run"));

  // Confirmation modal
  els.btnConfirmYes.addEventListener("click", () => {
    els.confirmModal.classList.add("hidden");
    if (state.pendingSwitchActivity) {
      const target = state.pendingSwitchActivity;
      state.pendingSwitchActivity = null;
      applyActivitySwitch(target);
    }
  });

  els.btnConfirmCancel.addEventListener("click", () => {
    state.pendingSwitchActivity = null;
    els.confirmModal.classList.add("hidden");
  });

  // Audio seek slider & progress updater
  els.seekSlider.addEventListener("pointerdown", () => {
    state.seeking = true;
  });

  els.seekSlider.addEventListener("input", () => {
    state.seeking = true;
    const dur = els.audioEl.duration;
    if (Number.isFinite(dur) && dur > 0) {
      const targetSec = (Number(els.seekSlider.value) / 1000) * dur;
      els.timeCurrent.textContent = formatClock(targetSec);
    }
  });

  const commitSeek = () => {
    const dur = els.audioEl.duration;
    if (Number.isFinite(dur) && dur > 0) {
      const targetSec = (Number(els.seekSlider.value) / 1000) * dur;
      audio.seekTo(targetSec);
    }
    state.seeking = false;
  };

  els.seekSlider.addEventListener("change", commitSeek);
  els.seekSlider.addEventListener("pointerup", () => {
    if (state.seeking) commitSeek();
  });

  els.audioEl.addEventListener("loadedmetadata", () => {
    const dur = els.audioEl.duration;
    if (Number.isFinite(dur) && dur > 0) {
      els.seekSlider.disabled = false;
      els.timeTotal.textContent = formatClock(dur);
    }
  });

  els.audioEl.addEventListener("timeupdate", () => {
    const cur = els.audioEl.currentTime || 0;
    const dur = els.audioEl.duration;
    if (!state.seeking) {
      els.timeCurrent.textContent = formatClock(cur);
      if (Number.isFinite(dur) && dur > 0) {
        els.seekSlider.disabled = false;
        els.timeTotal.textContent = formatClock(dur);
        els.seekSlider.value = String(Math.round(Math.min(1, cur / dur) * 1000));
      }
    }
  });

  // Periodic timer tick (Date.now() drift-corrected)
  setInterval(renderTimers, 250);

  // Initial load
  loadActivities();
  renderTimers();
})();
