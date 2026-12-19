/**
 * Pure timer logic for Second Wave P1 (Focus Pomodoro, Gym Rest, Run Intervals).
 * Drift-corrected via monotonic Date.now() deltas (safe against background tab throttling).
 * Dual-compatible: browser global `window.SecondWaveTimers` and CommonJS `module.exports`.
 */
(function (root, factory) {
  const exportsObj = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = exportsObj;
  }
  if (root) {
    root.SecondWaveTimers = exportsObj;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function formatClock(totalSeconds) {
    const safe = Math.max(0, Math.ceil(Number(totalSeconds) || 0));
    const hours = Math.floor(safe / 3600);
    const minutes = Math.floor((safe % 3600) / 60);
    const seconds = safe % 60;
    const mm = String(minutes).padStart(2, "0");
    const ss = String(seconds).padStart(2, "0");
    if (hours > 0) {
      return `${String(hours).padStart(2, "0")}:${mm}:${ss}`;
    }
    return `${mm}:${ss}`;
  }

  function validateFocusIntervals(workMinRaw, breakMinRaw) {
    const workMin = Number(workMinRaw);
    const breakMin = Number(breakMinRaw);
    if (!Number.isFinite(workMin) || !Number.isFinite(breakMin)) {
      return { ok: false, error: "Введите положительные числа минут для работы и перерыва." };
    }
    if (workMin <= 0 || breakMin <= 0) {
      return { ok: false, error: "Интервалы работы и перерыва должны быть больше 0 минут." };
    }
    if (workMin > 180 || breakMin > 180) {
      return { ok: false, error: "Интервал не может превышать 180 минут." };
    }
    return { ok: true, workMin, breakMin };
  }

  function validateRunIntervals(runMinRaw, walkMinRaw) {
    const runMin = Number(runMinRaw);
    const walkMin = Number(walkMinRaw);
    if (!Number.isFinite(runMin) || !Number.isFinite(walkMin)) {
      return { ok: false, error: "Введите положительные числа минут для бега и шага." };
    }
    if (runMin <= 0 || walkMin <= 0) {
      return { ok: false, error: "Интервалы бега и шага должны быть больше 0 минут." };
    }
    if (runMin > 180 || walkMin > 180) {
      return { ok: false, error: "Интервал не может превышать 180 минут." };
    }
    return { ok: true, runMin, walkMin };
  }

  /**
   * Focus Pomodoro timer: 25/5 (default) or 50/10 min.
   * Auto-switches work <-> break cycles without pausing audio.
   */
  class FocusTimer {
    constructor({ workMin = 25, breakMin = 5, now = () => Date.now(), onCue = null } = {}) {
      this._now = now;
      this._onCue = onCue;
      this.workSec = workMin * 60;
      this.breakSec = breakMin * 60;
      this.reset();
    }

    setPreset(workMin, breakMin) {
      const check = validateFocusIntervals(workMin, breakMin);
      if (!check.ok) {
        throw new Error(check.error);
      }
      this.workSec = Math.round(check.workMin * 60);
      this.breakSec = Math.round(check.breakMin * 60);
      this.reset();
    }

    reset() {
      this.phase = "work"; // "work" | "break"
      this.running = false;
      this.started = false;
      this.remainingSec = this.workSec;
      this.completedWorkCycles = 0;
      this._phaseEndMs = null;
    }

    isActive() {
      return this.running || this.started;
    }

    start() {
      if (this.running) return;
      this.running = true;
      this.started = true;
      this._phaseEndMs = this._now() + this.remainingSec * 1000;
    }

    pause() {
      if (!this.running) return;
      this.tick();
      this.running = false;
      this._phaseEndMs = null;
    }

    tick() {
      if (!this.running || this._phaseEndMs === null) {
        return this.getSnapshot();
      }
      const nowMs = this._now();
      let safety = 0;
      while (nowMs >= this._phaseEndMs && safety < 20) {
        safety += 1;
        const overshootMs = nowMs - this._phaseEndMs;
        if (this.phase === "work") {
          this.completedWorkCycles += 1;
          this.phase = "break";
          this._phaseEndMs = nowMs + this.breakSec * 1000 - overshootMs;
          if (typeof this._onCue === "function") {
            this._onCue({
              type: "focus_phase",
              phase: "break",
              completedWorkCycles: this.completedWorkCycles,
            });
          }
        } else {
          this.phase = "work";
          this._phaseEndMs = nowMs + this.workSec * 1000 - overshootMs;
          if (typeof this._onCue === "function") {
            this._onCue({
              type: "focus_phase",
              phase: "work",
              completedWorkCycles: this.completedWorkCycles,
            });
          }
        }
      }
      this.remainingSec = Math.max(0, (this._phaseEndMs - nowMs) / 1000);
      return this.getSnapshot();
    }

    getSnapshot() {
      return {
        mode: "focus",
        phase: this.phase,
        running: this.running,
        active: this.isActive(),
        remainingSec: this.remainingSec,
        formatted: formatClock(this.remainingSec),
        completedWorkCycles: this.completedWorkCycles,
      };
    }
  }

  /**
   * Gym rest timer: 60 / 90 / 120 sec one-tap countdown.
   */
  class GymRestTimer {
    constructor({ now = () => Date.now(), onCue = null } = {}) {
      this._now = now;
      this._onCue = onCue;
      this.reset();
    }

    reset() {
      this.durationSec = 0;
      this.remainingSec = 0;
      this.running = false;
      this._endMs = null;
    }

    isActive() {
      return this.running;
    }

    start(seconds) {
      const sec = Number(seconds);
      if (!Number.isFinite(sec) || sec <= 0) {
        throw new Error("Rest duration must be positive");
      }
      this.durationSec = sec;
      this.remainingSec = sec;
      this.running = true;
      this._endMs = this._now() + sec * 1000;
    }

    tick() {
      if (!this.running || this._endMs === null) {
        return this.getSnapshot();
      }
      const remainingMs = this._endMs - this._now();
      if (remainingMs <= 0) {
        const finishedDuration = this.durationSec;
        this.running = false;
        this.remainingSec = 0;
        this._endMs = null;
        if (typeof this._onCue === "function") {
          this._onCue({ type: "gym_rest_done", durationSec: finishedDuration });
        }
      } else {
        this.remainingSec = remainingMs / 1000;
      }
      return this.getSnapshot();
    }

    getSnapshot() {
      return {
        mode: "gym",
        running: this.running,
        active: this.isActive(),
        durationSec: this.durationSec,
        remainingSec: this.remainingSec,
        formatted: formatClock(this.remainingSec),
      };
    }
  }

  /**
   * Run interval timer: 1/1, 3/1, 5/1 min presets or custom run/walk minutes + total elapsed time.
   */
  class RunIntervalTimer {
    constructor({ runMin = 3, walkMin = 1, now = () => Date.now(), onCue = null } = {}) {
      this._now = now;
      this._onCue = onCue;
      this.runSec = runMin * 60;
      this.walkSec = walkMin * 60;
      this.reset();
    }

    setIntervals(runMin, walkMin) {
      const check = validateRunIntervals(runMin, walkMin);
      if (!check.ok) {
        throw new Error(check.error);
      }
      this.runSec = Math.round(check.runMin * 60);
      this.walkSec = Math.round(check.walkMin * 60);
      this.reset();
    }

    reset() {
      this.phase = "run"; // "run" | "walk"
      this.running = false;
      this.started = false;
      this.remainingSec = this.runSec;
      this.elapsedSec = 0;
      this.completedIntervals = 0;
      this._phaseEndMs = null;
      this._lastTickMs = null;
    }

    isActive() {
      return this.running || this.started;
    }

    start() {
      if (this.running) return;
      const nowMs = this._now();
      this.running = true;
      this.started = true;
      this._phaseEndMs = nowMs + this.remainingSec * 1000;
      this._lastTickMs = nowMs;
    }

    pause() {
      if (!this.running) return;
      this.tick();
      this.running = false;
      this._phaseEndMs = null;
      this._lastTickMs = null;
    }

    tick() {
      if (!this.running || this._phaseEndMs === null) {
        return this.getSnapshot();
      }
      const nowMs = this._now();
      if (this._lastTickMs !== null && nowMs > this._lastTickMs) {
        this.elapsedSec += (nowMs - this._lastTickMs) / 1000;
      }
      this._lastTickMs = nowMs;

      let safety = 0;
      while (nowMs >= this._phaseEndMs && safety < 20) {
        safety += 1;
        const overshootMs = nowMs - this._phaseEndMs;
        if (this.phase === "run") {
          this.phase = "walk";
          this._phaseEndMs = nowMs + this.walkSec * 1000 - overshootMs;
          if (typeof this._onCue === "function") {
            this._onCue({ type: "run_phase", phase: "walk" });
          }
        } else {
          this.completedIntervals += 1;
          this.phase = "run";
          this._phaseEndMs = nowMs + this.runSec * 1000 - overshootMs;
          if (typeof this._onCue === "function") {
            this._onCue({
              type: "run_phase",
              phase: "run",
              completedIntervals: this.completedIntervals,
            });
          }
        }
      }
      this.remainingSec = Math.max(0, (this._phaseEndMs - nowMs) / 1000);
      return this.getSnapshot();
    }

    getSnapshot() {
      return {
        mode: "run",
        phase: this.phase,
        running: this.running,
        active: this.isActive(),
        remainingSec: this.remainingSec,
        formatted: formatClock(this.remainingSec),
        elapsedSec: this.elapsedSec,
        formattedElapsed: formatClock(this.elapsedSec),
        completedIntervals: this.completedIntervals,
      };
    }
  }

  return {
    formatClock,
    validateFocusIntervals,
    validateRunIntervals,
    FocusTimer,
    GymRestTimer,
    RunIntervalTimer,
  };
});
