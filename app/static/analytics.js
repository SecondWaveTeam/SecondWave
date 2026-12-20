/**
 * Semantic Yandex Metrica analytics layer for Second Wave.
 * Dual-compatible: browser global `window.SecondWaveAnalytics` and CommonJS `module.exports`.
 * Zero persistent storage across tabs (only optional tab-scoped sessionStorage for cookie notice).
 */
(function (root, factory) {
  const exportsObj = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = exportsObj;
  }
  if (root) {
    root.SecondWaveAnalytics = exportsObj;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const ERROR_CODE_ALLOWLIST = Object.freeze([
    "catalog_unavailable",
    "empty_results",
    "queue_exhausted",
    "invalid_audio_url",
    "rate_limited",
    "validation_error",
    "not_found",
    "internal_server_error",
    "autoplay_blocked",
    "audio_stream_error",
  ]);

  const ERROR_CODE_SET = new Set(ERROR_CODE_ALLOWLIST);
  const SAFE_PARAM_KEYS = new Set(["source", "activity", "error_code", "page"]);
  const YM_ID_RE = /^[0-9]{5,12}$/;
  const COOKIE_NOTICE_STORAGE_KEY = "sw_cookie_notice_dismissed";
  const ACTIVE_SESSION_THRESHOLD_SEC = 180;
  const MAX_TICK_DT_SEC = 2.0;

  function normalizeErrorCode(code, fallback = "audio_stream_error") {
    if (typeof code === "string" && ERROR_CODE_SET.has(code)) {
      return code;
    }
    return ERROR_CODE_SET.has(fallback) ? fallback : "audio_stream_error";
  }

  function sanitizeParams(goalName, params) {
    const safe = {};
    if (params && typeof params === "object") {
      for (const key of Object.keys(params)) {
        if (!SAFE_PARAM_KEYS.has(key)) continue;
        const value = params[key];
        if (key === "error_code") {
          safe.error_code = normalizeErrorCode(value, "audio_stream_error");
        } else if (typeof value === "string") {
          const cleaned = value.trim().slice(0, 64);
          if (cleaned) safe[key] = cleaned;
        }
      }
    }
    if (goalName === "playback_error" && !safe.error_code) {
      safe.error_code = "audio_stream_error";
    }
    return Object.keys(safe).length > 0 ? safe : undefined;
  }

  function getYmId() {
    if (typeof window === "undefined") return null;
    const raw = window.__SW_YM_ID__;
    if (!raw) return null;
    const candidate = String(raw).trim();
    return YM_ID_RE.test(candidate) ? candidate : null;
  }

  function trackGoal(goalName, params) {
    if (typeof goalName !== "string" || !goalName) return false;
    const ymId = getYmId();
    if (!ymId || typeof window === "undefined" || typeof window.ym !== "function") {
      return false;
    }
    try {
      const safeParams = sanitizeParams(goalName, params);
      if (safeParams) {
        window.ym(Number(ymId), "reachGoal", goalName, safeParams);
      } else {
        window.ym(Number(ymId), "reachGoal", goalName);
      }
      return true;
    } catch (_err) {
      return false;
    }
  }

  /**
   * Accumulates genuine playback + running-timer time in one continuous session.
   * Caps each tick delta to 2.0s to prevent background-tab jumps from firing early.
   */
  class ActiveSessionTracker {
    constructor(activity = "focus") {
      this.reset(activity);
    }

    reset(activity) {
      this.elapsedSec = 0;
      this.fired = false;
      this.lastTickMs = null;
      if (activity !== undefined) {
        this.activity = activity;
      }
      this.started = false;
    }

    tick({ nowMs, isPlaying, isTimerRunning }) {
      if (!isPlaying || !isTimerRunning) {
        this.lastTickMs = null;
        return false;
      }
      const now = Number(nowMs);
      if (!Number.isFinite(now)) {
        this.lastTickMs = null;
        return false;
      }
      this.started = true;
      if (this.lastTickMs === null) {
        this.lastTickMs = now;
        return false;
      }
      const dtSec = Math.min(Math.max((now - this.lastTickMs) / 1000, 0), MAX_TICK_DT_SEC);
      this.lastTickMs = now;
      this.elapsedSec += dtSec;
      if (!this.fired && this.elapsedSec >= ACTIVE_SESSION_THRESHOLD_SEC) {
        this.fired = true;
        return true;
      }
      return false;
    }
  }

  function isCookieNoticeDismissed() {
    try {
      return typeof sessionStorage !== "undefined" &&
        sessionStorage.getItem(COOKIE_NOTICE_STORAGE_KEY) === "1";
    } catch (_err) {
      return false;
    }
  }

  function dismissCookieNotice() {
    try {
      if (typeof sessionStorage !== "undefined") {
        sessionStorage.setItem(COOKIE_NOTICE_STORAGE_KEY, "1");
      }
    } catch (_err) {
      // Storage may be blocked in strict privacy mode
    }
  }

  const COOKIE_BANNER_GAP_PX = 24;

  function mountCookieBanner() {
    if (typeof document === "undefined" || !getYmId()) return;
    if (isCookieNoticeDismissed()) return;
    if (document.getElementById("sw-cookie-banner")) return;

    const banner = document.createElement("div");
    banner.id = "sw-cookie-banner";
    banner.className = "cookie-banner";
    banner.setAttribute("role", "region");
    banner.setAttribute("aria-label", "Уведомление о cookie и аналитике");

    const text = document.createElement("p");
    text.className = "cookie-banner-text";
    text.textContent =
      "Используем Яндекс Метрику (Вебвизор с отключённой записью ввода) для обезличенной статистики посещений.";

    const actions = document.createElement("div");
    actions.className = "cookie-banner-actions";

    const link = document.createElement("a");
    link.href = "/privacy";
    link.className = "cookie-banner-link";
    link.textContent = "Данные и cookie";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-outline-pill btn-sm cookie-banner-btn sw-press";
    btn.textContent = "Понятно";

    const syncClearance = () => {
      if (!banner.isConnected) return;
      const rect = banner.getBoundingClientRect();
      const clearance = Math.ceil(rect.height + COOKIE_BANNER_GAP_PX);
      document.body.style.paddingBottom = `${clearance}px`;
    };

    let resizeObserver = null;
    const onResize = () => syncClearance();

    btn.addEventListener("click", () => {
      if (resizeObserver) {
        resizeObserver.disconnect();
        resizeObserver = null;
      }
      if (typeof window !== "undefined") {
        window.removeEventListener("resize", onResize);
      }
      document.body.style.paddingBottom = "";
      dismissCookieNotice();
      banner.remove();
    });

    actions.appendChild(link);
    actions.appendChild(btn);
    banner.appendChild(text);
    banner.appendChild(actions);
    document.body.appendChild(banner);

    syncClearance();
    if (typeof ResizeObserver === "function") {
      resizeObserver = new ResizeObserver(syncClearance);
      resizeObserver.observe(banner);
    }
    if (typeof window !== "undefined") {
      window.addEventListener("resize", onResize);
      if (typeof window.requestAnimationFrame === "function") {
        window.requestAnimationFrame(syncClearance);
      }
    }
  }

  function bindClickTracking() {
    if (typeof document === "undefined") return;
    document.addEventListener("click", (event) => {
      const target = event.target;
      if (!target || typeof target.closest !== "function") return;

      const openPlayerEl = target.closest("[data-analytics-open-player]");
      if (openPlayerEl) {
        trackGoal("open_player", {
          source: openPlayerEl.getAttribute("data-analytics-open-player") || "unknown",
        });
      }

      const feedbackEl = target.closest("[data-analytics-feedback]");
      if (feedbackEl) {
        trackGoal("feedback_click", {
          page: feedbackEl.getAttribute("data-analytics-feedback") || "unknown",
        });
      }
    });
  }

  if (typeof document !== "undefined") {
    bindClickTracking();
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", mountCookieBanner, { once: true });
    } else {
      mountCookieBanner();
    }
  }

  return {
    ERROR_CODE_ALLOWLIST,
    ACTIVE_SESSION_THRESHOLD_SEC,
    MAX_TICK_DT_SEC,
    normalizeErrorCode,
    sanitizeParams,
    trackGoal,
    ActiveSessionTracker,
  };
});
