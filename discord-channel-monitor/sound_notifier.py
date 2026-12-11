"""New-message sound: soft chat-style tone for live messages.

- Live messages only (history loading never rings); the window calls notify() from mark_unread.
- 1.5 s cooldown so a burst of messages rings once.
- Muted during quiet hours by default (sound_quiet_mute).
- QSoundEffect (async, volume) when QtMultimedia is available, else winsound (async).
- Silent under QT_QPA_PLATFORM=offscreen (tests / smoke test) or DM_SILENT=1.

Config keys: sound_enabled (True), sound_quiet_mute (True), sound_volume (0-100, 70),
sound_file ("" = the bundled default).
"""
from __future__ import annotations

import os
import time

from active_hours import is_active

DEFAULT_SOUND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "sounds", "notify_wechat.wav")
COOLDOWN_SECONDS = 1.5
DEFAULT_VOLUME = 70
DEFAULTS = {"sound_enabled": True, "sound_quiet_mute": True, "sound_volume": DEFAULT_VOLUME, "sound_file": ""}


def sound_settings(cfg: dict) -> dict:
    """The four sound keys with defaults applied and the volume clamped to 0-100."""
    out = {k: (cfg or {}).get(k, v) for k, v in DEFAULTS.items()}
    try:
        out["sound_volume"] = max(0, min(100, int(out["sound_volume"])))
    except (TypeError, ValueError):
        out["sound_volume"] = DEFAULT_VOLUME
    out["sound_enabled"] = bool(out["sound_enabled"])
    out["sound_quiet_mute"] = bool(out["sound_quiet_mute"])
    out["sound_file"] = str(out["sound_file"] or "")
    return out


def sound_path(cfg: dict) -> str:
    """Custom .wav when set and present, otherwise the bundled default."""
    custom = sound_settings(cfg)["sound_file"]
    if custom and custom.lower().endswith(".wav") and os.path.isfile(custom):
        return custom
    return DEFAULT_SOUND


def running_silent() -> bool:
    return os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen" or os.environ.get("DM_SILENT") == "1"


class QtSoundBackend:
    """QSoundEffect per file (loaded once, played asynchronously)."""

    def __init__(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtMultimedia import QSoundEffect
        self._QUrl, self._QSoundEffect = QUrl, QSoundEffect
        self._effects = {}

    def play(self, path: str, volume: float):
        effect = self._effects.get(path)
        if effect is None:
            effect = self._effects[path] = self._QSoundEffect()
            effect.setSource(self._QUrl.fromLocalFile(path))
        effect.setVolume(max(0.0, min(1.0, volume)))
        effect.play()


class WinsoundBackend:
    """Windows fallback (no volume control)."""

    def play(self, path: str, volume: float):
        import winsound
        if volume <= 0:
            return
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)


def default_backend():
    try:
        return QtSoundBackend()
    except Exception:            # QtMultimedia missing in this environment
        pass
    try:
        import winsound  # noqa: F401
        return WinsoundBackend()
    except ImportError:
        return None


class SoundNotifier:
    def __init__(self, backend=None, clock=time.monotonic, silent=None, cooldown=COOLDOWN_SECONDS):
        self.silent = running_silent() if silent is None else silent
        self._backend = backend
        self._backend_ready = backend is not None
        self.clock = clock
        self.cooldown = cooldown
        self._last = None

    @property
    def backend(self):
        if not self._backend_ready:
            self._backend_ready = True
            self._backend = None if self.silent else default_backend()
        return self._backend

    def should_play(self, cfg: dict, now=None) -> bool:
        """Enabled, and not muted by quiet hours (cooldown is checked separately)."""
        s = sound_settings(cfg)
        if not s["sound_enabled"] or s["sound_volume"] <= 0:
            return False
        if s["sound_quiet_mute"] and not is_active(cfg or {}, now):
            return False
        return True

    def in_cooldown(self) -> bool:
        return self._last is not None and self.clock() - self._last < self.cooldown

    def notify(self, cfg: dict, now=None) -> bool:
        """A live message arrived. True if the tone was triggered."""
        if not self.should_play(cfg, now) or self.in_cooldown():
            return False
        self._last = self.clock()
        return self._play(sound_path(cfg), sound_settings(cfg)["sound_volume"])

    def preview(self, cfg: dict) -> bool:
        """试听: plays once now, ignoring the switches, quiet hours and the cooldown."""
        return self._play(sound_path(cfg), sound_settings(cfg)["sound_volume"])

    def _play(self, path: str, volume_percent: int) -> bool:
        if self.silent or not os.path.isfile(path):
            return False
        backend = self.backend
        if backend is None:
            return False
        try:
            backend.play(path, volume_percent / 100.0)
            return True
        except Exception:
            return False
