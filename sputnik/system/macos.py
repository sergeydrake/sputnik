"""macOS: громкость и плееры (Музыка, Spotify) через AppleScript, приложения из папок Applications,
окна — через System Events (нужно разрешение «Универсальный доступ»), система — pmset."""

import os
import plistlib
import re
import subprocess
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch",
           "user_dir", "open_path", "windows", "window_do", "show_desktop", "lock_screen", "suspend", "power",
           "battery", "clipboard_get", "clipboard_set", "paste"]


def documents_dir() -> Path:
    return Path.home() / "Documents"


def _osa(script: str) -> str:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10,
                          check=True).stdout.strip()


# --- громкость ---

def volume_get() -> tuple[int, bool]:
    level = _osa("output volume of (get volume settings)")
    muted = _osa("output muted of (get volume settings)")
    return int(level) if level.isdigit() else 0, muted == "true"


def volume_set(level: int):
    _osa(f"set volume output volume {max(0, min(int(level), 100))}")


def volume_step(delta: int):
    level, _ = volume_get()
    volume_set(level + delta)


def volume_mute(muted: bool):
    _osa(f"set volume output muted {'true' if muted else 'false'}")


# --- музыка: приложения «Музыка» и Spotify (браузеры AppleScript не управляются) ---

_PLAYERS = ("Spotify", "Music")
_STATES = {"playing": "играет", "paused": "на паузе", "stopped": "остановлено"}


def _running(app: str) -> bool:
    return _osa(f'application "{app}" is running') == "true"


def media(action: str) -> str | None:
    running = [p for p in _PLAYERS if _running(p)]
    if not running:
        return None
    # сначала тот, что играет
    player = next((p for p in running if _osa(f'tell application "{p}" to player state as string') == "playing"),
                  running[0])
    command = {"play": "play", "pause": "pause", "toggle": "playpause", "next": "next track",
               "previous": "previous track"}.get(action)
    if command:
        _osa(f'tell application "{player}" to {command}')
    state = _osa(f'tell application "{player}" to player state as string')
    try:
        track = _osa(f'tell application "{player}" to (artist of current track) & " — " & (name of current track)')
    except subprocess.CalledProcessError:
        track = "без названия"
    name = "Музыка" if player == "Music" else player
    return f"{name}: {_STATES.get(state, state)}, {track}"


# --- приложения ---

_APP_DIRS = [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
             Path("/System/Applications/Utilities"), Path.home() / "Applications"]


def _localized_names(app: Path) -> list[str]:
    """Русские названия: InfoPlist.loctable (macOS 13+) или ru.lproj/InfoPlist.strings."""
    res = app / "Contents" / "Resources"
    names = []
    try:
        table = plistlib.loads((res / "InfoPlist.loctable").read_bytes())
        ru = table.get("ru") or {}
        names += [ru.get("CFBundleDisplayName"), ru.get("CFBundleName")]
    except (OSError, plistlib.InvalidFileException, ValueError, AttributeError):
        pass
    strings = res / "ru.lproj" / "InfoPlist.strings"
    try:
        raw = strings.read_bytes()
        try:
            data = plistlib.loads(raw)  # бинарный plist
            names += [data.get("CFBundleDisplayName"), data.get("CFBundleName")]
        except (plistlib.InvalidFileException, ValueError):
            text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
            names += re.findall(r'CFBundle(?:Display)?Name\s*=\s*"([^"]+)"', text)
    except OSError:
        pass
    return [n for n in names if isinstance(n, str)]


def apps() -> dict[str, list[str]]:
    found = {}
    for folder in _APP_DIRS:
        for app in folder.glob("*.app") if folder.exists() else []:
            names = [app.stem] + _localized_names(app)
            found[str(app)] = list(dict.fromkeys(n.strip().lower() for n in names if n.strip()))
    return found


def launch(app_id: str):
    subprocess.Popen(["open", "-a", app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --- папки ---

_DIRS = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "music": "Music",
         "pictures": "Pictures", "videos": "Movies"}


def user_dir(kind: str) -> Path:
    return Path.home() / _DIRS[kind] if kind in _DIRS else Path.home()


def open_path(target: str):
    subprocess.Popen(["open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --- окна: на macOS окна принадлежат приложениям, поэтому работаем с приложениями ---

_ACCESS = ("Нет разрешения управлять окнами: «Системные настройки» → «Конфиденциальность и безопасность» → "
           "«Универсальный доступ» — включите там Спутника (или Терминал)")


def _osa_ui(script: str) -> str:
    try:
        return _osa(script)
    except subprocess.CalledProcessError as e:
        if "-1719" in (e.stderr or "") or "-25211" in (e.stderr or "") or "assistive" in (e.stderr or ""):
            raise RuntimeError(_ACCESS) from None
        raise


def windows() -> list[dict]:
    """Видимые приложения с окнами; id — имя процесса. Первым — активное."""
    out = _osa_ui('tell application "System Events" to get {name, frontmost} of '
                  '(every process whose background only is false and visible is true)')
    parts = [p.strip() for p in out.split(",")]
    half = len(parts) // 2
    names, front = parts[:half], parts[half:]
    found = [{"id": n, "title": n, "app": n, "pid": 0, "active": f == "true"} for n, f in zip(names, front)]
    return sorted(found, key=lambda w: not w["active"])


def window_do(wid: str, action: str):
    proc = f'process "{wid}"'
    if action == "activate":
        _osa(f'tell application "System Events" to set frontmost of {proc} to true')
    elif action == "minimize":
        _osa_ui(f'tell application "System Events" to tell {proc} to '
                f'set value of attribute "AXMinimized" of window 1 to true')
    elif action == "maximize":
        _osa_ui(f'tell application "System Events" to tell {proc} to '
                f'set value of attribute "AXFullScreen" of window 1 to true')
    elif action == "restore":
        _osa_ui(f'tell application "System Events" to tell {proc} to '
                f'set value of attribute "AXFullScreen" of window 1 to false')
    elif action == "close":
        _osa_ui(f'tell application "System Events" to tell {proc} to click button 1 of window 1')
    else:
        raise ValueError(action)


def show_desktop(show: bool = True):
    _osa_ui('tell application "System Events" to set visible of '
            '(every process whose visible is true and frontmost is false) to false')


# --- система ---

def lock_screen():
    subprocess.run(["pmset", "displaysleepnow"], check=True, timeout=5)


def suspend():
    subprocess.run(["pmset", "sleepnow"], check=True, timeout=5)


def power(action: str):
    _osa(f'tell application "System Events" to {"shut down" if action == "shutdown" else "restart"}')


def battery() -> tuple[int, bool] | None:
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
    m = re.search(r"(\d+)%;\s*(\w+)", out)
    if not m:
        return None
    return int(m.group(1)), m.group(2) in ("charging", "charged") or "AC Power" in out


# --- буфер обмена ---

def clipboard_get() -> str:
    env = {**os.environ, "LANG": "en_US.UTF-8"}  # иначе pbpaste отдаёт не UTF-8
    return subprocess.run(["pbpaste"], capture_output=True, timeout=5, env=env).stdout.decode("utf-8", "replace")


def clipboard_set(text: str):
    env = {**os.environ, "LANG": "en_US.UTF-8"}
    subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=5, env=env, check=True)


def paste(terminal: bool = False):
    """⌘V в активном окне (нужно разрешение «Универсальный доступ»)."""
    _osa_ui('tell application "System Events" to keystroke "v" using command down')
