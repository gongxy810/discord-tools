"""Open a Discord message: the Windows desktop app first, the web page when that is not possible.
Everything that touches the OS (registry, file system, ShellExecute, browser) is injectable, so the
policy can be tested without launching anything."""
import glob
import os
import subprocess
import sys
import webbrowser

from message_links import message_link, web_message_link


def protocol_registered() -> bool:
    """True when Windows has a handler for discord:// (the desktop app is installed)."""
    if sys.platform != "win32":
        return False
    import winreg
    for root in (winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        sub = r"discord\shell\open\command" if root == winreg.HKEY_CLASSES_ROOT else r"Software\Classes\discord\shell\open\command"
        try:
            with winreg.OpenKey(root, sub):
                return True
        except OSError:
            continue
    return False


def find_discord_exe(env=None, globber=glob.glob, exists=os.path.exists) -> str:
    """Newest installed Discord.exe (per-user app-* folder, or Program Files); "" if none."""
    env = os.environ if env is None else env
    found = []
    local = env.get("LOCALAPPDATA", "")
    if local:
        found += sorted(globber(os.path.join(local, "Discord", "app-*", "Discord.exe")), reverse=True)
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = env.get(key, "")
        if base:
            found.append(os.path.join(base, "Discord", "Discord.exe"))
    return next((p for p in found if exists(p)), "")


def open_in_desktop_app(link: str, *, registered=protocol_registered, startfile=None, popen=subprocess.Popen,
                        find_exe=find_discord_exe) -> bool:
    """Hand `discord://-/channels/...` to the desktop app. False = not installed or the launch failed."""
    if sys.platform != "win32" or not link:
        return False
    startfile = startfile or getattr(os, "startfile", None)
    try:
        if registered() and startfile is not None:
            startfile(link)
            return True
    except OSError:
        pass
    exe = find_exe()                       # protocol missing / broken: ask the executable directly
    if exe:
        try:
            popen([exe, "--url", "--", link])
            return True
        except OSError:
            pass
    return False


def open_message(message: dict, *, app_opener=open_in_desktop_app, browser=None) -> bool:
    """Desktop app first; any failure falls back to https://discord.com/channels/... in the browser.
    False only when the message has no ids to build a link from."""
    browser = browser or webbrowser.open
    app_link, web_link = message_link(message), web_message_link(message)
    if not app_link:
        return False
    try:
        if app_opener(app_link):
            return True
    except Exception:
        pass
    try:
        return bool(browser(web_link))
    except Exception:
        return False
