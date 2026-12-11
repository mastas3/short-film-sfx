#!/usr/bin/env python3
"""
sfx_studio.py — Deterministic procedural sound design & Foley mixer for AI short films.

Designed as the audio companion to `nano-banana-video`: reads any `storyboard.json`
directly, maps camera transitions (`whip-left`, `flash`) and procedural VFX (`rain`,
`speedlines`, `embers`, `stars`, `grain90s`) to frame-accurate stereo SFX cues,
synthesizes layered procedural Foley + genre-aware backing beds with automatic
ducking, masters to 48 kHz WAV / AAC, muxes onto MP4 video, and renders a visual
waveform + cue-timeline PNG.

Dependencies: Python 3.9+, numpy, Pillow, ffmpeg/ffprobe. Zero external audio APIs.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:
    import numpy as np
except ImportError:
    print("ERROR: numpy is required. Install with: pip install numpy", file=sys.stderr)
    sys.exit(1)

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None
    ImageDraw = None


SR = 48000  # 48 kHz broadcast/video standard


# ---------------------------------------------------------------------------
# DSP Building Blocks (Pure NumPy, Deterministic)
# ---------------------------------------------------------------------------

def _envelope(n: int, attack: float = 0.02, release: float = 0.15) -> np.ndarray:
    a = max(1, int(attack * SR))
    r = max(1, int(release * SR))
    if a + r > n:
        a = max(1, n // 3)
        r = max(1, n - a)
    env = np.ones(n, dtype=np.float32)
    env[:a] = np.linspace(0.0, 1.0, a, dtype=np.float32) ** 1.5
    env[-r:] = np.linspace(1.0, 0.0, r, dtype=np.float32) ** 2.0
    return env


def _pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Fast spectral-shaped 1/f pink noise via FFT."""
    white = rng.standard_normal(n).astype(np.float32)
    spec = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    scale = 1.0 / np.maximum(freqs, 25.0) ** 0.55
    scale[0] = 0.0
    pink = np.fft.irfft(spec * scale, n=n).astype(np.float32)
    peak = float(np.max(np.abs(pink))) + 1e-7
    return pink / peak


def _bandpass_fft(sig: np.ndarray, lo_hz: float, hi_hz: float) -> np.ndarray:
    n = len(sig)
    spec = np.fft.rfft(sig)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    # Smooth cosine-tapered bandpass
    mask = np.zeros_like(freqs, dtype=np.float32)
    bw_lo = max(20.0, lo_hz * 0.25)
    bw_hi = max(40.0, hi_hz * 0.25)
    in_band = (freqs >= lo_hz) & (freqs <= hi_hz)
    mask[in_band] = 1.0
    ramp_up = (freqs >= lo_hz - bw_lo) & (freqs < lo_hz)
    if np.any(ramp_up):
        mask[ramp_up] = 0.5 * (1.0 - np.cos(np.pi * (freqs[ramp_up] - (lo_hz - bw_lo)) / bw_lo))
    ramp_dn = (freqs > hi_hz) & (freqs <= hi_hz + bw_hi)
    if np.any(ramp_dn):
        mask[ramp_dn] = 0.5 * (1.0 + np.cos(np.pi * (freqs[ramp_dn] - hi_hz) / bw_hi))
    return np.fft.irfft(spec * mask, n=n).astype(np.float32)


def _pan_stereo(mono: np.ndarray, pan: float = 0.0) -> np.ndarray:
    """Equal-power stereo panner (-1.0 left .. +1.0 right) -> shape (N, 2)."""
    p = float(np.clip(pan, -1.0, 1.0))
    angle = (p + 1.0) * (math.pi / 4.0)
    return np.stack([mono * math.cos(angle), mono * math.sin(angle)], axis=-1).astype(np.float32)


def _pan_sweep_stereo(mono: np.ndarray, pan_from: float, pan_to: float) -> np.ndarray:
    n = len(mono)
    p = np.linspace(pan_from, pan_to, n, dtype=np.float32)
    angle = (p + 1.0) * (np.pi / 4.0)
    return np.stack([mono * np.cos(angle), mono * np.sin(angle)], axis=-1).astype(np.float32)


def _simple_reverb(stereo: np.ndarray, decay: float = 0.35, wet: float = 0.25) -> np.ndarray:
    """Crisp multi-tap stereo diffuser/reverb for cinematic space."""
    n = len(stereo)
    out = stereo.copy()
    taps = [(0.029, 0.55), (0.053, 0.42), (0.089, 0.31), (0.137, 0.22), (0.193, 0.14)]
    for idx, (delay_s, gain) in enumerate(taps):
        d = int(delay_s * SR)
        if d >= n:
            continue
        g = gain * decay * wet
        # Cross-feed channels on alternating taps for stereo width
        if idx % 2 == 0:
            out[d:, 0] += stereo[:-d, 0] * g
            out[d:, 1] += stereo[:-d, 1] * g
        else:
            out[d:, 0] += stereo[:-d, 1] * g
            out[d:, 1] += stereo[:-d, 0] * g
    return out


