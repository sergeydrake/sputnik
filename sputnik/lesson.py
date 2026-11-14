"""Урок: Спутник ведёт занятие по сценарию вместе с ведущим (например, «Папины уроки» в детском саду).

Сценарий — обычный текстовый файл (см. sputnik/lessons/космос.txt): шаги «## Название» и строки
«ключ: значение». Все фразы озвучиваются заранее (кнопка «Подготовить голос»), поэтому на уроке Спутник
говорит без пауз и ровно то, что написано. Ведущий управляет клавишами; микрофон работает, только пока
зажат пробел. Ответы на загадки проверяет код по списку из сценария, без языковой модели. Свободные
вопросы детей идут в детский режим (config.KID_PROMPT): без памяти, инструментов и интернета.

Игры: «запуск» — обратный отсчёт, дети кричат «Поехали!», ракета на экране взлетает тем выше, чем громче
крик (громкость с микрофона); «замри» — музыка и стоп-кадр; «маршрут» — дети командуют ракете «вверх, вправо…»
на клетчатой карте и запускают программу; «выбор» — развилка сказки (переход к шагу по названию).

На уроке ничего не запоминается и в журнал не пишется, что сказали дети (кроме режима репетиции).
"""

import queue
import random
import re
import threading
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from . import config

BUILTIN_DIR = Path(__file__).resolve().parent / "lessons"
USER_DIR = config.DATA_DIR / "lessons"

# Картинки, которые умеет рисовать экран урока (sputnik/ui/web/art.js): имя → подпись под картинкой
PICTURES = {
    "спутник": "Первый спутник", "ракета": "Ракета", "луна": "Луна", "солнце": "Солнце", "звёзды": "Звёзды",
    "земля": "Земля", "космонавт": "Космонавт", "планеты": "Планеты", "сатурн": "Сатурн", "комета": "Комета",
    "микрофон": "Уши — микрофон", "компьютер": "Голова — компьютер", "колонка": "Рот — колонка",
    "робот": "Робот", "марс": "Марс", "астероид": "Астероид",
}
SKINS = {"спутник": "sputnik", "sputnik": "sputnik", "золото": "classic", "золотое лицо": "classic", "classic": "classic",
         "маска": "mask", "синяя маска": "mask", "mask": "mask",
         "планета": "orb", "orb": "orb",
         "снежный шар": "snowglobe", "шар": "snowglobe", "snowglobe": "snowglobe", "снеговик": "snowman", "snowman": "snowman"}
SKIN_ORDER = ("sputnik", "classic", "mask", "orb", "snowglobe", "snowman")  # клавиши 1–6
KINDS = {"реплика": "say", "загадка": "quiz", "вопрос": "quiz", "зарядка": "game", "облик": "skin",
         "вопросы": "free", "запуск": "launch", "замри": "freeze", "маршрут": "maze", "выбор": "choice"}
SOUNDS = ("бип", "верно", "взлёт")
_STEP_KEYS = {"вид", "скажи", "картинка", "отгадка", "облик", "звук", "заметка", "ответы", "подсказка",
              "верно", "команда", "подпись", "отсчет", "раунды", "громкость", "карта", "цель", "вариант", "дальше", "музыка"}
END = "конец"  # «дальше: конец» — после этого шага урок окончен

# Готовые реакции: озвучиваются заранее вместе со сценарием
CORRECT = ("Правильно!", "Верно! Молодцы!", "Точно!")
WRONG = ("Не совсем. Попробуйте ещё!", "Хм, нет. Кто ещё знает?", "Почти! Подумайте ещё.")
HINT_INTRO = "Подсказка."
PRAISE = ("Молодцы!", "Здорово!", "Вот это да!", "Отлично, ребята!")
THINK = ("Хм, сейчас подумаю.", "Интересный вопрос!", "Так-так, сейчас.")
SKIN_SAID = {"sputnik": "Теперь я снова спутник!", "classic": "Теперь я золотой!", "mask": "Теперь я синяя маска!", "orb": "Теперь я планета!",
             "snowglobe": "Теперь я снежный шар!", "snowman": "Теперь я снеговик!"}
KID_DUNNO = config.KID_DUNNO
# Запуск ракеты
COUNT = ("Один!", "Два!", "Три!", "Четыре!", "Пять!", "Шесть!", "Семь!", "Восемь!", "Девять!", "Десять!")
LAUNCH_WEAK = "Маловато! Ракете нужно больше силы. Ещё раз, громче!"
LAUNCH_OK = ("Ура! Ракета полетела в космос!", "Вот это сила! Ракета улетела к звёздам!")
LAUNCH_LISTEN_S = 3.5  # сколько секунд после «Один!» слушаем крик
LAUNCH_SKIP_S = 0.4  # начало замера пропускаем: там хвост «Один!» из колонок
LAUNCH_WINDOW_S = 0.5  # громкость — среднее за полсекунды: нужен дружный крик, а не один громкий хлопок
# Шкала 0–1. Обычный разговор у встроенного микрофона ноутбука −13…−18 дБ ≈ 0,6–0,7; крик хором в микрофон — у 0 дБ
LAUNCH_QUIET_DB, LAUNCH_LOUD_DB = -35.0, -5.0


def shout_level(chunk: np.ndarray) -> float:
    """Громкость блока по шкале 0–1 для игры «запуск»."""
    db = 20 * np.log10(float(np.sqrt(np.mean(chunk ** 2))) + 1e-9)
    return float(np.clip((db - LAUNCH_QUIET_DB) / (LAUNCH_LOUD_DB - LAUNCH_QUIET_DB), 0, 1))


class ShoutMeter:
    """Громкость крика по блокам микрофона: начало пропускает, уровень — среднее за окно."""

    def __init__(self, rate: int, chunk: int):
        self._skip = round(LAUNCH_SKIP_S * rate / chunk)
        self._window = max(1, round(LAUNCH_WINDOW_S * rate / chunk))
        self._recent: list[float] = []

    def feed(self, chunk: np.ndarray) -> float | None:
        if self._skip:
            self._skip -= 1
            return None
        self._recent = (self._recent + [shout_level(chunk)])[-self._window:]
        # пока окно не набралось, делим на полное окно: короткий звук не даёт полного уровня
        return sum(self._recent) / self._window


