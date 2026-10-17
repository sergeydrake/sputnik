"""Инструменты, которые LLM вызывает сама (function calling Ollama): таймеры, напоминания, заметки,
громкость, музыка, приложения, окна, система, папки и сайты, буфер обмена.

Каждый инструмент — функция с описанием в формате JSON Schema. Результат — короткий текст для модели:
она сама перескажет его пользователю словами.
"""

import json
import re
import shutil
import threading
import time
from urllib.parse import quote_plus
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Callable

from . import system, web
from .memory import Memory

_TOOLS: dict[str, tuple[Callable, dict]] = {}
SLOW: set[str] = set()  # инструменты, ответа которых приходится ждать (интернет) — Спутник предупредит
PRIVATE = {"clipboard"}  # результат не пишется в журнал и в память (в буфере бывают пароли)
CONTENT = {"documents", "mail"}  # текст прочитанного документа или письма — тоже: только заголовок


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
GUEST_TOOLS = {"set_timer", "volume", "media", "weather", "web_search", "read_page", "exchange_rate", "news",
               "more_tools", "play_music", "open_place"}

# Описания инструментов занимают контекст модели (17 штук — около 1400 токенов из 4096), поэтому модели
# показываем только ядро и группы, к которым относится фраза. Группа выбирается по словам фразы и остаётся
# ещё на STICKY реплик — для уточнений вроде «а завтра?». Если слова не угадали, модель может подключить
# группу через more_tools; а если она вызвала инструмент, которого не видит, Ollama выбросит вызов и ответ
# придёт пустым — тогда Brain.ask спрашивает ещё раз со всеми группами.
CORE = {"remember_fact", "forget_fact", "web_search", "more_tools"}
STICKY = 2
_GROUPS = {
    # группа: (что в ней — для more_tools, инструменты, слова-признаки по началу слова)
    "time": ("таймеры, напоминания, будильник",
             {"set_timer", "set_reminder", "list_reminders", "cancel_reminder"},
             r"таймер|напом|запланир|планы на|расписан|будильн|разбуд|засек|отмен|отлож|не дай забыть|не забыть|минут|секунд|полчаса|полминут|через|завтра в|"
             r"в \d|утром|вечером"),
    "notes": ("заметки: записать, прочитать, удалить",
              {"add_note", "list_notes", "delete_note"},
              r"замет|запис|запиш|сохрани|мысл|отметь|отметить|список покупок|купить|идея|идею|список дел|мои дела|дела на|сделано|вычеркн|удали"),
    "pc": ("компьютер: громкость, музыка (в том числе включить песню по названию), запуск приложений, "
           "папки и сайты",
           {"volume", "media", "open_app", "play_music", "open_place"},
           r"громк|потиш|погромч|убав|прибав|шумно|вруби|выруби|тише|громче|звук|музык|трек|песн|пауз|плеер|видео|следующ|предыдущ|включи|выключи|"
           r"продолж|открой|запусти|приложен|программ|играет|поставь|послушать|папк|загрузк|документы|рабочий стол|"
           r"сайт|ютуб|youtube|найди на|поищи на|вк\b|вконтакте|википеди|кинопоиск|карт|переводчик|почт|"
           r"[\w-]+\.(?:ru|com|org|net|рф|io)\b"),
    "system": ("окна, блокировка, сон, выключение и перезагрузка, заряд батареи, место на диске, буфер обмена",
               {"window", "computer", "clipboard", "dictation"},
               r"окн|сверн|разверн|закрой|переключ|вернись|рабоч|заблокир|блокир|экран|усып|сон\b|спящ|"
               r"выключи комп|выключи ноут|выключени|выключай|перезагру|ребут|заряд|батаре|аккумулятор|диск|"
               r"свободн|места|буфер|скопир|копир|перескажи|переведи|диктов|диктую|диктуй|продикт|надикт|напечатай|"
               r"печатай|набери|пиши за мной|запиши в окно"),
    "messages": ("отправить сообщение в Телеграм",
                 {"send_message"},
                 r"отправ|напиши|написать|сообщени|телеграм|телеге|телегу|tg\b|передай|скажи ему|скажи ей|пошли"),
    "calendar": ("календарь владельца и утренняя сводка",
                 {"calendar", "briefing"},
                 r"календар|встреч|расписан|что у меня|у меня (?:сегодня|завтра)|планы на|какие (?:у меня )?дела|"
                 r"занят|когда у меня|доброе утро|добрый день|сводк|утренн|созвон|совещани|запис[аь] к"),
    "documents": ("документы владельца на компьютере: найти, пересказать, открыть",
                  {"documents"},
                  r"документ|файл|договор|pdf|пдф|ворд|word|отч[её]т|справк|резюме|инструкци|акт\b|счет[аеу]?\b|"
                  r"сч[её]т на|квитанци|выписк|положени|приказ|служебк|заявлени"),
    "mail": ("почта владельца: новые письма, письма от отправителя, прочитать письмо",
             {"mail"},
             r"письм|почт|ящик|входящ|рассылк|e-?mail|имейл|мейл|ответил|пишет|писал|прислал|присылал|от кого|"
             r"(?:что-нибудь|что-то|ничего|новое|новенькое) от\b"),
    "web": ("интернет: погода, курсы валют, новости, чтение страниц и GitHub",
            {"weather", "read_page", "exchange_rate", "news"},
            r"погод|дожд|снег|температур|градус|прогноз|зонт|холодн|тепло|курс|доллар|евро|юан|валют|рубл|"
            r"новост|что нового|в мире|творится|происходит|сайт|страниц|ссылк|адрес|гитхаб|github|http|репозитор|прочитай|статья|статью"),
}
# Если все группы не влезают в контекст — какие подключать первыми (см. Tools.attach_all)
PRIORITY = ("time", "pc", "web", "notes", "calendar", "system", "messages", "mail", "documents")
GROUPS: dict[str, tuple[str, set[str], re.Pattern]] = {
    name: (about, names, re.compile(rf"\b(?:{words})", re.I)) for name, (about, names, words) in _GROUPS.items()}


def schema_tokens(schemas: list[dict]) -> float:
    """Сколько токенов займут описания инструментов: у T-lite около 4,3 символа на токен (с запасом)."""
    return len(json.dumps(schemas, ensure_ascii=False)) / 4.3


def all_schemas() -> list[dict]:
    """Описания всех инструментов — например, чтобы перевести шаги выученной команды в вызовы."""
    return [schema for _, schema in _TOOLS.values()]


def groups_for(text: str) -> set[str]:
    """Группы инструментов, о которых, судя по словам, эта фраза."""
    return {name for name, (_, _, words) in GROUPS.items() if words.search(text)}


def group_of(tool_name: str) -> str | None:
    return next((name for name, (_, names, _) in GROUPS.items() if tool_name in names), None)