# ---------------------------------------------------------------------------
# Procedural SFX Library (14 Cinematic & Cartoon Foley Instruments)
# ---------------------------------------------------------------------------

SFX_CATALOG = {
    "whip-whoosh": "Stereo doppler whip-pan swoosh (left-to-right or right-to-left)",
    "impact-hit": "Layered cinema sub-boom + transient crack + stereo tail",
    "sub-drop": "Deep 115Hz->30Hz trailer bass drop",
    "blade-slash": "Anime metallic plasma katana swipe + high-voltage crackle",
    "electric-crackle": "High-voltage neon spark bursts",
    "rain-bed": "Atmospheric stereo rain ambience for rainy rooftop scenes",
    "embers-bed": "Subtle warm crackling sparks + airy low sheen",
    "portal-hum": "Deep swirling sci-fi dimensional rift drone + harmonic shimmer",
    "gravity-riser": "Cinematic tension riser sweeping upward into a cut",
    "cartoon-boing": "Classic 90s rubbery pitch-wobble spring boing",
    "cartoon-shock": "Exaggerated 90s comedy screech-sting + timpani thud",
    "rocket-blast": "Chunky retro cartoon jetpack ignition + roaring exhaust",
    "sparkle-chime": "Magical 90s arpeggiated bell twinkle",
    "vinyl-90s-bed": "Warm 1990s celluloid room tone + subtle tape flutter",
}