# «Замри»
FREEZE = "Замри!"
UNFREEZE = ("Отомри! Танцуем!", "Танцуем дальше!", "Отомри!")
FREEZE_END = "Молодцы! Вы замирали, как настоящие космонавты! А теперь садитесь."
# «Маршрут»
MAZE_CRASH = "Бум! Ракета врезалась в астероид. В программе ошибка! Давайте исправим."
MAZE_EDGE = "Ой! Ракета вылетела за край карты. Давайте исправим программу."
MAZE_SHORT = "Программа закончилась, а мы ещё не долетели. Добавим команды!"
MAZE_WIN = "Ура! Долетели! Программа правильная!"
MAZE_EMPTY = "Программа пока пустая. Скажите, куда лететь!"
MAZE_HUH = "Не понял команду. Говорите: вверх, вниз, вправо или влево."
_MAZE_PHRASES = (MAZE_CRASH, MAZE_EDGE, MAZE_SHORT, MAZE_WIN, MAZE_EMPTY, MAZE_HUH)
_DIRS = {"up": (-1, 0), "down": (1, 0), "right": (0, 1), "left": (0, -1)}
_DIR_WORDS = {"вверх": "up", "наверх": "up", "вперед": "up", "вниз": "down", "низ": "down", "назад": "down",
              "вправо": "right", "направо": "right", "право": "right", "влево": "left", "налево": "left",
              "лево": "left"}
_NUMBERS = {"один": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "1": 1, "2": 2, "3": 3,
            "4": 4, "5": 5}
_RUN_WORDS = {"пуск", "старт", "поехали", "полетели", "лети", "запуск", "запускай"}
_UNDO_WORDS = {"стереть", "сотри", "убери", "отмена", "отменить", "удали"}
_CLEAR_WORDS = {"заново", "сначала", "очистить", "очисти"}


class ScriptError(ValueError):
    def __init__(self, line: int, text: str):
        super().__init__(f"строка {line}: {text}")
        self.line = line


@dataclass
class Step:
    title: str
    kind: str = "say"  # say | quiz | game | skin | free
    say: list[str] = field(default_factory=list)
    picture: str = ""
    answer_picture: str = ""
    caption: str = ""
    skin: str = ""
    sound: str = ""
    notes: list[str] = field(default_factory=list)
    answers: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    correct: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    count: int = 10  # запуск: с какого числа обратный отсчёт
    loudness: int = 8  # запуск: какой крик нужен для взлёта с первой попытки, 1 (шёпот) – 10 (очень громко)
    rounds: int = 5  # «замри»: сколько раз музыка останавливается
    music: str = ""  # «замри»: свой трек (файл в папке уроков); пусто — встроенная музыка
    maze: list[list[str]] = field(default_factory=list)  # «маршрут»: клетки: . пусто, Р ракета, Ц цель, А астероид
    target: str = "луна"  # «маршрут»: картинка цели
    options: list[tuple[str, str]] = field(default_factory=list)  # «выбор»: (что сказать, название шага)
    goto: str = ""  # «дальше: Название» — следующий шаг не по порядку (сказка с развилками)
    line: int = 0


@dataclass
class Script:
    name: str
    title: str
    skin: str = "sputnik"
    section: str = ""  # «раздел: дополнительно» — в списке уроков отдельной группой
    steps: list[Step] = field(default_factory=list)

    def find(self, title: str) -> int:
        """Номер шага по названию (без учёта регистра); END — за последним шагом."""
        if title.lower() == END:
            return len(self.steps)
        return next((i for i, s in enumerate(self.steps) if s.title.lower() == title.lower()), -1)

    def picture_of(self, title: str) -> str:
        i = self.find(title)
        return self.steps[i].picture if 0 <= i < len(self.steps) else ""

    def phrases(self) -> list[str]:
        """Всё, что Спутник может сказать на этом уроке, — чтобы озвучить заранее."""
        out = []
        for s in self.steps:
            out += s.say + s.hints + s.correct + s.commands + [text for text, _ in s.options]
            if s.kind == "launch":
                out += [COUNT[i] for i in range(max(s.count, 3) - 1, -1, -1)] + [LAUNCH_WEAK]
                out += [] if s.correct else list(LAUNCH_OK)
            elif s.kind == "freeze":
                out += [FREEZE, *UNFREEZE, FREEZE_END]
            elif s.kind == "maze":
                out += list(_MAZE_PHRASES)
        out += [HINT_INTRO] if any(s.hints for s in self.steps) else []
        out += [*CORRECT, *WRONG, *PRAISE, *THINK, KID_DUNNO]
        if any(s.kind == "skin" for s in self.steps):
            out += SKIN_SAID.values()
        return list(dict.fromkeys(out))

    def to_ui(self) -> dict:
        kinds = {v: k for k, v in KINDS.items() if k != "вопрос"}
        return {"name": self.name, "title": self.title, "skin": self.skin, "section": self.section, "steps": [
            {"title": s.title, "kind": s.kind, "kind_ru": kinds[s.kind], "say": s.say, "picture": s.picture,
             "answer_picture": s.answer_picture, "notes": s.notes, "answers": s.answers, "hints": s.hints,
             "correct": s.correct, "commands": s.commands, "skin": s.skin, "sound": s.sound, "count": s.count, "loudness": s.loudness,
             "rounds": s.rounds, "maze": s.maze, "target": s.target, "goto": s.goto,
             "options": [{"text": t, "step": g, "picture": self.picture_of(g)} for t, g in s.options]}
            for s in self.steps]}


