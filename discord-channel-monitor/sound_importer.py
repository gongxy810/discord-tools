"""Local custom alert-sound library (导入本地声音).

Sounds live in ~/.local/state/dennis-tape-monitor/custom_sounds/ as <id>.wav plus an index
file sounds.json ([{id, name, file}]). Every imported sound is a short .wav so both playback
backends (QSoundEffect / winsound) can play it.

Import rules:
- a short .wav (<= MAX_DURATION s) imported from the start is copied as-is;
- a longer .wav, or one with a start offset, is cut with the standard `wave` module;
- .mp3 / .m4a / .ogg / .flac are transcoded and cut with ffmpeg. Without ffmpeg a
  SoundImportError("import.err_no_ffmpeg") is raised (the dialog shows it in the UI language).

Errors carry an i18n key so the caller can translate them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
import wave
from pathlib import Path

CUSTOM_DIR = Path.home() / ".local/state/dennis-tape-monitor/custom_sounds"
INDEX_NAME = "sounds.json"
EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac")
DEFAULT_DURATION = 2.5
MIN_DURATION = 0.5
MAX_DURATION = 10.0
CUSTOM_PREFIX = "custom:"


class SoundImportError(Exception):
    def __init__(self, key: str, **fields):
        super().__init__(key)
        self.key = key
        self.fields = fields


def parse_start(text) -> float:
    """'00:05', '1:02.5', '0:00:03', '7' or '' -> seconds; raises import.err_start."""
    text = str(text or "").strip()
    if not text:
        return 0.0
    if not re.fullmatch(r"\d+(\.\d+)?(:\d+(\.\d+)?){0,2}", text):
        raise SoundImportError("import.err_start")
    seconds = 0.0
    for part in text.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def clamp_duration(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return DEFAULT_DURATION
    return max(MIN_DURATION, min(MAX_DURATION, value))


def find_ffmpeg():
    return shutil.which("ffmpeg")


def wav_duration(path) -> float | None:
    """Length in seconds, or None if the standard `wave` module cannot read the file."""
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, OSError):
        return None


class SoundLibrary:
    def __init__(self, folder=None, ffmpeg_finder=find_ffmpeg, runner=subprocess.run):
        self.folder = Path(folder) if folder else CUSTOM_DIR
        self.ffmpeg_finder = ffmpeg_finder
        self.runner = runner

    # ---- index
    @property
    def index_path(self) -> Path:
        return self.folder / INDEX_NAME

    def entries(self) -> list:
        """[{id, name, file}] of sounds whose file still exists."""
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        out = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            sid, name, file = str(item.get("id") or ""), str(item.get("name") or ""), str(item.get("file") or "")
            if sid and file and (self.folder / file).is_file():
                out.append({"id": sid, "name": name or sid, "file": file})
        return out

    def _save(self, entries):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.index_path)

    def choices(self) -> list:
        """[(choice id "custom:<id>", name)] for the sound drop-downs."""
        return [(CUSTOM_PREFIX + e["id"], e["name"]) for e in self.entries()]

    def path_for(self, choice) -> str | None:
        """Full path of a "custom:<id>" choice, or None if unknown / deleted."""
        choice = str(choice or "")
        if not choice.startswith(CUSTOM_PREFIX):
            return None
        sid = choice[len(CUSTOM_PREFIX):]
        for e in self.entries():
            if e["id"] == sid:
                return str(self.folder / e["file"])
        return None

    def name_for(self, choice) -> str | None:
        sid = str(choice or "")[len(CUSTOM_PREFIX):]
        return next((e["name"] for e in self.entries() if e["id"] == sid), None)

    # ---- import / delete
    def import_sound(self, source, name="", start=0.0, duration=DEFAULT_DURATION) -> dict:
        """Add a sound; returns its entry. Raises SoundImportError with an i18n key."""
        source = Path(str(source or ""))
        if not source.is_file():
            raise SoundImportError("import.err_missing")
        ext = source.suffix.lower()
        if ext not in EXTENSIONS:
            raise SoundImportError("import.err_format")
        start = max(0.0, float(start or 0))
        duration = clamp_duration(duration)
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:30] or source.stem[:30]
        sid = uuid.uuid4().hex[:10]
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / f"{sid}.wav"
        try:
            length = wav_duration(source) if ext == ".wav" else None
            if length is not None and start == 0 and length <= MAX_DURATION:
                shutil.copyfile(source, target)                  # short .wav: copy directly
            elif length is not None:
                if start >= length:
                    raise SoundImportError("import.err_start_past_end")
                self._cut_wav(source, target, start, duration)
            else:
                self._ffmpeg(source, target, start, duration)
            if wav_duration(target) is None:
                raise SoundImportError("import.err_convert")
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        entry = {"id": sid, "name": name, "file": target.name}
        self._save(self.entries() + [entry])
        return entry

    def delete(self, choice_or_id) -> bool:
        sid = str(choice_or_id or "")
        if sid.startswith(CUSTOM_PREFIX):
            sid = sid[len(CUSTOM_PREFIX):]
        entries = self.entries()
        keep = [e for e in entries if e["id"] != sid]
        if len(keep) == len(entries):
            return False
        for e in entries:
            if e["id"] == sid:
                (self.folder / e["file"]).unlink(missing_ok=True)
        self._save(keep)
        return True

    @staticmethod
    def _cut_wav(source, target, start, duration):
        with wave.open(str(source), "rb") as src:
            rate = src.getframerate()
            src.setpos(min(src.getnframes(), int(start * rate)))
            frames = src.readframes(int(duration * rate))
            params = src.getparams()
        with wave.open(str(target), "wb") as dst:
            dst.setparams(params)
            dst.writeframes(frames)

    def _ffmpeg(self, source, target, start, duration):
        ffmpeg = self.ffmpeg_finder()
        if not ffmpeg:
            raise SoundImportError("import.err_no_ffmpeg")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
               "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
               "-vn", "-ac", "1", "-ar", "44100", "-acodec", "pcm_s16le",
               "-af", f"afade=t=out:st={max(0.0, duration - 0.05):.3f}:d=0.05", str(target)]
        try:
            result = self.runner(cmd, capture_output=True, timeout=60,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            raise SoundImportError("import.err_convert")
        if getattr(result, "returncode", 1) != 0 or not target.is_file():
            raise SoundImportError("import.err_convert")
