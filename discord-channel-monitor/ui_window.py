import contextlib
import hashlib
import time
import shutil
import sqlite3
import sys
import json
import os
from pathlib import Path
import re
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QSize, QTime, Qt, QPoint, QPointF, QRect, QRectF, pyqtSignal, QObject, QTimer, QEvent, QUrl
from PyQt6 import sip
from PyQt6.QtNetwork import QLocalServer, QLocalSocket, QNetworkInformation
from PyQt6.QtWidgets import (
    QMessageBox,
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QScrollArea, QFrame, QPushButton, QLineEdit, QDialog,
    QFormLayout, QGraphicsDropShadowEffect, QStyle, QSlider, QCheckBox,
    QSizeGrip, QSizePolicy, QComboBox, QSpinBox, QTimeEdit, QFileDialog, QGridLayout,
    QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QMenu, QListWidget, QListWidgetItem,
    QDoubleSpinBox
)
from PyQt6.QtGui import QColor, QFont, QCursor, QIcon, QPixmap, QPainter, QPainterPath, QPen, QDesktopServices, QActionGroup, QImageReader, QGuiApplication

from app_paths import (ACCOUNTS_DIR, ACTIVE_ACCOUNT_PATH, BARK_LOG_PATH, CONFIG_PATH, DATA_DIR,
                       HISTORY_DB_PATH, IMAGE_DIR as IMAGE_CACHE_DIR, NAMES_PATH, SHARED_DIR,
                       OLD_DATA_DIR, adopt_old_files, write_private_text)
from account_profile import (
    account_id_for_token,
    active_profile,
    bootstrap_account_profile,
    claim_legacy_archive,
    legacy_archive_summary,
    list_legacy_archives,
    load_rejected_state,
    profile_for_token,
    save_active_account_id,
    save_rejected_state,
    set_active_profile,
)
from discord_http import client_options_from_config, probe_discord_token
from discord_listener import AUTH_REJECTED_STATUSES, DiscordGatewayClient, extract_self_user
from trading_days import recent_trading_days
from history_store import HistorySyncStopped, HistoryStore, discord_page_fetcher, snowflake
from active_hours import DEFAULT_END, DEFAULT_START, ET_PRESETS, parse_hhmm, schedule_text, status_key, toasts_allowed
from member_watch import is_special_member, normalize_special_members, normalize_special_member_sounds, special_member_sound, watched_members, DEFAULT_SLOT_COUNT, MAX_SLOT_COUNT, normalize_watches, active_watches, match_watch, author_display, color_for_message
from name_cache import NameCache, discord_json_fetcher
from avatar_cache import AvatarDownloader, avatar_url, speaker_avatar_url
from glass import (ACCENTS, DEFAULT_ACCENT, DEFAULT_ICON, ICON_CHOICES, LIVE_GREEN, MONO_FONT_CSS,
                   UI_FONT_CSS, EdgeTab, GlassIconButton, StatusDot, accent_colors, accent_key, app_icon,
                   app_icon_pixmap, capsule_button_qss, current_icon_ico, dialog_qss,
                   RADIUS as GLASS_RADIUS, INNER_RADIUS, GlassPill, glass_layers,
                   paint_glass, pal, rgba as glass_rgba, style_scroll_area, set_accent, set_icon_choice, style_combo_popup, theme_bus,
                   apply_tooltip_theme, paint_rim,
                   ui_font)
from favorites import FavoritesModel, normalize_favorites
from image_cache import ImageCache, image_items, other_attachments
from smooth_scroll import ListContent, SmoothScrollArea
from sound_importer import (DEFAULT_DURATION as IMPORT_DEFAULT_DURATION, MAX_DURATION as IMPORT_MAX_DURATION, MIN_DURATION as IMPORT_MIN_DURATION,
                            SoundImportError, SoundLibrary, parse_start)
from alert_parser import classify_message, message_text
from bark_preview import BarkPreview
from bark_notifier import (DEFAULTS as BARK_DEFAULTS, DEFAULT_LEVEL as BARK_DEFAULT_LEVEL, LEVELS as BARK_LEVELS,
                           MAX_TTL as BARK_MAX_TTL, BarkNotifier, compose as bark_compose, migrate as migrate_bark,
                           setup_file_log as setup_bark_log, log_skip as bark_log_skip, log as bark_log, sound_of as bark_sound_of, member_sound as bark_member_sound, RINGTONES as BARK_RINGTONES, ttl_of as bark_ttl_of)
from keyword_rules import (DEFAULT_NOISE_KEYWORDS, DEFAULT_STRONG_KEYWORDS, KEYWORDS_VERSION, KeywordRules, migrate_keywords,
                           rule_is_valid, strong_hits)
from mentions import ROLE_MENTION_RE, resolve_mentions
from message_links import message_link, strip_jump_links, web_message_link
from signal_tools import close_label, extract_contract, is_close_signal, is_trade_signal
from sound_notifier import (BUILTIN_SOUNDS, DEFAULT_CHOICE as SOUND_DEFAULT_CHOICE, DEFAULTS as SOUND_DEFAULTS,
                            FAVORITE_DEFAULT_SOUND, FOLLOW_GLOBAL as SOUND_FOLLOW_GLOBAL,
                            MUTE as SOUND_MUTE, WATCH_DEFAULT_SOUND, SoundNotifier, sound_settings)
from i18n import (LANGUAGES, SHORT_NAMES, language, language_bus, normalize_language, set_language, tr,
                  translate_status)
from shortcut_icons import update_shortcut_icons_async
import font_scale
import discord_jump
import win_glass
import wallpaper
from font_scale import scale_layout, sp
from win_power import full_speed

NY_TZ = ZoneInfo("America/New_York")
MIN_WINDOW_WIDTH = 440
HEADER_BUTTON_SIZE = 21      # 12 round header buttons; compact so the avatar + name keep their room
HEADER_BUTTON_SPACING = 2     # full "Discord Monitor" title / account name + 8 header buttons (Segoe UI: ~437px)
MIN_WINDOW_HEIGHT = 360
DEFAULT_WINDOW_SIZE = (440, 640)
# Stay time of ORDINARY member pop-ups, in minutes; 0 = until ×. Favorite channels
# (Current entry / TRIM / STOP OUT …) always stay until × or a newer message replaces them.
TOAST_DURATION_PRESETS = [(1, "settings.toast_1"), (3, "settings.toast_3"), (5, "settings.toast_5"),
                          (15, "settings.toast_15"), (0, "settings.toast_forever")]   # (minutes, i18n key)
DEFAULT_TOAST_MINUTES = 3          # = 180 s
CLOSED_GREY = "#64748B"      # closed / expired: grey downgrade (not accent-driven)


