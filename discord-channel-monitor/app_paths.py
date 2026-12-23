"""Where the monitor keeps its files: all in the user profile, never in the project folder."""
import os
from pathlib import Path

DATA_DIR = Path.home() / ".local/state/discord-channel-monitor"
CONFIG_PATH = os.path.expanduser("~/.discord_channel_monitor_config.json")   # settings, incl. the token
HISTORY_DB_PATH = str(DATA_DIR / "history.sqlite3")
BARK_LOG_PATH = str(DATA_DIR / "bark.log")
NAMES_PATH = DATA_DIR / "names.json"
AVATAR_DIR = DATA_DIR / "avatars"
IMAGE_DIR = DATA_DIR / "images"
CUSTOM_SOUND_DIR = DATA_DIR / "custom_sounds"
DIAGNOSTICS_PATH = DATA_DIR / "diagnostics" / "connection.jsonl"

# The names used until December 2026, when the app was called "Dennis Tape Monitor".
OLD_DATA_DIR = Path.home() / ".local/state/dennis-tape-monitor"
OLD_CONFIG_PATH = os.path.expanduser("~/.dennis_tape_monitor_config.json")


def adopt_old_files(old_dir=OLD_DATA_DIR, new_dir=DATA_DIR, old_config=OLD_CONFIG_PATH, new_config=CONFIG_PATH):
    """Move data and settings from the old names to the new ones. Nothing is overwritten or
    deleted. Call before any of the files is opened; OSError = a file is still in use, and the
    next call carries on from there."""
    old_dir, new_dir = Path(old_dir), Path(new_dir)
    if old_dir.is_dir():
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
    if os.path.exists(old_config) and not os.path.exists(new_config):
        os.rename(old_config, new_config)
