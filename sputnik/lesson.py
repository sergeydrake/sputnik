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
    "ёлка": "Ёлка", "снежинка": "Снежинка", "снеговик": "Снеговик", "мешок": "Мешок с подарками",
    "мандарин": "Мандарин", "хлопушка": "Хлопушка", "подарок": "Подарок", "изба": "Избушка",
}
SKINS = {"спутник": "sputnik", "sputnik": "sputnik", "золото": "classic", "золотое лицо": "classic", "classic": "classic",
         "маска": "mask", "синяя маска": "mask", "mask": "mask",
         "планета": "orb", "orb": "orb",
         "снежный шар": "snowglobe", "шар": "snowglobe", "snowglobe": "snowglobe", "снеговик": "snowman", "snowman": "snowman"}
SKIN_ORDER = ("sputnik", "classic", "mask", "orb", "snowglobe", "snowman")  # клавиши 1–6
KINDS = {"реплика": "say", "загадка": "quiz", "вопрос": "quiz", "зарядка": "game", "облик": "skin",
         "вопросы": "free", "запуск": "launch", "замри": "freeze", "маршрут": "maze", "выбор": "choice",
         "правда": "truth", "снежинка": "flake", "зов": "call", "елка": "tree", "ёлка": "tree", "вьюга": "blizzard",
         "песня": "song"}
SOUNDS = ("бип", "верно", "взлёт", "звон", "бубенцы", "хлопушка", "вьюга")
THEMES = {"зима": "winter", "космос": "space"}  # «фон: зима» в шапке — фон экрана урока
_STEP_KEYS = {"вид", "скажи", "картинка", "отгадка", "облик", "звук", "заметка", "ответы", "подсказка",
              "верно", "команда", "подпись", "отсчет", "раунды", "громкость", "карта", "цель", "вариант", "дальше", "музыка",
              "подвох", "поза", "награда", "строка", "мелодия"}
END = "конец"  # «дальше: конец» — после этого шага урок окончен

# Готовые реакции: озвучиваются заранее вместе со сценарием
CORRECT = ("Правильно!", "Верно! Молодцы!", "Точно!")
WRONG = ("Не совсем. Попробуйте ещё!", "Хм, нет. Кто ещё знает?", "Почти! Подумайте ещё.")
HINT_INTRO = "Подсказка."
PRAISE = ("Молодцы!", "Здорово!", "Вот это да!", "Отлично, ребята!")
THINK = ("Хм, сейчас подумаю.", "Интересный вопрос!", "Так-так, сейчас.")
SKIN_SAID = {"sputnik": "Теперь я снова спутник!", "classic": "Теперь я золотой!", "mask": "Теперь я синяя маска!", "orb": "Теперь я планета!",
             "snowglobe": "Теперь я снежный шар!", "snowman": "Теперь я снеговик!"}
# Шаг «облик», а ведущий нажал «→», ничего не выбрав: Спутник остаётся каким был
SKIN_STAY = {"sputnik": "Останусь спутником!", "classic": "Останусь золотым!", "mask": "Останусь синей маской!",
             "orb": "Останусь планетой!", "snowglobe": "Останусь снежным шаром!", "snowman": "Останусь снеговиком!"}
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
# Цифровая тишина (−120 дБ): так пишет только выключенный микрофон, в тихой комнате шум всё равно громче.
# Тогда игры с микрофоном проходятся сами, а ведущий видит в пульте «микрофон молчит»
MIC_SILENT_RMS = 1e-6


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


# Дуновение отличаем от крика по спектру: шум ветра в микрофоне ровный (спектральная плоскостность высокая),
# у голоса — гармоники (плоскостность низкая). Полоса 150–4000 Гц, где у голоса основная энергия.
BLOW_FLAT_LOW, BLOW_FLAT_HIGH = 0.12, 0.32


def spectral_flatness(chunk: np.ndarray, rate: int = 16000) -> float:
    spec = np.abs(np.fft.rfft(chunk * np.hanning(len(chunk)))) ** 2 + 1e-12
    freqs = np.fft.rfftfreq(len(chunk), 1 / rate)
    band = spec[(freqs >= 150) & (freqs <= 4000)]
    return float(np.exp(np.mean(np.log(band))) / np.mean(band)) if len(band) else 0.0


def blow_level(chunk: np.ndarray, rate: int = 16000) -> tuple[float, float]:
    """(дуновение, голос) по шкале 0–1: громкость, разделённая по тому, похож ли звук на шум ветра."""
    loud = shout_level(chunk)
    k = float(np.clip((spectral_flatness(chunk, rate) - BLOW_FLAT_LOW) / (BLOW_FLAT_HIGH - BLOW_FLAT_LOW), 0, 1))
    return loud * k, loud * (1 - k)