def toast_duration_ms(cfg: dict) -> int:
    """Auto-hide delay of an ordinary member pop-up in ms (default 180 000); 0 = until ×."""
    try:
        minutes = int(cfg.get("toast_duration", DEFAULT_TOAST_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_TOAST_MINUTES
    return max(0, minutes) * 60_000


SETTINGS_MIN_SIZE = (600, 420)     # widest settings row (member watch + tone) still fits
SETTINGS_DEFAULT_SIZE = (600, 760)


def settings_size_from_config(cfg: dict) -> tuple:
    """Remembered settings-dialog size, at least SETTINGS_MIN_SIZE."""
    def pick(key, default, minimum):
        try:
            return max(minimum, int(cfg.get(key)))
        except (TypeError, ValueError):
            return default
    return (pick("settings_width", SETTINGS_DEFAULT_SIZE[0], SETTINGS_MIN_SIZE[0]),
            pick("settings_height", SETTINGS_DEFAULT_SIZE[1], SETTINGS_MIN_SIZE[1]))


DEFAULT_FAVORITE_SLOTS = 5
MAX_FAVORITE_SLOTS = 15
RESIZE_MARGIN = 8          # px edge band that resizes the panel instead of moving it
QWIDGETSIZE_MAX = 16777215


VISIBLE_HEADER = (120, 32)   # at least this much of the header must be on a screen to restore there


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def initial_window_geometry(cfg: dict, screens: list, primary) -> QRect:
    """Start-up geometry of the panel.

    remember_window_geometry on + a saved x / y: the saved position and size (never below the
    minimum, never larger than that screen), but only if enough of the header lies on one of
    the connected screens' available areas — a window last seen on a monitor that is now
    unplugged is centred on the primary screen instead. Off (or nothing saved): default size,
    centred on the primary screen. `screens` / `primary` are available-geometry QRects."""
    remember = cfg.get("remember_window_geometry", True)
    w, h = window_size_from_config(cfg) if remember else DEFAULT_WINDOW_SIZE
    x, y = _int_or_none(cfg.get("window_x")), _int_or_none(cfg.get("window_y"))
    if remember and x is not None and y is not None:
        header = QRect(x, y, w, min(h, 48))
        for area in screens:
            visible = header.intersected(area)
            if visible.width() >= VISIBLE_HEADER[0] and visible.height() >= VISIBLE_HEADER[1]:
                w = max(MIN_WINDOW_WIDTH, min(w, area.width()))
                h = max(MIN_WINDOW_HEIGHT, min(h, area.height()))
                return QRect(x, y, w, h)
    w = max(MIN_WINDOW_WIDTH, min(w, primary.width()))
    h = max(MIN_WINDOW_HEIGHT, min(h, primary.height()))
    return QRect(primary.center().x() - w // 2, primary.center().y() - h // 2, w, h)


def window_size_from_config(cfg: dict) -> tuple:
    """Saved panel size (window_width/window_height, falling back to the legacy keys),
    clamped to the minimum size. There is no maximum."""
    def pick(new_key, old_key, default, minimum):
        for key in (new_key, old_key):
            try:
                value = int(cfg.get(key))
            except (TypeError, ValueError):
                continue
            return max(minimum, value)
        return default
    return (pick("window_width", "width", DEFAULT_WINDOW_SIZE[0], MIN_WINDOW_WIDTH),
            pick("window_height", "height", DEFAULT_WINDOW_SIZE[1], MIN_WINDOW_HEIGHT))

def parse_channel_ids(value) -> list:
    """Normalize a channel group entered as IDs separated by spaces or commas."""
    if isinstance(value, (list, tuple, set)):
        parts = value
    else:
        parts = re.split(r'[,|;\s]+', str(value or ''))
    ids = []
    seen = set()
    for part in parts:
        channel_id = str(part).strip()
        if channel_id.isdigit() and channel_id not in seen:
            ids.append(channel_id)
            seen.add(channel_id)
    return ids

def message_matches_keywords(message: dict, keywords: list) -> bool:
    if not keywords:
        return True
    parts = [str(message.get("content") or "")]
    for embed in message.get("embeds") or []:
        if isinstance(embed, dict):
            parts.extend([str(embed.get("title") or ""), str(embed.get("description") or "")])
            for field in embed.get("fields") or []:
                if isinstance(field, dict):
                    parts.extend([str(field.get("name") or ""), str(field.get("value") or "")])
    for attachment in message.get("attachments") or []:
        if isinstance(attachment, dict):
            parts.append(str(attachment.get("filename") or ""))
    text = "\n".join(parts).upper()
    return any(keyword.upper() in text for keyword in keywords)

def clean_links(text: str) -> str:
    """Message text for display: raw Discord message links removed (clicking the message opens
    it anyway); a message that was nothing but a link gets a short label instead."""
    return strip_jump_links(text) or (tr("card.jump_link") if text else "")


def custom_message_toast(message: dict, names=None) -> dict:
    author_name = author_display(message)
    guild_id = message.get("guild_id")
    channel_id = message.get("channel_id", "")
    if names is not None:
        where = (names.guild_label(guild_id) + " · " if guild_id else "") + names.channel_label(channel_id)
    else:
        where = (tr("card.server", id=guild_id) + " · " if guild_id else "") + f"#{channel_id}"
    content = str(message.get("content") or "").strip()
    if not content:
        for embed in message.get("embeds") or []:
            if isinstance(embed, dict):
                content = str(embed.get("description") or embed.get("title") or "").strip()
                if content:
                    break
    content = clean_links(resolve_mentions(content, names, message))
    return {
        "source": "CUSTOM",
        "id": str(message.get("id") or ""),
        "guild_id": str(guild_id or ""),
        "channel_id": str(message.get("channel_id", "")),
        "channel_name": where,
        "accent": message.get("_accent") or "",
        "author_name": author_name,
        "content": content or (tr("card.attachment") if message.get("attachments") else tr("card.no_text")),
        "attachments": message.get("attachments") or [],
        "timestamp": message.get("timestamp"),
    }

def format_card_timestamps(ts_val) -> dict:
    dt = None
    if ts_val:
        ts_str = str(ts_val).strip()
        try:
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except Exception:
            try:
                fmt = "%m-%d %H:%M:%S"
                now_yr = datetime.now().year
                dt_parsed = datetime.strptime(f"{now_yr}-{ts_str}", f"%Y-{fmt}")
                dt = dt_parsed.replace(tzinfo=NY_TZ)
            except Exception:
                dt = None
    if dt is None:
        dt = datetime.now(timezone.utc)

    ny_dt = dt.astimezone(NY_TZ)

    return {
        "ny_compact": ny_dt.strftime("%H:%M:%S"),
        "ny_full": ny_dt.strftime("%m-%d %H:%M:%S"),
        # Display format: always US Eastern (EST/EDT handled by zoneinfo), 24h clock.
        "et_compact": ny_dt.strftime("%H:%M:%S") + " ET",
        "et_full": ny_dt.strftime("%m-%d %H:%M:%S") + " ET",
        "et_zone": ny_dt.strftime("%Z"),
    }

_DEFAULT_CONFIG_PATH = CONFIG_PATH
_DEFAULT_HISTORY_DB_PATH = HISTORY_DB_PATH
_DEFAULT_NAMES_PATH = NAMES_PATH

DEFAULT_OPACITY = 0.98
DEFAULT_OVERLAY = 56
# Until December 2026 a saved opacity was not applied at start, so these former defaults were
# never a choice anybody saw: they move to the new default once (`opacity_version`).
OPACITY_VERSION = 2
FORMER_DEFAULT_OPACITIES = (0.92, 0.94)

# The look of a fresh install: the owner's own settings, so every new download starts the same.
# Never put a token, a key, a Discord ID or a screen position here: the repository is public.
FRESH_INSTALL_SETTINGS = {
    "language": "en",
    "theme": "light",
    "theme_follow_system": False,
    "font_scale": 1.0,
    "accent": "aurora",
    "app_icon": "b_dark_titanium",
    "opacity": DEFAULT_OPACITY,
    "bg_overlay": DEFAULT_OVERLAY,
    "window_width": 479,
    "window_height": 1032,      # a smaller screen gets what fits
    "settings_width": 900,
    "settings_height": 630,
    "dock_edge": "right",
    "auto_hide": True,
    "fixed_expanded": False,
    "watch_slots": 12,
    "favorite_slots": 6,
    "favorite_section_mode": "three",
    "toast_duration": 5,
    "active_hours_enabled": False,
    "active_start": "08:00",
    "active_end": "17:00",
    "quiet_hide_toast": True,
    "strong_keywords": DEFAULT_STRONG_KEYWORDS,
    "noise_keywords": DEFAULT_NOISE_KEYWORDS,
    "sound_enabled": True,
    "sound_quiet_mute": True,
    "sound_choice": "wechat_elegant",
    "sound_volume": 63,
    "bark_enabled": True,        # sends nothing until a Bark key is entered
}


REJECTED_TOKEN_COOLDOWN_SECONDS = 30 * 60
MAX_REJECTED_TOKENS = 10
_REJECTED_CODES = (4003, 4004, 401, 403)


def token_fingerprint(token) -> str:
    return hashlib.sha256(str(token or "").strip().encode("utf-8")).hexdigest()


def _iter_rejected_entries(cfg: dict):
    rejected = cfg.get("rejected_token")
    if isinstance(rejected, dict):
        yield rejected
    history = cfg.get("rejected_tokens")
    if isinstance(history, list):
        for entry in history:
            if isinstance(entry, dict):
                yield entry


def _rejected_entry_for_token(cfg: dict, token):
    if not str(token or "").strip():
        return None
    fp = token_fingerprint(token)
    for entry in _iter_rejected_entries(cfg):
        code = entry.get("code")
        if code in _REJECTED_CODES and entry.get("sha256") == fp:
            return entry
    return None


def record_rejected_token(cfg: dict, token, code: int, *, now=None, source: str = "gateway") -> dict:
    ts = float(time.time() if now is None else now)
    fp = token_fingerprint(token)
    entry = {
        "sha256": fp,
        "code": int(code),
        "rejected_at": ts,
        "cooldown_until": ts + REJECTED_TOKEN_COOLDOWN_SECONDS,
        "source": source,
    }
    cfg["rejected_token"] = entry
    existing = [
        item for item in (cfg.get("rejected_tokens") or [])
        if isinstance(item, dict) and item.get("sha256") != fp
    ]
    existing.append(entry)
    cfg["rejected_tokens"] = existing[-MAX_REJECTED_TOKENS:]
    return entry


def active_rejection_cooldown(cfg: dict, now=None):
    ts = float(time.time() if now is None else now)
    latest = None
    latest_until = ts
    for entry in _iter_rejected_entries(cfg):
        if entry.get("code") not in _REJECTED_CODES:
            continue
        try:
            rejected_at = float(entry.get("rejected_at") or 0)
            cooldown_until = float(entry.get("cooldown_until") or (rejected_at + REJECTED_TOKEN_COOLDOWN_SECONDS if rejected_at > 0 else 0))
        except (ValueError, TypeError):
            continue
        if cooldown_until > latest_until:
            latest = entry
            latest_until = cooldown_until
    return latest


CONNECTING_STATUS = "正在连接 Discord Gateway..."      # same line as the listener's, shown at once
PROBING_STATUS = "🟡 正在探测凭据是否可用，通过后再连接..."
PROBE_FAILED_STATUS = "🔴 已停止自动监听：探测失败（网络异常或 Discord 无响应），尚未提交连接，请稍后点击恢复连接"
NO_TOKEN_STATUS = "⚪ 尚未连接：当前账号没有填写 Token，请打开设置填写"


def probe_rate_limited_text(seconds: int) -> str:
    return f"🔴 已停止自动监听：探测触发 HTTP 429，冷却中，请等待 {seconds} 秒后点击恢复连接"


def rejected_status_text(code: int, source: str = "gateway") -> str:
    if code in AUTH_REJECTED_STATUSES:
        return AUTH_REJECTED_STATUSES[code]
    if source == "http_probe" or code in (401, 403):
        return f"🔴 已停止自动监听。单次探测显示凭据已失效（HTTP {code}）。请检查设置。"
    return AUTH_REJECTED_STATUSES[4004]


def _default_config(*, fresh: bool = False) -> dict:
    cfg = {
        "token": "",
        "channel_id": "",
        "channel_ids": "",
        "filter_keyword": "",
        "active_hours_enabled": True,
        "active_start": DEFAULT_START,
        "active_end": DEFAULT_END,
        "quiet_hide_toast": True,
        "toast_duration": DEFAULT_TOAST_MINUTES,
        "strong_keywords": DEFAULT_STRONG_KEYWORDS,
        "noise_keywords": DEFAULT_NOISE_KEYWORDS,
        "keywords_version": KEYWORDS_VERSION,
        "watch_slots": DEFAULT_SLOT_COUNT,
        "opacity": DEFAULT_OPACITY,
        "opacity_version": OPACITY_VERSION,
        "theme": "dark",
        "font_scale": font_scale.DEFAULT_SCALE,
        "accent": DEFAULT_ACCENT,
        "app_icon": DEFAULT_ICON,
        "bg_image": "",
        "bg_overlay": DEFAULT_OVERLAY,
        "language": "zh",
        **SOUND_DEFAULTS,
        **BARK_DEFAULTS,
        "favorite_channels": [],
        "favorite_slots": 5,
        "favorite_pins": {},
        "favorite_unpinned": {},
        "favorite_modes": {},
        "favorite_section_mode": "all",
        "dock_edge": "left",
        "fixed_expanded": True,
        "auto_hide": False,
        "member_watches": normalize_watches([], DEFAULT_SLOT_COUNT),
        "special_members": [],       # every post of these members goes to Bark
        "special_member_sounds": {}, # member token -> tone id / "default" / "mute"
        "special_member_bark_sounds": {},  # member token -> Bark ringtone / "default" / "mute"
        "member_filter": "ALL",
        "server_filter": "ALL",
        "remember_window_geometry": True,
        "window_width": DEFAULT_WINDOW_SIZE[0],
        "window_height": DEFAULT_WINDOW_SIZE[1]
    }
    if fresh:
        cfg.update(FRESH_INSTALL_SETTINGS)
        cfg["member_watches"] = normalize_watches([], cfg["watch_slots"])
    return cfg


def _resolve_config_paths(path=None, rejected_path=None):
    if path is not None:
        return str(path), rejected_path
    if CONFIG_PATH != _DEFAULT_CONFIG_PATH:
        return CONFIG_PATH, rejected_path
    profile = active_profile()
    return str(profile.config_path), (rejected_path if rejected_path is not None else profile.rejected_state_path)


def load_config(path=None, *, rejected_path=None) -> dict:
    cfg_path, rej_path = _resolve_config_paths(path, rejected_path)
    cfg = _default_config(fresh=not os.path.exists(cfg_path))
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
                cfg.update(user_cfg)
                cfg["keywords_version"] = KEYWORDS_VERSION
                if int(user_cfg.get("opacity_version") or 1) < OPACITY_VERSION:
                    cfg["opacity_version"] = OPACITY_VERSION
                    if cfg["opacity"] in FORMER_DEFAULT_OPACITIES:
                        cfg["opacity"] = DEFAULT_OPACITY
                migrate_bark(cfg)
                if int(user_cfg.get("keywords_version") or 1) < KEYWORDS_VERSION:
                    # One-time: add the new default words without touching custom ones.
                    cfg["strong_keywords"] = migrate_keywords(cfg.get("strong_keywords"), int(user_cfg.get("keywords_version") or 1))
                if "channel_ids" not in user_cfg and user_cfg.get("additional_channels"):
                    cfg["channel_ids"] = user_cfg["additional_channels"]
                slots = max(1, min(MAX_SLOT_COUNT, int(cfg.get("watch_slots") or DEFAULT_SLOT_COUNT)))
                cfg["watch_slots"] = slots
                cfg["member_watches"] = normalize_watches(cfg.get("member_watches"), slots)
                cfg["special_members"] = normalize_special_members(cfg.get("special_members"))
                cfg["special_member_sounds"] = normalize_special_member_sounds(
                    cfg.get("special_member_sounds"), cfg["special_members"])
                cfg["special_member_bark_sounds"] = normalize_special_member_sounds(
                    cfg.get("special_member_bark_sounds"), cfg["special_members"])
                # Auto edge-hide is opt-in; old configs that never chose it stay expanded.
                cfg["auto_hide"] = bool(user_cfg.get("auto_hide", False))
                cfg["fixed_expanded"] = not cfg["auto_hide"]
                cfg["window_width"], cfg["window_height"] = window_size_from_config(user_cfg)
                # Old single-line "期权 Alert 频道 ID" setting becomes favourite channels.
                cfg["favorite_channels"] = normalize_favorites(cfg.get("favorite_channels"),
                                                               user_cfg.get("alert_channel_ids", ""))
        except Exception:
            # Defaults are used and the next save replaces the file: keep the unreadable one.
            with contextlib.suppress(OSError):
                shutil.copyfile(cfg_path, cfg_path + ".broken")
    if rej_path is not None and os.path.exists(str(rej_path)):
        rej_state = load_rejected_state(rej_path)
        if rej_state["rejected_token"] is not None:
            cfg["rejected_token"] = rej_state["rejected_token"]
        if rej_state["rejected_tokens"]:
            existing = {
                item.get("sha256"): item
                for item in (cfg.get("rejected_tokens") or [])
                if isinstance(item, dict) and item.get("sha256")
            }
            for item in rej_state["rejected_tokens"]:
                if item.get("sha256"):
                    existing[item["sha256"]] = item
            cfg["rejected_tokens"] = list(existing.values())[-MAX_REJECTED_TOKENS:]
    # Never silently backfill from ~/.local/state/discord-cli/token.json.
    cfg["token"] = str(cfg.get("token") or "")
    return cfg


def save_config(cfg: dict, path=None, *, rejected_path=None):
    cfg_path, rej_path = _resolve_config_paths(path, rejected_path)
    write_private_text(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2))
    if rej_path is not None and (
        isinstance(cfg.get("rejected_token"), dict)
        or bool(cfg.get("rejected_tokens"))
        or os.path.exists(str(rej_path))
    ):
        save_rejected_state(rej_path, {
            "rejected_token": cfg.get("rejected_token"),
            "rejected_tokens": cfg.get("rejected_tokens") or [],
        })


COMBO_AVATAR_SIZE = 18


def initial_avatar_pixmap(text: str, size: int = COMBO_AVATAR_SIZE, color: str = None) -> QPixmap:
    """Round placeholder with the first letter (shown until the real avatar is downloaded)."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color or accent_colors()[0]))
    painter.drawEllipse(0, 0, size * scale, size * scale)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setPixelSize(int(size * scale * 0.55))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRect(0, 0, size * scale, size * scale), Qt.AlignmentFlag.AlignCenter,
                     (str(text or "?").strip()[:1] or "?").upper())
    painter.end()
    return pixmap


def round_avatar_pixmap(data: bytes, size: int = 30) -> QPixmap:
    source = QPixmap()
    if not isinstance(data, (bytes, bytearray)) or not source.loadFromData(bytes(data)):
        return QPixmap()
    source = source.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, source)
    painter.end()
    return result

def message_et_time(message) -> str:
    try:
        moment = datetime.fromisoformat(str(message.get("timestamp")).replace("Z", "+00:00"))
    except Exception:
        moment = datetime.now(NY_TZ)
    return moment.astimezone(NY_TZ).strftime("%m-%d %H:%M:%S")


def bark_wanted(message: dict, rule: str, favorite: bool, special: bool = False) -> bool:
    """A special member's posts are always pushed, noise words included. Otherwise Favorite
    channels push everything but noise; elsewhere only a trade signal (entry / trim / stop-out)
    or a strong-keyword hit does."""
    return special or rule != "noise" and (favorite or rule == "strong" or is_trade_signal(message))


BARK_STATUS = {"entry": "ENTRY", "trim": "TRIM"}


def with_guild(message: dict, names=None) -> dict:
    """The message with its server id, looked up by channel for old history that lacks it."""
    message = message or {}
    if message.get("guild_id") or names is None or not hasattr(names, "guild_of"):
        return message
    guild = names.guild_of(message.get("channel_id"))
    return dict(message, guild_id=guild) if str(guild or "").isdigit() else message


def bark_alert(message: dict, names, rules: KeywordRules, template: str, favorite: bool,
               special: bool = False) -> tuple:
    """(title, body, link, avatar url) of the push for `message`; shared by real pushes and the
    Settings preview."""
    parsed = custom_message_toast(message, names)
    # Embed text included: bot alerts often have no plain content at all.
    text = resolve_mentions(message_text(message), names, message) or parsed.get("content", "")
    status = close_label(message) or BARK_STATUS.get(classify_message(message), "")
    words = strong_hits(rules, message)
    # What set it off: the signal, else the keywords, else the special member / a new Favorite message.
    trigger = status or (tr("bark.keyword", words=", ".join(words)) if words
                         else tr("bark.special") if special else tr("bark.new_message"))
    link = web_message_link(with_guild(message, names))
    title, body = bark_compose(parsed.get("channel_name", ""), parsed.get("author_name", ""), text,
                               extract_contract(text), status, message_et_time(message), template,
                               trigger=trigger, favorite=favorite, focus=words[0] if words else "")
    return title, body, link, speaker_avatar_url(message)


def scaled_qss(qss: str) -> str:
    """A style sheet with every font size multiplied by the A- / A+ scale."""
    return re.sub(r"font-size: (\d+)px", lambda m: f"font-size: {sp(int(m.group(1)))}px", qss)


class FilterPopup(QFrame):
    """Drop-down panel under the funnel button, drawn and styled exactly like SettingsDialog.
    Qt.Popup closes it on an outside click or Esc; its combo lists and text box keep it open."""
    closed = pyqtSignal()
    RADIUS = GLASS_RADIUS

    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)      # the system shadow is a square box
        self.setObjectName("FilterPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.theme = theme
        self.closed_at = 0.0

    def set_theme(self, theme):
        """The Settings style sheet, with its text sizes following A- / A+."""
        self.theme = theme
        own = "QFrame#FilterPopup { background: transparent; border: none; }"
        self.setStyleSheet(scaled_qss(dialog_qss(theme) + own))
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        win_glass.apply(self)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                    self.RADIUS, self.theme, blurred=win_glass.is_blurred(self),
                    widget=self)
        painter.end()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.closed_at = time.monotonic()
        self.closed.emit()


class HeaderAvatar(QWidget):
    """Header identity: the logged-in account (round avatar or initial + status badge at the
    bottom-right) when connected, otherwise the app icon (the separate status dot shows state)."""
    SIZE = 28
    MIN_SIDE, MAX_SIDE = 24, 40          # px; follows A- / A+ within these bounds

    def __init__(self, parent=None):
        super().__init__(parent)
        self.side = self.SIZE
        self.rescale()
        self.connected = False
        self.avatar = None
        self.initial = ""
        self.badge_color = QColor(LIVE_GREEN)
        self.app_pixmap = app_icon_pixmap(64)

    def rescale(self):
        """Follow the A- / A+ text scale (clamped so the header never breaks)."""
        side = max(self.MIN_SIDE, min(self.MAX_SIDE, round(self.SIZE * font_scale.scale())))
        if side != getattr(self, "_applied", None):
            self._applied = self.side = side
            self.setFixedSize(side + 2, side + 2)
            self.update()

    def configure(self, connected, avatar=None, initial="", badge_color=LIVE_GREEN):
        self.connected = bool(connected)
        self.avatar = avatar if avatar is not None and not avatar.isNull() else None
        self.initial = (initial or "?")[:1].upper()
        self.badge_color = QColor(badge_color)
        self.update()

    def refresh_icon(self):
        self.app_pixmap = app_icon_pixmap(64)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        s = self.side
        rect = QRectF(1, 1, s, s)
        if not self.connected:
            icon = QRectF(3, 3, s - 4, s - 4)
            painter.drawPixmap(icon, self.app_pixmap, QRectF(self.app_pixmap.rect()))
            painter.end()
            return
        path = QPainterPath()
        path.addEllipse(rect)
        painter.save()
        painter.setClipPath(path)
        if self.avatar is not None:
            painter.drawPixmap(rect, self.avatar, QRectF(self.avatar.rect()))
        else:
            painter.fillPath(path, QColor(accent_colors()[0]))
            painter.setPen(QColor("#FFFFFF"))
            f = painter.font()
            f.setPixelSize(max(10, round(s * 0.46)))
            f.setBold(True)
            painter.setFont(f)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.initial)
        painter.restore()
        # fine highlight ring
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
        painter.drawEllipse(rect.adjusted(0.5, 0.5, -0.5, -0.5))
        # Discord-style presence badge at the bottom-right, with a cut-out ring
        r = 4.5 * s / self.SIZE
        c = QPointF(1 + s - r, 1 + s - r)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0))
        painter.drawEllipse(c, r + 1.8, r + 1.8)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setBrush(self.badge_color)
        painter.drawEllipse(c, r, r)
        painter.end()



def rounded_icon_pixmap(data: bytes, size: int = 16, radius: float = 4.0) -> QPixmap:
    source = QPixmap()
    if not isinstance(data, (bytes, bytearray)) or not source.loadFromData(bytes(data)):
        return QPixmap()
    scale = 2  # draw at 2x for crisp edges on HiDPI
    source = source.scaled(size * scale, size * scale, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    result = QPixmap(size * scale, size * scale)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size * scale, size * scale), radius * scale, radius * scale)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, source)
    painter.end()
    result.setDevicePixelRatio(scale)
    return result


def guild_placeholder_pixmap(guild_id: str, name: str, size: int = 16) -> QPixmap:
    import zlib
    colors = ["#5865F2", "#3BA55D", "#FAA61A", "#ED4245", "#EB459E", "#7C5CFF", "#0EA5E9", "#14B8A6"]
    color = QColor(colors[zlib.crc32(str(guild_id).encode()) % len(colors)])
    scale = 2
    result = QPixmap(size * scale, size * scale)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(0, 0, size * scale, size * scale), 4 * scale, 4 * scale)
    painter.setPen(QColor("#FFFFFF"))
    font = ui_font(size * 0.5, QFont.Weight.Bold)
    font.setPixelSize(int(size * scale * 0.58))
    painter.setFont(font)
    initial = (str(name or "").strip()[:1] or "#").upper()
    painter.drawText(QRectF(0, 0, size * scale, size * scale), Qt.AlignmentFlag.AlignCenter, initial)
    painter.end()
    result.setDevicePixelRatio(scale)
    return result


def shrinkable(label: QLabel) -> QLabel:
    """Wrapped text: may narrow with the panel (wraps) but still takes all free width.
    (Expanding, not Ignored: Ignored let layouts squeeze labels down to 1-2px.)"""
    label.setSizePolicy(QSizePolicy.Policy.Expanding, label.sizePolicy().verticalPolicy())
    label.setMinimumWidth(1)
    return label


class WrapCheckBox(QCheckBox):
    """A QCheckBox whose text word-wraps (long en / fr labels never widen the dialog).
    Same API as QCheckBox (toggled, setChecked, text / setText); clicking the text toggles."""

    def __init__(self, text="", parent=None):
        super().__init__("", parent)
        style = self.style()
        self._indent = (style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)
                        + style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing) + 2)
        self._label = QLabel(text, self)
        self._label.setWordWrap(True)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(self._indent, 0, 0, 0)
        layout.addWidget(self._label)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def text(self):
        return self._label.text()

    def setText(self, text):
        self._label.setText(text)
        self.updateGeometry()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def _indicator_height(self):
        return self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight) + 4

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(self._indicator_height(), self._label.heightForWidth(max(1, width - self._indent)))

    def sizeHint(self):
        hint = self._label.sizeHint()
        return QSize(self._indent + hint.width(), max(self._indicator_height(), hint.height()))

    def minimumSizeHint(self):
        return QSize(self._indent + 80, self._indicator_height())


class ElidedLabel(QLabel):
    """Single-line label that takes the free width (Expanding, stretch 1), keeps at least
    `min_chars` characters visible, and only elides with "…" when space really runs out."""

    def __init__(self, text="", parent=None, min_chars=6):
        super().__init__(parent)
        self._full = ""
        self.min_chars = min_chars
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = str(text or "")
        super().setText(self._full)
        self.updateGeometry()

    def full_text(self):
        return self._full

    def set_min_chars(self, count):
        """Enlarged text: keep fewer characters so the header line still fits a narrow panel."""
        self.min_chars = max(2, int(count / max(1.0, font_scale.scale()) ** 2))
        self.updateGeometry()

    def _text_width(self, text):
        return self.fontMetrics().horizontalAdvance(text) + 4

    def sizeHint(self):
        return QSize(self._text_width(self._full), super().sizeHint().height())

    def minimumSizeHint(self):
        keep = self._full if len(self._full) <= self.min_chars else self._full[:self.min_chars] + "…"
        return QSize(self._text_width(keep), super().minimumSizeHint().height())

    def elided_text(self):
        return self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(1, self.width() - 2))

    def paintEvent(self, event):
        painter = QPainter(self)
        self.style().drawItemText(painter, self.contentsRect(),
                                  int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), self.palette(),
                                  self.isEnabled(), self.elided_text(), self.foregroundRole())
        painter.end()



class Bridge(QObject):
    names_updated = pyqtSignal()
    avatar_ready = pyqtSignal(str, bytes)
    new_signal = pyqtSignal(dict)
    status_update = pyqtSignal(str)
    connection_status = pyqtSignal(int, str)
    history_ready = pyqtSignal(int, int, bool, str)
    probe_done = pyqtSignal(int, dict)
    image_ready = pyqtSignal(str, bool)
    self_user_ready = pyqtSignal(dict)


class EdgeResizeMixin:
    """8-direction edge/corner resizing for frameless top-level widgets: resize cursors on
    hover, native `startSystemResize` (smooth, blur-friendly) with a manual fallback."""

    def _init_edge_resize(self):
        self._resize_edges = Qt.Edge(0)
        self._resize_start_geo = QRect()
        self._resize_start_pos = QPoint()
        self.setMouseTracking(True)

    def resize_edges_at(self, pos) -> Qt.Edge:
        """Window edges under a point in window coordinates (empty = content area)."""
        edges = Qt.Edge(0)
        if getattr(self, "_compact", False):
            return edges
        m = RESIZE_MARGIN
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if x < m:
            edges |= Qt.Edge.LeftEdge
        elif x >= w - m:
            edges |= Qt.Edge.RightEdge
        if y < m:
            edges |= Qt.Edge.TopEdge
        elif y >= h - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def cursor_for_edges(edges) -> Qt.CursorShape:
        left, right = bool(edges & Qt.Edge.LeftEdge), bool(edges & Qt.Edge.RightEdge)
        top, bottom = bool(edges & Qt.Edge.TopEdge), bool(edges & Qt.Edge.BottomEdge)
        if (top and left) or (bottom and right):
            return Qt.CursorShape.SizeFDiagCursor
        if (top and right) or (bottom and left):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _update_resize_cursor(self, pos):
        edges = self.resize_edges_at(pos)
        if edges:
            self.setCursor(self.cursor_for_edges(edges))
        else:
            self.unsetCursor()

    def start_resize(self, edges, global_pos) -> bool:
        """Native resize via the platform (smooth, blur-friendly); manual fallback otherwise."""
        handle = self.windowHandle()
        try:
            if handle is not None and handle.startSystemResize(edges):
                return True
        except Exception:
            pass
        self._resize_edges = edges
        self._resize_start_geo = QRect(self.geometry())
        self._resize_start_pos = QPoint(global_pos)
        return False

    def manual_resize_geometry(self, global_pos) -> QRect:
        geo = QRect(self._resize_start_geo)
        d = global_pos - self._resize_start_pos
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if self._resize_edges & Qt.Edge.LeftEdge:
            geo.setLeft(min(geo.left() + d.x(), geo.right() - min_w + 1))
        if self._resize_edges & Qt.Edge.RightEdge:
            geo.setRight(max(geo.right() + d.x(), geo.left() + min_w - 1))
        if self._resize_edges & Qt.Edge.TopEdge:
            geo.setTop(min(geo.top() + d.y(), geo.bottom() - min_h + 1))
        if self._resize_edges & Qt.Edge.BottomEdge:
            geo.setBottom(max(geo.bottom() + d.y(), geo.top() + min_h - 1))
        return geo


def sound_choice_items(library) -> list:
    """[(tone id, display name)]: the 8 built-ins, then the imported local sounds."""
    items = [(sid, tr(f"sound.{sid}")) for sid in BUILTIN_SOUNDS]
    return items + [(cid, tr("sound.custom", name=name)) for cid, name in library.choices()]


def fill_sound_combo(combo, library, current, follow=False, global_name=""):
    """(Re)fill a tone drop-down keeping `current`. Per-row combos (follow=True) start with
    "Mute" and "Default (global: <global_name>)"; an unknown / deleted tone falls back to "follow global"
    (per-row combos) or the default built-in (the global combo)."""
    combo.blockSignals(True)
    combo.clear()
    if follow:
        combo.addItem(tr("sound.mute"), SOUND_MUTE)
        combo.addItem(tr("sound.follow", name=global_name), SOUND_FOLLOW_GLOBAL)
    for sid, name in sound_choice_items(library):
        combo.addItem(name, sid)
    index = combo.findData(current)
    if index < 0:
        index = combo.findData(SOUND_FOLLOW_GLOBAL if follow else SOUND_DEFAULT_CHOICE)
    combo.setCurrentIndex(max(0, index))
    combo.blockSignals(False)


class SoundLibraryDialog(QDialog):
    """管理/导入本地声音: list (preview / delete) + import (name, file, start, length)."""

    def __init__(self, parent, library, notifier, sound_config, theme="dark"):
        super().__init__(parent)
        self.library, self.notifier, self.sound_config, self.theme = library, notifier, sound_config, theme
        self.source_path = ""
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        self.list_label = QLabel()
        self.list_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.list_label)
        self.sound_list = QListWidget()
        self.sound_list.setFixedHeight(120)
        layout.addWidget(self.sound_list)
        list_btns = QHBoxLayout()
        self.preview_btn = QPushButton()
        self.preview_btn.clicked.connect(self.preview_selected)
        self.delete_btn = QPushButton()
        self.delete_btn.clicked.connect(self.delete_selected)
        list_btns.addStretch()
        list_btns.addWidget(self.preview_btn)
        list_btns.addWidget(self.delete_btn)
        layout.addLayout(list_btns)

        self.new_label = QLabel()
        self.new_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.new_label)
        form = QFormLayout()
        form.setSpacing(6)
        self.name_input = QLineEdit()
        self.file_label = QLabel()
        self.file_label.setMinimumWidth(140)
        self.choose_btn = QPushButton()
        self.choose_btn.clicked.connect(self.choose_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_label, 1)
        file_row.addWidget(self.choose_btn)
        self.start_input = QLineEdit("00:00")
        self.start_input.setFixedWidth(80)
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(IMPORT_MIN_DURATION, IMPORT_MAX_DURATION)
        self.duration_spin.setSingleStep(0.5)
        self.duration_spin.setDecimals(1)
        self.duration_spin.setValue(IMPORT_DEFAULT_DURATION)
        self.duration_spin.setFixedWidth(90)
        cut_row = QHBoxLayout()
        cut_row.addWidget(self.start_input)
        self.duration_label = QLabel()
        cut_row.addWidget(self.duration_label)
        cut_row.addWidget(self.duration_spin)
        cut_row.addStretch()
        self.form_labels = [QLabel(), QLabel(), QLabel()]
        form.addRow(self.form_labels[0], self.name_input)
        form.addRow(self.form_labels[1], file_row)
        form.addRow(self.form_labels[2], cut_row)
        layout.addLayout(form)
        self.hint_label = QLabel()
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        bottom = QHBoxLayout()
        self.import_btn = QPushButton()
        self.import_btn.clicked.connect(self.do_import)
        self.close_btn = QPushButton()
        self.close_btn.clicked.connect(self.accept)
        bottom.addStretch()
        bottom.addWidget(self.close_btn)
        bottom.addWidget(self.import_btn)
        layout.addLayout(bottom)
        self.setStyleSheet(dialog_qss(theme))
        for btn in (self.preview_btn, self.delete_btn, self.choose_btn, self.close_btn):
            btn.setStyleSheet(capsule_button_qss(theme))
        self.import_btn.setStyleSheet(capsule_button_qss(theme, primary=True))
        self.retranslate()
        self.reload()
        language_bus().changed.connect(self.retranslate)

    def retranslate(self, *_):
        self.setWindowTitle(tr("import.title"))
        self.list_label.setText(tr("import.list"))
        self.new_label.setText(tr("import.new"))
        self.preview_btn.setText(tr("import.preview"))
        self.delete_btn.setText(tr("import.delete"))
        self.choose_btn.setText(tr("import.choose"))
        self.import_btn.setText(tr("import.do"))
        self.close_btn.setText(tr("import.close"))
        self.name_input.setPlaceholderText(tr("import.name_ph"))
        for label, key in zip(self.form_labels, ("import.name", "import.file", "import.start")):
            label.setText(tr(key))
        self.duration_label.setText(tr("import.duration"))
        self.duration_spin.setSuffix(tr("import.seconds"))
        self.hint_label.setText(tr("import.hint"))
        self.hint_label.setStyleSheet(f"color: {pal(self.theme)['muted']}; font-size: 11px;")
        self._update_file_label()
        if self.sound_list.count() == 1 and self.sound_list.item(0).data(Qt.ItemDataRole.UserRole) is None:
            self.sound_list.item(0).setText(tr("import.empty"))

    def reload(self):
        self.sound_list.clear()
        for choice, name in self.library.choices():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, choice)
            self.sound_list.addItem(item)
        if not self.sound_list.count():
            item = QListWidgetItem(tr("import.empty"))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.sound_list.addItem(item)
        else:
            self.sound_list.setCurrentRow(self.sound_list.count() - 1)

    def selected_choice(self):
        item = self.sound_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def preview_selected(self):
        choice = self.selected_choice()
        return bool(choice) and self.notifier.preview(self.sound_config(), choice)

    def delete_selected(self):
        choice = self.selected_choice()
        if not choice:
            return False
        name = self.library.name_for(choice) or ""
        if self.library.delete(choice):
            self._status(tr("import.deleted", name=name))
            self.reload()
            return True
        return False

    def _update_file_label(self):
        self.file_label.setText(os.path.basename(self.source_path) if self.source_path else tr("import.no_file"))
        self.file_label.setToolTip(self.source_path)

    def choose_file(self):
        start = os.path.dirname(self.source_path) if self.source_path else os.path.expanduser("~/Music")
        path, _ = QFileDialog.getOpenFileName(self, tr("settings.sound_dialog"), start, tr("settings.sound_filter"))
        if path:
            self.set_source(path)

    def set_source(self, path):
        self.source_path = path
        if not self.name_input.text().strip():
            self.name_input.setText(os.path.splitext(os.path.basename(path))[0][:30])
        self._update_file_label()

    def _status(self, text, error=False):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {'#F87171' if error else accent_colors()[0]}; font-size: 11px;")

    def do_import(self):
        """Import the chosen file; returns the new entry, or None after showing the error."""
        try:
            if not self.source_path:
                raise SoundImportError("import.err_missing")
            entry = self.library.import_sound(self.source_path, self.name_input.text(),
                                              parse_start(self.start_input.text()), self.duration_spin.value())
        except SoundImportError as exc:
            self._status(tr(exc.key, **exc.fields), error=True)
            return None
        except OSError:
            self._status(tr("import.err_convert"), error=True)
            return None
        self._status(tr("import.done", name=entry["name"]))
        self.source_path = ""
        self.name_input.clear()
        self._update_file_label()
        self.reload()
        return entry


class SettingsDialog(EdgeResizeMixin, QDialog):
    def __init__(self, parent=None, config=None):
        super().__init__(parent)
        self.setWindowTitle(tr("settings.window_title"))
        # Freely resizable (8 edges/corners); size remembered as settings_width/height.
        self._init_edge_resize()
        self.setMinimumSize(SETTINGS_MIN_SIZE[0], SETTINGS_MIN_SIZE[1])
        # Frameless glass dialog (live blur on Windows); dragged by its title row.
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.config = config or {}
        self._drag_offset = None

        self.theme = self.config.get("theme", "dark")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(dialog_qss(self.theme))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 20)
        layout.setSpacing(14)

        title_row = QHBoxLayout()
        title_icon = QLabel()
        title_icon.setPixmap(app_icon_pixmap(40).scaled(20, 20, Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation))
        self.title_label = title_label = QLabel(tr("settings.title"))
        title_label.setStyleSheet(f"font-family: {UI_FONT_CSS}; font-size: 15px; font-weight: 600;")
        self.close_button = close_button = GlassIconButton("close", "×", tr("settings.close"), theme=self.theme, size=24)
        close_button.clicked.connect(self.reject)
        title_row.addWidget(title_icon)
        title_row.addWidget(title_label)
        title_row.addStretch()
        title_row.addWidget(close_button)
        layout.addLayout(title_row)

        form = QFormLayout()
        form.setSpacing(12)

        self.token_input = QLineEdit(self.config.get("token", ""))
        self.token_input.setPlaceholderText(tr("settings.token_ph"))
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)


        channel_ids = self.config.get("channel_ids") or self.config.get("additional_channels", "")
        self.channel_ids_input = QLineEdit(str(channel_ids))
        self.channel_ids_input.setPlaceholderText(tr("settings.channels_ph"))

        self.filter_input = QLineEdit(self.config.get("filter_keyword", ""))
        self.filter_input.setPlaceholderText(tr("settings.filter_ph"))

        # Active / quiet hours (ET). The connection is never dropped; quiet hours only mute pop-ups.
        self.active_hours_check = WrapCheckBox(tr("settings.hours_check"))
        self.active_hours_check.setChecked(bool(self.config.get("active_hours_enabled", True)))
        self.active_start_edit = QTimeEdit()
        self.active_end_edit = QTimeEdit()
        for edit, key, default in ((self.active_start_edit, "active_start", DEFAULT_START),
                                   (self.active_end_edit, "active_end", DEFAULT_END)):
            t = parse_hhmm(self.config.get(key), default)
            edit.setDisplayFormat("HH:mm")
            edit.setTime(QTime(t.hour, t.minute))
            edit.setFixedWidth(84)
        self.quiet_hide_toast_check = WrapCheckBox(tr("settings.quiet_check"))
        self.quiet_hide_toast_check.setChecked(bool(self.config.get("quiet_hide_toast", True)))

        # Pop-up stay time: presets, "一直常驻", or a custom number of minutes.
        self.toast_duration_combo = QComboBox()
        for minutes, key in TOAST_DURATION_PRESETS:
            self.toast_duration_combo.addItem(tr(key), minutes)
        self.toast_duration_combo.addItem(tr("settings.toast_custom"), "custom")
        self.toast_custom_spin = QSpinBox()
        self.toast_custom_spin.setRange(1, 1440)
        self.toast_custom_spin.setSuffix(tr("settings.minutes_suffix"))
        self.toast_custom_spin.setFixedWidth(96)
        try:
            current = int(self.config.get("toast_duration", DEFAULT_TOAST_MINUTES))
        except (TypeError, ValueError):
            current = DEFAULT_TOAST_MINUTES
        index = self.toast_duration_combo.findData(current)
        if index < 0:
            index = self.toast_duration_combo.findData("custom")
            self.toast_custom_spin.setValue(max(1, current))
        else:
            self.toast_custom_spin.setValue(10)
        self.toast_duration_combo.setCurrentIndex(index)
        self.toast_duration_combo.currentIndexChanged.connect(self._sync_toast_custom)
        self._sync_toast_custom()
        toast_row = QHBoxLayout()
        toast_row.setSpacing(6)
        toast_row.addWidget(self.toast_duration_combo, 1)
        toast_row.addWidget(self.toast_custom_spin, 0)
        self.toast_help = QLabel(tr("settings.toast_help"))
        self.toast_help.setWordWrap(True)
        self.toast_help.setStyleSheet(f"color: {pal(self.theme)['muted']}; font-size: 11px;")
        toast_box = QVBoxLayout()
        toast_box.setSpacing(4)
        toast_box.addLayout(toast_row)
        toast_box.addWidget(self.toast_help)
        hours_row = QHBoxLayout()
        hours_row.setSpacing(6)
        hours_row.addWidget(self.active_start_edit)
        self.to_label = QLabel(tr("settings.to"))
        self.et_label = QLabel(tr("settings.et"))
        hours_row.addWidget(self.to_label)
        hours_row.addWidget(self.active_end_edit)
        hours_row.addWidget(self.et_label)
        hours_row.addStretch()
        # One-click ET session presets: fill the schedule (全天 = schedule off).
        presets_row = QVBoxLayout()               # two lines: fits the narrowest dialog
        presets_row.setSpacing(4)
        preset_lines = [QHBoxLayout(), QHBoxLayout()]
        for line in preset_lines:
            line.setSpacing(6)
            presets_row.addLayout(line)
        self.preset_buttons = {}
        for index, (key, start, end) in enumerate(ET_PRESETS):
            button = QPushButton(tr(f"preset.{key}"))
            button.setToolTip(tr(f"preset.{key}_tip"))
            button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            button.clicked.connect(lambda *_, s=start, e=end: self.apply_hours_preset(s, e))
            preset_lines[0 if index < 2 else 1].addWidget(button)
            self.preset_buttons[key] = button
        for line in preset_lines:
            line.addStretch()

        # Keyword rules: strong signals are highlighted; noise is shown as a plain card only.
        self.strong_input = QLineEdit(str(self.config.get("strong_keywords", DEFAULT_STRONG_KEYWORDS)))
        self.noise_input = QLineEdit(str(self.config.get("noise_keywords", DEFAULT_NOISE_KEYWORDS)))
        for field in (self.strong_input, self.noise_input):
            field.textChanged.connect(lambda *_, f=field: self._mark_rule_validity(f))
            self._mark_rule_validity(field)
        self.keywords_help = QLabel(tr("settings.keywords_help"))
        self.keywords_help.setWordWrap(True)
        self.keywords_help.setStyleSheet(f"color: {pal(self.theme)['muted']}; font-size: 11px;")
        noise_box = QVBoxLayout()
        noise_box.setSpacing(4)
        noise_box.addWidget(self.noise_input)
        noise_box.addWidget(self.keywords_help)

        def _sync_hours_enabled(on):
            for w in (self.active_start_edit, self.active_end_edit, self.quiet_hide_toast_check):
                w.setEnabled(on)
        self.active_hours_check.toggled.connect(_sync_hours_enabled)
        _sync_hours_enabled(self.active_hours_check.isChecked())

        self.theme_check = WrapCheckBox(tr("settings.dark_check"))
        self.theme_check.setChecked(self.config.get("theme", "dark") == "dark")
        self.theme_check.toggled.connect(lambda on: self.restyle("dark" if on else "light"))

        # Accent preset: previewed live in this dialog, reverted on cancel.
        self._original_accent = accent_key()
        self.accent_combo = QComboBox()
        for key, (_label, a, _b) in ACCENTS.items():
            swatch = QPixmap(14, 14)
            swatch.fill(Qt.GlobalColor.transparent)
            sp = QPainter(swatch)
            sp.setRenderHint(QPainter.RenderHint.Antialiasing)
            sp.setPen(Qt.PenStyle.NoPen)
            sp.setBrush(QColor(a))
            sp.drawEllipse(1, 1, 12, 12)
            sp.end()
            self.accent_combo.addItem(QIcon(swatch), tr(f"accent.{key}"), key)
        self.accent_combo.setCurrentIndex(max(0, self.accent_combo.findData(self.config.get("accent", DEFAULT_ACCENT))))
        self.accent_combo.currentIndexChanged.connect(self._preview_accent)

        self.icon_combo = QComboBox()
        self.icon_combo.setIconSize(QSize(24, 24))
        for key in ICON_CHOICES:
            self.icon_combo.addItem(QIcon(app_icon_pixmap(48, key)), tr(f"icon.{key}"), key)
        self.icon_combo.setCurrentIndex(max(0, self.icon_combo.findData(self.config.get("app_icon", DEFAULT_ICON))))

        self.bg_image_path = str(self.config.get("bg_image") or "")
        self.bg_image_label = QLabel()
        self.bg_image_label.setMinimumWidth(120)
        self._update_bg_label()
        self.bg_pick_btn = bg_pick_btn = QPushButton(tr("settings.bg_pick"))
        bg_pick_btn.clicked.connect(self._pick_bg_image)
        self.bg_reset_btn = bg_reset_btn = QPushButton(tr("settings.bg_reset"))
        bg_reset_btn.clicked.connect(self._reset_bg_image)
        self.bg_buttons = [bg_pick_btn, bg_reset_btn]
        bg_row = QHBoxLayout()
        bg_row.setSpacing(6)
        bg_row.addWidget(self.bg_image_label, 1)
        bg_row.addWidget(bg_pick_btn)
        bg_row.addWidget(bg_reset_btn)
        self.bg_overlay_slider = QSlider(Qt.Orientation.Horizontal)
        self.bg_overlay_slider.setRange(0, 90)
        self.bg_overlay_slider.setValue(int(self.config.get("bg_overlay", DEFAULT_OVERLAY)))
        self.bg_overlay_lbl = QLabel(f"{self.bg_overlay_slider.value()}%")
        self.bg_overlay_slider.valueChanged.connect(lambda v: self.bg_overlay_lbl.setText(f"{v}%"))
        overlay_row = QHBoxLayout()
        overlay_row.addWidget(self.bg_overlay_slider)
        overlay_row.addWidget(self.bg_overlay_lbl)

        self.remember_geometry_check = WrapCheckBox(tr("settings.remember_geometry"))
        self.remember_geometry_check.setChecked(bool(self.config.get("remember_window_geometry", True)))
        self.auto_hide_check = WrapCheckBox(tr("settings.auto_hide"))
        self.auto_hide_check.setChecked(bool(self.config.get("auto_hide", False)))

        current_op = round(self.config.get("opacity", DEFAULT_OPACITY) * 100)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setValue(current_op)
        self.opacity_val_lbl = QLabel(f"{current_op}%")
        self.opacity_val_lbl.setStyleSheet(f"color: {accent_colors()[0]}; font-weight: 600;")
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_val_lbl.setText(f"{v}%"))

        op_layout = QHBoxLayout()
        op_layout.addWidget(self.opacity_slider)
        op_layout.addWidget(self.opacity_val_lbl)

        self.dock_combo = QComboBox()
        self.dock_combo.addItem(tr("settings.dock_left"), "left")
        self.dock_combo.addItem(tr("settings.dock_right"), "right")

        # Interface language: switches every open window live; Cancel restores the previous one.
        self._original_language = language()
        self.language_combo = QComboBox()
        for code, name in LANGUAGES.items():
            self.language_combo.addItem(name, code)
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(language())))
        self.language_combo.currentIndexChanged.connect(
            lambda *_: set_language(self.language_combo.currentData()))
        cur_dock = self.config.get("dock_edge", "left")
        self.dock_combo.setCurrentIndex(0 if cur_dock == "left" else 1)

        # 声音提醒: switch, quiet-hours mute, volume + 试听, tone file (default / custom .wav)
        sound = sound_settings(self.config)
        self.sound_enable_check = WrapCheckBox(tr("settings.sound_enable"))
        self.sound_enable_check.setChecked(sound["sound_enabled"])
        self.sound_quiet_check = WrapCheckBox(tr("settings.sound_quiet"))
        self.sound_quiet_check.setChecked(sound["sound_quiet_mute"])
        self.sound_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.sound_volume_slider.setRange(0, 100)
        self.sound_volume_slider.setValue(sound["sound_volume"])
        self.sound_volume_lbl = QLabel(f"{sound['sound_volume']}%")
        self.sound_volume_lbl.setFixedWidth(36)
        self.sound_volume_slider.valueChanged.connect(lambda v: self.sound_volume_lbl.setText(f"{v}%"))
        self.sound_preview_btn = QPushButton(tr("settings.sound_preview"))
        self.sound_preview_btn.clicked.connect(self.preview_sound)
        volume_row = QHBoxLayout()
        volume_row.setSpacing(6)
        volume_row.addWidget(self.sound_volume_slider, 1)
        volume_row.addWidget(self.sound_volume_lbl)
        volume_row.addWidget(self.sound_preview_btn)
        self._sound_preview = getattr(parent, "sound", None) or SoundNotifier()
        self.sound_library = getattr(self._sound_preview, "library", None) or SoundLibrary()
        # Global tone: 8 built-ins + imported local sounds; picking one plays it once.
        self.sound_choice_combo = QComboBox()
        fill_sound_combo(self.sound_choice_combo, self.sound_library, sound["sound_choice"], follow=False)
        style_combo_popup(self.sound_choice_combo, self.theme)
        self.sound_choice_combo.activated.connect(lambda *_: self.preview_sound())
        self.sound_choice_combo.currentIndexChanged.connect(self._relabel_follow_items)
        self.sound_manage_btn = QPushButton(tr("settings.sound_manage"))
        self.sound_manage_btn.clicked.connect(self.open_sound_library)
        sound_choice_row = QHBoxLayout()
        sound_choice_row.setSpacing(6)
        sound_choice_row.addWidget(self.sound_choice_combo, 1)
        sound_choice_row.addWidget(self.sound_manage_btn)
        # 重置: every sound setting back to its default (rows follow the global tone again).
        self.sound_reset_btn = QPushButton(tr("settings.sound_reset"))
        self.sound_reset_btn.clicked.connect(self.reset_sound_settings)
        sound_enable_row = QHBoxLayout()
        sound_enable_row.setSpacing(6)
        sound_enable_row.addWidget(self.sound_enable_check, 1)
        sound_enable_row.addWidget(self.sound_reset_btn)
        self.bg_buttons += [self.sound_preview_btn, self.sound_manage_btn, self.sound_reset_btn]
        self.watch_sound_combos, self.fav_sound_combos = [], []   # parallel to watch_rows / fav_rows

        # Bark push (Favorite alerts only). The key field is masked; it is saved only locally.
        self.bark_enable_check = WrapCheckBox(tr("settings.bark_enable"))
        self.bark_enable_check.setChecked(bool(self.config.get("bark_enabled", False)))
        self.bark_level_combo = QComboBox()
        for level in BARK_LEVELS:
            self.bark_level_combo.addItem(tr(f"settings.bark_level.{level}"), level)
        idx = self.bark_level_combo.findData(self.config.get("bark_level") or BARK_DEFAULT_LEVEL)
        self.bark_level_combo.setCurrentIndex(max(0, idx))
        bark_row = QHBoxLayout()
        bark_row.setSpacing(6)
        bark_row.addWidget(self.bark_enable_check, 1)
        bark_row.addWidget(self.bark_level_combo)
        self.bark_server_input = QLineEdit(str(self.config.get("bark_server_url") or ""))
        self.bark_server_input.setPlaceholderText(tr("settings.bark_server_ph"))
        self.bark_key_input = QLineEdit(str(self.config.get("bark_device_key") or ""))
        self.bark_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.bark_key_input.setPlaceholderText(tr("settings.bark_key_ph"))
        self.bark_group_input = QLineEdit(str(self.config.get("bark_group") or ""))
        self.bark_group_input.setPlaceholderText(BARK_DEFAULTS["bark_group"])
        self.bark_sound_input = QLineEdit(bark_sound_of(self.config))
        self.bark_sound_input.setPlaceholderText(tr("settings.bark_sound_ph"))
        self.bark_icon_input = QLineEdit(str(self.config.get("bark_icon") or ""))
        self.bark_icon_input.setPlaceholderText(tr("settings.bark_icon_ph"))
        self.bark_title_input = QLineEdit(str(self.config.get("bark_title") or ""))
        self.bark_title_input.setPlaceholderText("{author} · {trigger} · {channel}")
        self.bark_title_input.setToolTip("{server} {channel} {author} {trigger} {status} {contract} {time}")
        self.bark_ttl_spin = QSpinBox()
        self.bark_ttl_spin.setRange(0, BARK_MAX_TTL)
        self.bark_ttl_spin.setSingleStep(60)
        self.bark_ttl_spin.setSuffix(" s")
        self.bark_ttl_spin.setSpecialValueText(tr("settings.bark_ttl_never"))
        self.bark_ttl_spin.setValue(bark_ttl_of(self.config))
        # Virtual notification: follows every field below as it is edited, never sends anything.
        self.bark_preview = BarkPreview(self.bark_preview_config, self.bark_preview_alert, self.theme)
        for field in (self.bark_group_input, self.bark_sound_input, self.bark_icon_input, self.bark_title_input,
                      self.strong_input, self.noise_input):
            field.textChanged.connect(self.bark_preview.refresh)
        for combo in (self.bark_level_combo, self.icon_combo):
            combo.currentIndexChanged.connect(self.bark_preview.refresh)
        self.bark_ttl_spin.valueChanged.connect(self.bark_preview.refresh)
        self.bark_enable_check.toggled.connect(self.bark_preview.refresh)

        self.row_labels = {}
        for key, field in (("token", self.token_input), ("language", self.language_combo),
                           ("channels", self.channel_ids_input), ("filter", self.filter_input),
                           ("dock", self.dock_combo), ("schedule", self.active_hours_check),
                           ("hours", hours_row), ("presets", presets_row), ("quiet", self.quiet_hide_toast_check),
                           ("strong", self.strong_input), ("noise", noise_box),
                           ("toast", toast_box), ("sound", sound_enable_row),
                           ("sound_quiet", self.sound_quiet_check), ("sound_volume", volume_row),
                           ("sound_choice", sound_choice_row),
                           ("bark", bark_row), ("bark_server", self.bark_server_input),
                           ("bark_key", self.bark_key_input), ("bark_group", self.bark_group_input),
                           ("bark_ttl", self.bark_ttl_spin), ("bark_sound", self.bark_sound_input),
                           ("bark_icon", self.bark_icon_input), ("bark_title", self.bark_title_input),
                           ("bark_preview", self.bark_preview),
                           ("theme", self.theme_check), ("accent", self.accent_combo),
                           ("icon", self.icon_combo), ("bg", bg_row), ("overlay", overlay_row),
                           ("auto_hide", self.auto_hide_check),
                           ("remember_geometry", self.remember_geometry_check), ("opacity", op_layout)):
            label = self.row_labels[key] = QLabel(tr(f"settings.row.{key}"))
            form.addRow(label, field)

        body = QWidget()
        body.setObjectName("SettingsBody")
        body.setStyleSheet("QWidget#SettingsBody { background: transparent; }")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 8, 0)
        body_layout.setSpacing(14)
        body_layout.addLayout(form)
        self.body_scroll = QScrollArea()
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setWidget(body)
        self.body_scroll.setMinimumHeight(160)
        layout.addWidget(self.body_scroll, 1)   # the body takes the height; buttons stay visible

        watch_box = QFrame()
        watch_box.setObjectName("GlassSection")
        watch_layout = QVBoxLayout(watch_box)
        watch_layout.setContentsMargins(14, 12, 14, 12)
        watch_layout.setSpacing(8)
        self.watch_title = watch_title = QLabel(tr("settings.watch_title"))
        watch_title.setWordWrap(True)
        watch_title.setStyleSheet("font-weight: 600;")
        watch_layout.addWidget(watch_title)
        self.watch_count_label = QLabel(tr("settings.watch_count"))
        self.watch_count_spin = QSpinBox()
        self.watch_count_spin.setRange(1, MAX_SLOT_COUNT)
        initial_watches = normalize_watches(self.config.get("member_watches"), 1)
        slots = int(self.config.get("watch_slots") or DEFAULT_SLOT_COUNT)
        self.watch_count_spin.setValue(max(1, min(MAX_SLOT_COUNT, slots)))
        self.watch_count_row, self.watch_mute_all_btn, self.watch_reset_btn = self._section_count_row(
            self.watch_count_label, self.watch_count_spin, lambda: self.watch_sound_combos,
            WATCH_DEFAULT_SOUND, "settings.watch_reset_tip")
        watch_layout.addLayout(self.watch_count_row)

        self.watch_rows_widget = QWidget()
        self.watch_rows_widget.setObjectName("WatchRows")
        self.watch_rows_widget.setStyleSheet("QWidget#WatchRows { background: transparent; }")
        self.watch_rows_layout = QVBoxLayout(self.watch_rows_widget)
        self.watch_rows_layout.setContentsMargins(0, 0, self.ROWS_RIGHT_MARGIN, 0)
        self.watch_rows_layout.setSpacing(6)
        self.watch_rows_layout.addStretch()
        self.watch_scroll = QScrollArea()
        self.watch_scroll.setWidgetResizable(True)
        self.watch_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.watch_scroll.setWidget(self.watch_rows_widget)
        self.watch_scroll.setFixedHeight(5 * 40)
        style_scroll_area(self.watch_scroll, self.theme)
        watch_layout.addWidget(self.watch_scroll)

        # Rows are created on demand and only hidden when the count shrinks, so typed
        # values survive lowering and raising the count again.
        self.watch_rows = []   # (row_widget, guild, members, channel)
        self._initial_watches = initial_watches
        self.watch_count_spin.valueChanged.connect(self.set_watch_row_count)
        self.set_watch_row_count(self.watch_count_spin.value())
        body_layout.addWidget(watch_box)
        body_layout.addWidget(self._make_special_section())

        # ⭐ 置顶/收藏频道（带单频道）: same style as the watch section; two-way synced with
        # the main panel's ⭐ area and its + button (same "favorite_channels" config).
        fav_box = QFrame()
        fav_box.setObjectName("GlassSection")
        fav_layout = QVBoxLayout(fav_box)
        fav_layout.setContentsMargins(14, 12, 14, 12)
        fav_layout.setSpacing(8)
        self.fav_title = fav_title = QLabel(tr("settings.fav_title"))
        fav_title.setWordWrap(True)
        fav_title.setStyleSheet("font-weight: 600;")
        fav_layout.addWidget(fav_title)
        self.fav_count_label = QLabel(tr("settings.fav_count"))
        self._initial_favorites = normalize_favorites(self.config.get("favorite_channels"),
                                                      self.config.get("alert_channel_ids", ""))
        self.fav_count_spin = QSpinBox()
        self.fav_count_spin.setRange(1, MAX_FAVORITE_SLOTS)
        fav_slots = int(self.config.get("favorite_slots") or DEFAULT_FAVORITE_SLOTS)
        self.fav_count_spin.setValue(max(1, min(MAX_FAVORITE_SLOTS, max(fav_slots, len(self._initial_favorites)))))
        self.fav_count_row, self.fav_mute_all_btn, self.fav_reset_btn = self._section_count_row(
            self.fav_count_label, self.fav_count_spin, lambda: self.fav_sound_combos,
            FAVORITE_DEFAULT_SOUND, "settings.fav_reset_tip")
        fav_layout.addLayout(self.fav_count_row)
        self.fav_rows_widget = QWidget()
        self.fav_rows_widget.setObjectName("FavRows")
        self.fav_rows_widget.setStyleSheet("QWidget#FavRows { background: transparent; }")
        self.fav_rows_layout = QVBoxLayout(self.fav_rows_widget)
        self.fav_rows_layout.setContentsMargins(0, 0, self.ROWS_RIGHT_MARGIN, 0)
        self.fav_rows_layout.setSpacing(6)
        self.fav_rows_layout.addStretch()
        self.fav_scroll = QScrollArea()
        self.fav_scroll.setWidgetResizable(True)
        self.fav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.fav_scroll.setWidget(self.fav_rows_widget)
        self.fav_scroll.setFixedHeight(5 * 40)
        fav_layout.addWidget(self.fav_scroll)
        self.fav_rows = []   # (row_widget, channel, label) — hidden, not deleted, when shrinking
        self.fav_count_spin.valueChanged.connect(self.set_fav_row_count)
        self.set_fav_row_count(self.fav_count_spin.value())
        body_layout.addWidget(fav_box)

        self.hint = hint = QLabel(tr("settings.hint"))
        hint.setStyleSheet(f"color: {pal(self.theme)['muted']}; font-size: 11px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        self.save_btn = save_btn = QPushButton(tr("settings.save"))
        save_btn.setStyleSheet(capsule_button_qss(self.theme, primary=True))
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.accept)

        self.cancel_btn = cancel_btn = QPushButton(tr("settings.cancel"))
        cancel_btn.setStyleSheet(capsule_button_qss(self.theme))
        cancel_btn.clicked.connect(self.reject)

        btn_box.addStretch()
        btn_box.addWidget(cancel_btn)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)
        self.restyle(self.theme)
        self.resize(*settings_size_from_config(self.config))
        # The main window may switch theme while the dialog is open.
        theme_bus().changed.connect(self._external_theme)
        language_bus().changed.connect(self.retranslate)

    def retranslate(self, *_):
        """Re-label everything in the current language (typed values are kept)."""
        self.setWindowTitle(tr("settings.window_title"))
        self.title_label.setText(tr("settings.title"))
        self.close_button.setToolTip(tr("settings.close"))
        self.token_input.setPlaceholderText(tr("settings.token_ph"))
        self.channel_ids_input.setPlaceholderText(tr("settings.channels_ph"))
        self.filter_input.setPlaceholderText(tr("settings.filter_ph"))
        self.active_hours_check.setText(tr("settings.hours_check"))
        self.quiet_hide_toast_check.setText(tr("settings.quiet_check"))
        for i, (_minutes, key) in enumerate(TOAST_DURATION_PRESETS):
            self.toast_duration_combo.setItemText(i, tr(key))
        self.toast_duration_combo.setItemText(len(TOAST_DURATION_PRESETS), tr("settings.toast_custom"))
        self.toast_custom_spin.setSuffix(tr("settings.minutes_suffix"))
        self.toast_help.setText(tr("settings.toast_help"))
        self.keywords_help.setText(tr("settings.keywords_help"))
        for key, button in self.preset_buttons.items():
            button.setText(tr(f"preset.{key}"))
            button.setToolTip(tr(f"preset.{key}_tip"))
        for field in (self.strong_input, self.noise_input):
            self._mark_rule_validity(field)
        self.to_label.setText(tr("settings.to"))
        self.et_label.setText(tr("settings.et"))
        self.theme_check.setText(tr("settings.dark_check"))
        for i in range(self.accent_combo.count()):
            self.accent_combo.setItemText(i, tr(f"accent.{self.accent_combo.itemData(i)}"))
        for i in range(self.icon_combo.count()):
            self.icon_combo.setItemText(i, tr(f"icon.{self.icon_combo.itemData(i)}"))
        self.bg_pick_btn.setText(tr("settings.bg_pick"))
        self.sound_enable_check.setText(tr("settings.sound_enable"))
        self.sound_quiet_check.setText(tr("settings.sound_quiet"))
        self.sound_preview_btn.setText(tr("settings.sound_preview"))
        self.sound_manage_btn.setText(tr("settings.sound_manage"))
        self.sound_reset_btn.setText(tr("settings.sound_reset"))
        self.bark_enable_check.setText(tr("settings.bark_enable"))
        for i in range(self.bark_level_combo.count()):
            self.bark_level_combo.setItemText(i, tr(f"settings.bark_level.{self.bark_level_combo.itemData(i)}"))
        self.bark_server_input.setPlaceholderText(tr("settings.bark_server_ph"))
        self.bark_key_input.setPlaceholderText(tr("settings.bark_key_ph"))
        self.bark_sound_input.setPlaceholderText(tr("settings.bark_sound_ph"))
        self.bark_icon_input.setPlaceholderText(tr("settings.bark_icon_ph"))
        self.bark_ttl_spin.setSpecialValueText(tr("settings.bark_ttl_never"))
        self.bark_preview.retranslate()
        for mute_btn, reset_btn, tip in ((self.watch_mute_all_btn, self.watch_reset_btn, "settings.watch_reset_tip"),
                                         (self.fav_mute_all_btn, self.fav_reset_btn, "settings.fav_reset_tip")):
            mute_btn.setText(tr("settings.rows_mute_all"))
            mute_btn.setToolTip(tr("settings.rows_mute_all_tip"))
            reset_btn.setText(tr("settings.sound_reset"))
            reset_btn.setToolTip(tr(tip))
        self.refresh_sound_combos()
        self.bg_reset_btn.setText(tr("settings.bg_reset"))
        self._update_bg_label()
        self.auto_hide_check.setText(tr("settings.auto_hide"))
        self.remember_geometry_check.setText(tr("settings.remember_geometry"))
        self.dock_combo.setItemText(0, tr("settings.dock_left"))
        self.dock_combo.setItemText(1, tr("settings.dock_right"))
        self.language_combo.blockSignals(True)
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(language())))
        self.language_combo.blockSignals(False)
        for key, label in self.row_labels.items():
            label.setText(tr(f"settings.row.{key}"))
        self.watch_title.setText(tr("settings.watch_title"))
        self.watch_count_label.setText(tr("settings.watch_count"))
        for (_w, _g, members, channel) in self.watch_rows:
            members.setPlaceholderText(tr("settings.member_ph"))
            channel.setPlaceholderText(tr("settings.channel_opt_ph"))
        for combo in self.watch_sound_combos + self.fav_sound_combos:
            combo.setToolTip(tr("settings.row_sound_tip"))
        self.special_title.setText(tr("settings.special_title"))
        self.special_add_btn.setText(tr("settings.special_add"))
        self.refresh_special_members()
        self.fav_title.setText(tr("settings.fav_title"))
        self.fav_count_label.setText(tr("settings.fav_count"))
        for (_w, channel, label) in self.fav_rows:
            channel.setPlaceholderText(tr("settings.fav_channel_ph"))
            label.setPlaceholderText(tr("settings.fav_label_ph"))
        self.hint.setText(tr("settings.hint"))
        self.save_btn.setText(tr("settings.save"))
        self.cancel_btn.setText(tr("settings.cancel"))

    def _external_theme(self, theme):
        self.theme_check.blockSignals(True)
        self.theme_check.setChecked(theme == "dark")
        self.theme_check.blockSignals(False)
        self.restyle(theme)

    def restyle(self, theme):
        """Apply a theme (and the current accent) to every part of the dialog, live."""
        self.theme = theme
        p = pal(theme)
        self.setStyleSheet(dialog_qss(theme))
        self.bark_preview.set_theme(theme)
        self.close_button.set_theme(theme)
        self.save_btn.setStyleSheet(capsule_button_qss(theme, primary=True))
        for btn in [self.cancel_btn] + self.bg_buttons:
            btn.setStyleSheet(capsule_button_qss(theme))
        self.hint.setStyleSheet(f"color: {p['muted']}; font-size: 11px;")
        self.toast_help.setStyleSheet(f"color: {p['muted']}; font-size: 11px;")
        self.keywords_help.setStyleSheet(f"color: {p['muted']}; font-size: 11px;")
        style_scroll_area(self.watch_scroll, theme)
        style_scroll_area(self.fav_scroll, theme)
        style_scroll_area(self.special_scroll, theme)
        style_combo_popup(self.special_combo, theme)
        self.refresh_special_members()             # its Remove buttons carry the theme
        style_scroll_area(self.body_scroll, theme)
        for combo in [self.sound_choice_combo] + self.watch_sound_combos + self.fav_sound_combos:
            style_combo_popup(combo, theme)
        self.opacity_val_lbl.setStyleSheet(f"color: {accent_colors()[0]}; font-weight: 600;")
        self.bg_image_label.setStyleSheet(f"color: {p['muted']}; font-size: 11px;")
        if win_glass.is_blurred(self):
            win_glass.apply(self)
        self.update()

    def _preview_accent(self, *_):
        set_accent(self.accent_combo.currentData())
        self.restyle(self.theme)

    def reject(self):
        set_accent(self._original_accent)
        set_language(self._original_language)
        super().reject()

    def _update_bg_label(self):
        path = self.bg_image_path
        self.bg_image_label.setText(os.path.basename(path) if path else tr("settings.bg_default"))
        self.bg_image_label.setToolTip(path)

    def sound_config(self) -> dict:
        return {"sound_enabled": self.sound_enable_check.isChecked(),
                "sound_quiet_mute": self.sound_quiet_check.isChecked(),
                "sound_volume": self.sound_volume_slider.value(),
                "sound_choice": self.sound_choice_combo.currentData() or SOUND_DEFAULT_CHOICE}

    def preview_sound(self, choice=None):
        """试听: plays once with the dialog's current volume and global (or the given) tone."""
        return self._sound_preview.preview(self.sound_config(), choice)

    def reset_sound_settings(self):
        """重置: sound on, quiet-hours mute on, 70 %, the default tone, and every favourite /
        member-watch row back to "Default (global)". Saved with the dialog (Cancel keeps the old)."""
        self.sound_enable_check.setChecked(SOUND_DEFAULTS["sound_enabled"])
        self.sound_quiet_check.setChecked(SOUND_DEFAULTS["sound_quiet_mute"])
        self.sound_volume_slider.setValue(SOUND_DEFAULTS["sound_volume"])
        self.sound_choice_combo.setCurrentIndex(max(0, self.sound_choice_combo.findData(SOUND_DEFAULT_CHOICE)))
        self.set_row_sounds(self.watch_sound_combos, WATCH_DEFAULT_SOUND)
        self.set_row_sounds(self.fav_sound_combos, FAVORITE_DEFAULT_SOUND)

    ROWS_RIGHT_MARGIN = 6       # the row lists' right margin: the buttons end where the tone drop-downs do

    def _section_count_row(self, label, spin, combos, default, reset_tip):
        """One line shared by both sections: "Number of …:" + spin box on the left,
        「全部静音」 + 「重置」 on the right, vertically centred. Same structure, sizes and
        margins for the watch and the Favorite section, so both lines align exactly."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, self.ROWS_RIGHT_MARGIN, 0)
        row.setSpacing(6)
        spin.setFixedWidth(72)
        row.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(spin, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        mute, reset = self._row_sound_buttons(row, combos, default, reset_tip)
        return row, mute, reset

    def _row_sound_buttons(self, row, combos, default, reset_tip):
        """「全部静音」 + 「重置」 for one section's tone drop-downs. They only change the
        dialog's controls; Save persists them (Cancel keeps the old values)."""
        buttons = []
        for text, tip, value in (("settings.rows_mute_all", "settings.rows_mute_all_tip", SOUND_MUTE),
                                 ("settings.sound_reset", reset_tip, default)):
            button = QPushButton(tr(text))
            button.setToolTip(tr(tip))
            button.clicked.connect(lambda *_, v=value: self.set_row_sounds(combos(), v))
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            buttons.append(button)
        self.bg_buttons += buttons
        return buttons

    @staticmethod
    def set_row_sounds(combos, value):
        for combo in combos:
            combo.setCurrentIndex(max(0, combo.findData(value)))

    def _global_tone_name(self) -> str:
        return self.sound_choice_combo.currentText()

    def _relabel_follow_items(self, *_):
        """Row drop-downs name the global tone they follow; kept in step with the global combo."""
        text = tr("sound.follow", name=self._global_tone_name())
        for combo in self.watch_sound_combos + self.fav_sound_combos + self._special_sound_combos():
            index = combo.findData(SOUND_FOLLOW_GLOBAL)
            if index >= 0:
                combo.setItemText(index, text)

    def _make_row_sound_combo(self, current):
        combo = QComboBox()
        combo.setFixedWidth(150)
        combo.view().setMinimumWidth(240)          # the popup shows the full "Default (global: …)"
        combo.setToolTip(tr("settings.row_sound_tip"))
        fill_sound_combo(combo, self.sound_library, current, follow=True, global_name=self._global_tone_name())
        style_combo_popup(combo, self.theme)
        combo.activated.connect(lambda *_, c=combo: c.currentData() != SOUND_MUTE and self.preview_sound(c.currentData()))
        return combo

    def refresh_sound_combos(self):
        """Re-fill every tone drop-down (language switch, sounds imported / deleted)."""
        fill_sound_combo(self.sound_choice_combo, self.sound_library,
                         self.sound_choice_combo.currentData(), follow=False)
        for combo in self.watch_sound_combos + self.fav_sound_combos + self._special_sound_combos():
            fill_sound_combo(combo, self.sound_library, combo.currentData(), follow=True,
                             global_name=self._global_tone_name())

    def open_sound_library(self):
        dlg = SoundLibraryDialog(self, self.sound_library, self._sound_preview, self.sound_config, self.theme)
        dlg.exec()
        self.refresh_sound_combos()
        return dlg

    def _pick_bg_image(self):
        start = os.path.dirname(self.bg_image_path) if self.bg_image_path else os.path.expanduser("~/Pictures")
        path, _ = QFileDialog.getOpenFileName(self, tr("settings.bg_dialog"), start, tr("settings.bg_filter"))
        if path:
            self.bg_image_path = path
            self._update_bg_label()

    def _reset_bg_image(self):
        self.bg_image_path = ""
        self._update_bg_label()

    def _make_watch_row(self, index):
        watch = self._initial_watches[index] if index < len(self._initial_watches) else {"guild_id": "", "members": "", "channel_id": ""}
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        num = QLabel(f"{index + 1}.")
        num.setFixedWidth(20)
        guild = QLineEdit(watch["guild_id"])
        guild.setPlaceholderText("Server ID")
        members = QLineEdit(watch["members"])
        members.setPlaceholderText(tr("settings.member_ph"))
        channel = QLineEdit(watch["channel_id"])
        channel.setPlaceholderText(tr("settings.channel_opt_ph"))
        row.addWidget(num)
        row.addWidget(guild, 3)
        row.addWidget(members, 4)
        row.addWidget(channel, 3)
        sound = self._make_row_sound_combo(watch.get("sound") or WATCH_DEFAULT_SOUND)
        row.addWidget(sound)
        self.watch_sound_combos.append(sound)
        for field in (guild, members):
            field.textChanged.connect(self.refresh_special_members)
        self.watch_rows_layout.insertWidget(self.watch_rows_layout.count() - 1, row_widget)
        return (row_widget, guild, members, channel)

    def apply_hours_preset(self, start, end):
        """ET preset buttons: None/None = listen all day (schedule off), else fill the times."""
        if start is None:
            self.active_hours_check.setChecked(False)
            return
        self.active_hours_check.setChecked(True)
        for edit, value in ((self.active_start_edit, start), (self.active_end_edit, end)):
            t = parse_hhmm(value, value)
            edit.setTime(QTime(t.hour, t.minute))

    @staticmethod
    def _mark_rule_validity(field):
        """Invalid regex -> red edge + tip (the monitor still uses the literal words)."""
        valid = rule_is_valid(field.text())
        field.setProperty("invalid", not valid)
        field.setStyleSheet("" if valid else "border: 1px solid #F43F5E;")
        field.setToolTip("" if valid else tr("settings.regex_invalid"))

    def _sync_toast_custom(self, *_):
        self.toast_custom_spin.setVisible(self.toast_duration_combo.currentData() == "custom")

    def toast_duration_minutes(self) -> int:
        data = self.toast_duration_combo.currentData()
        return self.toast_custom_spin.value() if data == "custom" else int(data)

    def _make_fav_row(self, index):
        fav = self._initial_favorites[index] if index < len(self._initial_favorites) else {"channel_id": "", "label": ""}
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        num = QLabel(f"{index + 1}.")
        num.setFixedWidth(20)
        channel = QLineEdit(fav["channel_id"])
        channel.setPlaceholderText(tr("settings.fav_channel_ph"))
        label = QLineEdit(fav["label"])
        label.setPlaceholderText(tr("settings.fav_label_ph"))
        row.addWidget(num)
        row.addWidget(channel, 3)
        row.addWidget(label, 2)
        sound = self._make_row_sound_combo(fav.get("sound") or FAVORITE_DEFAULT_SOUND)
        row.addWidget(sound)
        self.fav_sound_combos.append(sound)
        self.fav_rows_layout.insertWidget(self.fav_rows_layout.count() - 1, row_widget)
        return (row_widget, channel, label)

    def set_fav_row_count(self, count):
        count = max(1, min(MAX_FAVORITE_SLOTS, int(count)))
        while len(self.fav_rows) < count:
            self.fav_rows.append(self._make_fav_row(len(self.fav_rows)))
        for i, (row_widget, *_rest) in enumerate(self.fav_rows):
            row_widget.setVisible(i < count)

    @property
    def fav_inputs(self):
        """(channel, label) line edits of the visible favourite rows."""
        return [(c, l) for (_w, c, l) in self.fav_rows[:self.fav_count_spin.value()]]

    def set_watch_row_count(self, count):
        count = max(1, min(MAX_SLOT_COUNT, int(count)))
        while len(self.watch_rows) < count:
            self.watch_rows.append(self._make_watch_row(len(self.watch_rows)))
        for i, (row_widget, *_rest) in enumerate(self.watch_rows):
            row_widget.setVisible(i < count)
        self.refresh_special_members()

    # ---- special members
    def _make_special_section(self) -> QFrame:
        """Members whose every post goes to Bark, picked from the watch rows above.
        Adding and removing takes effect at once (no Save needed)."""
        box = QFrame()
        box.setObjectName("GlassSection")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        self.special_title = QLabel(tr("settings.special_title"))
        self.special_title.setWordWrap(True)
        self.special_title.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.special_title)

        self.special_combo = QComboBox()
        self.special_combo.setIconSize(QSize(COMBO_AVATAR_SIZE, COMBO_AVATAR_SIZE))
        self.special_add_btn = QPushButton(tr("settings.special_add"))
        self.special_add_btn.setAutoDefault(False)
        self.special_add_btn.clicked.connect(lambda: self.add_special_member(self.special_combo.currentData()))
        self.bg_buttons.append(self.special_add_btn)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.special_combo, 1)
        row.addWidget(self.special_add_btn)
        layout.addLayout(row)

        rows = QWidget()
        rows.setObjectName("SpecialRows")
        rows.setStyleSheet("QWidget#SpecialRows { background: transparent; }")
        self.special_rows_layout = QVBoxLayout(rows)
        self.special_rows_layout.setContentsMargins(0, 0, self.ROWS_RIGHT_MARGIN, 0)
        self.special_rows_layout.setSpacing(6)
        self.special_rows_layout.addStretch()
        self.special_scroll = QScrollArea()
        self.special_scroll.setWidgetResizable(True)
        self.special_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.special_scroll.setWidget(rows)
        layout.addWidget(self.special_scroll)

        self.special_members = normalize_special_members(self.config.get("special_members"))
        self.special_sounds = normalize_special_member_sounds(self.config.get("special_member_sounds"),
                                                              self.special_members)
        self.special_remove_btns = {}        # token -> its Remove button
        self.special_bark_sounds = normalize_special_member_sounds(
            self.config.get("special_member_bark_sounds"), self.special_members)
        self.special_sound_combos = {}       # token -> its tone drop-down
        self.special_bark_combos = {}        # token -> its Bark ringtone drop-down
        self.special_preview_btns = {}       # token -> its ▶ button
        self.refresh_special_members()
        return box

    def monitored_members(self) -> list:
        """Member tokens of the watch rows as typed right now (rows need a server ID too)."""
        return watched_members([{"guild_id": g.text(), "members": m.text()} for g, m, _c in self.watch_inputs])

    def _member_label(self, token) -> str:
        names = getattr(self.parent(), "names", None)
        name = names.user_name(token) if names is not None else ""
        return f"{name} · {token}" if name and name != token else token

    def _member_icon(self, token, label) -> QIcon:
        avatar = getattr(self.parent(), "_member_combo_avatar", None)
        return QIcon(avatar(token, label) if avatar is not None else initial_avatar_pixmap(label))

    def refresh_special_members(self, *_):
        """The pick list (watched, not special yet) and one row per special member."""
        if not hasattr(self, "special_members"):
            return                                # still building the watch rows
        monitored = self.monitored_members()
        known, special = {m.lower() for m in monitored}, {m.lower() for m in self.special_members}
        current = self.special_combo.currentData()
        self.special_combo.clear()
        for token in monitored:
            if token.lower() not in special:
                label = self._member_label(token)
                self.special_combo.addItem(self._member_icon(token, label), label, token)
        self.special_add_btn.setEnabled(self.special_combo.count() > 0)
        self.special_combo.setEnabled(self.special_combo.count() > 0)
        if not self.special_combo.count():
            self.special_combo.addItem(tr("settings.special_none_left"), None)
        self.special_combo.setCurrentIndex(max(0, self.special_combo.findData(current)))

        while self.special_rows_layout.count() > 1:
            old = self.special_rows_layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.special_remove_btns = {}
        self.special_sound_combos, self.special_preview_btns, self.special_bark_combos = {}, {}, {}
        for token in self.special_members:
            row_widget = QWidget()
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            label = self._member_label(token)
            icon = QLabel()
            icon.setPixmap(self._member_icon(token, label).pixmap(COMBO_AVATAR_SIZE, COMBO_AVATAR_SIZE))
            text = QLabel(label if token.lower() in known else tr("settings.special_unwatched", member=label))
            text.setTextFormat(Qt.TextFormat.PlainText)
            if token.lower() not in known:
                text.setStyleSheet("color: #F59E0B;")
            remove = QPushButton(tr("settings.special_remove"))
            remove.setAutoDefault(False)
            remove.setStyleSheet(capsule_button_qss(self.theme))
            remove.clicked.connect(lambda _=False, t=token: self.remove_special_member(t))
            sound = self._make_row_sound_combo(self.special_sounds.get(token, SOUND_FOLLOW_GLOBAL))
            sound.setToolTip(tr("settings.special_sound_tip"))
            preview = QPushButton("▶")
            preview.setAutoDefault(False)
            preview.setFixedWidth(34)
            preview.setStyleSheet(capsule_button_qss(self.theme))
            preview.clicked.connect(lambda _=False, c=sound: self.preview_sound(c.currentData()))
            sound.currentIndexChanged.connect(
                lambda *_, t=token, c=sound: self.set_special_member_sound(t, c.currentData()))
            row.addWidget(icon)
            row.addWidget(text, 1)
            bark = self._make_bark_ringtone_combo(self.special_bark_sounds.get(token, "default"))
            bark.currentIndexChanged.connect(
                lambda *_, t=token, c=bark: self.set_special_member_bark_sound(t, c.currentData()))
            row.addWidget(sound)
            row.addWidget(preview)
            row.addWidget(bark)
            row.addWidget(remove)
            self.special_bark_combos[token] = bark
            self.special_remove_btns[token] = remove
            self.special_sound_combos[token] = sound
            self.special_preview_btns[token] = preview
            self._update_special_preview(token)
            self.special_rows_layout.insertWidget(self.special_rows_layout.count() - 1, row_widget)
        self.special_scroll.setVisible(bool(self.special_members))
        self.special_scroll.setFixedHeight(min(5, max(1, len(self.special_members))) * 36)

    def add_special_member(self, token):
        """Add the picked member (once); the pick list only offers members of the rows above."""
        members = normalize_special_members(self.special_members + [token])
        if members != self.special_members:
            self._store_special_members(members)

    def remove_special_member(self, token):
        self._store_special_members([m for m in self.special_members if m != token])

    def _store_special_members(self, members):
        self.special_members = members
        self.special_sounds = normalize_special_member_sounds(self.special_sounds, members)
        self.special_bark_sounds = normalize_special_member_sounds(self.special_bark_sounds, members)
        self.config["special_members"] = list(members)
        self.config["special_member_sounds"] = dict(self.special_sounds)
        self.config["special_member_bark_sounds"] = dict(self.special_bark_sounds)
        apply = getattr(self.parent(), "set_special_members", None)
        if apply is not None:
            apply(members, self.special_sounds, self.special_bark_sounds)
        self.refresh_special_members()

    def _make_bark_ringtone_combo(self, current):
        """Bark (phone) ringtone for one special member: follow bark_sound, silent, or a ringtone."""
        combo = QComboBox()
        combo.setFixedWidth(118)
        combo.view().setMinimumWidth(200)
        combo.setToolTip(tr("settings.special_bark_tip"))
        combo.addItem(tr("settings.special_bark_default"), "default")
        combo.addItem(tr("settings.special_bark_mute"), "mute")
        for name in BARK_RINGTONES:
            combo.addItem(f"Bark: {name}", name)
        index = combo.findData(current)
        if index < 0:                                  # a name typed elsewhere: keep it
            combo.addItem(f"Bark: {current}", current)
            index = combo.count() - 1
        combo.setCurrentIndex(index)
        style_combo_popup(combo, self.theme)
        return combo

    def set_special_member_bark_sound(self, token, value):
        """Bark ringtone picked for one special member: in force and saved at once."""
        if token not in self.special_members or not value:
            return
        self.special_bark_sounds = dict(self.special_bark_sounds, **{token: value})
        self.config["special_member_bark_sounds"] = dict(self.special_bark_sounds)
        apply = getattr(self.parent(), "set_special_member_bark_sounds", None)
        if apply is not None:
            apply(self.special_bark_sounds)

    def _special_sound_combos(self) -> list:
        return list(getattr(self, "special_sound_combos", {}).values())

    def _update_special_preview(self, token):
        """▶ is greyed out on a muted member; its tooltip says global mute wins."""
        button, combo = self.special_preview_btns.get(token), self.special_sound_combos.get(token)
        if button is None or combo is None:
            return
        muted = combo.currentData() == SOUND_MUTE
        button.setEnabled(not muted)
        button.setToolTip(tr("settings.special_muted_tip") if muted else tr("settings.special_preview_tip"))

    def set_special_member_sound(self, token, value):
        """Tone picked for one special member: in force and saved at once (no Save needed)."""
        if token not in self.special_members or not value:
            return
        self.special_sounds = dict(self.special_sounds, **{token: value})
        self.config["special_member_sounds"] = dict(self.special_sounds)
        apply = getattr(self.parent(), "set_special_member_sounds", None)
        if apply is not None:
            apply(self.special_sounds)
        self._update_special_preview(token)

    @property
    def watch_inputs(self):
        """(guild, members, channel) line edits of the visible rows."""
        return [(g, m, c) for (_w, g, m, c) in self.watch_rows[:self.watch_count_spin.value()]]

    def bark_settings(self) -> dict:
        """The Bark fields as typed, except the device key."""
        return {
            "bark_enabled": self.bark_enable_check.isChecked(),
            "bark_level": self.bark_level_combo.currentData(),
            "bark_server_url": self.bark_server_input.text().strip() or BARK_DEFAULTS["bark_server_url"],
            "bark_group": self.bark_group_input.text().strip() or BARK_DEFAULTS["bark_group"],
            "bark_ttl": self.bark_ttl_spin.value(),
            "bark_sound": self.bark_sound_input.text().strip() or BARK_DEFAULTS["bark_sound"],
            "bark_icon": self.bark_icon_input.text().strip(),
            "bark_title": self.bark_title_input.text().strip(),
        }

    def bark_preview_config(self) -> dict:
        return dict(self.bark_settings(), app_icon=self.icon_combo.currentData())

    def bark_preview_alert(self, message, cfg, names, favorite):
        """bark_alert() under the keyword rules typed right now; None if it would not be pushed."""
        rules = KeywordRules(self.strong_input.text().strip(), self.noise_input.text().strip())
        if not bark_wanted(message, rules.classify(message), favorite):
            return None
        return bark_alert(message, names, rules, cfg["bark_title"], favorite)

    def get_settings(self) -> dict:
        return {
            "token": self.token_input.text().strip(),
            "channel_ids": self.channel_ids_input.text().strip(),
            # Keep writing the legacy key so an older installed build retains its channel group.
            "additional_channels": self.channel_ids_input.text().strip(),
            "filter_keyword": self.filter_input.text().strip(),
            "dock_edge": self.dock_combo.currentData(),
            "language": self.language_combo.currentData(),
            **self.sound_config(),
                "active_hours_enabled": self.active_hours_check.isChecked(),
            "active_start": self.active_start_edit.time().toString("HH:mm"),
            "active_end": self.active_end_edit.time().toString("HH:mm"),
            "quiet_hide_toast": self.quiet_hide_toast_check.isChecked(),
            "toast_duration": self.toast_duration_minutes(),
            **self.bark_settings(),
            "bark_device_key": self.bark_key_input.text().strip(),
            "strong_keywords": self.strong_input.text().strip(),
            "noise_keywords": self.noise_input.text().strip(),
            "watch_slots": self.watch_count_spin.value(),
            "theme": "dark" if self.theme_check.isChecked() else "light",
            "theme_follow_system": bool(self.config.get("theme_follow_system"))
            and self.theme_check.isChecked() == (self.config.get("theme", "dark") == "dark"),
            "accent": self.accent_combo.currentData(),
            "app_icon": self.icon_combo.currentData(),
            "bg_image": self.bg_image_path,
            "bg_overlay": self.bg_overlay_slider.value(),
            "favorite_slots": self.fav_count_spin.value(),
            "favorite_channels": normalize_favorites([
                {"channel_id": c.text(), "label": l.text(), "sound": snd.currentData()}
                for (c, l), snd in zip(self.fav_inputs, self.fav_sound_combos)]),
            "auto_hide": self.auto_hide_check.isChecked(),
            "remember_window_geometry": self.remember_geometry_check.isChecked(),
            "fixed_expanded": not self.auto_hide_check.isChecked(),
            "member_watches": normalize_watches([
                {"guild_id": g.text(), "members": m.text(), "channel_id": c.text(), "sound": snd.currentData()}
                for (g, m, c), snd in zip(self.watch_inputs, self.watch_sound_combos)],
                self.watch_count_spin.value()),
            "special_members": list(self.special_members),
            "special_member_sounds": dict(self.special_sounds),
            "special_member_bark_sounds": dict(self.special_bark_sounds),
            "opacity": self.opacity_slider.value() / 100.0
        }

    def center_on_screen(self):
        screen = self.screen() or (self.parent().screen() if self.parent() else QApplication.primaryScreen())
        if screen:
            geo = screen.availableGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
            self.move(x, y)

    RADIUS = GLASS_RADIUS

    def showEvent(self, event):
        super().showEvent(event)
        screen = self.screen() or QApplication.primaryScreen()
        if screen:   # never taller / wider than the screen
            geo = screen.availableGeometry()
            self.resize(min(self.width(), geo.width() - 40), min(self.height(), geo.height() - 40))
        self.center_on_screen()
        win_glass.apply(self)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                    self.RADIUS, self.theme, blurred=win_glass.is_blurred(self),
                    widget=self)
        painter.end()

    def saved_size(self) -> dict:
        return {"settings_width": max(SETTINGS_MIN_SIZE[0], self.width()),
                "settings_height": max(SETTINGS_MIN_SIZE[1], self.height())}

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edges = self.resize_edges_at(pos)
            if edges:   # edges win over title-row dragging
                self.start_resize(edges, event.globalPosition().toPoint())
                event.accept()
                return
            if pos.y() < 48:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._resize_edges:
            self.setGeometry(self.manual_resize_geometry(event.globalPosition().toPoint()))
            event.accept()
            return
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        self._update_resize_cursor(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._resize_edges = Qt.Edge(0)
        if self._drag_offset is not None:
            self._drag_offset = None
        super().mouseReleaseEvent(event)


class GlassBackgroundCard(QFrame):
    """Liquid-glass main panel: translucent layered fill, specular rim, 20px corners."""
    RADIUS = GLASS_RADIUS

    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self.setObjectName("MainCard")
        self.theme = theme
        self.setStyleSheet("QFrame#MainCard { background: transparent; border: none; }")

        self.background = QPixmap()
        self._bg_path, self._bg_scaled = "", None
        self.overlay = 55   # % strength of the frosted dark/light layer over a custom image

    def set_theme(self, theme: str):
        self.theme = theme
        self.update()

    def set_background(self, path: str, overlay: int = 55) -> bool:
        """Custom local image (PNG/JPG/WEBP) under the glass; empty path = default glass."""
        self.overlay = max(0, min(100, int(overlay)))
        path = path if path and os.path.exists(path) else ""
        self.window().setProperty(win_glass.CUSTOM_BACKGROUND, bool(path))
        if path != getattr(self, "_bg_path", None):     # a theme switch keeps the decoded image
            self._bg_path = path
            self.background = QPixmap(path) if path else QPixmap()
            self._bg_scaled = None
        self.update()
        return not self.background.isNull()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self.RADIUS
        if win_glass.is_floating(self):
            # One shared outer plate: the wallpaper stays visible through a sheer veil and a
            # rim, and the pills sit inside it. (It also keeps the mouse for drag / resize.)
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            wallpaper.paint(painter, self, path, self.theme)
            veil = QColor(glass_layers(self.theme)["base"])
            veil.setAlphaF(0.16 if self.theme != "light" else 0.22)
            painter.fillPath(path, veil)
            paint_rim(painter, rect, radius)
            painter.end()
            return
        if not self.background.isNull():
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            painter.save()
            painter.setClipPath(path)
            # Fill the panel: scale to cover, centre, crop the overflow.
            if self._bg_scaled is None or self._bg_scaled[0] != self.size():
                self._bg_scaled = (self.size(), self.background.scaled(
                    self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation))
            scaled = self._bg_scaled[1]
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            veil = QColor(glass_layers(self.theme)["base"])
            veil.setAlphaF(self.overlay / 100.0)
            painter.fillPath(path, veil)
            painter.restore()
        paint_glass(painter, rect, radius, self.theme, widget=self,
                    blurred=win_glass.is_blurred(self) or not self.background.isNull())
        painter.end()


class GlassFrame(QFrame):
    """Rounded glass sub-card with optional colour tint and a glowing left light bar."""
    floats = False                     # its own piece of glass over the wallpaper
    def __init__(self, parent=None, theme="dark", accent=None, radius=12.0, bar=True, fills_window=False):
        super().__init__(parent)
        self.setObjectName("GlassFrame")
        self.theme, self.accent, self.radius, self.bar = theme, accent, radius, bar
        self.fills_window = fills_window   # outer shape of its window -> follow native corners
        self.hovered = False               # dark cards brighten slightly under the mouse
        self.highlight = False             # 2px border + glow in the *current theme accent*
        self.setStyleSheet("QFrame#GlassFrame { background: transparent; border: none; }")

    def set_accent(self, accent):
        self.accent = accent
        self.update()

    def paint_accent(self):
        """Highlighted frames (strong keyword, Favorite pop-up) take border, glow, light bar and
        tinted glass from the current theme accent, read at paint time so an accent change
        applies at once; other frames keep their own tint (member colour, grey when closed)."""
        if self.highlight:
            return QColor(accent_colors()[0])
        return QColor(self.accent) if self.accent else None

    def enterEvent(self, event):
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        accent = self.paint_accent()
        radius = self.radius
        floating = self.fills_window or (self.floats and win_glass.is_floating(self))
        paint_glass(painter, rect, radius, self.theme, tint=accent, blurred=win_glass.is_blurred(self),
                    surface="window" if floating else "card", hover=self.hovered, widget=self)
        if accent is not None:
            if self.bar:
                bar = QRectF(rect.left() + 5, rect.top() + 10, 3.0, max(8.0, rect.height() - 20))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawRoundedRect(bar, 1.5, 1.5)
            if self.highlight:            # 2px accent border + soft inner glow (inside the blur)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for inset, width, alpha in ((5.0, 6.0, 40), (3.0, 3.0, 90), (1.0, 2.0, 255)):
                    glow = QColor(accent)
                    glow.setAlpha(alpha)
                    painter.setPen(QPen(glow, width))
                    painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                                            max(1.0, radius - inset + 1), max(1.0, radius - inset + 1))
        painter.end()


