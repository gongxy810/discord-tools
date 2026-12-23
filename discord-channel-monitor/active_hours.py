"""Active / quiet hours (US Eastern). The connection stays up all day; this only decides
whether the separate new-message pop-up is shown and what the status bar says."""
from datetime import datetime, time
from zoneinfo import ZoneInfo

from i18n import tr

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


def status_key(config: dict, now=None) -> str:
    return "status.listening" if is_active(config, now) else "status.quiet"


def status_label(config: dict, now=None) -> str:
    return tr(status_key(config, now))


def schedule_text(config: dict, now=None) -> str:
    now = (now or datetime.now(ET)).astimezone(ET)
    clock = tr("schedule.clock", time=now.strftime('%H:%M'), zone=now.strftime('%Z'))
    if not config.get("active_hours_enabled", True):
        return tr("schedule.all_day", clock=clock)
    start = parse_hhmm(config.get("active_start"), DEFAULT_START).strftime("%H:%M")
    end = parse_hhmm(config.get("active_end"), DEFAULT_END).strftime("%H:%M")
    phase = tr("schedule.active") if is_active(config, now) else tr("schedule.quiet")
    return f"{phase} {start}–{end} ET | {clock}"


# Session presets offered in Settings:
# (key, start, end); "all_day" switches the active-hours schedule off (= listen all day).
ET_PRESETS = (
    ("all_day", None, None),
    ("regular", "09:25", "16:05"),
    ("extended", "08:00", "17:00"),
)