# «Замри»
FREEZE = "Замри!"
UNFREEZE = ("Отомри! Танцуем!", "Танцуем дальше!", "Отомри!")
FREEZE_END = "Молодцы! Здорово замирали!"  # у шага можно своё: «верно: …»
# «Маршрут»
MAZE_CRASH = "Бум! Ракета врезалась в астероид. В программе ошибка! Давайте исправим."
MAZE_EDGE = "Ой! Ракета вылетела за край карты. Давайте исправим программу."
MAZE_SHORT = "Программа закончилась, а мы ещё не долетели. Добавим команды!"
MAZE_WIN = "Ура! Долетели! Программа правильная!"
MAZE_EMPTY = "Программа пока пустая. Скажите, куда лететь!"
MAZE_HUH = "Не понял команду. Говорите: вверх, вниз, вправо или влево."
_MAZE_PHRASES = (MAZE_CRASH, MAZE_EDGE, MAZE_SHORT, MAZE_WIN, MAZE_EMPTY, MAZE_HUH)
# Загадка с подвохом: дети повторили неверное слово из рифмы
SNARE = ("Ха-ха! Попались! Подумайте ещё!", "Хитрая загадка! Попались! Ещё разок подумайте!")
# «Правда или небылица»
TRUTH = ("правда", "небылица")
TRUTH_RIGHT = {"правда": "Правильно! Это правда!", "небылица": "Правильно! Это небылица!"}
TRUTH_WRONG = {"правда": "А вот и нет! Это правда!", "небылица": "А вот и нет! Это небылица!"}
TRUTH_MIXED = "Кто-то кричит правда, а кто-то небылица! Слушайте."
_TRUE_WORDS = {"правда", "да", "верно", "правильно", "бывает", "так"}
_FALSE_WORDS = {"небылица", "небылицы", "неправда", "нет", "выдумка", "вранье", "неверно", "сказка", "небывает"}
# «Горячая снежинка»
FLAKE_STOP = ("Стоп! У кого снежинка?", "Стоп! Музыка кончилась! У кого снежинка?")
FLAKE_END = "Вот это снежинка! Всех согрела! Молодцы!"
# «Замри» с позами: «поза: снеговиком» → «Замри снеговиком!»
FREEZE_POSE = "Замри {}!"
# «Зовём Деда Мороза»: уровни громкости 1 — шёпот, 5 — голос, 10 — громко; диапазоны на шкале 0–1
CALL_LEVELS = (1, 5, 10)
CALL_RANGE = {1: (0.0, 0.45), 5: (0.4, 1.0), 10: (0.75, 1.0)}
CALL_SAY = {1: "Сначала позовём тихо-тихо, шёпотом: Дедушка Мороз!",
            5: "А теперь обычным голосом: Дедушка Мороз!",
            10: "А теперь громко-громко, все вместе: Дедушка Мороз!"}
CALL_OK = {1: "Тихо-тихо, как снежинки падают! Молодцы!", 5: "Хорошо! Дедушка уже прислушивается!",
           10: "Вот это голос! Даже ёлки закачались!"}
CALL_LOUD = "Ой, громковато! Шёпотом — это совсем тихо. Ещё раз!"
CALL_QUIET = "Тихо получилось! Дедушка не слышит. Ещё раз, погромче!"
CALL_END = "Слышите? Бубенцы звенят! Дедушка Мороз нас услышал!"
# «Рассмеши ёлку»: три попытки, гирлянда загорается от смеха; третья всегда удачна.
# Вступление («Давайте её рассмешим!») — в «скажи:» сценария, здесь только сами попытки
TREE_TRIES = ("Состройте ёлочке смешную рожицу и засмейтесь!",
              "А теперь пощекочите её! Только понарошку, издалека!",
              "А теперь все вместе громко: Хо-хо-хо!")
# Реакция после попытки — по тому, сколько смеха услышали
TREE_GOOD = ("Ёлочка улыбнулась! Ещё!", "Ой, сколько огоньков зажглось! Ещё!")
TREE_SOME = "Уже смешно! Ещё чуть-чуть!"
TREE_QUIET = "Ёлочка ничего не услышала. Погромче!"
TREE_OK = "Ура! Ёлочка засмеялась и зажгла огоньки!"
TREE_LISTEN_S = 3.0
# «Вьюга»: дети дуют в микрофон — ветер уносит тучу, под ней картинка
BLIZZARD_MORE = "Туча ещё не улетела! Дуйте сильнее, все вместе!"
BLIZZARD_SHOUT = "Кричать не надо! Надо дуть, как ветер! Вот так: ффф!"
BLIZZARD_OK = "Ура! Ветер унёс тучу!"
BLIZZARD_LISTEN_S = 8.0
BLIZZARD_FULL_S = 3.0  # столько секунд сильного дуновения хватает, чтобы унести тучу
# Слово из наград: «слово: ЧУДО» в шапке, «награда: Ч» у шага
WORD_DONE = "Получилось слово: {}!"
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
    snare: list[str] = field(default_factory=list)  # загадка: слова-подвохи из рифмы («крокодил»)
    poses: list[str] = field(default_factory=list)  # «замри»: «снеговиком», «пингвином»
    reward: str = ""  # буква слова-награды за этот шаг
    lines: list[str] = field(default_factory=list)  # «песня»: строки текста, по 4 в куплете
    melody: str = ""  # «песня»: встроенная мелодия («ёлочка»); пусто и нет «музыки» — тоже ёлочка
    line: int = 0