def parse(text: str, name: str = "") -> Script:
    """Сценарий из текста. Ошибка — ScriptError с номером строки, чтобы её было легко найти в файле."""
    script = Script(name=name, title=name)
    variables: dict[str, str] = {}
    step: Step | None = None

    def subst(value: str, n: int) -> str:
        def var(m: re.Match) -> str:
            key = m.group(1).strip().lower()
            if key not in variables:
                raise ScriptError(n, f"не задано {{{m.group(1)}}} — добавьте в начало файла строку «{key}: …»")
            # «{папа} будет роботом» в начале предложения — с заглавной буквы
            start = not value[:m.start()].strip() or re.search(r"[.!?…]\s*$", value[:m.start()])
            return variables[key][:1].upper() + variables[key][1:] if start else variables[key]
        return re.sub(r"\{([^{}]+)\}", var, value)

    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") and not line.startswith("##"):
            continue
        if line.startswith("##"):
            title = line.lstrip("#").strip()
            if not title:
                raise ScriptError(n, "у шага нет названия: «## Название»")
            step = Step(title=title, line=n)
            script.steps.append(step)
            continue
        if ":" not in line:
            raise ScriptError(n, f"не понял строку «{line}» — нужно «ключ: значение»")
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower().replace("ё", "е")
        key = {"верно": "верно", "команды": "команда", "ответ": "ответы", "подсказки": "подсказка",
               "заметки": "заметка"}.get(key, key)
        if not value:
            raise ScriptError(n, f"пустое значение у «{key}»")
        if step is None:  # начало файла: название урока, облик, подстановки вроде «папа: папа Миши»
            if key == "название":
                script.title = value
            elif key == "облик":
                if value.lower() not in SKINS:
                    raise ScriptError(n, f"облик «{value}» не знаю — бывает спутник, золото, маска, планета")
                script.skin = SKINS[value.lower()]
            elif key == "раздел":
                script.section = value
            else:
                variables[key] = value
            continue
        if key not in _STEP_KEYS:
            raise ScriptError(n, f"неизвестный ключ «{key}» — бывают: {', '.join(sorted(_STEP_KEYS))}")
        value = subst(value, n)
        if key == "вид":
            if value.lower() not in KINDS:
                raise ScriptError(n, f"вид «{value}» не знаю — бывают: {', '.join(KINDS)}")
            step.kind = KINDS[value.lower()]
        elif key == "скажи":
            step.say.append(value)
        elif key in ("картинка", "отгадка"):
            pic = value.lower()
            if pic not in PICTURES:
                raise ScriptError(n, f"картинки «{value}» нет — есть: {', '.join(PICTURES)}")
            if key == "картинка":
                step.picture = pic
            else:
                step.answer_picture = pic
        elif key == "облик":
            if value.lower() not in SKINS:
                raise ScriptError(n, f"облик «{value}» не знаю — бывает спутник, золото, маска, планета")
            step.skin = SKINS[value.lower()]
        elif key == "звук":
            if value.lower() not in SOUNDS:
                raise ScriptError(n, f"звука «{value}» нет — есть: {', '.join(SOUNDS)}")
            step.sound = value.lower()
        elif key == "заметка":
            step.notes.append(value)
        elif key == "ответы":
            step.answers += [a.strip() for a in value.split(",") if a.strip()]
        elif key == "подсказка":
            step.hints.append(value)
        elif key == "верно":
            step.correct.append(value)
        elif key == "команда":
            step.commands.append(value)
        elif key == "подпись":
            step.caption = value
        elif key in ("отсчет", "раунды", "громкость"):
            if not value.isdigit() or not 1 <= int(value) <= 10:
                raise ScriptError(n, f"«{key}» — число от 1 до 10")
            if key == "отсчет":
                step.count = int(value)
            elif key == "громкость":
                step.loudness = int(value)
            else:
                step.rounds = int(value)
        elif key == "карта":
            row = [_MAZE_CELLS.get(c.lower()) for c in value.split()]
            if None in row:
                raise ScriptError(n, "в карте бывают только . (пусто), Р (ракета), Ц (цель) и А (астероид), через пробел")
            step.maze.append(row)
        elif key == "цель":
            if value.lower() not in PICTURES:
                raise ScriptError(n, f"картинки «{value}» нет — есть: {', '.join(PICTURES)}")
            step.target = value.lower()
        elif key == "вариант":
            parts = re.split(r"\s*(?:→|->)\s*", value)
            if len(parts) != 2 or not all(parts):
                raise ScriptError(n, "вариант пишется так: «вариант: Летим на Луну! → Название шага»")
            step.options.append((parts[0], parts[1]))
        elif key == "дальше":
            step.goto = value
        elif key == "музыка":
            step.music = value

    if not script.steps:
        raise ScriptError(1, "в сценарии нет ни одного шага «## Название»")
    for s in script.steps:
        if s.kind == "quiz" and not s.answers:
            raise ScriptError(s.line, f"у загадки «{s.title}» нет строки «ответы: …»")
        if s.kind == "game" and not s.commands:
            raise ScriptError(s.line, f"у зарядки «{s.title}» нет ни одной строки «команда: …»")
        if s.answers and s.kind != "quiz":
            s.kind = "quiz"  # «ответы» без «вид: загадка» — всё равно загадка
        if s.kind == "maze":
            cells = [c for row in s.maze for c in row]
            if not s.maze or len({len(r) for r in s.maze}) != 1:
                raise ScriptError(s.line, f"у маршрута «{s.title}» нужна карта: строки «карта: …» одинаковой длины")
            if cells.count("R") != 1 or cells.count("T") != 1:
                raise ScriptError(s.line, f"на карте «{s.title}» должна быть одна ракета Р и одна цель Ц")
        if s.kind == "choice" and not 2 <= len(s.options) <= 3:
            raise ScriptError(s.line, f"у выбора «{s.title}» нужно два или три «вариант: …»")
        for _, title in s.options + ([("", s.goto)] if s.goto else []):
            if script.find(title) < 0:
                raise ScriptError(s.line, f"в шаге «{s.title}» ссылка на шаг «{title}», а такого шага нет")
    return script


_MAZE_CELLS = {".": ".", "р": "R", "p": "R", "ц": "T", "л": "T", "а": "A", "#": "A"}


def maze_commands(text: str) -> tuple[list[str], str]:
    """«Два раза вправо, потом вверх» → (["right", "right", "up"], ""); «пуск» → ([], "run");
    «сотри» → ([], "undo"); «заново» → ([], "clear")."""
    out: list[str] = []
    count = 0
    words = _words(text)
    for i, w in enumerate(words):
        if w in _RUN_WORDS:
            return out, "run"
        if w in _UNDO_WORDS:
            return out, "undo"
        if w in _CLEAR_WORDS:
            return out, "clear"
        if w in _NUMBERS:
            # «вправо два раза» — число после команды относится к ней
            if out and i + 1 < len(words) and words[i + 1].startswith("раз") and not count:
                out += [out[-1]] * (_NUMBERS[w] - 1)
            else:
                count = _NUMBERS[w]
            continue
        d = _DIR_WORDS.get(w) or next((v for k, v in _DIR_WORDS.items() if len(k) > 4 and _same_word(w, k)), None)
        if d:
            out += [d] * (count or 1)
            count = 0
    return out, ""


def lesson_files() -> list[Path]:
    """Уроки: свои (в папке данных) и встроенные. Свой с тем же именем заменяет встроенный."""
    found: dict[str, Path] = {}
    for folder in (BUILTIN_DIR, USER_DIR):
        if folder.is_dir():
            for path in sorted(folder.glob("*.txt")):
                found[path.stem.lower()] = path
    return sorted(found.values(), key=lambda p: p.stem.lower())


def load(name: str) -> Script:
    path = next((p for p in lesson_files() if p.stem == name), None)
    if path is None:
        raise FileNotFoundError(f"урок «{name}» не найден")
    script = parse(path.read_text(encoding="utf-8"), path.stem)
    for step in script.steps:  # «музыка: трек.mp3» — файл рядом с уроком или в папке своих уроков
        if step.music:
            found = next((d / step.music for d in (path.parent, USER_DIR, BUILTIN_DIR) if (d / step.music).is_file()), None)
            if found is None:
                raise ScriptError(step.line, f"файл музыки «{step.music}» не найден — положите его в папку уроков")
            step.music = str(found)
    return script


