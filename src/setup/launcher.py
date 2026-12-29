"""How she is started by somebody who does not use a terminal.

Three things are written, and `bea --install-launcher` writes them again:

- `data/launcher/`, a small script that starts her with the dashboard, opens the
  browser on it, and starts her again when the dashboard asks for a restart. It
  is not part of the repository on purpose: an update replaces the files of the
  repository, and a script that is replaced while it runs is read from the
  middle of another one;
- an icon where this system keeps its applications;
- a `bea` command that works from any folder.

The loop is a script and not python because of windows, where nothing that runs
from her environment may be running while `uv` replaces it.
"""

import os
import shlex
import stat
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from src.setup import toolchain
from src.utils.logger import get_logger

logger = get_logger("bea.setup.launcher")

ROOT = toolchain.ROOT
NAME = "Bea"
# what she exits with when she is to be started again (EX_TEMPFAIL, unused elsewhere)
RESTART = 75
FLAG = "BEA_LAUNCHER"
# set, with the one above, by the desktop app
APP_FLAG = "BEA_APP"

ICONS = "src/web/frontend/public"


def started_by_it() -> bool:
    return os.environ.get(FLAG) == "1"


def inside_the_app() -> bool:
    return os.environ.get(APP_FLAG) == "1"


# --- what the scripts say ----------------------------------------------------


def posix_script(uv: str, root: Path) -> str:
    return f"""#!/bin/sh
# written by `bea --install-launcher`
cd {shlex.quote(str(root))} || exit 1
export {FLAG}=1
while :; do
  {shlex.quote(uv)} run --quiet bea "$@"
  code=$?
  [ "$code" -eq {RESTART} ] || exit "$code"
done
"""


def windows_script(uv: str, root: Path) -> str:
    # percent signs are doubled: a folder may hold one, and cmd would expand it
    where, program = str(root).replace("%", "%%"), uv.replace("%", "%%")
    return "\r\n".join((
        "@echo off",
        "rem written by `bea --install-launcher`",
        "chcp 65001 >nul",
        f"title {NAME}",
        f'cd /d "{where}" || exit /b 1',
        f"set {FLAG}=1",
        ":again",
        f'"{program}" run --quiet bea %*',
        f"if %errorlevel%=={RESTART} goto again",
        "if %errorlevel% neq 0 if \"%~2\"==\"--open\" pause",
        "exit /b %errorlevel%",
        "",
    ))


def desktop_entry(script: Path, icon: Path) -> str:
    def quoted(path: Path) -> str:
        # the desktop entry format's own escaping, on top of its own quoting
        text = str(path)
        for char in ("\\", '"', "`", "$"):
            text = text.replace(char, "\\" + char)
        return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'

    return "\n".join((
        "[Desktop Entry]",
        "Type=Application",
        f"Name={NAME}",
        "Comment=Talk to Bea",
        f"Exec={quoted(script)} --web --open",
        f"Icon={icon}",
        "Terminal=false",
        "Categories=Utility;",
        "StartupNotify=false",
        "",
    ))


# --- putting them there ------------------------------------------------------


