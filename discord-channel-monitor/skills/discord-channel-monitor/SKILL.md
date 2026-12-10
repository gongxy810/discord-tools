---
name: discord-channel-monitor
description: Start and maintain the local Windows Discord member monitor (liquid-glass floating window).
---

# Discord Monitor (Windows)

Read the [project README](../../README.md) for setup, configuration and file layout.

## Start monitoring

- Launch with `Discord Monitor.lnk`, `run.bat`, or `.venv\Scripts\pythonw.exe app_entry.py` from the project root.
- A second launch raises the running instance instead of opening another listener.
- For source edits and offline troubleshooting, do not start a live Discord connection.

## Maintenance

- Keep credentials, message exports, local databases and caches out of the repository.
- Keep REST calls serialized through `discord_request_budget` and honour server cooldowns.
- Verify with the unit tests and `app_entry.py --smoke-test` (both offline).
