"""Per-account directory isolation (WeChat-style) keyed by a redacted SHA-256 token prefix.

Raw tokens are never used as directory names, never written into active_account.json,
rejected_token.json, diagnostics/connection.jsonl, or shared/discord_client.json.
"""
import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import List, Optional

import app_paths

UNCONFIGURED_ACCOUNT_ID = "_default"
LEGACY_ARCHIVE = "_legacy"          # accounts/_legacy[-N]: old single-account data nobody has claimed yet
ACCOUNT_ID_HEX_LEN = 12
_ACCOUNT_ID_RE = re.compile(r"^[0-9a-f]{12}$")

_profile_lock = threading.Lock()
_active_profile: Optional["AccountProfile"] = None


def account_id_for_token(token: Optional[str]) -> str:
    """Return a stable, redacted 12-hex SHA-256 account identifier ('' for empty tokens)."""
    clean = str(token or "").strip()
    if not clean:
        return ""
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:ACCOUNT_ID_HEX_LEN]


def is_valid_account_id(value: Optional[str]) -> bool:
    return bool(_ACCOUNT_ID_RE.match(str(value or "")))


@dataclass(frozen=True)
class AccountProfile:
    account_id: str
    root: Path
    config_path: Path
    history_db_path: Path
    names_path: Path
    rejected_state_path: Path
    diagnostics_path: Path
    shared_client_state_path: Path
    is_token_bound: bool

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.history_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.diagnostics_path.parent.mkdir(parents=True, exist_ok=True)
        self.shared_client_state_path.parent.mkdir(parents=True, exist_ok=True)


def _write_json(path: Path, payload: dict) -> None:
    app_paths.write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def _resolve_dirs(accounts_dir=None, shared_dir=None):
    accts = Path(accounts_dir) if accounts_dir is not None else Path(app_paths.ACCOUNTS_DIR)
    shared = Path(shared_dir) if shared_dir is not None else Path(app_paths.SHARED_DIR)
    return accts, shared


def profile_for_account_id(
    account_id: Optional[str],
    *,
    accounts_dir=None,
    shared_dir=None,
) -> AccountProfile:
    accts, shared = _resolve_dirs(accounts_dir, shared_dir)
    raw = str(account_id or "").strip()
    if is_valid_account_id(raw):
        aid = raw
        token_bound = True
    else:
        aid = UNCONFIGURED_ACCOUNT_ID
        token_bound = False
    root = accts / aid
    return AccountProfile(
        account_id=aid,
        root=root,
        config_path=root / "config.json",
        history_db_path=root / "history" / "history.sqlite3",
        names_path=root / "name_cache.json",
        rejected_state_path=root / "rejected_token.json",
        diagnostics_path=root / "diagnostics" / "connection.jsonl",
        shared_client_state_path=shared / "discord_client.json",
        is_token_bound=token_bound,
    )


def profile_for_token(
    token: Optional[str],
    *,
    accounts_dir=None,
    shared_dir=None,
) -> AccountProfile:
    return profile_for_account_id(
        account_id_for_token(token),
        accounts_dir=accounts_dir,
        shared_dir=shared_dir,
    )


def active_profile() -> AccountProfile:
    with _profile_lock:
        if _active_profile is not None:
            return _active_profile
    return profile_for_account_id(UNCONFIGURED_ACCOUNT_ID)


def set_active_profile(profile: AccountProfile) -> AccountProfile:
    global _active_profile
    with _profile_lock:
        _active_profile = profile
    return profile


def reset_active_profile() -> None:
    """Clear in-memory active profile pointer (used in tests)."""
    global _active_profile
    with _profile_lock:
        _active_profile = None


def list_account_ids(accounts_dir=None) -> List[str]:
    accts = Path(accounts_dir) if accounts_dir is not None else Path(app_paths.ACCOUNTS_DIR)
    try:
        entries = sorted(
            entry.name for entry in accts.iterdir()
            if entry.is_dir() and is_valid_account_id(entry.name)
        )
    except OSError:
        return []
    return entries