# --- проверка ответа ---

def _words(text: str) -> list[str]:
    return re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е"))


def _same_word(heard: str, expected: str) -> bool:
    """«луну» ≈ «луна», «гагарина» ≈ «гагарин», «спудник» ≈ «спутник»; короткие слова — только точно."""
    if heard == expected:
        return True
    if len(expected) <= 3:
        return False
    stem = expected[:-1] if expected[-1] in "аяоеиыуюйь" else expected
    if len(stem) >= 3 and heard.startswith(stem) and len(heard) - len(stem) <= 3:
        return True
    return SequenceMatcher(None, heard, expected).ratio() >= 0.8


def is_correct(heard: str, answers: list[str]) -> bool:
    """В услышанном есть один из ответов: все его слова, в любой форме («луну», «это Луна!»)."""
    words = _words(heard)
    for answer in answers:
        need = _words(answer)
        if need and all(any(_same_word(w, x) for w in words) for x in need):
            return True
    return False


# --- звуки ---

def sound(name: str, rate: int = 24000) -> np.ndarray:
    """«бип» — сигнал первого спутника (короткие гудки), «верно» — весёлое арпеджио."""
    def tone(freq: float, dur: float, decay: float = 0.0) -> np.ndarray:
        t = np.arange(int(dur * rate)) / rate
        env = np.minimum(1, t / 0.008) * np.minimum(1, (dur - t) / 0.02)
        if decay:
            env = env * np.exp(-t * decay)
        return np.sin(2 * np.pi * freq * t) * env

    gap = lambda s: np.zeros(int(s * rate))  # noqa: E731
    if name == "взлёт":  # гул двигателя нарастает и уходит вверх
        n = int(2.2 * rate)
        t = np.arange(n) / rate
        noise = np.random.default_rng(3).standard_normal(n)
        rumble = np.convolve(noise, np.ones(40) / 40, mode="same") * 3
        hiss = np.diff(noise, prepend=0) * 0.15
        env = np.minimum(1, t / 0.6) * np.minimum(1, (2.2 - t) / 0.7)
        sweep = np.sin(2 * np.pi * np.cumsum(120 + 500 * (t / 2.2) ** 2) / rate) * 0.25
        return (np.tanh((rumble + hiss + sweep) * env * 1.5) * 0.45).astype(np.float32)
    if name == "тик":
        return (0.35 * tone(1500, 0.06, 40)).astype(np.float32)
    if name == "бум":
        n = int(0.7 * rate)
        t = np.arange(n) / rate
        body = np.sin(2 * np.pi * np.cumsum(40 + 120 * np.exp(-t * 12)) / rate) * np.exp(-t * 5)
        noise = np.convolve(np.random.default_rng(5).standard_normal(n), np.ones(12) / 12, mode="same")
        return (np.tanh((body + noise * np.exp(-t * 9)) * 1.8) * 0.5).astype(np.float32)
    if name == "бип":
        beep = 0.6 * tone(1000, 0.22) + 0.15 * tone(2000, 0.22)
        audio = np.concatenate([beep, gap(0.25), beep, gap(0.25), beep, gap(0.25), beep])
    else:
        notes = [523.25, 659.25, 783.99, 1046.5]  # до-ми-соль-до
        audio = np.concatenate([0.45 * tone(f, 0.16 if i < 3 else 0.5, 6 if i == 3 else 0)
                                for i, f in enumerate(notes)])
    return (audio * 0.6).astype(np.float32)


_MUSIC: dict = {}
BPM = 126


def _lowpass(x: np.ndarray, taps: int) -> np.ndarray:
    """Простой фильтр нижних частот (скользящее среднее) — смягчить звук синтезатора."""
    return np.convolve(x, np.ones(taps) / taps, mode="same")


