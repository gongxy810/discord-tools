**English** | [简体中文](README.zh-CN.md)

# discord-tools

A small collection of personal Discord tools. Each tool lives in its own folder with its own README.

| Tool | What it does |
| --- | --- |
| [discord-channel-monitor](discord-channel-monitor/) | A lightweight floating Discord monitor for Windows 11 (PyQt6, glass UI). Follows members across several servers and pins signal channels (Current entry / TRIM / STOP OUT) as ⭐ Favorites, with desktop pop-ups, per-row alert sounds and a local message history. Docs: [English](discord-channel-monitor/README.md) / [中文](discord-channel-monitor/README.zh-CN.md). |
| [discord-read-info](discord-read-info/) | A minimal, Windows-friendly Discord read CLI using the REST API: fetch channel history, search a server, download images and delete your own messages. Docs: [English](discord-read-info/README.md) / [中文](discord-read-info/README.zh-CN.md). |

Installation and usage are described in each tool's README.

## UI Display (discord-channel-monitor)

> All screenshots use made-up demo data: fictional servers (*Northwind Options*, *Harbor Traders*), channels (`#alpha-options`, `#spx-0dte-flow`, `#general-chat`, `#swing-ideas`), members (Alex, Maya, Sam, Jordan), placeholder IDs and example contracts. No real account, token or trade is shown.

**Main panel & pop-up stack** (dark with the default accent / light with the *aurora* accent: highlight borders and glow follow Settings → Accent color)

<img src="discord-channel-monitor/assets/screenshots/ui_panel_toasts_dark_en.webp" alt="Main panel and pop-up stack, dark mode" width="860">
<img src="discord-channel-monitor/assets/screenshots/ui_panel_toasts_light_en.webp" alt="Main panel and pop-up stack, light mode" width="860">

- **Main panel (left):** toolbar (language, sound, theme, pin, clear, mark read, settings), Member / Server filters, ticker search with **Signals only**, then the ⭐ Favorite area. Each signal channel keeps its pinned **Current entry** above **TRIM** / **STOP OUT** updates, and mentions are shown as names (`@Alerts`, `@Sam`). Below that is the ordinary message stream: author, server · channel and ET time. A keyword hit gets a highlighted border. Double-click a card to copy its contract (a small "✓ Copied" badge appears); right-click for the menu; click the channel or time to open the message in Discord.
- **Pop-up stack (right):** Favorite pop-ups stay on top with a highlight border and inner glow in your **theme accent colour** until closed; a STOP OUT turns the pop-up grey with a **Closed · hides in 30s** countdown. Ordinary pop-ups stack below without overlapping and hide after 3 minutes by default. Each has a × button; clicking a pop-up opens the panel.

**Settings**

<img src="discord-channel-monitor/assets/screenshots/ui_settings_dark_en.webp" alt="Settings dialog" width="860">

- **Left:** token (masked), language, channel groups, ticker filter, dock edge, active hours with **US Eastern session presets**, strong / noise keyword rules, pop-up stay time and global sound options.
- **Right:** volume, default tone, theme and look, then the **Server + member watches** and **Favorite (signal) channels** sections. Each section has its "Number of …" row with **Mute All** / **Reset** on the same line, and a per-row tone: watches are muted by default, Favorites follow `Default (global: …)`.

More details: [discord-channel-monitor/README.md](discord-channel-monitor/README.md).

## Risk & privacy

> [!WARNING]
> Both tools sign in with your own Discord **user token**. Automating a user account may break Discord's Terms of Service and can get the account limited or banned. Use them only with your own account, at your own risk.

- **Your token is as sensitive as your password.** Never share it, screenshot it or paste it into an issue.
- **Never commit to this repository:** Discord tokens, local config files that contain a token, SQLite history databases, avatar / image caches, logs, `.venv/`, or `.lnk` shortcuts with local paths. `.gitignore` excludes these; check `git status` before every commit anyway.
- The tools run locally and talk only to Discord. They do not send your messages or token to any other service.
