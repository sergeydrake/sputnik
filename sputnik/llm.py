"""Мозг: локальная LLM через Ollama, ответ отдаётся по предложениям по мере генерации."""

import json
import random
import re
import threading
import unicodedata
from collections.abc import Iterator
from datetime import datetime
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

import httpx
from num2words import num2words

from . import commands, config
from .tools import SLOW, Tools, agenda_request, files_request, all_schemas, groups_for, is_yes, music_request, shown

if TYPE_CHECKING:
    from .memory import Memory

_WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
# Гостю модель иногда обещает то, чего для него сделать нельзя: «записано», «буду напоминать каждый день».
_PROMISE = re.compile(
    r"\b(?:записа(?:л|ла|но|на|ны)\b|запиш(?:у|ем)\b|записываю (?:напоминани|заметк|в заметк)\w*|запланир\w*|"
    r"сохран(?:ил|ила|ено|ена|ю)\b|запомн(?:ил|ила|ю|им)\b|напомн(?:ю|им)\b|отметил\w*|готово\b|сделано\b|будильник\w* сработа\w*|"
    r"(?<!не )(?:могу|смогу) (?:напомнить|записать|запомнить)|буду (?:напоминать|спрашивать)|"
    r"(?:напоминани|будильник)\w* (?:установлен|поставлен|создан|активирован|заведён)\w*|"
    r"постав(?:ил|лю) напоминани\w*|добавил\w* (?:в )?(?:заметк|напомин)\w*)", re.I)
REPEAT_ANSWERS = 6  # с предложениями скольких последних ответов сравниваем новое
# Модель пообещала действие («сейчас включу», «готово, записал»), но инструмент не вызвала: тогда код один раз
# напоминает ей вызвать инструмент. Только для просьб о действии (группы ниже), не для разговора.
_ACTION_PROMISE = re.compile(
    r"\b(?:включ(?:у|аю|ил|ила|ено|ена)|запуска(?:ю)|запуст(?:ил|ила|им)|запущ\w*|откро(?:ю)|открыва(?:ю)|"
    r"открыл\w*|постав(?:лю|ил|ила|лено|лен)|ставлю|сверн(?:ул|у)|разверн(?:ул|у)|закрыл\w*|закро(?:ю)|"
    r"отправ(?:ил|ила|лю|лено)|напомню|записал\w*|запишу|сохранил\w*|печата(?:ю)|сделано|готово)\b", re.I)
_ACTION_GROUPS = {"time", "notes", "pc", "system", "messages"}
_NUDGE = ("(Служебная заметка, не от пользователя: ты пообещал действие, но не вызвал инструмент — ничего не "
          "сделано. Вызови нужный инструмент сейчас. Если сделать это нечем — коротко и честно скажи, что не "
          "получилось. Пользователю об этой заметке не говори.)")
# Документы и почту T-lite порой «не может читать» или отвечает по памяти («писем от Озона не было»), хотя
# инструмент ей показан. Такой ответ не произносим, а один раз просим вызвать инструмент.
_FILE_GROUPS = {"documents", "mail"}
# Подсказки (служебной репликой или дописанной к фразе) не помогали: T-lite отвечала на саму подсказку.
# Поэтому вызов делает код (files_request), а модель только пересказывает результат.
# «Повтори», «ещё раз», «что ты сказал» — повтор прошлого ответа тут и нужен
_REPEAT_ASKED = re.compile(r"повтор|ещё раз|еще раз|что ты сказал|не расслышал|не понял", re.I)
# Конец предложения: знак препинания, за которым идёт пробел/перевод строки.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")


# Метка выражения лица в начале ответа: «[радость] …» (см. config.EMOTION_PROMPT).
_TAG = re.compile(r"\[\s*([а-яёА-ЯЁ ]{3,24}?)\s*\]\s*")
# Плохие новости и соболезнования не произносят с улыбкой, даже если модель поставила «радость».
_SAD_WORDS = re.compile(r"к сожалению|соболезн|умер|погиб|жаль|увы", re.IGNORECASE)


