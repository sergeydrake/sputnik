"""Инструменты, которые LLM вызывает сама (function calling Ollama): таймеры, напоминания, заметки,
громкость, музыка, приложения.

Каждый инструмент — функция с описанием в формате JSON Schema. Результат — короткий текст для модели:
она сама перескажет его пользователю словами.
"""

import configparser
import gettext
import json
import re
import subprocess
import time
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from . import web
from .memory import Memory

_TOOLS: dict[str, tuple[Callable, dict]] = {}
SLOW: set[str] = set()  # инструменты, ответа которых приходится ждать (интернет) — Спутник предупредит


def tool(description: str, slow: bool = False, **params: dict):
    """Зарегистрировать функцию как инструмент. Параметр без "optional": True — обязательный."""
    def wrap(fn):
        if slow:
            SLOW.add(fn.__name__)
        props = {k: {kk: vv for kk, vv in v.items() if kk != "optional"} for k, v in params.items()}
        required = [k for k, v in params.items() if not v.get("optional")]
        _TOOLS[fn.__name__] = (fn, {"type": "function", "function": {
            "name": fn.__name__, "description": description,
            "parameters": {"type": "object", "properties": props, "required": required}}})
        return fn
    return wrap


# Гостю (чужой голос) — только то, что не раскрывает и не меняет личное: память, заметки, напоминания
# и запуск программ ему недоступны.
GUEST_TOOLS = {"set_timer", "volume", "media", "weather", "web_search", "read_page", "exchange_rate", "news"}


class Tools:
    def __init__(self, memory: Memory, llm: Callable[[str], str], allowed: set[str] | None = None):
        self.memory = memory
        self.llm = llm  # отдельный запрос к модели: например, выжимка из длинной страницы
        self.allowed = allowed  # None — все инструменты

    @property
    def schemas(self) -> list[dict]:
        return [schema for name, (_, schema) in _TOOLS.items() if self.allowed is None or name in self.allowed]

    def call(self, name: str, arguments: dict | str) -> str:
        if name not in _TOOLS or (self.allowed is not None and name not in self.allowed):
            return f"Ошибка: инструмента {name} нет."
        if isinstance(arguments, str):
            arguments = json.loads(arguments or "{}")
        try:
            return _TOOLS[name][0](self, **arguments)
        except TypeError as e:
            return f"Ошибка в параметрах: {e}"
        except Exception as e:  # модель должна узнать о сбое и честно сказать о нём
            return f"Ошибка: {e}"


