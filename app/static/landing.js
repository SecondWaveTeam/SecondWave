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
    compressor: null,
    noiseGain: null,
    noiseSource: null,
    noiseFilter: null,
    noiseActive: false,
    noiseLevel: 0.4,
    _noiseRequestId: 0,
    _noiseStopTimer: null,

    _cancelPendingNoiseStop() {
      if (this._noiseStopTimer !== null) {
        window.clearTimeout(this._noiseStopTimer);
        this._noiseStopTimer = null;
      }
    },

    _disposeNoiseNodes(source, filter) {
      if (source) {
        try {
          source.stop();
        } catch (_err) {
          // ignore if already stopped
        }
        try {
          source.disconnect();
        } catch (_err) {
          // ignore if already disconnected
        }
      }
      if (filter) {
        try {
          filter.disconnect();
        } catch (_err) {
          // ignore if already disconnected
        }
      }
      if (this.noiseSource === source) this.noiseSource = null;
      if (this.noiseFilter === filter) this.noiseFilter = null;
    },

    _resetContext() {
      const staleCtx = this.ctx;
      this._cancelPendingNoiseStop();
      this._disposeNoiseNodes(this.noiseSource, this.noiseFilter);
      for (const node of [this.noiseGain, this.masterGain, this.compressor]) {
        if (node) {
          try {
            node.disconnect();
          } catch (_err) {
            // ignore disconnect errors during cleanup
          }
        }
      }
      this.ctx = null;
      this.masterGain = null;
      this.compressor = null;
      this.noiseGain = null;
      this.noiseActive = false;
      if (staleCtx && typeof staleCtx.close === "function") {
        try {
          const closing = staleCtx.close();
          if (closing && typeof closing.catch === "function") closing.catch(() => {});
        } catch (_err) {
          // ignore close errors during cleanup
        }
      }
    },

    async ensureContext() {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!this.ctx) {
        try {
          this.ctx = new AudioCtx();
          this.masterGain = this.ctx.createGain();
          this.masterGain.gain.value = 1.0;

          if (typeof this.ctx.createDynamicsCompressor === "function") {
            const compressor = this.ctx.createDynamicsCompressor();
            compressor.threshold.value = -18;
            compressor.knee.value = 18;
            compressor.ratio.value = 3;
            compressor.attack.value = 0.005;
            compressor.release.value = 0.2;
            this.masterGain.connect(compressor);
            compressor.connect(this.ctx.destination);
            this.compressor = compressor;
          } else {
            this.masterGain.connect(this.ctx.destination);
          }

          this.noiseGain = this.ctx.createGain();
          this.noiseGain.gain.value = 0;
          this.noiseGain.connect(this.masterGain);
        } catch (_err) {
          this._resetContext();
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
      if (!this.ctx || this.ctx.state !== "running") {
        return null;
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
        const tones = [
          [523.25, 0.04, 0.34, 0.42],
          [659.25, 0.26, 0.34, 0.40],
          [783.99, 0.48, 0.38, 0.42],
          [1046.5, 0.74, 0.62, 0.48],
        ];
        try {
          for (const [freq, off, dur, gain] of tones) {
            this.scheduleTone(ctx, { freq, start: now + off, dur, gain, wave: "sine" });
          }
        } catch (_err) {
          return false;
        }
      } else {
        const tones = style === "gym"
          ? [[880, 0.02, 0.14, 0.54], [880, 0.20, 0.14, 0.54], [1174.66, 0.38, 0.22, 0.60]]
          : [[783.99, 0.02, 0.16, 0.52], [1046.5, 0.22, 0.18, 0.56], [1318.51, 0.44, 0.28, 0.60]];
        try {
          for (const [freq, off, dur, gain] of tones) {
            this.scheduleTone(ctx, { freq, start: now + off, dur, gain, wave: "triangle" });
          }
        } catch (_err) {
          return false;
        }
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
      this.noiseFilter = lowpass;
    },

    async setBrownNoise(active, level01) {
      const clamped = Math.max(0, Math.min(1, Number(level01) || 0));
      this.noiseLevel = clamped;
      if (!active || clamped <= 0.001) {
        this.stopBrownNoise();
        return true;
      }
      const requestId = ++this._noiseRequestId;
      const ctx = await this.ensureContext();
      if (requestId !== this._noiseRequestId) {
        return null;
      }
      if (!ctx) {
        this.noiseActive = false;
        return false;
      }
      this._cancelPendingNoiseStop();
      if (!this.noiseSource) {
        this._startBrownNoiseNode(ctx);
      }
      this.noiseActive = true;
      const gainParam = this.noiseGain.gain;
      if (typeof gainParam.cancelScheduledValues === "function") {
        gainParam.cancelScheduledValues(ctx.currentTime);
      }
      gainParam.setTargetAtTime(clamped * 0.35, ctx.currentTime, 0.04);
      return true;
    },

    stopBrownNoise({ immediate = false } = {}) {
      this._noiseRequestId += 1;
      this.noiseActive = false;
      const source = this.noiseSource;
      const filter = this.noiseFilter;
      if (this.noiseGain && this.ctx) {
        const gainParam = this.noiseGain.gain;
        if (typeof gainParam.cancelScheduledValues === "function") {
          gainParam.cancelScheduledValues(this.ctx.currentTime);
        }
        gainParam.setTargetAtTime(0, this.ctx.currentTime, 0.03);
      }
      this._cancelPendingNoiseStop();
      if (!source && !filter) return;
      if (immediate || !this.ctx || this.ctx.state !== "running") {
        this._disposeNoiseNodes(source, filter);
        return;
      }
      this._noiseStopTimer = window.setTimeout(() => {
        this._noiseStopTimer = null;
        this._disposeNoiseNodes(source, filter);
      }, 180);
    },
  };

  // Shared parameterized drift-corrected timer helper
  const createPreviewTimer = ({
    mode = "cycle",
    cueStyle,
    phases = null,
    getPhaseSeconds = null,
    getTransitionMessage = null,
    completeMessage = "",
    initialDurationSec = 0,
    clockEl,
    phaseEl,
    toggleBtn,
    resetBtn,
    cueBtn,
    statusEl,
    renderPhase,
  }) => {
    const state = {
      phase: phases ? phases[0] : null,
      durationSec: initialDurationSec,
      remainingSec: mode === "cycle" ? getPhaseSeconds(phases[0]) : initialDurationSec,
      running: false,
      completed: false,
      deadlineMs: null,
      timerId: null,
      cueToken: 0,
    };

    const render = () => {
      if (phaseEl && renderPhase) {
        phaseEl.textContent = renderPhase(state, phaseEl);
      }
      if (clockEl) {
        clockEl.textContent = formatClock(state.remainingSec);
        if (mode === "single") {
          clockEl.classList.toggle("is-pulse", state.completed);
        }
      }
      if (toggleBtn) {
        toggleBtn.textContent = state.running ? "Пауза" : "Старт";
      }
    };

    const clearTimer = () => {
      if (state.timerId !== null) {
        window.clearInterval(state.timerId);
        state.timerId = null;
      }
    };

    const triggerCue = (message = "") => {
      const token = state.cueToken;
      void previewAudio.playCue(cueStyle).then((ok) => {
        if (token !== state.cueToken) return;
        if (!ok) {
          setStatus(statusEl, message ? `${message} ${AUDIO_UNAVAILABLE_MSG}` : AUDIO_UNAVAILABLE_MSG);
        } else if (!message) {
          setStatus(statusEl, "");
        }
      });
    };

    const stop = () => {
      clearTimer();
      state.cueToken += 1;
      if (state.running && state.deadlineMs !== null) {
        state.remainingSec = Math.max(0, (state.deadlineMs - Date.now()) / 1000);
      }
      state.running = false;
      state.deadlineMs = null;
      render();
    };

    const tick = () => {
      if (!state.running || state.deadlineMs === null) return;
      const left = (state.deadlineMs - Date.now()) / 1000;
      if (left <= 0) {
        if (mode === "single") {
          clearTimer();
          state.running = false;
          state.deadlineMs = null;
          state.remainingSec = 0;
          state.completed = true;
          setStatus(statusEl, completeMessage);
          render();
          triggerCue(completeMessage);
          return;
        }
        let remaining = left;
        while (remaining <= 0) {
          const overshoot = Math.abs(remaining);
          state.phase = state.phase === phases[0] ? phases[1] : phases[0];
          const nextDur = Math.max(1, getPhaseSeconds(state.phase));
          remaining = nextDur - overshoot;
        }
        state.remainingSec = remaining;
        state.deadlineMs = Date.now() + remaining * 1000;
        const msg = getTransitionMessage ? getTransitionMessage(state.phase) : "";
        setStatus(statusEl, msg);
        triggerCue(msg);
      } else {
        state.remainingSec = left;
      }
      render();
    };

    const start = (overrideSec) => {
      if (typeof overrideSec === "number") {
        state.durationSec = overrideSec;
        state.remainingSec = overrideSec;
        clearTimer();
      } else if (state.running) {
        return;
      } else if (state.remainingSec <= 0) {
        state.remainingSec = mode === "cycle" ? getPhaseSeconds(state.phase) : state.durationSec;
      }
      state.cueToken += 1;
      state.completed = false;
      state.running = true;
      state.deadlineMs = Date.now() + state.remainingSec * 1000;
      state.timerId = window.setInterval(tick, 200);
      setStatus(statusEl, "");
      render();
      void previewAudio.ensureContext();
    };

    const reset = () => {
      stop();
      state.completed = false;
      if (mode === "cycle") {
        state.phase = phases[0];
        state.remainingSec = getPhaseSeconds(state.phase);
      } else {
        state.remainingSec = state.durationSec;
      }
      setStatus(statusEl, "");
      render();
    };

    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        if (state.running) stop();
        else start();
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", reset);
    }
    if (cueBtn) {
      cueBtn.addEventListener("click", () => {
        state.cueToken += 1;
        triggerCue("");
      });
    }

    return { state, start, stop, reset, tick, render };
  };

  // --- Focus mini-card ---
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

  const focusConfig = { workMin: 25, breakMin: 5 };
  const focusTimer = createPreviewTimer({
    mode: "cycle",
    cueStyle: "focus",
    phases: ["work", "break"],
    getPhaseSeconds: (phase) => (phase === "work" ? focusConfig.workMin : focusConfig.breakMin) * 60,
    getTransitionMessage: (phase) => (phase === "work" ? "Перерыв окончен — снова работа." : "Время перерыва."),
    clockEl: document.getElementById("preview-focus-clock"),
    phaseEl: document.getElementById("preview-focus-phase"),
    toggleBtn: document.getElementById("preview-focus-toggle"),
    resetBtn: document.getElementById("preview-focus-reset"),
    cueBtn: document.getElementById("preview-focus-cue"),
    statusEl: focusStatusEl,
    renderPhase: (state) => (state.phase === "work" ? "Работа" : "Перерыв"),
  });

  let noiseUiRequestId = 0;
  let noiseDesired = false;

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

  const applyNoiseRequest = async (nextPct) => {
    noiseDesired = true;
    const uiReq = ++noiseUiRequestId;
    const result = await previewAudio.setBrownNoise(true, nextPct / 100);
    if (result === null || uiReq !== noiseUiRequestId) return;
    if (!result) {
      noiseDesired = false;
      renderNoiseUi(false, nextPct);
      setStatus(focusStatusEl, AUDIO_UNAVAILABLE_MSG);
      return;
    }
    renderNoiseUi(true, nextPct);
    setStatus(focusStatusEl, "");
  };

  const stopNoiseWithUi = (pct, options) => {
    noiseDesired = false;
    noiseUiRequestId += 1;
    previewAudio.stopBrownNoise(options);
    renderNoiseUi(false, pct);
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
    focusConfig.workMin = work;
    focusConfig.breakMin = brk;
    focusTimer.reset();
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
      focusConfig.workMin = clampInt(btn.getAttribute("data-work"), 1, 120, 25);
      focusConfig.breakMin = clampInt(btn.getAttribute("data-break"), 1, 60, 5);
      if (focusWorkInput) focusWorkInput.value = String(focusConfig.workMin);
      if (focusBreakInput) focusBreakInput.value = String(focusConfig.breakMin);
      focusTimer.reset();
    });
  }

  if (focusApplyBtn) focusApplyBtn.addEventListener("click", applyCustomFocus);
  if (focusWorkInput) focusWorkInput.addEventListener("change", applyCustomFocus);
  if (focusBreakInput) focusBreakInput.addEventListener("change", applyCustomFocus);

  if (noiseSlider) {
    renderNoiseUi(false, Number(noiseSlider.value) || 40);
    noiseSlider.addEventListener("input", () => {
      const pct = clampInt(noiseSlider.value, 0, 100, 0);
      if (pct === 0) {
        stopNoiseWithUi(0);
        setStatus(focusStatusEl, "");
        return;
      }
      void applyNoiseRequest(pct);
    });
  }

  if (noiseToggleBtn) {
    noiseToggleBtn.addEventListener("click", () => {
      if (previewAudio.noiseActive || noiseDesired) {
        const currentPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
        stopNoiseWithUi(currentPct);
        setStatus(focusStatusEl, "");
        return;
      }
      let nextPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
      if (nextPct === 0) nextPct = 40;
      void applyNoiseRequest(nextPct);
    });
  }

  // --- Gym mini-card ---
  const gymRestBtns = Array.from(document.querySelectorAll("[data-gym-sec]"));
  const gymTimer = createPreviewTimer({
    mode: "single",
    cueStyle: "gym",
    initialDurationSec: 90,
    completeMessage: "Отдых завершён.",
    clockEl: document.getElementById("preview-gym-clock"),
    phaseEl: document.getElementById("preview-gym-phase"),
    toggleBtn: document.getElementById("preview-gym-toggle"),
    resetBtn: document.getElementById("preview-gym-reset"),
    cueBtn: document.getElementById("preview-gym-cue"),
    statusEl: document.getElementById("preview-gym-status"),
    renderPhase: (state, el) => {
      el.classList.toggle("is-complete", state.completed);
      return state.completed ? "Отдых завершён" : "Отдых";
    },
  });

  const setActiveButton = (buttons, activeBtn) => {
    for (const btn of buttons) {
      const isSelected = btn === activeBtn;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-pressed", String(isSelected));
    }
  };

  for (const btn of gymRestBtns) {
    btn.addEventListener("click", () => {
      setActiveButton(gymRestBtns, btn);
      gymTimer.start(clampInt(btn.getAttribute("data-gym-sec"), 15, 600, 90));
    });
  }

  // --- Run mini-card ---
  const runBpmNoteEl = document.getElementById("preview-run-bpm-note");
  const runBpmBtns = Array.from(document.querySelectorAll("[data-run-bpm]"));
  const runIntervalBtns = Array.from(document.querySelectorAll("[data-run-interval]"));
  const runConfig = { runMin: 3, walkMin: 1 };
  const runTimer = createPreviewTimer({
    mode: "cycle",
    cueStyle: "run",
    phases: ["run", "walk"],
    getPhaseSeconds: (phase) => (phase === "run" ? runConfig.runMin : runConfig.walkMin) * 60,
    getTransitionMessage: (phase) => (phase === "run" ? "Смена фазы: Бег." : "Смена фазы: Шаг."),
    clockEl: document.getElementById("preview-run-clock"),
    phaseEl: document.getElementById("preview-run-phase"),
    toggleBtn: document.getElementById("preview-run-toggle"),
    resetBtn: document.getElementById("preview-run-reset"),
    cueBtn: document.getElementById("preview-run-cue"),
    statusEl: document.getElementById("preview-run-status"),
    renderPhase: (state) => (state.phase === "run" ? "Бег" : "Шаг"),
  });

  for (const btn of runBpmBtns) {
    btn.addEventListener("click", () => {
      setActiveButton(runBpmBtns, btn);
      const label = btn.getAttribute("data-bpm-label") || "";
      if (runBpmNoteEl && label) {
        runBpmNoteEl.textContent = `Ориентир темпа из каталога Audius: ${label}.`;
      }
    });
  }

  for (const btn of runIntervalBtns) {
    btn.addEventListener("click", () => {
      setActiveButton(runIntervalBtns, btn);
      runConfig.runMin = clampInt(btn.getAttribute("data-run"), 1, 60, 3);
      runConfig.walkMin = clampInt(btn.getAttribute("data-walk"), 1, 30, 1);
      runTimer.reset();
    });
  }

  const stopAllPreviews = (noiseOptions) => {
    focusTimer.stop();
    gymTimer.stop();
    runTimer.stop();
    const currentPct = noiseSlider ? clampInt(noiseSlider.value, 0, 100, 40) : 40;
    stopNoiseWithUi(currentPct, noiseOptions);
  };

  window.addEventListener("pagehide", () => {
    stopAllPreviews({ immediate: true });
  });

  const activateTab = (nextTab, { focus = false } = {}) => {
    const isAlreadyActive = nextTab.getAttribute("aria-selected") === "true";
    if (!isAlreadyActive) {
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
