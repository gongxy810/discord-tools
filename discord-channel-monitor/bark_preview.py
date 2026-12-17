"""Virtual Bark notification for the Settings dialog: what a push would look like on the phone.

Purely local. It shows the payload built by the same code as a real push, but owns no
notifier, needs no device key and downloads nothing (avatars are drawn as an initial).
"""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from bark_notifier import PUBLIC_ICONS, build_payload
from glass import app_icon_pixmap
from i18n import tr

# Made-up servers, channels, people and ids.
SERVERS = {"1": "Northwind Options", "2": "Harbor Traders"}
CHANNELS = {"11": "alpha-options", "12": "general-chat", "21": "swing-ideas"}


class DemoNames:
    """The part of NameCache that message formatting needs."""

    @staticmethod
    def guild_label(guild_id):
        return SERVERS.get(str(guild_id), str(guild_id))

    @staticmethod
    def channel_name(channel_id):
        return CHANNELS.get(str(channel_id), "")

    def channel_label(self, channel_id):
        return f"#{self.channel_name(channel_id) or channel_id}"

    @staticmethod
    def user_name(_user_id):
        return ""

    @staticmethod
    def user_avatar_url(_user_id, _size=64):
        return ""

    @staticmethod
    def role_name(_role_id):
        return ""


def _message(number, guild, channel, author, text, avatar="demo", **extra):
    person = {"id": str(number), "username": author.lower(), "global_name": author}
    if avatar is not False:                   # False: the message carries no avatar field at all
        person["avatar"] = avatar
    return dict({"id": str(number), "guild_id": guild, "channel_id": channel, "content": text,
                 "timestamp": "2026-01-02T15:04:05+00:00", "author": person, "embeds": []}, **extra)


# key -> (from a Favorite channel?, message)
SCENARIOS = {
    "fav_message": (True, _message(101, "1", "11", "Alex", "Watching SPX 7000 today, no trade yet")),
    "fav_entry": (True, _message(102, "1", "11", "Alex", "BTO SPX 7000c @ 2.10, small size")),
    "member_entry": (False, _message(103, "1", "12", "Maya", "BTO QQQ 520c @ 1.25, stop below 0.90",
                                     member={"avatar": "demo"})),
    "member_trim": (False, _message(104, "2", "21", "Sam", "Trimmed half of NVDA 140c @ 3.20, letting the rest go")),
    "member_stop": (False, _message(105, "2", "21", "Sam", "Stopped out of NVDA 140c, flat for the day")),
    "member_keyword": (False, _message(106, "1", "12", "Maya", "TP 1 is close, watch the level", avatar=None)),
    "bot_embed": (True, _message(107, "1", "11", "Alert Bot", "", avatar=None, webhook_id="9", embeds=[
        {"title": "ENTRY", "description": "IWM 225c @ 0.95",
         "author": {"name": "Alert Bot", "icon_url": "https://example.com/bot.png"}}])),
    "no_avatar": (True, _message(108, "1", "11", "Jordan", "BTO TSLA 250p @ 4.00", avatar=False)),
}


def icon_source(payload: dict, cfg: dict, avatar: str) -> str:
    """Which rule picked the payload's icon: custom / server / global / embed / default / app / none."""
    icon = payload.get("icon", "")
    if not icon:
        return "none"
    if icon == str(cfg.get("bark_icon") or "").strip():
        return "custom"
    if icon == avatar:
        if not icon.startswith("https://cdn.discordapp.com/"):
            return "embed"
        return "server" if "/guilds/" in icon else "default" if "/embed/" in icon else "global"
    return "app" if icon in PUBLIC_ICONS.values() else "none"


