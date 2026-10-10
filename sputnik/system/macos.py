"""macOS: громкость и плееры (Музыка, Spotify) через AppleScript, приложения из папок Applications."""

import plistlib
import re
import subprocess
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch"]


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