class Tools:
    def __init__(self, memory: Memory, llm: Callable[[str], str], allowed: set[str] | None = None):
        self.memory = memory
        self.llm = llm  # отдельный запрос к модели: например, выжимка из длинной страницы
        self.allowed = allowed  # None — все инструменты
        self._recent: list[set[str]] = []  # группы последних реплик, свежие в конце
        self.active: set[str] = set()  # группы, которые модель видит в этом ответе
        self.turn = 0  # номер реплики пользователя
        self.said = ""  # последняя реплика пользователя: «да» для подтверждения проверяется по ней, а не по модели
        # ждёт подтверждения: (что, над чем, номер реплики, (инструмент, параметры) — чтобы выполнить по «да»)
        self.pending: tuple[str, str, int, tuple[str, dict]] | None = None
        self._calling: tuple[str, dict] = ("", {})
        self.dictating = False  # речь пользователя печатается в активное окно (см. Assistant.run_voice)
        self.typed = 0  # сколько фраз напечатано в этой диктовке: между ними нужен пробел
        self.dictation_window: dict | None = None  # окно, выбранное в начале диктовки: печатаем только в него
        self.outbox = ""  # текст сообщения, которое ждёт подтверждения
        self.command_rest: tuple[str, list[dict]] | None = None  # выученная команда ждёт «да»: (название, оставшиеся шаги)
        self.docs_found: list = []  # документы из последнего поиска: «открой второй»
        self.mail_found: list[str] = []  # письма (UID) из последнего списка: «прочитай первое»
        self.calendar_turn = -9  # реплика, на которую смотрели календарь: «а на выходных?» после неё — тоже о нём

    def route(self, text: str):
        """Новая реплика пользователя: подключить группы по её словам и группы недавних реплик."""
        self._recent = (self._recent + [groups_for(text)])[-(STICKY + 1):]
        self.active = set().union(*self._recent)
        self.turn += 1
        self.said = text

    def attach(self, group: str):
        """Подключить группу до конца ответа (и на STICKY следующих реплик)."""
        if group in GROUPS:
            self.active.add(group)
            if self._recent:
                self._recent[-1].add(group)

    def attach_all(self, budget: float = float("inf")):
        """Подключить все группы, сколько влезет в budget токенов: все вместе (около 3000 токенов) с системным
        промптом уже не помещаются в LLM_CTX. Сначала — группы, о которых чаще всего просят."""
        for group in sorted(GROUPS, key=lambda g: (g not in self.active, PRIORITY.index(g))):
            names = self.visible() | GROUPS[group][1]
            if group in self.active or schema_tokens([sc for n, (_, sc) in _TOOLS.items() if n in names]) <= budget:
                self.attach(group)

    def forget_routes(self):
        """Новый разговор — прошлые темы не тянем."""
        self._recent, self.active = [], set()
        self.pending = None
        self.dictating = False

    def confirmed(self) -> tuple[str, dict] | None:
        """Пользователь только что ответил «да» на вопрос-подтверждение: вызов, который надо выполнить.

        Выполняет его код, а не модель: модель на «да» иногда отвечает «отправлено», ничего не вызвав."""
        p = self.pending
        if p and self.turn == p[2] + 1 and is_yes(self.said):
            return p[3]
        return None

    def declined(self) -> bool:
        """Пользователь только что ответил «нет» на вопрос-подтверждение. Отвечает код: модель на «нет»
        иногда повторяет свою прошлую реплику («Запомнил…»)."""
        p = self.pending
        if p and self.turn == p[2] + 1 and _DECLINE.fullmatch(" ".join(re.sub(r"[^\w\s]+", " ", self.said.lower()).split())):
            self.pending = None
            return True
        return False

    def visible(self) -> set[str]:
        names = set(CORE).union(*(GROUPS[g][1] for g in self.active))
        return names if self.allowed is None else names & self.allowed

    @property
    def schemas(self) -> list[dict]:
        visible = self.visible()
        return [schema for name, (_, schema) in _TOOLS.items() if name in visible]

    def call(self, name: str, arguments: dict | str) -> str:
        if name not in _TOOLS or (self.allowed is not None and name not in self.allowed):
            return f"Ошибка: инструмента {name} нет."
        if isinstance(arguments, str):
            arguments = json.loads(arguments or "{}")
        if (group := group_of(name)) and group not in self.active:
            self.attach(group)  # модель знала инструмент по имени — подключаем его группу на следующий раунд
        self._calling = (name, arguments)
        try:
            return _TOOLS[name][0](self, **arguments)
        except TypeError as e:
            return f"Ошибка в параметрах: {e}"
        except Exception as e:  # модель должна узнать о сбое и честно сказать о нём
            return f"Ошибка: {e}"


@tool("Подключить группу инструментов, если нужного сейчас нет среди доступных. Группы: "
      + "; ".join(f"{name} — {about}" for name, (about, _, _) in GROUPS.items()) + ".",
      group={"type": "string", "enum": list(GROUPS)})
def more_tools(self: Tools, group: str) -> str:
    if group not in GROUPS:
        return f"Группы {group} нет."
    self.attach(group)
    names = sorted(GROUPS[group][1] if self.allowed is None else GROUPS[group][1] & self.allowed)
    if not names:
        return "Эти инструменты сейчас недоступны."
    return f"Подключено: {', '.join(names)}. Теперь вызови нужный."


# Формы дней недели целиком: просто «сред» совпало бы со «средством»
_WEEKDAY_FORMS = (r"понедельник[аи]?", r"вторник[аи]?", r"сред[аыу]", r"четверг[аи]?", r"пятниц[аыу]",
                  r"суббот[аыу]", r"воскресень[еяю]")
_NUMBER_WORDS = {"один": 1, "одни": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
                 "восемь": 8, "девять": 9, "десять": 10}
_WEEKDAY_NAMES = ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье")
_DAY_WORDS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}


def spoken_day(text: str, today=None):
    """День из слов пользователя: «завтра», «в пятницу», «через три дня»; None — дня в словах нет.
    Модель путает дни недели с датами (ставила «в пятницу» на прошедшую), поэтому считаем сами."""
    today = today or datetime.now().date()
    low = text.lower().replace("ё", "е")
    if m := re.search(r"\bчерез\s+(?:(\d+|\w+)\s+)?(дн|день|сут|недел)", low):
        n = int(m[1]) if m[1] and m[1].isdigit() else _NUMBER_WORDS.get(m[1] or "один")
        if n:
            return today + timedelta(days=n * (7 if m[2] == "недел" else 1))
    for word, n in _DAY_WORDS.items():
        if re.search(rf"\b{word}\b", low):
            return today + timedelta(days=n)
    for wd, form in enumerate(_WEEKDAY_FORMS):
        if m := re.search(rf"\b(следующ\w*\s+)?{form}\b", low):
            ahead = (wd - today.weekday()) % 7 or 7  # «в пятницу» в пятницу — значит, через неделю
            if m[1] and ahead < 7 and wd >= today.weekday():
                ahead += 7  # «в следующую пятницу» в среду — не послезавтра, а через неделю
            return today + timedelta(days=ahead)
    return None


