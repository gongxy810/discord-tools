"""Where the monitor keeps its files: all in the user profile, never in the project folder."""
import contextlib
import os
import subprocess
from pathlib import Path

DATA_DIR = Path.home() / ".local/state/discord-channel-monitor"
ACCOUNTS_DIR = DATA_DIR / "accounts"
SHARED_DIR = DATA_DIR / "shared"
ACTIVE_ACCOUNT_PATH = DATA_DIR / "active_account.json"
CONFIG_PATH = os.path.expanduser("~/.discord_channel_monitor_config.json")   # legacy settings path (migrated on first launch)
HISTORY_DB_PATH = str(DATA_DIR / "history.sqlite3")
BARK_LOG_PATH = str(DATA_DIR / "bark.log")
NAMES_PATH = DATA_DIR / "names.json"
AVATAR_DIR = DATA_DIR / "avatars"
IMAGE_DIR = DATA_DIR / "images"
CUSTOM_SOUND_DIR = DATA_DIR / "custom_sounds"
CLIENT_STATE_PATH = SHARED_DIR / "discord_client.json"


def find_old_install(home):
    """(data folder, settings file) of an install made under the app's former name, before
    December 2026: ~/.local/state/<name>-tape-monitor and ~/.<name>_tape_monitor_config.json."""
    own = ("history.sqlite3", "names.json", "bark.log", "avatars", "images", "custom_sounds")
    folders = [d for d in sorted((Path(home) / ".local/state").glob("*-tape-monitor"))
               if any((d / name).exists() for name in own)]
    return next(iter(folders), None), next(iter(sorted(Path(home).glob(".*_tape_monitor_config.json"))), None)


OLD_DATA_DIR, OLD_CONFIG_PATH = find_old_install(Path.home())


def adopt_old_files(old_dir=OLD_DATA_DIR, new_dir=DATA_DIR, old_config=OLD_CONFIG_PATH, new_config=CONFIG_PATH):
    """Move data and settings from the old names to the new ones. Nothing is overwritten or
    deleted. Call before any of the files is opened; OSError = a file is still in use, and the
    next call carries on from there."""
    new_dir = Path(new_dir)
    old_dir = Path(old_dir) if old_dir else None
    if old_dir and old_dir.is_dir():
        if not new_dir.exists():
            old_dir.rename(new_dir)              # all or nothing
        else:
            # The database goes first; its -wal / -shm files never join another database.
            database = "history.sqlite3"
            both = (old_dir / database).exists() and (new_dir / database).exists()
            for item in sorted(old_dir.iterdir(), key=lambda p: (p.name != database, p.name)):
                if not (new_dir / item.name).exists() and not (both and item.name.startswith(database)):
                    item.rename(new_dir / item.name)
            if not any(old_dir.iterdir()):
                old_dir.rmdir()
    if old_config and os.path.exists(old_config) and not os.path.exists(new_config):
        os.rename(old_config, new_config)


def harden_file_permissions(path) -> bool:
    """Restrict a local sensitive file to the current user only (best-effort)."""
    target = str(path)
    if not os.path.exists(target):
        return False
    if os.name == "nt":
        user = (os.environ.get("USERNAME") or "").strip()
        if not user:
            return False
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(
                ["icacls", target, "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                creationflags=creationflags,
                check=False,
            )
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    try:
        os.chmod(target, 0o600)
        return True
    except OSError:
        return False


def write_private_text(path, text):
    """Write a temporary file readable by the current user only, then swap it in: a crash or a
    full disk mid-write never destroys the old content."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(text)
    harden_file_permissions(tmp)
    try:
        os.replace(tmp, path)
    except PermissionError:            # Windows: another program has the file open right now
        path.write_text(text, encoding="utf-8")
        harden_file_permissions(path)
        with contextlib.suppress(OSError):
            tmp.unlink()
