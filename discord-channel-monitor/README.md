[English](README.md) | [简体中文](README.zh-CN.md)

# Discord Channel Monitor (Windows)

A lightweight, real-time Discord monitor that floats at the edge of your **Windows 11** desktop. It is built for watching the market: follow specific members across several servers, and keep an eye on options-alert channels.

![Platform](https://img.shields.io/badge/Windows-11-0078D4) ![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)

---

## UI Display

> All screenshots use made-up demo data: fictional servers (*Northwind Options*, *Harbor Traders*), channels (`#alpha-options`, `#spx-0dte-flow`, `#general-chat`, `#swing-ideas`), members (Alex, Maya, Sam, Jordan), placeholder IDs and example contracts. No real account, token or trade is shown.

**Main panel & pop-up stack** (dark with the default accent / light with the *aurora* accent: highlight borders and glow follow Settings → Accent color)

<img src="assets/screenshots/ui_panel_toasts_dark_en.webp" alt="Main panel and pop-up stack, dark mode" width="860">
<img src="assets/screenshots/ui_panel_toasts_light_en.webp" alt="Main panel and pop-up stack, light mode" width="860">

- **Main panel (left):** toolbar (language, sound, theme, text size, pin, clear, mark read, settings), Member / Server filters, ticker search with **Signals only**, then the ⭐ Favorite area. Each signal channel keeps its pinned **Current entry** above **TRIM** / **STOP OUT** updates, and mentions are shown as names (`@Alerts`, `@Sam`). Below that is the ordinary message stream: author, server · channel and ET time. A keyword hit gets a highlighted border. Double-click a card to copy its contract (a small "✓ Copied" badge appears); click it to open the original message in Discord; right-click for the menu.
- **Pop-up stack (right):** Favorite pop-ups stay on top with a highlight border and inner glow in your **theme accent colour** until closed; a STOP OUT turns the pop-up grey with a **Closed · hides in 30s** countdown. Ordinary pop-ups stack below without overlapping and hide after 3 minutes by default. Each has a × button; clicking a pop-up opens the panel.

**Settings**

<img src="assets/screenshots/ui_settings_dark_en.webp" alt="Settings dialog" width="860">

- **Left:** token (masked), language, channel groups, ticker filter, dock edge, active hours with **US Eastern session presets**, strong / noise keyword rules, pop-up stay time and global sound options.
- **Right:** volume, default tone, theme and look, then the **Server + member watches** and **Favorite (signal) channels** sections. Each section has its "Number of …" row with **Mute All** / **Reset** on the same line, and a per-row tone: watches are muted by default, Favorites follow `Default (global: …)`.

## Features

### 1. Multiple servers & members
- In Settings, enter "Server ID + members". Add or remove watch rows as needed (12 by default).
- Each member automatically gets their own card color, so you can tell at a glance who is talking.
- Cards show the real **server name, server icon, channel name and member avatar**. All times are in **US Eastern Time (ET)**.
- Messages stay on the panel (and come back after a restart) until you click **Clear**.
- After connecting, the monitor looks up unknown numeric user IDs in the background and caches the results. It checks the server member profile first, then the user profile if needed. The **Member** filter shows each name with an 18px round avatar. Members added in Settings are looked up after the next successful connection.

### 2. ⭐ Favorite: pinned signal channels

The section title is translated: **Favorite** (en) / **收藏** (zh) / **Favoris** (fr).
- A dedicated area at the top of the panel. Click `+` to add a channel quickly, or set up several rows in Settings (6 by default, up to 15).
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
- Set your own active hours (for example `08:00–17:00` ET), or use the one-click ET presets next to them: **All day** (schedule off), **Market 09:25–16:05** and **Extended 08:00–17:00**.
- **Quiet hours**: the connection stays up and new messages are recorded silently on the panel.
- **Active hours**: new messages also appear in a separate pop-up.
  - **Favorite channels** (Current entry, TRIM, STOP OUT …): the pop-up has a highlight border with a soft inner glow in the current **theme accent colour** (Settings → Accent color; strong-keyword cards use the same highlight) and **never times out**. Once closed out (STOP OUT / ALL OUT / STC) it turns grey. It closes only when you click ×. A newer message from the same channel replaces it in place; different Favorite channels stack below each other.
  - **Ordinary member messages**: the pop-up hides after **5 minutes by default**. Up to 3 are shown at once, newest first. Settings → "Ordinary pop-up stay" offers 1 / 3 / 5 / 15 minutes, a custom time, or until ×; it does not affect Favorite pop-ups.
  - **Stacking:** all pop-ups form one column next to the panel (or the edge tab). Favorite pop-ups always come first, and ordinary pop-ups always start below the last Favorite one, with an 8 px gap. Nothing can cover a Favorite pop-up's text or its × button. Whenever a pop-up appears, is replaced, times out or is closed, the column re-stacks with a short slide, leaving no gaps or overlaps.
  - **Glass:** every pop-up is a see-through rounded glass card over your blurred wallpaper, with the Light / Dark theme tint, matching the main panel.
- The message list shows the newest 300 cards (older ones stay in the local history for 10 days, then they are deleted from this PC automatically; pinned Favorite entries stay). Cards are built once; name and language updates only change their text, so the list never flickers into avatar-only cards.

### 5. Sound alerts (8 built-in tones, your own sounds, one tone per row)
- **8 built-in chat-style tones**, all soft and click-free (0.2–0.45 s), synthesized locally by `tools/generate_notify_sounds.py` into `assets/sounds/`:
  each differs in register, rhythm, pitch contour and timbre, so you can tell them apart by ear:
  - **Classic** (default): soft rounded two-note tone, mid-high.
  - **Blocks**: low wooden marimba knocks, same note twice then a step down.
  - **Cute**: one big upward "bloop" slide plus a tiny high pip.
  - **Ethereal**: one soft, shimmering high bell with a long tail.
  - **Playful**: four quick staccato hops, down then up.
  - **Crisp**: a single, very short, very high glassy tick.
  - **Lively**: a fast rising four-note arpeggio (C6 E6 G6 C7).
  - **Elegant**: a low, warm strummed electric-piano chord.
- **Your own sounds**: Settings → **Manage / import sounds** adds as many local sounds as you like (`.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac`), each with a name, preview and delete.
  - A short `.wav` is copied as-is.
  - Other formats or long audio are cut: enter a start time (e.g. `00:05`) and a length (default 2.5 s, 0.5–10 s). Long `.wav` files are cut without extra software; other formats need [ffmpeg](https://ffmpeg.org/) on your PATH. Without it you get a clear message, never a crash.
  - Imported sounds are stored in `~/.local/state/discord-channel-monitor/custom_sounds/` and appear in every tone drop-down.
- **One tone per row**: every ⭐ Favorite channel row and every server + member row in Settings has a small tone drop-down with **Mute**, **Default (global: …)** and every built-in or imported sound.
  - **Default (global: …)** names the global tone it follows, e.g. `Default (global: Chat - Classic)`, and updates as soon as you change the global tone. It is not a separate copy of that tone.
  - **Mute** plays nothing for that row, not even the global tone.
  - **Defaults:** Favorite channels ring with the global tone; server + member watches are **muted**. A member row saved by an older version without its own tone counts as muted; pick **Default (global)** to hear it again.
  - If a message hits both a Favorite channel and a member watch, the Favorite row decides. A muted member watch never silences a Favorite channel.
  - Each section has its own **Mute All** and **Reset** buttons, right-aligned on the same line as **Number of watches** / **Number of favorites** (both sections are laid out identically). In server + member watches, Reset sets every row to Mute; in Favorite channels, Reset sets every row to Default (global). The buttons only change the dialog; **Save** applies them.
- **Global settings**: on/off switch, quiet-hours mute (on by default), volume (63% on a fresh install, 70% after **Reset**) with **Preview**, and the global default tone (picking one plays it once). **Reset** puts all of it back to the defaults and sets Favorite rows to **Default (global)** and member rows to **Mute**.
- **One-click mute**: the speaker button in the top bar (next to the language button) mutes or unmutes all alert sounds at once; it stays in sync with the switch in Settings.
- History loaded at startup never rings, and a 1.5-second cooldown makes a burst of messages ring once.

#### 📱 Bark phone push
- Settings → **Bark push**: turn it on, pick a level (**Time sensitive** by default, **Active**, **Critical** or **Passive**), and enter your **Bark key**. **Bark server** defaults to `https://api.day.app` or can point at your self-hosted server; the key field also accepts a full push URL.
- Optional: **Bark group** (default `discord`), **Bark expiry** (default 600 s; how long the Bark app keeps the archived message, 0 = never expires), **Bark sound** (default `glass`), **Bark icon** (the speaker's avatar unless you set one) and **Bark title**.
- Step-by-step guide: [Bark phone push setup](#bark-phone-push-setup). A live **Bark preview** in Settings shows the result without sending anything.
- Pushed once per message: every new message in a ⭐ Favorite channel, plus trade signals (entry / trim / stop-out) and **strong keyword** hits in your other monitored channels and members. **Special members** are pushed whatever they write. For everyone else, ordinary chat and noise-keyword messages are not pushed. Loaded history never is.
- **Quiet hours do not mute Bark**: desktop pop-ups stay hidden, but alerts still reach your phone. Use iOS Focus / Do Not Disturb or the Bark switch to silence them.
- Tapping the notification opens the message in Discord.
- The title tells you what set it off: `⭐ #channel · trigger` for a Favorite channel, `👤 author · trigger · #channel` for a signal or keyword elsewhere. The body has the key details, and the message text (about 240 characters). The message link is not shown; tapping the notification opens it.
- Sending runs on background threads with a 3-second timeout, so the window and pop-ups never wait for it. A failed push is only written to `~/.local/state/discord-channel-monitor/bark.log` (key masked); no error dialog interrupts you.
- The key is stored only in your local config (the settings field is masked), or set it with the environment variables `BARK_DEVICE_KEY` / `BARK_SERVER`. `config.example.json` holds empty placeholders only.

### 6. Edge tab & read status
- The top-left corner of the panel and the edge tab show **your Discord avatar and display name** while connected. A valid token is enough to connect: channels and members can be added later. The dot is red only when the token was rejected, a check failed or is cooling down, or the connection dropped; it is grey while connecting.
- The edge tab has a **red unread badge** (`99+` above 99).
- Header buttons:
  - **Mark all as read**: resets the unread count without deleting anything.
  - **Clear**: clears the current message stream.
  - **Minimize**: minimizes to the taskbar.
  - **Quit**: disconnects and exits.
- **Remembers where you left it**: the panel reopens at its last position and size (Settings → *Remember last window position & size*, on by default). The small edge tab or a minimised window never overwrites the saved size, and if that position was on a monitor that is no longer connected, the panel opens centred on the main screen instead. Turn the switch off to always start at the default size in the centre.

### 7. Windows 11 glass UI & personalization
- Floating glass, like iPhone notifications: the header, filters and every message card are separate 20px rounded pills of lightly blurred wallpaper; between them the desktop wallpaper shows sharp (other windows behind the panel are not visible).
- **One glass, day and night**: light and dark mode share the same layers, a barely visible veil (under 10%) and a 1px specular rim. Right-click the sun / moon button to follow the Windows theme.
  - Dark: clear glass with bright `#F1F5F9` text over the dimmed wallpaper.
  - Light: clear glass with crisp dark text; the wallpaper keeps its own colours, only very dark parts are lifted.
  - Buttons and filters are faint glass with a 1px edge, slightly brighter on hover. Message and ⭐ Favorite cards are quiet glass that brightens slightly under the mouse. Current entry, TRIM, STOP OUT and member colours are tinted glass with a clear 1px border.
- **Instant theme switch**: switching between light and dark only recolours what is on screen; message cards are never rebuilt, so it stays smooth with hundreds of messages.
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

### 9. Intraday tools
- **Text size**: **A−** / **A+** in the toolbar scale the message area (Favorites, message cards and filters) from 80% to 160% in 10% steps. Hover to see the current size. The toolbar, Settings and pop-ups keep their size, and the choice is saved (`font_scale`).
- **Readable mentions**: `<@&role>`, `<@user>` and `<#channel>` in cards and pop-ups show as `@role name`, `@user name` and `#channel name`. Names come from what the app already learned from Discord (server roles, mentioned users, channels); unknown ones show as `@role` / `@user` / `#channel` instead of long numbers. This also applies to the Favorite area and the pinned bar. When a server's role list is unknown (history messages carry no server ID), the app maps channel → server and reads that server's roles once with your token, then caches them.
- **Copy & jump**:
  - Double-click a card, a Favorite message or the pinned bar (body, author or avatar) to copy the option contract in it (`712C`, `SPX 7070p`, `QQQ 645c`), or the whole text if there is none. A small rounded, translucent "✓ Copied" badge (matching the dark or light theme) appears by the cursor and fades out after about a second; it never takes focus or blocks clicks.
  - Right-click a card or pop-up: **Copy text**, **Copy contract …**, **Open in Discord**.
  - Click a card, a Favorite message or the pinned bar to open the original message in the Discord desktop app (`discord://-/channels/{guild}/{channel}/{message}`), or in the browser if the app isn't installed. The jump waits about half a second to tell a click from a double-click; the server · channel and time labels jump at once. Images, attachments and buttons keep their own clicks, and dragging to select text never jumps.
  - Raw Discord message links are hidden in the list. Other links stay visible.
- **Closed positions**: when a Favorite channel posts `STOP OUT` / `ALL OUT` / `STC`, its pinned pop-up turns grey with a **Closed · hides in 30s** badge and closes itself after the countdown, so you never mistake it for an open position.
- **Keyword rules** (Settings, `|`-separated, regex allowed, whole words, case-insensitive):
  - **Strong keywords** (default `ENTRY|TRIM|STOP|SL|TP|ALL OUT|BTO|STC|ema|support|suport|flip|resistance|resistence|reject|out|calls?|puts?|longs?|shorts?|iwm|spy|qqq|tsla|nvda|amzn|aapl|mu|enter|add|hold|candles?|lod|hod`): the card and the pop-up get a highlighted border.
  - **Noise keywords** (default `good morning|gm|recap`): shown as a plain card only, with no pop-up (and no pinned pop-up for Favorite channels). Noise wins when both match. An invalid regex gets a red edge and is matched as plain words meanwhile.
- **Quick filter** at the top of the panel: type a ticker or keyword (`SPX`, `QQQ`) to filter the cards live, or press **Signals only** to show only entries, trims and stop-outs / closes (plus strong-keyword hits). It works together with the member and server drop-downs.
- **Connection drops**: while the Discord Gateway is down or reconnecting, an amber notice shows under the header and the tray icon gets a coloured dot, with a one-time tray notification. After the reconnect, the app's usual catch-up fetches the recent history; up to the 3 newest Favorite messages per channel that arrived during the gap are counted as unread, and the newest gets its pinned pop-up. Messages that arrive while the catch-up is still running are shown, announced and pushed at once. When Discord asks the app to reconnect it does so immediately, and after a network outage it reconnects as soon as Windows reports the network is back. Every message is handled once, by message ID.
- **Tray icon** (right-click): **Show / hide panel**, **Clear all pop-ups**, **Toggle light / dark**, **Mute all sounds** (in step with the header speaker button), **Open config folder** and **Quit**. Left-click shows or hides the panel.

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

### Gateway errors 4003 and 4004

- **Gateway 4003** means the session was not authenticated. The monitor stops at once and does not submit the same token again.
- **Gateway 4004** means Discord rejected the credentials. The monitor stops, keeps local history, and displays a **Settings** button. Changes to the theme, channels, or favorites will not resubmit the rejected credentials.
- After either error, the config file keeps a SHA-256 fingerprint of the rejected token (`rejected_token`), so a restart does not submit it again. Saving a different token, or clearing the field and saving, removes the fingerprint. If you clear the token and save, the field stays empty on the next launch.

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

### Default look on first start

With no local config file, a new download uses `FRESH_INSTALL_SETTINGS` in `ui_window.py`: English, light theme, aurora accent, a 479 × 1032 window, 98% opacity (Settings → **Window opacity**, 20–100%), auto-hide on the right edge, quiet hours prepared for 08:00–17:00 ET but switched off, the built-in strong / noise keywords, 12 empty member watch rows and 6 empty Favorite rows. `config.example.json` shows the same values. Later changes are saved in `~/.local/state/discord-channel-monitor/accounts/<account>/config.json` on your computer and never enter the repository. You enter the token, the Bark key and the server / channel / member IDs yourself.

### Run the tests (optional)

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe app_entry.py --smoke-test
```

---

## Bark phone push setup

Get alerts on your iPhone through the free [Bark](https://github.com/Finb/Bark) app. The push switch is on by default, but **nothing is sent until you enter a Bark key**.

### 1. Prepare
1. Install **Bark** from the App Store, open it and allow notifications.
2. Bark's home page shows a test URL such as `https://api.day.app/YOUR_BARK_DEVICE_KEY/...`. Copy the part in the place of `YOUR_BARK_DEVICE_KEY`: that is your **Device Key**.

> Anyone with your Device Key can send notifications to your phone. Don't share it, screenshot it or commit it.

### 2. Turn it on
1. Open **Settings** and scroll to **Bark push**.
2. Tick **Push Favorites, trade signals and strong keywords to my phone (Bark)**.
3. Paste your key into **Bark key** (`bark_device_key`). Leave **Bark server** at `https://api.day.app` unless you host your own.
4. Click **Save**.

Settings are stored only in `~/.local/state/discord-channel-monitor/accounts/<account>/config.json` on your PC:

```json
{
  "bark_enabled": true,
  "bark_device_key": "YOUR_BARK_DEVICE_KEY",
  "bark_server_url": "https://api.day.app",
  "bark_group": "discord",
  "bark_level": "timeSensitive",
  "bark_ttl": 600,
  "bark_sound": "glass",
  "bark_icon": "",
  "bark_title": ""
}
```

| Setting | Default | What it does |
| --- | --- | --- |
| `bark_enabled` | `true` (sends nothing without a key) | Turns push on or off |
| `bark_device_key` | empty | Your Device Key, or a full push URL |
| `bark_server_url` | `https://api.day.app` | Bark server |
| `bark_group` | `discord` | Group in Notification Center and the Bark app |
| `bark_level` | `timeSensitive` | Also `active`, `critical` or `passive` |
| `bark_ttl` | `600` | Seconds the Bark app keeps the message; 0 = never expires |
| `bark_sound` | `glass` | Bark ringtone name |
| `bark_icon` | empty | Your own icon link; empty = the speaker's avatar |
| `bark_title` | empty | Your own title; empty = the formats in section 4 |

To keep the key out of the file, leave **Bark key** empty and set the environment variable `BARK_DEVICE_KEY` instead (`BARK_SERVER` for the server).

### 3. What gets pushed

| Message | Pushed? |
| --- | --- |
| Any new message from a 🔔 **special member**, noise keywords included | ✅ |
| Any new message in a ⭐ Favorite channel | ✅ |
| Entry / trim / stop-out signal in your other monitored channels or members | ✅ |
| **Strong keyword** hit in your other monitored channels or members | ✅ |
| Ordinary chat from anyone else outside Favorites | ❌ |
| Anything else matching a **noise keyword** (Favorites too) | ❌ |
| History loaded at startup | ❌ |

**Special members** are managed in Settings, below the member watches: pick them from the drop-down, which always lists the members in the watch rows above. There is no limit, and changes apply at once. The list is saved as `special_members` in the config file. If a special member posts the same text again in the same channel within 10 seconds, it is pushed only once.

Each message is pushed once. Quiet hours mute desktop pop-ups but **not** Bark.

After a reconnect, the newest missed message of each Favorite channel may still be pushed.

**Too many pushes?** In Settings, edit **Strong keywords** (default `ENTRY|TRIM|STOP|SL|TP|ALL OUT|BTO|STC|ema|support|suport|flip|resistance|resistence|reject|out|calls?|puts?|longs?|shorts?|iwm|spy|qqq|tsla|nvda|amzn|aapl|mu|enter|add|hold|candles?|lod|hod`). Remove short or common words such as `SL`, `TP` and `STOP`, or add words you don't care about to **Noise keywords**. Both lists also control the highlighted desktop pop-ups. Entry / trim / stop-out signals are detected separately, so they are pushed even without a strong keyword.

### 4. What a push looks like

**⭐ Favorite channel**: the channel comes first, then what triggered it.

```text
⭐ #spx-alerts · ENTRY
Sam · SPX 7000c · 01-02 10:04:05 ET
BTO SPX 7000c @ 2.10, small size
```

**👤 Signal or keyword from another monitored channel or member**: the author comes first, then the signal or keyword, then the channel.

```text
👤 Sam · Keyword TP · #trading-floor
Example Server · 01-02 10:04:05 ET
TP 1 is close, watch the level
```

The trigger is one of:
- `ENTRY`, `TRIM`, `STOP OUT`, or `CLOSED` (ALL OUT / STC)
- `Keyword …`: the strong keywords found, when there is no signal
- `New message`: any other message in a Favorite channel

`Keyword` and `New message` follow the app language. A monitored member posting in a Favorite channel is pushed once, in the ⭐ format. Tap the notification to open the message in Discord.

### 5. Icon, name and sound

**Icon**: pushes show the avatar of whoever posted the message. It needs iOS 15 or later. The order is:
1. **Bark icon** (`bark_icon`), if you filled one in. It replaces the avatar on every push. Paste a public `https://` link to a square PNG or JPG, for example `https://example.com/icon.png`; anything that isn't `https://` is ignored.
2. The speaker's Discord avatar: their avatar for that server, then their global avatar, then Discord's default avatar. For webhooks, bots and embed-only messages without an avatar, the embed's author icon is used before the default one.
3. If the message has no avatar data, the app / shortcut icon you picked in Settings → **App icon**.

Your phone downloads the picture from `cdn.discordapp.com` (avatars) or `raw.githubusercontent.com` (app icons). If it can't reach them, the notification still arrives, with Bark's own icon. Local file paths are never sent.

**Name (`bark_title` and `bark_group`)**
- **Title** is the bold first line of the notification. The default formats are shown in section 4. To change it, fill in **Bark title** with your own text and any of these fields: `{server}`, `{channel}`, `{author}`, `{trigger}`, `{status}` (signals only), `{contract}`, `{time}`. Your title then replaces both default formats. Separate parts with ` · `; a part that ends up empty is dropped.
  - Example: `{status} · {contract} · {author}` shows `ENTRY · SPX 7000c · Sam`.
- **Group** (default `discord`) is not shown in the title. It stacks notifications together in Notification Center and sorts the message history in the Bark app. Change it in **Bark group**.
- The app name "Bark" itself can't be changed.

**Sound (`bark_sound`)**: the default is `glass`. To change it, open the sound list in the Bark app to hear the built-in tones, then type the exact name into **Bark sound**, without `.caf`. Examples: `alarm`, `bell`, `chime`, `minuet`, `horn`, `silence`. An empty field goes back to `glass`. `silence`, and **Bark: mute** on a special member, are always sent at the `passive` level: the message is only listed in Notification Center, with no sound and no screen wake.

### 6. Preview it in Settings

<img src="assets/screenshots/ui_bark_preview_dark_en.webp" alt="Bark preview: Favorite entry, member trim, strong keyword and bot card" width="860">

**Bark preview**, below the Bark fields in Settings, shows what a push will look like. It works without a device key and while Bark push is off.

1. Pick an example from the list: Favorite new message or `ENTRY`; member `ENTRY`, `TRIM`, `STOP OUT` or strong keyword; a bot / embed card; or a message without avatar data.
2. Edit any Bark field, the app icon or the strong / noise keywords. The preview updates as you type, before you save.
3. Below the card you can check the group, sound, level, expiry, where the icon comes from, and the link a tap opens. If your keyword rules would block the example, the preview says it would not be pushed.

The preview is drawn on your PC with made-up messages. It sends and downloads nothing, so avatars appear as an initial and a custom icon as a ★. It shows the sound's name but doesn't play it, and can't tell whether the name or the icon link actually works.

### 7. Troubleshooting
- Failed pushes are written to `~/.local/state/discord-channel-monitor/bark.log` (on Windows, `~` is `%USERPROFILE%`). The key is masked automatically. The file only appears after the first failure.
- `no valid device key`: the key is empty or contains invalid characters. Copy it again.
- `HTTP 400`: usually a wrong or expired key. Compare it with the one in the Bark app.
- `ConnectionError` / `ConnectTimeout` / `ReadTimeout`: the PC couldn't reach the Bark server within 3 seconds. Check the network, proxy or server address.
- Nothing in the log and nothing on the phone: check iOS notification permission and Focus mode for Bark, then check that the message matches the table above.

## Privacy & safety

- **Your token is as sensitive as your password**:
  - Never send it to anyone, screenshot it or upload it anywhere.
  - If you think it leaked, change your Discord password right away; the old token stops working.
- After copying the token you **can close the browser tab**; monitoring keeps running. But **do not click "Log Out"**: that invalidates the token and you would need a new one.
- **Your data stays on your computer and is never uploaded**:
  - Each account has its own folder, `~/.local/state/discord-channel-monitor/accounts/<account>/`, with its settings, history and connection log. The folder name is a short hash of the token.
  - If you already use one account when files of the older single-account version are found, they are kept apart in `accounts/_legacy/`. The first time you sign in with another account, the monitor asks whether they belong to it.
  - Avatar and image caches, imported sounds: `~/.local/state/discord-channel-monitor/`
  - Files under the older names (`~/.<name>_tape_monitor_config.json`, `~/.local/state/<name>-tape-monitor/`) are moved here automatically at the next start.
- **Bark push is the one exception, and it only works after you enter a Bark key.** Once it is active, the short summary of each pushed alert, its Discord message link and the speaker's avatar link go to the Bark server you choose, and from there to Apple's push service.
- The tool only reads messages; it never sends anything for you. Using a user token is automation; judge the risk under Discord's Terms of Service yourself.
