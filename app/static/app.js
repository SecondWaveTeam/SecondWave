/**
 * Second Wave P1 single-screen UI controller (Vanilla JS).
 * Variant A «Тихая студия» (Light & Dark themes).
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
  const analytics = window.SecondWaveAnalytics || null;
  const VALID_ACTIVITIES = ["focus", "gym", "run"];

  function trackGoal(goalName, params) {
    if (analytics && typeof analytics.trackGoal === "function") {
      analytics.trackGoal(goalName, params);
    }
  }

  function getInitialActivityFromQuery() {
    try {
      const params = new URLSearchParams(window.location.search);
      const requested = (params.get("activity") || "").trim().toLowerCase();
      return VALID_ACTIVITIES.includes(requested) ? requested : "focus";
    } catch (_err) {
      return "focus";
    }
  }

  const ACTIVITY_LABELS = { focus: "Фокус", gym: "Зал", run: "Бег" };
  const ACTIVITY_META = {
    focus: {
      heading: "Глубокий фокус",
      subtitle: "Инструментальный поток без слов, таймер циклов и опциональный коричневый шум.",
    },
    gym: {
      heading: "Силовая тренировка",
      subtitle: "Энергичная музыка без рекламы и быстрый таймер отдыха между подходами.",
    },
    run: {
      heading: "Ритм для пробежки",
      subtitle: "Треки с подбором темпа по BPM и чередование интервалов бега и шага.",
    },
  };
  const FOCUS_PRESET_PAIRS = ["25-5", "50-10"];
  const RUN_PRESET_PAIRS = ["1-1", "3-1", "5-1"];
  const REFILL_THRESHOLD = 3;
  const MAX_CONSECUTIVE_TRACK_FAILURES = 3;
  const DEFAULT_NOISE_LEVEL = 35;

  const state = {
    activitiesById: {},
    activity: "focus",
    bpmPreset: "medium",
    activeBpmPreset: null,
    queueBpmPreset: null,
    bpmRequestVersion: 0,
    activeRefillVersion: -1,
    theme: "light",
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
    isPlaying: false,
    playbackStartedSent: false,
    lastNoiseLevel: DEFAULT_NOISE_LEVEL,
    cueTimers: {},
    focusCustomOpen: false,
    runCustomOpen: false,
    focusWorkMin: 25,
    focusBreakMin: 5,
    runWorkMin: 3,
    runWalkMin: 1,
  };

  // DOM elements
  const els = {
    root: document.documentElement,
    metaThemeColor: document.getElementById("meta-theme-color"),
    btnThemeToggle: document.getElementById("btn-theme-toggle"),
    activityHeading: document.getElementById("activity-heading"),
    activitySubtitle: document.getElementById("activity-subtitle"),

    tabs: Array.from(document.querySelectorAll(".tab-btn")),
    stageMeta: document.getElementById("stage-meta"),
    queueCountMobile: document.getElementById("queue-count-mobile"),
    playedCountMobile: document.getElementById("played-count-mobile"),
    queueCountDesktop: document.getElementById("queue-count-desktop"),
    playedCountDesktop: document.getElementById("played-count-desktop"),
    runBpmPanel: document.getElementById("run-bpm-panel"),
    bpmBtns: Array.from(document.querySelectorAll("#bpm-presets .bpm-btn")),
    bpmPendingHint: document.getElementById("bpm-pending-hint"),

    btnStartSession: document.getElementById("btn-start-session"),
    btnStartLabel: document.getElementById("btn-start-label"),
    btnStartIconPlay: document.querySelector("#btn-start-session .icon-play"),
    btnStartIconLoader: document.querySelector("#btn-start-session .icon-loader"),
    btnEndSession: document.getElementById("btn-end-session"),

    errorBanner: document.getElementById("error-banner"),
    errorTitle: document.getElementById("error-title"),
    errorMessage: document.getElementById("error-message"),
    errorActions: document.getElementById("error-actions"),
    pauseWarning: document.getElementById("pause-warning"),

    audioOrb: document.getElementById("audio-orb"),
    trackTitle: document.getElementById("track-title"),
    trackArtist: document.getElementById("track-artist"),
    trackAttribution: document.getElementById("track-attribution"),
    trackLicense: document.getElementById("track-license"),
    trackLink: document.getElementById("track-link"),
    seekSlider: document.getElementById("seek-slider"),
    timeCurrent: document.getElementById("time-current"),
    timeTotal: document.getElementById("time-total"),
    btnPlayPause: document.getElementById("btn-play-pause"),
    btnPlayPauseLabel: document.getElementById("btn-play-pause-label"),
    btnPauseIcon: document.querySelector("#btn-play-pause .icon-pause"),
    btnResumeIcon: document.querySelector("#btn-play-pause .icon-resume"),
    btnNextTrack: document.getElementById("btn-next-track"),
    musicVolume: document.getElementById("music-volume"),
    musicVolumeVal: document.getElementById("music-volume-val"),

    brownNoiseRow: document.getElementById("brown-noise-row"),
    btnNoiseSwitch: document.getElementById("btn-noise-switch"),
    noiseVolume: document.getElementById("noise-volume"),
    noiseVolumeVal: document.getElementById("noise-volume-val"),

    timerPanels: {
      focus: document.getElementById("timer-panel-focus"),
      gym: document.getElementById("timer-panel-gym"),
      run: document.getElementById("timer-panel-run"),
    },
    focusDisplay: document.getElementById("focus-display"),
    focusPhasePill: document.getElementById("focus-phase-pill"),
    focusPresets: document.getElementById("focus-presets"),
    focusPresetBtns: Array.from(document.querySelectorAll("#focus-presets .pill-btn[data-work]")),
    btnFocusCustomOpen: document.getElementById("btn-focus-custom-open"),
    focusCustomToggleLabel: document.getElementById("focus-custom-toggle-label"),
    focusCustomForm: document.getElementById("focus-custom-form"),
    focusCustomWork: document.getElementById("focus-custom-work"),
    focusCustomBreak: document.getElementById("focus-custom-break"),
    btnFocusApply: document.getElementById("btn-focus-apply"),
    btnFocusCustomCancel: document.getElementById("btn-focus-custom-cancel"),
    focusCustomError: document.getElementById("focus-custom-error"),
    btnFocusToggle: document.getElementById("btn-focus-toggle"),
    focusToggleLabelMobile: document.getElementById("focus-toggle-label-mobile"),
    focusToggleLabelDesktop: document.getElementById("focus-toggle-label-desktop"),
    focusTogglePlayIcon: document.querySelector("#btn-focus-toggle .icon-play"),
    focusTogglePauseIcon: document.querySelector("#btn-focus-toggle .icon-pause"),
    btnFocusReset: document.getElementById("btn-focus-reset"),
    btnTestCueFocus: document.getElementById("btn-test-cue-focus"),

    gymDisplay: document.getElementById("gym-display"),
    gymStatusPill: document.getElementById("gym-status-pill"),
    gymPresetBtns: Array.from(document.querySelectorAll("#gym-presets .pill-btn")),
    btnGymReset: document.getElementById("btn-gym-reset"),
    btnTestCueGym: document.getElementById("btn-test-cue-gym"),

    runDisplay: document.getElementById("run-display"),
    runPhaseLabel: document.getElementById("run-phase-label"),
    runElapsedTime: document.getElementById("run-elapsed-time"),
    runPresets: document.getElementById("run-presets"),
    runPresetBtns: Array.from(document.querySelectorAll("#run-presets .pill-btn[data-run]")),
    btnRunCustomOpen: document.getElementById("btn-run-custom-open"),
    runCustomToggleLabel: document.getElementById("run-custom-toggle-label"),
    runCustomForm: document.getElementById("run-custom-form"),
    runCustomRun: document.getElementById("run-custom-run"),
    runCustomWalk: document.getElementById("run-custom-walk"),
    btnRunApply: document.getElementById("btn-run-apply"),
    btnRunCustomCancel: document.getElementById("btn-run-custom-cancel"),
    runCustomError: document.getElementById("run-custom-error"),
    btnRunToggle: document.getElementById("btn-run-toggle"),
    runToggleLabelMobile: document.getElementById("run-toggle-label-mobile"),
    runToggleLabelDesktop: document.getElementById("run-toggle-label-desktop"),
    runTogglePlayIcon: document.querySelector("#btn-run-toggle .icon-play"),
    runTogglePauseIcon: document.querySelector("#btn-run-toggle .icon-pause"),
    btnRunReset: document.getElementById("btn-run-reset"),
    btnTestCueRun: document.getElementById("btn-test-cue-run"),

    confirmModal: document.getElementById("confirm-modal"),
    btnConfirmYes: document.getElementById("btn-confirm-yes"),
    btnConfirmCancel: document.getElementById("btn-confirm-cancel"),
    audioEl: document.getElementById("audio-el"),
  };

  function syncRangeProgress(inputEl) {
    if (!inputEl) return;
    const min = Number(inputEl.min || 0);
    const max = Number(inputEl.max || 100);
    const val = Number(inputEl.value || 0);
    const pct = max > min ? Math.max(0, Math.min(100, ((val - min) / (max - min)) * 100)) : 0;
    inputEl.style.setProperty("--pct", `${pct}%`);
  }

  function updateOrbState() {
    if (!els.audioOrb) return;
    els.audioOrb.dataset.idle = state.sessionActive ? "false" : "true";
    els.audioOrb.dataset.playing = state.sessionActive && state.isPlaying ? "true" : "false";
  }

  function setPlayPauseVisual(isPlaying) {
    state.isPlaying = isPlaying;
    els.btnPlayPauseLabel.textContent = isPlaying ? "Пауза" : "Продолжить";
    els.btnPauseIcon.classList.toggle("hidden", !isPlaying);
    els.btnResumeIcon.classList.toggle("hidden", isPlaying);
    updateOrbState();
  }

  function setLoadingVisual(loading) {
    state.loading = loading;
    els.btnStartSession.disabled = loading;
    els.btnStartLabel.textContent = loading ? "Загружаем треки..." : "Запустить поток";
    els.btnStartIconPlay.classList.toggle("hidden", loading);
    els.btnStartIconLoader.classList.toggle("hidden", !loading);
  }

  function syncInternalThemeLinks(theme) {
    for (const anchor of document.querySelectorAll('a[href="/"], a[href^="/?"], a[href="/privacy"], a[href^="/privacy?"]')) {
      const rawHref = anchor.getAttribute("href");
      if (!rawHref) continue;
      let parsed;
      try {
        parsed = new URL(rawHref, window.location.origin);
      } catch (_err) {
        continue;
      }
      if (parsed.origin !== window.location.origin) continue;
      if (parsed.pathname !== "/" && parsed.pathname !== "/privacy") continue;
      if (theme === "dark") {
        parsed.searchParams.set("theme", "dark");
      } else {
        parsed.searchParams.delete("theme");
      }
      const nextHref = `${parsed.pathname}${parsed.search}${parsed.hash}`;
      if (rawHref !== nextHref) {
        anchor.setAttribute("href", nextHref);
      }
    }
  }

  function applyTheme(nextTheme) {
    state.theme = nextTheme;
    els.root.setAttribute("data-theme-switching", "");
    els.root.setAttribute("data-theme", nextTheme);
    syncInternalThemeLinks(nextTheme);
    if (els.metaThemeColor) {
      els.metaThemeColor.setAttribute("content", nextTheme === "dark" ? "#11100f" : "#fdfcfc");
    }
    els.btnThemeToggle.setAttribute(
      "aria-label",
      nextTheme === "light" ? "Включить тёмную тему" : "Включить светлую тему"
    );
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        els.root.removeAttribute("data-theme-switching");
      });
    });
  }

  function triggerCueFeedback(btn) {
    if (!btn) return;
    const id = btn.id;
    const bellIcon = btn.querySelector(".icon-bell");
    const checkIcon = btn.querySelector(".icon-check");
    const mob = btn.querySelector(".cue-label-mobile");
    const desk = btn.querySelector(".cue-label-desktop");

    if (state.cueTimers[id]) {
      window.clearTimeout(state.cueTimers[id]);
    }
    btn.classList.add("checked");
    if (bellIcon) bellIcon.classList.add("hidden");
    if (checkIcon) checkIcon.classList.remove("hidden");
    if (mob) mob.textContent = "Проверен";
    if (desk) desk.textContent = "Сигнал проверен";

    state.cueTimers[id] = window.setTimeout(() => {
      btn.classList.remove("checked");
      if (bellIcon) bellIcon.classList.remove("hidden");
      if (checkIcon) checkIcon.classList.add("hidden");
      if (mob) mob.textContent = "Сигнал";
      if (desk) desk.textContent = "Тест сигнала";
      delete state.cueTimers[id];
    }, 1600);
  }

  function syncNoiseUI(pct) {
    const enabled = pct > 0;
    els.noiseVolume.value = String(pct);
    els.noiseVolumeVal.textContent = enabled ? `${pct}%` : "Выкл";
    els.noiseVolumeVal.classList.toggle("font-mono-num", enabled);
    els.btnNoiseSwitch.setAttribute("aria-checked", String(enabled));
    if (enabled) {
      state.lastNoiseLevel = pct;
    }
    syncRangeProgress(els.noiseVolume);
  }

  function syncFocusCustomChip() {
    const key = `${state.focusWorkMin}-${state.focusBreakMin}`;
    const isCustom = !FOCUS_PRESET_PAIRS.includes(key);
    els.btnFocusCustomOpen.classList.toggle("active", isCustom);
    els.btnFocusCustomOpen.setAttribute("aria-pressed", String(isCustom));
    els.focusCustomToggleLabel.textContent = isCustom
      ? `Свой ${state.focusWorkMin}/${state.focusBreakMin}`
      : "Свой цикл";
  }

  function setFocusCustomOpen(open) {
    state.focusCustomOpen = open;
    els.focusPresets.classList.toggle("hidden", open);
    els.focusCustomForm.classList.toggle("hidden", !open);
    els.btnFocusCustomOpen.setAttribute("aria-expanded", String(open));
    if (open) {
      els.focusCustomWork.value = String(state.focusWorkMin);
      els.focusCustomBreak.value = String(state.focusBreakMin);
    } else {
      els.focusCustomError.classList.add("hidden");
    }
  }

  function syncRunCustomChip() {
    const key = `${state.runWorkMin}-${state.runWalkMin}`;
    const isCustom = !RUN_PRESET_PAIRS.includes(key);
    els.btnRunCustomOpen.classList.toggle("active", isCustom);
    els.btnRunCustomOpen.setAttribute("aria-pressed", String(isCustom));
    els.runCustomToggleLabel.textContent = "";
    if (isCustom) {
      els.runCustomToggleLabel.textContent = `Свой ${state.runWorkMin}/${state.runWalkMin}`;
    } else {
      const mob = document.createElement("span");
      mob.className = "label-mobile";
      mob.textContent = "Свой";
      const desk = document.createElement("span");
      desk.className = "label-desktop";
      desk.textContent = "Свой интервал";
      els.runCustomToggleLabel.appendChild(mob);
      els.runCustomToggleLabel.appendChild(desk);
    }
  }

  function setRunCustomOpen(open) {
    state.runCustomOpen = open;
    els.runPresets.classList.toggle("hidden", open);
    els.runCustomForm.classList.toggle("hidden", !open);
    els.btnRunCustomOpen.setAttribute("aria-expanded", String(open));
    if (open) {
      els.runCustomRun.value = String(state.runWorkMin);
      els.runCustomWalk.value = String(state.runWalkMin);
    } else {
      els.runCustomError.classList.add("hidden");
    }
  }

  const sessionTracker = analytics ? new analytics.ActiveSessionTracker("focus") : null;

  // Audio engine
  const audio = new AudioEngine({
    audioElement: els.audioEl,
    onEnded: () => playNextTrack(),
    onNextTrack: () => playNextTrack(),
    onActualPlaying: () => {
      if (state.sessionActive && !state.playbackStartedSent) {
        state.playbackStartedSent = true;
        trackGoal("playback_started", { activity: state.activity });
      }
    },
    onPlayError: (msg) => {
      showError({
        title: "Ошибка воспроизведения",
        message: msg,
        actions: ["retry"],
        code: "audio_stream_error",
      });
    },
    onPlayStateChange: (isPlaying) => {
      setPlayPauseVisual(isPlaying);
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
    els.gymPresetBtns.forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-pressed", "false");
    });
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
    els.errorActions.textContent = "";
  }

  function showError({ title, message, actions = [], code = "audio_stream_error" }) {
    const safeCode = analytics
      ? analytics.normalizeErrorCode(code, "audio_stream_error")
      : "audio_stream_error";
    trackGoal("playback_error", { activity: state.activity, error_code: safeCode });

    els.errorTitle.textContent = title || "Ошибка каталога";
    els.errorMessage.textContent = message || "Не удалось получить треки.";
    els.errorActions.textContent = "";

    const actionLabels = {
      retry: "Повторить",
      change_bpm: "Сменить BPM",
      new_session: "Начать новую сессию",
    };

    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-outline-pill btn-sm sw-press";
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
    setLoadingVisual(true);
    const reqVersion = state.bpmRequestVersion;
    const reqActivity = state.activity;
    const reqBpmPreset = state.bpmPreset;

    try {
      await audio.ensureContext();
      const tracks = await requestTracksBatch();
      if (state.activity !== reqActivity || state.bpmRequestVersion !== reqVersion) {
        return;
      }
      state.queue = tracks.filter((t) => !state.excludedTrackIds.has(t.id));
      state.queueBpmPreset = reqActivity === "run" ? reqBpmPreset : null;
      state.sessionActive = true;
      els.stageMeta.classList.remove("hidden");
      els.btnStartSession.classList.add("hidden");
      els.btnPlayPause.classList.remove("hidden");
      updateOrbState();
      await playNextTrack();
    } catch (err) {
      if (state.activity !== reqActivity || state.bpmRequestVersion !== reqVersion) {
        return;
      }
      showError({
        title: "Не удалось запустить поток",
        message: err.message,
        actions: err.actions || ["retry"],
        code: err.code || "catalog_unavailable",
      });
    } finally {
      setLoadingVisual(false);
    }
  }

  async function refillQueue() {
    if (!state.sessionActive) return;
    const reqVersion = state.bpmRequestVersion;
    if (state.refilling && state.activeRefillVersion === reqVersion) return;
    const reqActivity = state.activity;
    const reqBpmPreset = state.bpmPreset;
    state.refilling = true;
    state.activeRefillVersion = reqVersion;
    try {
      const tracks = await requestTracksBatch();
      if (
        !state.sessionActive ||
        state.activity !== reqActivity ||
        state.bpmRequestVersion !== reqVersion
      ) {
        return;
      }
      const existingIds = new Set(state.queue.map((t) => t.id));
      const fresh = tracks.filter(
        (t) => !state.excludedTrackIds.has(t.id) && !existingIds.has(t.id)
      );
      state.queue.push(...fresh);
      state.queueBpmPreset = reqActivity === "run" ? reqBpmPreset : null;
      renderQueueMeta();
    } catch (err) {
      if (
        !state.sessionActive ||
        state.activity !== reqActivity ||
        state.bpmRequestVersion !== reqVersion
      ) {
        return;
      }
      showError({
        title: "Очередь не пополнилась",
        message: err.message,
        actions: err.actions || ["retry"],
        code: err.code || "catalog_unavailable",
      });
    } finally {
      if (state.activeRefillVersion === reqVersion) {
        state.refilling = false;
        state.activeRefillVersion = -1;
      }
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
      if (state.activity === "run") {
        state.activeBpmPreset = state.queueBpmPreset || state.bpmPreset;
      } else {
        state.activeBpmPreset = null;
      }
      updateBpmPendingHint();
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
        setPlayPauseVisual(false);
        showError({
          title: isAutoplayBlocked
            ? "Браузер заблокировал автозапуск"
            : "Не удалось загрузить аудиопоток",
          message: isAutoplayBlocked
            ? "Нажмите «Продолжить» для запуска звука."
            : "Трек недоступен на стороне каталога. Нажмите «Следующий трек» или «Повторить».",
          actions: ["retry"],
          code: isAutoplayBlocked ? "autoplay_blocked" : "audio_stream_error",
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
    state.activeBpmPreset = null;
    state.queueBpmPreset = null;
    state.bpmRequestVersion += 1;
    state.activeRefillVersion = -1;
    state.refilling = false;
    state.queue = [];
    state.currentTrack = null;
    state.currentTrackCounted = false;
    state.excludedTrackIds.clear();
    state.playedCount = 0;
    state.switchingTrack = false;
    state.consecutiveTrackFailures = 0;
    state.playbackStartedSent = false;
    if (sessionTracker) {
      sessionTracker.reset(state.activity);
    }
    updateBpmPendingHint();

    syncNoiseUI(0);
    els.stageMeta.classList.add("hidden");
    els.btnStartSession.classList.remove("hidden");
    els.btnPlayPause.classList.add("hidden");
    els.btnPlayPause.disabled = true;
    els.btnNextTrack.disabled = true;
    setPlayPauseVisual(false);

    renderQueueMeta();
    els.trackTitle.textContent = "Нажмите «Запустить поток»";
    els.trackArtist.textContent =
      "Очередь собирается из открытого каталога и не влияет на основной стриминг.";
    els.trackAttribution.classList.add("hidden");
    state.seeking = false;
    els.seekSlider.value = "0";
    els.seekSlider.disabled = true;
    syncRangeProgress(els.seekSlider);
    els.timeCurrent.textContent = "00:00";
    els.timeTotal.textContent = "00:00";
    updateOrbState();
  }

  function renderTrack(track) {
    els.trackTitle.textContent = track.title;
    els.trackArtist.textContent = track.artist;
    if (els.trackLicense) {
      const providerLabel = track.provider ? String(track.provider).toUpperCase() : "";
      const bpmLabel = Number.isFinite(track.bpm) && track.bpm > 0 ? `${Math.round(track.bpm)} BPM` : "";
      const licenseLabel = track.license ? String(track.license) : "";
      els.trackLicense.textContent = [providerLabel, bpmLabel, licenseLabel].filter(Boolean).join(" · ");
    }
    els.trackLink.href = track.track_url;
    els.trackAttribution.classList.remove("hidden");
  }

  function renderQueueMeta() {
    const q = String(state.queue.length);
    const p = String(state.playedCount);
    els.queueCountMobile.textContent = q;
    els.playedCountMobile.textContent = p;
    els.queueCountDesktop.textContent = q;
    els.playedCountDesktop.textContent = p;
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
    if (sessionTracker) {
      sessionTracker.reset(nextActivity);
    }
    setFocusCustomOpen(false);
    setRunCustomOpen(false);

    const meta = ACTIVITY_META[nextActivity] || ACTIVITY_META.focus;
    els.activityHeading.textContent = meta.heading;
    els.activitySubtitle.textContent = meta.subtitle;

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

  function updateBpmPendingHint() {
    if (!els.bpmPendingHint) return;
    const isPending =
      state.sessionActive &&
      state.activity === "run" &&
      Boolean(state.currentTrack) &&
      Boolean(state.activeBpmPreset) &&
      state.activeBpmPreset !== state.bpmPreset;
    if (isPending) {
      els.bpmPendingHint.textContent = "Новый темп применится со следующего трека";
      els.bpmPendingHint.classList.remove("hidden");
    } else {
      els.bpmPendingHint.textContent = "";
      els.bpmPendingHint.classList.add("hidden");
    }
  }

  function setBpmPreset(preset) {
    if (preset === state.bpmPreset) return;
    state.bpmPreset = preset;
    state.bpmRequestVersion += 1;
    els.bpmBtns.forEach((btn) => {
      const active = btn.dataset.bpm === preset;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    if (state.sessionActive && state.activity === "run") {
      state.queue = [];
      state.queueBpmPreset = null;
      renderQueueMeta();
      updateBpmPendingHint();
      refillQueue();
    } else {
      updateBpmPendingHint();
    }
  }

  function tickSessionTracker() {
    if (!sessionTracker) return;
    const reached3m = sessionTracker.tick({
      nowMs: Date.now(),
      isPlaying: state.sessionActive && audio.isActuallyPlaying(),
      isTimerRunning: isAnyTimerRunning(),
    });
    if (reached3m) {
      trackGoal("active_session_3m", { activity: state.activity });
    }
  }

  // Timer rendering
  function renderTimers() {
    const f = focusTimer.tick();
    els.focusDisplay.textContent = f.formatted;
    const fPhaseLabel = f.phase === "work" ? "Работа" : "Перерыв";
    els.focusPhasePill.textContent = `${fPhaseLabel}, цикл ${f.completedWorkCycles + 1}`;
    els.focusToggleLabelMobile.textContent = f.running ? "Пауза" : "Старт";
    els.focusToggleLabelDesktop.textContent = f.running ? "Пауза таймера" : "Старт таймера";
    els.focusTogglePlayIcon.classList.toggle("hidden", f.running);
    els.focusTogglePauseIcon.classList.toggle("hidden", !f.running);

    const g = gymTimer.tick();
    els.gymDisplay.textContent = g.formatted;
    els.gymStatusPill.textContent = g.running ? "Отдых идёт" : "Готов";

    const r = runTimer.tick();
    els.runDisplay.textContent = r.formatted;
    els.runPhaseLabel.textContent = r.phase === "run" ? "Бег" : "Шаг";
    els.runElapsedTime.textContent = r.formattedElapsed;
    els.runToggleLabelMobile.textContent = r.running ? "Пауза" : "Старт";
    els.runToggleLabelDesktop.textContent = r.running ? "Пауза интервалов" : "Старт интервалов";
    els.runTogglePlayIcon.classList.toggle("hidden", r.running);
    els.runTogglePauseIcon.classList.toggle("hidden", !r.running);

    updateWakeLockAndPauseNotice();
    tickSessionTracker();
  }

  // Event bindings
  els.btnThemeToggle.addEventListener("click", () => {
    applyTheme(state.theme === "light" ? "dark" : "light");
  });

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
    syncRangeProgress(els.musicVolume);
    audio.setMusicVolume(pct / 100);
  });

  els.noiseVolume.addEventListener("input", async () => {
    const pct = Number(els.noiseVolume.value);
    syncNoiseUI(pct);
    await audio.setBrownNoiseVolume(pct / 100);
    updateWakeLockAndPauseNotice();
  });

  els.btnNoiseSwitch.addEventListener("click", async () => {
    const currentlyOn = Number(els.noiseVolume.value) > 0;
    const nextPct = currentlyOn ? 0 : state.lastNoiseLevel || DEFAULT_NOISE_LEVEL;
    syncNoiseUI(nextPct);
    await audio.setBrownNoiseVolume(nextPct / 100);
    updateWakeLockAndPauseNotice();
  });

  // Focus timer controls
  els.focusPresetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      els.focusPresetBtns.forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      state.focusWorkMin = Number(btn.dataset.work);
      state.focusBreakMin = Number(btn.dataset.break);
      els.focusCustomWork.value = btn.dataset.work;
      els.focusCustomBreak.value = btn.dataset.break;
      els.focusCustomError.classList.add("hidden");
      syncFocusCustomChip();
      focusTimer.setPreset(state.focusWorkMin, state.focusBreakMin);
      renderTimers();
    });
  });

  els.btnFocusCustomOpen.addEventListener("click", () => setFocusCustomOpen(true));
  els.btnFocusCustomCancel.addEventListener("click", () => setFocusCustomOpen(false));

  els.focusCustomForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const check = validateFocusIntervals(els.focusCustomWork.value, els.focusCustomBreak.value);
    if (!check.ok) {
      els.focusCustomError.textContent = check.error;
      els.focusCustomError.classList.remove("hidden");
      return;
    }
    els.focusCustomError.classList.add("hidden");
    state.focusWorkMin = check.workMin;
    state.focusBreakMin = check.breakMin;
    els.focusPresetBtns.forEach((b) => {
      const match =
        Number(b.dataset.work) === check.workMin &&
        Number(b.dataset.break) === check.breakMin;
      b.classList.toggle("active", match);
      b.setAttribute("aria-pressed", String(match));
    });
    syncFocusCustomChip();
    setFocusCustomOpen(false);
    focusTimer.setPreset(check.workMin, check.breakMin);
    renderTimers();
  });

  els.btnFocusToggle.addEventListener("click", async () => {
    await audio.ensureContext();
    if (focusTimer.running) {
      focusTimer.pause();
    } else {
      focusTimer.start();
      trackGoal("timer_started", { activity: "focus" });
    }
    renderTimers();
  });

  els.btnFocusReset.addEventListener("click", () => {
    focusTimer.reset();
    renderTimers();
  });

  els.btnTestCueFocus.addEventListener("click", async () => {
    try {
      await audio.playCue("focus");
      triggerCueFeedback(els.btnTestCueFocus);
    } catch (_err) {
      // Do not mark cue as verified if playback failed
    }
  });

  // Gym timer controls
  els.gymPresetBtns.forEach((btn) => {
    btn.addEventListener("click", async () => {
      await audio.ensureContext();
      els.gymPresetBtns.forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      gymTimer.start(Number(btn.dataset.sec));
      trackGoal("timer_started", { activity: "gym" });
      renderTimers();
    });
  });

  els.btnGymReset.addEventListener("click", () => {
    gymTimer.reset();
    els.gymPresetBtns.forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-pressed", "false");
    });
    renderTimers();
  });

  els.btnTestCueGym.addEventListener("click", async () => {
    try {
      await audio.playCue("gym");
      triggerCueFeedback(els.btnTestCueGym);
    } catch (_err) {
      // Do not mark cue as verified if playback failed
    }
  });

  // Run timer controls
  els.runPresetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      els.runPresetBtns.forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      state.runWorkMin = Number(btn.dataset.run);
      state.runWalkMin = Number(btn.dataset.walk);
      els.runCustomRun.value = btn.dataset.run;
      els.runCustomWalk.value = btn.dataset.walk;
      els.runCustomError.classList.add("hidden");
      syncRunCustomChip();
      runTimer.setIntervals(state.runWorkMin, state.runWalkMin);
      renderTimers();
    });
  });

  els.btnRunCustomOpen.addEventListener("click", () => setRunCustomOpen(true));
  els.btnRunCustomCancel.addEventListener("click", () => setRunCustomOpen(false));

  els.runCustomForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const check = validateRunIntervals(els.runCustomRun.value, els.runCustomWalk.value);
    if (!check.ok) {
      els.runCustomError.textContent = check.error;
      els.runCustomError.classList.remove("hidden");
      return;
    }
    els.runCustomError.classList.add("hidden");
    state.runWorkMin = check.runMin;
    state.runWalkMin = check.walkMin;
    els.runPresetBtns.forEach((b) => {
      const match =
        Number(b.dataset.run) === check.runMin &&
        Number(b.dataset.walk) === check.walkMin;
      b.classList.toggle("active", match);
      b.setAttribute("aria-pressed", String(match));
    });
    syncRunCustomChip();
    setRunCustomOpen(false);
    runTimer.setIntervals(check.runMin, check.walkMin);
    renderTimers();
  });

  els.btnRunToggle.addEventListener("click", async () => {
    await audio.ensureContext();
    if (runTimer.running) {
      runTimer.pause();
    } else {
      runTimer.start();
      trackGoal("timer_started", { activity: "run" });
    }
    renderTimers();
  });

  els.btnRunReset.addEventListener("click", () => {
    runTimer.reset();
    renderTimers();
  });

  els.btnTestCueRun.addEventListener("click", async () => {
    try {
      await audio.playCue("run");
      triggerCueFeedback(els.btnTestCueRun);
    } catch (_err) {
      // Do not mark cue as verified if playback failed
    }
  });

  // Confirmation modal
  function closeConfirmModal() {
    state.pendingSwitchActivity = null;
    els.confirmModal.classList.add("hidden");
  }

  els.btnConfirmYes.addEventListener("click", () => {
    els.confirmModal.classList.add("hidden");
    if (state.pendingSwitchActivity) {
      const target = state.pendingSwitchActivity;
      state.pendingSwitchActivity = null;
      applyActivitySwitch(target);
    }
  });

  els.btnConfirmCancel.addEventListener("click", closeConfirmModal);

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !els.confirmModal.classList.contains("hidden")) {
      closeConfirmModal();
    }
  });

  // Audio seek slider & progress updater
  els.seekSlider.addEventListener("pointerdown", () => {
    state.seeking = true;
  });

  els.seekSlider.addEventListener("input", () => {
    state.seeking = true;
    syncRangeProgress(els.seekSlider);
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
        syncRangeProgress(els.seekSlider);
      }
    }
  });

  // Periodic timer tick (Date.now() drift-corrected)
  setInterval(renderTimers, 250);

  // Initial load & range progress sync
  syncRangeProgress(els.seekSlider);
  syncRangeProgress(els.musicVolume);
  syncRangeProgress(els.noiseVolume);
  syncFocusCustomChip();
  syncRunCustomChip();
  const initialTheme = new URLSearchParams(window.location.search).get("theme") === "dark" ? "dark" : "light";
  if (initialTheme === "dark") {
    applyTheme("dark");
  } else {
    syncInternalThemeLinks("light");
  }
  const initialActivity = getInitialActivityFromQuery();
  if (initialActivity !== "focus") {
    applyActivitySwitch(initialActivity);
  }
  updateOrbState();
  loadActivities();
  renderTimers();
})();
