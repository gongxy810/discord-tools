English | [简体中文](README.zh-CN.md)

# discord-read-info — minimal Discord read CLI (Windows-ready)

A small command-line tool that pulls and manages Discord messages through the official
REST API. It needs no DOM scraping, no opencli and no Discord Desktop. Your auth token is
read once, through the Chrome DevTools Protocol (CDP), from a logged-in discord.com tab.
It is then cached locally, so later calls are plain REST requests.

This is a Windows-compatible fork of
[Rouen007/discord_read_info](https://github.com/Rouen007/discord_read_info). It still runs
on macOS and Linux.

## Commands

| Command | What it does |
| --- | --- |
| `fetch <channel>` | Pull channel history (`--days N` / `--hours N`, `--author NAME`, `--out PATH`) |
| `search <guild> "QUERY"` | Search messages across a server (`--channel`, `--author-id`, `--days`, `--max`, `--out`) |
| `images <channel>` | Download image attachments (`--out DIR`, `--all` for every file type, `--from-json PATH`) |
| `delete <channel>` | Delete **your own** messages in a time range (`--dry-run`, `-y`, `--after`, `--before`, `--delay`) |
| `channels` | List the aliases configured in `channels.yaml` |
| `status` | Check whether the CDP endpoint (Chrome debugging port) is reachable |

Plus `setup`, which opens a dedicated Chrome window for the first login or a token refresh.

`<channel>` and `<guild>` can be an alias from `channels.yaml` or a raw numeric Discord ID.

## Windows compatibility

- **File lock:** the token cache lock uses `fcntl` on Linux/macOS and the standard-library
  `msvcrt` on Windows. An empty lock file gets one byte written first. A waiting process
  retries until the lock is free, and the lock is always released on exit. `msvcrt` has no
  shared mode, so on Windows reads also take the lock, but only briefly.
- **Browser detection:** `setup` looks for Chrome in `%ProgramFiles%`, `%ProgramFiles(x86)%`
  and `%LOCALAPPDATA%`, then falls back to Microsoft Edge. You only need `--chrome` for an
  unusual install path.
- **Foreground window:** Chrome is started as a normal visible window. It stays open after
  the terminal that launched it closes.
- **UTF-8:** every file read and write uses `encoding="utf-8"`. When output is redirected to
  a file, it is written as UTF-8 too, so emoji and CJK text don't crash on a GBK system.
- **Paths:** POSIX `chmod` calls are skipped safely on Windows. The default `images` output
  folder uses `tempfile.gettempdir()` instead of `/tmp`.

## Install (Windows PowerShell)

Requires Python 3.10 or later.

```powershell
git clone https://github.com/gongxy810/discord-tools.git
cd discord-tools\discord-read-info

python -m pip install --user pyyaml websockets   # PyYAML is only needed for YAML aliases
python cli.py --help
```

On macOS/Linux, use `python3` instead. You can also symlink `cli.py` onto your PATH as `discord`.

## Configure aliases

Aliases live **outside** the repository, at `%USERPROFILE%\.config\discord-cli\channels.yaml`.
To use a different file, set the `DISCORD_CLI_CONFIG` environment variable.

```powershell
New-Item -ItemType Directory -Force $HOME\.config\discord-cli
Copy-Item channels.example.yaml $HOME\.config\discord-cli\channels.yaml
notepad $HOME\.config\discord-cli\channels.yaml   # fill in your guild / channel IDs
python cli.py channels                            # verify the aliases load
```

## First login (token extraction)

```powershell
python cli.py setup
```

This opens Chrome with `--remote-debugging-port=9222` and a **dedicated profile** in
`%USERPROFILE%\.local\state\discord-cli\chrome-profile`, so your normal browser profile is
not touched. Log in to discord.com in that window once. Then run any fetch to extract the
token:

```powershell
python cli.py fetch <channel-alias> --hours 1
```

The token is cached at `%USERPROFILE%\.local\state\discord-cli\token.json`. After that you
can close Chrome. When the token expires (REST returns 401), the cache clears itself. Run
`setup` and one fetch again to refresh it.

If the window doesn't appear, run `python cli.py status`. When `connected` is `false`, run
`setup` again.

## Examples (Windows paths)

```powershell
# Last 2 days of a channel into a JSON file
python cli.py fetch general --days 2 --out D:\data\general.json

# Search one server
python cli.py search my-guild "earnings" --days 7 --max 200 --out D:\data\search.json

# Download images (default folder: %TEMP%\discord_images_<timestamp>)
python cli.py images general --hours 12 --out D:\data\images
python cli.py images --from-json D:\data\general.json --out D:\data\images

# Delete your own messages: preview first, then delete
python cli.py delete general --hours 2 --dry-run
python cli.py delete general --after "2026-08-30 00:00:00" --before "2026-08-30 12:00:00" -y
```

`delete` only ever touches messages sent by the logged-in account (`@me`). It requires a
time filter or an explicit `--all`, and it is rate-limited (default 0.5 s, with automatic
backoff on HTTP 429).

To use a second Chrome window on another port in parallel:

```powershell
$env:DISCORD_CDP_ENDPOINT = "http://127.0.0.1:9223"; python cli.py fetch general --days 1
```

## Output format

`fetch` and `search` return normalized messages:

```jsonc
{
  "id": "...", "channel_id": "...", "timestamp": "2026-06-23T19:45:12.345000+00:00",
  "author": { "id": "...", "username": "...", "global_name": "..." },
  "content": "...",
  "attachments": [{ "filename": "...", "url": "...", "content_type": "image/png", "size": 123456 }],
  "embeds": [{ "title": "...", "description": "..." }],
  "referenced_message": { "author": "...", "content": "first 200 chars..." }
}
```

Bot posts can be embed-only: `content` is empty and the text is in `embeds[].description`.
`images` also writes a `manifest.json` (id, timestamp, content, filename, local path) to the
output folder.

## What lives where

| Path | In repo? | Purpose |
| --- | --- | --- |
| `cli.py`, `discord_api.py` | yes | the CLI |
| `channels.example.yaml` | yes | config template |
| `config.json`, `SKILL.md`, `CLAUDE.md`, `AGENTS.md` | yes | agent/skill metadata and notes |
| `%USERPROFILE%\.config\discord-cli\channels.yaml` | **no** | your private aliases |
| `%USERPROFILE%\.local\state\discord-cli\token.json` | **no** | cached auth token |
| `%USERPROFILE%\.local\state\discord-cli\chrome-profile\` | **no** | Chrome profile for `setup` |

> ⚠️ Never commit tokens, `channels.yaml` or real channel/guild IDs. Your auth token gives
> full access to your account. Automating a user account may also violate Discord's Terms
> of Service, so use this tool at your own risk.