# Детский режим урока: вопросы и ответы на эти темы — не для Спутника, а для взрослых (config.KID_DUNNO)
KID_BLOCK = re.compile(
    r"\b(?:(?:умр|умир|смерт|мёртв|мертв|убива|убить|убил|войн|оружи|пистолет|болез|бол[её]ет|страшн|ужас|"
    r"секс|пьян|алкогол|сигарет|наркот|религ|политик|президент|деньг)\w*|кров(?:ь|и|ью)|бог(?:а|у|ом|е)?)\b", re.I)


# Старая пометка о перебивании: могла остаться в истории разговора, модель повторяла её вслух.
_INTERRUPT_NOTE = re.compile(r"\(\s*пользователь перебил\s*\)", re.IGNORECASE)


def _drop_sir(text: str) -> str:
    """«Конечно, сэр, сейчас» → «Конечно, сейчас»; «Готово, сэр.» → «Готово.»; «Сэр, вот» → «Вот»."""
    text = re.sub(r",\s*сэр\s*,", ",", text, flags=re.IGNORECASE)
    text = re.sub(r",?\s*\bсэр\b(?=\s*[.!?…]|\s*$)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^\s*сэр\b\s*[,!]?\s*", "", text, flags=re.IGNORECASE).strip()
    return text[:1].upper() + text[1:]


def strip_tags(text: str) -> str:
    return _TAG.sub("", text)


def emotion_of(tag: str, sentence: str) -> str:
    """Метка модели → выражение из config.EMOTIONS; незнакомая метка — нейтральное лицо."""
    tag = tag.strip().lower()
    emotion = tag if tag in config.EMOTIONS else config.EMOTION_ALIASES.get(tag, "нейтрально")
    if emotion in ("радость", "ирония") and _SAD_WORDS.search(sentence):
        emotion = "сочувствие"
    return emotion


_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
           "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _ordinal(n: int, case: str) -> str:
    """Порядковое числительное: case="neut" — «восьмое», case="gen" — «восьмого»."""
    word = num2words(n, lang="ru", to="ordinal")
    endings = {"neut": {"ий": "ье", "ый": "ое", "ой": "ое"},
               "gen": {"ий": "ьего", "ый": "ого", "ой": "ого"}}[case]
    return word[:-2] + endings.get(word[-2:], word[-2:])


def now_in_words(now: datetime | None = None) -> str:
    """«среда, восьмое октября две тысячи двадцать шестого года, семь часов тридцать девять минут»."""
    now = now or datetime.now()
    h, m = now.hour, now.minute
    time = f"{num2words(h, lang='ru')} {_plural(h, 'час', 'часа', 'часов')}"
    if m:
        minutes = re.sub(r"\bодин\b", "одна", re.sub(r"\bдва\b", "две", num2words(m, lang="ru")))
        time += f" {minutes} {_plural(m, 'минута', 'минуты', 'минут')}"
    date = f"{_ordinal(now.day, 'neut')} {_MONTHS[now.month - 1]} {_ordinal(now.year, 'gen')} года"
    return f"{_WEEKDAYS[now.weekday()]}, {date}, {time}"


def _emoji(c: str) -> bool:
    """Эмодзи и их служебные знаки; «°», «№» и обычные символы остаются."""
    return (unicodedata.category(c) in ("So", "Cs") and ord(c) >= 0x2190) or c in "\u200d\ufe0f"


def _words(text: str) -> str:
    return " ".join(re.findall(r"[а-яёa-z0-9]+", strip_tags(text).lower()))


