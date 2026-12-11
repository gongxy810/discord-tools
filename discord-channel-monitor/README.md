[English](README.md) | [简体中文](README.zh-CN.md)

# Discord Channel Monitor (Windows)

A lightweight, real-time Discord monitor that floats at the edge of your **Windows 11** desktop. It is built for watching the market: follow specific members across several servers, and keep an eye on options-alert channels.

![Platform](https://img.shields.io/badge/Windows-11-0078D4) ![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)

---

## Features

### 1. Multiple servers & members
- In Settings, enter "Server ID + members". Add or remove watch rows as needed (8 by default).
- Each member automatically gets their own card color, so you can tell at a glance who is talking.
- Cards show the real **server name, server icon, channel name and member avatar**. All times are in **US Eastern Time (ET)**.
- Messages stay on the panel (and come back after a restart) until you click **Clear**.
- Member IDs are turned into names automatically: on connect and whenever you save Settings, unknown numeric user IDs are looked up in the background (server member profile first, then the user profile, rate-limited) and cached. The **Member** filter then shows each member's name with an 18px round avatar, even before they post.

### 2. ⭐ Favorite: pinned signal channels
- A dedicated area at the top of the panel. Click `+` to add a channel quickly, or set up several rows in Settings (5 by default, up to 15).
- **Two levels of folding**:
  - A global switch in the title row, `Collapse | 3 ch. | All`: title only / first 3 channels / every channel.
  - A switch on each channel card, `Collapse / 3 msgs / All`: how many messages to show.
  - Both choices are remembered.
- **Local entry detection (no AI API needed)**: regular expressions recognize entry alerts and pin them at the top of the card as `📌 Current entry`. Plain text and Discord embed cards both work, for example:
  - `Lotto 715P @ 50`
  - `BTO $QQQ 720p`
  - `IWM 266p`
  - `$SPX 7430c @ 2.4`
- **Signal highlighting**: `TRIM` (amber) and `STOP OUT` (rose) messages are highlighted. After a stop-out, the pinned entry is tagged "Stop Out hit".

### 3. Image thumbnails & full-size preview
- Charts and screenshots are downloaded and cached in the background.
- Cards show thumbnails. Click one to open a large preview that zooms with the mouse wheel.

### 4. Active / quiet hours & pop-up alerts
- Set your own active hours (for example `08:00–17:00` ET).
- **Quiet hours**: the connection stays up and new messages are recorded silently on the panel.
- **Active hours**: new messages also appear in a separate pop-up. It stays for 1 / 3 / 5 / 15 minutes, a custom time, or until you close it with ×.

### 5. Sound alerts
- New live messages play a soft, short chat-style "double drop" tone (`assets/sounds/notify_wechat.wav`, synthesized locally by `tools/generate_notify_sound.py`).
- History loaded at startup never rings, and a 1.5-second cooldown makes a burst of messages ring once.
- Muted automatically during quiet hours (can be turned off).
- In Settings: an on/off switch, the quiet-hours mute, a volume slider (70% by default) with a **Preview** button, and the tone file: the default, or any local `.wav` you choose (**Reset** returns to the default).

### 6. Edge tab & read status
- The top-left corner of the panel and the edge tab show **your Discord avatar and display name** while connected. When disconnected they show a red dot and `Discord Monitor`.
- The edge tab has a **red unread badge** (`99+` above 99).
- Header buttons:
  - **Mark all as read**: resets the unread count without deleting anything.
  - **Clear**: clears the current message stream.
  - **Minimize**: minimizes to the taskbar.
  - **Quit**: disconnects and exits.

### 7. Windows 11 liquid-glass UI & personalization
- Native DWM acrylic blur.
- One-click dark / light mode, applied everywhere.
- 6 accent colors.
- Use your own background image and adjust its overlay.
- 8 app icons to choose from; the choice applies to the taskbar, the window and the desktop shortcut.
- The panel and the Settings dialog can be resized from all 8 edges and corners; sizes are remembered.

### 8. Chinese / English / French, switched live
- The header has a language button (left of the dark/light button) showing `中` / `EN` / `FR`.
- Click it for a small menu: `中文`, `English`, `Français`. The current language is ticked.
- The panel, pop-up, Settings dialog, edge tab and image preview switch **immediately**, with no restart. The choice is saved in the config (`language`).
- You can also switch in Settings; **Cancel** restores the previous language.
- Messages written by Discord members are always shown exactly as written; they are never translated.

---

## Quick start

### Requirements
- Windows 11
- Python 3.11 or newer (from [python.org](https://www.python.org/downloads/); tick *Add Python to PATH* during setup)

### Install
Open PowerShell in the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Start
- Double-click **`run.bat`**, or
- Use the **Discord Monitor** desktop shortcut, or press **`Ctrl + Alt + D`**.

**Create the desktop shortcut (once)**: run this in PowerShell in the project folder. It creates a "Discord Monitor" shortcut on the desktop with the `Ctrl + Alt + D` hotkey. When you change the app icon in Settings, the shortcut icon follows.

```powershell
$s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Discord Monitor.lnk")
$s.TargetPath = "$PWD\.venv\Scripts\pythonw.exe"; $s.Arguments = "app_entry.py"
$s.WorkingDirectory = "$PWD"; $s.IconLocation = "$PWD\assets\app_icon.ico,0"; $s.Hotkey = "CTRL+ALT+D"; $s.Save()
```

On first start, click ⚙ **Settings** (top right), enter your token and the servers / members to watch, and save. Monitoring starts right away.

### Getting your token and IDs

**Turn on Developer Mode**: Discord → User Settings → Advanced → enable "Developer Mode". You can then right-click to "Copy ID":

| What you need | How to get it |
| --- | --- |
| Server ID | Right-click the server icon on the left → Copy Server ID |
| Channel ID | Right-click the channel name → Copy Channel ID |
| User ID | Right-click the member's avatar or name → Copy User ID (a username also works) |

**Get your Discord user token** (open discord.com in a browser and log in):
1. Press `F12` to open the developer tools and go to the **Network** tab.
2. Click any channel in Discord so the page sends a request.
3. Click a request to `discord.com/api` and find `authorization` under **Request Headers**. Its value is your token.

### Run the tests (optional)

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app_entry.py --smoke-test
```

---

## Privacy & safety

- **Your token is as sensitive as your password**:
  - Never send it to anyone, screenshot it or upload it anywhere.
  - If you think it leaked, change your Discord password right away; the old token stops working.
- After copying the token you **can close the browser tab**; monitoring keeps running. But **do not click "Log Out"**: that invalidates the token and you would need a new one.
- **Your data stays on your computer and is never uploaded**:
  - Config file: `~/.dennis_tape_monitor_config.json`
  - Message history, avatar and image caches: `~/.local/state/dennis-tape-monitor/`
- The tool only reads messages; it never sends anything for you. Using a user token is automation; judge the risk under Discord's Terms of Service yourself.
