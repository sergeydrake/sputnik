"""Linux (GNOME, PipeWire): громкость через wpctl, плееры через MPRIS (gdbus), приложения из .desktop,
окна — через X11 (python-xlib, протокол EWMH), система — loginctl/systemctl."""

import configparser
import gettext
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch",
           "user_dir", "open_path", "windows", "window_do", "show_desktop", "lock_screen", "suspend", "power",
           "battery", "clipboard_get", "clipboard_set", "paste"]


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


# --- папки ---

_XDG = {"home": None, "desktop": "DESKTOP", "documents": "DOCUMENTS", "downloads": "DOWNLOAD", "music": "MUSIC",
        "pictures": "PICTURES", "videos": "VIDEOS"}


def user_dir(kind: str) -> Path:
    """Папка пользователя по названию: home, desktop, documents, downloads, music, pictures, videos."""
    if not _XDG.get(kind):
        return Path.home()
    try:
        out = subprocess.run(["xdg-user-dir", _XDG[kind]], capture_output=True, text=True, timeout=2).stdout.strip()
        if out:
            return Path(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home()


def _desktop_entry(app_id: str):
    for folder in _APP_DIRS:
        f = folder / app_id
        if f.exists():
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                return cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                return None
    return None


def _works(entry) -> bool:
    exe = (entry.get("Exec", "").split() or [""])[0] if entry else ""
    return bool(exe) and not exe.endswith("/false") and (Path(exe).exists() or shutil.which(exe) is not None)


_PREFERRED = ("yandex", "google-chrome", "firefox", "chromium", "brave", "opera", "vivaldi", "microsoft-edge")


def _browser() -> str | None:
    """Браузер для ссылок: по умолчанию, если он рабочий, иначе первый рабочий из установленных.
    Бывает, что по умолчанию стоит служебная запись snap (Chromium для Ubuntu Frame, Exec=/usr/bin/false),
    и xdg-open тогда молча ничего не открывает."""
    try:
        default = subprocess.run(["xdg-mime", "query", "default", "x-scheme-handler/https"], capture_output=True,
                                 text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        default = ""
    if default and _works(_desktop_entry(default)):
        return default
    found = []
    for folder in _APP_DIRS:
        for f in folder.glob("*.desktop") if folder.exists() else []:
            entry = _desktop_entry(f.name)
            if (entry and "WebBrowser" in entry.get("Categories", "") and _works(entry)
                    and entry.get("NoDisplay", "").lower() != "true"):
                found.append(f.name)
    rank = lambda name: next((i for i, p in enumerate(_PREFERRED) if p in name.lower()), len(_PREFERRED))  # noqa: E731
    return min(found, key=rank) if found else None


def open_path(target: str):
    """Открыть папку, файл или адрес в программе по умолчанию."""
    if re.match(r"https?://", target) and (browser := _browser()):
        subprocess.Popen(["gtk-launch", browser, target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return
    subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


# --- окна (X11; в сеансе Wayland окна чужих программ недоступны) ---

_x = None


def _display():
    global _x
    if _x is None:
        if os.environ.get("XDG_SESSION_TYPE") == "wayland" or not os.environ.get("DISPLAY"):
            raise RuntimeError("управлять окнами можно только в сеансе X11, а сейчас Wayland")
        from Xlib import display

        _x = display.Display()
    return _x


def _atom(name: str) -> int:
    return _display().intern_atom(name)


def _prop(win, name: str, kind=None):
    from Xlib import X

    try:
        p = win.get_full_property(_atom(name), kind if kind is not None else X.AnyPropertyType)
    except Exception:  # окно успело закрыться
        return None
    return p.value if p else None


def _send(win, message: str, data: list[int]):
    """Клиентское сообщение оконному менеджеру (EWMH): так просят активировать, свернуть, закрыть."""
    from Xlib import X
    from Xlib.protocol import event

    d = _display()
    root = d.screen().root
    ev = event.ClientMessage(window=win, client_type=_atom(message), data=(32, (data + [0] * 5)[:5]))
    root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
    d.flush()


def windows() -> list[dict]:
    """Обычные окна программ: id, заголовок, программа, pid, активно ли. Сверху — последние активные."""
    d = _display()
    root = d.screen().root
    active = (_prop(root, "_NET_ACTIVE_WINDOW") or [0])[0]
    normal = _atom("_NET_WM_WINDOW_TYPE_NORMAL")
    skip = _atom("_NET_WM_STATE_SKIP_TASKBAR")
    found = []
    for wid in reversed(list(_prop(root, "_NET_CLIENT_LIST_STACKING") or [])):
        win = d.create_resource_object("window", wid)
        types = list(_prop(win, "_NET_WM_WINDOW_TYPE") or [normal])
        if normal not in types or skip in list(_prop(win, "_NET_WM_STATE") or []):
            continue
        name = _prop(win, "_NET_WM_NAME", _atom("UTF8_STRING"))
        try:
            cls = win.get_wm_class() or ("", "")
        except Exception:
            cls = ("", "")
        found.append({"id": wid, "title": name.decode("utf-8", "replace") if name else "",
                      "app": cls[0] or cls[1] or "", "pid": (_prop(win, "_NET_WM_PID") or [0])[0],
                      "active": wid == active})
    return found


def window_do(wid: int, action: str):
    """activate | minimize | maximize | restore | close."""
    win = _display().create_resource_object("window", wid)
    if action == "activate":
        _send(win, "_NET_ACTIVE_WINDOW", [2, 0])  # 2 — просьба от пользователя, а не от программы
    elif action == "minimize":
        _send(win, "WM_CHANGE_STATE", [3])  # IconicState
    elif action in ("maximize", "restore"):
        vert, horz = _atom("_NET_WM_STATE_MAXIMIZED_VERT"), _atom("_NET_WM_STATE_MAXIMIZED_HORZ")
        _send(win, "_NET_WM_STATE", [1 if action == "maximize" else 0, vert, horz, 2])
        if action == "maximize":
            _send(win, "_NET_ACTIVE_WINDOW", [2, 0])
    elif action == "close":
        _send(win, "_NET_CLOSE_WINDOW", [0, 2])
    else:
        raise ValueError(action)


def show_desktop(show: bool = True):
    _send(_display().screen().root, "_NET_SHOWING_DESKTOP", [1 if show else 0])


# --- система ---

def lock_screen():
    if subprocess.run(["loginctl", "lock-session"], capture_output=True, timeout=5).returncode != 0:
        _gdbus("--dest", "org.gnome.ScreenSaver", "--object-path", "/org/gnome/ScreenSaver",
               "--method", "org.gnome.ScreenSaver.Lock")


def suspend():
    subprocess.run(["systemctl", "suspend"], check=True, capture_output=True, timeout=10)


def power(action: str):
    """shutdown | restart — сразу, без вопросов (переспрашивает вызывающий)."""
    subprocess.run(["systemctl", "poweroff" if action == "shutdown" else "reboot"], check=True,
                   capture_output=True, timeout=10)


def battery() -> tuple[int, bool] | None:
    """(заряд в процентах, заряжается) или None, если батареи нет."""
    for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        try:
            level = int((bat / "capacity").read_text())
            status = (bat / "status").read_text().strip()
        except (OSError, ValueError):
            continue
        # «Not charging» — подключён к сети, но заряд держится (ограничение заряда батареи)
        on_ac = any((ac / "online").read_text().strip() == "1"
                    for ac in Path("/sys/class/power_supply").glob("A*") if (ac / "online").exists())
        return level, on_ac or status in ("Charging", "Full", "Not charging")
    return None


# --- буфер обмена ---

def _clip_cmd(write: bool) -> list[str]:
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" and shutil.which("wl-paste"):
        return ["wl-copy"] if write else ["wl-paste", "--no-newline"]
    if shutil.which("xclip"):
        return ["xclip", "-selection", "clipboard"] + ([] if write else ["-o"])
    if shutil.which("xsel"):
        return ["xsel", "--clipboard", "--input" if write else "--output"]
    raise RuntimeError("для буфера обмена нужна программа xclip (sudo apt install xclip)")


def clipboard_get() -> str:
    out = subprocess.run(_clip_cmd(False), capture_output=True, timeout=5)
    return out.stdout.decode("utf-8", "replace")


def clipboard_set(text: str):
    # xclip остаётся в фоне и отдаёт текст, пока его не заменят: не ждём его завершения
    proc = subprocess.Popen(_clip_cmd(True), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    proc.stdin.write(text.encode("utf-8"))
    proc.stdin.close()


def paste(terminal: bool = False):
    """Нажать «вставить» в активном окне: Ctrl+V, в терминале — Ctrl+Shift+V (через расширение XTest)."""
    from Xlib import X, XK
    from Xlib.ext import xtest

    d = _display()
    keys = ["Control_L"] + (["Shift_L"] if terminal else []) + ["v"]
    codes = [d.keysym_to_keycode(XK.string_to_keysym(k)) for k in keys]
    for code in codes:
        xtest.fake_input(d, X.KeyPress, code)
    for code in reversed(codes):
        xtest.fake_input(d, X.KeyRelease, code)
    d.sync()