def widget_theme(widget, default="dark") -> str:
    """Nearest `theme` attribute up the parent chain ("dark" / "light")."""
    while widget is not None:
        theme = getattr(widget, "theme", None)
        if theme in ("dark", "light"):
            return theme
        widget = widget.parentWidget()
    return default


class CopiedBadge(QWidget):
    """Small rounded translucent pill next to the cursor: never takes focus or mouse input,
    holds briefly, then fades out and deletes itself. Only one is shown at a time."""
    HOLD_MS, FADE_MS, RADIUS = 750, 260, 10.0
    _current = None

    def __init__(self, text, theme="dark"):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        for attr in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_ShowWithoutActivating,
                     Qt.WidgetAttribute.WA_TransparentForMouseEvents, Qt.WidgetAttribute.WA_DeleteOnClose):
            self.setAttribute(attr)
        self.theme, self.text = theme, "✓  " + text
        self.setFont(ui_font(9, QFont.Weight.DemiBold))
        fm = self.fontMetrics()
        self.setFixedSize(fm.horizontalAdvance(self.text) + 22, fm.height() + 10)
        from PyQt6.QtCore import QPropertyAnimation, QEasingCurve
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(self.FADE_MS)
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.0)
        self.fade.setEasingCurve(QEasingCurve.Type.InQuad)
        self.fade.finished.connect(self.close)
        self.hold = QTimer(self, singleShot=True, interval=self.HOLD_MS)
        self.hold.timeout.connect(self.fade.start)
        self.hold.start()

    def colors(self):
        if self.theme == "light":
            return QColor(255, 255, 255, 232), QColor(15, 23, 42, 40), QColor(15, 23, 42)
        return QColor(30, 41, 59, 225), QColor(255, 255, 255, 46), QColor(248, 250, 252)

    def paintEvent(self, event):
        fill, border, ink = self.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(border, 1))
        p.setBrush(fill)
        p.drawRoundedRect(rect, self.RADIUS, self.RADIUS)
        p.setPen(QColor(LIVE_GREEN) if self.text.startswith("✓") else ink)
        fm = self.fontMetrics()
        x, y = 11, (self.height() + fm.ascent() - fm.descent()) // 2
        p.drawText(x, y, "✓")
        p.setPen(ink)
        p.drawText(x + fm.horizontalAdvance("✓  "), y, self.text[3:])

    @classmethod
    def flash(cls, text, theme="dark", pos=None):
        old = cls._current
        if old is not None and not sip.isdeleted(old):
            old.close()
        badge = cls._current = cls(text, theme)
        pos = pos or QCursor.pos()
        badge.move(pos + QPoint(14, 16))
        badge.show()
        return badge


