/**
 * Unified Web Audio API + <audio> engine for Second Wave P1.
 *
 * Guarantees (FR-004):
 * - Music, timer cues, and brown noise share a single AudioContext / media channel.
 * - Timer cues never pause music and never leave music volume stuck ducked.
 * - MediaSession API controls Play/Pause/Next from lock screen / headphones.
 * - Screen Wake Lock is requested while a timer is active and audio is paused.
 */
(function (root) {
  "use strict";

  class AudioEngine {
    constructor({ audioElement, onEnded, onPlayError, onNextTrack, onPlayStateChange, onActualPlaying } = {}) {
      this.audio = audioElement || document.createElement("audio");
      this.audio.crossOrigin = "anonymous";
      this.audio.preload = "auto";

      this.onEnded = onEnded || null;
      this.onPlayError = onPlayError || null;
      this.onNextTrack = onNextTrack || null;
      this.onPlayStateChange = onPlayStateChange || null;
      this.onActualPlaying = onActualPlaying || null;

      this.ctx = null;
      this.sourceNode = null;
      this.musicGain = null;
      this.noiseGain = null;
      this.masterGain = null;
      this.noiseSource = null;

      this.musicVolume = 0.5;
      this.noiseVolume = 0; // off by default (FR-004)
      this.currentTrack = null;
      this._buffering = false;
      this._loadAttemptId = 0;
      this._awaitingPlay = false;
      this._suppressedErrorAttempt = null;
      this._wakeLock = null;
      this._wantWakeLock = false;
      this._duckUntil = 0;

      this._bindAudioEvents();
      this._bindVisibilityWakeLock();
    }

    _bindAudioEvents() {
      this.audio.addEventListener("ended", () => {
        this._buffering = false;
        if (typeof this.onEnded === "function") this.onEnded();
      });
      this.audio.addEventListener("play", () => {
        if (typeof this.onPlayStateChange === "function") this.onPlayStateChange(true);
      });
      this.audio.addEventListener("playing", () => {
        this._buffering = false;
        this._suppressedErrorAttempt = null;
        if (typeof this.onActualPlaying === "function") this.onActualPlaying();
      });
      this.audio.addEventListener("canplay", () => {
        this._buffering = false;
      });
      this.audio.addEventListener("timeupdate", () => {
        if (!this.audio.paused && !this.audio.ended && !this.audio.seeking && this.audio.readyState >= 3) {
          this._buffering = false;
        }
      });
      this.audio.addEventListener("waiting", () => {
        this._buffering = true;
      });
      this.audio.addEventListener("stalled", () => {
        this._buffering = true;
      });
      this.audio.addEventListener("seeking", () => {
        this._buffering = true;
      });
      this.audio.addEventListener("seeked", () => {
        this._buffering = this.audio.readyState < 3;
      });
      this.audio.addEventListener("pause", () => {
        this._buffering = false;
        if (typeof this.onPlayStateChange === "function") this.onPlayStateChange(false);
      });
      this.audio.addEventListener("error", () => {
        this._buffering = false;
        if (
          this._awaitingPlay ||
          (this._suppressedErrorAttempt !== null &&
            this._suppressedErrorAttempt === this._loadAttemptId)
        ) {
          this._suppressedErrorAttempt = null;
          return;
        }
        if (!this.currentTrack && !this.audio.getAttribute("src")) {
          return;
        }
        if (typeof this.onPlayError === "function") {
          this.onPlayError("Не удалось загрузить аудиопоток трека.");
        }
      });
    }

    _bindVisibilityWakeLock() {
      if (typeof document === "undefined") return;
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible" && this._wantWakeLock) {
          this._acquireWakeLock();
        }
      });
    }

    _toPerceptualGain(linear01) {
      const clamped = Math.max(0, Math.min(1, Number(linear01) || 0));
      return clamped * clamped;
    }

    _musicGainValue() {
      return this._toPerceptualGain(this.musicVolume);
    }

    async ensureContext() {
      if (!this.ctx) {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) {
          return null;
        }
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
        } else {
          this.masterGain.connect(this.ctx.destination);
        }

        this.musicGain = this.ctx.createGain();
        this.musicGain.gain.value = this._musicGainValue();
        this.musicGain.connect(this.masterGain);

        this.noiseGain = this.ctx.createGain();
        this.noiseGain.gain.value = this.noiseVolume;
        this.noiseGain.connect(this.masterGain);

        this.sourceNode = this.ctx.createMediaElementSource(this.audio);
        this.sourceNode.connect(this.musicGain);
      }

      if (this.ctx.state === "suspended") {
        await this.ctx.resume();
      }
      return this.ctx;
    }

    setMusicVolume(value) {
      const clamped = Math.max(0, Math.min(1, Number(value)));
      this.musicVolume = clamped;
      const gain = this._toPerceptualGain(clamped);
      if (this.musicGain && this.ctx) {
        const now = this.ctx.currentTime;
        const param = this.musicGain.gain;
        if (typeof param.cancelScheduledValues === "function") {
          param.cancelScheduledValues(now);
        }
        this._duckUntil = 0;
        param.setTargetAtTime(gain, now, 0.02);
      } else {
        this.audio.volume = gain;
      }
    }

    async setBrownNoiseVolume(value) {
      const clamped = Math.max(0, Math.min(1, Number(value)));
      this.noiseVolume = clamped;

      if (clamped <= 0.001) {
        this.stopBrownNoise();
        return;
      }

      const ctx = await this.ensureContext();
      if (!ctx) return;

      if (!this.noiseSource) {
        this._startBrownNoiseNode(ctx);
      }
      // Keep brown noise comfortable relative to music (max gain 0.35)
      this.noiseGain.gain.setTargetAtTime(clamped * 0.35, ctx.currentTime, 0.04);
    }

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
    }

    stopBrownNoise() {
      this.noiseVolume = 0;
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
    }

    /**
     * Load and play a track via same-origin no-cache /api/audio proxy
     * (guarantees Web Audio CORS safety and hides browser IP from foreign CDNs).
     */
    async playTrack(track, activityLabel) {
      this._loadAttemptId += 1;
      const attemptId = this._loadAttemptId;
      this._awaitingPlay = true;
      this._suppressedErrorAttempt = null;
      this.currentTrack = track;
      this._buffering = true;
      try {
        await this.ensureContext();
        if (this._loadAttemptId !== attemptId) {
          return;
        }

        const proxiedUrl = `/api/audio?url=${encodeURIComponent(track.audio_url)}`;
        this.audio.src = proxiedUrl;
        this.audio.load();

        await this.audio.play();
        if (this._loadAttemptId === attemptId) {
          this._updateMediaSession(track, activityLabel);
        }
      } catch (err) {
        if (this._loadAttemptId === attemptId && !(err && err.name === "NotAllowedError")) {
          this._suppressedErrorAttempt = attemptId;
        }
        throw err;
      } finally {
        if (this._loadAttemptId === attemptId) {
          this._awaitingPlay = false;
        }
      }
    }

    async resume() {
      await this.ensureContext();
      if (this.audio.src) {
        this._suppressedErrorAttempt = null;
        await this.audio.play();
      }
    }

    pause() {
      this.audio.pause();
    }

    seekTo(seconds) {
      const dur = this.audio.duration;
      if (!Number.isFinite(dur) || dur <= 0) return;
      const clamped = Math.max(0, Math.min(dur, Number(seconds) || 0));
      this.audio.currentTime = clamped;
    }

    stopAll() {
      this._loadAttemptId += 1;
      this._awaitingPlay = false;
      this._suppressedErrorAttempt = null;
      this._buffering = false;
      this.currentTrack = null;
      this.audio.pause();
      this.audio.removeAttribute("src");
      this.audio.load();
      this.stopBrownNoise();
      this._duckUntil = 0;
      this.setWakeLockNeeded(false);
    }

    isActuallyPlaying() {
      return (
        Boolean(this.audio.src) &&
        !this.audio.paused &&
        !this.audio.ended &&
        !this.audio.seeking &&
        this.audio.readyState >= 3 &&
        !this._buffering
      );
    }

    isAudioActive() {
      const musicPlaying = !this.audio.paused && !this.audio.ended && Boolean(this.audio.src);
      const noisePlaying = Boolean(this.noiseSource) && this.noiseVolume > 0.001;
      return musicPlaying || noisePlaying;
    }

    /**
     * Synthesize timer cue inside the same AudioContext (FR-004).
     * Ducks musicGain to 20% for the full cue and restores it to this.musicVolume.
     */
    async playCue(style = "focus") {
      const ctx = await this.ensureContext();
      if (!ctx) return;

      const now = ctx.currentTime;
      const targetVol = this._musicGainValue();
      const duckVol = targetVol * 0.2;
      const holdEnd = now + 1.50;
      const restoreEnd = now + 1.85;

      // Deeper, bounded ducking across the full cue with guaranteed restoration
      if (this.musicGain) {
        const param = this.musicGain.gain;
        const startVol = this._duckUntil > now ? param.value : targetVol;
        param.cancelScheduledValues(now);
        param.setValueAtTime(startVol, now);
        param.linearRampToValueAtTime(duckVol, now + 0.04);
        param.setValueAtTime(duckVol, holdEnd);
        param.linearRampToValueAtTime(targetVol, restoreEnd);
        this._duckUntil = restoreEnd;
      }

      if (style === "focus") {
        // Calm, clear harmonic chime sequence for Focus (C5 -> E5 -> G5 -> C6)
        this._scheduleTone(ctx, { freq: 523.25, start: now + 0.04, dur: 0.34, gain: 0.44, wave: "sine" });
        this._scheduleTone(ctx, { freq: 659.25, start: now + 0.26, dur: 0.34, gain: 0.42, wave: "sine" });
        this._scheduleTone(ctx, { freq: 783.99, start: now + 0.48, dur: 0.38, gain: 0.44, wave: "sine" });
        this._scheduleTone(ctx, { freq: 1046.5, start: now + 0.74, dur: 0.62, gain: 0.50, wave: "sine" });
      } else {
        // Unmistakable rhythmic 2-phrase cadence for Gym / Run
        this._scheduleTone(ctx, { freq: 880, start: now + 0.02, dur: 0.14, gain: 0.58, wave: "triangle" });
        this._scheduleTone(ctx, { freq: 880, start: now + 0.20, dur: 0.14, gain: 0.58, wave: "triangle" });
        this._scheduleTone(ctx, { freq: 1174.66, start: now + 0.38, dur: 0.22, gain: 0.64, wave: "triangle" });

        this._scheduleTone(ctx, { freq: 880, start: now + 0.76, dur: 0.14, gain: 0.60, wave: "triangle" });
        this._scheduleTone(ctx, { freq: 880, start: now + 0.94, dur: 0.14, gain: 0.60, wave: "triangle" });
        this._scheduleTone(ctx, { freq: 1318.51, start: now + 1.12, dur: 0.34, gain: 0.68, wave: "triangle" });
      }
    }

    _scheduleTone(ctx, { freq, start, dur, gain, wave }) {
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
    }

    _updateMediaSession(track, activityLabel) {
      if (typeof navigator === "undefined" || !("mediaSession" in navigator)) {
        return;
      }
      try {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: track.title,
          artist: track.artist,
          album: activityLabel ? `Second Wave — ${activityLabel}` : "Second Wave",
        });
        navigator.mediaSession.setActionHandler("play", () => this.resume());
        navigator.mediaSession.setActionHandler("pause", () => this.pause());
        navigator.mediaSession.setActionHandler("nexttrack", () => {
          if (typeof this.onNextTrack === "function") this.onNextTrack();
        });
        navigator.mediaSession.setActionHandler("seekto", (details) => {
          if (details && typeof details.seekTime === "number") {
            this.seekTo(details.seekTime);
          }
        });
      } catch (_err) {
        // Some browsers partially support MediaSession
      }
    }

    setWakeLockNeeded(needed) {
      this._wantWakeLock = Boolean(needed);
      if (this._wantWakeLock) {
        this._acquireWakeLock();
      } else {
        this._releaseWakeLock();
      }
    }

    async _acquireWakeLock() {
      if (this._wakeLock || typeof navigator === "undefined" || !("wakeLock" in navigator)) {
        return;
      }
      try {
        this._wakeLock = await navigator.wakeLock.request("screen");
        this._wakeLock.addEventListener("release", () => {
          this._wakeLock = null;
        });
      } catch (_err) {
        // Non-fatal: browser may deny wake lock if battery saver or backgrounded
      }
    }

    async _releaseWakeLock() {
      if (!this._wakeLock) return;
      try {
        await this._wakeLock.release();
      } catch (_err) {
        // ignore
      }
      this._wakeLock = null;
    }
  }

  root.SecondWaveAudioEngine = AudioEngine;
})(typeof globalThis !== "undefined" ? globalThis : this);
