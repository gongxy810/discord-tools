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
    # 积木: wooden marimba knock — inharmonic 4x / 9.9x partials that die fast
    "blocks": (0.34, [
        (0.000, 784.0, 1.00, 0.070, 0.002, [(1, 1, 1), (3.98, 0.30, 0.25), (9.9, 0.10, 0.12)], 0.0),
        (0.110, 1046.5, 0.90, 0.085, 0.002, [(1, 1, 1), (3.98, 0.30, 0.25), (9.9, 0.10, 0.12)], 0.0),
    ]),
    # 可爱: bubbly drops whose pitch slides upward
    "cute": (0.32, [
        (0.000, 900.0, 1.00, 0.040, 0.003, SINE, 2.6),
        (0.100, 1250.0, 0.90, 0.055, 0.003, SINE, 2.6),
    ]),
    # 空灵: clear chime with bell partials and a long airy tail
    "ethereal": (0.45, [
        (0.000, 1567.98, 1.00, 0.140, 0.006, [(1, 1, 1), (2.76, 0.35, 0.5), (5.4, 0.15, 0.3)], 0.0),
        (0.060, 2349.3, 0.45, 0.120, 0.006, [(1, 1, 1), (2.76, 0.25, 0.5)], 0.0),
    ]),
    # 俏皮: two short bouncy hops
    "playful": (0.24, [
        (0.000, 1046.5, 1.00, 0.026, 0.002, [(1, 1, 1), (2, 0.25, 0.5)], 0.8),
        (0.075, 1396.9, 0.95, 0.034, 0.002, [(1, 1, 1), (2, 0.25, 0.5)], 0.8),
    ]),
    # 清脆: very high crisp glass / water-drop tick
    "crisp": (0.22, [
        (0.000, 2637.0, 1.00, 0.030, 0.0015, [(1, 1, 1), (2.4, 0.20, 0.4)], -0.3),
        (0.055, 3136.0, 0.70, 0.030, 0.0015, [(1, 1, 1), (2.4, 0.20, 0.4)], -0.3),
    ]),
    # 灵动: quick rising three-note arpeggio (C6 E6 G6)
    "lively": (0.34, [
        (0.000, 1046.5, 0.90, 0.040, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
        (0.065, 1318.5, 0.95, 0.045, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
        (0.130, 1568.0, 1.00, 0.070, 0.003, [(1, 1, 1), (2, 0.15, 0.6)], 0.0),
    ]),
    # 优雅: warm electric-piano dyad (A5 + C#6), tine-like partials, gentle attack
    "elegant": (0.42, [
        (0.000, 880.0, 1.00, 0.120, 0.008, [(1, 1, 1), (2, 0.30, 0.5), (3, 0.08, 0.3)], 0.0),
        (0.012, 1108.7, 0.75, 0.110, 0.008, [(1, 1, 1), (2, 0.25, 0.5), (3, 0.06, 0.3)], 0.0),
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