def copy_to_clipboard(text: str, anchor=None) -> str:
    """Copy and flash a small "Copied" badge near the cursor."""
    QApplication.clipboard().setText(text or "")
    if anchor is not None and text:
        CopiedBadge.flash(tr("card.copied"), widget_theme(anchor))
    return text or ""


def launch_discord(link: str) -> bool:
    """Desktop app launch (see discord_jump); False when it is not installed or fails."""
    return discord_jump.open_in_desktop_app(link)


def open_message_link(message: dict) -> bool:
    """Open the message in the Discord desktop app, or in the browser without one.
    False (and nothing happens) when the message has no ids."""
    message = with_guild(message, DiscordMessageCard.name_cache)
    return discord_jump.open_message(message, app_opener=launch_discord)


def message_menu(parent, message: dict, text: str) -> QMenu:
    """Right-click menu of a card / pop-up: copy text, copy contract (if any), open in Discord."""
    menu = QMenu(parent)
    menu.addAction(tr("card.copy_text"), lambda: copy_to_clipboard(text, parent))
    contract = extract_contract(text)
    if contract:
        menu.addAction(tr("card.copy_contract", contract=contract), lambda: copy_to_clipboard(contract, parent))
    if message_link(message):
        menu.addAction(tr("card.open_discord"), lambda: open_message_link(message))
    return menu


def copy_contract_or_text(text: str, anchor=None) -> str:
    """Double-click: the option contract (`SPX 7070p`) if the text has one, else the text."""
    return copy_to_clipboard(extract_contract(text) or text, anchor)


def readable_text(message: dict) -> str:
    """A message's text with mentions resolved through the shared name cache."""
    message = message or {}
    return clean_links(resolve_mentions(str(message.get("content") or ""), DiscordMessageCard.name_cache, message))


class MessageActions:
    """Copy / jump behaviour shared by list cards, Favorite rows and the pinned entry bar:
    a click opens the message in Discord, a double-click copies the contract (else the text),
    right-click opens the menu. Because the first half of a double-click looks like a click, the
    jump waits for the system double-click time; `link_labels` (time / channel) jump at once.
    Dragging (selecting text, moving the window) is never a click, and buttons, attachment
    links and images keep their own clicks. Child labels are watched with an event filter so
    none of them can swallow the mouse."""
    link_labels = ()
    _press_at = None
    _click_timer = None

    def watch_children(self, labels):
        """Text labels to watch (not thumbnails / attachment links: they keep their own clicks)."""
        self._watched = tuple(labels)
        for label in labels:
            label.installEventFilter(self)
        self._click_timer = QTimer(self, singleShot=True)
        self._click_timer.timeout.connect(lambda: open_message_link(self.message or {}))
        self.update_jump_hint()

    def update_jump_hint(self):
        """Hand cursor + tool tip, only when the message has the ids to jump to."""
        can_jump = bool(message_link(self.message or {}))
        shape = Qt.CursorShape.PointingHandCursor if can_jump else Qt.CursorShape.ArrowCursor
        for widget in (self, *self._watched):
            widget.setCursor(QCursor(shape))
        self.setToolTip(tr("card.jump_tip") if can_jump else "")

    def _press(self, event):
        left = event.button() == Qt.MouseButton.LeftButton
        self._press_at = event.globalPosition().toPoint() if left else None

    def _release(self, event, source=None):
        """Arm the delayed jump if press and release make a plain click."""
        start, self._press_at = self._press_at, None
        if start is None or event.button() != Qt.MouseButton.LeftButton or not message_link(self.message or {}):
            return
        moved = (event.globalPosition().toPoint() - start).manhattanLength()
        selecting = isinstance(source, QLabel) and source.hasSelectedText()
        if moved < QApplication.startDragDistance() and not selecting:
            self._click_timer.start(QApplication.doubleClickInterval())

    def action_text(self) -> str:
        raise NotImplementedError

    def eventFilter(self, obj, event):
        et = event.type()
        if et == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self._double_click()
            return True
        if et == QEvent.Type.MouseButtonPress:
            self._press(event)
        elif et == QEvent.Type.MouseButtonRelease:
            if obj in self.link_labels and event.button() == Qt.MouseButton.LeftButton \
                    and open_message_link(self.message or {}):
                self._press_at = None
                return True
            self._release(event, obj)
        return super().eventFilter(obj, event)

    def _double_click(self):
        self._click_timer.stop()
        self._press_at = None
        copy_contract_or_text(self.action_text(), self)

    def mousePressEvent(self, event):
        # Clicks on unwatched children bubble up here: those with their own action do not jump.
        child = self.childAt(event.position().toPoint())
        if child is None or (not isinstance(child, (QPushButton, ImageThumb))
                             and child is not getattr(self, "links", None)):
            self._press(event)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._release(event)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._double_click()
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        message_menu(self, self.message or {}, self.action_text()).exec(event.globalPos())


class DiscordMessageCard(MessageActions, GlassFrame):
    """Raw message card (member watches & channel groups): avatar, names, ET time, colour per member."""
    floats = True
    AVATAR_SIZE = 30
    GUILD_ICON_SIZE = 16
    # Set by the main window: NameCache, url -> QPixmap|None, guild_id -> QPixmap.
    name_cache = None
    avatar_provider = None
    guild_icon_provider = None

    def set_guild_icon(self, pixmap):
        if self.guild_icon_label is not None and pixmap is not None and not pixmap.isNull():
            self.guild_icon_label.setPixmap(pixmap)

    def __init__(self, message: dict, parent=None, theme="dark"):
        super().__init__(parent, theme=theme, radius=GLASS_RADIUS)
        self.message = dict(message)
        self.source = self.message.get("_source", "CUSTOM")
        self.accent = self.message.get("_accent") or "#38BDF8"
        self.guild_id = str(self.message.get("guild_id") or "")
        self.channel_id = str(self.message.get("channel_id", ""))
        self.author_name = author_display(self.message)
        self.avatar_url = avatar_url(self.message.get("author") or {})
        self.theme = theme
        outer = self._outer = QHBoxLayout(self)
        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(self.AVATAR_SIZE, self.AVATAR_SIZE)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.avatar_label, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._layout = QVBoxLayout()
        outer.addLayout(self._layout, 1)
        self.rule = self.message.get("_rule", "")          # "strong" | "noise" | ""
        self.is_signal = bool(self.message.get("_signal"))
        self.highlight = self.rule == "strong"            # accent border + inner glow
        self._build()
        self.link_labels = (self.where_label, self.time_label)   # channel / time -> open in Discord
        self.watch_children((self.avatar_label, self.author_label, self.where_label, self.time_label, self.body_label))
        self.refresh_ui()

    def body_text(self) -> str:
        return self.body_label.text()

    action_text = body_text

    def search_text(self) -> str:
        """Lower-case text the top filter searches (body, author, server · channel)."""
        return f"{self.body_label.text()}\n{self.author_name}\n{self.where_label.full_text()}".lower()


    def set_avatar(self, pixmap):
        if pixmap is not None and not pixmap.isNull():
            self.avatar_label.setPixmap(pixmap)
            self.avatar_label.setText("")
            self.avatar_label.setStyleSheet("background: transparent;")

    def _placeholder_avatar(self):
        initial = (self.author_name[:1] or "?").upper()
        self.avatar_label.setText(initial)
        self.avatar_label.setStyleSheet(
            f"background: {self.accent}; color: #FFFFFF; border-radius: {self.AVATAR_SIZE // 2}px;"
            f" font-size: {sp(12)}px; font-weight: 800;")

    def _build(self):
        """Create the card's widgets exactly once. Later updates only change text, so a
        card never passes through an empty state (which painted as a lone, centred avatar)."""
        # One compact header line:
        # name (bold, member colour) | server icon + server · #channel (stretch, elided) | ET time (fixed)
        header = QHBoxLayout()
        header.setSpacing(6)
        self._layout.addLayout(header)        # parent the header first: children are owned at once
        self.author_label = ElidedLabel(self.author_name, min_chars=8)
        self.author_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.author_label.setToolTip(self.author_name)
        header.addWidget(self.author_label, 0)
        self.group_badge = None
        if self.source != "MEMBER":
            self.group_badge = QLabel()
            header.addWidget(self.group_badge, 0)
        self.guild_icon_label = None
        if self.guild_id:
            self.guild_icon_label = QLabel()
            self.guild_icon_label.setFixedSize(self.GUILD_ICON_SIZE, self.GUILD_ICON_SIZE)
            self.guild_icon_label.setStyleSheet("background: transparent; border: none;")
            header.addWidget(self.guild_icon_label, 0)
        self.where_label = ElidedLabel("", min_chars=6)
        header.addWidget(self.where_label, 1)
        self.time_label = QLabel()
        self.time_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.time_label, 0)

        self.body_label = QLabel()
        self.body_label.setTextFormat(Qt.TextFormat.PlainText)
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        shrinkable(self.body_label)   # long URLs must not force a minimum panel width; wraps instead
        self._layout.addWidget(self.body_label)

        self.thumbs = None
        images = image_items(self.message)
        if images:
            self.thumbs = ThumbStrip(images, self.theme, max_width=250)
            self._layout.addWidget(self.thumbs)
        self.link_buttons = []
        for url, filename in other_attachments(self.message):   # non-image files keep a file-name link
            if url:
                link = QPushButton(f"📎 {filename}")
                link.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
                link.clicked.connect(lambda _, target=url: QDesktopServices.openUrl(QUrl(target)))
                self._layout.addWidget(link)
                self.link_buttons.append(link)

    def _body_text(self):
        text_parts = []
        content = str(self.message.get("content") or "").strip()
        if content:
            text_parts.append(content)
        for embed in self.message.get("embeds") or []:
            if not isinstance(embed, dict):
                continue
            title = str(embed.get("title") or "").strip()
            description = str(embed.get("description") or "").strip()
            field_text = []
            for field in embed.get("fields") or []:
                if isinstance(field, dict):
                    name = str(field.get("name") or "").strip()
                    value = str(field.get("value") or "").strip()
                    if name or value:
                        field_text.append(f"{name}: {value}" if name else value)
            embed_text = "\n".join(part for part in [title, description, *field_text] if part)
            if embed_text and embed_text not in text_parts:
                text_parts.append(embed_text)
        if not text_parts:
            text_parts.append(tr("card.no_text") if not self.message.get("attachments") else tr("card.attachment"))
        return "\n\n".join(text_parts)

    def refresh_names(self):
        """Server / channel names and icons (cheap: text only)."""
        names = DiscordMessageCard.name_cache
        if names is not None:
            where = (names.guild_label(self.guild_id) + " · " if self.guild_id else "") + names.channel_label(self.channel_id)
        else:
            where = (tr("card.server", id=self.guild_id) + " · " if self.guild_id else "") + f"#{self.channel_id}"
        if self.where_label.full_text() != where:
            self.where_label.setText(where)
        self.where_label.setToolTip(f"{where}\nServer ID: {self.guild_id or '-'}\nChannel ID: {self.channel_id}\n{tr('card.link_tip')}")
        body = clean_links(resolve_mentions(self._body_text(), names, self.message))      # names may have arrived
        if self.body_label.text() != body:
            self.body_label.setText(body)
        if self.guild_icon_label is not None:
            provider = DiscordMessageCard.guild_icon_provider
            self.set_guild_icon(provider(self.guild_id) if provider else None)

    def refresh_ui(self):
        """Update texts (names, language, avatar). No widget is created or destroyed;
        a theme switch only recolours (apply_colors)."""
        provider = DiscordMessageCard.avatar_provider
        pixmap = provider(self.avatar_url) if provider else None
        if pixmap is not None and not pixmap.isNull():
            self.set_avatar(pixmap)
        else:
            self._placeholder_avatar()
        if self.group_badge is not None:
            self.group_badge.setText(tr("card.group"))
        self.refresh_names()
        self.update_jump_hint()
        ts = format_card_timestamps(self.message.get("timestamp"))
        self.time_label.setText(ts["et_compact"])
        self.time_label.setToolTip(tr("card.et_tip", time=ts['et_full'], zone=ts['et_zone']) + "\n" + tr("card.link_tip"))
        for link in self.link_buttons:
            link.setToolTip(tr("card.open_attachment"))
        self.apply_colors()

    def apply_colors(self):
        """Theme colours and text scale of the existing labels: no widget is created or destroyed."""
        scale_layout(self._outer, (16, 8, 12, 8), 10)
        scale_layout(self._layout, (0, 0, 0, 0), 4)
        self.author_label.set_min_chars(8)
        self.where_label.set_min_chars(6)
        is_dark = self.theme == "dark"
        accent = self.accent
        p = pal(self.theme)
        name_color = QColor(accent).lighter(135).name() if is_dark else QColor(accent).darker(170).name()
        self.author_label.setStyleSheet(f"color: {name_color}; font-family: {UI_FONT_CSS}; font-size: {sp(12)}px; font-weight: 700; background: transparent; border: none;")
        if self.group_badge is not None:
            self.group_badge.setStyleSheet(f"color: {p['muted']}; font-size: {sp(9)}px; font-weight: 700; background: transparent; border: none;")
        self.where_label.setStyleSheet(f"color: {p['muted']}; font-family: {UI_FONT_CSS}; font-size: {sp(10)}px; background: transparent; border: none;")
        self.time_label.setStyleSheet(f"color: {p['muted']}; font-size: {sp(10)}px; font-family: {MONO_FONT_CSS}; background: transparent; border: none;")
        self.body_label.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: {sp(12)}px; background: transparent; border: none; padding-top: {sp(2)}px;")
        for link in self.link_buttons:
            link.setStyleSheet(f"text-align: left; color: {'#A5B4FC' if is_dark else '#4338CA'}; background: {glass_rgba(accent, 0.12)};"
                               f" border: 1px solid {glass_rgba(accent, 0.30)}; border-radius: {sp(10)}px; padding: {sp(3)}px {sp(10)}px; font-size: {sp(11)}px;")

    def set_theme(self, theme: str):
        self.theme = theme
        self.apply_colors()
        if self.thumbs is not None:
            self.thumbs.set_theme(theme)
        self.update()


def _label(text="", rich=False, wrap=False):
    lbl = QLabel(text)
    lbl.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    lbl.setWordWrap(wrap)
    if rich:
        lbl.setOpenExternalLinks(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    return shrinkable(lbl) if wrap else lbl


def _attachment_links(message: dict, color: str) -> str:
    """Images / charts / files as clickable links (opened in the browser)."""
    import html
    links = []
    for url, filename in other_attachments(message):   # images are shown as thumbnails instead
        links.append(f'<a href="{html.escape(url)}" style="color:{color}; text-decoration:none;">📎 {html.escape(filename)}</a>')
    for emb in message.get("embeds") or []:
        if emb.get("url") and not emb.get("image"):
            name = html.escape(emb.get("title") or tr("card.link"))
            links.append(f'<a href="{html.escape(emb["url"])}" style="color:{color}; text-decoration:none;">🔗 {name}</a>')
    return "&nbsp;&nbsp;".join(links)


# Signal highlight colours: (bar / badge colour, light-theme text, dark-theme text).
SIGNAL_STYLES = {
    "trim": {"badge": "TRIM", "color": "#F59E0B", "text_light": "#92400E", "text_dark": "#FCD34D"},
    "stop_out": {"badge": "STOP OUT", "color": "#F43F5E", "text_light": "#9F1239", "text_dark": "#FDA4AF"},
}


class ImageThumb(QLabel):
    """Image thumbnail: aspect kept, 8px rounded corners, max MAX_W × MAX_H; glass placeholder
    while downloading, file-name link on failure; click opens the large preview."""
    MAX_H = 170
    RADIUS = 8.0
    cache = None          # ImageCache, set by the main window
    registry = {}         # url -> WeakSet of thumbs waiting for / showing that image

    def __init__(self, url, label="", max_width=260, theme="dark", parent=None):
        super().__init__(parent)
        self.url, self.label, self.max_width, self.theme = url, label, max_width, theme
        self.state = "loading"
        self._full_path = None          # the full-size image is decoded only for the preview
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ImageThumb.registry.setdefault(url, weakref.WeakSet()).add(self)
        self.refresh()

    @classmethod
    def notify(cls, url, ok):
        """A download finished (queued from a worker thread): refresh the thumbs still alive.
        Cards may have been cleared / rebuilt meanwhile, so deleted widgets are skipped."""
        live = cls.registry.get(url)
        if not live:
            cls.registry.pop(url, None)
            return
        for thumb in list(live):
            if sip.isdeleted(thumb):
                live.discard(thumb)
                continue
            thumb.refresh(failed=not ok)
        if not live:
            cls.registry.pop(url, None)

    @property
    def label_text(self) -> str:
        return self.label or tr("img.default")

    @property
    def pixmap_full(self) -> QPixmap:
        return QPixmap(str(self._full_path)) if self._full_path else QPixmap()

    def _decode_thumbnail(self, path) -> QPixmap:
        """Decode straight at thumbnail size (much faster than decoding the full image and
        scaling it down); falls back to a full decode for formats the reader cannot scale."""
        thumb_file = Path(path).parent / "thumbs" / f"{Path(path).stem}_{self.max_width}x{self.MAX_H}.png"
        if thumb_file.is_file():                       # decoded before: a few KB, instant
            cached = QPixmap(str(thumb_file))
            if not cached.isNull():
                return cached
        pixmap = self._decode_scaled(path)
        if not pixmap.isNull():
            try:
                thumb_file.parent.mkdir(parents=True, exist_ok=True)
                pixmap.save(str(thumb_file), "PNG")
            except OSError:
                pass
        return pixmap

    def _decode_scaled(self, path) -> QPixmap:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            ratio = min(1.0, self.max_width / size.width(), self.MAX_H / size.height())
            target = QSize(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio)))
            reader.setScaledSize(target)
            image = reader.read()
            if not image.isNull():
                return QPixmap.fromImage(image)
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return pixmap
        return pixmap.scaled(self.max_width, self.MAX_H, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)

    def refresh(self, failed=False):
        self.setToolTip(f"{self.label_text}\n{tr('img.click')}")
        path = ImageThumb.cache.path(self.url) if ImageThumb.cache is not None else None
        scaled = self._decode_thumbnail(path) if path else QPixmap()
        if not scaled.isNull():
            self.state = "ready"
            self._full_path = path
            rounded = QPixmap(scaled.size())
            rounded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(rounded.rect()), self.RADIUS, self.RADIUS)
            painter.setClipPath(clip)
            painter.drawPixmap(0, 0, scaled)
            painter.end()
            self.setPixmap(rounded)
            self.setFixedSize(rounded.size())
            self.setStyleSheet("background: transparent; border: none;")
            return
        failed = failed or (path is not None) or (
            ImageThumb.cache is not None and ImageThumb.cache.state(self.url) == "failed")
        if failed or ImageThumb.cache is None:
            self.state = "failed"
            self.setPixmap(QPixmap())
            self.setText(f"🖼 {self.label_text}")
            self.setToolTip(f"{self.label_text}\n{tr('img.failed')}")
            self.setMinimumSize(0, 0)
            self.setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        else:
            self.state = "loading"
            self.setText(tr("img.loading"))
            self.setFixedSize(min(self.max_width, 200), 96)
        self.set_theme(self.theme)

    def set_theme(self, theme):
        self.theme = theme
        if self.state == "ready":
            return
        p = pal(theme)
        if self.state == "failed":
            color = QColor(accent_colors()[0]).lighter(130).name() if theme == "dark" else accent_colors()[0]
            self.setStyleSheet(f"color: {color}; font-family: {UI_FONT_CSS}; font-size: {sp(11)}px; background: transparent;")
        else:
            self.setStyleSheet(f"color: {p['subtle']}; background: {p['control']}; border: 1px solid {p['control_border']};"
                               f" border-radius: {int(self.RADIUS)}px; font-family: {UI_FONT_CSS}; font-size: {sp(10)}px;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.state == "ready":
                preview = ImagePreviewDialog(self.pixmap_full, self.url, self.label_text, self.theme, self.window())
                preview.show()
                self._preview = preview
            else:
                QDesktopServices.openUrl(QUrl(self.url))
            event.accept()
            return
        super().mousePressEvent(event)


class ThumbStrip(QWidget):
    """All images of one message: one large thumbnail, or a compact 2-column grid."""

    def __init__(self, items, theme="dark", max_width=260, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        single = len(items) == 1
        cell = max_width if single else max(90, (max_width - 6) // 2)
        self.thumbs = []
        for i, (url, label) in enumerate(items):
            thumb = ImageThumb(url, label, cell, theme)
            grid.addWidget(thumb, i // 2, i % 2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            self.thumbs.append(thumb)
        grid.setColumnStretch(2, 1)
        if not items:
            self.hide()       # hide only: showing a parentless widget creates a native window

    def set_theme(self, theme):
        for thumb in self.thumbs:
            if thumb.state != "ready":
                thumb.refresh(failed=thumb.state == "failed")   # re-label in the current language
            thumb.set_theme(theme)


class _ZoomView(QGraphicsView):
    """Wheel = zoom around the cursor, drag = pan."""

    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem(pixmap)
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("background: transparent;")
        self.zoom = 1.0

    def fit(self):
        self.resetTransform()
        self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11() > 1.0:     # never upscale small images on open
            self.resetTransform()
        self.zoom = self.transform().m11()

    def zoom_by(self, factor):
        new = max(0.05, min(12.0, self.zoom * factor))
        self.scale(new / self.zoom, new / self.zoom)
        self.zoom = new

    def wheelEvent(self, event):
        self.zoom_by(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)
        event.accept()


class ImagePreviewDialog(QDialog):
    """Large image preview: fits the screen, wheel zoom + drag, Esc / × closes,
    "在浏览器打开" and "复制图片"; follows dark/light."""
    RADIUS = GLASS_RADIUS

    def __init__(self, pixmap, url="", title="", theme="dark", parent=None):
        title = title or tr("img.default")
        super().__init__(parent)
        self.url, self.theme = url, theme
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(title)
        self._drag = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        bar = QHBoxLayout()
        self.title_label = ElidedLabel(title, min_chars=6)
        self.open_btn = QPushButton(tr("preview.open"))
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.url)))
        self.copy_btn = QPushButton(tr("preview.copy"))
        self.copy_btn.clicked.connect(self.copy_image)
        self.close_button = GlassIconButton("close", "×", tr("preview.close"), theme=theme, size=24)
        self.close_button.clicked.connect(self.close)
        bar.addWidget(self.title_label, 1)
        bar.addWidget(self.open_btn)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.close_button)
        layout.addLayout(bar)
        self.view = _ZoomView(pixmap)
        layout.addWidget(self.view, 1)
        self.pixmap = pixmap
        screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        w = min(int(geo.width() * 0.85), max(360, pixmap.width() + 24))
        h = min(int(geo.height() * 0.85), max(260, pixmap.height() + 70))
        self.resize(w, h)
        self.move(geo.center().x() - w // 2, geo.center().y() - h // 2)
        self.set_theme(theme)
        theme_bus().changed.connect(self.set_theme)
        language_bus().changed.connect(self.retranslate)
        self._copied = False

    def retranslate(self, *_):
        self.open_btn.setText(tr("preview.open"))
        self.copy_btn.setText(tr("preview.copied") if self._copied else tr("preview.copy"))
        self.close_button.setToolTip(tr("preview.close"))

    def copy_image(self):
        QApplication.clipboard().setPixmap(self.pixmap)
        self._copied = True
        self.copy_btn.setText(tr("preview.copied"))

    def set_theme(self, theme):
        self.theme = theme
        p = pal(theme)
        self.title_label.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 600; background: transparent;")
        for btn in (self.open_btn, self.copy_btn):
            btn.setStyleSheet(capsule_button_qss(theme) + " QPushButton { padding: 3px 12px; font-size: 11px; border-radius: 12px; }")
        self.close_button.set_theme(theme)
        if win_glass.is_blurred(self):
            win_glass.apply(self)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        win_glass.apply(self)
        QTimer.singleShot(0, self.view.fit)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                    self.RADIUS, self.theme, blurred=win_glass.is_blurred(self),
                    widget=self)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 44:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag = None
        super().mouseReleaseEvent(event)


class FavoriteMessageRow(MessageActions, QFrame):
    """One message inside a favourite channel card: [badge] author · ET time, text, links.
    Trim rows get an amber bar + soft amber glass, stop-out rows a rose bar + soft red glass."""

    def __init__(self, message: dict, theme="dark", parent=None):
        super().__init__(parent)
        self.message = message
        self.kind = message.get("kind") or ""
        self.setObjectName("FavRow")
        layout = self._outer = QVBoxLayout(self)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.badge = _label(SIGNAL_STYLES.get(self.kind, {}).get("badge", ""))
        self.meta = ElidedLabel(min_chars=8)
        head.addWidget(self.badge, 0)
        head.addWidget(self.meta, 1)
        layout.addLayout(head)                 # first: showing a parentless label opens a native window
        self.badge.setVisible(self.kind in SIGNAL_STYLES)
        self.body = _label(readable_text(message), wrap=True)
        self.thumbs = ThumbStrip(image_items(message), theme, max_width=240)
        self.links = _label(rich=True, wrap=True)
        layout.addWidget(self.body)
        layout.addWidget(self.thumbs)
        layout.addWidget(self.links)
        self.link_labels = (self.meta,)                      # author · time -> open in Discord
        self.watch_children((self.badge, self.meta, self.body))
        self.meta.setToolTip(tr("card.link_tip"))
        self._language = language()
        self.set_theme(theme)

    def shows(self, message: dict, theme) -> bool:
        """This row already shows exactly this message, so it can stay instead of being rebuilt."""
        return self.theme == theme and self._language == language() and self.message == message

    def refresh_text(self):
        """Names of mentioned users / roles may have arrived since the row was built."""
        text = readable_text(self.message)
        if text != self.body.text():
            self.body.setText(text)

    def action_text(self) -> str:
        return self.body.text()

    def set_theme(self, theme):
        self.theme = theme
        scale_layout(self._outer, (10, 5, 8, 5), 2)
        self.meta.set_min_chars(8)
        p = pal(theme)
        m = self.message
        dark = theme == "dark"
        ts = format_card_timestamps(m.get("timestamp"))
        self.meta.setText(" · ".join(x for x in (m.get("author_name"), ts["et_full"]) if x))
        self.meta.setStyleSheet(f"color: {p['subtle']}; font-family: {UI_FONT_CSS}; font-size: {sp(10)}px; background: transparent;")
        style = SIGNAL_STYLES.get(self.kind)
        text_color = (style["text_dark"] if dark else style["text_light"]) if style else p["text"]
        if style:
            self.badge.setStyleSheet(f"color: #FFFFFF; background: {style['color']}; border-radius: {sp(6)}px; padding: 0px {sp(6)}px;"
                                     f" font-family: {UI_FONT_CSS}; font-size: {sp(9)}px; font-weight: 800;")
        self.body.setVisible(bool(m.get("content")))
        weight = 600 if style else 400
        self.body.setStyleSheet(f"color: {text_color}; font-family: {UI_FONT_CSS}; font-size: {sp(12)}px; font-weight: {weight}; background: transparent;")
        accent = accent_colors()[0] if dark else QColor(accent_colors()[0]).darker(115).name()
        links = _attachment_links(m, QColor(accent).lighter(130).name() if dark else accent)
        self.links.setText(links)
        self.links.setVisible(bool(links))
        self.links.setStyleSheet(f"font-family: {UI_FONT_CSS}; font-size: {sp(11)}px; background: transparent;")
        self.thumbs.set_theme(theme)
        self.setStyleSheet("QFrame#FavRow { background: transparent; border: none; }")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = glass_layers(self.theme)
        style = SIGNAL_STYLES.get(self.kind)
        if style:                      # coloured glass + clear 1px border
            fill = QColor(style["color"])
            fill.setAlphaF(g["tint_fill"])
            rim = QColor(style["color"])
            rim.setAlphaF(g["tint_border"])
            painter.setPen(QPen(rim, 1.0))
        else:
            fill = QColor(g["row"])
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, INNER_RADIUS, INNER_RADIUS)
        if style:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(style["color"]))
            painter.drawRoundedRect(QRectF(rect.left() + 3, rect.top() + 6, 3.0, max(6.0, rect.height() - 12)), 1.5, 1.5)
        painter.end()


