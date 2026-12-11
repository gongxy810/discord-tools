"""Synthesize the default new-message sound: assets/sounds/notify_wechat.wav.

A soft, short "double tap / water drop" in the spirit of a chat-app message tone (an original
synthesis, not a copy of any recording): two rounded sine notes a fourth apart, each with
a smooth raised-cosine attack, an exponential decay and a touch of 2nd harmonic. About
0.28 s, 44.1 kHz, 16-bit mono, peak at -6 dBFS, silent at both ends (no clicks).

Standard library only (wave, math, struct). Run:  python tools/generate_notify_sound.py
"""
import math
import os
import struct
import wave

RATE = 44100
DURATION = 0.28
PEAK = 0.5          # -6 dBFS
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "assets", "sounds", "notify_wechat.wav")

# (start s, frequency Hz, level, decay time constant s)
NOTES = [
    (0.000, 1318.5, 1.00, 0.040),   # E6: the first tap
    (0.085, 1760.0, 0.85, 0.055),   # A6: the brighter second drop
]
ATTACK = 0.004
FADE_OUT = 0.030


def note_sample(t, freq, decay):
    if t < 0:
        return 0.0
    attack = 0.5 - 0.5 * math.cos(math.pi * min(1.0, t / ATTACK))      # raised cosine
    envelope = attack * math.exp(-t / decay)
    # slight downward pitch glide gives the "drop" feel
    phase = 2 * math.pi * freq * (t - 0.6 * t * t)
    return envelope * (math.sin(phase) + 0.18 * math.sin(2 * phase))


def samples():
    total = int(RATE * DURATION)
    raw = []
    for i in range(total):
        t = i / RATE
        value = sum(level * note_sample(t - start, freq, decay) for start, freq, level, decay in NOTES)
        remaining = DURATION - t
        if remaining < FADE_OUT:                                         # land exactly on silence
            value *= 0.5 - 0.5 * math.cos(math.pi * remaining / FADE_OUT)
        raw.append(value)
    peak = max(abs(v) for v in raw) or 1.0
    return [v / peak * PEAK for v in raw]


def write(path=OUT):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    frames = b"".join(struct.pack("<h", int(round(v * 32767))) for v in samples())
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(frames)
    return path


if __name__ == "__main__":
    print(write())