def dance_music(rate: int = 24000) -> np.ndarray:
    """Танцевальный трек для «замри», 16 тактов (~30 с), 126 ударов в минуту, до мажор (C–G–Am–F).
    Ровная «бочка» на каждую долю, хлопки, открытые тарелки на слабые доли, диско-бас октавами с «качанием»
    от бочки, аккорды-стабы, запоминающийся мотив и космические «пиу» и подъёмы перед сменой части.
    Синтез на numpy, без сэмплов и чужой музыки; считается один раз."""
    if rate in _MUSIC:
        return _MUSIC[rate]
    rng = np.random.default_rng(12)
    beat = 60 / BPM
    bars = 16
    n = int(bars * 4 * beat * rate)
    drums, bass, keys, lead, fx = (np.zeros(n) for _ in range(5))

    def put(bus: np.ndarray, at: float, sig: np.ndarray, gain: float = 1.0):
        i = int(at * rate)
        if i >= n:
            return
        sig = sig[: n - i]
        bus[i:i + len(sig)] += sig * gain

    def tt(dur: float) -> np.ndarray:
        return np.arange(int(dur * rate)) / rate

    def saw(freq: float, dur: float, harmonics: int = 10) -> np.ndarray:
        t = tt(dur)
        return sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, harmonics + 1)
                   if freq * k < rate / 2 - 500)

    def square(freq: float, dur: float) -> np.ndarray:
        t = tt(dur)
        vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.minimum(1, t / 0.15)  # лёгкое вибрато
        ph = 2 * np.pi * freq * np.cumsum(vib) / rate
        return sum(np.sin(k * ph) / k for k in (1, 3, 5, 7))

    def env(dur: float, attack: float, decay: float) -> np.ndarray:
        t = tt(dur)
        return np.minimum(1, t / attack) * np.exp(-t * decay)

    # --- ударные ---
    t = tt(0.32)
    kick = np.sin(2 * np.pi * np.cumsum(48 + 130 * np.exp(-t * 35)) / rate) * np.exp(-t * 8)
    kick += rng.standard_normal(len(t)) * np.exp(-t * 400) * 0.3  # щелчок атаки
    kick = np.tanh(kick * 1.8)
    t = tt(0.25)
    noise = rng.standard_normal(len(t))
    clap = np.diff(noise, prepend=0) * (np.exp(-t * 20) + 0.6 * np.exp(-np.abs(t - 0.012) * 300)) * 0.45
    clap += np.sin(2 * np.pi * 210 * t) * np.exp(-t * 35) * 0.25
    t = tt(0.22)
    open_hat = np.diff(np.diff(rng.standard_normal(len(t)), prepend=0), prepend=0) * np.exp(-t * 14) * 0.13
    t = tt(0.04)
    closed_hat = np.diff(np.diff(rng.standard_normal(len(t)), prepend=0), prepend=0) * np.exp(-t * 90) * 0.1

    chords = [(261.63, 329.63, 392.00), (246.94, 293.66, 392.00), (220.00, 261.63, 329.63), (220.00, 261.63, 349.23)]
    roots = [65.41, 49.00, 55.00, 43.65]  # до, соль, ля, фа
    # Мотив на 2 такта (номер шестнадцатой, нота, длина в шестнадцатых); повторяется, во второй части — выше
    E5, G5, A5, C6, D6, B4, C5, D5 = 659.25, 783.99, 880.0, 1046.5, 1174.66, 493.88, 523.25, 587.33
    hook = [(0, E5, 2), (3, G5, 1), (4, A5, 2), (6, G5, 2), (10, E5, 2), (12, D5, 2), (14, C5, 2),
            (16, D5, 2), (19, E5, 1), (20, G5, 3), (24, E5, 2), (27, D5, 1), (28, C5, 2), (30, B4, 2)]
    s16 = beat / 4

    for bar in range(bars):
        c = bar % 4
        part = bar // 8  # 0 — первая часть, 1 — вторая (плотнее и выше)
        start = bar * 4 * beat
        for b in range(4):
            at = start + b * beat
            put(drums, at, kick, 0.95)
            put(drums, at + beat / 2, open_hat)
            if b in (1, 3):
                put(drums, at, clap, 0.8)
            for k in range(4):  # шестнадцатые тарелки с акцентами
                put(drums, at + k * s16, closed_hat, (0.5, 0.25, 0.7, 0.3)[k] * (1.2 if part else 0.8))
        if bar % 8 == 7:  # сбивка хлопками в конце части
            for k in range(8, 16):
                put(drums, start + k * s16, clap, 0.25 + 0.05 * (k - 8))
        # диско-бас: октавы восьмыми
        for e in range(8):
            f = roots[c] * (2 if e % 2 else 1)
            put(bass, start + e * beat / 2, _lowpass(saw(f, beat * 0.45, 8), 6) * env(beat * 0.45, 0.004, 6), 0.33)
        # аккорды-стабы на слабые доли (во второй части — ещё и на «и» после сильной)
        for b in range(4):
            for off in ((0.5,) if not part else (0.5, 0.75)):
                for f in chords[c]:
                    put(keys, start + (b + off) * beat, saw(f, beat * 0.22, 6) * env(beat * 0.22, 0.003, 14), 0.06)
        # мотив
        if bar >= 2 or part:
            for pos, f, length in hook if bar % 2 == 0 else []:
                dur = length * s16 * 0.95
                note = square(f * (2 if part else 1), dur) * env(dur, 0.006, 3) * np.minimum(1, (dur - tt(dur)) / 0.02)
                put(lead, start + pos * s16, note, 0.11 if part else 0.13)
        # космическое «пиу» на начало каждой второй части фразы
        if bar % 4 == 0:
            t = tt(0.35)
            zap = np.sin(2 * np.pi * np.cumsum(2400 * np.exp(-t * 9) + 300) / rate) * np.exp(-t * 7)
            put(fx, start, zap, 0.12)
        # подъём перед второй частью и перед повтором
        if bar % 8 == 6:
            t = tt(2 * 4 * beat)
            sweep = _lowpass(rng.standard_normal(len(t)), 3) * (t / t[-1]) ** 2
            put(fx, start, sweep, 0.12)

    # «качание»: бас и аккорды приглушаются на каждый удар бочки — тот самый танцевальный пульс
    pump = np.ones(n)
    duck = 1 - 0.65 * np.exp(-tt(beat) * 14)
    for i in range(bars * 4):
        a = int(i * beat * rate)
        pump[a:a + len(duck)] = duck[: n - a]
    lead_echo = np.zeros(n)
    d = int(3 * s16 * rate)  # эхо мотива через три шестнадцатых
    lead_echo[d:] = lead[:-d] * 0.35
    mix = drums + (bass + keys) * pump + lead + lead_echo + fx
    mix = np.tanh(mix / np.abs(mix).max() * 1.6)
    mix *= 0.12 / np.sqrt(np.mean(mix ** 2))  # громкость примерно как у голоса Спутника
    _MUSIC[rate] = np.clip(mix, -0.95, 0.95).astype(np.float32)
    return _MUSIC[rate]


def load_music(path: str, rate: int = 24000) -> np.ndarray:
    """Свой трек для «замри» (mp3, ogg, wav…): моно, нужная частота, громкость как у голоса."""
    key = (path, rate)
    if key not in _MUSIC:
        import av

        # PyAV сам приводит любой формат к моно float на нужной частоте
        resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
        chunks = []
        with av.open(path) as f:
            for frame in f.decode(audio=0):
                chunks += [r.to_ndarray().reshape(-1) for r in resampler.resample(frame)]
        chunks += [r.to_ndarray().reshape(-1) for r in resampler.resample(None)]
        audio = np.concatenate(chunks).astype(np.float32)
        audio *= 0.12 / max(float(np.sqrt(np.mean(audio ** 2))), 1e-4)
        _MUSIC[key] = np.clip(audio, -0.95, 0.95)
    return _MUSIC[key]


