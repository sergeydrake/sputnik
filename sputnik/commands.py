"""Выученные команды («научи»): фраза владельца → цепочка действий.

Учат голосом: «Спутник, научись» → название → шаги → Спутник перечисляет, как понял, → «да». Шаги один раз
переводит в вызовы инструментов модель (при обучении), а выполняет потом код — быстро и всегда одинаково.
Хранятся в commands.json рядом с памятью; список виден в настройках окна.
"""

import json
import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

from . import config

FILE = Path(config.MEMORY_DB).parent / "commands.json"

# Инструменты, которых в командах нет: память о пользователе, номера, которые завтра будут другими,
# и служебные. Остальное — всё, что Спутник умеет по просьбе.
EXCLUDED = {"remember_fact", "forget_fact", "more_tools", "cancel_reminder", "delete_note", "clipboard"}
# Шаг «сказать фразу» — не инструмент Спутника, а только для обучения: модель видит его рядом с инструментами
SAY = {"type": "function", "function": {
    "name": "say", "description": "Сказать вслух фразу (поздороваться, пожелать, объявить).",
    "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "Фраза дословно"}},
                   "required": ["text"]}}}
PLAN_PROMPT = ("Пользователь учит тебя новой команде и перечисляет, что делать. Переведи КАЖДЫЙ шаг по порядку "
               "в вызов инструмента — сразу все вызовы, ничего не выполняя и ничего не говоря. "
               "Числа в параметрах — цифрами. Если шаг — сказать что-то вслух, это say.")
NEEDS_CONFIRM = "Не выполнено: нужно подтверждение"  # начало ответа инструмента, который ждёт «да»

_START = re.compile(r"\b(?:научис[ья]|научу|обучис[ья]|обучу|выучи)\b|\bнов(?:ую|ая|ой) команд|запомни команд", re.I)
_ONE_PHRASE = re.compile(r"когда я (?:говорю|скажу|произнесу)\s+[«\"„]?(.+?)[»\"“]?\s*(?:[,—–:-]|\s(?:то|ты)\s)+\s*(.+)$",
                         re.I)
_CANCEL = re.compile(r"^(?:отмена|отмени\w*|не надо|передумал\w*|хватит|стоп|забудь)\b", re.I)
_AGAIN = re.compile(r"\b(?:заново|по-другому|сначала|ещё раз|еще раз)\b", re.I)
_LIST = re.compile(r"\b(?:какие|каким)\b.*\bкоманд|\bсписок (?:моих |твоих )?команд|\bвыученные команды", re.I)
_FORGET = re.compile(r"\b(?:забудь|удали|сотри)\s+команду\s+(.+)$", re.I)
# Слова вокруг названия, которые не мешают узнать команду: «давай рабочий режим, пожалуйста»
_AROUND = re.compile(r"^(?:(?:ну|давай|пожалуйста|выполни|запусти|команда|команду)\s+)+|"
                     r"(?:\s+(?:пожалуйста|сэр|давай))+$")


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s-]+", " ", text.lower().replace("ё", "е")).split())


