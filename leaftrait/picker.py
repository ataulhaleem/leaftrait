"""Open the operating system's own "choose folder" window and return the chosen path.

Runs on the machine where LeafTrait runs, so it is meant for local use (browser and app on the
same computer). Needs no extra Python packages: it calls a tool that ships with the system.
"""
from __future__ import annotations

import shutil
import subprocess
import sys

TITLE = "Choose the folder with leaf images"


class PickerUnavailable(RuntimeError):
    pass


def _run(cmd: list[str]) -> str | None:
    """Run a dialog command; return the chosen path, or None if the user cancelled."""
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    path = r.stdout.strip()
    return path or None


def _mac(title: str) -> str | None:
    # 'activate' brings the dialog to the front; it acts on osascript itself, so no permission prompt.
    script = f'activate\nPOSIX path of (choose folder with prompt "{title}")'
    return _run(["osascript", "-e", script])  # cancel -> exit code 1, empty stdout -> None


def _windows(title: str) -> str | None:
    ps = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true};"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        f"$d.Description = '{title}'; $d.ShowNewFolderButton = $false;"
        "if ($d.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) }"
    )
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        raise PickerUnavailable("PowerShell not found")
    return _run([exe, "-NoProfile", "-STA", "-Command", ps])


def _linux(title: str) -> str | None:
    if shutil.which("zenity"):
        return _run(["zenity", "--file-selection", "--directory", f"--title={title}"])
    if shutil.which("kdialog"):
        return _run(["kdialog", "--getexistingdirectory", ".", "--title", title])
    raise PickerUnavailable("neither zenity nor kdialog is installed")


def _tk(title: str) -> str | None:
    code = (
        "import tkinter as tk, tkinter.filedialog as fd;"
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True);"
        f"print(fd.askdirectory(title={title!r}) or '')"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    if r.returncode != 0:
        raise PickerUnavailable("tkinter not available")
    return r.stdout.strip() or None


def pick_folder(title: str = TITLE) -> str | None:
    """Show a native folder dialog. Returns the path, None if cancelled.
    Raises PickerUnavailable when this system has no usable dialog."""
    native = {"darwin": _mac, "win32": _windows}.get(sys.platform, _linux)
    try:
        return native(title)
    except (PickerUnavailable, FileNotFoundError):
        return _tk(title)  # last resort; raises PickerUnavailable if tkinter is missing too
