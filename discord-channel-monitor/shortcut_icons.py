"""Keep the IconLocation of the app's Windows shortcuts in sync with the chosen icon."""
from __future__ import annotations

import os
import subprocess
import sys
import threading

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
SHORTCUT_NAME = "Discord Monitor.lnk"

# Paths come in through environment variables, so no quoting of user paths is needed.
_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$paths = @((Join-Path $desktop $env:DM_SHORTCUT_NAME), (Join-Path $env:DM_PROJECT_DIR $env:DM_SHORTCUT_NAME))
foreach ($p in $paths) {
    if (Test-Path -LiteralPath $p) {
        $lnk = $shell.CreateShortcut($p)
        $lnk.IconLocation = "$($env:DM_ICON_PATH),0"
        $lnk.Save()
        Write-Output $p
    }
}
"""


def update_shortcut_icons(ico_path: str, project_dir: str = PROJECT_DIR) -> list[str]:
    """Point the desktop and project-root shortcuts at ico_path. Returns updated paths.

    Only existing shortcuts are touched; nothing is created or deleted.
    """
    if sys.platform != "win32" or not os.path.exists(ico_path):
        return []
    env = dict(os.environ, DM_ICON_PATH=os.path.abspath(ico_path), DM_PROJECT_DIR=project_dir,
               DM_SHORTCUT_NAME=SHORTCUT_NAME)
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-Command", _PS_SCRIPT],
            env=env, capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def update_shortcut_icons_async(ico_path: str):
    """Fire-and-forget variant for the UI thread."""
    threading.Thread(target=update_shortcut_icons, args=(ico_path,), daemon=True,
                     name="shortcut-icons").start()