def load() -> list[dict]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(commands: list[dict]):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(commands, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def find(text: str, commands: list[dict] | None = None) -> dict | None:
    """Команда, которую назвали этой фразой целиком (не слово внутри другой просьбы)."""
    said = _AROUND.sub("", norm(text)).strip()
    if not said:
        return None
    best, score = None, 0.0
    for cmd in load() if commands is None else commands:
        name = norm(cmd["name"])
        s = 1.0 if said == name else SequenceMatcher(None, said, name).ratio()
        if s > score:
            best, score = cmd, s
    return best if score >= 0.85 else None


def add(name: str, steps: list[dict]):
    commands = [c for c in load() if norm(c["name"]) != norm(name)]
    commands.append({"name": name, "steps": steps, "created": int(time.time())})
    save(commands)


def remove(name: str) -> dict | None:
    commands = load()
    cmd = find(name, commands)
    if cmd:
        save([c for c in commands if c is not cmd])
    return cmd


def rename(old: str, new: str) -> bool:
    new = clean_name(new)
    commands = load()
    if not new or any(norm(c["name"]) == norm(new) for c in commands if norm(c["name"]) != norm(old)):
        return False
    for c in commands:
        if norm(c["name"]) == norm(old):
            c["name"] = new
            save(commands)
            return True
    return False


def clean_name(text: str) -> str:
    """«Рабочий режим.» → «рабочий режим»: название — как его произносят."""
    return " ".join(re.sub(r"[^\w\s-]+", " ", text.replace("ё", "е")).split()).lower()


# --- как Спутник пересказывает шаги ---

_VOLUME = {"up": "прибавить громкость", "down": "убавить громкость", "mute": "выключить звук",
           "unmute": "включить звук", "get": "сказать громкость"}
_MEDIA = {"play": "продолжить музыку", "pause": "поставить музыку на паузу", "toggle": "пауза или продолжить",
          "next": "следующий трек", "previous": "предыдущий трек", "status": "сказать, что играет"}
_WINDOW = {"activate": "переключиться на", "minimize": "свернуть", "maximize": "развернуть", "close": "закрыть"}
_COMPUTER = {"lock": "заблокировать экран", "sleep": "усыпить компьютер", "shutdown": "выключить компьютер",
             "restart": "перезагрузить компьютер", "cancel": "отменить выключение", "battery": "сказать заряд батареи",
             "disk": "сказать, сколько места на диске"}


def describe(step: dict) -> str:
    """Шаг словами — чтобы владелец услышал, как Спутник понял, и согласился."""
    if "say" in step:
        return f"сказать «{step['say']}»"
    a, name = step.get("args") or {}, step["tool"]
    match name:
        case "open_app":
            return f"открыть {a.get('name', 'приложение')}"
        case "play_music":
            return f"включить «{a.get('query', '')}»"
        case "volume":
            if a.get("action") == "set":
                return f"громкость {a.get('level')} процентов"
            return _VOLUME.get(a.get("action"), "громкость")
        case "media":
            return _MEDIA.get(a.get("action"), "плеер")
        case "window":
            if a.get("action") == "list":
                return "перечислить окна"
            if a.get("action") == "show_desktop":
                return "показать рабочий стол"
            return f"{_WINDOW.get(a.get('action'), 'окно')} {a.get('name', 'окно')}".strip()
        case "computer":
            what = _COMPUTER.get(a.get("action"), "компьютер")
            return f"{what} через {float(a.get('minutes') or 1):g} мин" if a.get("action") in ("shutdown", "restart") else what
        case "open_place":
            return f"открыть {a.get('target', '')}" + (f", найти «{a['query']}»" if a.get("query") else "")
        case "set_timer":
            total = float(a.get("minutes") or 0) * 60 + float(a.get("seconds") or 0)
            return f"таймер на {total / 60:g} мин" if total >= 60 else f"таймер на {total:g} с"
        case "set_reminder":
            when = a.get("at") or (f"через {a['in_minutes']:g} мин" if a.get("in_minutes") else "")
            return f"напомнить «{a.get('text', '')}» {when}".strip()
        case "list_reminders":
            return "сказать таймеры и напоминания"
        case "add_note":
            return f"записать заметку «{a.get('text', '')}»"
        case "list_notes":
            return "прочитать заметки"
        case "weather":
            return f"погода{': ' + a['city'] if a.get('city') else ''}"
        case "news":
            return f"новости{' про ' + a['topic'] if a.get('topic') else ''}"
        case "exchange_rate":
            return "курс " + ", ".join(a.get("currencies") or ["валют"])
        case "web_search":
            return f"найти в интернете «{a.get('query', '')}»"
        case "read_page":
            return f"прочитать страницу {a.get('url', '')}"
        case "dictation":
            return "начать диктовку" if a.get("action") == "start" else "закончить диктовку"
        case "send_message":
            return f"написать в Телеграм {a.get('to', '')}: «{a.get('text', '')}»"
    return name


def readback(steps: list[dict]) -> str:
    return "; ".join(describe(s) for s in steps)


# --- обучение ---

def plan(client, schemas: list[dict], text: str) -> list[dict]:
    """Шаги словами → [{"tool", "args"} | {"say"}]. Один запрос к модели, ничего не выполняется."""
    tools = [s for s in schemas if s["function"]["name"] not in EXCLUDED] + [SAY]
    resp = client.post("/api/chat", json={
        "model": config.LLM_MODEL, "stream": False, "think": False, "keep_alive": "30m", "tools": tools,
        "messages": [{"role": "system", "content": PLAN_PROMPT}, {"role": "user", "content": text}],
        "options": {"temperature": 0, "num_ctx": config.LLM_CTX}})
    resp.raise_for_status()
    known = {s["function"]["name"] for s in tools}
    steps = []
    for call in resp.json()["message"].get("tool_calls") or []:
        fn = call["function"]
        name, args = fn["name"], fn.get("arguments") or {}
        if isinstance(args, str):
            args = json.loads(args or "{}")
        if name not in known:
            continue
        if name == "say":
            if phrase := verbatim(str(args.get("text", "")).strip(), text):
                steps.append({"say": phrase})
        else:
            if name == "weather" and not _mentioned(args.get("city", ""), text):
                args.pop("city", None)  # город модель додумала («Москва») — возьмём из настроек при запуске
            steps.append({"tool": name, "args": args})
    return steps


def _mentioned(word: str, text: str) -> bool:
    """Слово (без окончания) есть в словах пользователя: «Казани» ↔ «Казань»."""
    stem = norm(word)[:max(3, len(word) - 2)]
    return bool(stem) and stem in norm(text)


def verbatim(phrase: str, source: str) -> str:
    """Фраза для «скажи» — словами пользователя: модель переписывает её с опечатками («Бодое утро!»).
    Ищем в его словах отрывок той же длины, похожий на фразу модели; не нашли — оставляем как есть."""
    words, said = source.split(), norm(phrase)
    n = len(phrase.split())
    best, score = phrase, 0.0
    for size in {max(1, n - 1), n, n + 1}:
        for i in range(len(words) - size + 1):
            piece = " ".join(words[i:i + size]).strip(" ,;:—-")
            s = SequenceMatcher(None, norm(piece), said).ratio()
            if s > score:
                best, score = piece, s
    if score < 0.75:
        best = phrase
    best = best.strip(" «»\"„“'.")  # кавычки из «скажи «…»» — не часть фразы
    if not best:
        return ""
    best = best[:1].upper() + best[1:]
    return best if best[-1:] in ".!?" else best + "."


class Teacher:
    """Разговор «научись»: название → шаги → подтверждение. Отвечает кодом, без модели.

    handle() возвращает ответ Спутника или None, если фраза не про обучение команд."""

    def __init__(self, planner: Callable[[str], list[dict]], is_yes: Callable[[str], bool]):
        self.plan = planner
        self.is_yes = is_yes
        self.stage = ""  # "" | name | steps | confirm
        self.name = ""
        self.steps: list[dict] = []

    def reset(self):
        self.stage, self.name, self.steps = "", "", []

    def handle(self, text: str) -> str | None:
        if self.stage:
            if _CANCEL.search(norm(text)):
                self.reset()
                return "Хорошо, отменяю."
            return {"name": self._name, "steps": self._steps, "confirm": self._confirm}[self.stage](text)
        if m := _FORGET.search(text):
            cmd = remove(m[1])
            return f"Забыл команду «{cmd['name']}»." if cmd else f"Команды «{clean_name(m[1])}» у меня нет."
        if _LIST.search(text):
            names = [c["name"] for c in load()]
            if not names:
                return "Выученных команд пока нет. Учить меня — словом «научись»."
            return "Я знаю команды: " + ", ".join(f"«{n}»" for n in names) + "."
        if not _START.search(text):
            return None
        if m := _ONE_PHRASE.search(text):
            self.name = clean_name(m[1])
            return self._steps(m[2])
        self.stage = "name"
        return "Отлично, учусь! Как назовём команду?"

    def _name(self, text: str) -> str:
        name = clean_name(text)
        if not name or len(name.split()) > 6:
            return "Название лучше покороче — два-три слова. Как назовём?"
        self.name, self.stage = name, "steps"
        return f"Команда «{name}». Что делать по этой команде — по порядку?"

    def _steps(self, text: str) -> str:
        self.stage = "steps"
        try:
            steps = self.plan(text)
        except Exception as e:
            self.reset()
            return f"Не получилось разобрать шаги: {e}"
        if not steps:
            return "Не понял шаги. Можно по-другому — например: открой Телеграм и включи музыку."
        self.steps, self.stage = steps, "confirm"
        exists = " Старую команду с таким названием заменю." if find(self.name) else ""
        return f"Понял так: {readback(steps)}.{exists} Сохранить?"

    def _confirm(self, text: str) -> str:
        if self.is_yes(text):
            add(self.name, self.steps)
            name = self.name
            self.reset()
            return f"Запомнил. Теперь по команде «{name}» всё сделаю."
        if _AGAIN.search(text):
            self.stage = "steps"
            return "Хорошо. Какие шаги — заново, по порядку?"
        self.reset()
        return "Хорошо, не сохраняю."