def synth_sfx(kind: str, duration: float, rng: np.random.Generator, pan: float = 0.0) -> np.ndarray:
    """Synthesize a stereo float32 SFX clip of shape (N, 2) normalized to safe headroom."""
    n = max(int(0.08 * SR), int(round(duration * SR)))
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float32)

    if kind == "whip-whoosh":
        # Layered noise sweep across stereo field + low chest swoosh
        noise = _pink_noise(n, rng)
        lo_band = _bandpass_fft(noise, 180, 900)
        hi_band = _bandpass_fft(noise, 900, 4800)
        bell = np.maximum(0.0, np.sin(np.pi * (t / duration))) ** 1.7
        # Low-to-high-to-low presence curve
        hi_curve = np.maximum(0.0, np.sin(np.pi * np.clip((t / duration - 0.15) / 0.7, 0.0, 1.0))) ** 2
        tone = np.sin(2.0 * np.pi * (160.0 * t + 220.0 * (t ** 2) / max(0.1, duration))) * 0.25
        mono = (lo_band * 0.75 + hi_band * 0.65 * hi_curve + tone) * bell
        p_from = -0.85 if pan >= 0 else 0.85
        p_to = 0.85 if pan >= 0 else -0.85
        return _simple_reverb(_pan_sweep_stereo(mono, p_from, p_to), decay=0.3, wet=0.22)

    if kind == "impact-hit":
        # Punchy cinema hit: fast pitch-drop sub + crisp noise crack + mid thump
        freq = 155.0 * np.exp(-t * 9.5) + 34.0
        phase = 2.0 * np.pi * np.cumsum(freq) / SR
        sub = np.sin(phase) * np.exp(-t * 4.2)
        crack = _bandpass_fft(rng.standard_normal(n).astype(np.float32), 600, 6500) * np.exp(-t * 24.0)
        mid = np.sin(2.0 * np.pi * 88.0 * t) * np.exp(-t * 11.0)
        mono = np.tanh((sub * 1.15 + mid * 0.55 + crack * 0.95) * 1.35)
        mono *= _envelope(n, attack=0.002, release=min(0.35, duration * 0.45))
        return _simple_reverb(_pan_stereo(mono, pan), decay=0.55, wet=0.32)

    if kind == "sub-drop":
        freq = 120.0 * np.exp(-t * 2.4) + 28.0
        phase = 2.0 * np.pi * np.cumsum(freq) / SR
        sub = np.sin(phase) + 0.22 * np.sin(phase * 2.0)
        mono = np.tanh(sub * 1.2) * _envelope(n, attack=0.01, release=duration * 0.75)
        return _pan_stereo(mono * 0.9, pan)

    if kind == "blade-slash":
        # Anime metallic plasma katana swing: high metallic FM shimmer + razor air swipe
        sweep_f = 2400.0 * np.exp(-t * 4.5) + 420.0
        mod = np.sin(2.0 * np.pi * (sweep_f * 1.618) * t) * 2.8
        metal = np.sin(2.0 * np.pi * np.cumsum(sweep_f) / SR + mod) * np.exp(-t * 5.8)
        air = _bandpass_fft(rng.standard_normal(n).astype(np.float32), 1400, 8500) * (np.maximum(0.0, np.sin(np.pi * t / duration)) ** 1.4)
        zap = np.sin(2.0 * np.pi * (950.0 + 1800.0 * np.exp(-t * 14.0)) * t) * np.exp(-t * 9.0) * 0.45
        mono = np.tanh((metal * 0.55 + air * 0.8 + zap) * 1.2) * _envelope(n, attack=0.005, release=duration * 0.4)
        return _simple_reverb(_pan_sweep_stereo(mono, -0.7, 0.7), decay=0.45, wet=0.28)

    if kind == "electric-crackle":
        mono = np.zeros(n, dtype=np.float32)
        bursts = max(4, int(duration * 14))
        for _ in range(bursts):
            pos = int(rng.integers(0, max(1, n - int(0.05 * SR))))
            blen = int(rng.uniform(0.008, 0.035) * SR)
            end = min(n, pos + blen)
            chunk = rng.standard_normal(end - pos).astype(np.float32)
            chunk = _bandpass_fft(chunk, 1800, 9500) * np.exp(-np.linspace(0, 5, end - pos, dtype=np.float32))
            mono[pos:end] += chunk * float(rng.uniform(0.4, 1.0))
        mono *= _envelope(n, attack=0.01, release=0.08)
        return _pan_stereo(np.clip(mono, -1.0, 1.0) * 0.7, pan)

    if kind == "rain-bed":
        l = _bandpass_fft(_pink_noise(n, rng), 350, 7500)
        r = _bandpass_fft(_pink_noise(n, rng), 350, 7500)
        # Gentle rain swell modulation
        swell = 0.82 + 0.18 * np.sin(2.0 * np.pi * 0.35 * t)
        env = _envelope(n, attack=0.18, release=0.25)
        stereo = np.stack([l * swell * env, r * swell * env], axis=-1)
        return stereo * 0.34

    if kind == "embers-bed":
        bed = _bandpass_fft(_pink_noise(n, rng), 120, 1200) * 0.18
        ticks = np.zeros(n, dtype=np.float32)
        for _ in range(max(6, int(duration * 12))):
            pos = int(rng.integers(0, max(1, n - 400)))
            tl = int(rng.integers(90, 320))
            end = min(n, pos + tl)
            burst = rng.standard_normal(end - pos).astype(np.float32) * np.exp(-np.linspace(0, 7, end - pos))
            ticks[pos:end] += _bandpass_fft(burst, 2200, 9000) * float(rng.uniform(0.15, 0.45))
        env = _envelope(n, attack=0.15, release=0.25)
        return _simple_reverb(_pan_stereo((bed + ticks) * env, pan), decay=0.35, wet=0.25)

    if kind == "portal-hum":
        # Deep swirling detuned fifths + resonant shimmer
        f0 = 65.41  # C2
        l_osc = (
            np.sin(2.0 * np.pi * f0 * t) * 0.55
            + np.sin(2.0 * np.pi * (f0 * 1.503) * t) * 0.30
            + np.sin(2.0 * np.pi * (f0 * 3.01) * t + 0.5 * np.sin(2.0 * np.pi * 1.4 * t)) * 0.18
        )
        r_osc = (
            np.sin(2.0 * np.pi * (f0 * 1.004) * t) * 0.55
            + np.sin(2.0 * np.pi * (f0 * 1.497) * t) * 0.30
            + np.sin(2.0 * np.pi * (f0 * 2.99) * t + 0.5 * np.sin(2.0 * np.pi * 1.6 * t)) * 0.18
        )
        lfo = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.85 * t)
        env = _envelope(n, attack=0.2, release=0.3)
        stereo = np.stack([l_osc * lfo * env, r_osc * lfo * env], axis=-1).astype(np.float32)
        return _simple_reverb(stereo * 0.65, decay=0.55, wet=0.35)

    if kind == "gravity-riser":
        # Sweeping rising pitch + swelling filtered noise into peak cut
        prog = t / max(0.05, duration)
        freq = 90.0 * (2.0 ** (prog * 3.1))
        tone = np.sin(2.0 * np.pi * np.cumsum(freq) / SR) * 0.45
        noise = _bandpass_fft(_pink_noise(n, rng), 300, 5200) * 0.6
        swell = (prog ** 2.1) * _envelope(n, attack=0.08, release=0.05)
        mono = np.tanh((tone + noise) * swell * 1.5)
        return _simple_reverb(_pan_stereo(mono, pan), decay=0.45, wet=0.3)

    if kind == "cartoon-boing":
        # Classic 90s springy vibrato pitch bend
        base = 210.0 + 180.0 * (1.0 - np.exp(-t * 8.0))
        vib = 55.0 * np.sin(2.0 * np.pi * 18.0 * t) * np.exp(-t * 2.8)
        phase = 2.0 * np.pi * np.cumsum(base + vib) / SR
        mono = (np.sin(phase) + 0.35 * np.sin(phase * 2.0)) * np.exp(-t * 3.2)
        mono *= _envelope(n, attack=0.004, release=0.1)
        return _pan_stereo(mono * 0.85, pan)

    if kind == "cartoon-shock":
        # Comic 90s rapid slide-up whistle + dissonant brassy sting
        f1 = 520.0 + 1450.0 * np.clip(t / max(0.08, duration * 0.45), 0.0, 1.0) ** 1.4
        whistle = np.sin(2.0 * np.pi * np.cumsum(f1) / SR) * np.exp(-t * 4.5) * 0.65
        # Short comic tritone horn honk
        horn = (np.tanh(2.5 * np.sin(2.0 * np.pi * 311.0 * t)) + np.tanh(2.5 * np.sin(2.0 * np.pi * 440.0 * t))) * 0.25
        horn *= np.exp(-t * 6.0)
        mono = (whistle + horn) * _envelope(n, attack=0.004, release=0.12)
        return _pan_stereo(mono * 0.85, pan)

    if kind == "rocket-blast":
        # Chunky retro jetpack ignition pop + sustained rumbling thruster roar
        roar = _bandpass_fft(_pink_noise(n, rng), 90, 2600)
        sputter = 0.72 + 0.28 * np.sin(2.0 * np.pi * 24.0 * t)
        pop = np.sin(2.0 * np.pi * (140.0 * np.exp(-t * 14.0) + 45.0) * t) * np.exp(-t * 6.0)
        mono = np.tanh((roar * sputter * 1.1 + pop * 0.9) * 1.3) * _envelope(n, attack=0.015, release=0.22)
        return _simple_reverb(_pan_stereo(mono * 0.85, pan), decay=0.35, wet=0.2)

    if kind == "sparkle-chime":
        # Bright 90s cartoon ascending pentatonic bell glissando
        notes = [1046.5, 1318.5, 1568.0, 2093.0, 2637.0]
        mono = np.zeros(n, dtype=np.float32)
        step = max(1, int(0.055 * SR))
        for idx, nf in enumerate(notes):
            start = idx * step
            if start >= n:
                break
            nt = np.arange(n - start, dtype=np.float32) / SR
            bell = (np.sin(2.0 * np.pi * nf * nt) + 0.3 * np.sin(2.0 * np.pi * nf * 2.0 * nt)) * np.exp(-nt * 7.5)
            mono[start:] += bell * 0.35
        mono *= _envelope(n, attack=0.004, release=0.15)
        return _simple_reverb(_pan_stereo(mono, pan), decay=0.5, wet=0.35)

    if kind == "vinyl-90s-bed":
        hiss = _bandpass_fft(_pink_noise(n, rng), 500, 4200) * 0.08
        warm = np.sin(2.0 * np.pi * 60.0 * t) * 0.02
        return _pan_stereo((hiss + warm) * _envelope(n, attack=0.1, release=0.15), 0.0)

    raise ValueError(f"Unknown SFX kind: {kind!r}. Valid kinds: {', '.join(sorted(SFX_CATALOG))}")


