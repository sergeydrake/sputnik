"""Настройки из окна приложения: data/settings.json поверх значений по умолчанию из config.

В файле хранятся только значения, которые пользователь менял в окне. Аргументы командной строки
(--model, --tts, --always) важнее файла: они действуют на один запуск и в файл не записываются.
"""

import json
from pathlib import Path

from . import config

FILE = Path(config.MEMORY_DB).parent / "settings.json"

# имя → (атрибут config или None для настроек окна, значение по умолчанию)
FIELDS = {
    "style": ("STYLE", config.STYLE),
    "model": ("LLM_MODEL", config.LLM_MODEL),
    "tts": ("TTS_ENGINE", config.TTS_ENGINE),
    "always_listen": (None, False),
    "pause_ms": ("SILENCE_END_MS", config.SILENCE_END_MS),
    "smart_pause": ("SMART_PAUSE", config.SMART_PAUSE),
    "vad_threshold": ("VAD_THRESHOLD", config.VAD_THRESHOLD),
    "barge": ("BARGE", config.BARGE),
    "emotions": ("EMOTIONS_ON", config.EMOTIONS_ON),
    "emotion_strength": (None, "normal"),   # quiet | normal | bright — сила выражений лица
    "sky": (None, "normal"),                # off | quiet | normal — яркость фона
    "sky_theme": (None, "season"),          # space | winter | season — фон: космос, зима или зима с 15.12 по 14.01
    "skin": (None, "sputnik"),              # sputnik | classic | mask | orb | snowglobe | snowman — облик лица
    "lip_delay": ("LIP_DELAY", config.LIP_DELAY),
    "system_log": (None, True),             # системные строки в журнале разговора
    "voice_id": ("VOICE_ID", config.VOICE_ID),
    "guests": ("GUESTS", config.GUESTS),     # answer | ignore
    "dialog_s": ("DIALOG_S", config.DIALOG_S),  # сколько секунд после ответа слушать без имени
    "calendar": ("CALENDAR_URL", config.CALENDAR_URL),  # секретные ссылки iCal через пробел
    "city": ("HOME_CITY", config.HOME_CITY),            # город для погоды в утренней сводке
    "doc_dirs": ("DOC_DIRS", config.DOC_DIRS),          # папки с документами через «;»
    "mail": ("MAIL_ADDRESS", config.MAIL_ADDRESS),      # адрес почты; пароль — в mail.json
    "mail_server": ("MAIL_SERVER", config.MAIL_SERVER),  # сервер IMAP; пусто — подбирается по адресу
}

# что нельзя применить на лету: требует перезагрузки соответствующей части
RELOAD = {"model": "мозг", "tts": "голос"}


def load() -> dict:
    """Все настройки: значения по умолчанию, поверх них — сохранённые."""
    values = {name: default for name, (_, default) in FIELDS.items()}
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if saved.get("barge_in") is False and "barge" not in saved:  # прежний выключатель перебивания
        saved["barge"] = "off"
    values.update({k: v for k, v in saved.items() if k in FIELDS})
    return values


def save(changes: dict) -> dict:
    """Записать изменённые значения (только известные поля) и вернуть все настройки."""
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved.update({k: v for k, v in changes.items() if k in FIELDS})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(FILE)
    return load()


def apply(values: dict, skip: tuple = ()):
    """Перенести настройки ядра в config (кроме skip — заданных в командной строке)."""
    for name, value in values.items():
        attr = FIELDS[name][0]
        if attr and name not in skip:
            setattr(config, attr, value)
