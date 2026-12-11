"""Synthesize the 8 built-in alert tones into assets/sounds/wechat_<style>.wav.

Original synthesis in the spirit of chat-app message tones (not copies of any recording).
Every tone: 44.1 kHz, 16-bit mono, peak -6 dBFS, raised-cosine attack, natural exponential
decay and a cosine fade-out that lands exactly on silence (no clicks).

Standard library only (wave, math, struct). Run:  python tools/generate_notify_sounds.py
"""
import math
import os
import struct
import wave

RATE = 44100
PEAK = 0.5          # -6 dBFS
FADE_OUT = 0.030
SOUNDS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sounds")

# A note: (start s, freq Hz, level, decay s, attack s, partials [(ratio, level, decay factor)], glide)
#   glide: fractional pitch change per second (negative = droops like a drop, positive = rises).
SINE = [(1.0, 1.0, 1.0)]

STYLES = {
    # 默认: classic soft rounded double tone (fourth apart, slight droop)
    "default": (0.30, [
        (0.000, 1318.5, 1.00, 0.045, 0.004, [(1, 1, 1), (2, 0.18, 0.6)], -0.6),
        (0.090, 1760.0, 0.85, 0.060, 0.004, [(1, 1, 1), (2, 0.18, 0.6)], -0.6),
    ]),
    # Every other tone differs from "default" and from each other in register, rhythm
    # (note count / spacing), pitch contour and timbre, so they can be told apart by ear.
    # 积木: low wooden marimba knocks — same note twice, then a step down (3 notes, ~500 Hz)
    "blocks": (0.32, [
        (0.000, 523.25, 1.00, 0.040, 0.002, [(1, 1, 1), (3.98, 0.35, 0.25), (9.9, 0.12, 0.12)], 0.0),
        (0.085, 523.25, 0.90, 0.040, 0.002, [(1, 1, 1), (3.98, 0.35, 0.25), (9.9, 0.12, 0.12)], 0.0),
        (0.170, 392.00, 1.00, 0.060, 0.002, [(1, 1, 1), (3.98, 0.35, 0.25), (9.9, 0.12, 0.12)], 0.0),
    ]),
    # 可爱: one big upward "bloop" slide (pure sine, pitch nearly doubles) + a tiny high pip
    "cute": (0.30, [
        (0.000, 520.0, 1.00, 0.070, 0.004, SINE, 8.0),
        (0.150, 1600.0, 0.55, 0.030, 0.002, SINE, 0.0),
    ]),
    # 空灵: single soft-onset bell with a slow chorus shimmer (detuned pair) and a long tail
    "ethereal": (0.45, [
        (0.000, 2093.0, 1.00, 0.200, 0.015, [(1, 1, 1), (2.76, 0.25, 0.5)], 0.0),
        (0.000, 2099.0, 0.80, 0.200, 0.015, [(1, 1, 1)], 0.0),
    ]),
    # 俏皮: four staccato hops, down then up ("boing"), each drooping slightly
    "playful": (0.26, [
        (0.000, 1318.5, 1.00, 0.018, 0.002, [(1, 1, 1), (2, 0.30, 0.5)], -1.5),
        (0.050, 987.8, 0.95, 0.018, 0.002, [(1, 1, 1), (2, 0.30, 0.5)], -1.5),
        (0.100, 1318.5, 0.95, 0.018, 0.002, [(1, 1, 1), (2, 0.30, 0.5)], -1.5),
        (0.150, 1760.0, 1.00, 0.030, 0.002, [(1, 1, 1), (2, 0.30, 0.5)], -1.5),
    ]),
    # 清脆: one single, very short, very high glassy tick
    "crisp": (0.20, [
        (0.000, 3000.0, 1.00, 0.015, 0.0015, [(1, 1, 1), (2.4, 0.10, 0.4)], 0.0),
    ]),
    # 灵动: fast rising four-note arpeggio C6 E6 G6 C7
    "lively": (0.32, [
        (0.000, 1046.5, 0.85, 0.035, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
        (0.045, 1318.5, 0.90, 0.035, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
        (0.090, 1568.0, 0.95, 0.035, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
        (0.135, 2093.0, 1.00, 0.070, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
    ]),
    # 优雅: low warm strummed A-major triad (A4 C#5 E5), gentle attack, electric-piano partials
    "elegant": (0.45, [
        (0.000, 440.0, 1.00, 0.160, 0.012, [(1, 1, 1), (2, 0.30, 0.5), (3, 0.10, 0.3)], 0.0),
        (0.020, 554.4, 0.85, 0.150, 0.012, [(1, 1, 1), (2, 0.25, 0.5), (3, 0.08, 0.3)], 0.0),
        (0.040, 659.3, 0.80, 0.140, 0.012, [(1, 1, 1), (2, 0.20, 0.5), (3, 0.06, 0.3)], 0.0),
    ]),
}


def note_sample(t, freq, decay, attack, partials, glide):
    if t < 0:
        return 0.0
    rise = 0.5 - 0.5 * math.cos(math.pi * min(1.0, t / attack))         # raised cosine
    phase = 2 * math.pi * freq * (t + 0.5 * glide * t * t)
    value = 0.0
    for ratio, level, decay_factor in partials:
        value += level * math.exp(-t / (decay * decay_factor)) * math.sin(ratio * phase)
    return rise * value


def samples(style):
    duration, notes = STYLES[style]
    total = int(RATE * duration)
    raw = []
    for i in range(total):
        t = i / RATE
        value = sum(level * note_sample(t - start, freq, decay, attack, partials, glide)
                    for start, freq, level, decay, attack, partials, glide in notes)
        remaining = duration - t
        if remaining < FADE_OUT:                                         # land exactly on silence
            value *= 0.5 - 0.5 * math.cos(math.pi * remaining / FADE_OUT)
        raw.append(value)
    peak = max(abs(v) for v in raw) or 1.0
    return [v / peak * PEAK for v in raw]


def path_for(style, folder=SOUNDS_DIR):
    return os.path.join(folder, f"wechat_{style}.wav")


def write(style, path=None):
    path = path or path_for(style)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    frames = b"".join(struct.pack("<h", int(round(v * 32767))) for v in samples(style))
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(frames)
    return path


def write_all(folder=SOUNDS_DIR):
    return [write(style, path_for(style, folder)) for style in STYLES]


if __name__ == "__main__":
    for p in write_all():
        print(p)