# ---------------------------------------------------------------------------
# Procedural Backing Music Stems (Genre Beds)
# ---------------------------------------------------------------------------

BED_CATALOG = {
    "none": "No background music bed (SFX & ambience only)",
    "cyberpunk-pulse": "Driving 128 BPM dark synthwave bass pulse + airy fifths pad",
    "cartoon-90s-funk": "Upbeat 136 BPM bouncy 90s Saturday-morning synth-bass & brassy stabs",
    "imax-drone": "Epic Hans-Zimmer-style deep C-minor brass/sub drone + shimmering high strings",
}


def synth_music_bed(style: str, total_dur: float, rng: np.random.Generator) -> np.ndarray:
    n = max(SR, int(round(total_dur * SR)))
    if style == "none":
        return np.zeros((n, 2), dtype=np.float32)

    t = np.linspace(0.0, total_dur, n, endpoint=False, dtype=np.float32)

    if style == "cyberpunk-pulse":
        # 128 BPM 16th-note dark synth bass progression (A1 -> F1 -> G1 -> E1)
        bpm = 128.0
        step_dur = 60.0 / bpm / 2.0  # 8th-note driving bass
        notes = [55.0, 55.0, 55.0, 65.41, 43.65, 43.65, 49.0, 41.2]
        bass = np.zeros(n, dtype=np.float32)
        kick = np.zeros(n, dtype=np.float32)
        n_steps = int(math.ceil(total_dur / step_dur))
        for si in range(n_steps):
            s0 = int(si * step_dur * SR)
            s1 = min(n, int((si + 1) * step_dur * SR))
            if s0 >= n:
                break
            lt = np.arange(s1 - s0, dtype=np.float32) / SR
            f = notes[si % len(notes)]
            # Punchy analog saw-ish pulse
            osc = np.tanh(2.2 * np.sin(2.0 * np.pi * f * lt) + 0.9 * np.sin(4.0 * np.pi * f * lt))
            bass[s0:s1] += osc * np.exp(-lt * 6.5) * 0.45
            if si % 2 == 0:
                kf = 125.0 * np.exp(-lt * 22.0) + 42.0
                kick[s0:s1] += np.sin(2.0 * np.pi * np.cumsum(kf) / SR) * np.exp(-lt * 10.0) * 0.55

        # Wide dark cyberpunk pad (A3 + E4)
        pad_l = (np.sin(2.0 * np.pi * 220.0 * t) + 0.6 * np.sin(2.0 * np.pi * 329.63 * t)) * 0.14
        pad_r = (np.sin(2.0 * np.pi * 220.9 * t) + 0.6 * np.sin(2.0 * np.pi * 328.9 * t)) * 0.14
        env = _envelope(n, attack=0.12, release=0.35)
        stereo = np.stack([(bass + kick + pad_l) * env, (bass + kick + pad_r) * env], axis=-1)
        return _simple_reverb(stereo * 0.55, decay=0.4, wet=0.22)

    if style == "cartoon-90s-funk":
        # Upbeat 136 BPM playful walking bass + staccato 90s horn/organ chords
        bpm = 136.0
        beat = 60.0 / bpm
        walk = [130.81, 164.81, 196.0, 220.0, 196.0, 164.81, 146.83, 196.0]
        mono = np.zeros(n, dtype=np.float32)
        n_beats = int(math.ceil(total_dur / (beat * 0.5)))
        for bi in range(n_beats):
            s0 = int(bi * beat * 0.5 * SR)
            s1 = min(n, int((bi + 1) * beat * 0.5 * SR))
            if s0 >= n:
                break
            lt = np.arange(s1 - s0, dtype=np.float32) / SR
            f = walk[bi % len(walk)]
            pluck = (np.sin(2.0 * np.pi * f * lt) + 0.45 * np.sin(4.0 * np.pi * f * lt)) * np.exp(-lt * 7.5)
            mono[s0:s1] += pluck * 0.48
            # Off-beat cheerful chord stab
            if bi % 2 == 1:
                chord = (
                    np.sin(2.0 * np.pi * 523.25 * lt)
                    + np.sin(2.0 * np.pi * 659.25 * lt)
                    + np.sin(2.0 * np.pi * 783.99 * lt)
                ) * 0.14 * np.exp(-lt * 12.0)
                mono[s0:s1] += chord
            # Light snare brush on beats 2 & 4
            if bi % 4 == 2:
                sn = _bandpass_fft(rng.standard_normal(s1 - s0).astype(np.float32), 1100, 6500) * np.exp(-lt * 16.0)
                mono[s0:s1] += sn * 0.25
        mono *= _envelope(n, attack=0.05, release=0.25)
        return _simple_reverb(_pan_stereo(mono * 0.6, 0.0), decay=0.25, wet=0.16)

    if style == "imax-drone":
        # Swelling Hans-Zimmer-style C-minor brass drone + eerie high fifths
        swell = 0.55 + 0.45 * np.sin(np.pi * t / max(0.1, total_dur))
        braam_l = (
            np.tanh(1.8 * np.sin(2.0 * np.pi * 65.41 * t)) * 0.42
            + np.sin(2.0 * np.pi * 130.81 * t) * 0.26
            + np.sin(2.0 * np.pi * 196.0 * t) * 0.18
            + np.sin(2.0 * np.pi * 622.25 * t) * 0.08 * swell
        )
        braam_r = (
            np.tanh(1.8 * np.sin(2.0 * np.pi * 65.65 * t)) * 0.42
            + np.sin(2.0 * np.pi * 130.45 * t) * 0.26
            + np.sin(2.0 * np.pi * 196.45 * t) * 0.18
            + np.sin(2.0 * np.pi * 620.8 * t) * 0.08 * swell
        )
        env = _envelope(n, attack=0.3, release=0.45)
        stereo = np.stack([braam_l * swell * env, braam_r * swell * env], axis=-1).astype(np.float32)
        return _simple_reverb(stereo * 0.62, decay=0.65, wet=0.4)

    raise ValueError(f"Unknown bed style: {style!r}. Valid styles: {', '.join(sorted(BED_CATALOG))}")


