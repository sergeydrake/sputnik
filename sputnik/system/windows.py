"""Windows: громкость через Core Audio (pycaw), плеер — медиаклавишами (что играет — из медиасеансов WinRT),
приложения из меню «Пуск», окна и система — функциями user32/kernel32 через ctypes."""

import ctypes
import json
import os
import subprocess
import time
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch",
           "user_dir", "open_path", "windows", "window_do", "show_desktop", "lock_screen", "suspend", "power",
           "battery", "clipboard_get", "clipboard_set", "paste"]

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: не мигать окном консоли при запуске из окна Спутника


def documents_dir() -> Path:
    """Папка «Документы» — может быть перенесена (например, в OneDrive), поэтому спрашиваем систему."""
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:  # CSIDL_PERSONAL
        return Path(buf.value)
    return Path.home() / "Documents"


# --- громкость ---

def _endpoint():
    """Громкость устройства вывода по умолчанию. COM инициализируем в каждом потоке, где зовут инструмент."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # уже инициализирован в этом потоке
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):  # pycaw 2024+
        return speakers.EndpointVolume
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return ctypes.cast(iface, ctypes.POINTER(IAudioEndpointVolume))


def volume_get() -> tuple[int, bool]:
    ep = _endpoint()
    return round(ep.GetMasterVolumeLevelScalar() * 100), bool(ep.GetMute())


def volume_set(level: int):
    _endpoint().SetMasterVolumeLevelScalar(max(0, min(level, 100)) / 100, None)


def volume_step(delta: int):
    ep = _endpoint()
    level = ep.GetMasterVolumeLevelScalar() * 100 + delta
    ep.SetMasterVolumeLevelScalar(max(0, min(level, 100)) / 100, None)


def volume_mute(muted: bool):
    _endpoint().SetMute(int(muted), None)


# --- музыка и видео: медиаклавиши работают с любым плеером и браузером ---

_KEYS = {"play": 0xB3, "pause": 0xB3, "toggle": 0xB3, "next": 0xB0, "previous": 0xB1}  # VK_MEDIA_*

# Что играет — из системных медиаэлементов управления (то же, что показывает Windows над громкостью).
# WinRT доступен из Windows PowerShell 5.1 без сторонних пакетов; асинхронные вызовы ждём через AsTask.
_NOW_PLAYING = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$mgrType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$propsType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
$session = (Await ($mgrType::RequestAsync()) $mgrType).GetCurrentSession()
if ($session) {
  $p = Await ($session.TryGetMediaPropertiesAsync()) $propsType
  @{ app = $session.SourceAppUserModelId; title = $p.Title; artist = $p.Artist;
     status = [string]$session.GetPlaybackInfo().PlaybackStatus } | ConvertTo-Json -Compress
}
"""