def _read_json_dict(path) -> Optional[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def list_configured_account_ids(accounts_dir=None) -> List[str]:
    """Accounts somebody really signed in with: the saved token matches the folder name.
    Empty folders and leftovers do not count, so they never hold up a migration."""
    accts = Path(accounts_dir) if accounts_dir is not None else Path(app_paths.ACCOUNTS_DIR)
    return [aid for aid in list_account_ids(accts)
            if account_id_for_token((_read_json_dict(accts / aid / "config.json") or {}).get("token")) == aid]


def load_active_account_id(path=None) -> str:
    target = Path(path) if path is not None else Path(app_paths.ACTIVE_ACCOUNT_PATH)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ""
    if not isinstance(data, dict):
        return ""
    aid = str(data.get("account_id") or "").strip()
    return aid if is_valid_account_id(aid) else ""


def save_active_account_id(account_id: Optional[str], path=None) -> None:
    target = Path(path) if path is not None else Path(app_paths.ACTIVE_ACCOUNT_PATH)
    aid = str(account_id or "").strip()
    if aid and not is_valid_account_id(aid):
        raise ValueError("Invalid account_id")
    _write_json(target, {"account_id": aid})


def load_rejected_state(path) -> dict:
    target = Path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"rejected_token": None, "rejected_tokens": []}
    if not isinstance(data, dict):
        return {"rejected_token": None, "rejected_tokens": []}
    current = data.get("rejected_token") if isinstance(data.get("rejected_token"), dict) else None
    history = [item for item in (data.get("rejected_tokens") or []) if isinstance(item, dict)]
    return {"rejected_token": current, "rejected_tokens": history}


def save_rejected_state(path, state: dict) -> None:
    current = state.get("rejected_token") if isinstance(state.get("rejected_token"), dict) else None
    history = [item for item in (state.get("rejected_tokens") or []) if isinstance(item, dict)]
    _write_json(
        Path(path),
        {"rejected_token": current, "rejected_tokens": history},
    )


def migrate_shared_client_state(*, data_dir=None, shared_dir=None) -> Path:
    """Move legacy discord_client.json into shared/discord_client.json once."""
    root = Path(data_dir) if data_dir is not None else Path(app_paths.DATA_DIR)
    shared = Path(shared_dir) if shared_dir is not None else Path(app_paths.SHARED_DIR)
    legacy = root / "discord_client.json"
    dest = shared / "discord_client.json"
    if legacy.is_file() and not dest.exists():
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy, dest)
            app_paths.harden_file_permissions(dest)
            legacy.unlink()
        except OSError:
            pass
    return dest


def _copy_if_present(src: Path, dst: Path, *, harden: bool = False) -> None:
    if src.is_file() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if harden:
            app_paths.harden_file_permissions(dst)


def _backup_legacy_config(legacy_cfg_path: Path) -> Optional[Path]:
    backup = Path(str(legacy_cfg_path) + ".bak")
    if backup.exists():
        stamp = time.strftime("%Y%m%d%H%M%S")
        backup = Path(f"{legacy_cfg_path}.{stamp}.bak")
    try:
        os.replace(legacy_cfg_path, backup)
        app_paths.harden_file_permissions(backup)
        return backup
    except OSError:
        try:
            shutil.copy2(legacy_cfg_path, backup)
            app_paths.harden_file_permissions(backup)
            legacy_cfg_path.unlink()
            return backup
        except OSError:
            return None


def _stored_message_count(db_path) -> int:
    """Messages in a history database; 0 when it is missing or empty. An unreadable file counts
    as data (-1), so it is never replaced."""
    if not Path(db_path).is_file():
        return 0
    try:
        with contextlib.closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").fetchone():
                return 0
            return db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    except sqlite3.Error:
        return -1


