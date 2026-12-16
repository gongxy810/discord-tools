**English** | [简体中文](README.zh-CN.md)

# discord-tools

A personal collection of Discord / X (Twitter) tools, mainly for Windows 11. Each subfolder is an independent tool with its own dependencies and configuration.

> Detailed feature docs live in each tool's own README (`discord-channel-monitor/README.md`, `discord-read-info/README.md`, `tweetcord/docs/README.md`).

## Layout

```text
discord-tools/
├── discord-channel-monitor/   # Desktop channel monitor & notifier (PyQt6)
│   ├── app_entry.py           #   entry point
│   ├── run.bat                #   double-click launcher (uses this folder's .venv)
│   ├── requirements.txt
│   ├── config.example.json    #   sample config (the real config is not in the repo)
│   ├── assets/ tools/ tests/ skills/
│   └── .venv/                 #   dedicated virtualenv (gitignored)
├── discord-read-info/         # Discord read / export / curate CLI
│   ├── cli.py                 #   main entry (fetch / search / export-* ...)
│   ├── discord_api.py         #   REST + CDP token extraction
│   ├── forum_export.py  history_export.py  bundle_export.py
│   ├── curate_export.py drive_import.py    fetch_linked_docs.py
│   ├── channels.example.yaml  #   sample alias config
│   ├── tests/
│   └── exported_*/            #   exported data (gitignored)
├── tweetcord/                 # X (Twitter) tweets -> Discord channel forwarding bot
│   ├── bot.py                 #   entry point
│   ├── cogs/ core/ src/ configs/ locales/ test/ docs/
│   ├── configs.example.yml  compose.yml  Dockerfile
│   └── .env  configs.yml  *.tw_session  data/   # local state (gitignored)
├── .gitignore
├── README.md                  # English
└── README.zh-CN.md            # Simplified Chinese
```

| Folder | Purpose |
| --- | --- |
| `discord-channel-monitor/` | Windows floating window: multi-server / multi-member watching, pinned favorite channels (Current entry / TRIM / STOP OUT), desktop pop-ups, per-row alert sounds, Bark phone push, local history. |
| `discord-read-info/` | Read channel history via the REST API, search, download images, delete your own messages; plus scripts for forum / date-range export, bundling, and uploading to Google Drive. |
| `tweetcord/` | Watches X accounts and forwards tweets to Discord channels (based on upstream Tweetcord, with a per-channel keyword filter `/customize keywords` and X rate-limit `retry_after` backoff). |

---

## 1. discord-channel-monitor

**Requirements**: Windows 11, Python 3.11+. Dependencies are in `requirements.txt` (PyQt6, websockets, python-socks, requests, exchange-calendars, tzdata; Pillow only for `tools/crop_icons.py`). This folder has its **own** `.venv`.

**Create the environment**

```powershell
cd D:\codes\discord-tools\discord-channel-monitor
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Run**

```powershell
.\run.bat                                   # or
.\.venv\Scripts\pythonw.exe app_entry.py    # no console window
```

Desktop shortcut `Discord Monitor.lnk` (the repo ignores `*.lnk`): Target `...\discord-channel-monitor\.venv\Scripts\pythonw.exe`, Arguments `app_entry.py`, Start in this folder, Icon `assets\app_icon.ico`. Recreate it if the folder moves (command in `discord-channel-monitor/README.md`). A second launch just raises the running instance.

**Config and data (all in your user profile, not in the repo)**

| What | Where |
| --- | --- |
| Settings (incl. token, Bark key) | `~/.dennis_tape_monitor_config.json` |
| Message history, avatar / image / name caches, custom sounds, logs | `~/.local/state/dennis-tape-monitor/` |
| Token cache, request budget | `~/.local/state/discord-cli/` |

After the first launch, open Settings (top right) and enter your token and the servers / members to watch. Bark can also be set via the env vars `BARK_DEVICE_KEY` / `BARK_SERVER`.

**Tests**

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests
```

---

## 2. discord-read-info

**Requirements**: Python 3. Third-party deps: `websockets`, `pyyaml`; only `drive_import.py` additionally needs `google-api-python-client` and `google-auth-oauthlib`. The folder has no `requirements.txt` or `.venv`: create your own venv, or temporarily reuse `discord-channel-monitor/.venv` (it has websockets; install pyyaml if missing).

**Getting the token**: run `setup` to launch Chrome with a remote-debugging port and log in to discord.com; the CLI then reads the token over CDP (default endpoint `http://127.0.0.1:9222`, override with the `DISCORD_CDP_ENDPOINT` env var).

**Config and data**