def _hhmm(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    day = (dt.date() - datetime.now().date()).days
    when = {0: "сегодня", 1: "завтра", 2: "послезавтра"}.get(day, f"{dt:%d.%m.%Y}")
    return f"{when} в {dt:%H:%M}"


def _duration(seconds: int) -> str:
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    return " ".join(f"{v} {u}" for v, u in ((h, "ч"), (m, "мин"), (s, "с")) if v) or "0 с"


def _duration_words(seconds: int) -> str:
    """«одна минута тридцать секунд» — для объявления вслух, мимо LLM."""
    from num2words import num2words

    from .llm import _plural

    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    parts = []
    for value, forms, feminine in ((h, ("час", "часа", "часов"), False),
                                   (m, ("минута", "минуты", "минут"), True),
                                   (s, ("секунда", "секунды", "секунд"), True)):
        if value:
            words = num2words(value, lang="ru")
            if feminine:
                words = re.sub(r"\bодин$", "одна", re.sub(r"\bдва$", "две", words))
            parts.append(f"{words} {_plural(value, *forms)}")
    return " ".join(parts)


# --- таймеры и напоминания ---

@tool("Поставить таймер: через заданное время прозвучит сигнал.",
      minutes={"type": "number", "description": "Через сколько минут (можно дробное)", "optional": True},
      seconds={"type": "integer", "description": "Через сколько секунд (добавляется к минутам)", "optional": True},
      label={"type": "string", "description": "Для чего таймер — только если пользователь сам сказал "
                                              "(«для чая»); иначе не указывай", "optional": True})
def set_timer(self: Tools, minutes: float = 0, seconds: int = 0, label: str = "") -> str:
    total = int(float(minutes) * 60 + int(seconds))
    if total <= 0:
        return "Ошибка: длительность таймера должна быть больше нуля."
    # Текст таймера объявляется вслух, когда время выйдет: «время вышло: таймер на пять минут».
    rid = self.memory.add_reminder("timer", label.strip() or f"таймер на {_duration_words(total)}",
                                   time.time() + total)
    return f"Таймер №{rid} на {_duration(total)} поставлен, сработает {_hhmm(time.time() + total)}."


@tool("Напомнить пользователю о деле в заданное время. Укажи либо at (время ЧЧ:ММ, при необходимости "
      "и date), либо in_minutes.",
      text={"type": "string", "description": "О чём напомнить, коротко: «позвонить маме»"},
      at={"type": "string", "description": "Время в формате ЧЧ:ММ, 24 часа", "optional": True},
      date={"type": "string", "description": "Дата ГГГГ-ММ-ДД, если не сегодня", "optional": True},
      in_minutes={"type": "number", "description": "Через сколько минут напомнить", "optional": True})
def set_reminder(self: Tools, text: str, at: str = "", date: str = "", in_minutes: float = 0) -> str:
    now = datetime.now()
    if at:
        h, m = (int(x) for x in re.findall(r"\d+", at)[:2])
        day = datetime.strptime(date, "%Y-%m-%d").date() if date else now.date()
        due = datetime.combine(day, datetime.min.time()).replace(hour=h, minute=m)
        if due <= now and not date:
            due += timedelta(days=1)  # «в семь утра», а уже девять — значит, завтра
    elif in_minutes:
        due = now + timedelta(minutes=float(in_minutes))
    else:
        return "Ошибка: не указано время напоминания (at или in_minutes)."
    if due <= now:
        return "Ошибка: это время уже прошло."
    rid = self.memory.add_reminder("reminder", text.strip(), due.timestamp())
    return f"Напоминание №{rid} «{text.strip()}» поставлено на {_hhmm(due.timestamp())}."


@tool("Список несработавших таймеров и напоминаний.")
def list_reminders(self: Tools) -> str:
    items = self.memory.reminders()
    if not items:
        return "Активных таймеров и напоминаний нет."
    now = time.time()
    lines = []
    for rid, kind, text, due in items:
        if kind == "timer":
            lines.append(f"№{rid} таймер ({text}), осталось {_duration(due - now)}")
        else:
            lines.append(f"№{rid} напоминание «{text}» — {_hhmm(due)}")
    return "\n".join(lines)


@tool("Отменить таймер или напоминание по номеру (номера — из list_reminders).",
      id={"type": "integer", "description": "Номер таймера или напоминания"})
def cancel_reminder(self: Tools, id: int) -> str:
    return f"№{id} отменено." if self.memory.finish_reminder(int(id)) else f"Активного №{id} нет."


# --- заметки ---

@tool("Записать заметку: мысль, идею, важное дело — всё, что пользователь просит записать или "
      "занести в заметки. Записывай близко к словам пользователя.",
      text={"type": "string", "description": "Текст заметки"})
def add_note(self: Tools, text: str) -> str:
    return f"Заметка №{self.memory.add_note(text.strip())} записана."


@tool("Прочитать заметки пользователя.")
def list_notes(self: Tools) -> str:
    notes = self.memory.notes()
    if not notes:
        return "Заметок нет."
    return "\n".join(f"№{nid} ({datetime.fromtimestamp(ts):%d.%m %H:%M}): {text}" for nid, ts, text in notes)


@tool("Удалить заметку по номеру (номера — из list_notes), например когда дело сделано.",
      id={"type": "integer", "description": "Номер заметки"})
def delete_note(self: Tools, id: int) -> str:
    return f"Заметка №{id} удалена." if self.memory.delete_note(int(id)) else f"Заметки №{id} нет."


# --- память о пользователе ---

@tool("Сразу запомнить факт о пользователе: он рассказал о себе, попросил запомнить или поправил то, что ты "
      "о нём знаешь (тогда replaces — номер неверного факта). Только то, что пользователь сказал сам.",
      text={"type": "string", "description": "Факт коротко, от третьего лица: «Пользователя зовут …»"},
      replaces={"type": "integer", "description": "Номер факта, который этот исправляет", "optional": True})
def remember_fact(self: Tools, text: str, replaces: int | None = None) -> str:
    if replaces:
        return "Исправлено." if self.memory.update_fact(int(replaces), text) else f"Факта №{replaces} нет."
    return "Запомнено." if self.memory.add_fact(text) else "Это уже известно."


@tool("Забыть факт о пользователе по номеру: пользователь попросил забыть или факт устарел.",
      id={"type": "integer", "description": "Номер факта"})
def forget_fact(self: Tools, id: int) -> str:
    return "Забыто." if self.memory.delete_fact(int(id)) else f"Факта №{id} нет."


# --- громкость ---

def _wpctl(*args: str) -> str:
    return subprocess.run(["wpctl", *args], capture_output=True, text=True, timeout=5, check=True).stdout


def _volume_state() -> str:
    out = _wpctl("get-volume", "@DEFAULT_AUDIO_SINK@")  # «Volume: 0.66 [MUTED]»
    level = round(float(re.search(r"[\d.]+", out).group()) * 100)
    return f"Громкость {level}%" + (", звук выключен" if "MUTED" in out else "")


@tool("Громкость звука на компьютере: узнать, установить, прибавить, убавить, выключить или включить звук.",
      action={"type": "string", "enum": ["get", "set", "up", "down", "mute", "unmute"]},
      level={"type": "integer", "description": "Для set — уровень 0–100, для up/down — шаг в процентах "
                                                "(по умолчанию 10)", "optional": True})
def volume(self: Tools, action: str, level: int | None = None) -> str:
    sink = "@DEFAULT_AUDIO_SINK@"
    if action == "set":
        if level is None:
            return "Ошибка: для set нужен level."
        _wpctl("set-volume", sink, f"{max(0, min(int(level), 100))}%")
    elif action in ("up", "down"):
        step = int(level or 10)
        _wpctl("set-volume", "-l", "1.0", sink, f"{step}%{'+' if action == 'up' else '-'}")
    elif action in ("mute", "unmute"):
        _wpctl("set-mute", sink, "1" if action == "mute" else "0")
    return _volume_state()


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


@tool("Управление музыкой и видео, которые уже открыты в плеере или браузере: пауза, продолжить, "
      "следующий или предыдущий трек, что сейчас играет. Открыть музыкальный сервис этим не получится.",
      action={"type": "string", "enum": ["play", "pause", "toggle", "next", "previous", "status"]})
def media(self: Tools, action: str) -> str:
    player = _active_player()
    if not player:
        return "Ни один плеер сейчас не открыт: включить нечего."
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


def _apps() -> dict[str, list[str]]:
    """Установленные приложения: id .desktop-файла → названия (английское, русское, общее)."""
    apps = {}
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
            apps[f.stem] = list(dict.fromkeys(n.strip().lower() for n in names if n and n.strip()))
    return apps


_TRANSLIT = str.maketrans({"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
                           "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
                           "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts",
                           "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
                           "я": "ya"})


def _match(wanted: str, name: str) -> float:
    if name == wanted:
        return 1.0
    if name.startswith(wanted) or wanted in name.split() or wanted in name.split()[-1:]:
        return 0.9
    return SequenceMatcher(None, wanted, name).ratio()


@tool("Открыть приложение на компьютере по названию.",
      name={"type": "string", "description": "Название приложения, как пользователь сказал "
                                             "(«калькулятор», «телеграм», «Яндекс Браузер»)"})
def open_app(self: Tools, name: str) -> str:
    wanted = name.strip().lower()
    variants = {wanted, wanted.translate(_TRANSLIT)}  # «телеграм» → «telegram»
    apps = _apps()
    scored = []
    for app_id, names in apps.items():
        best = max(_match(w, n) for w in variants for n in names)
        scored.append((best, -len(names[0]), app_id))  # при равенстве — приложение с коротким названием
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 0.75:
        guesses = ", ".join(apps[a][0] for _, _, a in scored[:3])
        return f"Приложение «{name}» не найдено. Похожие: {guesses}."
    app_id = scored[0][2]
    subprocess.Popen(["gtk-launch", app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return f"Запускаю {apps[app_id][0]}."


# --- интернет ---

_WEATHER = {0: "ясно", 1: "преимущественно ясно", 2: "переменная облачность", 3: "пасмурно", 45: "туман",
            48: "туман с изморозью", 51: "слабая морось", 53: "морось", 55: "сильная морось",
            56: "ледяная морось", 57: "ледяная морось", 61: "небольшой дождь", 63: "дождь", 65: "сильный дождь",
            66: "ледяной дождь", 67: "ледяной дождь", 71: "небольшой снег", 73: "снег", 75: "сильный снег",
            77: "снежная крупа", 80: "небольшой ливень", 81: "ливень", 82: "сильный ливень",
            85: "снегопад", 86: "сильный снегопад", 95: "гроза", 96: "гроза с градом", 99: "гроза с градом"}


@tool("Погода сейчас и прогноз на несколько дней. Город — из слов пользователя или из того, что о нём "
      "известно; если города не знаешь — спроси.", slow=True,
      city={"type": "string", "description": "Город по-русски"},
      days={"type": "integer", "description": "На сколько дней прогноз, 1–7 (по умолчанию 2: сегодня и завтра)",
            "optional": True})
def weather(self: Tools, city: str, days: int = 2) -> str:
    places = web.client.get("https://geocoding-api.open-meteo.com/v1/search",
                            params={"name": city, "language": "ru", "count": 1}).json().get("results")
    if not places:
        return f"Город «{city}» не найден."
    place = places[0]
    days = max(1, min(int(days), 7))
    data = web.client.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": days,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
        "wind_speed_unit": "ms"}).json()
    cur, daily = data["current"], data["daily"]
    lines = [f"{place['name']} ({place.get('country', '')}), сейчас: {round(cur['temperature_2m'])}°C, "
             f"ощущается как {round(cur['apparent_temperature'])}°C, {_WEATHER.get(cur['weather_code'], 'без осадков')}, "
             f"ветер {round(cur['wind_speed_10m'])} м/с, влажность {cur['relative_humidity_2m']}%."]
    for i, day in enumerate(daily["time"]):
        name = {0: "Сегодня", 1: "Завтра"}.get(i, datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m"))
        lines.append(f"{name}: от {round(daily['temperature_2m_min'][i])} до {round(daily['temperature_2m_max'][i])}°C, "
                     f"{_WEATHER.get(daily['weather_code'][i], '')}, вероятность осадков "
                     f"{daily['precipitation_probability_max'][i]}%, ветер до {round(daily['wind_speed_10m_max'][i])} м/с.")
    return "\n".join(lines)


@tool("Поиск в интернете: свежие факты, события, цены, всё, чего ты не знаешь наверняка. Возвращает "
      "заголовки, краткие выдержки и адреса; подробности страницы — через read_page.", slow=True,
      query={"type": "string", "description": "Поисковый запрос"})
def web_search(self: Tools, query: str) -> str:
    results = web.search(query)
    if not results:
        return "Ничего не найдено."
    return "\n".join(f"{i}. {r['title']} — {r['snippet']} ({r['url']})" for i, r in enumerate(results, 1))


_READ_PROMPT = """Ниже — текст {part}веб-страницы «{title}».
Задача пользователя: {question}

Выпиши из текста всё, что нужно для ответа на эту задачу, коротко и по делу, по-русски, до {limit} слов.
Если в этом тексте нужного нет — ответь одним словом: НЕТ.

Текст:
{text}"""


@tool("Прочитать веб-страницу или репозиторий GitHub по адресу и ответить на вопрос по её содержанию.",
      slow=True,
      url={"type": "string", "description": "Адрес страницы (http…)"},
      question={"type": "string", "description": "Что нужно узнать из страницы; если просто «прочитай» — "
                                                 "«о чём эта страница, главное»"})
def read_page(self: Tools, url: str, question: str) -> str:
    title, text = web.fetch_text(url)
    if not text.strip():
        return "На странице нет текста, который можно прочитать."
    # Страница не помещается в контекст целиком: читаем кусками и выжимаем из каждого нужное.
    size, max_parts = 6000, 4
    parts = [text[i:i + size] for i in range(0, len(text), size)][:max_parts]
    found = []
    for n, part in enumerate(parts, 1):
        label = f"части {n} из {len(parts)} " if len(parts) > 1 else ""
        answer = self.llm(_READ_PROMPT.format(part=label, title=title, question=question, text=part,
                                              limit=150 if len(parts) > 1 else 250)).strip()
        if answer and not answer.upper().startswith("НЕТ"):
            found.append(answer)
    tail = " (страница длинная, прочитано только начало)" if len(text) > size * max_parts else ""
    if not found:
        return f"На странице «{title}» ответа на вопрос не нашлось{tail}."
    return f"Страница «{title}»{tail}:\n" + "\n".join(found)


@tool("Официальные курсы валют ЦБ РФ на сегодня.", slow=True,
      currencies={"type": "array", "items": {"type": "string"},
                  "description": "Коды валют: USD, EUR, CNY… (по умолчанию доллар, евро, юань)", "optional": True})
def exchange_rate(self: Tools, currencies: list[str] | None = None) -> str:
    resp = web.client.get("https://www.cbr.ru/scripts/XML_daily.asp")
    resp.raise_for_status()
    xml = resp.content.decode("windows-1251")
    day = re.search(r'Date="([\d.]+)"', xml).group(1)
    wanted = [c.upper() for c in (currencies or ["USD", "EUR", "CNY"])]
    lines = []
    for code in wanted:
        m = re.search(rf"<CharCode>{code}</CharCode>\s*<Nominal>(\d+)</Nominal>\s*<Name>([^<]+)</Name>\s*"
                      rf"<Value>([\d,]+)</Value>", xml)
        if m:
            nominal, name, value = m.groups()
            lines.append(f"{nominal} {name} ({code}) = {value.replace(',', '.')} руб.")
        else:
            lines.append(f"{code}: нет в списке ЦБ.")
    return f"Курсы ЦБ на {day}:\n" + "\n".join(lines)


_NEWS_FEEDS = ["https://tass.ru/rss/v2.xml", "https://ria.ru/export/rss2/archive/index.xml"]


@tool("Свежие новости (заголовки ТАСС и РИА Новостей), можно по теме.", slow=True,
      topic={"type": "string", "description": "Тема или ключевое слово, если пользователь назвал", "optional": True})
def news(self: Tools, topic: str = "") -> str:
    items = []
    for feed in _NEWS_FEEDS:
        try:
            xml = web.client.get(feed).text
        except Exception:
            continue
        for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
            title = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", item, re.S)
            desc = re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", item, re.S)
            if title:
                items.append((web.html.unescape(title.group(1)).strip(),
                              re.sub(r"<[^>]+>", "", web.html.unescape(desc.group(1))).strip() if desc else ""))
    if not items:
        return "Не удалось получить новости."
    if topic:
        stem = topic.lower()[:max(4, len(topic) - 2)]  # грубая основа слова: «выборах» → «выбор»
        items = [it for it in items if stem in (it[0] + " " + it[1]).lower()]
        if not items:
            return f"Свежих новостей по теме «{topic}» не нашлось."
    seen, lines = set(), []
    for title, desc in items:
        if title not in seen:
            seen.add(title)
            lines.append(f"- {title}" + (f": {desc[:200]}" if desc else ""))
    return "\n".join(lines[:8])