def _is_unused(profile: AccountProfile) -> bool:
    return not profile.config_path.exists() and _stored_message_count(profile.history_db_path) == 0


def _drop_empty_history(profile: AccountProfile) -> None:
    """Only for an unused profile: its database without messages must not block the old one."""
    for suffix in ("-wal", "-shm", ""):
        Path(f"{profile.history_db_path}{suffix}").unlink(missing_ok=True)


def _move_if_present(src: Path, dst: Path) -> None:
    if src.is_file() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)


def _archive_legacy_data(legacy_cfg_path: Path, legacy_cfg: dict, root: Path, accts: Path) -> Optional[Path]:
    """Move the old single-account files into accounts/_legacy[-N]/, laid out like an account.
    None = a file is still in use; the next start carries on from there."""
    archive, number = accts / LEGACY_ARCHIVE, 1
    while (archive / "config.json").exists():
        number += 1
        archive = accts / f"{LEGACY_ARCHIVE}-{number}"
    cfg = dict(legacy_cfg)
    if account_id_for_token(cfg.get("token")) in list_configured_account_ids(accts):
        cfg["token"] = ""                # that account keeps its own copy
    try:
        for suffix in ("", "-wal", "-shm"):
            _move_if_present(root / f"history.sqlite3{suffix}", archive / "history" / f"history.sqlite3{suffix}")
        _move_if_present(root / "names.json", archive / "name_cache.json")
        _move_if_present(root / "diagnostics" / "connection.jsonl", archive / "diagnostics" / "connection.jsonl")
        _write_json(archive / "config.json", cfg)      # last: it marks the archive as complete
    except OSError:
        return None
    _backup_legacy_config(legacy_cfg_path)
    return archive


def list_legacy_archives(accounts_dir=None) -> List[Path]:
    accts = Path(accounts_dir) if accounts_dir is not None else Path(app_paths.ACCOUNTS_DIR)
    return sorted(path.parent for path in accts.glob(f"{LEGACY_ARCHIVE}*/config.json"))


def legacy_archive_summary(archive) -> dict:
    """{count, first, last}: what the archive holds, dates as YYYY-MM-DD ('' when empty)."""
    db_path = Path(archive) / "history" / "history.sqlite3"
    count = max(0, _stored_message_count(db_path))
    first = last = ""
    if count:
        with contextlib.closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            first, last = (
                datetime.fromtimestamp(((int(i) >> 22) + 1420070400000) / 1000, timezone.utc).strftime("%Y-%m-%d")
                for i in db.execute("SELECT MIN(id), MAX(id) FROM messages").fetchone())
    return {"count": count, "first": first, "last": last}


def claim_legacy_archive(archive, profile: AccountProfile, token: str) -> bool:
    """Move an archive into the account its owner signs in with. False = nothing was changed,
    because the account already has settings or messages of its own."""
    archive = Path(archive)
    cfg = _read_json_dict(archive / "config.json")
    if cfg is None or not profile.is_token_bound or not _is_unused(profile):
        return False
    profile.ensure_dirs()
    if (archive / "history" / "history.sqlite3").is_file():
        _drop_empty_history(profile)
    for suffix in ("", "-wal", "-shm"):
        _move_if_present(archive / "history" / f"history.sqlite3{suffix}", Path(f"{profile.history_db_path}{suffix}"))
    _move_if_present(archive / "name_cache.json", profile.names_path)
    _move_if_present(archive / "diagnostics" / "connection.jsonl", profile.diagnostics_path)
    cfg.pop("rejected_token", None)
    cfg.pop("rejected_tokens", None)
    cfg["token"] = str(token or "").strip()
    _write_json(profile.config_path, cfg)
    (archive / "config.json").unlink()
    for folder in (archive / "history", archive / "diagnostics", archive):
        with contextlib.suppress(OSError):         # anything unexpected inside stays where it is
            folder.rmdir()
    return True