| What | Where |
| --- | --- |
| Aliases (guild / channel / author) | `~/.config/discord-cli/channels.yaml` (template: `channels.example.yaml`; override with `DISCORD_CLI_CONFIG`) |
| Token cache, Chrome profile | `~/.local/state/discord-cli/` |
| Export output | By default `exported_forum/`, `exported_history_*/` etc. in the current directory (`exported_*/` is gitignored) |
| `config.json` | Skill metadata only (name / description / examples); contains no secrets and is tracked |

**CLI commands** (run `python cli.py <command> -h` for options)

```powershell
cd D:\codes\discord-tools\discord-read-info
python cli.py setup                                  # launch Chrome and open discord.com
python cli.py status                                 # check CDP connectivity
python cli.py channels                               # list configured aliases
python cli.py fetch <channel_id> --days 3 --out out.json
python cli.py search ...                             # server-wide search
python cli.py images <channel_id> ...                # download image attachments
python cli.py delete <channel_id> ...                # delete your own messages (careful)
python cli.py export-forum <forum channel> --out exported_forum [--no-attachments] [--max-threads N]
python cli.py export-history --guild-id ID --from-date 2026-12-01 --to-date 2026-12-11 [--channel-id ID ...] [--author-id ID] [--out DIR]
python cli.py export-range  ...                      # same as export-history
```

**Export / curation scripts** (standalone, re-runnable)

| Script | Purpose |
| --- | --- |
| `forum_export.py` | Export every post and attachment of a forum channel (type 15); waits out HTTP 429 and retries; re-runs skip already-downloaded attachments. |
| `history_export.py` | Export messages and attachments in a US-Eastern date range for a whole guild or specific channels / threads; writes `history_manifest.json`, `summary.md`, `attachments/`. |
| `bundle_export.py <export_dir>` | Turn an `export-history` folder into an analysis-ready bundle: image catalog, files & links list, per-channel / per-topic summaries. |
| `curate_export.py <export_dir>` | Build `<export_dir>/curated_analysis/` using keyword rules (read-only on the raw export). |
| `fetch_linked_docs.py <export_dir>` | Save the Google Docs / Gemini share pages listed in curated_analysis (public access only). |
| `drive_import.py` | Upload a forum export to Google Drive (needs `credentials.json`; state kept in `.drive_import_state.json`). |

**Tests**: `python -m pytest -q tests` (requires pytest).

---

## 3. tweetcord

**Requirements**: Python + a Discord bot. Dependencies are in `requirements.txt` (discord.py 2.7.1, tweety-ns 2.5.3, python-dotenv, pyyaml, aiosqlite). **No `.venv` is bundled**; create one before running:

```powershell
cd D:\codes\discord-tools\tweetcord
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Config and data (all gitignored)**

| File | Contents |
| --- | --- |
| `.env` | `BOT_TOKEN` (Discord bot), `TWITTER_TOKEN`, `DATA_PATH` |
| `configs.yml` | Runtime settings; template `configs.example.yml`; `configs/configs.generated.yml` is generated by the app |
| `acc1.tw_session` | X login session |
| `data/tracked_accounts.db` | SQLite database of tracked accounts |
| `console.log` | Runtime log |

**Run**

```powershell
.\.venv\Scripts\python.exe bot.py
# or Docker: docker compose up -d   (see compose.yml; mounts ./data and ./configs.yml)
```

**Discord slash commands** (admin permission required): `/add notifier`, `/remove notifier`, `/customize settings`, `/customize keywords` (per-channel keyword filter), `/customize translation`, `/list users`, `/sync`. More in `tweetcord/docs/`.

**Tests**: `pip install -r requirements-dev.txt`, then run `pytest` inside `tweetcord/`.

---

## Privacy & security

The following are **local sensitive state**. They are ignored by `.gitignore` and must **never be committed to GitHub**:

- `.env`, `.env.*` (bot token, X token)
- `*.tw_session` (X login session)
- `configs.yml`, `configs.generated.yml`
- `*.db`, `*.sqlite` (e.g. `tracked_accounts.db`)
- `token*.json`, `credentials.json`, `client_secret*.json`, `*service-account*.json`, `.drive_import_state.json*`
- `*.key`, `*.pem`
- `exported_*/` (exported chats and attachments, containing other people's data)
- `.venv/`, `__pycache__/`, `.pytest_cache/`, `*.log`, `*.lnk`
- `~/.dennis_tape_monitor_config.json`, `~/.local/state/...`, `~/.config/discord-cli/` in your user profile (outside the repo anyway)

Pre-commit self-check:

```powershell
git status --short --ignored
git diff --cached --name-only
```

> [!WARNING]
> `discord-channel-monitor` and `discord-read-info` use your own Discord **user token**. Automating a user account may violate Discord's Terms of Service; use at your own risk. A token is as sensitive as a password: never screenshot, paste or share it.
