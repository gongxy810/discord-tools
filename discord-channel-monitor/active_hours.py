"""Active / quiet hours (US Eastern). The connection stays up all day; this only decides
whether the separate new-message pop-up is shown and what the status bar says."""
from datetime import datetime, time
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DEFAULT_START = "08:00"
DEFAULT_END = "17:00"


def parse_hhmm(value, default):
    try:
        hours, minutes = str(value).strip().split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError):
        hours, minutes = default.split(":")
        return time(int(hours), int(minutes))


def is_active(config: dict, now=None) -> bool:
    """True inside the active window (or always, when the schedule is switched off).
    Windows that cross midnight (e.g. 20:00-04:00) are supported."""
    if not config.get("active_hours_enabled", True):
        return True
    now = (now or datetime.now(ET)).astimezone(ET)
    start = parse_hhmm(config.get("active_start"), DEFAULT_START)
    end = parse_hhmm(config.get("active_end"), DEFAULT_END)
    current = now.time().replace(second=0, microsecond=0)
    if start == end:
        return True
    if start < end:
        return start <= current < end
    return current >= start or current < end


def toasts_allowed(config: dict, now=None) -> bool:
    if is_active(config, now):
        return True
    return not config.get("quiet_hide_toast", True)


def status_label(config: dict, now=None) -> str:
    return "监听中" if is_active(config, now) else "静默监听"


def schedule_text(config: dict, now=None) -> str:
    now = (now or datetime.now(ET)).astimezone(ET)
    clock = f"美东 {now.strftime('%H:%M')} {now.strftime('%Z')}"
    if not config.get("active_hours_enabled", True):
        return f"全天活跃 | {clock}"
    start = parse_hhmm(config.get("active_start"), DEFAULT_START).strftime("%H:%M")
    end = parse_hhmm(config.get("active_end"), DEFAULT_END).strftime("%H:%M")
    phase = "活跃时段" if is_active(config, now) else "休眠时段"
    return f"{phase} {start}–{end} ET | {clock}"