def _now_playing() -> dict | None:
    """{"app", "title", "artist", "status"} текущего медиасеанса; None — ничего не открыто или узнать не вышло."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _NOW_PLAYING],
                             capture_output=True, timeout=15, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
        return json.loads(out) if out.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _describe(now: dict) -> str:
    app = (now.get("app") or "плеер").split("!")[-1].removesuffix(".exe")
    state = {"Playing": "играет", "Paused": "на паузе", "Stopped": "остановлено"}.get(now.get("status"), now.get("status"))
    track = " — ".join(x for x in (now.get("artist"), now.get("title")) if x)
    return f"{app}: {state}" + (f", {track}" if track else "")


def media(action: str) -> str | None:
    if action == "status":
        now = _now_playing()
        return _describe(now) if now else None
    user32 = ctypes.windll.user32
    vk = _KEYS[action]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
    time.sleep(0.5)  # плеер обновляет статус и трек не мгновенно
    if now := _now_playing():
        return _describe(now)
    what = {"play": "пауза/продолжить", "pause": "пауза/продолжить", "toggle": "пауза/продолжить",
            "next": "следующий трек", "previous": "предыдущий трек"}[action]
    return f"Нажал медиаклавишу «{what}». Что играет, Windows не сообщила."


# --- приложения: всё, что есть в меню «Пуск», включая приложения из Microsoft Store ---

_cache: tuple[float, dict] = (0.0, {})


def apps() -> dict[str, list[str]]:
    """AppID → названия. Get-StartApps отдаёт названия на языке системы; список кэшируем на 10 минут."""
    global _cache
    if time.monotonic() - _cache[0] < 600:
        return _cache[1]
    script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
              "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, timeout=20, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
    items = json.loads(out or "[]")
    if isinstance(items, dict):
        items = [items]
    found = {}
    for it in items:
        name, app_id = (it.get("Name") or "").strip(), it.get("AppID")
        if not name or not app_id or "uninstall" in name.lower() or "удален" in name.lower():
            continue
        found[app_id] = [name.lower()]
    _cache = (time.monotonic(), found)
    return found


def launch(app_id: str):
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=NO_WINDOW)


# --- папки ---

# Known Folder ID: папки могут быть перенесены (OneDrive, другой диск), поэтому спрашиваем систему
_FOLDERS = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
            "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
            "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}", "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}"}


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]


def user_dir(kind: str) -> Path:
    if kind not in _FOLDERS:
        return Path.home()
    guid = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(_FOLDERS[kind], ctypes.byref(guid))
    path = ctypes.c_wchar_p()
    try:
        ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path))
        if path.value:
            return Path(path.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path)
    return Path.home()


def open_path(target: str):
    os.startfile(target)


# --- окна ---

_user32 = ctypes.windll.user32
_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def _process_name(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), ctypes.c_uint32(520)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).stem
    finally:
        kernel32.CloseHandle(handle)
    return ""


def windows() -> list[dict]:
    """Окна на панели задач в порядке сверху вниз (EnumWindows идёт по Z-порядку)."""
    active = _user32.GetForegroundWindow()
    found = []

    def visit(hwnd, _):
        if not _user32.IsWindowVisible(hwnd) or _user32.GetWindow(hwnd, 4):  # GW_OWNER: диалоги и всплывающие
            return True
        if _user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, title, length + 1)
        pid = ctypes.c_uint32()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append({"id": hwnd, "title": title.value, "app": _process_name(pid.value), "pid": pid.value,
                      "active": hwnd == active})
        return True

    _user32.EnumWindows(_WNDENUMPROC(visit), None)
    return [w for w in found if w["title"] not in ("Program Manager", "Параметры")]


def _press(*keys: int):
    for vk in keys:
        _user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(keys):
        _user32.keybd_event(vk, 0, 2, 0)


def window_do(wid: int, action: str):
    if action == "activate":
        if _user32.IsIconic(wid):
            _user32.ShowWindow(wid, 9)  # SW_RESTORE
        _press(0x12)  # Alt: иначе Windows не отдаст фокус окну по просьбе фоновой программы
        _user32.SetForegroundWindow(wid)
    elif action == "minimize":
        _user32.ShowWindow(wid, 6)
    elif action == "maximize":
        _user32.ShowWindow(wid, 3)
        _user32.SetForegroundWindow(wid)
    elif action == "restore":
        _user32.ShowWindow(wid, 9)
    elif action == "close":
        _user32.PostMessageW(wid, 0x10, 0, 0)  # WM_CLOSE: программа сама спросит про несохранённое
    else:
        raise ValueError(action)


def show_desktop(show: bool = True):
    _press(0x5B, 0x44)  # Win+D


# --- система ---

def lock_screen():
    _user32.LockWorkStation()


def suspend():
    ctypes.windll.powrprof.SetSuspendState(False, True, False)


def power(action: str):
    subprocess.run(["shutdown", "/s" if action == "shutdown" else "/r", "/t", "0"], check=True,
                   creationflags=NO_WINDOW)


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte), ("life", ctypes.c_uint32), ("full", ctypes.c_uint32)]


def battery() -> tuple[int, bool] | None:
    st = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)) or st.flag & 128 or st.percent == 255:
        return None  # 128 — батареи нет
    return st.percent, st.ac == 1


# --- буфер обмена ---

def _ps(script: str, stdin: str | None = None) -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                          "[Console]::InputEncoding = [Text.Encoding]::UTF8; " + script],
                         input=stdin.encode("utf-8") if stdin is not None else None,
                         capture_output=True, timeout=15, creationflags=NO_WINDOW)
    return out.stdout.decode("utf-8", "replace")


def clipboard_get() -> str:
    return _ps("Get-Clipboard -Raw").rstrip("\r\n")


def clipboard_set(text: str):
    _ps("Set-Clipboard -Value ([Console]::In.ReadToEnd())", text)


def paste(terminal: bool = False):
    """Ctrl+V; Windows Terminal и PowerShell тоже понимают Ctrl+V."""
    _press(0x11, 0x56)
