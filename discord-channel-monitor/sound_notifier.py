"""New-message sound: soft chat-style tone for live messages.

- Live messages only (history loading never rings); the window calls notify() from mark_unread.
- 1.5 s cooldown so a burst of messages rings once.
- Muted during quiet hours by default (sound_quiet_mute).
- QSoundEffect (async, volume) when QtMultimedia is available, else winsound (async).
- Silent under QT_QPA_PLATFORM=offscreen (tests / smoke test) or DM_SILENT=1.

Config keys: sound_enabled (True), sound_quiet_mute (True), sound_volume (0-100, 70),
sound_choice (global tone, "wechat_default"). Each favourite channel / member watch may carry
its own "sound": a tone id, "default" (follow the global tone) or "mute" (no tone).
Missing: favourite channels follow the global tone, member watches are muted.

Tone ids: the 8 built-ins "wechat_<style>" (assets/sounds/wechat_<style>.wav) or
"custom:<id>" from the local library (sound_importer.SoundLibrary).
"""
from __future__ import annotations

import os
import time

from active_hours import is_active
from favorites import normalize_favorites
from member_watch import active_watches, match_watch, special_member_sound
from sound_importer import CUSTOM_PREFIX, SoundLibrary

SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "sounds")
BUILTIN_STYLES = ("default", "blocks", "cute", "ethereal", "playful", "crisp", "lively", "elegant")
BUILTIN_SOUNDS = tuple(f"wechat_{s}" for s in BUILTIN_STYLES)
DEFAULT_CHOICE = "wechat_default"
FOLLOW_GLOBAL = "default"          # per-row value: use the global tone
MUTE = "mute"                      # per-row value: no tone for this row
FAVORITE_DEFAULT_SOUND = FOLLOW_GLOBAL   # favourite channels ring by default
WATCH_DEFAULT_SOUND = MUTE               # ordinary member watches are silent by default
DEFAULT_SOUND = os.path.join(SOUNDS_DIR, DEFAULT_CHOICE + ".wav")
COOLDOWN_SECONDS = 1.5
DEFAULT_VOLUME = 70
DEFAULTS = {"sound_enabled": True, "sound_quiet_mute": True, "sound_volume": DEFAULT_VOLUME,
            "sound_choice": DEFAULT_CHOICE}


def builtin_path(choice) -> str:
    return os.path.join(SOUNDS_DIR, f"{choice}.wav")


def is_follow_global(choice) -> bool:
    return str(choice or "").strip() in ("", FOLLOW_GLOBAL)


def message_sound_choice(cfg: dict, message: dict) -> str:
    """Tone for a live message, or MUTE.
    - Special member (author on special_members): their own tone decides, strictly: a tone id,
      "mute", or "default" = the global tone. Checked first, before Favorites and watches.
    - Favourite channel: its own tone or "mute" decides; on "default" (also when missing) a
      matching member watch's own tone may still apply, otherwise the global tone. A muted
      watch never silences a favourite channel.
    - Member watch only: its own tone, "default" = global, "mute" or missing = no tone.
    - Anything else (channel groups): the global tone (sound_choice)."""
    cfg = cfg or {}
    special = special_member_sound(message or {}, cfg.get("special_members"), cfg.get("special_member_sounds"))
    if special is not None:
        return MUTE if special == MUTE else sound_settings(cfg)["sound_choice"] if is_follow_global(special) else special
    channel_id = str((message or {}).get("channel_id") or "")
    fav = next((f for f in normalize_favorites(cfg.get("favorite_channels")) if f["channel_id"] == channel_id), None)
    if fav is not None and not is_follow_global(fav.get("sound")):
        return fav["sound"]                       # own tone or MUTE
    watch_choice = None
    index = match_watch(message or {}, cfg.get("member_watches"))
    if index >= 0:
        watch_choice = active_watches(cfg.get("member_watches"))[index].get("sound") or WATCH_DEFAULT_SOUND
    if fav is None and watch_choice == MUTE:
        return MUTE
    if watch_choice and watch_choice != MUTE and not is_follow_global(watch_choice):
        return watch_choice
    return sound_settings(cfg)["sound_choice"]


def sound_settings(cfg: dict) -> dict:
    """The four sound keys with defaults applied and the volume clamped to 0-100."""
    out = {k: (cfg or {}).get(k, v) for k, v in DEFAULTS.items()}
    try:
        out["sound_volume"] = max(0, min(100, int(out["sound_volume"])))
    except (TypeError, ValueError):
        out["sound_volume"] = DEFAULT_VOLUME
    out["sound_enabled"] = bool(out["sound_enabled"])
    out["sound_quiet_mute"] = bool(out["sound_quiet_mute"])
    choice = str(out["sound_choice"] or "").strip()
    out["sound_choice"] = DEFAULT_CHOICE if is_follow_global(choice) else choice
    return out


def sound_path(cfg: dict, choice=None, library=None) -> str:
    """File for a tone id (None / "default" = the global tone). Unknown built-ins and deleted
    custom sounds fall back to the default built-in tone."""
    if is_follow_global(choice):
        choice = sound_settings(cfg)["sound_choice"]
    if choice in BUILTIN_SOUNDS:
        return builtin_path(choice)
    if str(choice).startswith(CUSTOM_PREFIX):
        path = (library or SoundLibrary()).path_for(choice)
        if path and os.path.isfile(path):
            return path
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
    def __init__(self, backend=None, clock=time.monotonic, silent=None, cooldown=COOLDOWN_SECONDS, library=None):
        self.library = library or SoundLibrary()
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

    def notify(self, cfg: dict, now=None, message=None, choice=None) -> bool:
        """A live message arrived. True if the tone was triggered. The tone comes from
        `choice`, else from the message's favourite / member-watch row, else the global one."""
        if not self.should_play(cfg, now) or self.in_cooldown():
            return False
        if choice is None and message is not None:
            choice = message_sound_choice(cfg, message)
        if choice == MUTE:
            return False          # muted row: no tone, and no cooldown for the next message
        self._last = self.clock()
        return self._play(sound_path(cfg, choice, self.library), sound_settings(cfg)["sound_volume"])

    def preview(self, cfg: dict, choice=None) -> bool:
        """试听: plays once now, ignoring the switches, quiet hours and the cooldown."""
        if choice == MUTE:
            return False
        return self._play(sound_path(cfg, choice, self.library), sound_settings(cfg)["sound_volume"])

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
