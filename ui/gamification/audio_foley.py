"""Shared zero-dependency Web Audio procedural foley synthesizer for QC Studio FPS & Arcade.

Provides ``SHARED_AUDIO_FOLEY_JS`` exporting both ``createFoleySynth`` (used by
Cortex Range 3D viewport) and ``createFoleyEngine`` (used by Standalone Arcade),
with 100% offline procedural synthesis (zero external audio files or CDNs) covering:
- All 7 weapons (pistol, rifle, sniper, bazooka, tank, torpedo, f35) in both
  standard and non-violent clinical/lab acoustic profiles
- Optical sniper scope zoom click, Walkie-Talkie radio squelch start/stop
- Undo magnetic rewind, All-Clear harmonic chime, Sentinel pass/miss cues
- Arcade hit/crit chimes, penalty buzz, locked slot click, and wave-clear fanfare
"""

from __future__ import annotations

SHARED_AUDIO_FOLEY_JS = """\
// ---------- Shared Procedural Web Audio Foley Synth (Zero External Files) ----------
function createFoleySynth(initialMuted = false) {
  let ctx = null;
  let muted = Boolean(initialMuted);

  function ensureCtx() {
    if (muted) return null;
    if (!ctx) {
      const Ctor = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!Ctor) return null;
      try {
        ctx = new Ctor();
      } catch (_err) {
        return null;
      }
    }
    if (ctx && ctx.state === "suspended" && typeof ctx.resume === "function") {
      try {
        const res = ctx.resume();
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_err) {
        // Ignore resume restrictions prior to user gesture.
      }
    }
    return ctx;
  }

  function noiseBurst(audioCtx, duration, gainPeak, filterType, freqStart, freqEnd, delay = 0) {
    const len = Math.max(1, Math.floor(audioCtx.sampleRate * duration));
    const buf = audioCtx.createBuffer(1, len, audioCtx.sampleRate);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < len; i += 1) ch[i] = Math.random() * 2 - 1;
    const src = audioCtx.createBufferSource();
    src.buffer = buf;
    const flt = audioCtx.createBiquadFilter();
    flt.type = filterType || "bandpass";
    const now = audioCtx.currentTime + delay;
    flt.frequency.setValueAtTime(freqStart, now);
    if (freqEnd && freqEnd !== freqStart) {
      flt.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + duration);
    }
    const g = audioCtx.createGain();
    g.gain.setValueAtTime(gainPeak, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + duration);
    src.connect(flt);
    flt.connect(g);
    g.connect(audioCtx.destination);
    src.start(now);
    src.stop(now + duration + 0.01);
  }

  function tone(audioCtx, type, fStart, fEnd, dur, gainPeak, delay = 0) {
    const now = audioCtx.currentTime + delay;
    const osc = audioCtx.createOscillator();
    osc.type = type || "sine";
    osc.frequency.setValueAtTime(Math.max(20, fStart), now);
    if (fEnd && fEnd !== fStart) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, fEnd), now + dur);
    }
    const g = audioCtx.createGain();
    g.gain.setValueAtTime(gainPeak, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + dur);
    osc.connect(g);
    g.connect(audioCtx.destination);
    osc.start(now);
    osc.stop(now + dur + 0.02);
  }

  function play(cue, nonViolent = false) {
    const ac = ensureCtx();
    if (!ac) return;
    if (nonViolent && ["pistol", "rifle", "sniper", "bazooka", "tank", "torpedo", "f35"].includes(cue)) {
      if (cue === "pistol") {
        tone(ac, "sine", 780, 420, 0.11, 0.16);
      } else if (cue === "rifle") {
        tone(ac, "triangle", 980, 320, 0.12, 0.18);
        tone(ac, "sine", 1420, 620, 0.08, 0.09);
      } else if (cue === "sniper") {
        tone(ac, "sine", 1680, 260, 0.24, 0.22);
        tone(ac, "triangle", 840, 220, 0.18, 0.12, 0.02);
      } else {
        tone(ac, "sine", 540, 120, 0.45, 0.22);
        tone(ac, "triangle", 1180, 360, 0.36, 0.14, 0.05);
      }
      return;
    }

    switch (cue) {
      case "pistol":
        noiseBurst(ac, 0.09, 0.24, "bandpass", 1800, 480);
        tone(ac, "triangle", 260, 72, 0.08, 0.22);
        break;
      case "rifle":
        noiseBurst(ac, 0.13, 0.34, "bandpass", 1450, 260);
        tone(ac, "sawtooth", 195, 55, 0.10, 0.25);
        break;
      case "sniper":
        noiseBurst(ac, 0.26, 0.44, "lowpass", 2400, 160);
        tone(ac, "sawtooth", 150, 34, 0.24, 0.32);
        tone(ac, "square", 1120, 760, 0.05, 0.07, 0.26);
        break;
      case "bazooka":
        noiseBurst(ac, 0.32, 0.22, "bandpass", 640, 1800);
        noiseBurst(ac, 0.52, 0.45, "lowpass", 520, 70);
        tone(ac, "sine", 110, 28, 0.46, 0.38, 0.08);
        break;
      case "tank":
        noiseBurst(ac, 0.58, 0.50, "lowpass", 420, 55);
        tone(ac, "sine", 95, 24, 0.52, 0.44);
        tone(ac, "triangle", 480, 140, 0.14, 0.14, 0.12);
        break;
      case "torpedo":
        tone(ac, "sine", 1320, 1300, 0.26, 0.18);
        noiseBurst(ac, 0.42, 0.32, "bandpass", 720, 180);
        tone(ac, "sine", 125, 32, 0.44, 0.34, 0.18);
        break;
      case "f35":
        noiseBurst(ac, 0.56, 0.32, "bandpass", 2400, 380);
        tone(ac, "sawtooth", 420, 140, 0.42, 0.16);
        tone(ac, "sine", 120, 30, 0.38, 0.36, 0.24);
        break;
      case "scope":
        tone(ac, "sine", 1480, 920, 0.045, 0.09);
        break;
      case "walkieStart":
        tone(ac, "square", 1180, 1520, 0.055, 0.08);
        noiseBurst(ac, 0.05, 0.09, "highpass", 2400, 1800);
        break;
      case "walkieStop":
        noiseBurst(ac, 0.08, 0.11, "bandpass", 2100, 900);
        tone(ac, "square", 920, 640, 0.06, 0.07, 0.03);
        break;
      case "undo":
        tone(ac, "sine", 340, 860, 0.20, 0.14);
        tone(ac, "triangle", 520, 1180, 0.16, 0.08, 0.04);
        break;
      case "allClear":
        tone(ac, "sine", 523.25, 523.25, 0.24, 0.12, 0.0);
        tone(ac, "sine", 659.25, 659.25, 0.24, 0.12, 0.07);
        tone(ac, "sine", 783.99, 783.99, 0.32, 0.13, 0.14);
        tone(ac, "sine", 1046.5, 1046.5, 0.36, 0.10, 0.21);
        break;
      case "sentinelPass":
        tone(ac, "triangle", 660, 880, 0.16, 0.14, 0.0);
        tone(ac, "sine", 990, 1320, 0.26, 0.15, 0.11);
        break;
      case "sentinelMiss":
        tone(ac, "sawtooth", 240, 165, 0.24, 0.12, 0.0);
        tone(ac, "triangle", 175, 130, 0.28, 0.12, 0.16);
        break;
      case "hit":
        tone(ac, "triangle", 540, 810, 0.06, 0.10);
        break;
      case "crit":
        tone(ac, "sine", 760, 1360, 0.12, 0.15);
        tone(ac, "triangle", 1020, 1620, 0.14, 0.12, 0.05);
        break;
      case "penalty":
        tone(ac, "sawtooth", 180, 92, 0.18, 0.15);
        break;
      case "locked":
        tone(ac, "square", 240, 175, 0.07, 0.08);
        break;
      case "waveClear":
        tone(ac, "triangle", 523, 523, 0.10, 0.12, 0.0);
        tone(ac, "triangle", 659, 659, 0.10, 0.12, 0.09);
        tone(ac, "triangle", 784, 1046, 0.22, 0.14, 0.18);
        break;
      default:
        break;
    }
  }

  function close() {
    if (ctx && typeof ctx.close === "function") {
      try {
        const res = ctx.close();
        if (res && typeof res.catch === "function") res.catch(() => {});
      } catch (_err) {
        // Ignore close errors on already-closed AudioContext.
      }
    }
    ctx = null;
  }

  return {
    play,
    isMuted: () => muted,
    setMuted: (val) => {
      muted = Boolean(val);
    },
    playWeapon: (id, nonViolent = false) => play(id, nonViolent),
    playHit: (isCrit = false) => play(isCrit ? "crit" : "hit"),
    playPenalty: () => play("penalty"),
    playLocked: () => play("locked"),
    playScope: (on = true) => {
      const ac = ensureCtx();
      if (!ac) return;
      tone(ac, "sine", on ? 420 : 680, on ? 740 : 390, 0.07, 0.08);
    },
    playWaveClear: () => play("waveClear"),
    destroy: close,
    close,
  };
}

function createFoleyEngine(initialMuted = false) {
  return createFoleySynth(initialMuted);
}
"""

__all__ = ["SHARED_AUDIO_FOLEY_JS"]