# ---------------------------------------------------------------------------
# Auto-Cue Mapping from `nano-banana-video` Storyboard JSON
# ---------------------------------------------------------------------------

def build_cues_from_storyboard(sb: dict, bed_override: str = "") -> dict:
    """Inspect a nano-banana-video storyboard.json and generate synced SFX + music cues."""
    fps = int(sb.get("fps", 24))
    shots = sb.get("shots", [])
    cues: List[dict] = []

    all_fx = {fx for sh in shots for fx in sh.get("fx", [])}
    if bed_override:
        bed = bed_override
    elif "grain90s" in all_fx or "stars" in all_fx:
        bed = "cartoon-90s-funk"
    elif "rain" in all_fx or "speedlines" in all_fx:
        bed = "cyberpunk-pulse"
    else:
        bed = "imax-drone"

    cur_t = 0.0
    for idx, sh in enumerate(shots):
        dur = float(sh.get("duration", 1.2))
        fx = set(sh.get("fx", []))
        cam = sh.get("camera", "dolly-in")
        trans = sh.get("transition", "cut")

        # Continuous shot ambience
        if "rain" in fx:
            cues.append({"time": round(cur_t, 3), "sfx": "rain-bed", "duration": round(dur + 0.15, 3), "gain": 0.65})
        if "embers" in fx and "rain" not in fx:
            cues.append({"time": round(cur_t, 3), "sfx": "portal-hum", "duration": round(dur + 0.2, 3), "gain": 0.55})
        elif "embers" in fx:
            cues.append({"time": round(cur_t, 3), "sfx": "embers-bed", "duration": round(dur, 3), "gain": 0.55})
        if "grain90s" in fx and idx == 0:
            cues.append({"time": 0.0, "sfx": "vinyl-90s-bed", "duration": round(sum(float(s.get("duration", 1.2)) for s in shots), 3), "gain": 0.5})

        # Action / impact SFX
        if "flash" in fx:
            cues.append({"time": round(cur_t, 3), "sfx": "impact-hit", "duration": 0.75, "gain": 0.95})
        if "speedlines" in fx:
            if "grain90s" in fx:
                cues.append({"time": round(cur_t + 0.04, 3), "sfx": "rocket-blast", "duration": round(min(1.1, dur), 3), "gain": 0.85})
            else:
                cues.append({"time": round(cur_t + 0.04, 3), "sfx": "blade-slash", "duration": 0.65, "gain": 0.92})
        if "chromatic" in fx and "speedlines" not in fx:
            cues.append({"time": round(cur_t + 0.05, 3), "sfx": "electric-crackle", "duration": 0.55, "gain": 0.7})
        if "shake" in fx and "grain90s" in fx and "speedlines" not in fx:
            cues.append({"time": round(cur_t + 0.03, 3), "sfx": "cartoon-shock", "duration": 0.65, "gain": 0.85})
        if "stars" in fx:
            cues.append({"time": round(cur_t + 0.15, 3), "sfx": "sparkle-chime", "duration": 0.65, "gain": 0.72, "pan": 0.25 if idx % 2 == 0 else -0.25})
        if cam == "dolly-in" and idx == 0 and bed == "imax-drone":
            cues.append({"time": round(cur_t + 0.1, 3), "sfx": "gravity-riser", "duration": round(max(0.5, dur - 0.15), 3), "gain": 0.78})
        if cam == "dolly-out" and idx == len(shots) - 1 and bed != "cartoon-90s-funk":
            cues.append({"time": round(cur_t, 3), "sfx": "sub-drop", "duration": 1.1, "gain": 0.85})

        # Account for overlap on transitions (matches nb3_video.py cinema logic)
        overlap_s = 0.0
        if idx < len(shots) - 1:
            if trans in ("whip-left", "whip-right", "whip-up"):
                overlap_s = 4.0 / fps
                pan_dir = -1.0 if trans == "whip-left" else 1.0
                cues.append({"time": round(max(0.0, cur_t + dur - overlap_s - 0.12), 3), "sfx": "whip-whoosh", "duration": 0.42, "gain": 0.92, "pan": pan_dir})
            elif trans == "flash":
                cues.append({"time": round(max(0.0, cur_t + dur - 0.08), 3), "sfx": "impact-hit", "duration": 0.7, "gain": 0.9})
            elif trans == "crossfade":
                overlap_s = 6.0 / fps

        cur_t += max(0.1, dur - overlap_s)

    cues.sort(key=lambda c: (c["time"], c["sfx"]))
    return {
        "title": sb.get("title", "Untitled Short"),
        "duration": round(cur_t, 3),
        "bed": bed,
        "bed_gain": 0.48,
        "duck_amount": 0.55,
        "seed": 42,
        "cues": cues,
    }