class PinnedEntryBar(MessageActions, QFrame):
    """Highlighted current entry: accent rim + soft glow, `📌 当前开单`, full text and ET time, ×.
    A later stop-out adds a corner tag `已触发 Stop Out` (the entry itself stays pinned)."""

    def __init__(self, theme="dark", on_unpin=None, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.message = None
        layout = self._outer = QVBoxLayout(self)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.tag = _label(tr("pin.tag"))
        self.meta = ElidedLabel(min_chars=8)
        self.status_tag = _label(tr("pin.stop_out"))
        self.status_tag.hide()
        self.close_button = GlassIconButton("close", "×", tr("pin.unpin"), theme=theme, size=18)
        if on_unpin:
            self.close_button.clicked.connect(on_unpin)
        head.addWidget(self.tag, 0)
        head.addWidget(self.meta, 1)
        head.addWidget(self.status_tag, 0)
        head.addWidget(self.close_button, 0)
        layout.addLayout(head)
        self.body = _label(wrap=True)
        self.thumb_box = QVBoxLayout()
        self.thumb_box.setContentsMargins(0, 0, 0, 0)
        self.thumbs = None
        self.links = _label(rich=True, wrap=True)
        layout.addWidget(self.body)
        layout.addLayout(self.thumb_box)
        layout.addWidget(self.links)
        self.link_labels = (self.meta,)
        self.watch_children((self.tag, self.meta, self.status_tag, self.body))
        self.meta.setToolTip(tr("card.link_tip"))
        self.hide()

    def action_text(self) -> str:
        return self.body.text()

    @property
    def stopped_out(self) -> bool:
        return bool(self.message) and self.message.get("status") == "stop_out"

    def set_message(self, message):
        changed = (message or {}).get("id") != (self.message or {}).get("id")
        self.message = message
        if changed:
            if self.thumbs is not None:
                self.thumbs.hide()
                self.thumbs.setParent(None)
                self.thumbs.deleteLater()
                self.thumbs = None
            items = image_items(message or {})
            if items:
                self.thumbs = ThumbStrip(items, self.theme, max_width=240)
                self.thumb_box.addWidget(self.thumbs)
        self.setVisible(bool(message))
        self.set_theme(self.theme)

    def set_theme(self, theme):
        self.theme = theme
        scale_layout(self._outer, (10, 6, 6, 8), 3)
        self.meta.set_min_chars(8)
        self.update_jump_hint()
        self.close_button.set_theme(theme)
        self.tag.setText(tr("pin.tag"))
        self.status_tag.setText(tr("pin.stop_out"))
        self.close_button.setToolTip(tr("pin.unpin"))
        p = pal(theme)
        a = accent_colors()[0]
        self.tag.setStyleSheet(f"color: #FFFFFF; background: {a}; border-radius: {sp(8)}px; padding: {sp(1)}px {sp(7)}px;"
                               f" font-family: {UI_FONT_CSS}; font-size: {sp(10)}px; font-weight: 700;")
        self.status_tag.setVisible(self.stopped_out)
        red_text = "#FDA4AF" if theme == "dark" else "#9F1239"
        self.status_tag.setStyleSheet(f"color: {red_text}; background: {glass_rgba('#F43F5E', 0.18)};"
                                      f" border: 1px solid {glass_rgba('#F43F5E', 0.45)}; border-radius: {sp(7)}px;"
                                      f" padding: 0px {sp(6)}px; font-family: {UI_FONT_CSS}; font-size: {sp(9)}px; font-weight: 700;")
        m = self.message or {}
        ts = format_card_timestamps(m.get("timestamp")) if m else {"et_full": ""}
        self.meta.setText(" · ".join(x for x in (m.get("author_name"), ts["et_full"]) if x))
        self.meta.setStyleSheet(f"color: {p['muted']}; font-family: {UI_FONT_CSS}; font-size: {sp(10)}px; background: transparent;")
        self.body.setText(readable_text(m))
        body_color = p["muted"] if self.stopped_out else p["text"]
        self.body.setStyleSheet(f"color: {body_color}; font-family: {UI_FONT_CSS}; font-size: {sp(13)}px; font-weight: 600; background: transparent;")
        links = _attachment_links(m, QColor(a).lighter(130).name() if theme == "dark" else a)
        self.links.setText(links)
        self.links.setVisible(bool(links))
        if self.thumbs is not None:
            self.thumbs.set_theme(theme)
        self.update()

    def paintEvent(self, event):
        """Coloured accent glass with a crisp 1px edge (fainter once stopped out)."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = glass_layers(self.theme)
        a = QColor(accent_colors()[0])
        fill = QColor(a)
        fill.setAlphaF(g["tint_fill"] / (2 if self.stopped_out else 1))
        rim = QColor(a)
        rim.setAlphaF(0.35 if self.stopped_out else 0.70)
        painter.setBrush(fill)
        painter.setPen(QPen(rim, 1.0))
        painter.drawRoundedRect(rect, INNER_RADIUS, INNER_RADIUS)
        painter.end()


class ViewModeSwitch(QFrame):
    """Compact capsule segmented control: 折叠 | 3条 | 全部 (labels are i18n keys)."""
    LABELS = {"collapsed": "fav.card.collapsed", "three": "fav.card.three", "all": "fav.card.all"}

    def __init__(self, mode="three", theme="dark", on_change=None, parent=None, labels=None):
        super().__init__(parent)
        self.setObjectName("ViewModeSwitch")
        self.labels = dict(labels or self.LABELS)
        self.mode = mode
        self.theme = theme
        self.on_change = on_change
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(0)
        self.buttons = {}
        self.total = 0
        for key, text_key in self.labels.items():
            btn = QPushButton(tr(text_key))
            btn.setCheckable(True)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _=False, k=key: self.select(k))
            row.addWidget(btn)
            self.buttons[key] = btn
        self.set_theme(theme)

    def select(self, mode, notify=True):
        self.mode = mode
        for key, btn in self.buttons.items():
            btn.setChecked(key == mode)
        if notify and self.on_change:
            self.on_change(mode)

    def set_count(self, total):
        self.total = total
        base = tr(self.labels["all"])
        self.buttons["all"].setText(f"{base} {total}" if total else base)

    def set_theme(self, theme):
        self.theme = theme
        for key, btn in self.buttons.items():
            btn.setText(tr(self.labels[key]))
        self.set_count(self.total)
        p = pal(theme)
        a = accent_colors()[0]
        self.setStyleSheet(
            f"QFrame#ViewModeSwitch {{ background: {p['control']}; border: 1px solid {p['control_border']}; border-radius: {sp(10)}px; }}"
            f" QPushButton {{ color: {p['muted']}; background: transparent; border: none; border-radius: {sp(8)}px;"
            f" padding: {sp(1)}px {sp(7)}px; font-family: {UI_FONT_CSS}; font-size: {sp(10)}px; min-height: {sp(15)}px; }}"
            f" QPushButton:hover {{ color: {p['text']}; }}"
            f" QPushButton:checked {{ color: #FFFFFF; background: {a}; font-weight: 700; }}")
        self.select(self.mode, notify=False)


class FavoriteChannelCard(GlassFrame):
    """⭐ favourite channel: server icon + #name, 折叠/3条/全部, ×; pinned entry; feed."""
    floats = True
    EXPANDED_MAX_HEIGHT = 260

    def __init__(self, channel_id, theme="dark", parent=None, on_remove=None, on_unpin=None,
                 mode="three", on_mode=None):
        super().__init__(parent, theme=theme, accent=accent_colors()[0], radius=GLASS_RADIUS, bar=False)
        self.channel_id = channel_id
        self.mode = mode
        self.on_mode = on_mode
        self.messages = []
        layout = self._outer = QVBoxLayout(self)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(16, 16)
        self.title = ElidedLabel(min_chars=8)
        self.mode_switch = ViewModeSwitch(mode, theme, on_change=self.set_mode)
        self.remove_button = GlassIconButton("close", "×", tr("fav.remove"), theme=theme, size=20)
        if on_remove:
            self.remove_button.clicked.connect(lambda: on_remove(self.channel_id))
        head.addWidget(self.icon_label, 0)
        head.addWidget(self.title, 1)
        head.addWidget(self.mode_switch, 0)
        head.addWidget(self.remove_button, 0)
        layout.addLayout(head)
        self.pin_bar = PinnedEntryBar(theme, on_unpin=(lambda: on_unpin(self.channel_id)) if on_unpin else None)
        layout.addWidget(self.pin_bar)
        self.recent_box = QWidget()
        self.recent_box.setStyleSheet("background: transparent;")
        self.recent_layout = QVBoxLayout(self.recent_box)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(4)
        layout.addWidget(self.recent_box)
        self.all_scroll = QScrollArea()
        self.all_scroll.setWidgetResizable(True)
        self.all_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.all_box = QWidget()
        self.all_box.setStyleSheet("background: transparent;")
        self.all_layout = QVBoxLayout(self.all_box)
        self.all_layout.setContentsMargins(0, 0, 4, 0)
        self.all_layout.setSpacing(4)
        self.all_scroll.setWidget(self.all_box)
        self.all_scroll.hide()
        layout.addWidget(self.all_scroll)
        self.empty_label = _label(tr("fav.no_messages"), wrap=True)
        layout.addWidget(self.empty_label)
        self.set_theme(theme)

    @staticmethod
    def _fill(layout, messages, theme):
        """Show `messages`; rows already showing one of them stay, so a new message costs one
        new row instead of rebuilding the whole card."""
        wanted = {m.get("id"): m for m in messages}
        kept = {}
        for i in reversed(range(layout.count())):
            row = layout.itemAt(i).widget()
            if isinstance(row, FavoriteMessageRow):
                key = row.message.get("id")
                if key and key in wanted and key not in kept and row.shows(wanted[key], theme):
                    kept[key] = row
                    continue
            layout.takeAt(i)
            if row is not None:
                row.hide()             # deleteLater alone leaves it painted until the next event loop
                row.setParent(None)
                row.deleteLater()
        for index, m in enumerate(messages):
            row = kept.pop(m.get("id"), None)
            if row is None:
                row = FavoriteMessageRow(m, theme)
                layout.insertWidget(index, row)
                row.show()             # counted in the height now, not at the next event loop
                continue
            row.refresh_text()
            if layout.itemAt(index).widget() is not row:
                layout.removeWidget(row)
                layout.insertWidget(index, row)

    def set_data(self, title, guild_icon, pin, messages, mode=None):
        self.title.setText(title)
        self.title.setToolTip(title)
        if guild_icon is not None and not guild_icon.isNull():
            self.icon_label.setPixmap(guild_icon)
        if mode:
            self.mode = mode
            self.mode_switch.select(mode, notify=False)
        self.pin_bar.set_message(pin)
        self.messages = list(messages)
        self._render_rows()

    def set_guild_icon(self, pixmap):
        if pixmap is not None and not pixmap.isNull():
            self.icon_label.setPixmap(pixmap)

    def set_mode(self, mode):
        """折叠: title (+ pinned entry) only; 3条: pinned + latest 3; 全部: scrollable history."""
        if mode == self.mode:
            return
        self.mode = mode
        self.mode_switch.select(mode, notify=False)
        self._render_rows()
        if self.on_mode:
            self.on_mode(self.channel_id, mode)

    def _render_rows(self):
        from favorites import COLLAPSED_COUNT
        total = len(self.messages)
        self.mode_switch.set_count(total)
        show_recent = self.mode == "three"
        show_all = self.mode == "all"
        self._fill(self.recent_layout, self.messages[:COLLAPSED_COUNT] if show_recent else [], self.theme)
        self._fill(self.all_layout, self.messages if show_all else [], self.theme)
        self.recent_box.setVisible(show_recent and total > 0)
        self.all_scroll.setVisible(show_all and total > 0)
        if show_all and total:
            self.all_layout.addStretch()
            self.all_box.adjustSize()
            self.all_scroll.setFixedHeight(min(self.EXPANDED_MAX_HEIGHT, self.all_box.sizeHint().height() + 4))
        self.empty_label.setVisible(self.mode != "collapsed" and total == 0 and not self.pin_bar.message)

    def set_theme(self, theme):
        self.theme = theme
        self.accent = accent_colors()[0]
        scale_layout(self._outer, (10, 8, 8, 8), 6)
        self.title.set_min_chars(8)
        p = pal(theme)
        self.remove_button.set_theme(theme)
        self.remove_button.setToolTip(tr("fav.remove"))
        self.empty_label.setText(tr("fav.no_messages"))
        self.mode_switch.set_theme(theme)
        self.title.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: {sp(12)}px; font-weight: 700; background: transparent;")
        self.empty_label.setStyleSheet(f"color: {p['subtle']}; font-size: {sp(11)}px; background: transparent;")
        style_scroll_area(self.all_scroll, theme)
        self.pin_bar.set_theme(theme)
        for layout in (self.recent_layout, self.all_layout):
            for i in range(layout.count()):
                w = layout.itemAt(i).widget()
                if isinstance(w, FavoriteMessageRow):
                    w.set_theme(theme)
        self.update()


class FavoritesSection(QFrame):
    """「⭐ Favorite」: header with the global 折叠 / 3个 / 全部 switch and +, then one glass
    card per favourite channel. Vertically it is exactly as tall as its content (never
    stretched); the cards sit directly under the header, top-aligned."""
    SECTION_LABELS = {"collapsed": "fav.section.collapsed", "three": "fav.section.three", "all": "fav.section.all"}
    SHOWN_IN_THREE = 3

    def __init__(self, theme="dark", parent=None, on_add=None, mode="all", on_mode=None):
        super().__init__(parent)
        self.theme = theme
        self.cards = {}
        self.order = []
        self.mode = mode if mode in self.SECTION_LABELS else "all"
        self.on_mode = on_mode
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.head_pill = GlassPill(theme=theme)
        head_box = QVBoxLayout(self.head_pill)
        head_box.setContentsMargins(0, 0, 0, 0)
        head_box.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.title = _label(tr("fav.title"))
        self.mode_switch = ViewModeSwitch(self.mode, theme, on_change=self.set_mode, labels=self.SECTION_LABELS)
        self.add_button = GlassIconButton("plus", "+", tr("fav.add_tip"), theme=theme, size=22)
        if on_add:
            self.add_button.clicked.connect(on_add)
        head.addWidget(self.title, 0)
        head.addStretch(1)
        head.addWidget(self.mode_switch, 0)
        head.addWidget(self.add_button, 0)
        head_box.addLayout(head)
        self.empty_hint = _label(tr("fav.empty_hint"), wrap=True)
        head_box.addWidget(self.empty_hint)
        layout.addWidget(self.head_pill)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.box = QWidget()
        self.box.setStyleSheet("background: transparent;")
        self.cards_layout = QVBoxLayout(self.box)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(8)
        # A stretch, not AlignTop: an aligned layout is never taller than its size hint, which
        # cuts off wrapped text that needs more lines than the hint assumed.
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.box)
        layout.addWidget(self.scroll)
        self.max_height = 320
        self.set_theme(theme)

    def card(self, channel_id):
        return self.cards.get(channel_id)

    def visible_card_ids(self) -> list:
        if self.mode == "collapsed":
            return []
        return self.order[:self.SHOWN_IN_THREE] if self.mode == "three" else list(self.order)

    def set_mode(self, mode):
        """Global view: 折叠 = header only, 3个 = first 3 cards, 全部 = every card."""
        if mode not in self.SECTION_LABELS:
            return
        changed = mode != self.mode
        self.mode = mode
        self.mode_switch.select(mode, notify=False)
        self.apply_mode()
        if changed and self.on_mode:
            self.on_mode(mode)

    def apply_mode(self):
        shown = set(self.visible_card_ids())
        for cid, card in self.cards.items():
            card.setVisible(cid in shown)
        has_cards = bool(self.order)
        self.empty_hint.setVisible(not has_cards and self.mode != "collapsed")
        self.scroll.setVisible(has_cards and self.mode != "collapsed")
        self.mode_switch.set_count(len(self.order))
        self.fit_height()

    def sync_cards(self, channel_ids, on_remove, on_unpin, on_mode=None, modes=None):
        for cid in list(self.cards):
            if cid not in channel_ids:
                card = self.cards.pop(cid)
                self.cards_layout.removeWidget(card)
                card.hide()
                card.deleteLater()
        for index, cid in enumerate(channel_ids):
            card = self.cards.get(cid)
            if card is None:
                card = FavoriteChannelCard(cid, self.theme, on_remove=on_remove, on_unpin=on_unpin,
                                           mode=(modes or {}).get(cid, "three"), on_mode=on_mode)
                self.cards[cid] = card
            self.cards_layout.insertWidget(index, card)
        self.order = list(channel_ids)
        self.apply_mode()

    def content_height(self) -> int:
        """Height the visible cards need at the current width (word-wrap aware)."""
        width = self.scroll.viewport().width() if self.scroll.isVisible() else self.width()
        width = max(120, width or self.width() or 360)
        layout = self.cards_layout
        if layout.hasHeightForWidth():
            return layout.heightForWidth(width)
        return layout.sizeHint().height()

    def fit_height(self):
        """Exactly as tall as the visible cards, up to max_height (then it scrolls)."""
        if not self.scroll.isVisibleTo(self) and not self.scroll.isVisible():
            self.scroll.setFixedHeight(0)
        else:
            self.scroll.setFixedHeight(max(24, min(self.content_height() + 2, self.max_height)))
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            QTimer.singleShot(0, self.fit_height)   # wrapped text changes height with the width

    def set_max_height(self, value):
        self.max_height = max(120, int(value))
        self.fit_height()

    def set_theme(self, theme):
        self.theme = theme
        p = pal(theme)
        a = accent_colors()[0]
        self.title.setStyleSheet(f"color: {a if theme == 'dark' else QColor(a).darker(120).name()};"
                                 f" font-family: {UI_FONT_CSS}; font-size: {sp(12)}px; font-weight: 700; background: transparent;")
        self.empty_hint.setStyleSheet(f"color: {p['subtle']}; font-size: {sp(11)}px; background: transparent;")
        self.title.setText(tr("fav.title"))
        self.empty_hint.setText(tr("fav.empty_hint"))
        self.add_button.setToolTip(tr("fav.add_tip"))
        self.add_button.set_theme(theme)
        self.mode_switch.set_theme(theme)
        style_scroll_area(self.scroll, theme)
        for card in self.cards.values():
            card.set_theme(theme)

    def rescale(self):
        """The text scale changed: restyle, and size every list again."""
        self.set_theme(self.theme)          # rows are restyled in place, never rebuilt
        self.fit_height()
        QTimer.singleShot(0, self.fit_height)     # once the new wrapping is laid out


class AddFavoriteDialog(QDialog):
    """Lightweight glass prompt: Channel ID + optional label."""
    RADIUS = GLASS_RADIUS

    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(340)
        self.theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(10)
        self.title = QLabel()
        layout.addWidget(self.title)
        self.channel_input = QLineEdit()
        self.label_input = QLineEdit()
        self.error = QLabel("")
        layout.addWidget(self.channel_input)
        layout.addWidget(self.label_input)
        layout.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch()
        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton()
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.try_accept)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.ok_btn)
        layout.addLayout(row)
        self._invalid = False
        self.retranslate()
        self.set_theme(theme)
        theme_bus().changed.connect(self.set_theme)
        language_bus().changed.connect(self.retranslate)

    def retranslate(self, *_):
        self.title.setText(tr("add.title"))
        self.channel_input.setPlaceholderText(tr("add.channel_ph"))
        self.label_input.setPlaceholderText(tr("add.label_ph"))
        self.cancel_btn.setText(tr("add.cancel"))
        self.ok_btn.setText(tr("add.ok"))
        self.error.setText(tr("add.invalid") if self._invalid else "")

    def set_theme(self, theme):
        self.theme = theme
        self.setStyleSheet(dialog_qss(theme))
        self.title.setStyleSheet(f"font-family: {UI_FONT_CSS}; font-size: 14px; font-weight: 600;")
        self.error.setStyleSheet("color: #F43F5E; font-size: 11px;")
        self.ok_btn.setStyleSheet(capsule_button_qss(theme, primary=True))
        self.cancel_btn.setStyleSheet(capsule_button_qss(theme))
        if win_glass.is_blurred(self):
            win_glass.apply(self)
        self.update()

    def values(self):
        return self.channel_input.text().strip(), self.label_input.text().strip()

    def try_accept(self):
        from favorites import valid_channel_id
        if not valid_channel_id(self.values()[0]):
            self._invalid = True
            self.error.setText(tr("add.invalid"))
            return
        self.accept()

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            g = parent.frameGeometry()
            self.move(g.center().x() - self.width() // 2, g.top() + 80)
        win_glass.apply(self)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(painter, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                    self.RADIUS, self.theme, blurred=win_glass.is_blurred(self),
                    widget=self)
        painter.end()


TOAST_SIDE_GAP = 10
TOAST_MIN_WIDTH = 220


def toast_column(main: QRect, avail: QRect, width: int, gap: int = TOAST_SIDE_GAP):
    """(x, width) of the pop-up column beside the main panel: left of it when it fits, else right,
    else squeezed into the larger free side (never narrower than TOAST_MIN_WIDTH)."""
    if main.left() - gap - width >= avail.left():
        return main.left() - gap - width, width
    if main.right() + 1 + gap + width <= avail.right() + 1:
        return main.right() + 1 + gap, width
    left_room = main.left() - gap - avail.left()
    right_room = avail.right() + 1 - (main.right() + 1 + gap)
    if left_room >= right_room:
        w = max(TOAST_MIN_WIDTH, min(width, left_room))
        return max(avail.left(), main.left() - gap - w), w
    w = max(TOAST_MIN_WIDTH, min(width, right_room))
    return min(main.right() + 1 + gap, avail.right() + 1 - w), w


class MessageToast(QWidget):
    """Separate new-message pop-up: a see-through glass window (blurred wallpaper, theme
    tint) next to the panel / edge tab. Ordinary pop-ups hide after `duration_ms`
    (0 = until ×); a persistent one (Favorite channel: Current entry, TRIM, STOP OUT …)
    has a highlight border with an inner glow in the current theme accent, no timer, and leaves only by × or when
    a newer message of the same channel replaces it. The main window stacks all pop-ups
    (layout_toasts); clicking one expands the panel."""
    RADIUS = GLASS_RADIUS
    SIZE = (372, 76)
    closed = pyqtSignal()

    CLOSE_SECONDS = 30      # a closed-out (STOP OUT / ALL OUT) Favorite pop-up hides after this

    def __init__(self, parent_window, parsed: dict, time_str: str = "", persistent=False, duration_ms=0,
                 strong=False):
        super().__init__()
        self.parent_window = parent_window
        self.parsed = parsed
        self.persistent = bool(persistent)
        self.closed_out = False
        self._close_left = 0
        self.target_pos = None              # where the window's stack layout wants it
        self._slide = None
        self.theme = getattr(parent_window, "theme", "dark")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        p = pal(self.theme)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        accent_color = parsed.get("accent") or accent_colors()[0]   # highlight itself follows the theme accent
        # The card IS the window surface: blurred desktop shows through (no opaque layer,
        # no margin outside the blur).
        self.card = card = GlassFrame(self, theme=self.theme, accent=accent_color,
                                      radius=self.RADIUS, fills_window=True)
        card.highlight = self.persistent or bool(strong)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 10, 12, 10)
        layout.setSpacing(4)

        snippet = (parsed.get("content") or "").replace("\n", " ").strip()
        self._attachment_only = not snippet and bool(parsed.get("attachments"))
        if self._attachment_only:
            snippet = tr("card.attachment")
        if len(snippet) > 60:
            snippet = snippet[:60] + "…"
        ts = format_card_timestamps(parsed.get("timestamp") or time_str)

        row1 = QHBoxLayout()
        self.title_label = title = QLabel(parsed.get("channel_name") or f"#{parsed.get('channel_id', '')}")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 600; background: transparent;")
        row1.addWidget(title)
        row1.addStretch()
        self.state_label = QLabel()             # "已平仓 · 30 秒后收起" after a close-out
        self.state_label.setStyleSheet("color: #FFFFFF; background: #64748B; border-radius: 6px;"
                                       " padding: 1px 6px; font-size: 10px; font-weight: 700;")
        self.state_label.hide()
        row1.addWidget(self.state_label)
        self.time_label = time_label = QLabel(ts["et_compact"])
        time_label.setStyleSheet(f"color: {p['muted']}; font-size: 10px; font-family: {MONO_FONT_CSS}; background: transparent;")
        row1.addWidget(time_label)
        self.close_button = GlassIconButton("close", "×", tr("toast.close"), theme=self.theme, size=20)
        self.close_button.clicked.connect(self.close)
        row1.addWidget(self.close_button)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.author_label = author = QLabel(parsed.get("author_name") or tr("card.unknown_author"))
        author.setTextFormat(Qt.TextFormat.PlainText)
        accent = QColor(parsed.get("accent") or accent_colors()[0])
        name_color = accent.lighter(135).name() if self.theme == "dark" else accent.darker(170).name()
        author.setStyleSheet(f"color: {name_color}; font-family: {UI_FONT_CSS}; font-size: 11px; font-weight: 600; background: transparent;")
        row2.addWidget(author)
        self.preview_label = preview = QLabel(snippet)
        preview.setTextFormat(Qt.TextFormat.PlainText)
        preview.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 11px; background: transparent;")
        row2.addWidget(preview, 1)
        layout.addLayout(row2)
        main_layout.addWidget(card)

        self.setFixedSize(*self.SIZE)
        theme_bus().changed.connect(self.apply_theme)
        language_bus().changed.connect(self.retranslate)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.close)
        if not self.persistent and duration_ms > 0:
            self.hide_timer.start(duration_ms)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._countdown)
        for label in (self.title_label, self.time_label):     # channel / time -> open in Discord
            label.setToolTip(tr("card.link_tip"))
        if parsed.get("closed"):
            self.mark_closed()

    def mark_closed(self, seconds=None):
        """The position is over (STOP OUT / ALL OUT): grey "Closed" badge instead of the accent
        highlight, then the pop-up hides itself after a short countdown."""
        self.closed_out = True
        self._close_left = int(self.CLOSE_SECONDS if seconds is None else seconds)
        self.card.highlight = False          # grey downgrade: no accent glow once closed
        self.card.set_accent(CLOSED_GREY)
        self.state_label.show()
        self._countdown(first=True)
        self._tick.start()
        self.hide_timer.start(self._close_left * 1000)

    def _countdown(self, first=False):
        if not first:
            self._close_left = max(0, self._close_left - 1)
        self.state_label.setText(tr("toast.closing", seconds=self._close_left))

    def _hit(self, label, pos) -> bool:
        return label.isVisible() and label.geometry().contains(label.parentWidget().mapFrom(self, pos))

    def contextMenuEvent(self, event):
        text = self.parsed.get("content") or ""
        message_menu(self, self.parsed, text).exec(event.globalPos())

    def retranslate(self, *_):
        """Only the pop-up's own labels change; the Discord message text stays as written."""
        self.close_button.setToolTip(tr("toast.close"))
        if self._attachment_only:
            self.preview_label.setText(tr("card.attachment"))
        if not self.parsed.get("author_name"):
            self.author_label.setText(tr("card.unknown_author"))

    def apply_theme(self, theme):
        """Follow the main window's dark/light switch while the pop-up is open."""
        self.theme = theme
        p = pal(theme)
        self.card.theme = theme
        self.close_button.set_theme(theme)
        self.title_label.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 12px; font-weight: 600; background: transparent;")
        self.time_label.setStyleSheet(f"color: {p['muted']}; font-size: 10px; font-family: {MONO_FONT_CSS}; background: transparent;")
        accent = QColor(self.parsed.get("accent") or accent_colors()[0])
        name_color = accent.lighter(135).name() if theme == "dark" else accent.darker(170).name()
        self.author_label.setStyleSheet(f"color: {name_color}; font-family: {UI_FONT_CSS}; font-size: 11px; font-weight: 600; background: transparent;")
        self.preview_label.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 11px; background: transparent;")
        if win_glass.is_blurred(self):
            win_glass.apply(self)
        self.card.update()

    def showEvent(self, event):
        super().showEvent(event)
        win_glass.apply(self)
        QTimer.singleShot(20, lambda: self.raise_() if self.isVisible() else None)

    def place(self, pos: QPoint, animate=True):
        """Move to `pos`; a visible pop-up slides there (120 ms) so a re-stack leaves no trail."""
        self.target_pos = QPoint(pos)
        if self._slide is not None:
            self._slide.stop()
        if not animate or not self.isVisible() or self.pos() == pos:
            self.move(pos)
            return
        from PyQt6.QtCore import QPropertyAnimation, QEasingCurve
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(120)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.setEndValue(pos)
        self._slide.start()

    def closeEvent(self, event):
        super().closeEvent(event)
        self.hide_timer.stop()
        self._tick.stop()
        self.closed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if (self._hit(self.title_label, pos) or self._hit(self.time_label, pos)) and open_message_link(self.parsed):
                return                                            # jumped to the message in Discord
            if getattr(self.parent_window, "_compact", False):
                self.parent_window.expand_panel()
            else:
                self.parent_window.show()
                self.parent_window.bring_to_front()
            self.close()