def music_clip(seconds: float, rate: int = 24000, path: str = "") -> np.ndarray:
    """Кусок музыки нужной длины со случайного места; конец обрывается (так и задумано — «замри!»)."""
    loop = load_music(path, rate) if path else dance_music(rate)
    beat = int(60 / BPM * rate)
    n = int(seconds * rate)
    if path:  # свой трек: не с самого начала и не с хвоста
        start = random.randrange(int(len(loop) * 0.1), max(int(len(loop) * 0.1) + 1, len(loop) - n))
    else:
        start = random.randrange(0, len(loop) // beat) * beat
    clip = np.tile(loop, n // len(loop) + 2)[start:start + n].copy()
    clip[-int(0.03 * rate):] *= np.linspace(1, 0, int(0.03 * rate))  # без щелчка
    clip[:int(0.01 * rate)] *= np.linspace(0, 1, int(0.01 * rate))
    return clip


# --- ход урока ---

class Lesson:
    """Урок, открытый в окне. running — урок идёт: Спутник слушает только по пробелу и отвечает по сценарию.

    Клавиши ведущего приходят из потока окна (command, listen); выполняет их по очереди один рабочий поток,
    поэтому фразы не наслаиваются. «Дальше» во время речи обрывает её и сразу переходит дальше."""

    def __init__(self, assistant, script: Script):
        from .llm import Brain

        self.a = assistant
        self.script = script
        self.running = False
        self.rehearsal = False
        self.index = -1  # текущий шаг; -1 — урок ещё не начался (на экране только Спутник)
        self.sub = 0  # зарядка: сколько команд уже прозвучало
        self.hint_no = 0
        self.answered = False
        self.status = "ready"
        self.heard = ""
        self.verdict = ""  # verno | wrong | empty | answer — что вышло с последней услышанной фразой
        self.skin = script.skin
        self.picture = ""
        self.caption = ""
        self.started_at = 0.0
        self.prep = {"done": 0, "total": 0, "busy": False, "missing": None}
        self.launch: dict | None = None  # запуск: {"phase": count|listen|weak|fly, "n", "attempt"}
        self.freeze: dict | None = None  # «замри»: {"phase": dance|freeze|done, "round", "rounds"}
        self.maze: dict | None = None  # «маршрут»: {"pos", "dir", "program", "at", "phase"}
        self._trail: list[int] = []  # пройденные шаги — «назад» в сказке с развилками
        self._meter = threading.Event()  # запуск: микрофон меряет громкость
        self._levels: list[float] = []
        self._mic_alive = False
        self._last: list[str] = []  # что прозвучало последним — для «повторить»
        self._queue: queue.Queue = queue.Queue()
        self._ptt = threading.Event()
        self._closed = False
        self.kid_brain = Brain(assistant.memory, kid=True)
        if assistant.ui:
            self.kid_brain.on_emotion = assistant._show_emotion
        threading.Thread(target=self._worker, daemon=True).start()

    # --- из окна ---

    def start(self, rehearsal: bool):
        self.rehearsal = rehearsal
        self.running = True
        self.index, self.sub, self.answered, self.hint_no = -1, 0, False, 0
        self.skin, self.picture, self.caption = self.script.skin, "", ""
        self.launch = self.freeze = self.maze = None
        self._trail = []
        self.heard = self.verdict = ""
        self.started_at = time.monotonic()
        self.status = "ready"
        self._log(f"урок «{self.script.title}» начался{' (репетиция)' if rehearsal else ''}")
        self.emit()

    def stop(self):
        self.running = False
        self._ptt.clear()
        self._interrupt()
        self.status = "ready"
        self._log("урок окончен")
        self.emit()

    def close(self):
        self.stop()
        self._closed = True
        self._queue.put(None)

    def command(self, name: str, arg=None):
        """Клавиша ведущего: next, back, repeat, yes, no, hint, praise, skin (arg 1–3), goto (arg — шаг),
        hush, play (arg — фраза), resynth (arg — фраза)."""
        if name == "hush":
            self._interrupt()
            return
        if name in ("next", "back", "goto", "skin", "yes", "no", "hint", "praise", "repeat", "play", "resynth"):
            self._interrupt()  # новое действие обрывает то, что звучит
        self._queue.put((name, arg))

    def listen(self, on: bool):
        """Пробел зажат — микрофон пишет; отпущен — распознаём, что сказали."""
        if not self.running:
            return
        if on:
            self._interrupt()
            self._ptt.set()
            self.status = "listening"
            self.a.ui.emit("state", state="listening")
            self.emit()
        else:
            self._ptt.clear()

    # --- микрофон (поток голоса) ---

    def run_mic(self, mic, recognizer):
        """Пока идёт урок: пишем микрофон, только пока зажат пробел, и отдаём фразу рабочему потоку."""
        frames: list[np.ndarray] = []
        limit = int(config.MAX_PHRASE_S * config.MIC_RATE / mic.chunk)
        meter: ShoutMeter | None = None
        while self.running and not self._closed:
            chunk = mic.read()
            if self._meter.is_set():
                if meter is None:  # замер начался: накопленное в очереди не считаем
                    meter = ShoutMeter(mic.rate, mic.chunk)
                    mic.clear()
                    continue
                self._mic_alive = True
                level = meter.feed(chunk)
                if level is not None:
                    self._levels.append(level)
                    if len(self._levels) % 3 == 0:
                        self.a.ui.emit("lesson_level", level=round(level, 3))
            else:
                meter = None
            if self._ptt.is_set():
                frames.append(chunk)
                if len(frames) < limit:
                    continue
                self._ptt.clear()  # держат слишком долго — распознаём, что есть
            if frames:
                audio, frames = np.concatenate(frames), []
                self.status = "recognizing"
                self.emit()
                text = recognizer(audio) if len(audio) > 0.25 * config.MIC_RATE else ""
                self._queue.put(("heard", text))

    # --- рабочий поток ---

    def _worker(self):
        while (item := self._queue.get()) is not None:
            name, arg = item
            self.a._interrupted.clear()
            try:
                getattr(self, f"_do_{name}")(arg)
            except Exception as e:
                from .main import log

                log("система", f"урок: не получилось ({name}): {e}")
            if not self._ptt.is_set():  # пока пробел зажат, на экране «слушаю»
                self.status = ("finished" if self.index >= len(self.script.steps)
                               else "waiting" if self._waiting() else "ready")
            if self.running:
                self.a.ui.emit("state", state="dialog")
            self.emit()

    def _waiting(self) -> bool:
        step = self.step
        return bool(step and (step.kind == "quiz" and not self.answered or step.kind == "free"
                              or step.kind == "choice" or step.kind == "maze" and self.maze["phase"] != "win"))

    @property
    def step(self) -> Step | None:
        return self.script.steps[self.index] if 0 <= self.index < len(self.script.steps) else None

    def _enter(self, index: int, speak: bool = True):
        self.index = max(-1, min(index, len(self.script.steps)))
        self.sub, self.hint_no, self.answered = 0, 0, False
        self.heard = self.verdict = ""
        self.launch = self.freeze = None
        step = self.step
        self.maze = self._maze_start(step) if step and step.kind == "maze" else None
        if step is None:
            self.picture, self.caption = "", ""
            self._last = []
            self.emit()
            return
        if step.skin:
            self.skin = step.skin
        self.picture = step.picture
        self.caption = step.caption or (PICTURES.get(step.picture, "") if step.picture else "")
        self._last = list(step.say)
        self.emit()
        if not speak:
            return
        if step.sound:
            self._sound(step.sound)
        self._speak(step.say)
        if self.a._interrupted.is_set():
            return
        if step.kind == "launch":
            self._launch()
        elif step.kind == "freeze":
            self._freeze()

    def _do_next(self, _):
        step = self.step
        if step and step.kind == "game" and self.sub < len(step.commands):
            self._speak([step.commands[self.sub]])
            self.sub += 1
            return
        if step and step.kind == "choice":
            return  # сказка ждёт выбора: 1, 2, 3
        if self.index < len(self.script.steps):
            self._trail.append(self.index)
            self._enter(self.script.find(step.goto) if step and step.goto else self.index + 1)

    def _do_back(self, _):
        self._enter(self._trail.pop() if self._trail else self.index - 1, speak=False)

    def _do_goto(self, index):
        self._trail.append(self.index)
        self._enter(int(index), speak=False)

    def _do_repeat(self, _):
        step = self.step
        if step and step.kind == "launch":
            self._launch()
        elif step and step.kind == "maze":
            self._maze_reset(clear=True)
        else:
            self._speak(self._last)

    def _do_praise(self, _):
        self._speak([random.choice(PRAISE)])

    def _do_skin(self, number):
        step = self.step
        if step and step.kind == "choice":
            if int(number) <= len(step.options):
                self._choose(int(number) - 1)
            return
        skin = SKIN_ORDER[int(number) - 1]
        self.skin = skin
        self.emit()
        if self.step and self.step.kind == "skin":
            self._speak([SKIN_SAID[skin]])

    def _do_yes(self, _):
        step = self.step
        if step and step.kind == "quiz":
            self._right()
        elif step and step.kind == "maze":
            self._maze_run()

    def _do_no(self, _):
        step = self.step
        if step and step.kind == "quiz" and not self.answered:
            self._wrong()
        elif step and step.kind == "maze" and self.maze["program"]:
            self.maze["program"].pop()
            self.emit()

    def _do_hint(self, _):
        step = self.step
        if step and step.kind == "quiz" and step.hints:
            hint = step.hints[min(self.hint_no, len(step.hints) - 1)]
            self.hint_no += 1
            self._speak([HINT_INTRO, hint])

    def _do_play(self, text):
        self._speak([text])

    def _do_resynth(self, text):
        self.status = "preparing"
        self.emit()
        audio = self.a.voice.synth(text, keep=True, fresh=True) if self.a.voice else None
        self._play(audio, text)

    def _do_prepare(self, _):
        self.prepare()

    def _do_heard(self, text: str):
        self.heard = text
        step = self.step
        if not text:
            self.verdict = "empty"
            self._log("не расслышал")
            return
        if self.rehearsal:
            self._log(f"услышал: {text}")
        if step and step.kind == "quiz" and not self.answered:
            if is_correct(text, step.answers):
                self.verdict = "verno"
                self._right()
            else:
                self.verdict = "wrong"
                self._wrong()
        elif step and step.kind == "free":
            self.verdict = "answer"
            self._free(text)
        elif step and step.kind == "maze":
            self._maze_heard(text)
        elif step and step.kind == "choice":
            found = [i for i, (say, title) in enumerate(step.options)
                     if is_correct(text, [title]) or is_correct(text, [w for w in _words(say) if len(w) >= 4][-1:])]
            self.verdict = "answer" if len(found) == 1 else "ignored"
            if len(found) == 1:
                self._choose(found[0])
        else:
            self.verdict = "ignored"  # шаг без ответа: услышанное только показываем ведущему

    def _right(self):
        step = self.step
        self.answered = True
        if step.answer_picture:
            self.picture = step.answer_picture
            self.caption = step.caption or PICTURES[step.answer_picture]
        self.emit()
        self._sound("верно")
        self._speak(step.correct or [random.choice(CORRECT)])

    def _wrong(self):
        step = self.step
        if self.hint_no < len(step.hints):
            hint = step.hints[self.hint_no]
            self.hint_no += 1
            self._speak([random.choice(WRONG[2:]), HINT_INTRO, hint])
        else:
            self._speak([random.choice(WRONG[:2])])

    def _free(self, text: str):
        """Свободный вопрос ребёнка: короткий ответ детского режима или «спросите взрослых»."""
        if not self.rehearsal:
            self._log(f"вопрос ребёнка ({len(text.split())} сл.)")
        from .llm import KID_BLOCK

        if KID_BLOCK.search(text):
            self._speak([KID_DUNNO])
            return
        self.status = "thinking"
        self.emit()
        filler = threading.Thread(target=self._speak, args=([random.choice(THINK)],), daemon=True)
        filler.start()  # пока говорит «сейчас подумаю», модель уже отвечает
        self.a.respond(text, brain=self.kid_brain)
        filler.join()

    # --- игры ---

    def _wait(self, seconds: float) -> bool:
        """Подождать; True — если за это время перебили (новая клавиша или Esc)."""
        return self.a._interrupted.wait(seconds)

    def _launch(self):
        """Обратный отсчёт, крик «Поехали!», ракета взлетает. Слабый крик — ещё одна попытка с «три, два, один»."""
        step = self.step
        for attempt in (1, 2):
            count = step.count if attempt == 1 else 3
            self.launch = {"phase": "count", "n": count, "attempt": attempt}
            for n in range(count, 0, -1):
                self.launch["n"] = n
                self.emit()
                started = time.monotonic()
                self._speak([COUNT[n - 1]])
                if self._wait(max(0.0, 1.0 - (time.monotonic() - started))):
                    self.launch = None
                    return
            self.launch = {"phase": "listen", "n": 0, "attempt": attempt}
            self.status = "listening"
            self.emit()
            self._levels, self._mic_alive = [], False
            self._meter.set()
            interrupted = self._wait(LAUNCH_LISTEN_S)
            self._meter.clear()
            if interrupted:
                self.launch = None
                return
            peak = max(self._levels, default=0.0)
            self._log(f"запуск: крик {peak:.2f}, нужно {step.loudness / 10:.1f} (попытка {attempt})")
            if attempt == 1 and self._mic_alive and peak < step.loudness / 10:
                self.launch = {"phase": "weak", "n": 0, "attempt": attempt, "peak": peak}
                self.emit()
                self._speak([LAUNCH_WEAK])
                if self.a._interrupted.is_set():
                    return
                continue
            self.launch = {"phase": "fly", "n": 0, "attempt": attempt, "peak": peak}
            self.emit()
            self._sound("взлёт")
            self._speak(step.correct or [random.choice(LAUNCH_OK)])
            return

    def _freeze(self):
        """«Замри»: музыка играет случайное время и обрывается, Спутник говорит «Замри!», через пару секунд — «Отомри!»."""
        rounds = self.step.rounds
        for r in range(1, rounds + 1):
            self.freeze = {"phase": "dance", "round": r, "rounds": rounds}
            self.status = "speaking"
            self.emit()
            self.a.ui.emit("emotion", emotion="радость")
            if self.a.speaker:
                with self.a._speak_lock:
                    if not self.a._interrupted.is_set():
                        self.a.speaker.play(music_clip(random.uniform(5, 10), path=self.step.music), 24000)
            elif self._wait(random.uniform(5, 10)):
                break
            if self.a._interrupted.is_set():
                break
            self.freeze["phase"] = "freeze"
            self.emit()
            self.a.ui.emit("emotion", emotion="удивление")
            self._speak([FREEZE])
            if self._wait(3.5):
                break
            if r < rounds:
                self._speak([random.choice(UNFREEZE)])
        else:
            self.freeze = {"phase": "done", "round": rounds, "rounds": rounds}
            self.emit()
            self.a.ui.emit("emotion", emotion="радость")
            self._speak([FREEZE_END])
            return
        self.freeze = None

    def _maze_start(self, step: Step) -> dict:
        start = next((r, c) for r, row in enumerate(step.maze) for c, x in enumerate(row) if x == "R")
        return {"pos": list(start), "start": list(start), "dir": "up", "program": [], "at": -1, "phase": "edit"}

    def _maze_reset(self, clear: bool = False):
        m = self.maze
        m.update(pos=list(m["start"]), dir="up", at=-1, phase="edit")
        if clear:
            m["program"] = []
        self.emit()

    def _maze_heard(self, text: str):
        cmds, action = maze_commands(text)
        m = self.maze
        if m["phase"] == "win":
            self._maze_reset(clear=True)
        elif m["phase"] != "edit":
            self._maze_reset()
        m["program"] += cmds
        self.verdict = "answer" if cmds or action else "wrong"
        self.emit()
        if action == "undo" and m["program"]:
            m["program"].pop()
        elif action == "clear":
            self._maze_reset(clear=True)
        elif action == "run":
            self._maze_run()
            return
        if cmds:
            self._sound("тик")
        elif not action:
            self._speak([MAZE_HUH])
        self.emit()

    def _maze_run(self):
        """Ракета выполняет программу по шагу: астероид или край карты — ошибка, цель — победа."""
        step, m = self.step, self.maze
        if not m["program"]:
            self._speak([MAZE_EMPTY])
            return
        self._maze_reset()
        m["phase"] = "run"
        rows, cols = len(step.maze), len(step.maze[0])
        for i, d in enumerate(m["program"]):
            m["at"], m["dir"] = i, d
            r, c = m["pos"][0] + _DIRS[d][0], m["pos"][1] + _DIRS[d][1]
            if not (0 <= r < rows and 0 <= c < cols):
                m["phase"] = "edge"
                self.emit()
                self._sound("бум")
                self._speak([MAZE_EDGE])
                return
            m["pos"] = [r, c]
            cell = step.maze[r][c]
            m["phase"] = "crash" if cell == "A" else "run"
            self.emit()
            if cell == "A":
                self._sound("бум")
                self._speak([MAZE_CRASH])
                return
            if cell == "T":
                m["phase"] = "win"
                self.answered = True
                self.emit()
                self._sound("верно")
                self._speak(step.correct or [MAZE_WIN])
                return
            self._sound("тик")
            if self._wait(0.55):
                return
        m["phase"] = "short"
        self.emit()
        self._speak([MAZE_SHORT])

    def _choose(self, i: int):
        """Сказка: выбрали вариант — Спутник говорит его и переходит к шагу этой ветки."""
        say, title = self.step.options[i]
        self._speak([say])
        self._trail.append(self.index)
        self._enter(self.script.find(title))

    # --- звук ---

    def _interrupt(self):
        self.a._interrupted.set()
        if self.a.speaker:
            self.a.speaker.cut()
        self.a.ui.emit("hush")

    def audio(self, text: str, fresh: bool = False):
        voice = self.a.voice
        if not voice:
            return None
        return voice.synth(text, keep=True, fresh=fresh)

    def _speak(self, phrases: list[str]):
        if phrases:
            self._last = list(phrases)
        for text in phrases:
            if self.a._interrupted.is_set():
                return
            self.status = "speaking"
            self.emit()
            self._play(self.audio(text), text)

    def _play(self, audio, text: str):
        from .main import log

        log(config.NAME, text)
        if audio is None:
            self.a.ui.emit("say", text=text)
            return
        self.a._play(audio, text)

    def _sound(self, name: str):
        if self.a.speaker and not self.a._interrupted.is_set():
            with self.a._speak_lock:
                self.a.speaker.play(sound(name), 24000)

    # --- подготовка голоса ---

    def missing(self) -> list[str]:
        voice = self.a.voice
        if not voice:
            return []
        return [p for p in self.script.phrases() if not voice.cached(p)]

    def prepare(self):
        """Озвучить заранее все фразы урока, которых ещё нет в кеше голоса."""
        todo = self.missing()
        self.prep = {"done": 0, "total": len(todo), "busy": True, "missing": len(todo)}
        self.status = "preparing"
        self.emit()
        for i, text in enumerate(todo, 1):
            if self._closed:
                return
            try:
                self.a.voice.synth(text, keep=True)
            except Exception as e:
                from .main import log

                log("система", f"урок: не озвучилась фраза «{text}»: {e}")
            self.prep["done"] = i
            self.emit()
        self.prep = {"done": len(todo), "total": len(todo), "busy": False, "missing": len(self.missing())}
        self.status = "ready"
        self._log(f"голос урока готов: озвучено {len(todo)} фраз")

    # --- окно ---

    def _log(self, text: str):
        from .main import log

        log("урок", text)

    def emit(self):
        if self.prep["missing"] is None and self.a.voice:
            self.prep["missing"] = len(self.missing())
        self.a.ui.emit("lesson", **self.state())

    def state(self) -> dict:
        step = self.step
        return {
            "open": not self._closed, "running": self.running, "rehearsal": self.rehearsal,
            "script": self.script.to_ui(), "index": self.index, "sub": self.sub, "answered": self.answered,
            "hint_no": self.hint_no, "status": self.status, "heard": self.heard, "verdict": self.verdict,
            "elapsed": time.monotonic() - self.started_at if self.running else 0,
            "prep": self.prep, "voice": bool(self.a.voice),
            "launch": self.launch, "freeze": self.freeze, "maze": self.maze,
            "stage": {"skin": self.skin, "picture": self.picture, "caption": self.caption,
                      "cards": bool(step and step.kind == "skin"), "running": self.running,
                      "launch": self.launch, "freeze": self.freeze,
                      "maze": self.maze and {**self.maze, "map": step.maze, "target": step.target},
                      "choices": [{"text": t, "picture": self.script.picture_of(g)}
                                  for t, g in step.options] if step and step.kind == "choice" else []},
        }