def mix_cues(cue_sheet: dict) -> Tuple[np.ndarray, float]:
    """Synthesize and mix the full stereo master track from a cue sheet."""
    total_dur = float(cue_sheet.get("duration", 4.0))
    cues = cue_sheet.get("cues", [])
    for c in cues:
        total_dur = max(total_dur, float(c["time"]) + float(c.get("duration", 0.5)))

    n_total = max(SR, int(round(total_dur * SR)))
    rng = np.random.default_rng(int(cue_sheet.get("seed", 42)))

    bed_style = cue_sheet.get("bed", "none")
    bed_gain = float(cue_sheet.get("bed_gain", 0.48))
    duck_amount = float(cue_sheet.get("duck_amount", 0.55))

    bed = synth_music_bed(bed_style, total_dur, rng) * bed_gain
    sfx_bus = np.zeros((n_total, 2), dtype=np.float32)
    duck_env = np.ones(n_total, dtype=np.float32)

    ambience_kinds = {"rain-bed", "embers-bed", "portal-hum", "vinyl-90s-bed"}

    for c in cues:
        kind = c["sfx"]
        start_s = max(0.0, float(c["time"]))
        dur = float(c.get("duration", 0.6))
        gain = float(c.get("gain", 0.85))
        pan = float(c.get("pan", 0.0))

        clip = synth_sfx(kind, dur, rng, pan=pan) * gain
        i0 = int(round(start_s * SR))
        i1 = min(n_total, i0 + len(clip))
        if i0 < n_total and i1 > i0:
            sfx_bus[i0:i1] += clip[: i1 - i0]
            if kind not in ambience_kinds and duck_amount > 0:
                # Smooth sidechain duck on music bed during foreground hits/whooshes
                dl = i1 - i0
                dip = 1.0 - duck_amount * (np.maximum(0.0, np.sin(np.pi * np.linspace(0, 1, dl, dtype=np.float32))) ** 0.7)
                duck_env[i0:i1] = np.minimum(duck_env[i0:i1], dip)

    mix = bed * duck_env[:, None] + sfx_bus
    # Gentle soft-clipping limiter to -1 dBFS (~0.89)
    peak = float(np.max(np.abs(mix))) + 1e-7
    if peak > 0.85:
        mix = np.tanh(mix / peak * 1.15) * 0.88
    else:
        mix = mix * min(1.4, 0.88 / peak)
    return mix.astype(np.float32), n_total / SR