def migrate_legacy_account_data(
    *,
    legacy_config=None,
    data_dir=None,
    accounts_dir=None,
    shared_dir=None,
    active_path=None,
) -> Optional[AccountProfile]:
    """Move legacy single-account files into accounts/<account_id>/ and return that profile.
    Once an account is configured, the old files may belong to somebody else: they are archived
    in accounts/_legacy/ instead (None), for their owner to claim at the next sign-in."""
    root = Path(data_dir) if data_dir is not None else Path(app_paths.DATA_DIR)
    accts, shared = _resolve_dirs(accounts_dir, shared_dir)
    active_file = Path(active_path) if active_path is not None else Path(app_paths.ACTIVE_ACCOUNT_PATH)
    legacy_cfg_path = Path(legacy_config) if legacy_config is not None else Path(app_paths.CONFIG_PATH)

    migrate_shared_client_state(data_dir=root, shared_dir=shared)

    legacy_cfg = _read_json_dict(legacy_cfg_path)
    if legacy_cfg is None:
        return None
    token = str(legacy_cfg.get("token") or "").strip()
    profile = profile_for_token(token, accounts_dir=accts, shared_dir=shared)
    if not token or list_configured_account_ids(accts) or not _is_unused(profile):
        _archive_legacy_data(legacy_cfg_path, legacy_cfg, root, accts)
        return None
    profile.ensure_dirs()
    if (root / "history.sqlite3").is_file():
        _drop_empty_history(profile)

    _write_json(profile.config_path, legacy_cfg)
    rejected_state = {
        "rejected_token": legacy_cfg.get("rejected_token") if isinstance(legacy_cfg.get("rejected_token"), dict) else None,
        "rejected_tokens": [item for item in (legacy_cfg.get("rejected_tokens") or []) if isinstance(item, dict)],
    }
    if rejected_state["rejected_token"] is not None or rejected_state["rejected_tokens"]:
        save_rejected_state(profile.rejected_state_path, rejected_state)

    for suffix in ("", "-wal", "-shm"):
        _copy_if_present(
            root / f"history.sqlite3{suffix}",
            Path(f"{profile.history_db_path}{suffix}"),
            harden=False,
        )
    _copy_if_present(root / "names.json", profile.names_path)
    _copy_if_present(root / "diagnostics" / "connection.jsonl", profile.diagnostics_path, harden=True)

    save_active_account_id(profile.account_id, active_file)
    _backup_legacy_config(legacy_cfg_path)
    return profile


def bootstrap_account_profile(
    *,
    legacy_config=None,
    data_dir=None,
    accounts_dir=None,
    shared_dir=None,
    active_path=None,
) -> AccountProfile:
    """Run one-time migration and activate the persisted account profile (or default)."""
    accts, shared = _resolve_dirs(accounts_dir, shared_dir)
    active_file = Path(active_path) if active_path is not None else Path(app_paths.ACTIVE_ACCOUNT_PATH)

    migrated = migrate_legacy_account_data(
        legacy_config=legacy_config,
        data_dir=data_dir,
        accounts_dir=accts,
        shared_dir=shared,
        active_path=active_file,
    )
    if migrated is not None:
        return set_active_profile(migrated)

    active_id = load_active_account_id(active_file)
    if active_id:
        candidate = profile_for_account_id(active_id, accounts_dir=accts, shared_dir=shared)
        if candidate.config_path.is_file():
            return set_active_profile(candidate)

    existing = list_configured_account_ids(accts)
    if existing:
        candidate = profile_for_account_id(existing[0], accounts_dir=accts, shared_dir=shared)
        save_active_account_id(candidate.account_id, active_file)
        return set_active_profile(candidate)

    return set_active_profile(profile_for_account_id(UNCONFIGURED_ACCOUNT_ID, accounts_dir=accts, shared_dir=shared))