def icon_pixmap(source: str, author: str, app_icon: str, size: int) -> QPixmap:
    """Local stand-in for the push icon: the real app icon, else a coloured tile with a letter."""
    scale = 2
    side = size * scale
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if source == "app":
        painter.drawPixmap(0, 0, app_icon_pixmap(side, app_icon))
    else:
        colour = {"custom": "#8B5CF6", "embed": "#F59E0B", "default": "#5865F2", "none": "#EF4444"}.get(source, "#0EA5E9")
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, side, side), side * 0.23, side * 0.23)
        painter.fillPath(path, QColor(colour))
        painter.setPen(QColor("#FFFFFF"))
        font = painter.font()
        font.setPixelSize(int(side * 0.5))
        font.setBold(True)
        painter.setFont(font)
        letter = {"custom": "★", "none": "B"}.get(source) or (author.strip()[:1] or "?").upper()
        painter.drawText(QRectF(0, 0, side, side), Qt.AlignmentFlag.AlignCenter, letter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


class BarkPreview(QFrame):
    """Scenario picker + notification card + delivery details. Call `refresh()` after any change.

    get_config()                          the unsaved form values (no device key needed)
    build(message, cfg, names, favorite)  -> (title, body, link, avatar) or None when the
                                          current keyword rules would not push the message"""
    ICON_SIZE = 38
    DETAILS = ("group", "sound", "level", "ttl", "icon", "link")

    def __init__(self, get_config, build, theme="dark", parent=None):
        super().__init__(parent)
        self._get_config, self._build, self.theme = get_config, build, theme
        self.payload = {}
        self.source = "none"
        self.setObjectName("BarkPreview")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.scenario_combo = QComboBox()
        for key in SCENARIOS:
            self.scenario_combo.addItem(tr(f"bark.demo.{key}"), key)
        self.scenario_combo.currentIndexChanged.connect(self.refresh)
        layout.addWidget(self.scenario_combo)

        self.card = QFrame()
        self.card.setObjectName("BarkCard")
        card = QHBoxLayout(self.card)
        card.setContentsMargins(12, 10, 12, 10)
        card.setSpacing(10)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(self.ICON_SIZE, self.ICON_SIZE)
        card.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.level_label, self.now_label = QLabel(), QLabel()
        self.title_label, self.body_label = QLabel(), QLabel()
        top = QHBoxLayout()
        top.addWidget(self.level_label, 1)
        top.addWidget(self.now_label)
        text.addLayout(top)
        text.addWidget(self.title_label)
        text.addWidget(self.body_label)
        card.addLayout(text, 1)
        layout.addWidget(self.card)

        grid = QGridLayout()
        grid.setContentsMargins(4, 0, 4, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(1, 1)
        self.names, self.values = {}, {}
        for row, key in enumerate(self.DETAILS):
            self.names[key], self.values[key] = QLabel(), QLabel()
            grid.addWidget(self.names[key], row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(self.values[key], row, 1)
        layout.addLayout(grid)
        self.note_label = QLabel()
        layout.addWidget(self.note_label)
        # User text is never treated as HTML, and long words cannot widen the dialog.
        for label in (self.title_label, self.body_label, self.note_label, *self.values.values()):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_theme(theme)

    def set_theme(self, theme):
        self.theme = theme
        dark = theme != "light"
        fill, edge = ("rgba(30, 41, 59, 205)", "rgba(255, 255, 255, 40)") if dark else \
                     ("rgba(255, 255, 255, 225)", "rgba(15, 23, 42, 35)")
        ink, muted = ("#F8FAFC", "#94A3B8") if dark else ("#0F172A", "#64748B")
        self.setStyleSheet("QFrame#BarkPreview { background: transparent; border: none; }"
                           f"QFrame#BarkCard {{ background: {fill}; border: 1px solid {edge}; border-radius: 16px; }}")
        plain = "background: transparent; border: none;"
        self.icon_label.setStyleSheet(plain)
        self.title_label.setStyleSheet(f"{plain} color: {ink}; font-size: 13px; font-weight: 600;")
        self.body_label.setStyleSheet(f"{plain} color: {ink}; font-size: 12px;")
        self.level_label.setStyleSheet(f"{plain} color: {muted}; font-size: 10px; font-weight: 600;")
        for label in (self.now_label, self.note_label, *self.names.values()):
            label.setStyleSheet(f"{plain} color: {muted}; font-size: 11px;")
        for label in self.values.values():
            label.setStyleSheet(f"{plain} color: {ink}; font-size: 11px;")
        self.refresh()

    def retranslate(self):
        for i in range(self.scenario_combo.count()):
            self.scenario_combo.setItemText(i, tr(f"bark.demo.{self.scenario_combo.itemData(i)}"))
        self.refresh()

    def refresh(self, *_):
        cfg = self._get_config()
        favorite, message = SCENARIOS[self.scenario_combo.currentData()]
        alert = self._build(message, cfg, DemoNames(), favorite)
        self.card.setVisible(alert is not None)
        for label in (*self.names.values(), *self.values.values()):
            label.setVisible(alert is not None)
        if alert is None:
            self.payload, self.source = {}, "none"
            self.note_label.setText(tr("bark.preview.not_pushed"))
            return
        title, body, link, avatar = alert
        self.payload = payload = build_payload(cfg, title, body, link, avatar)
        self.source = icon_source(payload, cfg, avatar)
        self.icon_label.setPixmap(icon_pixmap(self.source, message["author"]["global_name"],
                                              cfg.get("app_icon"), self.ICON_SIZE))
        level = payload["level"]
        self.level_label.setText("" if level in ("active", "passive") else tr(f"settings.bark_level.{level}").upper())
        self.now_label.setText(tr("bark.preview.now"))
        self.title_label.setText(payload["title"])
        self.body_label.setText(payload["body"])
        ttl = payload.get("ttl")
        details = {"group": payload["group"], "sound": payload["sound"], "level": tr(f"settings.bark_level.{level}"),
                   "ttl": f"{ttl} s" if ttl else tr("settings.bark_ttl_never"),
                   "icon": tr(f"bark.icon.{self.source}"), "link": payload.get("url", "-")}
        for key, value in details.items():
            self.names[key].setText(tr(f"bark.preview.{key}"))
            self.values[key].setText(value)
        self.values["icon"].setToolTip(payload.get("icon", ""))
        self.note_label.setText(tr("bark.preview.note") + ("" if cfg.get("bark_enabled") else " " + tr("bark.preview.off")))