def _write(path: Path, text: str, executable: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    if executable and os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def script_path(root: Optional[Path] = None) -> Path:
    return (root or ROOT) / "data" / "launcher" / ("bea.cmd" if os.name == "nt" else "bea")


def _write_script(uv: str, root: Path) -> Path:
    text = windows_script(uv, root) if os.name == "nt" else posix_script(uv, root)
    return _write(script_path(root), text, executable=True)


def _command(script: Path) -> Optional[Path]:
    """`bea`, from any folder, next to the uv command people already have on their PATH."""
    folder = Path.home() / ".local" / "bin"
    target = folder / script.name
    if target.exists() and not _ours(target):
        # another program called bea, or somebody's own script: not ours to replace
        return None
    if os.name == "nt":
        inner = str(script).replace("%", "%%")
        return _write(target, f'@rem written by `bea --install-launcher`\r\n@call "{inner}" %*\r\n')
    return _write(target, "#!/bin/sh\n# written by `bea --install-launcher`\n"
                          f'exec {shlex.quote(str(script))} "$@"\n', executable=True)


def _ours(path: Path) -> bool:
    try:
        return "bea --install-launcher" in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def _icon_for_linux(root: Path, script: Path) -> List[Path]:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    entry = desktop_entry(script, root / ICONS / "bea.png")
    made = [_write(data / "applications" / "projectbea.desktop", entry, executable=True)]
    desktop = _linux_desktop()
    if desktop is not None:
        copy = _write(desktop / "projectbea.desktop", entry, executable=True)
        # gnome shows a file from elsewhere as a text file until it is trusted
        try:
            subprocess.run(["gio", "set", str(copy), "metadata::trusted", "true"],
                           capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        made.append(copy)
    return made


def _linux_desktop() -> Optional[Path]:
    """The desktop folder under the name this language gave it, if there is one."""
    try:
        said = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    folder = Path(said) if said else None
    # without a desktop the tool answers with the home folder itself
    return folder if folder and folder.is_dir() and folder != Path.home() else None


def _icon_for_mac(root: Path, script: Path) -> List[Path]:
    """An application that opens her in a Terminal window, which is what closes her too."""
    app = Path.home() / "Applications" / f"{NAME}.app"
    contents = app / "Contents"
    window = _write(script.with_name("Bea.command"), "#!/bin/sh\nclear\n"
                    f"exec {shlex.quote(str(script))} --web --open\n", executable=True)
    _write(contents / "MacOS" / NAME, f"#!/bin/sh\nexec open {shlex.quote(str(window))}\n",
           executable=True)
    _write(contents / "Info.plist", f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>{NAME}</string>
<key>CFBundleIdentifier</key><string>dev.emqnuele.projectbea</string>
<key>CFBundleExecutable</key><string>{NAME}</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>{NAME}</string>
</dict></plist>
""")
    icon = root / ICONS / "bea.png"
    if icon.is_file():
        target = contents / "Resources" / f"{NAME}.icns"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["sips", "-s", "format", "icns", str(icon), "--out", str(target)],
                           capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    desktop = Path.home() / "Desktop" / NAME
    if desktop.parent.is_dir() and not desktop.exists() and not desktop.is_symlink():
        try:
            desktop.symlink_to(app)
            return [app, desktop]
        except OSError:
            pass
    return [app]


def _icon_for_windows(root: Path, script: Path) -> List[Path]:
    """Shortcuts, made by the one thing on windows that knows how."""
    code = """
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  if (-not $folder) { continue }
  $path = Join-Path $folder ($env:BEA_NAME + '.lnk')
  $link = $shell.CreateShortcut($path)
  $link.TargetPath = $env:BEA_SCRIPT
  $link.Arguments = '--web --open'
  $link.WorkingDirectory = $env:BEA_ROOT
  $link.IconLocation = $env:BEA_ICON
  $link.Description = 'Talk to Bea'
  $link.Save()
  [Console]::OutputEncoding = [Text.Encoding]::UTF8
  Write-Output $path
}
"""
    env = {**os.environ, "BEA_NAME": NAME, "BEA_SCRIPT": str(script), "BEA_ROOT": str(root),
           "BEA_ICON": str(root / ICONS / "bea.ico")}
    try:
        said = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning(f"The shortcuts could not be made: {e}")
        return []
    if said.returncode != 0:
        logger.warning(f"The shortcuts could not be made: {said.stderr.strip()[-300:]}")
    return [Path(line.strip()) for line in said.stdout.splitlines() if line.strip()]


def install(root: Optional[Path] = None) -> List[Path]:
    """Writes all of it. Returns the icons, for whoever is telling the owner where to look."""
    root = (root or ROOT).resolve()
    uv = toolchain.uv()
    if uv is None:
        logger.error("uv is not on this machine, so there is nothing to start her with.")
        return []
    script = _write_script(uv, root)
    try:
        if _command(script) is None:
            logger.warning(f"There is already a program called bea in {Path.home() / '.local' / 'bin'}; "
                           "it was left alone.")
    except OSError as e:
        logger.warning(f"The `bea` command could not be written: {e}")
    make = {"win32": _icon_for_windows, "darwin": _icon_for_mac}.get(sys.platform, _icon_for_linux)
    try:
        return make(root, script)
    except OSError as e:
        logger.warning(f"The icon could not be made: {e}")
        return []


def restart_command(argv: List[str]) -> Optional[List[str]]:
    """How this very process could be started again, when no launcher is waiting to do it.

    Not on windows: replacing a process there means a new one, which returns the
    console to the shell while she goes on writing over it.
    """
    program = toolchain.uv()
    if os.name == "nt" or program is None:
        return None
    return [program, "run", "--quiet", "bea", *argv]