def write_wav(path: Path, stereo: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def render_timeline_preview(stereo: np.ndarray, cue_sheet: dict, out_png: Path) -> None:
    """Render a crisp dark-mode studio waveform + color-coded SFX cue-timeline PNG."""
    if Image is None:
        raise RuntimeError("Pillow is required for --preview-png. Install: pip install pillow")

    w, h = 960, 320
    im = Image.new("RGB", (w, h), (15, 20, 32))
    draw = ImageDraw.Draw(im)

    title = cue_sheet.get("title", "Short Film Mix")
    bed = cue_sheet.get("bed", "none")
    total_dur = len(stereo) / SR
    cues = cue_sheet.get("cues", [])

    # Header bar
    draw.rectangle([0, 0, w, 40], fill=(22, 29, 46))
    draw.text((16, 13), f"{title}   |   Bed: {bed}   |   {total_dur:.2f}s @ 48 kHz Stereo   |   {len(cues)} synced cues", fill=(230, 238, 252))

    # Waveform panel
    wf_top, wf_bot = 52, 166
    wf_mid = (wf_top + wf_bot) // 2
    wf_amp = (wf_bot - wf_top) // 2 - 6
    draw.rectangle([16, wf_top, w - 16, wf_bot], fill=(19, 25, 40), outline=(42, 54, 80))
    draw.line([(16, wf_mid), (w - 16, wf_mid)], fill=(45, 60, 90), width=1)

    mono = np.mean(stereo, axis=1)
    plot_w = w - 32
    bins = np.array_split(mono, plot_w)
    for x_i, chunk in enumerate(bins):
        if len(chunk) == 0:
            continue
        p_max = float(np.max(np.abs(chunk)))
        bar_h = max(1, int(p_max * wf_amp))
        x = 16 + x_i
        # Gradient from cyan to amber on loud impact peaks
        col = (56, 189, 248) if p_max < 0.62 else (251, 191, 36)
        draw.line([(x, wf_mid - bar_h), (x, wf_mid + bar_h)], fill=col, width=1)

    # Cue lanes
    lane_top = 180
    lane_h = 22
    palette = [
        (56, 189, 248),   # cyan
        (244, 114, 182),  # pink
        (251, 191, 36),   # amber
        (52, 211, 153),   # emerald
        (167, 139, 250),  # violet
    ]
    kind_colors: Dict[str, Tuple[int, int, int]] = {}
    lanes_end: List[float] = []

    for c in cues:
        t0 = float(c["time"])
        dur = float(c.get("duration", 0.5))
        kind = c["sfx"]
        if kind not in kind_colors:
            kind_colors[kind] = palette[len(kind_colors) % len(palette)]
        # Pack into first available lane (max 5 visible lanes)
        lane_idx = 0
        for li, end_t in enumerate(lanes_end):
            if t0 >= end_t + 0.05:
                lane_idx = li
                lanes_end[li] = t0 + dur
                break
        else:
            if len(lanes_end) < 5:
                lane_idx = len(lanes_end)
                lanes_end.append(t0 + dur)
            else:
                lane_idx = len(cues) % 5
                lanes_end[lane_idx] = t0 + dur

        x0 = 16 + int((t0 / max(0.01, total_dur)) * plot_w)
        x1 = min(w - 16, max(x0 + 42, 16 + int(((t0 + dur) / max(0.01, total_dur)) * plot_w)))
        y0 = lane_top + lane_idx * (lane_h + 4)
        col = kind_colors[kind]
        fill_col = (col[0] // 3, col[1] // 3, col[2] // 3)
        draw.rectangle([x0, y0, x1, y0 + lane_h], fill=fill_col, outline=col, width=1)
        draw.text((x0 + 5, y0 + 5), f"{kind} @{t0:.1f}s"[: max(6, (x1 - x0) // 6)], fill=(240, 246, 255))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_png, "PNG")


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def cmd_doctor(_args: argparse.Namespace) -> None:
    checks = [
        ("python", True, sys.version.split()[0]),
        ("numpy", True, np.__version__),
        ("Pillow", Image is not None, getattr(__import__("PIL"), "__version__", "missing") if Image else "pip install pillow"),
        ("ffmpeg", shutil.which("ffmpeg") is not None, shutil.which("ffmpeg") or "brew install ffmpeg"),
        ("ffprobe", shutil.which("ffprobe") is not None, shutil.which("ffprobe") or "brew install ffmpeg"),
    ]
    print("short-film-sfx doctor:")
    ok_all = True
    for name, ok, detail in checks:
        print(f"  [{'OK  ' if ok else 'FAIL'}] {name:<10} {detail}")
        if not ok:
            ok_all = False
    if not ok_all:
        sys.exit(1)


def cmd_catalog(_args: argparse.Namespace) -> None:
    print("SFX Instruments:")
    for k, v in SFX_CATALOG.items():
        print(f"  - {k:<18} {v}")
    print("\nMusic Backing Beds:")
    for k, v in BED_CATALOG.items():
        print(f"  - {k:<18} {v}")


def cmd_auto_cue(args: argparse.Namespace) -> None:
    sb = json.loads(Path(args.storyboard).expanduser().resolve().read_text(encoding="utf-8"))
    cue_sheet = build_cues_from_storyboard(sb, bed_override=args.bed)
    out = Path(args.output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cue_sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Generated {len(cue_sheet['cues'])} synced SFX cues (bed={cue_sheet['bed']}, {cue_sheet['duration']}s) -> {out}")


def cmd_render(args: argparse.Namespace) -> None:
    inp = Path(args.input).expanduser().resolve()
    data = json.loads(inp.read_text(encoding="utf-8"))

    # Accept EITHER a cues.json OR a raw nano-banana-video storyboard.json directly!
    if "shots" in data and "cues" not in data:
        cue_sheet = build_cues_from_storyboard(data, bed_override=args.bed)
    else:
        cue_sheet = data
        if args.bed:
            cue_sheet["bed"] = args.bed

    stereo, dur = mix_cues(cue_sheet)
    out_wav = Path(args.wav).expanduser().resolve() if args.wav else None

    with tempfile.TemporaryDirectory(prefix="sfx_studio_") as tmp:
        wav_path = out_wav or (Path(tmp) / "master.wav")
        write_wav(wav_path, stereo)

        if args.preview_png:
            p_png = Path(args.preview_png).expanduser().resolve()
            render_timeline_preview(stereo, cue_sheet, p_png)
            print(f"Saved waveform & cue timeline PNG -> {p_png}")

        if args.video:
            vid_in = Path(args.video).expanduser().resolve()
            vid_out = Path(args.output).expanduser().resolve()
            vid_out.parent.mkdir(parents=True, exist_ok=True)
            cmd = [
                "ffmpeg", "-y",
                "-i", str(vid_in),
                "-i", str(wav_path),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", str(SR),
                "-shortest", "-movflags", "+faststart",
                str(vid_out),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print("FFmpeg mux error:\n" + res.stderr, file=sys.stderr)
                sys.exit(res.returncode)
            print(f"Muxed {dur:.2f}s stereo AAC soundtrack onto video -> {vid_out}")
        elif out_wav:
            print(f"Rendered {dur:.2f}s stereo WAV (48 kHz) -> {out_wav}")
        else:
            print("ERROR: Specify --wav <out.wav> and/or --video <in.mp4> -o <out.mp4>.", file=sys.stderr)
            sys.exit(2)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Procedural Foley & sound design CLI for AI short films.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Check local Python, numpy, Pillow, and ffmpeg")
    p_doc.set_defaults(func=cmd_doctor)

    p_cat = sub.add_parser("catalog", help="List available SFX instruments and genre music beds")
    p_cat.set_defaults(func=cmd_catalog)

    p_ac = sub.add_parser("auto-cue", help="Generate editable cues.json from a nano-banana-video storyboard.json")
    p_ac.add_argument("storyboard")
    p_ac.add_argument("-o", "--output", required=True)
    p_ac.add_argument("--bed", default="", help="Override auto-selected music bed")
    p_ac.set_defaults(func=cmd_auto_cue)

    p_ren = sub.add_parser("render", help="Synthesize stereo SFX mix, preview waveform, and optionally mux onto MP4")
    p_ren.add_argument("input", help="Path to cues.json OR directly to a nano-banana-video storyboard.json")
    p_ren.add_argument("--wav", default="", help="Output 48 kHz stereo WAV path")
    p_ren.add_argument("--video", default="", help="Input silent MP4 to mux soundtrack onto")
    p_ren.add_argument("-o", "--output", default="", help="Output MP4 with mastered stereo AAC audio")
    p_ren.add_argument("--bed", default="", help="Override music bed style")
    p_ren.add_argument("--preview-png", default="", help="Render visual waveform + synced cue timeline PNG")
    p_ren.set_defaults(func=cmd_render)

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