class DiscordChannelMonitorWindow(EdgeResizeMixin, QWidget):
    """
    Discord 多频道监听主窗口浮窗
    """
    KEEP_MESSAGES = 500
    MAX_CARDS = 300          # cards in the list; more only slow every layout pass
    FIRST_CARDS = 30         # at start: built at once, the older ones right after in short steps
    BACKLOG_STEP_MS = 12
    def __init__(self, defer_start=False, account_profile=None):
        super().__init__()
        # Tests replace the single-account paths; the running app always uses an account folder.
        self._custom_test_paths = account_profile is None and (
            CONFIG_PATH != _DEFAULT_CONFIG_PATH
            or HISTORY_DB_PATH != _DEFAULT_HISTORY_DB_PATH
            or NAMES_PATH != _DEFAULT_NAMES_PATH)
        if account_profile is not None:
            set_active_profile(account_profile)
        self.config = load_config()
        history_path, names_path, store_account_id = HISTORY_DB_PATH, NAMES_PATH, None
        if self._custom_test_paths:
            self.account_profile = profile_for_token(self.config.get("token", ""))
        else:
            self.account_profile = active_profile()
            if self.config["token"].strip() and not self.account_profile.is_token_bound:
                self.account_profile = set_active_profile(profile_for_token(self.config["token"]))
            self.account_profile.ensure_dirs()
            history_path = self.account_profile.history_db_path
            names_path = self.account_profile.names_path
            store_account_id = self.account_profile.account_id
        self._account_id = self.account_profile.account_id
        self._probed_ok_tokens = set()
        self._network_info = None
        self._probing = False           # a credential check is running on its worker thread
        self._needs_settings = False    # only Settings can help: no token
        set_language(self.config.get("language"))     # before any label is created
        self.theme = self.config.get("theme", "dark")
        # Unread live messages (WeChat-style badge on the edge tab); history never counts.
        self.unread_count = 0
        self._counted_ids = {}          # message ids already counted (a dict keeps their order)
        self.self_user = {}             # logged-in account from READY
        self._self_avatar_url = ""
        self._self_avatar = None
        self._connected = False
        self._compact = False
        self._pinned = not self.config.get("auto_hide", not self.config.get("fixed_expanded", True))
        self._dragging = False
        self._drag_start_pos = QPoint()
        self._resize_edges = Qt.Edge(0)       # manual-resize fallback state
        self._resize_start_geo = QRect()
        self._resize_start_pos = QPoint()
        self._settings_open = False
        self._changing_geometry = False
        self._closing = False
        self.dc_client = None
        self.seen_message_ids = set()
        self._favorite_toasts = {}      # channel_id -> persistent Favorite pop-up (top group, arrival order)
        self._toasted_ids = set()       # Favorite messages that already had their pop-up (id dedupe)
        self._fav_watermark = None      # newest stored id per Favorite channel when the link dropped
        self._toasts = []               # ordinary pop-ups, newest first (below every Favorite one)
        self.history = HistoryStore(history_path, account_id=store_account_id)
        self.names = NameCache(names_path, account_id=store_account_id)
        self.sound = SoundNotifier()       # new-message tone (live messages only)
        self.bark = BarkNotifier(lambda: self.config)   # alerts -> phone, background threads
        self._barked_ids = set()        # message ids already handed to Bark
        self._names_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="names")
        self._avatar_pixmaps = {}
        self._history_executor = ThreadPoolExecutor(max_workers=1)
        self._history_cancel = threading.Event()
        self._generation = 0
        self._sync_id = 0
        self._loading_history = False
        self._history_ok = False
        self._monitoring_halted = False
        self._auth_rejected = False
        self._history_guard = {"reason": ""}
        self._pending_messages = []
        self._card_backlog = []         # (message, member_hit) still without a card, newest first
        self._backlog_timer = QTimer(self, singleShot=True, interval=0)
        self._backlog_timer.timeout.connect(self._build_backlog)
        self._visible_days = recent_trading_days()

        self.bridge = Bridge()
        self.bridge.new_signal.connect(self.handle_incoming_signal)
        self.bridge.status_update.connect(self.update_status)
        self.bridge.connection_status.connect(self._connection_status)
        self.bridge.history_ready.connect(self._history_ready)
        self.bridge.probe_done.connect(self._probe_done)
        self.bridge.names_updated.connect(self._names_updated)
        self.bridge.avatar_ready.connect(self._avatar_ready)
        self.avatars = AvatarDownloader(on_ready=lambda url, data: self.bridge.avatar_ready.emit(url, data))
        # Images: downloaded on worker threads as soon as a message arrives (signed CDN links expire).
        self.images = ImageCache(on_ready=self._image_downloaded, cache_dir=IMAGE_CACHE_DIR)
        ImageThumb.cache = self.images
        # Bound method (not a lambda): queued cross-thread calls die with the window.
        self.bridge.image_ready.connect(self._image_ready)
        self.bridge.self_user_ready.connect(self._self_user_ready)
        DiscordMessageCard.name_cache = self.names
        DiscordMessageCard.avatar_provider = self._avatar_pixmap
        DiscordMessageCard.guild_icon_provider = self._guild_icon_pixmap
        self._guild_icons = {}
        set_accent(self.config.get("accent"))
        font_scale.set_scale(self.config.get("font_scale"))      # before any card is built
        set_icon_choice(self.config.get("app_icon"))
        self.favorites = FavoritesModel(normalize_favorites(self.config.get("favorite_channels"),
                                                            self.config.get("alert_channel_ids", "")),
                                        self.config.get("favorite_pins"), self.config.get("favorite_unpinned"),
                                        self.config.get("favorite_modes"))

        self.init_ui()

        # 贴边自动收起 / 悬停展开计时器
        self._expand_timer = QTimer(self)
        self._expand_timer.setSingleShot(True)
        self._expand_timer.setInterval(300)
        self._expand_timer.timeout.connect(self._expand_if_hovered)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(800)
        self._collapse_timer.timeout.connect(self._collapse_if_outside)

        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(80)
        self._hover_timer.timeout.connect(self.check_cursor_hover)
        self._hover_timer.start()

        # 美盘时段检查定时器
        self.market_check_timer = QTimer(self)
        self.market_check_timer.timeout.connect(self.check_market_status)
        self.market_check_timer.start(60000)


        # 启动贴边状态与监控服务：启动时先完整展示 4 秒让用户看到监控就绪，随后若鼠标未在面板内再自动收起
        if not self._pinned:
            QTimer.singleShot(4000, self._collapse_if_outside)
        if defer_start:
            # First screen first: history cards, Gateway and name lookups start right after
            # the window is shown (next event-loop turn), so the window pops up at once.
            QTimer.singleShot(0, self._deferred_start)
        else:
            self.start_monitoring()

    def _deferred_start(self):
        if not self._closing:
            self.start_monitoring()

    def init_ui(self):
        # Not a Tool window: it gets a taskbar button, can be minimized/restored,
        # and counts as a real top-level window (closing a dialog no longer quits the app).
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setWindowTitle("Discord Monitor")
        self.setWindowIcon(app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.setMinimumSize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        # Last position + size (when remembered and still on a connected screen), else centred.
        self._changing_geometry = True
        self.setGeometry(initial_window_geometry(
            self.config, [s.availableGeometry() for s in QGuiApplication.screens()],
            QGuiApplication.primaryScreen().availableGeometry()))
        self._changing_geometry = False
        self.setMouseTracking(True)
        # Save position + size 400 ms after a move / resize ends (system moves send no release).
        self._size_save_timer = QTimer(self)
        self._size_save_timer.setSingleShot(True)
        self._size_save_timer.setInterval(400)
        self._size_save_timer.timeout.connect(self.save_window_geometry)
        self.apply_opacity()

        main_layout = QVBoxLayout(self)
        # With native blur the window is the glass itself (no shadow margin); otherwise
        # a 10px margin leaves room for the painted drop shadow.
        self._panel_margin = 10
        main_layout.setContentsMargins(self._panel_margin, self._panel_margin, self._panel_margin, self._panel_margin)

        # 液态玻璃主面板
        self.card = GlassBackgroundCard(self, theme=self.theme)

        # 弥散柔和外框阴影
        self.card_shadow = QGraphicsDropShadowEffect(self)
        self.card_shadow.setBlurRadius(28)
        self.card_shadow.setColor(pal(self.theme)["shadow"])
        self.card_shadow.setOffset(0, 8)
        self.card.setGraphicsEffect(self.card_shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(16, 14, 16, 12)
        card_layout.setSpacing(8)   # compact, fixed gaps; extra height goes to the message stream only

        # 标题栏
        title_bar = QHBoxLayout()
        title_bar.setSpacing(8)

        self.header_icon = HeaderAvatar()
        self.title_lbl = ElidedLabel("Discord Monitor", min_chars=len("Discord Monitor"))
        self.status_dot = StatusDot(color="#64748B")
        self.status_text = QLabel(tr("status.starting"))
        self._status_key = "status.starting"   # short footer status, re-labelled on language change
        self._status_tip_raw = ""              # full status line as produced (Chinese)
        self._notice_raw = ""
        self.status_text.setStyleSheet("color: #64748B; font-size: 10px;")

        def icon_button(kind, text, tip, slot, checkable=False):
            btn = GlassIconButton(kind, text, tip, theme=self.theme, size=HEADER_BUTTON_SIZE)
            if checkable:
                btn.setCheckable(True)
            btn.clicked.connect(slot)
            return btn

        # 中 / EN / FR: opens a compact glass menu (中文 / English / Français)
        self.lang_btn = icon_button("text", SHORT_NAMES[language()], tr("tip.language"), self.show_language_menu)
        self.language_menu = None
        self.theme_btn = icon_button("sun" if self.theme == "dark" else "moon", "", tr("tip.theme"), self.toggle_theme)
        self.theme_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.theme_btn.customContextMenuRequested.connect(self.toggle_follow_system)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        if self.config.get("theme_follow_system"):
            self.theme = self.config["theme"] = self.system_theme()
        # 一键静音 / 开启声音: same glass button; muted = accent-tinted "checked" state.
        self.sound_btn = icon_button("sound_on", "", "", self.toggle_sound, checkable=True)
        self.update_sound_button()
        # A- / A+: text size of the message area only (the toolbar keeps its size).
        self.font_down_btn = icon_button("text", "A−", "", lambda: self.step_font_scale(-1))
        self.font_up_btn = icon_button("text", "A+", "", lambda: self.step_font_scale(+1))
        self.update_font_buttons()
        self.filter_btn = icon_button("filter", "", tr("tip.filter"), self.toggle_filter_popup)
        self.pin_btn = icon_button("pin", "", tr("tip.pin"), lambda: None, checkable=True)
        self.pin_btn.setChecked(self._pinned)
        self.pin_btn.toggled.connect(self.set_pinned)
        self.clear_btn = clear_btn = icon_button("clear", "", tr("tip.clear"), self.clear_messages)
        self.read_btn = read_btn = icon_button("read", "", tr("tip.read"), self.mark_all_read)
        cfg_btn = self.cfg_btn = icon_button("settings", "", tr("tip.settings"), self.show_settings)
        self.min_btn = min_btn = icon_button("minimize", "−", tr("tip.minimize"), self.minimize_to_taskbar)
        self.close_btn = close_btn = icon_button("close", "×", tr("tip.quit"), self.quit_app)
        self.header_buttons = [self.lang_btn, self.sound_btn, self.theme_btn, self.font_down_btn, self.font_up_btn,
                               self.filter_btn, self.pin_btn, clear_btn, read_btn, cfg_btn, min_btn, close_btn]
        self._header_tips = [(self.lang_btn, "tip.language"), (self.theme_btn, "tip.theme"), (self.filter_btn, "tip.filter"), (self.pin_btn, "tip.pin"),
                             (clear_btn, "tip.clear"), (read_btn, "tip.read"), (cfg_btn, "tip.settings"),
                             (min_btn, "tip.minimize"), (close_btn, "tip.quit")]

        title_bar.setSpacing(HEADER_BUTTON_SPACING)
        # avatar/icon | status dot (own slot, never over the text) | title (stretch) | 12 buttons (22px, 3px gap)
        self.title_lbl.setToolTip("Discord Monitor")
        self.status_dot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        title_bar.addWidget(self.header_icon, 0)
        title_bar.addWidget(self.status_dot, 0)
        title_bar.addWidget(self.title_lbl, 1)
        for btn in self.header_buttons:
            title_bar.addWidget(btn, 0)

        self.header_pill = GlassPill(theme=self.theme)
        title_bar.setContentsMargins(0, 0, 0, 0)
        self.header_pill.setLayout(title_bar)
        card_layout.addWidget(self.header_pill)
        # The card covers the whole window when native blur is on: watch it for edge hover/press.
        self.card.setMouseTracking(True)
        self.card.installEventFilter(self)

        self.connection_notice = QLabel()
        self.connection_notice.setWordWrap(True)
        self.connection_notice.setStyleSheet('color: #F43F5E; font-size: 11px; background: transparent;')
        self.connection_notice.hide()
        card_layout.addWidget(self.connection_notice)
        self.recover_btn = QPushButton(tr("recover.button"))
        self.recover_btn.setToolTip(tr("recover.tip"))
        self.recover_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.recover_btn.clicked.connect(self._recover_monitoring)
        self.recover_btn.hide()
        card_layout.addWidget(self.recover_btn)

        # The filters live in a drop-down under the header's funnel button: one labelled row
        # each, with the form spacing of the Settings dialog.
        self.filter_popup = FilterPopup(self, self.theme)
        filter_form = QFormLayout(self.filter_popup)
        filter_form.setContentsMargins(20, 18, 20, 18)
        filter_form.setSpacing(12)

        # 按已配置的成员 / 服务器筛选（「全部」= 不筛选）
        self.filter_labels = []
        self.member_filter_combo = QComboBox()
        self.server_filter_combo = QComboBox()
        for key, combo in (("filter.member", self.member_filter_combo), ("filter.server", self.server_filter_combo)):
            lbl = QLabel(tr(key))
            lbl.setProperty("i18n_key", key)
            self.filter_labels.append(lbl)
            combo.setIconSize(QSize(COMBO_AVATAR_SIZE, COMBO_AVATAR_SIZE))
            combo.setMinimumWidth(64)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(4)
            combo.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            filter_form.addRow(lbl, combo)
        self._filter_apply_timer = QTimer(self)
        self._filter_apply_timer.setSingleShot(True)
        self._filter_apply_timer.setInterval(30)
        self._filter_apply_timer.timeout.connect(self.apply_source_filter)
        self.member_filter_combo.currentIndexChanged.connect(self._filter_combo_changed)
        self.server_filter_combo.currentIndexChanged.connect(self._filter_combo_changed)
        # Quick filter: ticker / keyword (live, debounced) + "signals only".
        row_q = QHBoxLayout()
        row_q.setSpacing(10)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(tr("filter.search_ph"))
        self.search_input.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.schedule_source_filter)
        self.search_input.textChanged.connect(self._search_timer.start)
        self.signals_only_btn = QPushButton(tr("filter.signals_only"))
        self.signals_only_btn.setCheckable(True)
        self.signals_only_btn.setToolTip(tr("filter.signals_only_tip"))
        self.signals_only_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.signals_only_btn.toggled.connect(self.schedule_source_filter)
        row_q.addWidget(self.search_input, 1)
        row_q.addWidget(self.signals_only_btn)
        filter_form.addRow(row_q)
        self.reload_filter_options()

        self.filter_reset_btn = QPushButton(tr("filter.reset"))
        self.filter_reset_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.filter_reset_btn.clicked.connect(self.reset_filters)
        reset_row = QHBoxLayout()
        reset_row.addStretch()
        reset_row.addWidget(self.filter_reset_btn)
        filter_form.addRow(reset_row)
        self.filter_popup.closed.connect(lambda: self.filter_btn.setChecked(False))
        self.filter_btn.setCheckable(True)
        self.update_filter_buttons_style()
        self.update_filter_state()

        # ⭐ 收藏频道: below the filters, above the message stream.
        self.favorites_section = FavoritesSection(self.theme, on_add=self.prompt_add_favorite,
                                                  mode=self.config.get("favorite_section_mode", "all"),
                                                  on_mode=self.set_favorite_section_mode)
        card_layout.addWidget(self.favorites_section, 0)

        # Nothing to monitor yet: said here, in the message area. It is not a connection problem.
        self.empty_hint = QLabel(tr("list.unconfigured"))
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.hide()
        card_layout.addWidget(self.empty_hint, 0)

        # 滚动区域
        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        style_scroll_area(self.scroll, self.theme)
        self._reading_anchor = None        # (card, its distance from the top edge) while cards are added
        self.scroll.verticalScrollBar().rangeChanged.connect(self._restore_reading_position)

        self.signals_container = ListContent()
        self.signals_container.setStyleSheet("background: transparent;")
        self.signals_layout = QVBoxLayout(self.signals_container)
        self.signals_layout.setContentsMargins(0, 0, 0, 0)
        self.signals_layout.setSpacing(8)
        self.signals_layout.addStretch()

        self.scroll.setWidget(self.signals_container)
        # Scrolled cards move over the wallpaper: repaint instead of shifting old pixels.
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _: self.scroll.viewport().update())
        # The only stretching area: a taller window gives all new height to the message stream.
        self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        card_layout.addWidget(self.scroll, 1)

        # 底部状态栏 + 调整大小拉手
        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(6)
        footer.addWidget(self.status_text)
        self.status_text.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.market_lbl = QLabel(schedule_text(self.config))

        shrinkable(self.market_lbl)
        footer.addWidget(self.market_lbl, 1)
        footer.addStretch()

        size_grip = QSizeGrip(self)
        size_grip.setFixedSize(14, 14)
        footer.addWidget(size_grip)

        self.footer_pill = GlassPill(theme=self.theme)
        self.footer_pill.setLayout(footer)
        card_layout.addWidget(self.footer_pill)
        main_layout.addWidget(self.card)

        # 贴边折叠胶囊标签
        self.edge_label = EdgeTab(self)
        self.edge_label.hide()
        self._status_color = "#64748B"
        self.card.set_background(self.config.get("bg_image", ""), self.config.get("bg_overlay", DEFAULT_OVERLAY))
        self.apply_theme_styles()

        language_bus().changed.connect(self.retranslate_ui)
        self._build_tray()
        self.bring_to_front()

    # ---------------------------------------------------------------- language
    def show_language_menu(self):
        """Compact glass menu under the 中 / EN / FR button; the current language is ticked."""
        p = pal(self.theme)
        a = accent_colors()[0]
        dark = self.theme == "dark"
        menu = QMenu(self)
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        menu.setStyleSheet(
            f"QMenu {{ background: {glass_rgba(glass_layers(self.theme)['base'], 0.94)};"
            f" border: 1px solid {p['control_border']}; border-radius: 12px; padding: 5px; }}"
            f" QMenu::item {{ color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 12px;"
            f" padding: 5px 16px 5px 26px; border-radius: 8px; }}"
            f" QMenu::item:selected {{ background: {glass_rgba(a, 0.30)}; }}"
            f" QMenu::item:checked {{ color: {QColor(a).lighter(140).name() if dark else QColor(a).darker(115).name()}; font-weight: 700; }}"
            f" QMenu::indicator {{ width: 12px; height: 12px; left: 8px; }}")
        group = QActionGroup(menu)
        group.setExclusive(True)
        for code, name in LANGUAGES.items():
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(code == language())
            action.setData(code)
            group.addAction(action)
            action.triggered.connect(lambda _=False, c=code: self.set_ui_language(c))
        self.language_menu = menu
        menu.popup(self.lang_btn.mapToGlobal(QPoint(self.lang_btn.width() - menu.sizeHint().width(),
                                                    self.lang_btn.height() + 4)))
        return menu

    def set_ui_language(self, code):
        """Switch the interface language live (every open window follows) and remember it."""
        code = normalize_language(code)
        if self.config.get("language") != code:
            self.config["language"] = code
            save_config(self.config)
        set_language(code)
        self.retranslate_ui()

    # ---------------------------------------------------------------- tray
    TRAY_ACTIONS = ("show", "clear_toasts", "toggle_theme", "mute", "open_config", "quit")

    def _build_tray(self):
        """System-tray icon + right-click menu: every action exactly once (rebuilt menus reuse
        the same QActions). The icon only appears when the desktop has a tray."""
        from PyQt6.QtWidgets import QSystemTrayIcon
        self.tray_menu = QMenu(self)
        slots = {"show": self.toggle_panel_visible, "clear_toasts": self.clear_toasts,
                 "toggle_theme": self.toggle_theme, "mute": lambda checked: self.set_sound_enabled(not checked),
                 "open_config": self.open_config_folder, "quit": self.close}
        self.tray_actions = {}
        for key in self.TRAY_ACTIONS:
            if key == "quit":
                self.tray_menu.addSeparator()
            action = self.tray_menu.addAction(tr(f"tray.{key}"))
            action.setCheckable(key == "mute")
            action.triggered.connect(slots[key])
            self.tray_actions[key] = action
        self.tray_actions["mute"].setChecked(not self.sound_enabled())
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(
                lambda reason: self.toggle_panel_visible() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show()
        self.update_tray_status()

    def retranslate_tray(self):
        for key, action in getattr(self, "tray_actions", {}).items():
            action.setText(tr(f"tray.{key}"))
        self.update_tray_status()

    def update_tray_status(self):
        """Tray tooltip = connection state; when not connected the icon gets an amber / red dot."""
        tray = getattr(self, "tray", None)
        if tray is None:
            return
        tray.setToolTip(f"Discord Monitor — {tr(getattr(self, '_status_key', 'status.connecting'))}")
        icon = app_icon()
        if not self._connected:
            pixmap = icon.pixmap(32, 32)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#FFFFFF"), 2))
            painter.setBrush(QColor(getattr(self, "_status_color", "#F59E0B")))
            painter.drawEllipse(QRectF(17, 17, 13, 13))
            painter.end()
            icon = QIcon(pixmap)
        tray.setIcon(icon)

    def notify_tray(self, title, body):
        tray = getattr(self, "tray", None)
        if tray is not None and tray.isVisible():
            from PyQt6.QtWidgets import QSystemTrayIcon
            tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Warning, 6000)

    def toggle_panel_visible(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal()
            self.bring_to_front()

    def open_config_folder(self) -> str:
        """Open the folder of the config file (Explorer selects the file on Windows)."""
        path = os.path.abspath(CONFIG_PATH)
        if sys.platform == "win32" and os.path.exists(path):
            import subprocess
            subprocess.Popen(["explorer", "/select,", path])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
        return path

    def retranslate_ui(self, *_):
        """Re-label the main window, its cards, the ⭐ Favorite area and the edge tab."""
        if self._closing:
            return
        for btn, key in self._header_tips:
            btn.setToolTip(tr(key))
        self.update_font_buttons()
        self.update_sound_button()
        self.lang_btn.setText(SHORT_NAMES[language()])
        self.lang_btn.update()
        self._update_recovery_action()
        for lbl in self.filter_labels:
            lbl.setText(tr(lbl.property("i18n_key")))
        self.search_input.setPlaceholderText(tr("filter.search_ph"))
        self.signals_only_btn.setText(tr("filter.signals_only"))
        self.signals_only_btn.setToolTip(tr("filter.signals_only_tip"))
        self.filter_reset_btn.setText(tr("filter.reset"))
        self.retranslate_tray()
        for combo in (self.member_filter_combo, self.server_filter_combo):
            if combo.count():
                combo.setItemText(0, tr("filter.all"))
        self.status_text.setText(tr(self._status_key))
        tip = translate_status(self._status_tip_raw)
        self.status_text.setToolTip(tip)
        self.status_dot.setToolTip(tip)
        self._set_notice(self._notice_raw, getattr(self, "_notice_key", ""))
        self.market_lbl.setText(schedule_text(self.config))
        self.empty_hint.setText(tr("list.unconfigured"))
        self.favorites_section.set_theme(self.theme)
        for card in self.signals_container.findChildren(DiscordMessageCard):
            card.refresh_ui()             # labels such as "sent an attachment" change language
        self.update_edge_label()
        self.update_header_identity()
        if hasattr(self, "apply_minimum_size"):
            self.apply_minimum_size()

    def _set_status_key(self, key):
        self._status_key = key
        self.status_text.setText(tr(key))

    def _set_notice(self, raw, key=""):
        """Red / amber notice under the header: a raw status text, or an i18n key."""
        self._notice_raw, self._notice_key = raw or "", key
        self.connection_notice.setText(tr(key) if key else translate_status(self._notice_raw))

    def _update_recovery_action(self):
        settings = self._auth_rejected or self._needs_settings
        self.recover_btn.setText(tr("tip.settings" if settings else "recover.button"))
        self.recover_btn.setToolTip(tr("tip.settings" if settings else "recover.tip"))

    def _recover_monitoring(self):
        if self._auth_rejected or self._needs_settings:
            self.show_settings()
        else:
            self.start_monitoring(reset_safety=True)

    def bring_to_front(self):
        """WindowStaysOnTopHint keeps it above normal windows; this re-raises it."""
        QTimer.singleShot(20, lambda: (self.raise_(), self.activateWindow(), self.raise_toasts()) if self.isVisible() else None)

    def check_market_status(self):
        """Minute tick: refresh schedule labels and day window. Never disconnects."""
        self.market_lbl.setText(schedule_text(self.config))
        days = recent_trading_days()
        if days != self._visible_days:
            self._visible_days = days
            self.prune_history()
            self._rebuild_history()
        if self.dc_client is None and not self._monitoring_halted and not self._probing:
            self.start_monitoring()
        elif self._status_key in ("status.listening", "status.quiet"):
            self._set_status_key(status_key(self.config))

    def update_status(self, text: str):
        halted = '已停止' in text
        waiting = '等待网络恢复' in text
        dropped = not halted and not waiting and ("断开" in text or "重连" in text)
        connecting = text == CONNECTING_STATUS
        no_token = text == NO_TOKEN_STATUS
        probing = text == PROBING_STATUS
        cooling = "探测触发 HTTP 429" in text
        self._needs_settings = no_token
        if dropped:      # loud amber notice while the Gateway is down / reconnecting
            self._set_notice("", "status.disconnected_notice")
            self.connection_notice.setStyleSheet('color: #F59E0B; font-size: 11px; font-weight: 600; background: transparent;')
        else:
            # Every state but "connected" is spelled out: a dot alone does not say why.
            shown = halted or waiting or connecting or no_token or probing
            self._set_notice(text if shown else '')
            color = "#94A3B8" if connecting or no_token else "#F59E0B" if probing else "#F43F5E"
            self.connection_notice.setStyleSheet(f'color: {color}; font-size: 11px; background: transparent;')
        self.connection_notice.setVisible(dropped or bool(self._notice_raw))
        self._update_recovery_action()
        self.recover_btn.setVisible(halted or no_token)
        self._status_tip_raw = text
        self.status_dot.setToolTip(translate_status(text))
        self.status_text.setToolTip(translate_status(text))
        # The light: green = connected, grey = connecting / no token, amber = checking the token,
        # red = rejected, cooling down, check failed, disconnected or stopped.
        if probing:
            self._set_light("#F59E0B", "status.probing")
        elif no_token:
            self._set_light("#64748B", "status.no_token")
        elif halted:
            self._set_light("#F43F5E", "status.cooldown" if cooling
                            else "status.probe_failed" if text == PROBE_FAILED_STATUS
                            else "status.auth_rejected" if self._auth_rejected else "status.halted")
        elif "🟢" in text or "已连接" in text or "实时监控中" in text:
            self._set_light("#10B981", status_key(self.config))
        elif "鉴权失败" in text or "Token" in text:
            self._set_light("#F43F5E", "status.token_invalid")
        elif waiting or dropped or "重试" in text:
            self._set_light("#F43F5E", "status.waiting" if waiting else "status.reconnecting")
        else:
            self._set_light("#64748B", "status.connecting", weight=400)
        self.update_edge_label()   # after the connection state is known (avatar vs red dot)
        self.update_header_identity()
        self.update_tray_status()

    def _set_light(self, color, key, weight=600):
        self._set_status_color(color)
        self._set_status_key(key)
        self.status_text.setStyleSheet(f"color: {color}; font-size: 10px; font-weight: {weight};")

    def _set_status_color(self, color):
        # Green = connected: the edge tab shows the account avatar, anything else a dot.
        self._connected = color == "#10B981"
        self._status_color = LIVE_GREEN if color == "#10B981" else color
        self.status_dot.set_color(self._status_color)

    def set_pinned(self, pinned: bool):
        self._pinned = pinned
        self.pin_btn.setChecked(pinned)
        self.config["fixed_expanded"] = pinned
        self.config["auto_hide"] = not pinned
        save_config(self.config)
        if pinned and self._compact:
            self.expand_panel()

    def get_channel_group_ids(self) -> list:
        value = self.config.get("channel_ids") or self.config.get("additional_channels", "")
        return parse_channel_ids(value)

    def get_alert_channel_ids(self) -> list:
        """Favourite (signal) channels; name kept for older callers."""
        return self.favorites.ids()

    def get_monitored_channel_ids(self) -> list:
        """Channels the Gateway always forwards and history backfill covers
        (channel groups + favourite channels)."""
        ids = self.get_channel_group_ids()
        return ids + [c for c in self.get_alert_channel_ids() if c not in ids]

    def update_empty_hint(self):
        self.empty_hint.setVisible(bool(self.config.get("token")) and not self.get_monitored_channel_ids()
                                   and not active_watches(self.config.get("member_watches")))

    def reload_filter_options(self):
        """Rebuild the member/server dropdowns from the configured watch slots."""
        watches = active_watches(self.config.get("member_watches"))
        members, servers = [], []
        for watch in watches:
            servers.append(watch["guild_id"])
            members.extend(m.strip() for m in watch["members"].split(",") if m.strip())
        members = list(dict.fromkeys(members))
        servers = list(dict.fromkeys(servers))
        for combo, items, key in ((self.member_filter_combo, members, "member_filter"),
                                  (self.server_filter_combo, servers, "server_filter")):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(tr("filter.all"), "ALL")
            for item in items:
                if key == "server_filter":
                    label = self.names.guild_name(item) or item
                    icon = self._guild_icon_pixmap(item)
                    combo.addItem(QIcon(icon) if icon is not None else QIcon(), label, item)
                else:
                    # display name (nick > global_name > username) + round avatar; the
                    # configured token (user ID / name) stays the filter value.
                    label = self.names.user_name(item) or item
                    combo.addItem(QIcon(self._member_combo_avatar(item, label)), label, item)
                combo.setItemData(combo.count() - 1, item, Qt.ItemDataRole.ToolTipRole)
            wanted = self.config.get(key, "ALL")
            idx = combo.findData(wanted)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)
        self.member_filter = self.member_filter_combo.currentData() or "ALL"
        self.server_filter = self.server_filter_combo.currentData() or "ALL"

    def _member_combo_avatar(self, member, label) -> QPixmap:
        """18px round avatar for a configured member (downloads in the background when missing;
        the first-letter placeholder is shown meanwhile)."""
        url = self.names.user_avatar_url(member, 64)
        if url:
            data = self.avatars.get(url)      # cached -> bytes, else download -> _avatar_ready
            if isinstance(data, (bytes, bytearray)):
                pixmap = round_avatar_pixmap(bytes(data), COMBO_AVATAR_SIZE * 2)
                if not pixmap.isNull():
                    return pixmap
        # placeholder letter: the display name, else "?" for a bare numeric ID
        return initial_avatar_pixmap("?" if str(label).isdigit() else label)

    def refresh_member_combo_icons(self):
        combo = self.member_filter_combo
        for i in range(1, combo.count()):
            member = combo.itemData(i)
            combo.setItemIcon(i, QIcon(self._member_combo_avatar(member, combo.itemText(i))))

    def _filter_combo_changed(self, *_):
        self.member_filter = self.member_filter_combo.currentData() or "ALL"
        self.server_filter = self.server_filter_combo.currentData() or "ALL"
        self.config["member_filter"] = self.member_filter
        self.config["server_filter"] = self.server_filter
        self.save_config_soon()            # no file write on the click path
        self.schedule_source_filter()

    def update_filter_buttons_style(self):
        """Settings look for the Filter drop-down (theme, accent and text scale)."""
        self.filter_popup.set_theme(self.theme)
        for combo in (self.member_filter_combo, self.server_filter_combo):
            style_combo_popup(combo, self.theme)
            combo.setStyleSheet(scaled_qss(combo.styleSheet()))
        button, accent = capsule_button_qss(self.theme), accent_colors()[0]
        self.signals_only_btn.setStyleSheet(scaled_qss(
            button + f" QPushButton:checked {{ background: {accent}; color: #FFFFFF; border-color: {accent}; }}"))
        self.filter_reset_btn.setStyleSheet(scaled_qss(
            button + f" QPushButton:disabled {{ color: {pal(self.theme)['subtle']}; }}"))

    @staticmethod
    def card_matches_filters(widget, member_filter: str, server_filter: str) -> bool:
        if member_filter == "ALL" and server_filter == "ALL":
            return True
        if getattr(widget, "source", None) != "MEMBER":
            return False
        if server_filter != "ALL" and getattr(widget, "guild_id", "") != server_filter:
            return False
        if member_filter != "ALL":
            message = getattr(widget, "message", {}) or {}
            author = message.get("author") or {}
            keys = {str(author.get(k) or "").strip().lower() for k in ("id", "username", "global_name")} if isinstance(author, dict) else set()
            if member_filter.strip().lower() not in keys:
                return False
        return True

    def card_visible(self, card) -> bool:
        """Member / server drop-downs + the top search box (ticker or keyword) + "signals only"."""
        if not self.card_matches_filters(card, getattr(self, "member_filter", "ALL"), getattr(self, "server_filter", "ALL")):
            return False
        if getattr(self, "signals_only_btn", None) is not None and self.signals_only_btn.isChecked() \
                and not (getattr(card, "is_signal", False) or getattr(card, "rule", "") == "strong"):
            return False
        query = self.search_input.text().strip().lower() if getattr(self, "search_input", None) is not None else ""
        return not query or all(word in card.search_text() for word in query.split())

    def filters_active(self) -> bool:
        return (getattr(self, "member_filter", "ALL") != "ALL" or getattr(self, "server_filter", "ALL") != "ALL"
                or bool(self.search_input.text().strip()) or self.signals_only_btn.isChecked())

    def update_filter_state(self):
        """Funnel badge + Reset button follow whether any filter is on."""
        active = self.filters_active()
        self.filter_btn.badge = active
        self.filter_btn.update()
        self.filter_reset_btn.setEnabled(active)

    def reset_filters(self):
        """Clear all four filters (the popup stays open)."""
        for combo in (self.member_filter_combo, self.server_filter_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search_input.clear()
        self.signals_only_btn.setChecked(False)
        self._filter_combo_changed()
        self.apply_source_filter()

    def toggle_filter_popup(self, *_):
        if self.filter_popup.isVisible():
            self.filter_popup.close()
            return
        if time.monotonic() - self.filter_popup.closed_at < 0.25:   # this very click just closed it
            self.filter_btn.setChecked(False)
            return
        self.filter_popup.setFixedWidth(max(340, sp(340)))
        self.filter_popup.adjustSize()
        anchor = self.filter_btn.mapToGlobal(QPoint(self.filter_btn.width(), self.filter_btn.height() + 4))
        self.filter_popup.move(anchor.x() - self.filter_popup.width(), anchor.y())
        self.filter_popup.show()
        self.filter_btn.setChecked(True)

    def schedule_source_filter(self, *_):
        """Rapid clicks / keystrokes collapse into one pass: badge now, list a moment later."""
        self.update_filter_state()
        self._filter_apply_timer.start()

    def apply_source_filter(self):
        """One pass over the cards: only cards whose visibility changes are touched, and the
        window repaints/lays out once at the end."""
        self._filter_apply_timer.stop()
        self.update_filter_state()
        self.setUpdatesEnabled(False)
        try:
            for i in range(self.signals_layout.count()):
                item = self.signals_layout.itemAt(i)
                w = item.widget() if item else None
                if not w or not getattr(w, "source", None):
                    continue
                visible = self.card_visible(w)
                if w.isVisibleTo(self.signals_container) != visible:
                    w.setVisible(visible)
        finally:
            self.setUpdatesEnabled(True)

    def sound_enabled(self) -> bool:
        return sound_settings(self.config)["sound_enabled"]

    def update_sound_button(self):
        """Speaker with waves (on, tip "click to mute") or crossed out + tinted (muted)."""
        on = self.sound_enabled()
        self.sound_btn.blockSignals(True)
        self.sound_btn.setChecked(not on)
        self.sound_btn.blockSignals(False)
        self.sound_btn.set_kind("sound_on" if on else "sound_off")
        self.sound_btn.setToolTip(tr("tip.sound_mute" if on else "tip.sound_unmute"))
        mute = getattr(self, "tray_actions", {}).get("mute")
        if mute is not None:
            mute.blockSignals(True)
            mute.setChecked(not on)
            mute.blockSignals(False)

    def toggle_sound(self, *_):
        """一键静音 / 开启: flips the global sound_enabled, saves it, and updates an open
        settings dialog's checkbox (the dialog's Save writes it back the other way)."""
        self.set_sound_enabled(not self.sound_enabled())

    def set_sound_enabled(self, enabled: bool):
        self.config["sound_enabled"] = bool(enabled)
        save_config(self.config)
        self.update_sound_button()
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is not None and not sip.isdeleted(dlg):
            dlg.sound_enable_check.setChecked(bool(enabled))

    def system_theme(self) -> str:
        scheme = QGuiApplication.styleHints().colorScheme()
        return "light" if scheme == Qt.ColorScheme.Light else "dark"

    def toggle_follow_system(self, *_):
        follow = not self.config.get("theme_follow_system", False)
        self.config["theme_follow_system"] = follow
        if follow:
            self.config["theme"] = self.system_theme()
        save_config(self.config)
        self.apply_appearance()

    def _system_theme_changed(self, *_):
        if self.config.get("theme_follow_system") and not self._closing:
            self.config["theme"] = self.system_theme()
            self.apply_appearance()

    def toggle_theme(self):
        self.config["theme_follow_system"] = False
        self.config["theme"] = "light" if self.theme == "dark" else "dark"
        save_config(self.config)
        self.apply_appearance()

    def apply_opacity(self):
        self.setWindowOpacity(self.config.get("opacity", DEFAULT_OPACITY))

    def apply_appearance(self, icon_changed=False):
        """Single entry point for theme / accent / icon / background: restyles the main
        window and its cards, then notifies the pop-up, settings dialog and edge tab."""
        self.theme = self.config.get("theme", "dark")
        set_accent(self.config.get("accent"))
        set_icon_choice(self.config.get("app_icon"))
        icon = app_icon()
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
        self.header_icon.refresh_icon()
        self.edge_label.refresh_icon()
        # One refresh, one repaint: existing cards are only recoloured, never rebuilt.
        self.setUpdatesEnabled(False)
        try:
            self.card.set_background(self.config.get("bg_image", ""), self.config.get("bg_overlay", DEFAULT_OVERLAY))
            self.apply_theme_styles()
            self.apply_pill_layout()
            for i in range(self.signals_layout.count()):
                item = self.signals_layout.itemAt(i)
                if item and item.widget() and hasattr(item.widget(), "set_theme"):
                    item.widget().set_theme(self.theme)
        finally:
            self.setUpdatesEnabled(True)
        theme_bus().changed.emit(self.theme)
        if icon_changed:
            update_shortcut_icons_async(current_icon_ico())

    # ---------------------------------------------------------------- ⭐ favourite channels
    def persist_favorites(self, save=True):
        cfg = self.favorites.to_config()
        changed = any(self.config.get(k) != v for k, v in cfg.items()) or "alert_channel_ids" in self.config
        self.config.update(cfg)
        self.config.pop("alert_channel_ids", None)
        if save and changed:
            save_config(self.config)

    def add_favorite_message(self, message: dict):
        pin_changed = self.favorites.add_message(message)
        if message.get("_history_load"):
            return   # rendered once after the replay
        if self.names.learn_from_message(message):          # channel -> server, mentioned users
            self.names.save()
        self._request_names([message.get("guild_id")], [str(message.get("channel_id") or "")],
                            role_guild_ids=self.role_guilds_needed([message]))
        self.render_favorites(str(message.get("channel_id") or ""))
        if pin_changed:
            self.persist_favorites()

    def favorite_title(self, channel_id) -> str:
        name = self.names.channel_name(channel_id)
        title = f"#{name}" if name else f"#{channel_id}"
        label = self.favorites.label(channel_id)
        return f"{title} · {label}" if label else title

    def render_favorites(self, only_channel=None):
        section = self.favorites_section
        ids = self.favorites.ids()
        section.sync_cards(ids, self.remove_favorite, self.unpin_favorite, self.set_favorite_mode,
                           {cid: self.favorites.mode(cid) for cid in ids})
        for cid in ids:
            if only_channel and cid != only_channel:
                continue
            guild = self.favorites.guilds.get(cid, "")
            icon = self._guild_icon_pixmap(guild) if guild else None
            section.card(cid).set_data(self.favorite_title(cid), icon, self.favorites.pin(cid),
                                       self.favorites.feed(cid), self.favorites.mode(cid))
        section.fit_height()

    def prompt_add_favorite(self):
        dlg = AddFavoriteDialog(self, self.theme)
        if dlg.exec():
            self.add_favorite(*dlg.values())

    def add_favorite(self, channel_id, label="") -> bool:
        if not self.favorites.add(channel_id, label):
            return False
        self.config["favorite_slots"] = max(int(self.config.get("favorite_slots") or 5),
                                            len(self.favorites.ids()))
        self.persist_favorites()
        self.render_favorites()
        self.start_monitoring(reset_safety=True)   # subscribe + backfill its history
        return True

    def remove_favorite(self, channel_id):
        if self.favorites.remove(channel_id):
            self.persist_favorites()
            self.render_favorites()
            self.start_monitoring(reset_safety=True)

    def set_favorite_section_mode(self, mode):
        """Global Favorite view (折叠 / 3个 / 全部), remembered across restarts."""
        if self.config.get("favorite_section_mode") != mode:
            self.config["favorite_section_mode"] = mode
            save_config(self.config)

    def set_favorite_mode(self, channel_id, mode):
        if self.favorites.set_mode(channel_id, mode):
            self.persist_favorites()
        self.favorites_section.fit_height()

    def unpin_favorite(self, channel_id):
        if self.favorites.unpin(channel_id):
            self.persist_favorites()
            self.render_favorites(channel_id)

    def set_favorites_from_config(self):
        """Settings saved favourites: keep messages/pins of channels that stay."""
        wanted = normalize_favorites(self.config.get("favorite_channels"))
        wanted_ids = [f["channel_id"] for f in wanted]
        for cid in [c for c in self.favorites.ids() if c not in wanted_ids]:
            self.favorites.remove(cid)
        for fav in wanted:
            if not self.favorites.add(fav["channel_id"], fav["label"]):
                for f in self.favorites.favorites:
                    if f["channel_id"] == fav["channel_id"]:
                        f["label"] = fav["label"]
        self.favorites.favorites.sort(key=lambda f: wanted_ids.index(f["channel_id"]))
        self.persist_favorites()

    def _save_active_config(self, cfg=None, profile=None):
        data = self.config if cfg is None else cfg
        target_profile = self.account_profile if profile is None else profile
        if self._custom_test_paths and profile is None:
            save_config(data)
            return
        save_config(data, target_profile.config_path, rejected_path=target_profile.rejected_state_path)

    def _active_account_pointer_path(self, profile=None):
        p = self.account_profile if profile is None else profile
        if p.root.parent == ACCOUNTS_DIR:
            return ACTIVE_ACCOUNT_PATH
        return p.root.parent.parent / "active_account.json"

    def _close_all_toasts(self):
        for toast in list(self.toast_stack()):
            with contextlib.suppress(RuntimeError):
                toast.close()
        self._favorite_toasts = {}
        self._toasts = []
        self._toasted_ids.clear()

    def _apply_window_settings(self, icon_changed):
        self.update_sound_button()
        self.apply_appearance(icon_changed=icon_changed)
        self.apply_opacity()
        self.set_pinned(not self.config.get("auto_hide", False))
        self.reload_filter_options()

    def _refresh_account_ui(self, *, old_icon=None):
        set_language(self.config.get("language"))
        set_accent(self.config.get("accent"))
        font_scale.set_scale(self.config.get("font_scale"))
        set_icon_choice(self.config.get("app_icon"))
        icon_changed = old_icon is not None and self.config.get("app_icon") != old_icon
        self.favorites = FavoritesModel(
            normalize_favorites(self.config.get("favorite_channels"), self.config.get("alert_channel_ids", "")),
            self.config.get("favorite_pins"),
            self.config.get("favorite_unpinned"),
            self.config.get("favorite_modes"),
        )
        self._apply_window_settings(icon_changed)
        self.update_header_identity()
        self.update_edge_label()
        self._rebuild_history()
        self.render_favorites()

    def switch_account(self, new_token: str, *, start: bool = True, initial=None, accounts_dir=None, shared_dir=None, active_path=None) -> bool:
        """Stop & flush the current account, then switch cleanly into accounts/<account_id>/.
        `initial`: settings for an account without any of its own yet (first sign-in)."""
        clean_token = str(new_token or "").strip()
        old_profile = self.account_profile
        target_accounts = Path(accounts_dir) if accounts_dir is not None else old_profile.root.parent
        target_shared = Path(shared_dir) if shared_dir is not None else old_profile.shared_client_state_path.parent
        new_profile = profile_for_token(clean_token, accounts_dir=target_accounts, shared_dir=target_shared)
        if new_profile.account_id == self._account_id and new_profile.root == old_profile.root:
            return False

        # 1. Persist old account state and stop its listener/backfill tasks first.
        timer = getattr(self, "_save_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if not self._custom_test_paths and (old_profile.is_token_bound or old_profile.config_path.exists()):
            self._save_active_config(self.config, profile=old_profile)
        old_client = self.dc_client
        self._stop_monitoring()
        if old_client is not None and getattr(old_client, "_thread", None) is not None:
            with contextlib.suppress(Exception):
                old_client._thread.join(timeout=1.5)
        with contextlib.suppress(Exception):
            self.names.save()
        with contextlib.suppress(Exception):
            self.history.close()
        self._tray_drop_timer().stop()
        self._close_all_toasts()

        # 2. Clear all in-memory state from the old account.
        old_icon = self.config.get("app_icon", DEFAULT_ICON)
        self.self_user = {}
        self._self_avatar_url = ""
        self._self_avatar = None
        self.unread_count = 0
        self._counted_ids = {}
        self._barked_ids = set()
        self.seen_message_ids.clear()
        self._fav_watermark = None
        self._history_guard = {"reason": ""}
        self._monitoring_halted = False
        self._auth_rejected = False
        self._connected = False
        self._probed_ok_tokens = set()
        self._avatar_pixmaps = {}
        self._guild_icons = {}
        self._status_tip_raw = ""
        self.connection_notice.hide()
        self.recover_btn.hide()

        # 3. Activate the isolated profile and load its own state (or fresh defaults).
        self._custom_test_paths = False
        new_profile.ensure_dirs()
        self.account_profile = set_active_profile(new_profile)
        self._account_id = new_profile.account_id
        pointer_path = active_path if active_path is not None else self._active_account_pointer_path(new_profile)
        save_active_account_id(new_profile.account_id if new_profile.is_token_bound else "", pointer_path)

        if new_profile.config_path.is_file():
            self.config = load_config(new_profile.config_path, rejected_path=new_profile.rejected_state_path)
            self.config["token"] = clean_token
        else:
            self.config = {**_default_config(fresh=True), **(initial or {}), "token": clean_token}
            self.config.pop("rejected_token", None)
            self.config.pop("rejected_tokens", None)
            self._save_active_config(self.config, profile=new_profile)

        self.history = HistoryStore(new_profile.history_db_path, account_id=new_profile.account_id)
        self.names = NameCache(new_profile.names_path, account_id=new_profile.account_id)
        DiscordMessageCard.name_cache = self.names

        # 4. Refresh UI strictly from the newly active account.
        self._refresh_account_ui(old_icon=old_icon)
        rejected_entry = _rejected_entry_for_token(self.config, clean_token)
        if rejected_entry is not None:
            self._monitoring_halted = self._auth_rejected = True
            self.update_status(rejected_status_text(rejected_entry["code"], rejected_entry.get("source", "gateway")))
        elif start:
            self.start_monitoring(reset_safety=True)
        return True

    def _offer_legacy_archive(self, profile, token):
        """First sign-in with this account: ask whether the archived records of the old
        single-account version are its own. Nothing is assumed, so accounts never mix."""
        if not profile.is_token_bound or profile.config_path.is_file():
            return
        for archive in list_legacy_archives(profile.root.parent):
            summary = legacy_archive_summary(archive)
            answer = QMessageBox.question(
                self, tr("legacy.title"),
                tr("legacy.ask", count=summary["count"], first=summary["first"] or "-", last=summary["last"] or "-"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                try:
                    claim_legacy_archive(archive, profile, token)
                except (OSError, sqlite3.Error) as exc:
                    print(f"[DiscordChannelMonitor] Archive not moved: {exc}", file=sys.stderr)
                return

    def show_settings(self):
        self._settings_open = True
        self._collapse_timer.stop()
        self._expand_timer.stop()
        dlg = SettingsDialog(self, self.config)
        dlg.center_on_screen()
        self._settings_dialog = dlg
        try:
            accepted = dlg.exec()
        finally:
            self._settings_dialog = None
        size = dlg.saved_size()
        if any(self.config.get(k) != v for k, v in size.items()):
            self.config.update(size)
            if not accepted:
                self._save_active_config()
        if accepted:
            new_cfg = dlg.get_settings()
            old_token = (self.config.get("token") or "").strip()
            new_token = new_cfg["token"].strip() if "token" in new_cfg else old_token
            old_aid = account_id_for_token(old_token)
            new_aid = account_id_for_token(new_token)
            if new_aid != old_aid and not self._custom_test_paths:
                self._offer_legacy_archive(
                    profile_for_token(new_token, accounts_dir=self.account_profile.root.parent,
                                      shared_dir=self.account_profile.shared_client_state_path.parent), new_token)
                # A first sign-in keeps what was just typed in; a switch between two accounts never
                # carries the old one's channels, filters or rejected token over.
                self.switch_account(new_token, initial=None if old_aid else new_cfg)
            else:
                if new_token != old_token:
                    rejected = _rejected_entry_for_token(self.config, new_token)
                    self._auth_rejected = rejected is not None
                    if rejected is not None:
                        self.config["rejected_token"] = rejected
                    elif not new_token or active_rejection_cooldown(self.config) is None:
                        self.config.pop("rejected_token", None)
                icon_changed = new_cfg.get("app_icon") != self.config.get("app_icon", DEFAULT_ICON)
                self.config.update(new_cfg)
                self._save_active_config()
                self.set_favorites_from_config()
                self._apply_window_settings(icon_changed)
                self.start_monitoring(reset_safety=True)
        self._settings_open = False
        # Whatever the dialog result, keep the floating window visible and in front.
        self.show()
        self.raise_()
        self.activateWindow()

    def cursor_inside_panel(self) -> bool:
        return self.frameGeometry().contains(QCursor.pos())

    def check_cursor_hover(self):
        if self._closing or not self.isVisible() or self._changing_geometry:
            return
        if self._settings_open or self._dragging:
            self._expand_timer.stop()
            self._collapse_timer.stop()
            return
        if self.cursor_inside_panel():
            self._collapse_timer.stop()
            if self._compact and not self._expand_timer.isActive():
                self._expand_timer.start()
        else:
            self._expand_timer.stop()
            if not self._compact and not self._pinned and not self._collapse_timer.isActive():
                self._collapse_timer.start()

    def _expand_if_hovered(self):
        if self.cursor_inside_panel() and not self._settings_open:
            self.expand_panel()

    def _collapse_if_outside(self):
        if not self.cursor_inside_panel() and not self._dragging:
            self.collapse_panel()

    def is_left_dock(self) -> bool:
        return self.config.get("dock_edge", "left") == "left"

    def message_count(self) -> int:
        return sum(1 for w in self.signals_container.findChildren(QFrame)
                   if getattr(w, "source", None) and w.parent() is self.signals_container and not w.isHidden())

    def self_display_name(self) -> str:
        user = self.self_user or {}
        return (user.get("global_name") or "").strip() or (user.get("username") or "").strip()

    def update_header_identity(self):
        """Connected with a known account -> its avatar + name; otherwise app icon + Discord Monitor."""
        name = self.self_display_name()
        account = self._connected and bool(name)
        self.header_icon.configure(account, avatar=self._self_avatar, initial=name[:1],
                                   badge_color=self._status_color)
        self.status_dot.setVisible(not account)     # the badge sits on the avatar instead
        title = name if account else "Discord Monitor"
        self.title_lbl.setText(title)
        self.title_lbl.setToolTip(f"{title} · {self.status_text.toolTip()}" if account else title)

    def update_edge_label(self):
        paused = self._monitoring_halted or bool(self._history_guard['reason'])
        user = self.self_user
        initial = (user.get("global_name") or user.get("username") or "?")[:1]
        self.edge_label.configure(self.theme, self.is_left_dock(), unread=self.unread_count,
                                  connected=self._connected, paused=paused,
                                  avatar=self._self_avatar, initial=initial,
                                  dot_color=None if paused or self._status_color == "#F43F5E" else self._status_color)
        self.edge_label.setToolTip(tr("status.paused_tip") if paused else self.status_text.toolTip())

    def apply_theme_styles(self):
        """(Re)style every glass element of the main window for the current theme."""
        p = pal(self.theme)
        apply_tooltip_theme(self.theme)       # opaque tool tips everywhere, follows the theme
        self.card.set_theme(self.theme)
        if self.card_shadow is not None:
            self.card_shadow.setColor(p["shadow"])
        if win_glass.is_blurred(self):
            win_glass.apply(self)
        self.title_lbl.setStyleSheet(f"color: {p['text']}; font-family: {UI_FONT_CSS}; font-size: 14px;"
                                     " font-weight: 600; letter-spacing: 0.2px; background: transparent;")
        self.status_text.setStyleSheet(f"color: {p['subtle']}; font-size: 10px; background: transparent;")
        self.empty_hint.setStyleSheet(f"color: {p['subtle']}; font-size: 12px; padding: 12px; background: transparent;")
        self.market_lbl.setStyleSheet(f"color: {p['subtle']}; font-family: {UI_FONT_CSS}; font-size: 10px; background: transparent;")
        self.theme_btn.set_kind("sun" if self.theme == "dark" else "moon")
        for btn in self.header_buttons:
            btn.set_theme(self.theme)
        self.recover_btn.setStyleSheet(capsule_button_qss(self.theme, primary=True))
        style_scroll_area(self.scroll, self.theme)
        self.favorites_section.set_theme(self.theme)
        for pill in (self.header_pill, self.favorites_section.head_pill, self.footer_pill):
            pill.set_theme(self.theme)
        self.update_filter_buttons_style()
        self.update_edge_label()

    def save_config_soon(self, delay=500):
        """Debounced save: rapid A-/A+ clicks write the file once, off the click path."""
        timer = getattr(self, "_save_timer", None)
        if timer is None:
            timer = self._save_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._save_active_config())
        timer.start(delay)

    def flush_config(self):
        timer = getattr(self, "_save_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
            self._save_active_config()

    def restyle_cards_in_chunks(self, size=12):
        """Restyle the visible cards at once and the rest a few per event-loop turn, so a click
        never blocks on hundreds of cards; a newer click supersedes an unfinished pass."""
        self._restyle_gen = getattr(self, "_restyle_gen", 0) + 1
        gen = self._restyle_gen
        cards = [self.signals_layout.itemAt(i).widget() for i in range(self.signals_layout.count())]
        cards = [c for c in cards if isinstance(c, DiscordMessageCard)]
        top, bottom = self.scroll.verticalScrollBar().value(), 0
        view = self.scroll.viewport().height()
        bottom = top + view
        near = [c for c in cards if c.y() + c.height() >= top - view and c.y() <= bottom + view]
        near_ids = set(map(id, near))
        far = [c for c in cards if id(c) not in near_ids]

        def apply(card):
            card.apply_colors()
            if card.thumbs is not None:
                card.thumbs.set_theme(self.theme)

        for card in near:
            apply(card)

        def step():
            if gen != self._restyle_gen:
                return
            for card in far[:size]:
                apply(card)
            del far[:size]
            if far:
                QTimer.singleShot(0, step)
        if far:
            QTimer.singleShot(0, step)

    def step_font_scale(self, direction: int):
        """A- / A+: one 10% step for the message area, saved at once."""
        value = font_scale.normalize(font_scale.scale() + direction * font_scale.STEP)
        if value == font_scale.scale():
            return
        self.config["font_scale"] = font_scale.set_scale(value)
        self.save_config_soon()
        bar = self.scroll.verticalScrollBar()
        position = bar.value() / bar.maximum() if bar.maximum() else 0
        self.header_icon.rescale()
        self.update_filter_buttons_style()
        self.favorites_section.rescale()
        self.restyle_cards_in_chunks()
        self.update_font_buttons()
        self.apply_minimum_size()          # the filter row may need more room
        # Same place in the list once the new heights are known.
        QTimer.singleShot(0, lambda: bar.setValue(round(position * bar.maximum())))
        from PyQt6.QtWidgets import QToolTip
        QToolTip.showText(QCursor.pos(), tr("tip.font_scale", percent=font_scale.percent()), self)

    def update_font_buttons(self):
        for btn, key, limit in ((self.font_down_btn, "tip.font_smaller", font_scale.MIN_SCALE),
                                (self.font_up_btn, "tip.font_larger", font_scale.MAX_SCALE)):
            btn.setEnabled(font_scale.scale() != limit)
            btn.setToolTip(tr(key, percent=font_scale.percent()))

    def collapse_panel(self):
        if self._compact or self._pinned or self._settings_open or self._closing:
            return
        geo = self.screen().availableGeometry()
        self._changing_geometry = True
        self._compact = True
        self.card.hide()
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.setMinimumSize(0, 0)
        tab_w, tab_h = EdgeTab.WIDTH, EdgeTab.HEIGHT
        self.setMaximumSize(tab_w, tab_h)
        self.resize(tab_w, tab_h)
        y = max(geo.top(), min(self.y(), geo.bottom() - tab_h + 1))

        if self.is_left_dock():
            self.move(geo.left(), y)
        else:
            self.move(geo.right() - tab_w + 1, y)

        self.edge_label.setGeometry(0, 0, tab_w, tab_h)
        self.update_edge_label()
        self.edge_label.show()
        self._changing_geometry = False
        self.layout_toasts(animate=False)
        self._expand_timer.stop()
        self._collapse_timer.stop()

    def expand_panel(self):
        if self._dragging or self._closing:
            return
        if self.isMinimized():
            self.showNormal()
        if not self._compact:
            self.bring_to_front()
            self.activateWindow()
            self.raise_()
            return
        geo = self.screen().availableGeometry()
        self._changing_geometry = True
        self.edge_label.hide()
        self.setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX)
        self.apply_minimum_size()
        m = self._panel_margin
        self.layout().setContentsMargins(m, m, m, m)
        self.card.show()
        target_w, target_h = window_size_from_config(self.config)

        if self.is_left_dock():
            x = max(geo.left(), geo.left() - 10)
        else:
            x = max(geo.left(), geo.right() - target_w + 10)

        y = max(geo.top(), min(self.y(), geo.bottom() - target_h + 10))
        self.setGeometry(x, y, target_w, target_h)
        self._compact = False
        self.update_edge_label()
        self._changing_geometry = False
        self.layout_toasts(animate=False)        # they sat beside the edge tab, where the panel now is
        self._expand_timer.stop()
        self._collapse_timer.stop()
        self.bring_to_front()
        self.activateWindow()
        self.raise_()

    # ---- native glass
    def apply_minimum_size(self):
        """At least 380×360, and never narrower than the header really needs with the
        current fonts / DPI / glass margins (so the title is never squeezed to "D...")."""
        layout = self.layout()
        need = layout.minimumSize().width() if layout is not None and not self._compact else 0
        self.setMinimumSize(max(MIN_WINDOW_WIDTH, need), MIN_WINDOW_HEIGHT)

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_native_glass()
        QTimer.singleShot(0, self.raise_toasts)
        self.layout_toasts(animate=False)
        if not self._compact:
            self.apply_minimum_size()

    def apply_native_glass(self):
        if win_glass.apply(self):
            if self._panel_margin:
                self._panel_margin = 0
                if not self._compact:
                    self.layout().setContentsMargins(0, 0, 0, 0)
                self.card.setGraphicsEffect(None)   # the blur window itself is the glass
                self.card_shadow = None
            self.apply_pill_layout()
            self.card.update()
            self.edge_label.update()

    def apply_pill_layout(self):
        """Floating pills: no panel padding around them, each row padded inside its own glass."""
        if not win_glass.is_blurred(self):
            return
        floating = win_glass.is_floating(self)
        card = self.card.layout()
        card.setContentsMargins(*((10, 10, 10, 10) if floating else (16, 14, 16, 12)))
        card.setSpacing(9 if floating else 8)
        self.signals_layout.setSpacing(9 if floating else 8)
        self.favorites_section.cards_layout.setSpacing(9 if floating else 8)
        for pill, margins in ((self.header_pill, (10, 9, 10, 9)),
                              (self.favorites_section.head_pill, (12, 7, 10, 7)),
                              (self.footer_pill, (14, 6, 8, 6))):
            pill.layout().setContentsMargins(*(margins if floating else (0, 0, 0, 0)))

    # ---- edge resize (8 directions) + header move
    HEADER_DRAG_HEIGHT = 48

    def in_header(self, pos) -> bool:
        return pos.y() < self.card.y() + self.HEADER_DRAG_HEIGHT

    def eventFilter(self, obj, event):
        if obj is getattr(self, "card", None):
            et = event.type()
            if et in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
                pos = self.card.mapTo(self, event.position().toPoint())
                if et == QEvent.Type.MouseMove:
                    if self._resize_edges or self._dragging:
                        self._drag_or_resize(event.globalPosition().toPoint())
                        return True
                    self._update_resize_cursor(pos)
                elif et == QEvent.Type.MouseButtonPress:
                    return self._press(pos, event)
                else:
                    self._release()
            elif et == QEvent.Type.Leave and not (self._resize_edges or self._dragging):
                self.unsetCursor()
        return super().eventFilter(obj, event)

    def _press(self, pos, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self._compact:
            self.expand_panel()
            return True
        edges = self.resize_edges_at(pos)
        if edges:      # edges win over header move
            self.start_resize(edges, event.globalPosition().toPoint())
            return True
        if self.in_header(pos):
            self._dragging = True
            self._drag_start_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            return True
        return False

    def _drag_or_resize(self, global_pos):
        if self._resize_edges:
            self.setGeometry(self.manual_resize_geometry(global_pos))
            return
        new_pos = global_pos - self._drag_start_pos
        if self._compact:
            geo = self.screen().availableGeometry()
            if self.is_left_dock():
                new_pos.setX(geo.left())
            else:
                new_pos.setX(geo.right() - EdgeTab.WIDTH + 1)
            new_pos.setY(max(geo.top(), min(new_pos.y(), geo.bottom() - EdgeTab.HEIGHT + 1)))
        self.move(new_pos)

    def _release(self):
        was_active = self._dragging or bool(self._resize_edges)
        self._dragging = False
        self._resize_edges = Qt.Edge(0)
        if was_active:
            self.save_window_geometry()

    def save_window_geometry(self, force=False):
        """Write x / y / width / height of the expanded panel. Never while it is tucked into
        the edge tab, minimised or mid-collapse/expand, so the small tab never
        overwrites the panel's size. `force` = on exit (closing flag already set)."""
        if self._compact or self._changing_geometry or self.isMinimized():
            return False
        if self._closing and not force:
            return False
        g = self.geometry()
        values = {"window_x": g.x(), "window_y": g.y(),
                  "window_width": max(MIN_WINDOW_WIDTH, g.width()),
                  "window_height": max(MIN_WINDOW_HEIGHT, g.height())}
        if all(self.config.get(k) == v for k, v in values.items()):
            return False
        self.config.update(values)
        save_config(self.config)
        return True

    def moveEvent(self, event):
        super().moveEvent(event)
        if getattr(self, "_toasts", None) is not None:
            self.layout_toasts(animate=False)        # pop-ups follow the panel
        if not self._compact and not self._changing_geometry and hasattr(self, "_size_save_timer"):
            self._size_save_timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_toasts", None) is not None:
            self.layout_toasts(animate=False)
        if hasattr(self, "favorites_section") and not self._compact:
            self.favorites_section.set_max_height(self.height() * 0.45)
        if not self._compact and not self._changing_geometry and hasattr(self, "_size_save_timer"):
            self._size_save_timer.start()

    def mousePressEvent(self, event):
        if self._press(event.position().toPoint(), event):
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._resize_edges or (self._dragging and event.buttons() & Qt.MouseButton.LeftButton):
            self._drag_or_resize(event.globalPosition().toPoint())
            event.accept()
            return
        self._update_resize_cursor(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._release()
        super().mouseReleaseEvent(event)

    def handle_incoming_signal(self, data: dict):
        """Gateway / history message -> message card (+ pop-up for live ones)."""
        if self._closing:
            return
        if '_generation' in data and data['_generation'] != self._generation:
            return
        channel_id = str(data.get('channel_id', '')).strip()
        member_hit = match_watch(data, self.config.get("member_watches")) >= 0
        group_hit = channel_id in set(self.get_channel_group_ids())
        alert_hit = channel_id in set(self.get_alert_channel_ids())
        if not member_hit and not group_hit and not alert_hit:
            return
        self.images.prefetch(url for url, _label in image_items(data))

        is_history = bool(data.get('_history_load'))
        if not is_history:
            if self.is_special(data):      # first: every post of theirs, whatever the rules below say
                self.bark_push(data)
            if self._loading_history:
                # Shown at once, but stored after the catch-up: a newer row in the database would
                # make it skip the missing ones before it.
                self._pending_messages.append(data)
            else:
                self.history.save(channel_id, [data], advance=self._history_ok)
        rule = self.keyword_rules().classify(data)        # "strong" | "noise" | ""
        if alert_hit:
            self.add_favorite_message(data)
            if not is_history:
                self.mark_unread(data)
                self.favorite_popup(data, rule)
            if not member_hit and not group_hit:
                return

        if not self._belongs_in_list(data, member_hit):
            return
        card_data = self._card_data(data, member_hit, rule)
        if self.names.learn_from_message(data):
            self.names.save()
            self.reload_filter_options()
        self._request_names([data.get("guild_id")], [channel_id], role_guild_ids=self.role_guilds_needed([data]))
        card = DiscordMessageCard(card_data, parent=self.signals_container, theme=self.theme)
        card.setVisible(self.card_visible(card))
        self._keep_reading_position()
        self.signals_layout.insertWidget(0, card)
        self._trim_cards()
        if not is_history:
            self.mark_unread(data)
            if not alert_hit:
                self.bark_signal(data, rule)
            if not alert_hit and rule != "noise":      # Favorite: own pop-up; noise: card only
                self.show_toast_popup(custom_message_toast(card_data, self.names), self._et_time(data),
                                      strong=rule == "strong")

    def _keep_reading_position(self):
        """Scrolled down: remember the card being read, so a new message above does not push it
        away. At the top the list keeps following the newest message."""
        top = self.scroll.verticalScrollBar().value()
        if top <= 0 or self._reading_anchor is not None:
            return
        for i in range(self.signals_layout.count()):
            card = self.signals_layout.itemAt(i).widget()
            if card is not None and card.isVisible() and card.y() + card.height() > top:
                self._reading_anchor = (card, card.y() - top)
                QTimer.singleShot(0, self._restore_reading_position)    # same total height: no signal
                return

    def _restore_reading_position(self, *_):
        anchor, self._reading_anchor = self._reading_anchor, None
        if anchor is None or self._closing or sip.isdeleted(anchor[0]) \
                or anchor[0].parentWidget() is not self.signals_container or not anchor[0].isVisible():
            return
        self.signals_layout.activate()
        offset = anchor[0].y() - anchor[1] - self.scroll.verticalScrollBar().value()
        if offset:
            self.scroll.shift(offset)

    def _belongs_in_list(self, data: dict, member_hit: bool) -> bool:
        """Not cleared, not listed yet and (channel groups) matching the keywords; marks it seen."""
        # Messages stay until the user clears them (🧹).
        try:
            cleared = int(self.config.get("cleared_before_id") or 0)
            if cleared and int(data.get('id') or 0) <= cleared:
                return False
        except (TypeError, ValueError):
            pass
        msg_id = data.get('id')
        if msg_id and msg_id in self.seen_message_ids:
            return False
        # Member watches show every message; keywords only narrow channel groups.
        if not member_hit and not message_matches_keywords(data, self._keywords()):
            return False
        if msg_id:
            self.seen_message_ids.add(msg_id)
        return True

    def _card_data(self, data: dict, member_hit: bool, rule: str) -> dict:
        return dict(data, _source="MEMBER" if member_hit else "CUSTOM",
                    _accent=color_for_message(data, self.config.get("member_watches")) or "#38BDF8",
                    _rule=rule, _signal=is_trade_signal(data))

    def _trim_cards(self):
        """Keep the list at MAX_CARDS: the oldest cards leave the list (still in history)."""
        cards = [self.signals_layout.itemAt(i).widget() for i in range(self.signals_layout.count())]
        cards = [w for w in cards if isinstance(w, DiscordMessageCard)]
        for card in cards[self.MAX_CARDS:]:
            self.signals_layout.removeWidget(card)
            card.hide()
            card.deleteLater()

    RECOVER_PER_CHANNEL = 3      # newest messages checked per Favorite channel after a reconnect

    def favorite_watermark(self) -> dict:
        """Newest stored message id per Favorite channel; with none stored (quiet for longer than
        the history is kept), the moment of the drop."""
        marks = {}
        for channel_id in self.get_alert_channel_ids():
            newest = self.history.recent(channel_id, 1)
            marks[channel_id] = (int(newest[-1].get("id") or 0) if newest
                                 else snowflake(datetime.now(timezone.utc)))
        return marks

    def recover_missed_favorites(self) -> list:
        """After a reconnect's catch-up: messages newer than the watermark (at most
        RECOVER_PER_CHANNEL per channel, deduplicated by id) count as unread and the newest one
        per channel gets its pinned pop-up. Returns the recovered messages."""
        marks, self._fav_watermark = self._fav_watermark, None
        recovered = []
        for channel_id, last in (marks or {}).items():
            recent = [m for m in self.history.recent(channel_id, self.RECOVER_PER_CHANNEL)
                      if int(m.get("id") or 0) > last]
            missed = [m for m in recent if str(m.get("id")) not in self._toasted_ids]
            for message in missed:
                self.mark_unread(message)
                if self.is_special(message):       # all of them, not just the newest
                    self.bark_push(message)
            if missed:
                # A live message that came in during the catch-up is newer: its pop-up stays.
                self.favorite_popup(missed[-1], show=missed[-1] is recent[-1])
            recovered += missed
        return recovered

    def _keywords(self):
        text = self.config.get("filter_keyword", "").strip()
        return [k.strip().upper() for k in re.split(r"[,| ]+", text) if k.strip()] if text else []

    @staticmethod
    def _et_time(message):
        return message_et_time(message)

    TOAST_GAP = 8              # px between stacked pop-ups
    MAX_ORDINARY_TOASTS = 3

    @property
    def _active_toast(self):
        """Newest ordinary pop-up (None if there is none)."""
        return self._toasts[0] if self._toasts else None

    def keyword_rules(self) -> KeywordRules:
        """Strong / noise rules from the config (recompiled only when the text changes)."""
        key = (self.config.get("strong_keywords", DEFAULT_STRONG_KEYWORDS), self.config.get("noise_keywords", DEFAULT_NOISE_KEYWORDS))
        if getattr(self, "_rules_key", None) != key:
            self._rules_key, self._rules = key, KeywordRules(*key)
        return self._rules

    def favorite_popup(self, message: dict, rule=None, show=True) -> bool:
        """Pinned pop-up for a Favorite channel message, once per message id. Noise gets none;
        STOP OUT / ALL OUT / STC turns the channel's pop-up into a "Closed" countdown.
        `show` False: phone only (Bark), the pop-up already shows something newer."""
        rule = self.keyword_rules().classify(message) if rule is None else rule
        message_id = str(message.get("id") or "")
        if rule == "noise" or (message_id and message_id in self._toasted_ids):
            return False
        if message_id:
            self._toasted_ids.add(message_id)
        parsed = custom_message_toast(dict(message, _accent=""), self.names)   # "" -> theme accent
        parsed["closed"] = is_close_signal(message)
        self.bark_push(message, favorite=True)   # first: only queues, so the phone is not behind the pop-up
        if show:
            self.show_toast_popup(parsed, self._et_time(message), persistent=True)
        return True

    def bark_signal(self, message: dict, rule=None):
        """Bark for a monitored message outside Favorites, if bark_wanted()."""
        rule = self.keyword_rules().classify(message) if rule is None else rule
        if bark_wanted(message, rule, favorite=False, special=self.is_special(message)):
            self.bark_push(message)
        else:
            bark_log_skip("condition not met (not a trade signal / strong keyword, or noise)",
                          message.get("id"), f"rule={rule!r}")

    def is_special(self, message: dict) -> bool:
        return is_special_member(message, self.config.get("special_members"))

    def set_special_members(self, members, sounds=None, bark_sounds=None):
        """Settings added / removed somebody: in force for the next message, saved shortly after.
        Tones of removed members are dropped; members without one follow the global tone."""
        self.config["special_members"] = normalize_special_members(members)
        self.config["special_member_sounds"] = normalize_special_member_sounds(
            self.config.get("special_member_sounds") if sounds is None else sounds, self.config["special_members"])
        self.config["special_member_bark_sounds"] = normalize_special_member_sounds(
            self.config.get("special_member_bark_sounds") if bark_sounds is None else bark_sounds,
            self.config["special_members"])
        self.save_config_soon()

    def set_special_member_bark_sounds(self, sounds):
        """One special member's Bark ringtone changed in Settings: in force at once, saved shortly after."""
        self.config["special_member_bark_sounds"] = normalize_special_member_sounds(
            sounds, self.config.get("special_members"))
        self.save_config_soon()

    def bark_sound_for(self, message: dict) -> str:
        """Bark `sound`: a special member's own ringtone ("mute" -> silence), else the global one."""
        choice = special_member_sound(message, self.config.get("special_members"),
                                      self.config.get("special_member_bark_sounds"))
        return bark_member_sound(self.config, choice)

    def set_special_member_sounds(self, sounds):
        """One special member's tone changed in Settings: in force at once, saved shortly after."""
        self.config["special_member_sounds"] = normalize_special_member_sounds(
            sounds, self.config.get("special_members"))
        self.save_config_soon()

    SPECIAL_REPEAT_SECONDS = 10.0

    def _special_repeat(self, message: dict) -> bool:
        """The same text by the same author in the same channel again within a few seconds (a
        double post). Different texts and posts with files are never held back."""
        text = " ".join(message_text(message).split())
        if not text or message.get("attachments"):
            return False
        now = time.monotonic()
        key = (str((message.get("author") or {}).get("id") or ""), str(message.get("channel_id") or ""), text)
        recent = {k: t for k, t in getattr(self, "_special_recent", {}).items()
                  if now - t < self.SPECIAL_REPEAT_SECONDS}
        repeat = key in recent
        recent.setdefault(key, now)
        self._special_recent = recent
        return repeat

    def bark_push(self, message: dict, favorite: bool = False):
        """Hand an alert to Bark, once per message id (returns at once; a worker thread sends).
        A special member's post is pushed on arrival; the usual paths that see it later stay quiet.
        Not muted by quiet hours: those only silence the desktop pop-ups and sounds."""
        try:
            message_id = str(message.get("id") or "")
            if not self.config.get("bark_enabled"):
                bark_log_skip("bark disabled", message_id)
                return None
            special = self.is_special(message)
            if message_id and message_id in self._barked_ids:
                if not special:
                    bark_log_skip("already pushed (dedup by message id)", message_id)
                return None
            self._barked_ids.add(message_id)
            if special:
                if self._special_repeat(message):
                    bark_log_skip("special member repeated the same text", message_id)
                    return None
                bark_log.info("Bark trigger: special member msg=%s", message_id or "-")
            return self.bark.push(*bark_alert(message, self.names, self.keyword_rules(),
                                              self.config.get("bark_title", ""), favorite and not special,
                                              special=special), sound=self.bark_sound_for(message))
        except Exception as e:
            bark_log.exception("Bark push crashed before sending (msg=%s)", message.get("id"))
            print(f"[DiscordChannelMonitor] Bark push skipped: {e}", file=sys.stderr)
            return None

    def show_toast_popup(self, parsed: dict, time_str: str, force: bool = False, persistent: bool = False,
                         strong: bool = False):
        """Persistent (Favorite channel): one per channel, replaced in place by that channel's
        next message, no timer, closed only by ×. Ordinary: newest on top of its group, hides
        after toast_duration, at most MAX_ORDINARY_TOASTS. Favorite pop-ups always sit above
        ordinary ones; every change re-stacks them without overlap (layout_toasts)."""
        if self._closing:
            return
        if not force and not toasts_allowed(self.config):
            return  # quiet hours: message is in the list, no separate pop-up
        try:
            if persistent:
                channel_id = str(parsed.get("channel_id") or "")
                toast = MessageToast(self, parsed, time_str, persistent=True)
                old = self._favorite_toasts.get(channel_id)
                self._favorite_toasts[channel_id] = toast       # same key: keeps its place in the stack
                if old is not None:
                    old.close()
                toast.closed.connect(lambda c=channel_id, t=toast: self._forget_favorite_toast(c, t))
            else:
                toast = MessageToast(self, parsed, time_str, duration_ms=toast_duration_ms(self.config), strong=strong)
                self._toasts.insert(0, toast)
                for extra in self._toasts[self.MAX_ORDINARY_TOASTS:]:
                    extra.close()
                toast.closed.connect(lambda t=toast: self._forget_toast(t))
            self.layout_toasts()
            toast.show()
        except Exception as e:
            print(f"[DiscordChannelMonitor] Failed to show toast: {e}", file=sys.stderr)

    def raise_toasts(self):
        """Pop-ups always stay above the main panel: both are topmost, so whichever was
        activated last wins; re-raise them without activating (they never take focus)."""
        for toast in self.toast_stack():
            if toast.isVisible():
                toast.raise_()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange) and self.isActiveWindow():
            QTimer.singleShot(0, self.raise_toasts)
            self.layout_toasts(animate=False)

    def clear_toasts(self):
        """Close every pop-up (tray menu)."""
        for toast in self.toast_stack():
            toast.close()

    def toast_stack(self) -> list:
        """Live pop-ups top to bottom: every Favorite one, then the ordinary ones."""
        return [*self._favorite_toasts.values(), *self._toasts]

    def layout_toasts(self, animate=True):
        """Stack all pop-ups in one column next to the panel / edge tab: each starts below the
        previous one's real height + TOAST_GAP, so none can cover another (or its ×)."""
        stack = self.toast_stack()
        if not stack:
            return
        screen = self.screen() or QApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        width = MessageToast.SIZE[0]
        if self._compact:
            x = geo.left() + EdgeTab.WIDTH + 8 if self.is_left_dock() else geo.right() - EdgeTab.WIDTH - width - 8
            top = self.y()
        elif not self.isVisible() or self.isMinimized():
            x, width, top = geo.right() - width - 10, width, geo.top() + 10      # screen corner
        else:
            x, width = toast_column(self.frameGeometry(), geo, width)
            top = self.y()
        for toast in stack:
            if toast.width() != width:
                toast.setFixedWidth(width)
        total = sum(t.height() for t in stack) + self.TOAST_GAP * (len(stack) - 1)
        y = max(geo.top() + 10, min(top, geo.bottom() - total - 10))
        for toast in stack:
            toast.place(QPoint(x, y), animate)
            y += toast.height() + self.TOAST_GAP

    def _forget_favorite_toast(self, channel_id, toast):
        if self._favorite_toasts.get(channel_id) is toast:
            del self._favorite_toasts[channel_id]
            self.layout_toasts()

    def _forget_toast(self, toast):
        if toast in self._toasts:
            self._toasts.remove(toast)
            self.layout_toasts()

    def _stop_monitoring(self):
        self._history_cancel.set()
        self._generation += 1
        self._probing = False          # a running check belongs to the old generation: ignored
        if self.dc_client:
            self.dc_client.stop()
            self.dc_client = None
        # Preserve any received messages, without moving the successful watermark.
        for message in self._pending_messages:
            ch = str(message.get('channel_id', ''))
            if ch:
                self.history.save(ch, [message])
        self._pending_messages = []
        self._loading_history = False
        self._history_ok = False

    def prune_history(self):
        """At start and on each new trading day: drop stored messages older than KEEP_DAYS."""
        try:
            self.history.prune()
        except sqlite3.Error as e:           # e.g. busy: the next start tries again
            print(f"[DiscordChannelMonitor] History clean-up skipped: {e}", file=sys.stderr)

    def _stored_messages(self) -> list:
        """[(message, member_hit, group_hit)] of every monitored channel on disk, oldest first."""
        groups, alerts = set(self.get_channel_group_ids()), set(self.get_alert_channel_ids())
        watches = self.config.get("member_watches")
        has_watches = bool(active_watches(watches))
        found = []
        for channel_id in self.history.channels():
            if channel_id in groups or channel_id in alerts:
                for m in self.history.recent(channel_id, self.KEEP_MESSAGES):
                    found.append((m, match_watch(m, watches) >= 0, channel_id in groups))
            elif has_watches:
                found.extend((m, True, False) for m in self.history.recent(channel_id, self.KEEP_MESSAGES * 4)
                             if match_watch(m, watches) >= 0)
        if self._pending_messages:             # on screen already, stored after the catch-up
            stored = {str(row[0].get("id")) for row in found}
            for m in self._pending_messages:
                channel_id = str(m.get("channel_id", ""))
                hit = match_watch(m, watches) >= 0
                if str(m.get("id")) not in stored and (hit or channel_id in groups or channel_id in alerts):
                    found.append((m, hit, channel_id in groups))
        found.sort(key=lambda row: int(row[0].get("id") or 0))
        return found

    def _history_card(self, message, member_hit):
        self.images.prefetch(url for url, _label in image_items(message))
        rule = self.keyword_rules().classify(message)
        return DiscordMessageCard(self._card_data(message, member_hit, rule),
                                  parent=self.signals_container, theme=self.theme)

    def _build_backlog(self):
        """A few more cards below the ones already listed, then back to the event loop."""
        if self._closing or not self._card_backlog:
            return
        until = time.perf_counter() + self.BACKLOG_STEP_MS / 1000
        self.signals_container.setUpdatesEnabled(False)
        try:
            while self._card_backlog and time.perf_counter() < until:
                card = self._history_card(*self._card_backlog.pop(0))
                card.setVisible(self.card_visible(card))
                self.signals_layout.insertWidget(self.signals_layout.count() - 1, card)     # above the stretch
        finally:
            self.signals_container.setUpdatesEnabled(True)
        if self._card_backlog:
            self._backlog_timer.start()
            return
        self._trim_cards()                     # live messages came in meanwhile
        if self._connected:
            self._request_visible_names()

    def _rebuild_history(self, reuse=False, staged=False):
        """Message list + Favorites from the stored history. Only the newest MAX_CARDS messages
        get a card (building the rest just to drop them froze the window for seconds).
        `reuse`: same settings as the last build, so existing cards stay and only new ones are made.
        `staged`: an empty list gets its first screen now and the older cards in short steps; a
        catch-up that ends before they are done leaves the rest to those steps as well."""
        staged = staged or (reuse and bool(self._card_backlog))
        self._card_backlog = []
        self.update_empty_hint()
        self.seen_message_ids.clear()
        self.signals_container.setUpdatesEnabled(False)
        try:
            old = [w for w in (self.signals_layout.itemAt(i).widget() for i in range(self.signals_layout.count()))
                   if isinstance(w, DiscordMessageCard)]
            kept = {str(c.message.get("id")): c for c in old if c.message.get("id")} if reuse else {}

            stored = self._stored_messages()
            self.favorites.reset_messages()
            for message, _member_hit, _group_hit in stored:
                self.favorites.add_message(message)          # ignores other channels

            wanted = []                                      # newest first, like the list
            for message, member_hit, group_hit in reversed(stored):
                if (member_hit or group_hit) and self._belongs_in_list(message, member_hit) \
                        and len(wanted) < self.MAX_CARDS:
                    wanted.append((message, member_hit))

            learned = False
            for message, _member_hit in reversed(wanted):    # oldest first: the latest name wins
                if str(message.get("id")) not in kept:
                    learned |= self.names.learn_from_message(message)
            if learned:                                      # one file write, not one per message
                self.names.save()
                self.reload_filter_options()

            if staged and (kept or not old):
                listed = [i for i, (m, _hit) in enumerate(wanted) if str(m.get("id")) in kept]
                now = max([self.FIRST_CARDS] + [i + 1 for i in listed[-1:]])     # at least down to the last card
                wanted, self._card_backlog = wanted[:now], wanted[now:]
            cards = [kept.pop(str(message.get("id")), None) or self._history_card(message, member_hit)
                     for message, member_hit in wanted]

            staying = set(map(id, cards))
            for card in old:
                if id(card) not in staying:
                    self.signals_layout.removeWidget(card)
                    card.hide()
                    card.deleteLater()
            for index, card in enumerate(cards):
                item = self.signals_layout.itemAt(index)
                if item is None or item.widget() is not card:
                    self.signals_layout.removeWidget(card)
                    self.signals_layout.insertWidget(index, card)
        finally:
            self.apply_source_filter()
            self.signals_container.setUpdatesEnabled(True)
        for channel_id in self.favorites.ids():
            for message in self.favorites.feed(channel_id):
                self.images.prefetch(url for url, _label in image_items(message))
        if self.dc_client is not None:
            self._request_visible_names()
        self.render_favorites()
        self.persist_favorites()
        if self._card_backlog:
            self._backlog_timer.start()

    def start_monitoring(self, reset_safety=False):
        if self._auth_rejected:
            # Saving a theme or editing favorites must not resubmit a rejected credential.
            if reset_safety:
                self._rebuild_history()
            return
        if reset_safety:
            self._monitoring_halted = False
            self._history_guard = {"reason": ""}
        if self._monitoring_halted:
            return
        self._stop_monitoring()
        self.history.hold_open()
        self.prune_history()
        self._connect()                        # its thread connects while the list is being built
        self._rebuild_history(staged=True)

    def _connect(self):
        # Always connected: quiet hours only mute pop-ups (see show_toast_popup).
        self.market_lbl.setText(schedule_text(self.config))
        token = self.config.get('token', '')
        rejected_entry = _rejected_entry_for_token(self.config, token)
        if rejected_entry is not None:       # refused in an earlier run: wait for a different token
            self._monitoring_halted = self._auth_rejected = True
            self.update_status(rejected_status_text(rejected_entry["code"], rejected_entry.get("source", "gateway")))
            return
        target_channels = self.get_monitored_channel_ids()
        watches = active_watches(self.config.get("member_watches"))
        if not token:
            self.update_status(NO_TOKEN_STATUS)
            return
        # An empty monitor list does not matter here: the account still connects (update_empty_hint).
        if active_rejection_cooldown(self.config) is not None and token_fingerprint(token) not in self._probed_ok_tokens:
            self._start_probe(token)
            return
        self._start_gateway(token, target_channels, watches)

    def _start_probe(self, token):
        """One credential check before IDENTIFY, off the UI thread: the shared request budget
        may make it wait. The answer arrives in _probe_done."""
        generation = self._generation
        options = client_options_from_config(self.config)
        self._probing = True
        self.update_status(PROBING_STATUS)

        def work():
            result = probe_discord_token(token, client_options=options,
                                         cancelled=lambda: self._closing or generation != self._generation)
            with contextlib.suppress(RuntimeError):        # the window is already gone
                self.bridge.probe_done.emit(generation, result)
        threading.Thread(target=work, daemon=True).start()

    def _probe_done(self, generation, result):
        if self._closing or generation != self._generation:
            return
        self._probing = False
        token = self.config.get('token', '')
        status = result.get("status")
        if status == "ok":
            self._probed_ok_tokens.add(token_fingerprint(token))
            self._auth_rejected = False
            if self.config.pop("rejected_token", None) is not None:
                self._save_active_config()
            self.start_monitoring()
            return
        self._monitoring_halted = True
        self._auth_rejected = status == "rejected"
        if status == "rejected":
            code = int(result.get("http_status") or 401)
            record_rejected_token(self.config, token, code, source="http_probe")
            self._save_active_config()
            self.update_status(rejected_status_text(code, "http_probe"))
        elif status == "rate_limited":
            self.update_status(probe_rate_limited_text(int(max(3, round(float(result.get("retry_after") or 60))))))
        else:
            self.update_status(PROBE_FAILED_STATUS)

    def _watch_network(self):
        """Once: Windows tells when the network is back, so a reconnect need not sit out its wait."""
        if self._network_info is None and QNetworkInformation.loadBackendByFeatures(QNetworkInformation.Feature.Reachability):
            self._network_info = QNetworkInformation.instance()
            self._network_info.reachabilityChanged.connect(self._reachability_changed)

    def _reachability_changed(self, reachability):
        if reachability == QNetworkInformation.Reachability.Online and self.dc_client is not None:
            self.dc_client.network_restored()

    def _start_gateway(self, token, target_channels, watches):
        self.update_status(CONNECTING_STATUS)
        generation = self._generation
        names_cache = self.names
        self._history_cancel = threading.Event()
        # Connect first and buffer events until the chronological history is ready.
        self._loading_history = True
        self.dc_client = DiscordGatewayClient(
            token=token, target_channel_ids=target_channels,
            # Always given: without channels and filter the client would forward every message.
            message_filter=lambda msg, w=watches: match_watch(msg, w) >= 0,
            should_connect=lambda: True,
            on_message_callback=lambda msg: self.bridge.new_signal.emit(dict(msg, _generation=generation)),
            on_status_callback=lambda st: self.bridge.connection_status.emit(generation, st),
            on_event_callback=lambda et, d, g=generation, nc=names_cache: self._gateway_event(et, d, generation=g, names_cache=nc),
            account_id=self.account_profile.account_id,
            diagnostics_path=self.account_profile.diagnostics_path,
            **client_options_from_config(self.config))
        self.dc_client.start()
        self._watch_network()

    def _connection_status(self, generation, text):
        if self._closing or generation != self._generation:
            return
        dropped = '断开' in text or '重连' in text or '等待网络恢复' in text
        if dropped and self._connected and self._fav_watermark is None:
            # Remember where each Favorite channel stood: what arrives after this is "missed".
            self._fav_watermark = self.favorite_watermark()
            # Discord moves sessions every few hours and they come back within seconds: only a
            # connection still down after a while is worth a Windows notification.
            self._tray_drop_timer().start()
        if '已停止自动监听' in text:
            self._monitoring_halted = True
            code = next((c for c, status in AUTH_REJECTED_STATUSES.items() if status == text), None)
            self._auth_rejected = code is not None
            if code is not None:       # remembered across restarts; the hash cannot be used to log in
                record_rejected_token(self.config, self.config.get("token"), code, source="gateway")
                self._save_active_config()
            self._tray_drop_timer().stop()
            self._stop_monitoring()
            self._rebuild_history()
            self.update_status(text)
            return
        self.update_status(text)
        if '🟢' in text:
            self._tray_drop_timer().stop()
            # Names for everything on screen (incl. cards loaded from history before connecting).
            self._request_visible_names()
            if self._history_guard['reason']:
                self._history_ready(generation, self._sync_id, False, self._history_guard['reason'])
                return
            # READY and RESUMED both perform one catch-up, never periodic polling.
            self._loading_history = True
            self._history_ok = False
            self._history_cancel.set()
            self._history_cancel = threading.Event()
            self._sync_id += 1
            self._history_executor.submit(
                self._fetch_history, self.config['token'],
                generation, self._sync_id, self._history_cancel, self._history_guard,
                self.history, self._account_id)
        elif '断开' in text or '重连' in text or '恢复连接' in text or '等待网络恢复' in text:
            self._history_ok = False
            self._loading_history = True
            self._sync_id += 1
            self._history_cancel.set()

    DROP_NOTICE_SECONDS = 20

    def _tray_drop_timer(self) -> QTimer:
        timer = getattr(self, "_drop_notice_timer", None)
        if timer is None:
            timer = self._drop_notice_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(self.DROP_NOTICE_SECONDS * 1000)
            timer.timeout.connect(lambda: self.notify_tray(tr("tray.disconnected_title"),
                                                           tr("tray.disconnected_body")))
        return timer

    def _fetch_history(self, token, generation, sync_id, cancelled, history_guard=None, history_store=None, account_id=None):
        guard = self._history_guard if history_guard is None else history_guard
        store = self.history if history_store is None else history_store
        acct = getattr(self, "_account_id", "") if account_id is None else account_id

        def allowed():
            return not cancelled.is_set() and not guard["reason"]

        success, error = False, guard["reason"]
        try:
            channel_ids = self.get_monitored_channel_ids()

            all_ok = False
            for channel_id in channel_ids:
                if not allowed():
                    break
                ok = store.sync(
                    channel_id,
                    discord_page_fetcher(
                        token,
                        channel_id,
                        allowed,
                        client_options=client_options_from_config(getattr(self, "config", None)),
                        account_id=acct,
                    ),
                    cancelled=lambda: not allowed(),
                    filter_fn=None,
                )
                if not ok:
                    break
            else:
                all_ok = True
            success = all_ok
        except HistorySyncStopped as exc:
            if exc.account_id and acct and exc.account_id != acct:
                return
            error = str(exc) + "；自动补齐已暂停，检查后在设置中保存以重试"
            guard["reason"] = error
        except Exception as exc:
            error = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        if not cancelled.is_set():
            self.bridge.history_ready.emit(generation, sync_id, success, error)

    def _history_ready(self, generation, sync_id, success, error):
        if self._closing or generation != self._generation or sync_id != self._sync_id:
            return
        pending, self._pending_messages = self._pending_messages, []
        by_channel = {}
        for message in pending:                # live messages of the meantime: already announced
            channel_id = str(message.get("channel_id", ""))
            if channel_id:
                by_channel.setdefault(channel_id, []).append(message)
        for channel_id, messages in by_channel.items():
            self.history.save(channel_id, messages, advance=success)

        self._history_ok = success
        self._loading_history = False
        self._rebuild_history(reuse=True)      # the start-up build used the same settings
        self.recover_missed_favorites()

        if error:
            self._set_status_key("status.backfill_paused" if self._history_guard["reason"] else "status.backfill_pending")
            self._status_tip_raw = error
            self.status_text.setToolTip(translate_status(error))
            self._set_notice(error)
            self.connection_notice.show()
            self.recover_btn.show()

    # ---- names / avatars / clearing
    def _gateway_event(self, event_type, data, *, generation=None, names_cache=None):
        """Gateway thread: cache guild/channel names from READY / GUILD_CREATE etc.;
        READY also carries the logged-in account (avatar for the edge tab)."""
        if generation is not None and (self._closing or generation != self._generation):
            return
        target_names = self.names if names_cache is None else names_cache
        if event_type == "READY":
            user = extract_self_user(data)
            if user:
                self.bridge.self_user_ready.emit(user)
        if target_names.update_from_event(event_type, data):
            self.bridge.names_updated.emit()

    def _request_names(self, guild_ids, channel_ids, users=(), role_guild_ids=()):
        """One rate-limited REST lookup per unknown ID (only while connected). users are
        (guild_id, user_id) pairs: /guilds/{g}/members/{u}, falling back to /users/{u};
        role_guild_ids: servers whose role list is needed for <@&role> mentions."""
        token = self.config.get("token", "")
        if not token or self.dc_client is None or self._closing or not self._connected:
            return
        names_cache = self.names
        todo = names_cache.missing(guild_ids, channel_ids, role_guild_ids)
        todo_users = names_cache.missing_users(users)
        if not todo and not todo_users:
            return
        generation = self._generation

        def cancelled():
            return self._closing or generation != self._generation or not self._connected

        fetch = discord_json_fetcher(
            token,
            cancelled=cancelled,
            client_options=client_options_from_config(getattr(self, "config", None)),
        )

        def work():
            changed = False
            for guild_id, user_id in todo_users:      # members first: they label the dropdown
                if cancelled():
                    break
                changed |= names_cache.resolve_user(guild_id, user_id, fetch)
            for kind, key in todo:
                if cancelled():
                    break
                changed |= names_cache.resolve(kind, key, fetch)
            if changed and not cancelled():
                self.bridge.names_updated.emit()
        try:
            self._names_executor.submit(work)
        except RuntimeError:
            pass

    def role_guilds_needed(self, messages) -> list:
        """Servers to fetch roles for: messages with a <@&role> the cache cannot name."""
        out = []
        for message in messages:
            text = message_text(message)
            if not any(not self.names.role_name(r) for r in ROLE_MENTION_RE.findall(text)):
                continue
            guild = self.names.message_guild(message)
            if guild and not self.names.roles_known(guild) and guild not in out:
                out.append(guild)
        return out

    def visible_messages(self) -> list:
        """Messages on screen: list cards + every Favorite channel's messages."""
        messages = [card.message for card in self.signals_container.findChildren(DiscordMessageCard)]
        for channel_id in self.favorites.ids():
            messages += self.favorites.feed(channel_id)
        return messages

    def _request_visible_names(self):
        guild_ids, channel_ids, users = [], [], []
        for watch in active_watches(self.config.get("member_watches")):
            guild_ids.append(watch["guild_id"])
            channel_ids.extend(c.strip() for c in watch["channel_id"].split(","))
            users.extend((watch["guild_id"], m.strip()) for m in watch["members"].split(",") if m.strip().isdigit())
        channel_ids.extend(self.get_monitored_channel_ids())
        for card in self.signals_container.findChildren(DiscordMessageCard):
            guild_ids.append(card.guild_id)
            channel_ids.append(card.channel_id)
        self._request_names(list(dict.fromkeys(guild_ids)), list(dict.fromkeys(channel_ids)), users,
                            self.role_guilds_needed(self.visible_messages()))

    def _names_updated(self):
        if self._closing:
            return
        self.reload_filter_options()
        for card in self.signals_container.findChildren(DiscordMessageCard):
            card.refresh_names()          # text only: no rebuild, no flicker
        # A channel lookup may have revealed the server of a <@&role>: fetch its roles once.
        roles = self.role_guilds_needed(self.visible_messages())
        if roles:
            self._request_names([], [], role_guild_ids=roles)
        self.apply_source_filter()
        self.render_favorites()

    def _avatar_pixmap(self, url):
        if url in self._avatar_pixmaps:
            return self._avatar_pixmaps[url]
        data = self.avatars.get(url)
        if isinstance(data, (bytes, bytearray)):
            pixmap = round_avatar_pixmap(data, DiscordMessageCard.AVATAR_SIZE)
            if not pixmap.isNull():
                self._avatar_pixmaps[url] = pixmap
                return pixmap
        return None

    def _guild_icon_pixmap(self, guild_id):
        """Rounded 16px server icon: downloaded CDN icon, else a coloured tile with the initial."""
        size = DiscordMessageCard.GUILD_ICON_SIZE
        url = self.names.guild_icon_url(guild_id)
        if url:
            if url in self._guild_icons:
                return self._guild_icons[url]
            data = self.avatars.get(url)
            if isinstance(data, (bytes, bytearray)):
                pixmap = rounded_icon_pixmap(data, size)
                if not pixmap.isNull():
                    self._guild_icons[url] = pixmap
                    return pixmap
        name = self.names.guild_name(guild_id)
        key = ("placeholder", guild_id, name)
        if key not in self._guild_icons:
            self._guild_icons[key] = guild_placeholder_pixmap(guild_id, name, size)
        return self._guild_icons[key]

    # ---------------------------------------------------------------- unread + account
    def mark_unread(self, message: dict):
        """+1 per new live message (member, channel group or favourite), counted once."""
        msg_id = str((message or {}).get("id") or "")
        if msg_id:
            if msg_id in self._counted_ids:
                return
            self._counted_ids[msg_id] = True
            if len(self._counted_ids) > 5000:      # forget the oldest ones, never recent ones
                self._counted_ids = dict.fromkeys(list(self._counted_ids)[-2000:])
        self.unread_count += 1
        self.update_edge_label()
        # Live messages only (history never reaches here); cooldown + quiet-hours mute inside.
        # The tone: the favourite channel's own, else the member watch's own, else the global one.
        self.sound.notify(self.config, message=message)

    def mark_all_read(self):
        """一键已读: clear the unread badge only — no message is removed anywhere."""
        self.unread_count = 0
        self.update_edge_label()

    def _self_user_ready(self, user: dict):
        if self._closing:
            return
        self.self_user = dict(user)
        self._self_avatar_url = avatar_url(user, 64)
        self._self_avatar = None
        data = self.avatars.get(self._self_avatar_url)   # cached -> now, else downloads in background
        if isinstance(data, (bytes, bytearray)):
            pixmap = round_avatar_pixmap(bytes(data), 48)
            self._self_avatar = pixmap if not pixmap.isNull() else None
        name = user.get("global_name") or user.get("username") or ""
        self.edge_label.setToolTip(f"{name} · {self.status_text.toolTip()}" if name else self.status_text.toolTip())
        self.update_edge_label()
        self.update_header_identity()

    def _image_downloaded(self, url, ok):
        """Worker thread -> UI thread. Ignored once the window is shutting down."""
        if not self._closing:
            self.bridge.image_ready.emit(url, ok)

    def _image_ready(self, url, ok):
        if not self._closing:
            ImageThumb.notify(url, ok)

    def _avatar_ready(self, url, data):
        if self._closing:
            return
        if url and url == self._self_avatar_url:
            pixmap = round_avatar_pixmap(data, 48)
            if not pixmap.isNull():
                self._self_avatar = pixmap
                self.update_edge_label()
                self.update_header_identity()
        if "/icons/" in url:
            pixmap = rounded_icon_pixmap(data, DiscordMessageCard.GUILD_ICON_SIZE)
            if pixmap.isNull():
                return
            self._guild_icons[url] = pixmap
            for card in self.signals_container.findChildren(DiscordMessageCard):
                if card.guild_id and self.names.guild_icon_url(card.guild_id) == url:
                    card.set_guild_icon(pixmap)
            combo = self.server_filter_combo
            for i in range(1, combo.count()):
                if self.names.guild_icon_url(combo.itemData(i)) == url:
                    combo.setItemIcon(i, QIcon(pixmap))
            return
        pixmap = round_avatar_pixmap(data, DiscordMessageCard.AVATAR_SIZE)
        if pixmap.isNull():
            return
        self._avatar_pixmaps[url] = pixmap
        if "/avatars/" in url or "/embed/avatars/" in url:
            self.refresh_member_combo_icons()
        for card in self.signals_container.findChildren(DiscordMessageCard):
            if card.avatar_url == url:
                card.set_avatar(pixmap)

    def clear_messages(self):
        """Hide everything currently shown; older stored messages stay on disk but are not reloaded."""
        newest = 0
        for card in self.signals_container.findChildren(DiscordMessageCard):
            try:
                newest = max(newest, int(card.message.get("id") or 0))
            except (TypeError, ValueError):
                pass
        if newest:
            self.config["cleared_before_id"] = str(newest)
            save_config(self.config)
        self._rebuild_history()

    def minimize_to_taskbar(self):
        if self._compact:
            self.expand_panel()
        self.showMinimized()

    def _shutdown(self):
        """Disconnect Discord, cancel history work and stop timers (idempotent)."""
        self._closing = True
        bark = getattr(self, "bark", None)
        if bark is not None:
            bark.shutdown()
        for name in ("_hover_timer", "_expand_timer", "_collapse_timer", "market_check_timer"):
            timer = getattr(self, name, None)
            if timer:
                timer.stop()
        for toast in self.toast_stack():
            try:
                toast.close()
            except RuntimeError:
                pass
        if getattr(self, "tray", None) is not None:
            self.tray.hide()          # no ghost icon left in the tray
        self._favorite_toasts = {}
        self._toasts = []
        client = self.dc_client
        self._stop_monitoring()
        if client is not None and getattr(client, "_thread", None) is not None:
            try:
                client._thread.join(timeout=3)
            except Exception:
                pass
        self.images.on_ready = None   # a late download must not emit into a destroyed bridge
        if ImageThumb.cache is self.images:
            ImageThumb.cache = None
        if DiscordMessageCard.avatar_provider == self._avatar_pixmap:
            DiscordMessageCard.avatar_provider = None
        for executor in (self._history_executor, self._names_executor, self.avatars, self.images):
            try:
                if executor is self.avatars or executor is self.images:
                    executor.shutdown()
                else:
                    executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
        self.history.close()

    def quit_app(self):
        self._size_save_timer.stop()
        self.flush_config()
        self.save_window_geometry(force=True)
        self._shutdown()
        self.close()
        app = QApplication.instance()
        if app:
            app.quit()

    def closeEvent(self, event):
        self._size_save_timer.stop()
        self.flush_config()
        self.save_window_geometry(force=True)
        self._shutdown()
        event.accept()
        app = QApplication.instance()
        if app:
            app.quit()


IPC_SERVER_NAME = "discord_channel_monitor_ipc"
# A copy started before the app was renamed: its data folder is still in place and names its server.
OLD_IPC_SERVER_NAME = OLD_DATA_DIR.name.replace("-", "_") + "_ipc" if OLD_DATA_DIR else None

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("DiscordChannelMonitor")
    app.setApplicationDisplayName("Discord Channel Monitor")
    if sys.platform == "win32":
        # Own taskbar identity, so Windows shows our icon instead of python's.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DiscordChannelMonitor.App")
        except Exception:
            pass
    app.setWindowIcon(app_icon())
    app.setFont(ui_font())
    # Exit only through the window's × (quit_app); closing dialogs/toasts must never quit.
    app.setQuitOnLastWindowClosed(False)

    # 1. 单实例检查：尝试连接正在运行的实例
    for name in filter(None, (IPC_SERVER_NAME, OLD_IPC_SERVER_NAME)):
        socket = QLocalSocket()
        socket.connectToServer(name)
        if socket.waitForConnected(400):
            socket.write(b"EXPAND\n")
            socket.waitForBytesWritten(800)
            socket.disconnectFromServer()
            # 已有实例在运行，并已通知其展开，当前二次启动进程直接退出
            sys.exit(0)

    try:
        adopt_old_files()              # before anything opens the settings, history or log
    except OSError as exc:             # never start with empty settings instead
        QMessageBox.critical(None, "Discord Monitor", tr("start.move_failed", error=exc))
        sys.exit(1)
    bootstrap_account_profile(
        legacy_config=CONFIG_PATH,
        data_dir=DATA_DIR,
        accounts_dir=ACCOUNTS_DIR,
        shared_dir=SHARED_DIR,
        active_path=ACTIVE_ACCOUNT_PATH,
    )
    setup_bark_log(BARK_LOG_PATH)

    # 2. 主实例创建本地 IPC 服务
    server = QLocalServer()
    server.removeServer(IPC_SERVER_NAME)
    server.listen(IPC_SERVER_NAME)
    app.aboutToQuit.connect(lambda: server.removeServer(IPC_SERVER_NAME))

    window = DiscordChannelMonitorWindow(defer_start=True)
    window.show()
    QTimer.singleShot(10_000, lambda: full_speed(False))       # app_entry asked for it: the start is over
    # Keep the desktop / project shortcuts on the chosen icon (existing shortcuts only).
    update_shortcut_icons_async(current_icon_ico())

    def handle_ipc_connection():
        client = server.nextPendingConnection()
        if client:
            if client.waitForReadyRead(400):
                _ = bytes(client.readAll())
            client.disconnectFromServer()
            if window._closing or not window.isVisible():
                window._closing = False
                window.show()
                window.start_monitoring()
            window.expand_panel()
            window.bring_to_front()

    server.newConnection.connect(handle_ipc_connection)

    # 3. 全局事件过滤器捕获 ApplicationActivate
    class ActivationFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.ApplicationActivate, QEvent.Type.FileOpen):
                if window._closing or not window.isVisible():
                    window._closing = False
                    window.show()
                    window.start_monitoring()
                window.expand_panel()
                window.bring_to_front()
            return super().eventFilter(obj, event)

    activation_filter = ActivationFilter()
    app.installEventFilter(activation_filter)

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