class Brain:
    """Диалог с LLM. Текущий разговор — в self.history, всё остальное — в долговременной памяти."""

    def __init__(self, memory: "Memory", guest: bool = False, kid: bool = False):
        from .tools import GUEST_TOOLS

        self.memory = memory
        # Гость (чужой голос): своя история, без долговременной памяти и личных инструментов;
        # его слова не записываются в память и не становятся «фактами о пользователе».
        # Ребёнок на уроке (kid): как гость, но совсем без инструментов и со своим промптом.
        self.kid = kid
        guest = guest or kid
        self.guest = guest
        self._guest_ids = 0
        self.history: list[dict] = []  # {"role", "content", "id"} — id реплики в памяти
        self.summary = ""  # сводка начала разговора, который уже не помещается в историю
        self.dialog = self._new_dialog_id()
        self.tools = Tools(memory, llm=self._complete, allowed=set() if kid else GUEST_TOOLS if guest else None)
        self._buf = ""
        # Предложения последних ответов: маленькая модель, однажды повторившись, начинает копировать
        # свою же фразу в каждый ответ (видит её в истории). Повтор не произносим и не пишем в историю.
        self._said: list[list[str]] = []  # по ответу: нормализованные предложения
        self._repeats: list[str] = []  # выброшенные в текущем ответе — как они есть в тексте модели
        self._promises: list[str] = []  # невыполнимые обещания гостю, выброшенные в текущем ответе
        self._asked_personal = self._timer_set = False  # гость просил записать или напомнить; таймер поставлен
        self._spoken_count = 0
        self._command_said: set[str] = set()  # фразы выученной команды в этом ответе
        self._fresh = False  # в этом ответе есть свежие данные (инструменты) или просьба повторить
        self.on_emotion = None  # окно приложения: показать выражение лица (см. config.EMOTION_PROMPT)
        self._client = httpx.Client(base_url=config.OLLAMA_URL, timeout=httpx.Timeout(120, connect=5))
        # Закрепление памяти идёт в фоне отдельным клиентом и по одному за раз.
        self._bg_client = httpx.Client(base_url=config.OLLAMA_URL, timeout=httpx.Timeout(300, connect=5))
        self._bg_lock = threading.Lock()
        self._history_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        # Выученные команды («научись») — только у владельца
        self.teacher = None if guest else commands.Teacher(
            lambda steps: commands.plan(self._client, all_schemas(), steps), is_yes)
        # Разговоры, которые не успели закрепить (программа упала или её закрыли) — закрепляем сейчас.
        for dialog in [] if guest else memory.pending_dialogs():
            self._background(self._consolidate, dialog, "", True)

    @staticmethod
    def _new_dialog_id() -> str:
        return datetime.now().strftime("%Y%m%d-%H%M%S-%f")

    def _system(self) -> str:
        if self.kid:
            parts = [config.KID_PROMPT]
            if self.on_emotion and config.EMOTIONS_ON:
                parts.append(config.EMOTION_PROMPT.replace("{congrats}", "Ура, поздравляю!"))
            return "\n\n".join(parts)
        # Дату и время даём словами и в начале: в конце промпта модель их чаще искажает.
        # Цифрами — для инструментов (напоминание «в семь вечера» → at="19:00").
        character = config.phrase("character")
        if self.guest:  # «сэр» и «ты» — для владельца; с гостем — на «вы»
            character = re.sub(r"[^.]*(«сэр»|«ты»)[^.]*\.", "", character).strip() + \
                " С собеседником говоришь на «вы» и не называешь его «сэр»."
        parts = [f"Сейчас {now_in_words()} ({datetime.now():%Y-%m-%d %H:%M}).",
                 config.SYSTEM_PROMPT.replace("{character}", character)]
        if self.on_emotion and config.EMOTIONS_ON:
            congrats = "Поздравляю!" if self.guest else config.phrase("congrats")
            parts.append(config.EMOTION_PROMPT.replace("{congrats}", congrats))
        if self.guest:
            parts.append(config.GUEST_PROMPT)
        elif block := self.memory.prompt_block(self.summary):
            parts.append(block)
        return "\n\n".join(parts)

    def _add(self, role: str, text: str, stored: str | None = None, **extra) -> dict:
        """Добавить реплику в историю и в память. extra — поля для модели (tool_calls, tool_name),
        stored — как записать реплику в память текстом, если не так, как text."""
        if self.guest:
            self._guest_ids += 1
            msg_id = self._guest_ids
        else:
            msg_id = self.memory.add_message(self.dialog, role, stored or text)
        msg = {"role": role, "content": text, **extra}
        with self._history_lock:
            self.history.append({**msg, "id": msg_id})
        return msg

    # --- закрепление памяти ---

    def _background(self, fn, *args):
        thread = threading.Thread(target=fn, args=args, daemon=True)
        thread.start()
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]

    def _consolidate(self, dialog: str, summary: str, final: bool, upto_id: int | None = None) -> str | None:
        from .main import log

        with self._bg_lock:
            try:
                return self.memory.consolidate(self._bg_client, dialog, upto_id, summary, final)
            except Exception as e:  # реплики остаются незакреплёнными — повторим при следующем запуске
                log("память", f"не удалось закрепить разговор: {e}")
                return None

    def _compact(self, dialog: str, upto_id: int):
        """Сжать в сводку начало разговора, которое вытесняется из истории."""
        summary = self._consolidate(dialog, self.summary, False, upto_id)
        if summary is None or dialog != self.dialog:
            return
        with self._history_lock:
            self.summary = summary
            self.history = [m for m in self.history if m["id"] > upto_id]

    def _maybe_compact(self):
        keep = config.HISTORY_TURNS * 2
        with self._history_lock:
            if len(self.history) <= keep + 2:  # сжимаем пачками, а не по одной реплике
                return
            if self.guest:  # разговор гостя в память не идёт — просто забываем начало
                self.history = self.history[-keep:]
                return
            upto_id = self.history[-keep - 1]["id"]
        self._background(self._compact, self.dialog, upto_id)

    def end_dialog(self, wait: float = 0):
        """Закончить разговор: закрепить его в памяти и начать новый с чистой историей.
        wait — сколько секунд ждать закрепления (при выходе из программы)."""
        with self._history_lock:
            dialog, summary, had_messages = self.dialog, self.summary, bool(self.history)
            self.dialog, self.summary, self.history = self._new_dialog_id(), "", []
        self.tools.forget_routes()
        if self.teacher:
            self.teacher.reset()
        self._said = []
        if had_messages and not self.guest:
            self._background(self._consolidate, dialog, summary, True)
        if wait:  # не дольше wait секунд: незакреплённое закрепится при следующем запуске
            import time

            deadline = time.monotonic() + wait
            for thread in self._threads:
                thread.join(max(0.0, deadline - time.monotonic()))

    def reset(self):
        self.end_dialog()

    # --- разговор ---

    def add_assistant(self, text: str):
        """Реплика Спутника не в ответ на вопрос — например, сработавшее напоминание."""
        self._add("assistant", text)

    def remember(self, user: str, assistant: str):
        """Добавить в историю обмен репликами, на который ответили без LLM."""
        self._add("user", user)
        self._add("assistant", assistant)

    def ask(self, text: str) -> Iterator[str]:
        """Отправить реплику и получать ответ по предложениям.

        Если модель вызывает инструменты, выполняем их и отправляем результаты обратно — пока она не
        ответит текстом (не больше MAX_TOOL_ROUNDS раундов).
        """
        from .main import log

        self._add("user", text)
        self.tools.route(text)
        rest, self.tools.command_rest = self.tools.command_rest, None  # шаги команды после «да», если ждали его
        if self.teacher and (reply := self.teacher.handle(text)) is not None:
            log("команды", f"обучение: {self.teacher.stage or 'готово'}")
            yield reply
            self._add("assistant", reply)
            return
        self._said = (self._said + [[]])[-REPEAT_ANSWERS - 1:]
        self._repeats, self._promises = [], []
        self._asked_personal = self.guest and not self.kid and bool(groups_for(text) & {"time", "notes"} or
                                                    re.search(r"\b(?:запомн|запиш|напомн)", text, re.I))
        self._spoken_count = 0
        self._fresh = bool(_REPEAT_ASKED.search(text))
        self._asked_action = bool(groups_for(text) & _ACTION_GROUPS)
        self._asked_files = bool(groups_for(text) & _FILE_GROUPS)
        called, nudged = False, False  # в этом ответе вызывали инструмент; напоминали ли модели о нём
        self._timer_set = False  # гостю можно таймер: «напомню через минуту» тогда правда
        self._buf = ""  # обрывок предыдущего ответа, если его перебили
        with self._history_lock:
            history = [{k: v for k, v in m.items() if k != "id"} for m in self.history]
        # История ограничена сжатием (_maybe_compact), поэтому отправляем её целиком.
        messages = [{"role": "system", "content": self._system()}] + history
        turn_start = len(messages) - 1  # реплика пользователя, с которой начался этот ответ

        answer = ""
        retried = False
        rounds = range(config.MAX_TOOL_ROUNDS + 1)
        self._command_said = set()
        try:
            if self.tools.declined():
                answer = random.choice(config.phrase("declined"))
                answer = _drop_sir(answer) if self.guest else answer
                yield answer
                rounds = range(0)
            elif confirmed := self.tools.confirmed():
                # «Да» на вопрос-подтверждение: выполняем отложенный вызов сами, модель только перескажет итог
                name, args = confirmed
                call = {"function": {"name": name, "arguments": args}}
                desc = f"{name}({json.dumps(args, ensure_ascii=False)})"
                messages.append(self._add("assistant", "", stored=f"[вызов: {desc}]", tool_calls=[call]))
                result = self.tools.call(name, args)
                log("инструмент", f"{desc} → {result}  (подтверждено)")
                messages.append(self._add("tool", result, stored=f"{name} → {result}", tool_name=name))
                called = True
                if rest:  # подтвердили опасный шаг выученной команды — выполняем её до конца
                    yield from self._run_command(*rest, messages)
                    rounds = range(config.MAX_TOOL_ROUNDS, config.MAX_TOOL_ROUNDS + 1)
            elif self.teacher and (cmd := commands.find(text)):
                # Выученная команда: шаги выполняет код; модель (без инструментов) только перескажет итог
                log("команды", f"«{cmd['name']}»: {commands.readback(cmd['steps'])}")
                said, ran = yield from self._run_command(cmd["name"], cmd["steps"], messages)
                called = self._fresh = True
                if ran:
                    rounds = range(config.MAX_TOOL_ROUNDS, config.MAX_TOOL_ROUNDS + 1)
                else:
                    rounds, answer = range(0), said
            elif not self.kid and not self.guest and (name := agenda_request(
                    text, self.tools.turn == self.tools.calendar_turn + 1)):
                # Сводка или вопрос о встречах на названный день: смотрим сами, модель только перескажет
                wait = random.choice(config.phrase("wait"))
                yield wait
                call = {"function": {"name": name, "arguments": {}}}
                messages.append(self._add("assistant", "", stored=f"[вызов: {name}()]", tool_calls=[call]))
                result = self.tools.call(name, {})
                log("инструмент", f"{name}() → {result}  (без модели)")
                messages.append(self._add("tool", result, stored=f"{name} → {result}", tool_name=name))
                called = self._fresh = True
            elif not self.kid and (query := music_request(text)):
                # «Включи песню …»: ищем и включаем сами, модель только перескажет итог
                wait = random.choice(config.phrase("wait"))
                yield _drop_sir(wait) if self.guest else wait
                args = {"query": query}
                call = {"function": {"name": "play_music", "arguments": args}}
                desc = f"play_music({json.dumps(args, ensure_ascii=False)})"
                messages.append(self._add("assistant", "", stored=f"[вызов: {desc}]", tool_calls=[call]))
                result = self.tools.call("play_music", args)
                log("инструмент", f"{desc} → {result}  (без модели)")
                messages.append(self._add("tool", result, stored=f"play_music → {result}", tool_name="play_music"))
                called = self._fresh = True
            for round_no in rounds:
                # Последний раунд — без инструментов: модель должна пересказать то, что уже получила.
                last = round_no == config.MAX_TOOL_ROUNDS
                content, calls = "", []
                messages, turn_start = self._fit(messages, turn_start)
                # про документы или почту, а инструмент ещё не вызван: ответ сначала проверяем, потом говорим
                hold = self._asked_files and not called and not nudged and not last and not self.guest
                for piece, call in self._stream(messages, tools=not last):
                    if call:
                        calls.append(call)
                        continue
                    content += piece
                    answer += piece
                    if not hold:
                        yield from self._sentences(piece)
                if hold and not calls and content.strip() and (request := files_request(text)):
                    nudged = True
                    answer = answer[:len(answer) - len(content)]
                    log("модель", f"о документах или почте без инструмента — смотрю сам: {strip_tags(content).strip()}")
                    name, args = request
                    call = {"function": {"name": name, "arguments": args}}
                    desc = f"{name}({json.dumps(args, ensure_ascii=False)})"
                    messages.append(self._add("assistant", "", stored=f"[вызов: {desc}]", tool_calls=[call]))
                    result = self.tools.call(name, args)
                    brief = shown(name, args, result)
                    log("инструмент", f"{desc} → {brief}  (без модели)")
                    messages.append(self._add("tool", result, stored=f"{name} → {brief}", tool_name=name))
                    called = self._fresh = True
                    continue
                if hold:
                    yield from self._sentences(content)
                yield from self._sentences("", flush=True)
                if not calls and not content.strip() and not retried:
                    # Пустой ответ: Ollama выбрасывает вызов, который не смогла разобрать, — чаще всего вызов
                    # инструмента из группы, которую модели не показали. Один раз спрашиваем со всеми группами.
                    retried = True
                    # Все инструменты вместе с историей не влезут в LLM_CTX, и Ollama молча отрежет начало,
                    # то есть системный промпт. Повторяем без ранней истории и с теми группами, что влезают.
                    messages = [messages[0]] + messages[turn_start:]
                    turn_start = 1
                    self.tools.attach_all(self._tools_budget(messages))
                    log("модель", "пустой ответ — спрашиваю ещё раз со всеми инструментами")
                    continue
                if (not calls and not last and not called and not nudged and not self.guest and self._asked_action
                        and _ACTION_PROMISE.search(strip_tags(content))):
                    nudged = True
                    log("модель", f"обещание без действия — напоминаю вызвать инструмент: {strip_tags(content).strip()}")
                    messages += [{"role": "assistant", "content": content}, {"role": "user", "content": _NUDGE}]
                    messages = [messages[0]] + messages[turn_start:]  # все инструменты — без ранней истории
                    turn_start = 1
                    self.tools.attach_all(self._tools_budget(messages))  # нужного могло не быть среди показанных
                    continue
                if not calls or last:
                    if self._repeats and not self._spoken_count:
                        # Весь ответ похож на прошлые — лучше сказать его, чем промолчать.
                        repeats, self._repeats, self._fresh = self._repeats, [], True
                        for raw in repeats:
                            yield from self._sentences(raw, flush=True)
                    if self._promises and not self._spoken_count:  # выбросили всё, что модель сказала
                        self._promises.append("")
                        yield config.GUEST_CANT
                    if self.kid and not self._spoken_count:  # всё выброшено как недетское или ответа нет
                        yield config.KID_DUNNO
                        answer = config.KID_DUNNO
                    break
                # Интернет отвечает не сразу: если модель молча ушла за данными — предупредим.
                if not content.strip() and not self._spoken_count and any(c["function"]["name"] in SLOW for c in calls):
                    wait = random.choice(config.phrase("wait"))
                    yield _drop_sir(wait) if self.guest else wait
                # Вызовы и результаты остаются в истории: иначе модель видит свои прошлые «Записано, сэр»
                # без вызовов и начинает отвечать так же — не вызывая инструмент.
                described = [f"{c['function']['name']}({json.dumps(c['function'].get('arguments'), ensure_ascii=False)})"
                             for c in calls]
                messages.append(self._add("assistant", content,
                                          stored=f"{strip_tags(content)} [вызов: {'; '.join(described)}]",
                                          tool_calls=calls))
                self._fresh = called = True  # итог инструментов — новые данные, а не повтор прошлого ответа
                for call, desc in zip(calls, described):
                    fn = call["function"]
                    result = self.tools.call(fn["name"], fn.get("arguments") or {})
                    self._timer_set |= fn["name"] == "set_timer" and not result.startswith("Ошибка")
                    # Буфер обмена (там бывают пароли), текст документов и писем модель видит, но в журнал и
                    # память он не идёт
                    brief = shown(fn["name"], fn.get("arguments") or {}, result)
                    log("инструмент", f"{desc} → {brief}")
                    messages.append(self._add("tool", result, stored=f"{fn['name']} → {brief}",
                                              tool_name=fn["name"]))
                answer = ""  # в историю пойдёт только итоговый ответ после инструментов
        except GeneratorExit:
            # Перебили: ответ обрывается многоточием. Пометку словами («(перебили)») модель
            # начинала повторять вслух, поэтому её нет ни в истории, ни в памяти.
            answer = answer.strip() + "…"
            raise
        finally:
            for raw in self._repeats:
                answer = answer.replace(raw, "", 1)
            for i, raw in enumerate(self._promises):  # в историю — то же, что прозвучало
                said_cant = i == 0 and self._asked_personal
                if raw:
                    answer = answer.replace(raw, config.GUEST_CANT if said_cant else "", 1)
                elif not said_cant:
                    answer += " " + config.GUEST_CANT
            if self._promises:
                log("модель", f"обещание гостю, которое не выполнить, — убираю: {' | '.join(self._promises)}")
            if self._repeats:
                log("модель", f"повтор из прошлых ответов — пропускаю: {' | '.join(self._repeats)}")
            # Даже если ответ прервали, в историю попадает то, что успели сгенерировать.
            # Модели метка остаётся в истории (иначе она перестанет их ставить), в память — без меток.
            self._add("assistant", answer.strip() or "…", stored=strip_tags(answer).strip() or "…")
            self._maybe_compact()

    def _run_command(self, name: str, steps: list[dict], messages: list[dict]) -> Iterator[str]:
        """Выполнить шаги выученной команды: фразы отдаются в речь, вызовы и результаты — в messages.
        Шаг, который ждёт «да», останавливает команду; остальное выполнится после подтверждения.
        Возвращает (что сказано, были ли вызовы)."""
        from .main import log

        said, ran, pending = [], False, []  # pending — фразы, сказанные перед следующим вызовом
        for i, step in enumerate(steps):
            if "say" in step:
                said.append(step["say"])
                pending.append(step["say"])
                self._command_said.add(_words(step["say"]))
                yield step["say"]
                continue
            tool, args = step["tool"], step.get("args") or {}
            desc = f"{tool}({json.dumps(args, ensure_ascii=False)})"
            call = {"function": {"name": tool, "arguments": args}}
            # Сказанное — в тексте реплики с вызовом: иначе, пересказывая итог, модель скажет это ещё раз
            spoken, pending = " ".join(pending), []
            messages.append(self._add("assistant", spoken, stored=f"{spoken} [команда «{name}»: {desc}]".strip(),
                                      tool_calls=[call]))
            result = self.tools.call(tool, args)
            brief = shown(tool, args, result)
            log("инструмент", f"{desc} → {brief}  (команда «{name}»)")
            messages.append(self._add("tool", result, stored=f"{tool} → {brief}", tool_name=tool))
            ran = True
            if result.startswith(commands.NEEDS_CONFIRM):
                self.tools.command_rest = (name, steps[i + 1:]) if steps[i + 1:] else None
                break
        return " ".join(said), ran

    def _fit(self, messages: list[dict], turn_start: int) -> tuple[list[dict], int]:
        """Не дать запросу переполнить LLM_CTX: Ollama молча отрезает начало — системный промпт. Выбрасываем
        самые ранние реплики истории (системный промпт и текущий ход остаются). Размер — по символам:
        у T-lite описания инструментов — около 4,5 символа на токен, русский текст — 3,5–4,3."""
        budget = config.LLM_CTX - 400  # 400 токенов — на ответ
        tools = len(json.dumps(self.tools.schemas, ensure_ascii=False)) / 4.3

        def size() -> float:
            return tools + len(json.dumps(messages, ensure_ascii=False)) / 3.8

        dropped = 0
        while turn_start > 1 and size() > budget:
            del messages[1]
            turn_start -= 1
            dropped += 1
            while turn_start > 1 and messages[1]["role"] == "tool":  # результат без своего вызова не нужен
                del messages[1]
                turn_start -= 1
                dropped += 1
        if dropped:
            from .main import log

            log("модель", f"запрос не влезает в контекст — без {dropped} ранних реплик")
        return messages, turn_start

    def _tools_budget(self, messages: list[dict]) -> float:
        """Сколько токенов остаётся на описания инструментов при этих сообщениях (400 — на ответ)."""
        return config.LLM_CTX - 400 - len(json.dumps(messages, ensure_ascii=False)) / 3.8

    def _complete(self, prompt: str) -> str:
        """Разовый запрос к модели без истории и инструментов (выжимка страницы и т. п.)."""
        resp = self._client.post("/api/chat", json={
            "model": config.LLM_MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "think": False, "keep_alive": "30m", "options": {"temperature": 0.2, "num_ctx": config.LLM_CTX}})
        resp.raise_for_status()
        return resp.json()["message"]["content"]

    def _stream(self, messages: list[dict], tools: bool = True) -> Iterator[tuple[str, dict | None]]:
        """Один запрос к модели: кусочки текста ("текст", None) и вызовы инструментов ("", вызов)."""
        payload = {
            "model": config.LLM_MODEL,
            "messages": messages,
            "tools": self.tools.schemas if tools else [],
            "stream": True,
            "think": False,
            "keep_alive": "30m",
            # детям — без фантазий: ниже температура
            "options": {"temperature": 0.3 if self.kid else config.LLM_TEMPERATURE, "num_ctx": config.LLM_CTX},
        }
        with self._client.stream("POST", "/api/chat", json=payload) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                msg = json.loads(line).get("message", {})
                for call in msg.get("tool_calls") or []:
                    yield "", call
                if msg.get("content"):
                    yield msg["content"], None

    def _sentences(self, piece: str, flush: bool = False) -> Iterator[str]:
        """Копить текст и отдавать законченные предложения; flush — отдать остаток."""
        self._buf += piece
        *sentences, self._buf = _SENTENCE_END.split(self._buf)
        if flush:
            sentences, self._buf = sentences + [self._buf], ""
        for s in sentences:
            if self._command_said and _words(s) in self._command_said:
                continue  # фразу из выученной команды уже сказал код — модель повторяет её, пересказывая итог
            if self._repeated(s) and not self._fresh:
                self._repeats.append(s.strip())
                continue
            if self.kid and KID_BLOCK.search(strip_tags(s)):
                from .main import log

                log("модель", f"детский режим — фраза не для детей, пропускаю: {strip_tags(s).strip()}")
                continue
            if self.guest and not self.kid and not self._timer_set and _PROMISE.search(strip_tags(s)):
                # Записать и напомнить гостю нечем: такое обещание — неправда. Если он об этом просил —
                # честный ответ (один раз), иначе фраза просто не звучит.
                self._promises.append(s.strip())
                if len(self._promises) == 1 and self._asked_personal:
                    self._spoken_count += 1
                    yield config.GUEST_CANT
                continue
            for tag in _TAG.findall(s):
                if self.on_emotion and config.EMOTIONS_ON:
                    self.on_emotion(emotion_of(tag, s))
            s = _INTERRUPT_NOTE.sub("", strip_tags(s))
            # Эмодзи модель ставит вопреки промпту, а голос их не произносит: убираем, строку без слов — целиком
            s = "".join(c for c in s if not _emoji(c))
            s = re.sub(r"\s+([,.!?;:…])", r"\1", re.sub(r"\s{2,}", " ", s)).strip(" (")
            if not any(c.isalnum() for c in s):
                continue
            if self.guest:  # «сэр» — обращение к владельцу; модель иногда переносит его и на гостя
                s = _drop_sir(s)
            if s:
                self._spoken_count += 1
                yield s

    def _repeated(self, sentence: str) -> bool:
        """Предложение (от трёх слов) уже было в одном из последних ответов — дословно или почти."""
        words = re.findall(r"[а-яёa-z0-9]+", strip_tags(sentence).lower())
        if len(words) < 3 or not self._said:
            return False
        norm = " ".join(words)
        earlier = [s for answer in self._said[:-1] for s in answer]
        self._said[-1].append(norm)
        return any(SequenceMatcher(None, norm, s).ratio() >= 0.8 for s in earlier)

    def unload(self, model: str):
        """Выгрузить модель из видеопамяти (при смене модели в настройках)."""
        self._client.post("/api/chat", json={"model": model, "messages": [], "keep_alive": 0})

    def warmup(self):
        """Загрузить модель в видеопамять заранее, чтобы первый ответ был быстрым."""
        self._client.post("/api/chat", json={"model": config.LLM_MODEL, "messages": [], "keep_alive": "30m",
                                             "options": {"num_ctx": config.LLM_CTX}}).raise_for_status()
