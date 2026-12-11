**English** | [简体中文](README.zh-CN.md)

# discord-tools

A small collection of personal Discord tools. Each tool lives in its own folder with its own README.

| Tool | What it does |
| --- | --- |
| [discord-channel-monitor](discord-channel-monitor/) | A lightweight floating Discord monitor for Windows 11 (PyQt6, glass UI). Follows members across several servers and pins signal channels (Current entry / TRIM / STOP OUT) as ⭐ Favorites, with desktop pop-ups, per-row alert sounds and a local message history. Docs: [English](discord-channel-monitor/README.md) / [中文](discord-channel-monitor/README.zh-CN.md). |
| [discord-read-info](discord-read-info/) | A minimal, Windows-friendly Discord read CLI using the REST API: fetch channel history, search a server, download images and delete your own messages. Docs: [English](discord-read-info/README.md) / [中文](discord-read-info/README.zh-CN.md). |

Installation and usage are described in each tool's README.

## Risk & privacy

> [!WARNING]
> Both tools sign in with your own Discord **user token**. Automating a user account may break Discord's Terms of Service and can get the account limited or banned. Use them only with your own account, at your own risk.

- **Your token is as sensitive as your password.** Never share it, screenshot it or paste it into an issue.
- **Never commit to this repository:** Discord tokens, local config files that contain a token, SQLite history databases, avatar / image caches, logs, `.venv/`, or `.lnk` shortcuts with local paths. `.gitignore` excludes these; check `git status` before every commit anyway.
- The tools run locally and talk only to Discord. They do not send your messages or token to any other service.