@dataclass
class Script:
    name: str
    title: str
    skin: str = "sputnik"
    section: str = ""  # «раздел: дополнительно» — в списке уроков отдельной группой
    word: str = ""  # «слово: ЧУДО» — буквы-награды собираются в это слово
    theme: str = ""  # «фон: зима» — фон экрана урока; пусто — как в настройках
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
                out += [FREEZE, *UNFREEZE] + ([] if s.correct else [FREEZE_END]) + [FREEZE_POSE.format(p) for p in s.poses]
            elif s.kind == "maze":
                out += list(_MAZE_PHRASES)
            elif s.kind == "truth":
                out += [*TRUTH_RIGHT.values(), *TRUTH_WRONG.values(), TRUTH_MIXED]
            elif s.kind == "flake":
                out += [*FLAKE_STOP, FLAKE_END]
            elif s.kind == "call":
                out += [*CALL_SAY.values(), *CALL_OK.values(), CALL_LOUD, CALL_QUIET] + ([] if s.correct else [CALL_END])
            elif s.kind == "tree":
                out += ([] if s.commands else list(TREE_TRIES)) + [*TREE_GOOD, TREE_SOME, TREE_QUIET] + ([] if s.correct else [TREE_OK])
            elif s.kind == "blizzard":
                out += [BLIZZARD_MORE, BLIZZARD_SHOUT] + ([] if s.correct else [BLIZZARD_OK])
            if s.snare:
                out += list(SNARE)
        out += [HINT_INTRO] if any(s.hints for s in self.steps) else []
        out += [*CORRECT, *WRONG, *PRAISE, *THINK, KID_DUNNO]
        if any(s.kind == "skin" for s in self.steps):
            out += [*SKIN_SAID.values(), *SKIN_STAY.values()]
        if self.word:
            out.append(WORD_DONE.format(self.word.capitalize()))
        return list(dict.fromkeys(out))

    def to_ui(self) -> dict:
        kinds = {v: k for k, v in KINDS.items() if k != "вопрос"}
        return {"name": self.name, "title": self.title, "skin": self.skin, "section": self.section, "word": self.word,
                "theme": self.theme, "steps": [
            {"title": s.title, "kind": s.kind, "kind_ru": kinds[s.kind], "say": s.say, "picture": s.picture,
             "answer_picture": s.answer_picture, "notes": s.notes, "answers": s.answers, "hints": s.hints,
             "correct": s.correct, "commands": s.commands, "skin": s.skin, "sound": s.sound, "count": s.count, "loudness": s.loudness,
             "rounds": s.rounds, "maze": s.maze, "target": s.target, "goto": s.goto, "snare": s.snare,
             "poses": s.poses, "reward": s.reward, "lines": s.lines, "melody": s.melody,
             "music": bool(s.music) and s.music.lower() not in MELODIES,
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
                    raise ScriptError(n, f"облик «{value}» не знаю — бывает спутник, золото, маска, планета, снежный шар, снеговик")
                script.skin = SKINS[value.lower()]
            elif key == "раздел":
                script.section = value
            elif key == "слово":
                word = value.upper().replace(" ", "")
                if not word.isalpha() or not 2 <= len(word) <= 12:
                    raise ScriptError(n, "слово-награда — от 2 до 12 букв, например «слово: ЧУДО»")
                script.word = word
            elif key == "фон":
                if value.lower() not in THEMES:
                    raise ScriptError(n, "фон бывает: зима, космос")
                script.theme = THEMES[value.lower()]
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
                raise ScriptError(n, f"облик «{value}» не знаю — бывает спутник, золото, маска, планета, снежный шар, снеговик")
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
        elif key == "подвох":
            step.snare += [a.strip() for a in value.split(",") if a.strip()]
        elif key == "поза":
            step.poses.append(value)
        elif key == "строка":
            step.lines.append(value)
        elif key == "мелодия":
            if value.lower() not in MELODIES:
                raise ScriptError(n, f"мелодии «{value}» нет — есть: {', '.join(MELODIES)}; или своя: «музыка: файл.mp3»")
            step.melody = value.lower()
        elif key == "награда":
            if len(value) != 1 or not value.isalpha():
                raise ScriptError(n, "награда — одна буква слова, например «награда: Ч»")
            step.reward = value.upper()

    if not script.steps:
        raise ScriptError(1, "в сценарии нет ни одного шага «## Название»")
    for s in script.steps:
        if s.kind == "quiz" and not s.answers:
            raise ScriptError(s.line, f"у загадки «{s.title}» нет строки «ответы: …»")
        if s.kind == "game" and not s.commands:
            raise ScriptError(s.line, f"у зарядки «{s.title}» нет ни одной строки «команда: …»")
        if s.kind == "flake" and not s.commands:
            raise ScriptError(s.line, f"у «Горячей снежинки» «{s.title}» нет заданий — строк «команда: …»")
        if s.kind == "song":
            if not s.lines:
                raise ScriptError(s.line, f"у песни «{s.title}» нет текста — строк «строка: …»")
            if not s.music and len(s.lines) % 4:
                raise ScriptError(s.line, f"у песни «{s.title}» под встроенную мелодию нужно по 4 строки в куплете")
        if s.kind == "truth":
            if len(s.answers) != 1 or s.answers[0].lower() not in TRUTH:
                raise ScriptError(s.line, f"у шага «{s.title}» нужна строка «ответы: правда» или «ответы: небылица»")
            s.answers = [s.answers[0].lower()]
        elif s.answers and s.kind != "quiz":
            s.kind = "quiz"  # «ответы» без «вид: загадка» — всё равно загадка
        if s.reward and (not script.word or s.reward not in script.word):
            raise ScriptError(s.line, f"награда «{s.reward}» — такой буквы нет в слове из строки «слово: …» в начале файла")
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
    if script.word:
        from collections import Counter

        need, given = Counter(script.word), Counter(s.reward for s in script.steps if s.reward)
        if given != need:
            raise ScriptError(1, f"букв-наград должно быть ровно столько, сколько в слове «{script.word}»: "
                                 f"не хватает {''.join((need - given).elements()) or '—'}, лишние {''.join((given - need).elements()) or '—'}")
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
        if step.music and step.music.lower() not in MELODIES:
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


def truth_answer(text: str) -> str:
    """«Правда!» → правда, «Небылица!», «нет», «не правда» → небылица; оба слова (кричат хором по-разному) → mixed;
    ничего похожего → ""."""
    words = _words(text)
    said_true = said_false = False
    for i, w in enumerate(words):
        # сначала «нет»-слова: «неправда» на письме почти «правда»
        if w in ("правда", "бывает") and i and words[i - 1] == "не" or w in _FALSE_WORDS or _same_word(w, "небылица"):
            said_false = True
        elif w in _TRUE_WORDS or _same_word(w, "правда"):
            said_true = True
    return "mixed" if said_true and said_false else "правда" if said_true else "небылица" if said_false else ""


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
    rng = np.random.default_rng(7)
    if name == "звон":  # гирлянда зажглась: россыпь высоких колокольчиков
        out = np.zeros(int(1.6 * rate))
        for i, f in enumerate([2093, 2637, 3136, 2637, 3520, 4186, 3136, 5274]):
            at = int(i * 0.09 * rate)
            note = 0.28 * tone(f, 0.9, 5)
            note[:int(0.5 * rate)] += 0.08 * tone(f * 2.76, 0.5, 9)  # неровный обертон — звон, а не писк
            out[at:at + len(note)] += note[: len(out) - at]
        return (out * 0.7).astype(np.float32)
    if name == "бубенцы":  # бубенцы на упряжке: встряхивания восьмыми, металлические неровные призвуки
        out = np.zeros(int(2.6 * rate))
        for i in range(11):
            at = int(i * 60 / 150 / 2 * rate + rng.uniform(0, 0.012) * rate)
            n = int(0.35 * rate)
            t = np.arange(n) / rate
            shake = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) for f in rng.uniform(2300, 6200, 7))
            hiss = np.diff(rng.standard_normal(n), prepend=0) * 0.4
            note = (shake / 7 + hiss) * np.exp(-t * 22) * (1.0 if i % 2 == 0 else 0.6)
            out[at:at + n] += note[: len(out) - at]
        fade = np.minimum(1, (len(out) - np.arange(len(out))) / (0.4 * rate))
        return (out * fade * 0.3).astype(np.float32)
    if name == "хлопушка":  # хлоп и треск конфетти
        n = int(1.3 * rate)
        t = np.arange(n) / rate
        pop = rng.standard_normal(n) * np.exp(-t * 60) + np.sin(2 * np.pi * 90 * t) * np.exp(-t * 25)
        crackle = np.zeros(n)
        for at in rng.uniform(0.08, 1.1, 40):
            i = int(at * rate)
            m = min(60, n - i)
            crackle[i:i + m] += rng.standard_normal(m) * np.exp(-at * 2.5) * 0.6
        return (np.tanh((pop + crackle) * 1.5) * 0.5).astype(np.float32)
    if name == "вьюга":  # ветер: шум с плавающей окраской, нарастает и стихает
        n = int(3.2 * rate)
        t = np.arange(n) / rate
        noise = rng.standard_normal(n)
        dark, bright = _lowpass(noise, 60) * 6, _lowpass(noise, 9) * 2
        mix = 0.5 + 0.5 * np.sin(2 * np.pi * 0.45 * t)  # завывание
        env = np.sin(np.pi * t / 3.2) ** 1.5
        return (np.tanh((dark * (1 - mix) + bright * mix) * env) * 0.4).astype(np.float32)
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
    loop = melody_loop(path, rate) if path.lower() in MELODIES else load_music(path, rate) if path else dance_music(rate)
    beat = int(60 / BPM * rate)
    n = int(seconds * rate)
    if path and path.lower() not in MELODIES:  # свой трек: не с самого начала и не с хвоста
        start = random.randrange(int(len(loop) * 0.1), max(int(len(loop) * 0.1) + 1, len(loop) - n))
    else:
        start = random.randrange(0, len(loop) // beat) * beat
    clip = np.tile(loop, n // len(loop) + 2)[start:start + n].copy()
    clip[-int(0.03 * rate):] *= np.linspace(1, 0, int(0.03 * rate))  # без щелчка
    clip[:int(0.01 * rate)] *= np.linspace(0, 1, int(0.01 * rate))
    return clip


# --- песни для хоровода ---

# «В лесу родилась ёлочка» (музыка Л. Бекмана, 1871–1939, общественное достояние) — по нотам
# commons.wikimedia.org «В лесу родилась ёлочка (in F).svg»: фа мажор, 2/4. Нота: (MIDI как записано, восьмых,
# строка куплета). Запись — октавой выше (8 над ключом), поэтому звучит на октаву выше записанного.
# Куплет: A — строки 1–2, B — строки 3–4, B ещё раз (последние две строки поют дважды).
_E_A = [(60, 1, 0), (69, 1, 0), (69, 1, 0), (67, 1, 0), (69, 1, 0), (65, 1, 0), (60, 1, 0), (60, 1, 0), (60, 1, 0),
        (69, 1, 1), (69, 1, 1), (67, 1, 1), (74, 1, 1), (72, 3, 1), (72, 1, 1)]
_E_B = [(62, 1, 2), (62, 1, 2), (70, 1, 2), (70, 1, 2), (69, 1, 2), (67, 1, 2), (65, 1, 2), (60, 1, 2),
        (69, 1, 3), (69, 1, 3), (67, 1, 3), (69, 1, 3)]
MELODIES = {
    "ёлочка": {
        "eighth": 0.3,  # четверть ≈ 100 в минуту — в хороводе успевают шагать
        "verse": _E_A + _E_B + [(65, 3, 3), (72, 1, 3)] + _E_B + [(65, 2, 3)],
        # бас по тактам (затакт без баса): F F F C | Bb F C F | Bb F C F
        "bass": [53, 53, 53, 48, 46, 53, 48, 53, 46, 53, 48, 53],
        "pickup": 1,
    },
}
_SONGS: dict = {}


def render_melody(name: str, verses: int = 1, rate: int = 24000) -> tuple[np.ndarray, list[tuple[float, int]]]:
    """Мелодия песни на numpy: колокольчик (челеста) + бас «раз-два» + лёгкие бубенцы на сильную долю.
    Возвращает звук и разметку строк: (секунда начала, номер строки с начала песни)."""
    key = (name, verses, rate)
    if key in _SONGS:
        return _SONGS[key]
    m = MELODIES[name]
    e = m["eighth"]
    notes: list[tuple[int | None, int, int]] = []
    for v in range(verses):
        notes += [(p, d, v * 4 + line) for p, d, line in m["verse"]]
        notes.append((None, 1 if v < verses - 1 else 2, v * 4 + 3))  # пауза; дальше — затакт следующего куплета
    total = sum(d for _, d, _ in notes) * e + 1.5
    out = np.zeros(int(total * rate))
    hz = lambda midi: 440 * 2 ** ((midi - 69) / 12)  # noqa: E731

    def put(at: float, sig: np.ndarray, gain: float):
        i = int(at * rate)
        out[i:i + len(sig)] += gain * sig[: len(out) - i]

    def bell(f: float, dur: float) -> np.ndarray:
        t = np.arange(int((dur + 0.6) * rate)) / rate
        env = np.minimum(1, t / 0.004) * np.exp(-t * 3.2)
        return env * (np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t) * np.exp(-t * 6)
                      + 0.12 * np.sin(2 * np.pi * f * 4.07 * t) * np.exp(-t * 12))

    def bass(f: float, dur: float) -> np.ndarray:
        t = np.arange(int(dur * rate)) / rate
        tri = 2 * np.abs(2 * ((f * t) % 1) - 1) - 1  # треугольник — мягкий, как у контрабаса пиццикато
        return tri * np.minimum(1, t / 0.01) * np.exp(-t * 4)

    rng = np.random.default_rng(11)
    jingle = sum(np.sin(2 * np.pi * f * np.arange(int(0.12 * rate)) / rate) for f in rng.uniform(3000, 6500, 6)) / 6
    jingle *= np.exp(-np.arange(len(jingle)) / rate * 40)
    timeline, t, line, bars = [], 0.0, -1, []
    pos = 0  # восьмых от начала куплета (для тактов)
    for p, d, ln in notes:
        if ln != line:
            timeline.append((round(t, 3), ln))
            line = ln
        if p is not None:
            put(t, bell(hz(p + 12), d * e), 0.32)
        t += d * e
    # бас и бубенцы по тактам: такт — 4 восьмых, первый такт куплета начинается после затакта
    verse_len = sum(d for _, d, _ in m["verse"]) + 1
    for v in range(verses):
        start = (v * verse_len + m["pickup"]) * e
        for b, root in enumerate(m["bass"]):
            at = start + b * 4 * e
            if at >= t:
                break
            put(at, bass(hz(root - 12), 2 * e), 0.30)
            put(at + 2 * e, bass(hz(root - 12 + 7), 2 * e), 0.22)
            put(at, jingle, 0.10)
            put(at + 2 * e, jingle, 0.06)
    out = np.tanh(out * 1.2) * 0.6
    _SONGS[key] = (out.astype(np.float32), timeline)
    return _SONGS[key]


def melody_loop(name: str, rate: int = 24000) -> np.ndarray:
    """Мелодия по кругу — фоновая музыка для «замри» и «горячей снежинки» («музыка: ёлочка»)."""
    audio, _ = render_melody(name, 2, rate)
    return audio[: int(len(audio) - 1.2 * rate)]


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
        self.flake: dict | None = None  # «горячая снежинка»: {"phase": pass|stop|task|done, "round", "rounds", "task"}
        self.call: dict | None = None  # «зовём Деда»: {"phase": say|listen|ok|retry|done, "target", "attempt", "peak"}
        self.tree: dict | None = None  # «рассмеши ёлку»: {"phase": say|listen|glow|done, "attempt", "tries", "lit"}
        self.blizzard: dict | None = None  # «вьюга»: {"phase": listen|more|done, "attempt", "progress"}
        self.song: dict | None = None  # «песня»: {"phase": play|done, "at" — строка, "manual" — строки листает ведущий}
        self.word_got = [False] * len(script.word)  # собранные буквы слова-награды
        self.word_new = -1  # буква, которая только что прилетела (для анимации)
        self._awarded: set[int] = set()
        self._tasks_left: list[str] = []
        self._poses_left: list[str] = []
        self._pose_last = ""
        self._skin_picked = False  # на шаге «облик» ведущий выбрал облик
        self._via = ""  # как пришёл ответ: «голосом» или «клавишей» — для журнала
        self._meter_mode = "loud"  # loud — громкость крика; blow — дуновение («вьюга»)
        self._blow: list[tuple[float, float]] = []
        self._chunk_s = 0.032
        self._trail: list[int] = []  # пройденные шаги — «назад» в сказке с развилками
        self._meter = threading.Event()  # запуск: микрофон меряет громкость
        self._levels: list[float] = []
        self._mic_alive = False
        self._mic_rms = 0.0  # самый громкий блок за замер (без шкалы) — выключенный микрофон даёт нули
        self.mic_silent = False  # последний замер — цифровая тишина: в пульте предупреждение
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
        self.flake = self.call = self.tree = self.blizzard = self.song = None
        self.word_got, self.word_new, self._awarded = [False] * len(self.script.word), -1, set()
        self._trail = []
        self.heard = self.verdict = ""
        self.mic_silent = False
        self.started_at = time.monotonic()
        self.status = "ready"
        self._log(f"урок «{self.script.title}» начался{' (репетиция)' if rehearsal else ''}")
        self.emit()

    def stop(self):
        was = self.running
        self.running = False
        self._ptt.clear()
        self._interrupt()
        self.status = "ready"
        if was:  # «Стоп», а потом закрытие окна урока — в журнале одна строка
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
        song = self.song
        if name == "next" and song and song["manual"] and song["phase"] == "play":
            # своя музыка: «→» листает строки на экране, музыку не обрывает
            song["at"] = min(song["at"] + 1, len(self.step.lines) - 1)
            self.emit()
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
                self._mic_rms = max(self._mic_rms, float(np.sqrt(np.mean(chunk ** 2))))
                self._chunk_s = mic.chunk / mic.rate
                level = meter.feed(chunk)
                if level is not None and self._meter_mode == "blow":
                    self._blow.append(blow_level(chunk, mic.rate))
                    if len(self._blow) % 3 == 0:  # на экране — сила ветра, в пульте — она же
                        self.a.ui.emit("lesson_level", level=round(sum(b for b, _ in self._blow[-3:]) / 3, 3), blow=True)
                elif level is not None:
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
        return bool(step and (step.kind in ("quiz", "truth") and not self.answered or step.kind == "free"
                              or step.kind == "choice" or step.kind == "maze" and self.maze["phase"] != "win"
                              or step.kind == "flake" and self.flake and self.flake["phase"] == "task"))

    @property
    def step(self) -> Step | None:
        return self.script.steps[self.index] if 0 <= self.index < len(self.script.steps) else None

    def _enter(self, index: int, speak: bool = True):
        self.index = max(-1, min(index, len(self.script.steps)))
        self.sub, self.hint_no, self.answered = 0, 0, False
        self.heard = self.verdict = ""
        self.launch = self.freeze = None
        self.flake = self.call = self.tree = self.blizzard = self.song = None
        step = self.step
        self.maze = self._maze_start(step) if step and step.kind == "maze" else None
        if step and step.kind == "flake":
            self._tasks_left = []
        if step and step.kind == "freeze":
            self._poses_left, self._pose_last = [], ""
        self._skin_picked = False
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
        elif step.kind == "flake":
            self._flake_round(1)
        elif step.kind == "call":
            self._call()
        elif step.kind == "tree":
            self._tree()
        elif step.kind == "blizzard":
            self._blizzard()
        elif step.kind == "song":
            self._song()

    def _do_next(self, _):
        step = self.step
        if step and step.kind == "game" and self.sub < len(step.commands):
            self._speak([step.commands[self.sub]])
            self.sub += 1
            return
        if step and step.kind == "choice":
            return  # сказка ждёт выбора: 1, 2, 3
        if step and step.kind == "skin" and not self._skin_picked:
            self._skin_picked = True  # облик не выбрали — Спутник остаётся каким был и говорит об этом
            if self.skin in SKIN_STAY:
                self._speak([SKIN_STAY[self.skin]])
            if self.a._interrupted.is_set():
                return
        if step and step.kind == "flake" and self.flake and self.flake["phase"] != "done":
            f = self.flake
            if f["phase"] in ("pass", "stop"):  # ведущий остановил музыку сам
                self._flake_stop()
            elif f["round"] < f["rounds"]:
                self._flake_round(f["round"] + 1)
            else:
                f["phase"] = "done"
                self.emit()
                self._speak([FLAKE_END])
                self._award(self.index)
            return
        if step:
            self._award(self.index)  # шаг пройден — буква слова (если у шага есть награда)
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
        elif step and step.kind in ("call", "tree", "blizzard", "song"):
            getattr(self, f"_{step.kind}")()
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
        self._skin_picked = True
        self.emit()
        if self.step and self.step.kind == "skin":
            self._speak([SKIN_SAID[skin]])

    def _do_yes(self, _):
        self._via = "клавишей"
        step = self.step
        if step and step.kind == "quiz":
            self._right()
        elif step and step.kind == "truth":
            self._truth(step.answers[0])
        elif step and step.kind == "maze":
            self._maze_run()

    def _do_no(self, _):
        self._via = "клавишей"
        step = self.step
        if step and step.kind == "quiz" and not self.answered:
            self._wrong()
        elif step and step.kind == "truth":
            self._truth(TRUTH[1 - TRUTH.index(step.answers[0])])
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
        self._via = "голосом"
        if step and step.kind == "quiz" and not self.answered:
            if is_correct(text, step.answers):
                self.verdict = "verno"
                self._right()
            elif step.snare and is_correct(text, step.snare):  # повторили слово-подвох из рифмы
                self.verdict = "wrong"
                self._log("ответ: попались на подвох (голосом)")
                self._speak([random.choice(SNARE)])
            else:
                self.verdict = "wrong"
                self._wrong()
        elif step and step.kind == "truth" and not self.answered:
            answer = truth_answer(text)
            if answer:
                self._truth(answer)
            else:
                self.verdict = "ignored"
                self._log("ответ: ни «правда», ни «небылица» (голосом)")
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
        self._log(f"ответ: верно ({self._via})")
        if step.answer_picture:
            self.picture = step.answer_picture
            self.caption = step.caption or PICTURES[step.answer_picture]
        self.emit()
        self._sound("верно")
        self._speak(step.correct or [random.choice(CORRECT)])
        self._award(self.index)

    def _truth(self, answer: str):
        """«Правда или небылица»: ответ детей (правда | небылица | mixed — кричат по-разному), потом пояснение."""
        step = self.step
        right = step.answers[0]
        self.answered = True
        said = "по-разному" if answer == "mixed" else f"«{answer}»"
        self._log(f"ответ: {said}, верно «{right}» ({self._via})")
        self.verdict = "verno" if answer == right else "answer" if answer == "mixed" else "wrong"
        self.emit()
        if answer == "mixed":
            self._speak([TRUTH_MIXED, step.correct[0] if step.correct else TRUTH_RIGHT[right]])
        elif answer == right:
            self._sound("верно")
            self._speak([step.correct[0] if step.correct else TRUTH_RIGHT[right]])
        else:
            self._speak([TRUTH_WRONG[right]])
        if not self.a._interrupted.is_set():
            self._speak(step.hints)  # пояснение: «подсказка: …»
        self._award(self.index)

    def _wrong(self):
        step = self.step
        self._log(f"ответ: неверно ({self._via})")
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
            self._meter_start("loud")
            interrupted = self._wait(LAUNCH_LISTEN_S)
            self._meter.clear()
            if interrupted:
                self.launch = None
                return
            peak = max(self._levels, default=0.0)
            self._log(f"запуск: крик {peak:.2f}, нужно {step.loudness / 10:.1f} (попытка {attempt})")
            if attempt == 1 and self._mic_heard() and peak < step.loudness / 10:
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
            self._award(self.index)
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
            self._speak([FREEZE_POSE.format(self._next_pose()) if self.step.poses else FREEZE])
            if self._wait(3.5):
                break
            if r < rounds:
                self._speak([random.choice(UNFREEZE)])
        else:
            self.freeze = {"phase": "done", "round": rounds, "rounds": rounds}
            self.emit()
            self.a.ui.emit("emotion", emotion="радость")
            self._speak(self.step.correct or [FREEZE_END])
            return
        self.freeze = None

    def _next_pose(self) -> str:
        """Позы по очереди в случайном порядке, без повторов, пока не кончатся; новый круг не начинается с прошлой."""
        if not self._poses_left:
            last = self._pose_last
            self._poses_left = random.sample(self.step.poses, len(self.step.poses))
            if len(self._poses_left) > 1 and self._poses_left[-1] == last:
                self._poses_left.insert(0, self._poses_left.pop())
        self._pose_last = self._poses_left.pop()
        return self._pose_last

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
                self._award(self.index)
                return
            self._sound("тик")
            if self._wait(0.55):
                return
        m["phase"] = "short"
        self.emit()
        self._speak([MAZE_SHORT])

    def _music(self, seconds: float) -> bool:
        """Музыка шага (своя или встроенная); True — если перебили."""
        if self.a.speaker:
            with self.a._speak_lock:
                if not self.a._interrupted.is_set():
                    self.a.speaker.play(music_clip(seconds, path=self.step.music), 24000)
            return self.a._interrupted.is_set()
        return self._wait(seconds)

    def _meter_start(self, mode: str):
        """Начать замер: loud — громкость крика, blow — дуновение."""
        self._levels, self._blow, self._mic_alive, self._mic_rms, self._meter_mode = [], [], False, 0.0, mode
        self._meter.set()

    def _mic_heard(self) -> bool:
        """Микрофон пишет и в нём есть звук. Нет микрофона или он выключен — False: игра пройдёт сама.
        Выключенный (цифровая тишина) — ведущему предупреждение в пульте и строка в журнале."""
        silent = self._mic_alive and self._mic_rms < MIC_SILENT_RMS
        if silent != self.mic_silent:
            self.mic_silent = silent
            if silent:
                self._log("микрофон молчит — похоже, выключен; игры с микрофоном пройдут сами")
            self.emit()
        return self._mic_alive and not silent

    def _measure(self, seconds: float) -> list[float] | None:
        """Громкость в микрофоне за столько секунд (шкала 0–1); None — если перебили."""
        self._meter_start("loud")
        interrupted = self._wait(seconds)
        self._meter.clear()
        return None if interrupted else self._levels

    def _flake_round(self, r: int):
        """«Горячая снежинка»: музыка — дети передают снежинку; обрывается — у кого снежинка, тому задание."""
        step = self.step
        rounds = min(step.rounds, len(step.commands))
        self.flake = {"phase": "pass", "round": r, "rounds": rounds, "task": ""}
        self.status = "speaking"
        self.emit()
        self.a.ui.emit("emotion", emotion="радость")
        if self._music(random.uniform(6, 12)):
            return
        self._flake_stop()

    def _flake_stop(self):
        if not self._tasks_left:
            self._tasks_left = random.sample(self.step.commands, len(self.step.commands))
        task = self._tasks_left.pop()
        self.flake.update(phase="stop", task=task)
        self.emit()
        self.a.ui.emit("emotion", emotion="удивление")
        self._speak([random.choice(FLAKE_STOP), task])
        self.flake["phase"] = "task"  # ждём «→»: задание выполнили — следующий раунд

    def _call(self):
        """«Зовём Деда Мороза»: шёпотом, голосом, громко — надо попасть в громкость. Вторая попытка засчитывается."""
        step = self.step
        for target in CALL_LEVELS:
            for attempt in (1, 2):
                self.call = {"phase": "say", "target": target, "attempt": attempt, "peak": None}
                self.emit()
                if attempt == 1:
                    self._speak([CALL_SAY[target]])
                if self.a._interrupted.is_set():
                    return
                self.call["phase"] = "listen"
                self.status = "listening"
                self.emit()
                levels = self._measure(3.0)
                if levels is None:
                    return
                peak = max(levels, default=0.0)
                lo, hi = CALL_RANGE[target]
                ok = attempt == 2 or not self._mic_heard() or lo <= peak <= hi
                self._log(f"зов: громкость {peak:.2f}, нужно {lo:.2f}–{hi:.2f} (уровень {target}, попытка {attempt})")
                self.call.update(phase="ok" if ok else "retry", peak=peak)
                self.emit()
                if ok:
                    self._speak([CALL_OK[target]])
                    break
                self._speak([CALL_LOUD if peak > hi else CALL_QUIET])
            if self.a._interrupted.is_set():
                return
        self.call = {"phase": "done", "target": 10, "attempt": 1, "peak": None}
        self.emit()
        self._sound("бубенцы")
        self._speak(step.correct or [CALL_END])
        self._award(self.index)

    def _tree(self):
        """«Рассмеши ёлку»: каждая попытка зажигает свою часть гирлянды — сколько получится по громкости смеха;
        последняя зажигает всю."""
        step = self.step
        tries = step.commands or list(TREE_TRIES)
        need = 0.6 * step.loudness / 8
        lit = 0.0
        for i, cmd in enumerate(tries):
            last = i == len(tries) - 1
            self.tree = {"phase": "say", "attempt": i + 1, "tries": len(tries), "lit": lit}
            self.emit()
            self._speak([cmd])
            if self.a._interrupted.is_set():
                return
            self.tree["phase"] = "listen"
            self.status = "listening"
            self.emit()
            levels = self._measure(TREE_LISTEN_S)
            if levels is None:
                return
            peak = max(levels, default=0.0)
            cap = (i + 1) / len(tries)
            heard = self._mic_heard()
            share = min(1.0, peak / need) if heard else 1.0  # без микрофона каждая попытка «удачна»
            lit = 1.0 if last else max(lit, cap * share)
            self._log(f"ёлка: смех {peak:.2f}, гирлянда {lit:.0%} (попытка {i + 1})")
            self.tree.update(phase="done" if last else "glow", lit=lit)
            self.emit()
            if not last:
                self._speak([random.choice(TREE_GOOD) if share >= 0.7 else TREE_SOME if share >= 0.25 else TREE_QUIET])
        self._sound("звон")
        self._speak(step.correct or [TREE_OK])
        self._award(self.index)

    def _blizzard(self):
        """«Вьюга»: дети дуют в микрофон — ветер набирает силу и уносит тучу, под ней картинка. Крик не считается.
        Во второй попытке туча уходит и сама понемногу, чтобы игра точно закончилась."""
        step = self.step
        progress = 0.0
        for attempt in (1, 2):
            self.blizzard = {"phase": "listen", "attempt": attempt, "progress": progress}
            self.status = "listening"
            self.emit()
            self._meter_start("blow")
            seen, blown, shouted, started = 0, 0.0, 0.0, time.monotonic()
            while time.monotonic() - started < BLIZZARD_LISTEN_S and progress < 1:
                if self._wait(0.15):
                    self._meter.clear()
                    return
                fresh, seen = self._blow[seen:], len(self._blow)
                blown += sum(b for b, _ in fresh) * self._chunk_s
                shouted += sum(v for _, v in fresh) * self._chunk_s
                progress += sum(b for b, _ in fresh) * self._chunk_s / (BLIZZARD_FULL_S * 0.6)
                if attempt == 2 or time.monotonic() - started > 1 and not self._mic_heard():
                    progress += 0.15 * 0.15  # туча уходит и сама
                progress = min(1.0, progress)
                self.blizzard["progress"] = round(progress, 3)
                self.emit()
            self._meter.clear()
            self._log(f"вьюга: дуновение {blown:.1f}, крик {shouted:.1f}, туча унесена на {progress:.0%} (попытка {attempt})")
            if progress >= 1:
                break
            self.blizzard["phase"] = "more"
            self.emit()
            self._speak([BLIZZARD_SHOUT if shouted > blown * 1.5 and shouted > 0.3 else BLIZZARD_MORE])
            if self.a._interrupted.is_set():
                return
        self.blizzard = {"phase": "done", "attempt": 2, "progress": 1.0}
        self.emit()
        self._sound("верно")
        self._speak(step.correct or [BLIZZARD_OK])
        self._award(self.index)

    def _song(self):
        """Хоровод: мелодия играет, на экране строки песни — текущая крупно. Встроенная мелодия сама переключает
        строки по тактам; со своей музыкой строки листает ведущий клавишей «→»."""
        step = self.step
        manual = bool(step.music) and step.music.lower() not in MELODIES
        if manual:
            audio, timeline = load_music(step.music), []
        else:
            audio, timeline = render_melody(step.music.lower() if step.music else step.melody or "ёлочка", len(step.lines) // 4)
        self.song = {"phase": "play", "at": 0 if manual else -1, "manual": manual}
        self.status = "speaking"
        self.emit()
        self.a.ui.emit("emotion", emotion="радость")

        def follow():  # строка загорается чуть раньше, чем её начинают петь
            started = time.monotonic()
            for at, line in timeline:
                if self.a._interrupted.wait(max(0.0, at - 0.25 - (time.monotonic() - started))):
                    return
                self.song["at"] = line
                self.emit()

        threading.Thread(target=follow, daemon=True).start()
        if self.a.speaker:
            with self.a._speak_lock:
                if not self.a._interrupted.is_set():
                    self.a.speaker.play(audio, 24000)
        elif self._wait(len(audio) / 24000):
            return
        if self.a._interrupted.is_set():
            return
        self.song["phase"] = "done"
        self.emit()
        self._award(self.index)

    def _award(self, index: int):
        """Буква слова-награды за пройденный шаг: прилетает снежинкой; всё слово собрано — Спутник его называет."""
        step = self.script.steps[index] if 0 <= index < len(self.script.steps) else None
        if not step or not step.reward or index in self._awarded:
            return
        self._awarded.add(index)
        slot = next((i for i, (ch, got) in enumerate(zip(self.script.word, self.word_got)) if ch == step.reward and not got), -1)
        if slot < 0:
            return
        self.word_got[slot], self.word_new = True, slot
        self.emit()
        self._sound("звон")
        if all(self.word_got):
            self._speak([WORD_DONE.format(self.script.word.capitalize())])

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
            "mic_silent": self.mic_silent,
            "elapsed": time.monotonic() - self.started_at if self.running else 0,
            "prep": self.prep, "voice": bool(self.a.voice),
            "launch": self.launch, "freeze": self.freeze, "maze": self.maze,
            "flake": self.flake, "call": self.call, "tree": self.tree, "blizzard": self.blizzard, "song": self.song,
            "word": {"word": self.script.word, "got": self.word_got, "new": self.word_new},
            "stage": {"skin": self.skin, "picture": self.picture, "caption": self.caption,
                      "cards": bool(step and step.kind == "skin"), "running": self.running,
                      "launch": self.launch, "freeze": self.freeze, "theme": self.script.theme,
                      "flake": self.flake, "call": self.call, "tree": self.tree,
                      "song": self.song and {**self.song, "lines": step.lines},
                      "blizzard": self.blizzard and {**self.blizzard, "picture": step.picture},
                      "truth": step.answers[0] if step and step.kind == "truth" and self.answered else "",
                      "word": {"word": self.script.word, "got": self.word_got, "new": self.word_new},
                      "maze": self.maze and {**self.maze, "map": step.maze, "target": step.target},
                      "choices": [{"text": t, "picture": self.script.picture_of(g)}
                                  for t, g in step.options] if step and step.kind == "choice" else []},
        }
