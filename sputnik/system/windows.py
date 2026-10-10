"""Windows: громкость через Core Audio (pycaw), плеер — медиаклавишами, приложения из меню «Пуск»."""

import ctypes
import json
import subprocess
import time
from pathlib import Path

__all__ = ["documents_dir", "volume_get", "volume_set", "volume_step", "volume_mute", "media", "apps", "launch"]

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


def media(action: str) -> str | None:
    if action == "status":
        return "Что сейчас играет, на Windows узнать не могу — только управлять плеером."
    user32 = ctypes.windll.user32
    vk = _KEYS[action]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
    time.sleep(0.3)
    what = {"play": "пауза/продолжить", "pause": "пауза/продолжить", "toggle": "пауза/продолжить",
            "next": "следующий трек", "previous": "предыдущий трек"}[action]
    return f"Нажал медиаклавишу «{what}». Состояние плеера на Windows проверить не могу."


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