def _hhmm(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    day = (dt.date() - datetime.now().date()).days
    when = {0: "сегодня", 1: "завтра", 2: "послезавтра"}.get(day)
    if not when:
        when = f"{'во' if dt.weekday() == 1 else 'в'} {_WEEKDAY_NAMES[dt.weekday()]}, {dt:%d.%m}" if day < 7 \
            else f"{dt:%d.%m.%Y}"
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
    rid = self.memory.add_reminder("timer", label.strip() or f"таймер на {_accusative(_duration_words(total))}",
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
        said = spoken_day(self.said, now.date())  # день из слов пользователя важнее даты, которую придумала модель
        date = f"{said:%Y-%m-%d}" if said else date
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
    return f"Напоминание №{rid} «{text.strip()}» поставлено, сработает {_hhmm(due.timestamp())}."


@tool("Список несработавших таймеров и напоминаний.")
def list_reminders(self: Tools) -> str:
    items = self.memory.reminders()
    if not items:
        return "Активных таймеров и напоминаний нет."
    now = time.time()
    lines = []
    for rid, kind, text, due in items:
        if kind == "timer":
            left = due - now
            # «1 мин 54 с» модель пересказывает как «чуть больше минуты» — даём округлённо
            lines.append(f"№{rid} таймер ({text}), осталось {_duration(left if left < 90 else round(left / 60) * 60)}")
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


# --- громкость, плеер, приложения: реализация своя у каждой системы (sputnik/system) ---

def _volume_state() -> str:
    level, muted = system.volume_get()
    return f"Громкость {level}%" + (", звук выключен" if muted else "")


@tool("Громкость звука на компьютере: узнать, установить, прибавить, убавить, выключить или включить звук.",
      action={"type": "string", "enum": ["get", "set", "up", "down", "mute", "unmute"]},
      level={"type": "integer", "description": "Для set — уровень 0–100, для up/down — шаг в процентах "
                                                "(по умолчанию 10)", "optional": True})
def volume(self: Tools, action: str, level: int | None = None) -> str:
    if action == "set":
        if level is None:
            return "Ошибка: для set нужен level."
        system.volume_set(max(0, min(int(level), 100)))
    elif action in ("up", "down"):
        step = int(level or 10)
        system.volume_step(step if action == "up" else -step)
    elif action in ("mute", "unmute"):
        system.volume_mute(action == "mute")
    return _volume_state()


@tool("Управление музыкой и видео, которые уже открыты в плеере или браузере: пауза, продолжить, "
      "следующий или предыдущий трек, что сейчас играет. Запустить музыкальное приложение — open_app.",
      action={"type": "string", "enum": ["play", "pause", "toggle", "next", "previous", "status"]})
def media(self: Tools, action: str) -> str:
    return system.media(action) or "Ни один плеер сейчас не открыт: включить нечего."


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
    apps = system.apps()
    scored = []
    for app_id, names in apps.items():
        best = max(_match(w, n) for w in variants for n in names)
        scored.append((best, -len(names[0]), app_id))  # при равенстве — приложение с коротким названием
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 0.75:
        guesses = ", ".join(apps[a][0] for _, _, a in scored[:3])
        return f"Приложение «{name}» не найдено. Похожие: {guesses}."
    app_id = scored[0][2]
    system.launch(app_id)
    return f"Запускаю {apps[app_id][0]}."


# --- подтверждение опасного: выключить, перезагрузить, закрыть окно ---

_YES = re.compile(r"^\W*(да|ага|угу|конечно|точно|давай|подтверждаю|выключай|перезагружай|закрывай|верно|"
                  r"так точно|ну да|да,|yes)\b", re.I)
# «Да нет», «конечно нет», «давай не будем», «да, но поменяй текст» — не согласие
_NO = re.compile(r"\b(?:нет|не|ни|неа|отмен\w*|стоп|погоди|подожди|передумал\w*|но)\b", re.I)


_DECLINE = re.compile(r"(?:ну |да )?(?:нет|не надо|не нужно|не стоит|не будем|неа|отмена|отмени|передумал\w*)"
                     r"(?: (?:нет|не надо|не нужно|спасибо|пока|отмена))*")


def is_yes(text: str) -> bool:
    """Ответ — согласие: начинается с «да», «конечно», «давай»… и в нём нет отрицания или оговорки."""
    return bool(_YES.search(text)) and not _NO.search(text.replace("ё", "е"))


def _confirm(self: Tools, what: str, target: str, question: str) -> str | None:
    """None — можно выполнять: пользователь уже ответил «да» на этот вопрос. Иначе — текст для модели.

    Решает код, а не модель: «да» должно прозвучать в следующей реплике пользователя после вопроса."""
    p = self.pending
    if p and p[0] == what and p[1] == target and self.turn == p[2] + 1 and is_yes(self.said):
        self.pending = None
        return None
    self.pending = (what, target, self.turn, self._calling)
    return (f"Не выполнено: нужно подтверждение. Задай пользователю дословно вопрос «{question}» и ничего больше. "
            f"Если он ответит «да», вызови этот инструмент ещё раз с теми же параметрами.")


# --- окна ---

# Как люди называют программы, а как они называются в системе (заголовок окна или имя программы)
_WINDOW_ALIASES = {
    "браузер": "browser chrome chromium firefox yandex edge safari opera vivaldi brave",
    "интернет": "browser chrome chromium firefox yandex edge safari opera",
    "терминал": "terminal konsole iterm alacritty kitty powershell cmd",
    "консол": "terminal konsole powershell cmd",
    "файл": "nautilus explorer finder dolphin thunar files",
    "проводник": "explorer nautilus finder",
    "телеграм": "telegram", "ватсап": "whatsapp", "дискорд": "discord", "скайп": "skype", "зум": "zoom",
    "почт": "thunderbird outlook mail", "музык": "spotify music rhythmbox yandex music", "спотифай": "spotify",
    "калькулятор": "calculator calc", "блокнот": "notepad gedit text editor textedit", "ворд": "word writer",
    "эксель": "excel calc", "код": "code", "вс код": "code", "стим": "steam", "обс": "obs", "плеер": "vlc player mpv",
    "настройк": "settings control center параметры", "спутник": "sputnik спутник",
}


# Как назвать программу вслух («печатаю в …»): часть имени программы → название в винительном падеже
_SPOKEN_APPS = [("telegram", "Телеграм"), ("whatsapp", "Ватсап"), ("discord", "Дискорд"), ("yandex", "Яндекс Браузер"),
                ("chrom", "браузер"), ("firefox", "браузер"), ("edge", "браузер"), ("safari", "браузер"),
                ("terminal", "терминал"), ("konsole", "терминал"), ("powershell", "терминал"), ("code", "VS Code"),
                ("winword", "Word"), ("word", "Word"), ("libreoffice", "LibreOffice"), ("thunderbird", "почту"),
                ("outlook", "почту"), ("gedit", "текстовый редактор"), ("notepad", "блокнот"), ("textedit", "TextEdit"),
                ("nautilus", "файлы"), ("explorer", "проводник"), ("obsidian", "Obsidian"), ("notion", "Notion")]


def _spoken_app(w: dict) -> str:
    app = w["app"].lower()
    name = next((spoken for part, spoken in _SPOKEN_APPS if part in app), None)
    return name or "окно «" + re.sub(r"[\u200e\u2068\u2069]", "", w["title"]).split(" — ")[0].strip()[:40] + "»"


def _window_names(w: dict) -> str:
    return f"{w['title']} {w['app']}".lower().replace("-", " ").replace(".", " ")


def _find_window(name: str, wins: list[dict]) -> dict | None:
    wanted = name.strip().lower()
    words = {wanted, wanted.translate(_TRANSLIT)}
    for stem, alias in _WINDOW_ALIASES.items():
        if stem in wanted:
            words.update(alias.split())
    best, score = None, 0.0
    for w in wins:
        hay = _window_names(w)
        s = max((1.0 if word in hay else max((SequenceMatcher(None, word, h).ratio() for h in hay.split()), default=0)
                 for word in words), default=0)
        if s > score:
            best, score = w, s
    return best if score >= 0.8 else None


def _own(w: dict) -> bool:
    import os

    return w["pid"] == os.getpid() or "sputnik" in w["app"].lower()


def _target(wins: list[dict]) -> dict | None:
    """Окно, о котором речь, если названия нет: активное, но не окно самого Спутника — тогда то, что под ним."""
    others = [w for w in wins if not _own(w)]
    return next((w for w in others if w["active"]), others[0] if others else None)


def _title(w: dict) -> str:
    title = re.sub(r"[‎⁨⁩]", "", w["title"]).strip()
    return f"«{title[:60]}»" + (f" ({w['app']})" if w["app"] and w["app"].lower() not in title.lower() else "")


@tool("Окна программ на компьютере: list — список, activate — переключиться на окно, minimize — свернуть, "
      "maximize — развернуть на весь экран, restore — вернуть обычный размер, close — закрыть, "
      "show_desktop — свернуть все окна. Без name — текущее окно.",
      action={"type": "string", "enum": ["list", "activate", "minimize", "maximize", "restore", "close",
                                         "show_desktop"]},
      name={"type": "string", "description": "Программа или окно, как сказал пользователь («браузер», "
                                             "«телеграм»)", "optional": True})
def window(self: Tools, action: str, name: str = "") -> str:
    if action == "show_desktop":
        system.show_desktop()
        return "Все окна свёрнуты, виден рабочий стол."
    wins = system.windows()
    if action == "list":
        return "Открытые окна: " + "; ".join(_title(w) for w in wins if not _own(w)) if wins else "Открытых окон нет."
    w = _find_window(name, wins) if name else _target(wins)
    if not w:
        if name:
            return (f"Окна «{name}» нет. Открыты: " + "; ".join(_title(x) for x in wins if not _own(x))
                    + ". Если программа не запущена — open_app.")
        return "Открытых окон нет."
    if action == "close":
        if _own(w):
            return "Своё окно Спутник не закрывает: это делает пользователь сам."
        spoken = re.sub(r"[\u200e\u2068\u2069]", "", w["title"]).split(" — ")[0].strip()[:50] or w["app"]
        if (ask := _confirm(self, "close", str(w["id"]), f"Мне закрыть окно «{spoken}»?")):
            return ask
    system.window_do(w["id"], action)
    done = {"activate": "Переключился на", "minimize": "Свернул", "maximize": "Развернул", "restore": "Восстановил",
            "close": "Закрыл"}[action]
    note = " Если в нём было несохранённое, программа сама спросит, сохранить ли." if action == "close" else ""
    return f"{done} окно {_title(w)}.{note}"


# --- система: блокировка, сон, выключение, батарея, диск ---

_shutdown: dict = {}  # {"timer": threading.Timer, "action": ..., "at": time} — одно на всю программу
_POWER = {"shutdown": "выключение", "restart": "перезагрузка"}


@tool("Компьютер: заблокировать экран (lock), усыпить (sleep), выключить (shutdown) или перезагрузить (restart) — "
      "через minutes минут (по умолчанию 1), отменить выключение (cancel), заряд батареи (battery), "
      "свободное место на диске (disk).",
      action={"type": "string", "enum": ["lock", "sleep", "shutdown", "restart", "cancel", "battery", "disk"]},
      minutes={"type": "number", "description": "Для shutdown/restart: через сколько минут", "optional": True})
def computer(self: Tools, action: str, minutes: float = 1) -> str:
    if action == "lock":
        system.lock_screen()
        return "Экран заблокирован."
    if action == "sleep":
        threading.Timer(3, system.suspend).start()  # успеть сказать ответ
        return "Через три секунды компьютер уснёт."
    if action == "battery":
        bat = system.battery()
        if not bat:
            return "Батареи нет: компьютер работает от сети."
        return f"Заряд {bat[0]}%, " + ("заряжается или подключён к сети." if bat[1] else "работает от батареи.")
    if action == "disk":
        from pathlib import Path

        usage = shutil.disk_usage(Path.home())
        return (f"Свободно {usage.free / 2**30:.0f} ГБ из {usage.total / 2**30:.0f} ГБ "
                f"(занято {usage.used / usage.total:.0%}).")
    if action == "cancel":
        if not _shutdown:
            return "Выключение не запланировано, отменять нечего."
        _shutdown.pop("timer").cancel()
        what = _POWER[_shutdown.pop("action")]
        _shutdown.clear()
        return f"{what.capitalize()} отменено."
    minutes = max(0.5, float(minutes or 1))
    word = "Мне выключить" if action == "shutdown" else "Мне перезагрузить"
    when = _after(int(minutes * 60))
    if (ask := _confirm(self, action, str(minutes), f"{word} компьютер {when}?")):
        return ask
    if _shutdown:
        _shutdown.pop("timer").cancel()
    timer = threading.Timer(minutes * 60, system.power, args=(action,))
    timer.daemon = True
    timer.start()
    _shutdown.update(timer=timer, action=action, at=time.time() + minutes * 60)
    return (f"{_POWER[action].capitalize()} {when}. Скажи пользователю, что отменить можно словами "
            f"«отмени выключение». Несохранённое в программах лучше сохранить.")


def _accusative(words: str) -> str:
    """«одна минута тридцать секунд» → «одну минуту тридцать секунд» (после «через», «на»)."""
    for nom, acc in (("одна минута", "одну минуту"), ("одна секунда", "одну секунду"), ("минута", "минуту"),
                     ("секунда", "секунду")):
        words = re.sub(rf"\b{nom}\b", acc, words)
    return words


def _after(seconds: int) -> str:
    """«через минуту», «через две минуты», «через одну минуту тридцать секунд»."""
    if seconds == 60:
        return "через минуту"
    return f"через {_accusative(_duration_words(seconds))}"


# --- папки и сайты ---

_FOLDERS = {"домашн": "home", "дом": "home", "рабоч": "desktop", "документ": "documents", "загрузк": "downloads",
            "скачан": "downloads", "музык": "music", "картинк": "pictures", "изображен": "pictures",
            "фото": "pictures", "видео": "videos", "фильм": "videos"}

# сайт: (адрес, адрес поиска с {q} или None)
_SITES = {
    "ютуб": ("https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "youtube": ("https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "яндекс": ("https://ya.ru", "https://ya.ru/search/?text={q}"),
    "гугл": ("https://www.google.com", "https://www.google.com/search?q={q}"),
    "вк": ("https://vk.com", "https://vk.com/search?c%5Bq%5D={q}"),
    "вконтакте": ("https://vk.com", "https://vk.com/search?c%5Bq%5D={q}"),
    "википеди": ("https://ru.wikipedia.org", "https://ru.wikipedia.org/w/index.php?search={q}"),
    "гитхаб": ("https://github.com", "https://github.com/search?q={q}"),
    "github": ("https://github.com", "https://github.com/search?q={q}"),
    "кинопоиск": ("https://www.kinopoisk.ru", "https://www.kinopoisk.ru/index.php?kp_query={q}"),
    "авито": ("https://www.avito.ru", "https://www.avito.ru/rossiya?q={q}"),
    "озон": ("https://www.ozon.ru", "https://www.ozon.ru/search/?text={q}"),
    "вайлдберриз": ("https://www.wildberries.ru", "https://www.wildberries.ru/catalog/0/search.aspx?search={q}"),
    "маркет": ("https://market.yandex.ru", "https://market.yandex.ru/search?text={q}"),
    "карт": ("https://yandex.ru/maps", "https://yandex.ru/maps/?text={q}"),
    "переводчик": ("https://translate.yandex.ru", "https://translate.yandex.ru/?text={q}"),
    "яндекс почт": ("https://mail.yandex.ru", None),
    "почт": ("https://mail.yandex.ru", None),
    "gmail": ("https://mail.google.com", None),
    "госуслуг": ("https://www.gosuslugi.ru", None),
    "хабр": ("https://habr.com", "https://habr.com/ru/search/?q={q}"),
    "яндекс музык": ("https://music.yandex.ru", "https://music.yandex.ru/search?text={q}"),
}


def _open_url(url: str):
    system.open_path(url)  # браузер по умолчанию; webbrowser на Linux иногда выбирает не тот


@tool("Открыть папку (загрузки, документы, рабочий стол, музыка, картинки, видео, домашняя) или сайт "
      "(ютуб, вк, яндекс, википедия, кинопоиск, карты, почта, озон… или адрес вида habr.com) в браузере; "
      "query — что найти на этом сайте. Песню или музыку включает play_music.",
      target={"type": "string", "description": "Папка или сайт, как сказал пользователь"},
      query={"type": "string", "description": "Что найти на сайте, если пользователь просил", "optional": True})
def open_place(self: Tools, target: str, query: str = "") -> str:
    t = target.strip().lower()
    if not query:
        for stem, kind in _FOLDERS.items():
            if t.startswith(stem) or f" {stem}" in f" {t}":
                if self.allowed is not None:
                    return "Папки компьютера открывает только владелец."
                path = system.user_dir(kind)
                system.open_path(str(path))
                return f"Открыл папку {path.name or path}."
    site = next((v for k, v in sorted(_SITES.items(), key=lambda kv: -len(kv[0])) if k in t), None)
    if not site and (m := re.search(r"[\w.-]+\.[a-zа-я]{2,}(?:/\S*)?", t)):
        url = m.group(0)
        site = (url if url.startswith("http") else f"https://{url}", None)
    if not site:
        return (f"Не знаю, что открыть по «{target}». Папки: загрузки, документы, рабочий стол, музыка, картинки, "
                f"видео. Сайты: {', '.join(k for k in _SITES if k.isalpha())} или адрес.")
    home, search = site
    if query and search:
        _open_url(search.format(q=quote_plus(query)))
        return f"Открыл поиск «{query}» на сайте {home.split('//')[1]}."
    _open_url(home)
    return f"Открыл {home.split('//')[1]}" + (" (искать на этом сайте не умею, открыл главную)." if query else ".")


# --- музыка по названию: первый подходящий ролик YouTube ---

_MUSIC_WORDS = re.compile(r"музык|песн|альбом|сборник|плейлист|mix|микс|джаз|рок|рэп|классик|саундтрек|"
                          r"концерт|хиты|лучшее|official|клип|song|music", re.I)

# «Включи песню Сергей Дрейк», «поставь музыку для работы», «включи «Группа крови»» — код зовёт play_music сам:
# модель на такие просьбы иногда отвечает «сейчас включу», ничего не вызвав.
_MUSIC_ASK = re.compile(
    r"^(?:(?:а|ну|давай|пожалуйста|сэр|можешь|слушай|ка)[\s,]+)*(?:включи|поставь|вруби|запусти|сыграй)(?:ка)?"
    r"(?:[\s,]+(?:мне|нам|пожалуйста|ка))*[\s,]+(?P<what>(?:песню|песенку|песни|музыку|трек|альбом|группу|"
    r"исполнителя|плейлист)\s+)?(?P<query>.+?)[\s.!?]*$", re.I)
_NOT_MUSIC = re.compile(r"^(?:таймер|напомин|будильник|свет|звук|громк|компьютер|ноутбук|режим|диктовк|микрофон|"
                        r"телевизор|приложени|программ|калькулятор|браузер|сайт|ютуб|youtube|видео|окно|папк)", re.I)
_ANY = re.compile(r"^(?:какую[\s-]?нибудь|что[\s-]?нибудь|что[\s-]?то|любую|какую[\s-]?то|чего[\s-]?нибудь)"
                  r"(?:\s+(?:песню|музыку|трек))?$", re.I)


def music_request(text: str) -> str | None:
    """Что включить, если фраза — просьба включить музыку с названием; иначе None (решает модель).
    Без слова «песню/музыку» название должно быть в кавычках: «включи кино» — может быть и не про песню."""
    m = _MUSIC_ASK.match(text.strip())
    if not m:
        return None
    what, query = (m.group("what") or "").strip().lower(), m.group("query").strip(" ,.!?«»\"")
    quoted = bool(re.search(r"[«\"]", m.group("query")))
    if not query or _ANY.match(query) or _NOT_MUSIC.match(query) or not (what or quoted):
        return None
    query = re.sub(r"[«»\"]", " ", query)
    if what in ("музыку", "плейлист"):  # «музыку для работы» — слово «музыка» в поиске нужно
        query = f"музыка {query}"
    return " ".join(query.split())


@tool("Включить песню, исполнителя, альбом или музыку по настроению по названию: находит на YouTube и открывает "
      "в браузере, музыка начинает играть. Пауза и следующий трек потом — media.", slow=True,
      query={"type": "string", "description": "Что включить: «Кино Группа крови», «спокойный джаз»"})
def play_music(self: Tools, query: str) -> str:
    # Без уточнения YouTube на имя исполнителя («Шаман») часто находит не музыку, а одноимённые передачи
    search = query if _MUSIC_WORDS.search(query) else f"{query} песня"
    page = web.client.get("https://www.youtube.com/results", params={"search_query": search},
                          headers={"Accept-Language": "ru-RU,ru;q=0.9"}).text
    m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"',
                  page, re.S)
    if not m:
        _open_url(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        return f"Готового ролика не нашёл, открыл поиск «{query}» на YouTube — выбрать придётся вручную."
    title = json.loads(f'"{m.group(2)}"')
    _open_url(f"https://www.youtube.com/watch?v={m.group(1)}")
    return (f"Открыл в браузере YouTube: «{title}». Музыка начнёт играть через несколько секунд — так и скажи, "
            f"не говори, что уже играет.")


# --- буфер обмена ---

_CLIP_SHORT = 1500  # столько знаков отдаём модели целиком; длинное — выжимкой, как страницу


@tool("Буфер обмена: read — прочитать то, что пользователь скопировал («скопированное», «что я скопировал», "
      "«из буфера»), чтобы прочитать вслух, пересказать, перевести или ответить на вопрос; write — скопировать текст.",
      action={"type": "string", "enum": ["read", "write"]},
      question={"type": "string", "description": "Для read: что нужно сделать со скопированным", "optional": True},
      text={"type": "string", "description": "Для write: что скопировать", "optional": True})
def clipboard(self: Tools, action: str, question: str = "", text: str = "") -> str:
    if action == "write":
        if not text:
            return "Ошибка: для write нужен text."
        system.clipboard_set(text)
        return "Скопировано в буфер обмена."
    content = system.clipboard_get().strip()
    if not content:
        return "Буфер обмена пуст (или в нём не текст, а картинка)."
    if len(content) <= _CLIP_SHORT:
        return f"В буфере обмена ({len(content)} знаков):\n{content}"
    # «перескажи» или «переведи» — не вопрос к тексту: из кусков выжимаем главное, а дальше модель сделает остальное
    task = "главное содержание этого текста" + (f" (пользователь просит: {question})" if question else "")
    return _digest("", content, task, self.llm, source="Скопированный текст")


# --- диктовка: печатать в активное окно через буфер обмена ---

_TERMINALS = re.compile(r"terminal|konsole|kitty|alacritty|xterm|tilix|terminator|wezterm|iterm", re.I)


_clip_lock = threading.Lock()
_clip_restore: dict = {}  # {"timer", "saved"}: исходный буфер вернём после последней вставки серии


def _typing_window(target: dict | None = None) -> dict:
    """Окно, куда печатать: target, если задано, иначе активное, а если активно окно Спутника — то, что под ним.
    Нужное окно делаем активным: вставка идёт туда, где фокус."""
    wins = system.windows()
    active = next((w for w in wins if w["active"]), None)
    if target:
        target = next((w for w in wins if w["id"] == target["id"]), None)
        if not target:
            raise RuntimeError("окно, куда шла диктовка, закрыто")
    elif active and not _own(active):
        return active
    else:
        target = _target(wins)
        if not target:
            raise RuntimeError("нет окна, куда печатать")
    if not (active and active["id"] == target["id"]):
        system.window_do(target["id"], "activate")
        time.sleep(0.4)
    return target


def type_text(text: str, target: dict | None = None) -> str:
    """Вставить текст в окно (по умолчанию — активное). Что было в буфере обмена, возвращаем на место."""
    active = _typing_window(target)
    with _clip_lock:
        if "timer" in _clip_restore:
            _clip_restore.pop("timer").cancel()  # серия вставок: исходный буфер уже сохранён
        else:
            try:
                _clip_restore["saved"] = system.clipboard_get()
            except Exception:
                _clip_restore["saved"] = None
        system.clipboard_set(text)
        time.sleep(0.15)  # буфер должен успеть смениться до нажатия
        system.paste(terminal=bool(active and _TERMINALS.search(active["app"])))
        # программа забирает вставку не мгновенно: старый буфер вернём чуть позже
        timer = threading.Timer(1.0, lambda: _restore_clipboard(timer))
        timer.daemon = True
        _clip_restore["timer"] = timer
        timer.start()
    return _title(active)


def _restore_clipboard(timer):
    with _clip_lock:
        if _clip_restore.get("timer") is not timer:
            return  # пока ждали, началась новая вставка — вернём после неё
        _clip_restore.pop("timer")
        saved = _clip_restore.pop("saved", None)
        if saved:
            system.clipboard_set(saved)


@tool("Диктовка в активное окно (документ, письмо, сообщение): start — пользователь хочет диктовать («диктую», "
      "«продиктую письмо»), дальше всё сказанное печатается, пока он не скажет «конец диктовки»; "
      "type — один раз напечатать text («напечатай …»). Сам ничего не отправляет.",
      action={"type": "string", "enum": ["start", "type"]},
      text={"type": "string", "description": "Для type: что напечатать, дословно", "optional": True},
      window={"type": "string", "description": "В какую программу печатать, если пользователь назвал "
                                               "(«телеграм», «ворд»)", "optional": True})
def dictation(self: Tools, action: str, text: str = "", window: str = "") -> str:
    target = None
    if window:
        target = _find_window(window, system.windows())
        if not target:
            return f"Окна «{window}» нет — пусть пользователь откроет его (или open_app) и повторит."
    if action == "type":
        if not text:
            return "Ошибка: для type нужен text."
        return f"Напечатал в окно {type_text(text, target)}. Ничего не отправлено — отправляет пользователь сам."
    try:
        active = _typing_window(target)
    except RuntimeError as e:
        return f"Диктовка не включена: {e}."
    self.dictating, self.typed, self.dictation_window = True, 0, active
    where = _spoken_app(active) if active else "активное окно"
    return (f"Диктовка включена, текст пойдёт в {where}. Скажи дословно: «Печатаю в {where}. Диктуйте.» — "
            f"и больше ничего. Закончить — «конец диктовки». Отправляет пользователь сам.")


# --- сообщения: Телеграм от имени владельца (sputnik/telegram.py) ---

@tool("Отправить сообщение в Телеграм человеку или в чат от имени пользователя. Прежде чем отправить, "
      "инструмент сам попросит подтверждения.",
      to={"type": "string", "description": "Кому — как сказал пользователь («Ване», «маме», «в чат Семья»)"},
      text={"type": "string", "description": "Текст сообщения дословно, без «передай, что»"})
def send_message(self: Tools, to: str, text: str) -> str:
    from . import telegram

    text = text.strip()
    if not text:
        return "Ошибка: пустое сообщение."
    who = re.sub(r"^(в\s+)?(чат|группу|группа)\s+", "", to.strip(), flags=re.I)
    chat, similar = telegram.find(who)
    if not chat:
        if similar:
            return f"Не уверен, кому именно: {', '.join(c['name'] for c in similar)}. Спроси пользователя."
        return f"В Телеграме не нашёл «{to}». Спроси, как этот контакт записан."
    p = self.pending
    if p and p[0] == "send" and p[1] == str(chat["id"]) and self.turn == p[2] + 1:
        text = self.outbox  # «да» на вопрос: отправляем то, что пользователь подтвердил, а не пересказ модели
    if (ask := _confirm(self, "send", str(chat["id"]), f"Кому: {chat['name']}. Текст: «{text}». Отправить?")):
        self.outbox = text
        return ask
    telegram.send(chat, text)
    return f"Отправлено в Телеграм: {chat['name']} — «{text}»."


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
def weather(self: Tools, city: str = "", days: int = 2) -> str:
    from . import config

    city = city or config.HOME_CITY  # выученная команда без города — город из настроек на момент запуска
    if not city:
        return "Город не назван, а в настройках Спутника (раздел «Календарь и сводка») он не задан."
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


_READ_PROMPT = """Ниже — текст {part}{what}.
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
    return _digest(title, text, question, self.llm)


def _digest(title: str, text: str, question: str, llm: Callable[[str], str], source: str = "", what: str = "") -> str:
    """Длинный текст не помещается в контекст целиком: читаем кусками и выжимаем из каждого нужное."""
    size, max_parts = 6000, 4
    parts = [text[i:i + size] for i in range(0, len(text), size)][:max_parts]
    found = []
    what = what or ("скопированного пользователем текста" if source else f"веб-страницы «{title}»")
    for n, part in enumerate(parts, 1):
        label = f"части {n} из {len(parts)} " if len(parts) > 1 else ""
        answer = llm(_READ_PROMPT.format(part=label, what=what, question=question, text=part,
                                         limit=150 if len(parts) > 1 else 250)).strip()
        if answer and not answer.upper().startswith("НЕТ"):
            found.append(answer)
    tail = " (текст длинный, прочитано только начало)" if len(text) > size * max_parts else ""
    source = source or f"Страница «{title}»"
    if not found:
        return f"{source}: ответа на вопрос не нашлось{tail}."
    return f"{source}{tail}:\n" + "\n".join(found)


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
    items = _headlines()
    if not items:
        return "Не удалось получить новости."
    if topic:
        stem = topic.lower()[:max(4, len(topic) - 2)]  # грубая основа слова: «выборах» → «выбор»
        items = [it for it in items if stem in (it[0] + " " + it[1]).lower()]
        if not items:
            return f"Свежих новостей по теме «{topic}» не нашлось."
    return "\n".join(f"- {title}" + (f": {desc[:200]}" if desc else "") for title, desc in items[:8])


def _headlines() -> list[tuple[str, str]]:
    """Свежие новости из лент, без повторов: (заголовок, выдержка)."""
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
    seen = set()
    return [it for it in items if not (it[0] in seen or seen.add(it[0]))]


# --- календарь и сводка ---

_WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def _day_title(day) -> str:
    rel = {0: "Сегодня", 1: "Завтра", 2: "Послезавтра"}.get((day - datetime.now().date()).days)
    return f"{rel or _WEEKDAYS[day.weekday()].capitalize()}, {_WEEKDAYS[day.weekday()] + ', ' if rel else ''}{day:%d.%m}"


def _agenda(start, days: int) -> str:
    from . import agenda

    by_day, now = {}, datetime.now().astimezone()
    for ev in agenda.events(start, start + timedelta(days=days)):
        day = ev["start"] if ev["all_day"] else ev["start"].date()
        past = not ev["all_day"] and isinstance(ev["end"], datetime) and ev["end"] < now
        by_day.setdefault(max(day, start), []).append(agenda.describe(ev) + (" (уже прошла)" if past else ""))
    lines = []
    for i in range(days):
        day = start + timedelta(days=i)
        if day in by_day:
            lines.append(f"{_day_title(day)}: " + "; ".join(by_day[day]) + ".")
        elif days == 1:
            lines.append(f"{_day_title(day)}: в календаре ничего нет.")
    return "\n".join(lines) or f"С {start:%d.%m} по {start + timedelta(days=days - 1):%d.%m} в календаре ничего нет."


@tool("Календарь владельца (только чтение): встречи на день или несколько дней, или поиск встречи по "
      "названию («когда стоматолог»).", slow=True,
      date={"type": "string", "description": "С какого дня, ГГГГ-ММ-ДД (по умолчанию сегодня)", "optional": True},
      days={"type": "integer", "description": "Сколько дней показать, 1–14 (по умолчанию 1)", "optional": True},
      query={"type": "string", "description": "Слово из названия встречи, если ищут конкретную", "optional": True})
def calendar(self: Tools, date: str = "", days: int = 1, query: str = "") -> str:
    from . import agenda

    if not agenda.sources():
        return "Календарь не подключён: ссылку на него вставляют в настройках Спутника, раздел «Календарь и сводка»."
    today = datetime.now().date()
    if query:
        stem = query.lower()[:max(4, len(query) - 2)]
        found = [ev for ev in agenda.events(today, today + timedelta(days=180)) if stem in ev["title"].lower()]
        if not found:
            return f"Встреч «{query}» в ближайшие полгода в календаре нет."
        return "\n".join(f"{_day_title(ev['start'] if ev['all_day'] else ev['start'].date())}: {agenda.describe(ev)}"
                         for ev in found[:5])
    self.calendar_turn = self.turn
    if span := spoken_span(self.said, today):  # слова пользователя важнее дат, которые придумала модель
        return _agenda(*span)
    said = spoken_day(self.said, today)
    start = said or (datetime.strptime(date, "%Y-%m-%d").date() if date else today)
    return _agenda(start, max(1, min(int(days or 1), 14)))


def spoken_span(text: str, today) -> tuple | None:
    """«На этой неделе», «на следующей неделе», «на выходных» → (первый день, сколько дней)."""
    low = text.lower().replace("ё", "е")
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\bследующ\w*\s+недел", low):
        return monday + timedelta(days=7), 7
    if re.search(r"\b(?:эт\w+|текущ\w+)\s+недел|\bдо конца недели", low):
        return today, 7 - today.weekday()
    if re.search(r"\bвыходн", low):
        sat = monday + timedelta(days=5)
        return (today, 7 - today.weekday()) if today >= sat else (sat, 2)
    return None


_BRIEFING = re.compile(r"доброе утро|(?:(?:расскажи|дай|давай|зачитай)\s+)?(?:утренн\w+\s+)?сводк\w*|"
                       r"что у меня (?:на )?сегодня|какие (?:у меня )?(?:планы|дела) на сегодня|что (?:у меня )?сегодня по плану")
_CALENDAR_ASK = re.compile(r"\b(?:встреч|дел[ао]?\b|планы|план\b|календар|расписани|что у меня)")
_NOT_ASK = re.compile(r"\b(?:напом|запиш|запис|постав|созда|добав|перенес|отмен|удали)")
_AROUND_ASK = re.compile(r"\b(?:спутник\w*|сэр|пожалуйста|ну|слушай|скажи|подскажи)\b")


def agenda_request(text: str, followup: bool = False, today=None) -> str | None:
    """Инструмент, который надо вызвать без модели, если фраза — просьба о сводке («доброе утро») или вопрос
    о встречах на названный день («что у меня в пятницу?», после него — «а на выходных?»); иначе None.
    Модель такие фразы посреди разговора принимала за приветствие или отвечала по прошлым ответам."""
    low = " ".join(_AROUND_ASK.sub(" ", re.sub(r"[^\w\s]+", " ", text.lower().replace("ё", "е"))).split())
    if _BRIEFING.fullmatch(low):
        return "briefing"
    if _NOT_ASK.search(low):
        return None
    today = today or datetime.now().date()
    if not (spoken_span(low, today) or spoken_day(low, today)):
        return None
    if _CALENDAR_ASK.search(low) or (followup and re.match(r"а\b", low) and len(low.split()) <= 5):
        return "calendar"
    return None


_FILE_CHANGE = re.compile(r"\b(?:удал|сотр|отправ|ответь|ответить|напиши|написать|перешли|пометь|переимен|"
                          r"измени|исправ|сохрани|создай)\w*")
_FILE_QUESTION = re.compile(r"\b(?:что|сколько|когда|какой|какая|какие|каком|кто|где|почему|зачем|"
                            r"перескажи|прочитай|прочти|расскажи|написано)\b")
_FILE_FILLER = re.compile(r"\b(?:найди|найти|поищи|покажи|где|что|сколько|когда|какой|какая|какие|каком|кто|"
                          r"у|меня|мой|моя|мои|мне|в|во|к|ко|по|о|об|про|на|из|за|там|тут|есть|ли|было|был|была|"
                          r"нибудь|то|перескажи|прочитай|прочти|расскажи|написано|пишут|пишет|открой|документ\w*|"
                          r"файл\w*|письм\w*|почт\w*|ящик\w*|новые|новых|последние|это|а|и|мой|свой|сказано|"
                          r"говорится|спутник\w*|сэр|пожалуйста)\b")


def files_request(text: str) -> tuple[str, dict] | None:
    """Вызов, который сделает код, если модель на фразу о документах или почте ответила без инструмента
    («у меня нет доступа к вашим файлам», «писем от Озона не было»). Просьбы что-то изменить — не трогаем."""
    low = text.lower().replace("ё", "е")
    if _FILE_CHANGE.search(low):
        return None
    groups = groups_for(text)
    rest = " ".join(_FILE_FILLER.sub(" ", re.sub(r"[^\w\s-]+", " ", low)).split())
    if "mail" in groups and "documents" not in groups:
        sender = re.search(r"\bот\s+(\w+(?:\s+\w+)?)", low)
        args = {"action": "list", "unread": bool(re.search(r"\bнов", low))}
        if sender:
            args["query"] = sender.group(1)
        return "mail", args
    if "documents" in groups and rest:
        if _FILE_QUESTION.search(low):
            return "documents", {"action": "read", "query": rest, "question": text.strip()}
        return "documents", {"action": "find", "query": rest}
    return None


@tool("Утренняя сводка: встречи из календаря, напоминания на сегодня, погода и главные новости. "
      "Вызывай на «доброе утро», «что у меня сегодня», «расскажи сводку».", slow=True)
def briefing(self: Tools) -> str:
    from . import agenda, config

    now = datetime.now()
    parts = [f"Сейчас {_WEEKDAYS[now.weekday()]}, {now:%d.%m}, {now:%H:%M}."]
    if agenda.sources():
        try:
            parts.append(_agenda(now.date(), 1))
        except Exception as e:
            parts.append(f"Календарь: не удалось прочитать ({e}).")
    end = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).timestamp()
    due = [f"в {datetime.fromtimestamp(t).hour}:{datetime.fromtimestamp(t):%M} — {text}" for _, kind, text, t in self.memory.reminders(end)
           if kind == "reminder"]
    parts.append("Напоминания на сегодня: " + "; ".join(due) + "." if due else "Напоминаний на сегодня нет.")
    if config.HOME_CITY:
        try:
            parts.append("Погода: " + weather(self, config.HOME_CITY, 1))
        except Exception:
            parts.append("Погоду узнать не удалось.")
    else:
        parts.append("Погода: город не задан в настройках.")
    from . import mail as box

    if box.connected():
        try:
            new = box.letters(unread=True, limit=50)
            parts.append(f"Новых писем: {len(new)}" + (": " + "; ".join(
                f"от {x['from']} — «{x['subject']}»" for x in new[:3]) + "." if new else "."))
        except Exception:
            parts.append("Почту проверить не удалось.")
    headlines = _headlines()[:3]
    parts.append("Новости: " + "; ".join(title for title, _ in headlines) + "." if headlines
                 else "Новости получить не удалось.")
    return "\n".join(parts) + ("\nПерескажи коротко и по порядку: день, встречи, напоминания, почта, погода, "
                                "две-три новости одной фразой каждая.")


def shown(name: str, args: dict, result: str) -> str:
    """Результат инструмента для журнала и памяти: буфер обмена и текст документов и писем туда не идут."""
    if name in PRIVATE:
        return f"(текст из буфера, {len(result)} знаков)"
    if name in CONTENT and (args or {}).get("action") == "read" and "\n" in result:
        head = result.split("\n", 1)[0]
        return f"{head} (текст не сохраняется, {len(result)} знаков)"
    return result


_SHORT = 3000  # документ или письмо короче — модель получает целиком, длиннее — выжимку по вопросу


@tool("Документы владельца на компьютере (PDF, Word, текст) в папках из настроек: find — найти по словам из "
      "названия или текста, read — прочитать документ и ответить на вопрос по нему (можно сразу по query, без "
      "find: «сколько стоит ремонт по договору подряда»), open — открыть в программе.",
      action={"type": "string", "enum": ["find", "read", "open"]},
      query={"type": "string", "description": "Что за документ: слова из названия или содержания («договор аренды»)",
             "optional": True},
      number={"type": "integer", "description": "Номер документа из последнего списка find, если пользователь назвал",
              "optional": True},
      question={"type": "string", "description": "Для read: что узнать из документа; просто «прочитай» — "
                                                 "«о чём документ, главное»", "optional": True})
def documents(self: Tools, action: str, query: str = "", number: int = 0, question: str = "") -> str:
    from . import documents as docs

    if not docs.folders():
        return "Папки с документами не выбраны: их добавляют в настройках Спутника, раздел «Документы и почта»."
    if not number and not query:
        return "Не сказано, какой документ: спроси пользователя."
    if action == "find":
        found = docs.search(query)
        self.docs_found = [d["path"] for d in found]
        if not found:
            busy = " (ещё читаю папки, попробуйте через минуту)" if docs._state["running"] else ""
            return f"Документов по запросу «{query}» не нашлось{busy}."
        # Без отрывков текста: обрывок («плата…») модель дописывала выдуманными суммами и сроками
        return "\n".join(f"{i}. {d['name']} (папка «{d['folder']}», изменён {d['changed']:%d.%m.%Y})"
                         for i, d in enumerate(found, 1)) + "\nСодержание не прочитано: о нём — documents read."
    if number and 0 < number <= len(self.docs_found):
        path = self.docs_found[number - 1]
    else:
        found = docs.search(query, limit=1)
        if not found:
            return f"Документа «{query}» не нашлось."
        path = found[0]["path"]
    if action == "open":
        docs.open_file(path)
        return f"Открыт документ «{path.name}»."
    text = docs.text_of(path).strip()
    if not text:
        return f"В документе «{path.name}» нет текста, который можно прочитать: возможно, это скан."
    if len(text) <= _SHORT:
        return f"Документ «{path.name}»:\n{text}"
    return _digest(path.name, text, question or "о чём документ, главное: стороны, суммы, сроки, если есть",
                   self.llm, source=f"Документ «{path.name}»", what=f"документа «{path.name}»")


@tool("Почта владельца, только чтение: list — список писем (новые, все последние или от кого-то / по теме), "
      "read — прочитать письмо и пересказать («что пишет Мария» — read с query «Мария»).",
      slow=True,
      action={"type": "string", "enum": ["list", "read"]},
      query={"type": "string", "description": "Отправитель или тема, если пользователь назвал («от Ивана», «счёт»)",
             "optional": True},
      unread={"type": "boolean", "description": "Для list: только непрочитанные («новые письма»)", "optional": True},
      number={"type": "integer", "description": "Для read: номер письма из последнего списка", "optional": True})
def mail(self: Tools, action: str, query: str = "", unread: bool = False, number: int = 0) -> str:
    from . import mail as box

    if not box.connected():
        return "Почта не подключена: адрес и пароль приложения вводят в настройках Спутника, раздел «Документы и почта»."
    if action == "list":
        found = box.letters(query, unread=unread)
        self.mail_found = [x["uid"] for x in found]
        if not found:
            return ("Новых писем нет." if unread and not query else
                    f"Среди последних {box.RECENT} писем {'новых ' if unread else ''}по запросу «{query}» нет."
                    if query else "Писем нет.")
        return "\n".join(f"{i}. от {x['from']} — «{x['subject']}», {box.when(x['date'])}"
                         + (", не прочитано" if x["unread"] else "") for i, x in enumerate(found, 1))
    if number and 0 < number <= len(self.mail_found):
        uid = self.mail_found[number - 1]
    else:
        found = box.letters(query, unread=unread and not query, limit=1)
        if not found:
            return f"Письма {'«' + query + '» ' if query else ''}среди последних {box.RECENT} нет."
        uid = found[0]["uid"]
    head, text = box.body(uid)
    title = f"Письмо от {head['from']}, тема «{head['subject']}», {box.when(head['date'])}"
    if head["attachments"]:
        title += ", вложения: " + ", ".join(head["attachments"][:5])
    if not text:
        return title + ". Текста в письме нет."
    if len(text) <= _SHORT:
        return f"{title}:\n{text}"
    return _digest(head["subject"], text, "о чём письмо, главное: просьбы, сроки, суммы", self.llm,
                   source=title, what=f"письма «{head['subject']}»")


assert set(PRIORITY) == set(GROUPS), "у каждой группы должно быть место в PRIORITY"
_missing = set(_TOOLS) - CORE - set().union(*(names for _, names, _ in GROUPS.values()))
assert not _missing, f"инструменты без группы: {_missing}"
