"""Linux (GNOME, PipeWire): громкость через wpctl, плееры через MPRIS (gdbus), приложения из .desktop."""

import configparser
import gettext
import re
import subprocess
import time
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch"]


def documents_dir() -> Path:
    """Папка «Документы» пользователя (у XDG она может называться по-разному)."""
    try:
        out = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=2).stdout.strip()
        if out and out != str(Path.home()):
            return Path(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Документы"


# --- громкость ---

SINK = "@DEFAULT_AUDIO_SINK@"


def _wpctl(*args: str) -> str:
    return subprocess.run(["wpctl", *args], capture_output=True, text=True, timeout=5, check=True).stdout


def volume_get() -> tuple[int, bool]:
    out = _wpctl("get-volume", SINK)  # «Volume: 0.66 [MUTED]»
    return round(float(re.search(r"[\d.]+", out).group()) * 100), "MUTED" in out


def volume_set(level: int):
    _wpctl("set-volume", SINK, f"{level}%")


def volume_step(delta: int):
    _wpctl("set-volume", "-l", "1.0", SINK, f"{abs(delta)}%{'+' if delta > 0 else '-'}")


def volume_mute(muted: bool):
    _wpctl("set-mute", SINK, "1" if muted else "0")


# --- музыка и видео (любой плеер с MPRIS: браузер, Rhythmbox, VLC, Spotify…) ---

def _gdbus(*args: str) -> str:
    return subprocess.run(["gdbus", "call", "--session", *args], capture_output=True, text=True,
                          timeout=5, check=True).stdout


def _players() -> list[str]:
    out = _gdbus("--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus",
                 "--method", "org.freedesktop.DBus.ListNames")
    return re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out)


def _player_prop(player: str, prop: str) -> str:
    return _gdbus("--dest", player, "--object-path", "/org/mpris/MediaPlayer2", "--method",
                  "org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player", prop)


def _active_player() -> str | None:
    """Сначала тот, что играет, потом тот, что на паузе, — так «пауза» и «дальше» попадают куда нужно."""
    players = _players()
    for wanted in ("Playing", "Paused"):
        for p in players:
            try:
                if wanted in _player_prop(p, "PlaybackStatus"):
                    return p
            except subprocess.CalledProcessError:
                continue
    return players[0] if players else None


def _now_playing(player: str) -> str:
    meta = _player_prop(player, "Metadata")
    title = re.search(r"'xesam:title': <'([^']*)'>", meta)
    artist = re.search(r"'xesam:artist': <\['([^']*)'", meta)
    return " — ".join(x.group(1) for x in (artist, title) if x and x.group(1)) or "без названия"


def media(action: str) -> str | None:
    player = _active_player()
    if not player:
        return None
    if action != "status":
        method = {"play": "Play", "pause": "Pause", "toggle": "PlayPause",
                  "next": "Next", "previous": "Previous"}[action]
        _gdbus("--dest", player, "--object-path", "/org/mpris/MediaPlayer2",
               "--method", f"org.mpris.MediaPlayer2.Player.{method}")
        time.sleep(0.5)  # плеер обновляет статус и трек не мгновенно
    status = re.search(r"'(\w+)'", _player_prop(player, "PlaybackStatus")).group(1)
    state = {"Playing": "играет", "Paused": "на паузе", "Stopped": "остановлено"}.get(status, status)
    return f"{player.split('.')[3]}: {state}, {_now_playing(player)}"


# --- приложения ---

_APP_DIRS = [Path("/usr/share/applications"), Path("/var/lib/snapd/desktop/applications"),
             Path("/var/lib/flatpak/exports/share/applications"),
             Path.home() / ".local/share/applications",
             Path.home() / ".local/share/flatpak/exports/share/applications"]


def apps() -> dict[str, list[str]]:
    """Установленные приложения: id .desktop-файла → названия (английское, русское, общее)."""
    found = {}
    for folder in _APP_DIRS:
        for f in folder.glob("*.desktop") if folder.exists() else []:
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                entry = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if (entry.get("Type") != "Application" or entry.get("NoDisplay", "").lower() == "true"
                    or entry.get("Exec", "").startswith("/usr/bin/false")):
                continue
            names = [entry.get(k) for k in ("Name", "Name[ru]", "GenericName[ru]", "GenericName")]
            names += (entry.get("Keywords[ru]", "") + ";" + entry.get("Keywords", "")).split(";")
            # Приложения GNOME хранят русские названия не в .desktop, а в переводах gettext.
            domain = entry.get("X-GNOME-Gettext-Domain") or entry.get("X-Ubuntu-Gettext-Domain")
            if domain:
                tr = gettext.translation(domain, languages=["ru"], fallback=True)
                names += [tr.gettext(n) for n in names[:4] if n]
            names.append(re.sub(r"[._-]+", " ", f.stem))  # id: «org.gnome.Calculator», «yandex-browser»
            found[f.stem] = list(dict.fromkeys(n.strip().lower() for n in names if n and n.strip()))
    return found


def launch(app_id: str):
    subprocess.Popen(["gtk-launch", app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
