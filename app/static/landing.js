/**
 * Second Wave landing & privacy interactions (Vanilla JS).
 * In-memory theme toggle, accessible 3-mode ARIA tablist, and interactive mode previews
 * (Web Audio API brown noise & cues, no persistent browser storage, no API calls).
 */
(() => {
  "use strict";

  const root = document.documentElement;
  const metaThemeColor = document.getElementById("meta-theme-color");
  const btnThemeToggle = document.getElementById("btn-theme-toggle");

  let currentTheme = root.getAttribute("data-theme") === "dark" ? "dark" : "light";

  const syncThemedScreenshots = (theme) => {
    const attr = theme === "dark" ? "data-dark" : "data-light";
    for (const source of document.querySelectorAll("source[data-light][data-dark]")) {
      const nextSrcset = source.getAttribute(attr);
      if (nextSrcset && source.getAttribute("srcset") !== nextSrcset) {
        source.setAttribute("srcset", nextSrcset);
      }
    }
    for (const img of document.querySelectorAll("img[data-light][data-dark]")) {
      const nextSrc = img.getAttribute(attr);
      if (nextSrc && img.getAttribute("src") !== nextSrc) {
        img.setAttribute("src", nextSrc);
      }
    }
  };

  const syncInternalThemeLinks = (theme) => {
    for (const anchor of document.querySelectorAll("a[href]")) {
      const rawHref = anchor.getAttribute("href");
      if (!rawHref || rawHref.startsWith("#")) continue;
      if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(rawHref) || rawHref.startsWith("//")) continue;
      let parsed;
      try {
        parsed = new URL(rawHref, window.location.origin);
      } catch (_err) {
        continue;
      }
      if (parsed.origin !== window.location.origin) continue;
      if (parsed.pathname !== "/" && parsed.pathname !== "/app" && parsed.pathname !== "/privacy") {
        continue;
      }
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
  };

  const applyTheme = (nextTheme) => {
    currentTheme = nextTheme;
    root.setAttribute("data-theme-switching", "");
    root.setAttribute("data-theme", nextTheme);
    syncThemedScreenshots(nextTheme);
    syncInternalThemeLinks(nextTheme);
    if (metaThemeColor) {
      metaThemeColor.setAttribute("content", nextTheme === "dark" ? "#11100f" : "#fdfcfc");
    }
    if (btnThemeToggle) {
      btnThemeToggle.setAttribute(
        "aria-label",
        nextTheme === "light" ? "Включить тёмную тему" : "Включить светлую тему"
      );
    }
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        root.removeAttribute("data-theme-switching");
      });
    });
  };

  const queryTheme = new URLSearchParams(window.location.search).get("theme");
  if (queryTheme === "dark") {
    applyTheme("dark");
  } else {
    syncThemedScreenshots(currentTheme);
    syncInternalThemeLinks(currentTheme);
  }

  if (btnThemeToggle) {
    btnThemeToggle.addEventListener("click", () => {
      applyTheme(currentTheme === "light" ? "dark" : "light");
    });
  }

  const tablist = document.getElementById("mode-tablist");
  if (!tablist) return;

  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[data-mode-panel]'));

  const formatClock = (totalSeconds) => {
    const clamped = Math.max(0, Math.ceil(totalSeconds));
    const hours = Math.floor(clamped / 3600);
    const minutes = Math.floor((clamped % 3600) / 60);
    const seconds = clamped % 60;
    const pad = (value) => String(value).padStart(2, "0");
    return hours > 0 ? `${pad(hours)}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
  };

  const clampInt = (rawValue, min, max, fallback) => {
    const parsed = Number.parseInt(String(rawValue), 10);
    if (!Number.isFinite(parsed)) return fallback;
    return Math.min(max, Math.max(min, parsed));
  };

  const setStatus = (el, text) => {
    if (!el) return;
    if (!text) {
      el.textContent = "";
      el.classList.add("hidden");
      return;
    }
    el.textContent = text;
    el.classList.remove("hidden");
  };

  const AUDIO_UNAVAILABLE_MSG = "Аудиосигнал недоступен в этом браузере.";

  // Shared in-memory Web Audio API synth (no ducking, created only inside user gestures)
  const previewAudio = {
    ctx: null,
    masterGain: null,
    noiseGain: null,
    noiseSource: null,
    noiseActive: false,
    noiseLevel: 0.4,

    async ensureContext() {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!this.ctx) {
        try {
          this.ctx = new AudioCtx();
          this.masterGain = this.ctx.createGain();
          this.masterGain.gain.value = 1.0;
          this.masterGain.connect(this.ctx.destination);

          this.noiseGain = this.ctx.createGain();
          this.noiseGain.gain.value = 0;
          this.noiseGain.connect(this.masterGain);
        } catch (_err) {
          this.ctx = null;
          return null;
        }
      }
      if (this.ctx.state === "suspended") {
        try {
          await this.ctx.resume();
        } catch (_err) {
          return null;
        }
      }
      return this.ctx;
    },

    scheduleTone(ctx, { freq, start, dur, gain, wave }) {
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = wave;
      osc.frequency.setValueAtTime(freq, start);
      env.gain.setValueAtTime(0.0001, start);
      env.gain.exponentialRampToValueAtTime(gain, start + 0.02);
      env.gain.exponentialRampToValueAtTime(0.0001, start + dur);
      osc.connect(env);
      env.connect(this.masterGain);
      osc.start(start);
      osc.stop(start + dur + 0.02);
    },

    async playCue(style) {
      const ctx = await this.ensureContext();
      if (!ctx) return false;
      const now = ctx.currentTime;

      if (style === "focus") {
        this.scheduleTone(ctx, { freq: 523.25, start: now + 0.04, dur: 0.34, gain: 0.42, wave: "sine" });
        this.scheduleTone(ctx, { freq: 659.25, start: now + 0.26, dur: 0.34, gain: 0.40, wave: "sine" });
        this.scheduleTone(ctx, { freq: 783.99, start: now + 0.48, dur: 0.38, gain: 0.42, wave: "sine" });
        this.scheduleTone(ctx, { freq: 1046.5, start: now + 0.74, dur: 0.62, gain: 0.48, wave: "sine" });
      } else if (style === "gym") {
        this.scheduleTone(ctx, { freq: 880, start: now + 0.02, dur: 0.14, gain: 0.54, wave: "triangle" });
        this.scheduleTone(ctx, { freq: 880, start: now + 0.20, dur: 0.14, gain: 0.54, wave: "triangle" });
        this.scheduleTone(ctx, { freq: 1174.66, start: now + 0.38, dur: 0.22, gain: 0.60, wave: "triangle" });
      } else {
        this.scheduleTone(ctx, { freq: 783.99, start: now + 0.02, dur: 0.16, gain: 0.52, wave: "triangle" });
        this.scheduleTone(ctx, { freq: 1046.5, start: now + 0.22, dur: 0.18, gain: 0.56, wave: "triangle" });
        this.scheduleTone(ctx, { freq: 1318.51, start: now + 0.44, dur: 0.28, gain: 0.60, wave: "triangle" });
      }
      return true;
    },

    _startBrownNoiseNode(ctx) {
      const durationSec = 4;
      const bufferSize = ctx.sampleRate * durationSec;
      const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
      const data = buffer.getChannelData(0);

      let lastOut = 0.0;
      for (let i = 0; i < bufferSize; i += 1) {
        const white = Math.random() * 2 - 1;
        data[i] = (lastOut + 0.02 * white) / 1.02;
        lastOut = data[i];
        data[i] *= 3.2;
      }

      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.loop = true;

      const lowpass = ctx.createBiquadFilter();
      lowpass.type = "lowpass";
      lowpass.frequency.value = 380;

      source.connect(lowpass);
      lowpass.connect(this.noiseGain);
      source.start();
      this.noiseSource = source;
    },

    async setBrownNoise(active, level01) {
      this.noiseLevel = Math.max(0, Math.min(1, Number(level01) || 0));
      if (!active || this.noiseLevel <= 0.001) {
        this.stopBrownNoise();
        return true;
      }
      const ctx = await this.ensureContext();
      if (!ctx) {
        this.noiseActive = false;
        return false;
      }
      if (!this.noiseSource) {
        this._startBrownNoiseNode(ctx);
      }
      this.noiseActive = true;
      this.noiseGain.gain.setTargetAtTime(this.noiseLevel * 0.35, ctx.currentTime, 0.04);
      return true;
    },

    stopBrownNoise() {
      this.noiseActive = false;
      if (this.noiseGain && this.ctx) {
        this.noiseGain.gain.setTargetAtTime(0, this.ctx.currentTime, 0.03);
      }
      if (this.noiseSource) {
        try {
          this.noiseSource.stop();
          this.noiseSource.disconnect();
        } catch (_err) {
          // ignore if already stopped
        }
        this.noiseSource = null;
      }
    },
  };

  // --- Focus mini-card ---
  const focusClockEl = document.getElementById("preview-focus-clock");
  const focusPhaseEl = document.getElementById("preview-focus-phase");
  const focusToggleBtn = document.getElementById("preview-focus-toggle");
  const focusResetBtn = document.getElementById("preview-focus-reset");
  const focusCueBtn = document.getElementById("preview-focus-cue");
  const focusCustomRow = document.getElementById("preview-focus-custom");
  const focusWorkInput = document.getElementById("preview-focus-work-input");
  const focusBreakInput = document.getElementById("preview-focus-break-input");
  const focusApplyBtn = document.getElementById("preview-focus-apply");
  const focusStatusEl = document.getElementById("preview-focus-status");
  const focusPresetBtns = Array.from(document.querySelectorAll("[data-focus-preset]"));

  const noiseToggleBtn = document.getElementById("preview-noise-toggle");
  const noiseStateEl = document.getElementById("preview-noise-state");
  const noiseSlider = document.getElementById("preview-noise-volume");
  const noiseValEl = document.getElementById("preview-noise-val");

  const focusState = {
    workMin: 25,
    breakMin: 5,
    phase: "work",
    remainingSec: 25 * 60,
    running: false,
    deadlineMs: null,
    timerId: null,
  };

  const renderNoiseUi = (active, percent) => {
    const pct = Math.max(0, Math.min(100, Math.round(percent)));
    if (noiseToggleBtn) {
      noiseToggleBtn.setAttribute("aria-pressed", String(active));
    }
    if (noiseStateEl) {
      noiseStateEl.textContent = active ? "Вкл" : "Выкл";
    }
    if (noiseSlider) {
      noiseSlider.value = String(pct);
      noiseSlider.style.setProperty("--pct", `${pct}%`);
    }
    if (noiseValEl) {
      noiseValEl.textContent = `${pct}%`;
    }
  };

  const renderFocus = () => {
    if (focusPhaseEl) {
      focusPhaseEl.textContent = focusState.phase === "work" ? "Работа" : "Перерыв";
    }
    if (focusClockEl) {
      focusClockEl.textContent = formatClock(focusState.remainingSec);
    }
    if (focusToggleBtn) {
      focusToggleBtn.textContent = focusState.running ? "Пауза" : "Старт";
    }
  };

  const stopFocusTimer = () => {
    if (focusState.timerId !== null) {
      window.clearInterval(focusState.timerId);
      focusState.timerId = null;
    }
    if (focusState.running && focusState.deadlineMs !== null) {
      focusState.remainingSec = Math.max(0, (focusState.deadlineMs - Date.now()) / 1000);
    }
    focusState.running = false;
    focusState.deadlineMs = null;
    renderFocus();
  };

  const tickFocus = () => {
    if (!focusState.running || focusState.deadlineMs === null) return;
    const left = (focusState.deadlineMs - Date.now()) / 1000;
    if (left <= 0) {
      const overshoot = Math.abs(left);
      focusState.phase = focusState.phase === "work" ? "break" : "work";
      const nextDuration = (focusState.phase === "work" ? focusState.workMin : focusState.breakMin) * 60;
      focusState.remainingSec = Math.max(1, nextDuration - overshoot);
      focusState.deadlineMs = Date.now() + focusState.remainingSec * 1000;
      setStatus(focusStatusEl, focusState.phase === "work" ? "Перерыв окончен — снова работа." : "Время перерыва.");
      previewAudio.playCue("focus");
    } else {
      focusState.remainingSec = left;
    }
    renderFocus();
  };

  const startFocusTimer = () => {
    if (focusState.running) return;
    if (focusState.remainingSec <= 0) {
      focusState.remainingSec = (focusState.phase === "work" ? focusState.workMin : focusState.breakMin) * 60;
    }
    focusState.running = true;
    focusState.deadlineMs = Date.now() + focusState.remainingSec * 1000;
    focusState.timerId = window.setInterval(tickFocus, 200);
    setStatus(focusStatusEl, "");
    renderFocus();
  };

  const resetFocusTimer = () => {
    stopFocusTimer();
    focusState.phase = "work";
    focusState.remainingSec = focusState.workMin * 60;
    setStatus(focusStatusEl, "");
    renderFocus();
  };

  const selectFocusPresetBtn = (activePreset) => {
    for (const btn of focusPresetBtns) {
      const isSelected = btn.getAttribute("data-focus-preset") === activePreset;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    }
    if (focusCustomRow) {
      focusCustomRow.classList.toggle("hidden", activePreset !== "custom");
    }
  };

  const applyCustomFocus = () => {
    const work = clampInt(focusWorkInput ? focusWorkInput.value : 25, 1, 120, 25);
    const brk = clampInt(focusBreakInput ? focusBreakInput.value : 5, 1, 60, 5);
    if (focusWorkInput) focusWorkInput.value = String(work);
    if (focusBreakInput) focusBreakInput.value = String(brk);
    focusState.workMin = work;
    focusState.breakMin = brk;
    resetFocusTimer();
  };

  for (const btn of focusPresetBtns) {
    btn.addEventListener("click", () => {
      const preset = btn.getAttribute("data-focus-preset");
      selectFocusPresetBtn(preset);
      if (preset === "custom") {
        applyCustomFocus();
        if (focusWorkInput) focusWorkInput.focus();
        return;
      }
      focusState.workMin = clampInt(btn.getAttribute("data-work"), 1, 120, 25);
      focusState.breakMin = clampInt(btn.getAttribute("data-break"), 1, 60, 5);
      if (focusWorkInput) focusWorkInput.value = String(focusState.workMin);
      if (focusBreakInput) focusBreakInput.value = String(focusState.breakMin);
      resetFocusTimer();
    });
  }

  if (focusApplyBtn) {
    focusApplyBtn.addEventListener("click", applyCustomFocus);
  }
  if (focusWorkInput) {
    focusWorkInput.addEventListener("change", applyCustomFocus);
  }
  if (focusBreakInput) {
    focusBreakInput.addEventListener("change", applyCustomFocus);
  }
  if (focusToggleBtn) {
    focusToggleBtn.addEventListener("click", () => {
      if (focusState.running) {
        stopFocusTimer();
      } else {
        startFocusTimer();
      }
    });
  }
  if (focusResetBtn) {
    focusResetBtn.addEventListener("click", resetFocusTimer);
  }
  if (focusCueBtn) {
    focusCueBtn.addEventListener("click", async () => {
      const ok = await previewAudio.playCue("focus");
      setStatus(focusStatusEl, ok ? "" : AUDIO_UNAVAILABLE_MSG);
    });
  }

  if (noiseSlider) {
    renderNoiseUi(false, Number(noiseSlider.value) || 40);
    noiseSlider.addEventListener("input", async () => {
      const pct = clampInt(noiseSlider.value, 0, 100, 0);
      if (pct === 0) {
        await previewAudio.setBrownNoise(false, 0);
        renderNoiseUi(false, 0);
        setStatus(focusStatusEl, "");
        return;
      }
      const ok = await previewAudio.setBrownNoise(true, pct / 100);
      if (!ok) {
        renderNoiseUi(false, pct);
        setStatus(focusStatusEl, AUDIO_UNAVAILABLE_MSG);
        return;
      }
      renderNoiseUi(true, pct);
      setStatus(focusStatusEl, "");
    });
  }

  if (noiseToggleBtn) {
    noiseToggleBtn.addEventListener("click", async () => {
      if (previewAudio.noiseActive) {
        previewAudio.stopBrownNoise();
        const currentPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
        renderNoiseUi(false, currentPct);
        setStatus(focusStatusEl, "");
        return;
      }
      let nextPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
      if (nextPct === 0) nextPct = 40;
      const ok = await previewAudio.setBrownNoise(true, nextPct / 100);
      if (!ok) {
        renderNoiseUi(false, nextPct);
        setStatus(focusStatusEl, AUDIO_UNAVAILABLE_MSG);
        return;
      }
      renderNoiseUi(true, nextPct);
      setStatus(focusStatusEl, "");
    });
  }

  // --- Gym mini-card ---
  const gymClockEl = document.getElementById("preview-gym-clock");
  const gymPhaseEl = document.getElementById("preview-gym-phase");
  const gymToggleBtn = document.getElementById("preview-gym-toggle");
  const gymResetBtn = document.getElementById("preview-gym-reset");
  const gymCueBtn = document.getElementById("preview-gym-cue");
  const gymStatusEl = document.getElementById("preview-gym-status");
  const gymRestBtns = Array.from(document.querySelectorAll("[data-gym-sec]"));

  const gymState = {
    durationSec: 90,
    remainingSec: 90,
    running: false,
    completed: false,
    deadlineMs: null,
    timerId: null,
  };

  const renderGym = () => {
    if (gymPhaseEl) {
      gymPhaseEl.textContent = gymState.completed ? "Отдых завершён" : "Отдых";
      gymPhaseEl.classList.toggle("is-complete", gymState.completed);
    }
    if (gymClockEl) {
      gymClockEl.textContent = formatClock(gymState.remainingSec);
      gymClockEl.classList.toggle("is-pulse", gymState.completed);
    }
    if (gymToggleBtn) {
      gymToggleBtn.textContent = gymState.running ? "Пауза" : "Старт";
    }
  };

  const stopGymTimer = () => {
    if (gymState.timerId !== null) {
      window.clearInterval(gymState.timerId);
      gymState.timerId = null;
    }
    if (gymState.running && gymState.deadlineMs !== null) {
      gymState.remainingSec = Math.max(0, (gymState.deadlineMs - Date.now()) / 1000);
    }
    gymState.running = false;
    gymState.deadlineMs = null;
    renderGym();
  };

  const tickGym = () => {
    if (!gymState.running || gymState.deadlineMs === null) return;
    const left = (gymState.deadlineMs - Date.now()) / 1000;
    if (left <= 0) {
      window.clearInterval(gymState.timerId);
      gymState.timerId = null;
      gymState.running = false;
      gymState.deadlineMs = null;
      gymState.remainingSec = 0;
      gymState.completed = true;
      setStatus(gymStatusEl, "Отдых завершён.");
      renderGym();
      previewAudio.playCue("gym");
      return;
    }
    gymState.remainingSec = left;
    renderGym();
  };

  const startGymTimer = (seconds) => {
    if (typeof seconds === "number") {
      gymState.durationSec = seconds;
      gymState.remainingSec = seconds;
    } else if (gymState.remainingSec <= 0) {
      gymState.remainingSec = gymState.durationSec;
    }
    if (gymState.timerId !== null) {
      window.clearInterval(gymState.timerId);
    }
    gymState.completed = false;
    gymState.running = true;
    gymState.deadlineMs = Date.now() + gymState.remainingSec * 1000;
    gymState.timerId = window.setInterval(tickGym, 200);
    setStatus(gymStatusEl, "");
    renderGym();
  };

  const resetGymTimer = () => {
    stopGymTimer();
    gymState.completed = false;
    gymState.remainingSec = gymState.durationSec;
    setStatus(gymStatusEl, "");
    renderGym();
  };

  for (const btn of gymRestBtns) {
    btn.addEventListener("click", () => {
      const sec = clampInt(btn.getAttribute("data-gym-sec"), 15, 600, 90);
      for (const other of gymRestBtns) {
        const isSelected = other === btn;
        other.classList.toggle("active", isSelected);
        other.setAttribute("aria-pressed", String(isSelected));
      }
      startGymTimer(sec);
    });
  }

  if (gymToggleBtn) {
    gymToggleBtn.addEventListener("click", () => {
      if (gymState.running) {
        stopGymTimer();
      } else {
        startGymTimer();
      }
    });
  }
  if (gymResetBtn) {
    gymResetBtn.addEventListener("click", resetGymTimer);
  }
  if (gymCueBtn) {
    gymCueBtn.addEventListener("click", async () => {
      const ok = await previewAudio.playCue("gym");
      setStatus(gymStatusEl, ok ? "" : AUDIO_UNAVAILABLE_MSG);
    });
  }

  // --- Run mini-card ---
  const runClockEl = document.getElementById("preview-run-clock");
  const runPhaseEl = document.getElementById("preview-run-phase");
  const runBpmNoteEl = document.getElementById("preview-run-bpm-note");
  const runToggleBtn = document.getElementById("preview-run-toggle");
  const runResetBtn = document.getElementById("preview-run-reset");
  const runCueBtn = document.getElementById("preview-run-cue");
  const runStatusEl = document.getElementById("preview-run-status");
  const runBpmBtns = Array.from(document.querySelectorAll("[data-run-bpm]"));
  const runIntervalBtns = Array.from(document.querySelectorAll("[data-run-interval]"));

  const runState = {
    runMin: 3,
    walkMin: 1,
    phase: "run",
    remainingSec: 3 * 60,
    running: false,
    deadlineMs: null,
    timerId: null,
  };

  const renderRun = () => {
    if (runPhaseEl) {
      runPhaseEl.textContent = runState.phase === "run" ? "Бег" : "Шаг";
    }
    if (runClockEl) {
      runClockEl.textContent = formatClock(runState.remainingSec);
    }
    if (runToggleBtn) {
      runToggleBtn.textContent = runState.running ? "Пауза" : "Старт";
    }
  };

  const stopRunTimer = () => {
    if (runState.timerId !== null) {
      window.clearInterval(runState.timerId);
      runState.timerId = null;
    }
    if (runState.running && runState.deadlineMs !== null) {
      runState.remainingSec = Math.max(0, (runState.deadlineMs - Date.now()) / 1000);
    }
    runState.running = false;
    runState.deadlineMs = null;
    renderRun();
  };

  const tickRun = () => {
    if (!runState.running || runState.deadlineMs === null) return;
    const left = (runState.deadlineMs - Date.now()) / 1000;
    if (left <= 0) {
      const overshoot = Math.abs(left);
      runState.phase = runState.phase === "run" ? "walk" : "run";
      const nextDuration = (runState.phase === "run" ? runState.runMin : runState.walkMin) * 60;
      runState.remainingSec = Math.max(1, nextDuration - overshoot);
      runState.deadlineMs = Date.now() + runState.remainingSec * 1000;
      setStatus(runStatusEl, runState.phase === "run" ? "Смена фазы: Бег." : "Смена фазы: Шаг.");
      previewAudio.playCue("run");
    } else {
      runState.remainingSec = left;
    }
    renderRun();
  };

  const startRunTimer = () => {
    if (runState.running) return;
    if (runState.remainingSec <= 0) {
      runState.remainingSec = (runState.phase === "run" ? runState.runMin : runState.walkMin) * 60;
    }
    runState.running = true;
    runState.deadlineMs = Date.now() + runState.remainingSec * 1000;
    runState.timerId = window.setInterval(tickRun, 200);
    setStatus(runStatusEl, "");
    renderRun();
  };

  const resetRunTimer = () => {
    stopRunTimer();
    runState.phase = "run";
    runState.remainingSec = runState.runMin * 60;
    setStatus(runStatusEl, "");
    renderRun();
  };

  for (const btn of runBpmBtns) {
    btn.addEventListener("click", () => {
      for (const other of runBpmBtns) {
        const isSelected = other === btn;
        other.classList.toggle("active", isSelected);
        other.setAttribute("aria-pressed", String(isSelected));
      }
      const label = btn.getAttribute("data-bpm-label") || "";
      if (runBpmNoteEl && label) {
        runBpmNoteEl.textContent = `Ориентир темпа из каталога Audius: ${label}.`;
      }
    });
  }

  for (const btn of runIntervalBtns) {
    btn.addEventListener("click", () => {
      for (const other of runIntervalBtns) {
        const isSelected = other === btn;
        other.classList.toggle("active", isSelected);
        other.setAttribute("aria-pressed", String(isSelected));
      }
      runState.runMin = clampInt(btn.getAttribute("data-run"), 1, 60, 3);
      runState.walkMin = clampInt(btn.getAttribute("data-walk"), 1, 30, 1);
      resetRunTimer();
    });
  }

  if (runToggleBtn) {
    runToggleBtn.addEventListener("click", () => {
      if (runState.running) {
        stopRunTimer();
      } else {
        startRunTimer();
      }
    });
  }
  if (runResetBtn) {
    runResetBtn.addEventListener("click", resetRunTimer);
  }
  if (runCueBtn) {
    runCueBtn.addEventListener("click", async () => {
      const ok = await previewAudio.playCue("run");
      setStatus(runStatusEl, ok ? "" : AUDIO_UNAVAILABLE_MSG);
    });
  }

  const stopAllPreviews = () => {
    stopFocusTimer();
    stopGymTimer();
    stopRunTimer();
    previewAudio.stopBrownNoise();
    const currentPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
    renderNoiseUi(false, currentPct);
  };

  window.addEventListener("pagehide", stopAllPreviews);

  const activateTab = (nextTab, { focus = false } = {}) => {
    const modeId = nextTab.getAttribute("data-mode");
    stopAllPreviews();
    for (const tab of tabs) {
      const isSelected = tab === nextTab;
      tab.classList.toggle("active", isSelected);
      tab.setAttribute("aria-selected", String(isSelected));
      tab.setAttribute("tabindex", isSelected ? "0" : "-1");
    }
    for (const panel of panels) {
      const matches = panel.getAttribute("data-mode-panel") === modeId;
      panel.classList.toggle("hidden", !matches);
    }
    if (focus) {
      nextTab.focus();
    }
  };

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activateTab(tab, { focus: false });
    });

    tab.addEventListener("keydown", (event) => {
      const currentIndex = tabs.indexOf(tab);
      if (currentIndex === -1) return;

      let nextIndex = -1;
      if (event.key === "ArrowRight") {
        nextIndex = (currentIndex + 1) % tabs.length;
      } else if (event.key === "ArrowLeft") {
        nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
      } else if (event.key === "Home") {
        nextIndex = 0;
      } else if (event.key === "End") {
        nextIndex = tabs.length - 1;
      }

      if (nextIndex !== -1) {
        event.preventDefault();
        activateTab(tabs[nextIndex], { focus: true });
      }
    });
  }
})();
