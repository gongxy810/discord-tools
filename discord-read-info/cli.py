#!/usr/bin/env python3
"""
discord — minimal Discord read CLI.

Five commands, all REST-based once token is cached. No DOM scraping, no opencli.

  discord fetch  <channel_id> [--days N | --hours N] [--author NAME] [--out PATH]
      Pull channel history via Discord REST API. --author filters client-side
      against author.username / author.global_name (case-insensitive substring).

  discord search <guild_id> "QUERY" [--channel CH] [--author-id ID] [--days N]
                                    [--max N] [--out PATH]
      Server-wide message search via Discord's REST search endpoint.

  discord images <channel_id> [--days N | --hours N] [--author NAME] [--out DIR]
                              [--all] [--from-json PATH]
      Download image attachments from channel history to a local directory.
      --all includes non-image files. --from-json skips fetching and reads
      from a previously saved JSON file.

  discord delete <channel_id> [--days N | --hours N] [--after DT] [--before DT]
                              [--dry-run] [-y|--yes] [--delay SEC]
      Delete messages sent by the authenticated user in a channel within a time range.
      Defaults to @me. --dry-run previews candidate messages without deleting.

  discord status
      Is the configured Chrome/CDP endpoint reachable?

  discord setup
      Launch Chrome with --remote-debugging-port and open discord.com.
      Only needed for first login or when the cached auth token expires.

Token cache:  ~/.local/state/discord-cli/token.json  (mode 600, fcntl-locked).
              Multi-process safe — multiple agents may call concurrently.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

CDP_ENDPOINT = (
    os.environ.get("DISCORD_CDP_ENDPOINT")
    or os.environ.get("OPENCLI_CDP_ENDPOINT")
    or "http://127.0.0.1:9222"
)
# Make the chosen endpoint visible to discord_api.py (which reads either env var).
os.environ["DISCORD_CDP_ENDPOINT"] = CDP_ENDPOINT
os.environ.setdefault("OPENCLI_CDP_ENDPOINT", CDP_ENDPOINT)

# Default Chrome user-data-dir for `discord setup`. Keeps the CLI's Chrome
# session isolated from the user's main browser profile.
DEFAULT_CHROME_PROFILE = str(Path.home() / ".local" / "state" / "discord-cli" / "chrome-profile")


# ── friendly-name registry ──────────────────────────────────────────────────
# Lives at ~/.config/discord-cli/channels.yaml (NOT shipped with the skill).
# Empty / missing config is fine — names just won't resolve.

CONFIG_PATH = Path(os.environ.get("DISCORD_CLI_CONFIG") or (Path.home() / ".config" / "discord-cli" / "channels.yaml"))

_SNOWFLAKE_RE = None


def _is_snowflake(s: str) -> bool:
    global _SNOWFLAKE_RE
    if _SNOWFLAKE_RE is None:
        import re
        _SNOWFLAKE_RE = re.compile(r"^\d{17,20}$")
    return bool(_SNOWFLAKE_RE.match(s or ""))


def _load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        import yaml  # PyYAML
    except ImportError:
        # Fall back to JSON if PyYAML isn't installed.
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            print(
                f"warning: PyYAML not installed and {CONFIG_PATH} isn't valid JSON; "
                "name resolution disabled (pip install pyyaml)",
                file=sys.stderr,
            )
            return {}
    try:
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception as e:
        print(f"warning: failed to parse {CONFIG_PATH}: {e}", file=sys.stderr)
        return {}


def _resolve_channel(name_or_id: str, cfg: dict) -> str:
    if _is_snowflake(name_or_id):
        return name_or_id
    entry = (cfg.get("channels") or {}).get(name_or_id.lower())
    if entry and entry.get("id"):
        return str(entry["id"])
    raise SystemExit(
        f"unknown channel '{name_or_id}'. Pass a numeric id or add it to {CONFIG_PATH}"
    )


def _resolve_guild(name_or_id: str, cfg: dict) -> str:
    if _is_snowflake(name_or_id):
        return name_or_id
    entry = (cfg.get("guilds") or {}).get(name_or_id.lower())
    if entry and entry.get("id"):
        return str(entry["id"])
    raise SystemExit(
        f"unknown guild '{name_or_id}'. Pass a numeric id or add it to {CONFIG_PATH}"
    )


def _resolve_author(alias: str, cfg: dict) -> list[str]:
    """Return list of substrings to match against author.username/global_name.
    Raw alias always included so users can also type the real name."""
    out = [alias]
    aliases = (cfg.get("author_aliases") or {}).get(alias.lower())
    if aliases:
        out.extend(aliases)
    # dedupe, preserve order
    seen, ordered = set(), []
    for s in out:
        if s and s.lower() not in seen:
            seen.add(s.lower())
            ordered.append(s)
    return ordered


def _cutoff_from(days, hours, default_hours=8) -> datetime:
    now = datetime.now(timezone.utc)
    if days is not None:
        return now - timedelta(days=days)
    if hours is not None:
        return now - timedelta(hours=hours)
    return now - timedelta(hours=default_hours)


def _parse_datetime(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    # Try ISO 8601 first
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            # Naive datetime: assume local system timezone then convert to UTC
            return dt.astimezone().astimezone(timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.astimezone().astimezone(timezone.utc)
        except ValueError:
            pass

    raise SystemExit(f"invalid datetime format: {repr(s)}. Use ISO 8601 or 'YYYY-MM-DD HH:MM[:SS]'")


def _error(text: str) -> None:
    """One JSON object on stderr (quotes and backslashes in `text` stay valid JSON)."""
    print(json.dumps({"error": text}, ensure_ascii=False), file=sys.stderr)


def _emit(msgs: list, out_path: str | None) -> None:
    body = json.dumps(msgs, ensure_ascii=False, indent=2)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(body)
        print(f"saved {len(msgs)} messages → {out_path}", file=sys.stderr)
    else:
        print(body)


def _matches_author(msg: dict, needles: list[str]) -> bool:
    """Any-of substring match against author.username / author.global_name."""
    a = msg.get("author") or {}
    haystacks = [(a.get(f) or "").lower() for f in ("username", "global_name")]
    for n in needles:
        n = n.lower()
        if any(n in h for h in haystacks):
            return True
    return False


# ── subcommands ──────────────────────────────────────────────────────────────


def cmd_status(_a) -> int:
    import urllib.request
    try:
        body = urllib.request.urlopen(f"{CDP_ENDPOINT}/json/version", timeout=2).read()
        info = json.loads(body)
        print(json.dumps({"connected": True, "endpoint": CDP_ENDPOINT, "browser": info.get("Browser")}))
        return 0
    except Exception as e:
        print(json.dumps({"connected": False, "endpoint": CDP_ENDPOINT, "error": str(e)}))
        return 1


def cmd_setup(a) -> int:
    """Launch Chrome with --remote-debugging-port and open discord.com.

    Uses a dedicated user-data-dir so the user's main Chrome profile isn't affected.
    First time: the Chrome window opens on the Discord login page — the user logs in
    once, then closes the window when done. The auth cookie persists in the profile
    dir so future launches go straight to the app.
    """
    import time, urllib.request

    # If something is already listening on the endpoint, don't relaunch.
    try:
        urllib.request.urlopen(f"{CDP_ENDPOINT}/json/version", timeout=1).read()
        print(json.dumps({"step": "already_running", "endpoint": CDP_ENDPOINT}))
        return 0
    except Exception:
        pass

    # Pick a port from the endpoint URL.
    from urllib.parse import urlparse
    port = urlparse(CDP_ENDPOINT).port or 9222

    profile = Path(a.profile or DEFAULT_CHROME_PROFILE).expanduser()
    profile.mkdir(parents=True, exist_ok=True)

    chrome_bin = a.chrome or _detect_chrome()
    if not chrome_bin:
        print('{"error":"Chrome not found. Pass --chrome /path/to/Chrome."}', file=sys.stderr)
        return 1

    print(json.dumps({"step": "launching_chrome", "port": port, "profile": str(profile)}))
    argv = [
        chrome_bin,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        "https://discord.com/app",
    ]
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_detach_kwargs())
    except OSError:
        # Job object forbids breakaway — fall back to a plain launch.
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for i in range(1, 31):  # up to 30s (Chrome cold start can be slow)
        try:
            urllib.request.urlopen(f"{CDP_ENDPOINT}/json/version", timeout=1).read()
            print(json.dumps({"step": "ready", "wait_seconds": i, "endpoint": CDP_ENDPOINT,
                              "note": "if first run, log into Discord in the Chrome window once."}))
            return 0
        except Exception:
            time.sleep(1)
    print('{"step":"waiting_cdp","status":"failed","error":"CDP not available after 30s"}')
    return 1


def _detach_kwargs() -> dict:
    """Let the browser outlive this process on every OS."""
    if os.name == "nt":
        # No DETACHED_PROCESS / hidden-window flags: Chrome must show a normal
        # foreground window. CREATE_BREAKAWAY_FROM_JOB keeps it alive when the
        # launching terminal/agent tears down its process tree.
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_BREAKAWAY_FROM_JOB}
    return {"start_new_session": True}


def _detect_chrome() -> str | None:
    if os.name == "nt":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
        candidates = [
            rf"{pf}\Google\Chrome\Application\chrome.exe",
            rf"{pf86}\Google\Chrome\Application\chrome.exe",
            rf"{local}\Google\Chrome\Application\chrome.exe",
            # Edge (Chromium) as fallback — supports the same CDP flags.
            rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
            rf"{pf}\Microsoft\Edge\Application\msedge.exe",
        ]
    elif sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Arc.app/Contents/MacOS/Arc",
        ]
    else:
        import shutil
        candidates = [
            shutil.which(n) or "" for n in
            ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
        ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


CHECKPOINT_SECONDS = 5.0


def cmd_fetch(a) -> int:
    import discord_api
    cfg = _load_config()
    channel_id = _resolve_channel(a.channel_id, cfg)
    cutoff = _cutoff_from(a.days, a.hours)
    try:
        token = discord_api.get_token()
    except Exception as e:
        _error(f"get_token failed: {e}")
        return 1
    latest, saved_at = [], None

    def checkpoint(partial_msgs: list, force: bool = False) -> None:
        """Save progress at most every CHECKPOINT_SECONDS: rewriting everything after every page
        gets slower with each page of a long fetch. A failure saves the rest (below)."""
        nonlocal latest, saved_at
        latest = partial_msgs
        if not a.out or (not force and saved_at is not None
                         and time.monotonic() - saved_at < CHECKPOINT_SECONDS):
            return
        tmp_path = f"{a.out}.partial"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(partial_msgs, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, a.out)
        saved_at = time.monotonic()

    try:
        msgs = discord_api.fetch_messages(channel_id, token, cutoff, on_page=checkpoint)
    except BaseException as e:             # Ctrl+C too: keep every page fetched so far
        if latest:
            checkpoint(latest, force=True)
        if not isinstance(e, Exception):
            raise
        suffix = f'; partial data saved to {a.out}' if a.out and os.path.exists(a.out) else ''
        _error(f"fetch failed: {e}{suffix}")
        return 1
    if a.author:
        needles = _resolve_author(a.author, cfg)
        msgs = [m for m in msgs if _matches_author(m, needles)]
    _emit(msgs, a.out)
    return 0


def cmd_export_forum(a) -> int:
    import discord_api
    import forum_export
    target = a.channel_id_opt or a.channel_id
    if not target:
        print('{"error":"pass the forum channel: export-forum <channel> or --channel-id ID"}', file=sys.stderr)
        return 2
    forum_id = _resolve_channel(target, _load_config())
    try:
        token = discord_api.get_token()
    except Exception as e:
        _error(f"get_token failed: {e}")
        return 1
    try:
        manifest = forum_export.export_forum(
            forum_id, a.out, token,
            download=not a.no_attachments, max_threads=a.max_threads,
        )
    except Exception as e:
        print(json.dumps({"error": f"export failed: {e}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({
        "out": str(Path(a.out).resolve()),
        "manifest": str((Path(a.out) / "export_manifest.json").resolve()),
        "forum": manifest["forum"]["name"],
        "threads": manifest["thread_count"],
        "active": manifest["active_count"],
        "archived": manifest["archived_count"],
        "failed_threads": manifest["failed_threads"],
        "failed_attachments": manifest["failed_attachments"],
    }, ensure_ascii=False, indent=2))
    return 0 if not manifest["failed_threads"] else 3


def _ymd(s: str):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {s!r}")


def cmd_export_history(a) -> int:
    import discord_api
    import history_export
    if not a.guild_id and not a.channel_ids:
        print('{"error":"pass --guild-id and/or --channel-id"}', file=sys.stderr)
        return 2
    if a.to_date < a.from_date:
        print('{"error":"--to-date is before --from-date"}', file=sys.stderr)
        return 2
    cfg = _load_config()
    guild_id = _resolve_guild(a.guild_id, cfg) if a.guild_id else None
    channel_ids = list(dict.fromkeys(_resolve_channel(c, cfg) for c in a.channel_ids or []))
    out = a.out or f"exported_history_{a.from_date.isoformat()}_to_{a.to_date.isoformat()}"
    try:
        token = discord_api.get_token()
    except Exception as e:
        _error(f"get_token failed: {e}")
        return 1
    try:
        m = history_export.export_history(
            token, out, a.from_date, a.to_date, guild_id=guild_id, channel_ids=channel_ids,
            author_id=a.author_id, download=not a.no_attachments,
        )
    except Exception as e:
        print(json.dumps({"error": f"export failed: {e}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    s = m["stats"]
    print(json.dumps({
        "out": str(Path(out).resolve()),
        "window_et": f"{a.from_date} 00:00:00 → {a.to_date} 23:59:59 America/New_York",
        "window_utc": m["params"]["window_utc"],
        "author_id": a.author_id,
        **{k: s[k] for k in ("channels_read", "threads_read", "channels_with_messages", "channels_no_access",
                             "channels_failed", "messages", "attachments", "attachments_downloaded",
                             "attachments_skipped_existing", "attachments_failed")},
    }, ensure_ascii=False, indent=2))
    return 3 if s["channels_failed"] or s["attachments_failed"] else 0


def cmd_search(a) -> int:
    import discord_api
    cfg = _load_config()
    guild_id = _resolve_guild(a.guild_id, cfg)
    channel_id = _resolve_channel(a.channel, cfg) if a.channel else None
    cutoff = _cutoff_from(a.days, None) if a.days is not None else None
    try:
        token = discord_api.get_token()
    except Exception as e:
        _error(f"get_token failed: {e}")
        return 1
    try:
        msgs = discord_api.search_messages(
            guild_id=guild_id,
            token=token,
            query=a.query or "",
            channel_id=channel_id,
            author_id=a.author_id,
            cutoff=cutoff,
            max_results=a.max,
        )
    except Exception as e:
        _error(f"search failed: {e}")
        return 1
    _emit(msgs, a.out)
    return 0


def cmd_channels(_a) -> int:
    """List configured channel/guild aliases."""
    cfg = _load_config()
    if not cfg:
        print(json.dumps({"config_path": str(CONFIG_PATH), "configured": False}, indent=2))
        return 0
    out = {
        "config_path": str(CONFIG_PATH),
        "guilds":   [{"alias": k, **v} for k, v in (cfg.get("guilds") or {}).items()],
        "channels": [{"alias": k, **v} for k, v in (cfg.get("channels") or {}).items()],
        "authors":  cfg.get("author_aliases") or {},
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_images(a) -> int:
    """Download image attachments from channel history."""
    import discord_api

    # Load messages: either from a previously saved JSON or by fetching live.
    if a.from_json:
        try:
            with open(a.from_json, "r", encoding="utf-8") as f:
                msgs = json.load(f)
            print(f"loaded {len(msgs)} messages from {a.from_json}", file=sys.stderr)
        except Exception as e:
            _error(f"failed to read {a.from_json}: {e}")
            return 1
    else:
        if not a.channel_id:
            print('{"error":"channel_id is required unless --from-json is given"}', file=sys.stderr)
            return 1
        cfg = _load_config()
        channel_id = _resolve_channel(a.channel_id, cfg)
        cutoff = _cutoff_from(a.days, a.hours)
        try:
            token = discord_api.get_token()
        except Exception as e:
            _error(f"get_token failed: {e}")
            return 1
        try:
            msgs = discord_api.fetch_messages(channel_id, token, cutoff)
        except Exception as e:
            _error(f"fetch failed: {e}")
            return 1
        if a.author:
            cfg = _load_config()
            needles = _resolve_author(a.author, cfg)
            msgs = [m for m in msgs if _matches_author(m, needles)]

    out_dir = a.out or os.path.join(tempfile.gettempdir(), f"discord_images_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}")
    manifest = discord_api.download_attachments(msgs, out_dir, image_only=not a.all)
    print(json.dumps({
        "downloaded": len(manifest),
        "directory": out_dir,
        "manifest": f"{out_dir}/manifest.json",
    }, indent=2))
    return 0


def cmd_delete(a) -> int:
    """Delete messages sent by the authenticated user in a channel within a time range."""
    import time
    import discord_api

    cfg = _load_config()
    channel_id = _resolve_channel(a.channel_id, cfg)

    after_dt = None
    before_dt = None

    if a.after:
        after_dt = _parse_datetime(a.after)
    elif a.days is not None or a.hours is not None:
        after_dt = _cutoff_from(a.days, a.hours)

    if a.before:
        before_dt = _parse_datetime(a.before)

    if not after_dt and not before_dt and not a.all:
        print(
            '{"error":"Safety guard: specify a time range (--hours N, --days N, --after DT, --before DT) or pass --all to delete across history."}',
            file=sys.stderr,
        )
        return 1

    try:
        token = discord_api.get_token()
    except Exception as e:
        _error(f"get_token failed: {e}")
        return 1

    try:
        me = discord_api.get_current_user(token)
        me_id = str(me.get("id"))
        me_name = me.get("username") or me.get("global_name") or me_id
    except Exception as e:
        _error(f"failed to get authenticated user profile: {e}")
        return 1

    target_author_id = str(a.author_id) if a.author_id else me_id

    time_range_desc = []
    if after_dt:
        time_range_desc.append(f"after {after_dt.isoformat()}")
    if before_dt:
        time_range_desc.append(f"before {before_dt.isoformat()}")
    range_str = " and ".join(time_range_desc) if time_range_desc else "all history"

    print(
        f"Scanning messages in channel {channel_id} ({range_str}) by author {me_name} (id={target_author_id})...",
        file=sys.stderr,
    )

    try:
        msgs = discord_api.fetch_messages(
            channel_id=channel_id,
            token=token,
            cutoff=after_dt,
            before_cutoff=before_dt,
        )
    except Exception as e:
        _error(f"fetch failed: {e}")
        return 1

    my_msgs = [m for m in msgs if str((m.get("author") or {}).get("id")) == target_author_id]

    if not my_msgs:
        print(
            json.dumps(
                {
                    "channel_id": channel_id,
                    "author": me_name,
                    "author_id": target_author_id,
                    "matched": 0,
                    "deleted": 0,
                    "message": "No messages found matching criteria.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if a.dry_run:
        summary = {
            "dry_run": True,
            "channel_id": channel_id,
            "author": me_name,
            "author_id": target_author_id,
            "matched": len(my_msgs),
            "messages": [
                {
                    "id": m.get("id"),
                    "timestamp": m.get("timestamp"),
                    "content": (m.get("content") or "")[:100],
                }
                for m in my_msgs
            ],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if not a.yes:
        if sys.stdin.isatty():
            prompt = f"Are you sure you want to delete {len(my_msgs)} messages in channel {channel_id}? [y/N]: "
            try:
                resp = input(prompt).strip().lower()
                if resp not in ("y", "yes"):
                    print("Aborted.", file=sys.stderr)
                    return 1
            except (KeyboardInterrupt, EOFError):
                print("\nAborted.", file=sys.stderr)
                return 1
        else:
            print(
                '{"error":"Non-interactive shell; pass --yes / -y to confirm deletion."}',
                file=sys.stderr,
            )
            return 1

    deleted_count = 0
    failed_count = 0
    errors = []
    delay = max(0.1, float(a.delay if a.delay is not None else 0.5))

    for idx, m in enumerate(my_msgs, 1):
        mid = m["id"]
        ts = m.get("timestamp", "")
        preview = (m.get("content") or "")[:50].replace("\n", " ")
        print(f"[{idx}/{len(my_msgs)}] Deleting {mid} ({ts}): {preview}...", file=sys.stderr)
        try:
            discord_api.delete_message(channel_id, mid, token)
            deleted_count += 1
        except Exception as e:
            failed_count += 1
            errors.append({"id": mid, "error": str(e)})
            print(f"  failed to delete {mid}: {e}", file=sys.stderr)

        if idx < len(my_msgs):
            time.sleep(delay)

    result = {
        "channel_id": channel_id,
        "author": me_name,
        "author_id": target_author_id,
        "matched": len(my_msgs),
        "deleted": deleted_count,
        "failed": failed_count,
    }
    if errors:
        result["errors"] = errors
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if failed_count == 0 else 1


# ── argparse wiring ──────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="discord", description="Minimal Discord read/delete CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("fetch", help="pull channel history (REST)")
    sp.add_argument("channel_id")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--days", type=float)
    g.add_argument("--hours", type=float)
    sp.add_argument("--author", help="filter by author username/global_name (substring, case-insensitive)")
    sp.add_argument("--out", help="write JSON to PATH instead of stdout")
    sp.set_defaults(handler=cmd_fetch)

    sp = sub.add_parser("search", help="server-wide message search (REST)")
    sp.add_argument("guild_id")
    sp.add_argument("query", nargs="?", default="", help="content query (optional if --channel or --author-id given)")
    sp.add_argument("--channel", help="restrict to this channel id")
    sp.add_argument("--author-id", dest="author_id", help="restrict to this user id")
    sp.add_argument("--days", type=float, help="only messages newer than N days")
    sp.add_argument("--max", type=int, default=1000, help="max results (default 1000)")
    sp.add_argument("--out")
    sp.set_defaults(handler=cmd_search)

    sp = sub.add_parser("images", help="download image attachments from channel history")
    sp.add_argument("channel_id", nargs="?", default=None, help="channel alias or numeric id (not needed with --from-json)")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--days", type=float)
    g.add_argument("--hours", type=float)
    sp.add_argument("--author", help="filter by author (substring, case-insensitive)")
    sp.add_argument("--out", help="output directory for downloaded images")
    sp.add_argument("--all", action="store_true", help="download all attachments, not just images")
    sp.add_argument("--from-json", dest="from_json", help="read messages from a previously saved JSON file instead of fetching")
    sp.set_defaults(handler=cmd_images)

    sp = sub.add_parser("delete", help="delete messages sent by the authenticated user in a channel")
    sp.add_argument("channel_id", help="channel alias or numeric id")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--days", type=float, help="messages within the last N days")
    g.add_argument("--hours", type=float, help="messages within the last N hours")
    sp.add_argument("--after", help="start of time window (ISO 8601 or 'YYYY-MM-DD HH:MM[:SS]')")
    sp.add_argument("--before", help="end of time window (ISO 8601 or 'YYYY-MM-DD HH:MM[:SS]')")
    sp.add_argument("--author-id", help="target author ID (defaults to current authenticated user @me)")
    sp.add_argument("--all", action="store_true", help="allow scanning all channel history (no time cutoff)")
    sp.add_argument("--dry-run", action="store_true", help="preview candidate messages without deleting")
    sp.add_argument("-y", "--yes", action="store_true", help="confirm deletion without prompt")
    sp.add_argument("--delay", type=float, default=0.5, help="delay in seconds between deletes (default 0.5)")
    sp.set_defaults(handler=cmd_delete)

    sp = sub.add_parser("export-forum", help="export every post + attachment of a forum channel (type 15) to a local folder")
    sp.add_argument("channel_id", nargs="?", default=None, help="forum channel alias or numeric id")
    sp.add_argument("--channel-id", dest="channel_id_opt", metavar="ID", help="forum channel id (same as the positional argument)")
    sp.add_argument("--out", default="exported_forum", help="output directory (default: ./exported_forum)")
    sp.add_argument("--no-attachments", action="store_true", help="write post.md / manifest only, skip downloads")
    sp.add_argument("--max-threads", type=int, help="export only the N oldest posts (for a quick test)")
    sp.set_defaults(handler=cmd_export_forum)

    sp = sub.add_parser(
        "export-history", aliases=["export-range"],
        help="export all messages + attachments in a US-Eastern date range (guild and/or channels)")
    sp.add_argument("--guild-id", metavar="ID", help="every readable text/announcement/forum channel and thread in this server")
    sp.add_argument("--channel-id", dest="channel_ids", metavar="ID", nargs="+",
                    help="specific channels, forums or threads (aliases ok)")
    sp.add_argument("--from-date", type=_ymd, required=True, metavar="YYYY-MM-DD", help="first day, 00:00:00 ET")
    sp.add_argument("--to-date", type=_ymd, required=True, metavar="YYYY-MM-DD", help="last day, through 23:59:59 ET")
    sp.add_argument("--author-id", metavar="ID", help="keep only this author's messages")
    sp.add_argument("--out", help="output folder (default: exported_history_<from>_to_<to>)")
    sp.add_argument("--no-attachments", action="store_true", help="record attachments without downloading them")
    sp.set_defaults(handler=cmd_export_history)

    sub.add_parser("channels", help="list configured channel/guild/author aliases").set_defaults(handler=cmd_channels)

    sub.add_parser("status", help="check CDP connectivity").set_defaults(handler=cmd_status)

    sp = sub.add_parser("setup", help="launch Chrome with --remote-debugging-port and open discord.com")
    sp.add_argument("--profile", help="Chrome user-data-dir (defaults to ~/.local/state/discord-cli/chrome-profile)")
    sp.add_argument("--chrome", help="path to Chrome/Chromium binary (auto-detected if omitted)")
    sp.set_defaults(handler=cmd_setup)

    return p


def main() -> int:
    # Windows defaults redirected stdout to the ANSI code page (e.g. GBK),
    # which can't encode every character in Discord messages.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args()
    return args.handler(args) or 0


if __name__ == "__main__":
    sys.exit(main())
