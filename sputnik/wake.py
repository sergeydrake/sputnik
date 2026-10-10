"""Поиск обращения по имени в распознанном тексте — в любом месте фразы и с неточностями STT."""

import re
from difflib import SequenceMatcher

from . import config

_WORD = re.compile(r"[а-яёa-z]+", re.I)
_SENTENCE_END = re.compile(r"[.!?…]+\s*")


def is_wake_word(word: str) -> bool:
    w, name = word.lower(), config.WAKE_WORD
    if w.startswith(name):  # «спутник», «спутника», «спутнику»
        return True
    # STT иногда ошибается в одной-двух буквах («спудник», «спутнек»): сравниваем нечётко, но только
    # слова на ту же букву и близкой длины, иначе ловятся случайные похожие слова.
    if w[:1] != name[0] or abs(len(w) - len(name)) > 2:
        return False
    return SequenceMatcher(None, w, name).ratio() >= config.WAKE_SIMILARITY


def find_request(text: str) -> tuple[bool, str]:
    """(было ли обращение, сам запрос).

    «бла-бла. Спутник, где погода?» → (True, «где погода?»)
    «Как дела, Спутник?»             → (True, «Как дела?»)
    «Спутник»                         → (True, «»)
    """
    matches = [m for m in _WORD.finditer(text) if is_wake_word(m.group())]
    if not matches:
        return False, text
    wake = matches[-1]
    after = text[wake.end():].strip(" ,.!?…—-")
    if after:
        return True, after
    # Обращение в конце фразы — запросом считаем последнее предложение перед ним.
    before = [s for s in _SENTENCE_END.split(text[: wake.start()]) if s.strip(" ,—-")]
    if not before:
        return True, ""
    tail = text[wake.end():].strip()
    return True, before[-1].strip(" ,—-") + (tail if tail[:1] in "?!" else "")


# Слова, на которых фраза не кончается: союзы, предлоги, «мне/мой», вопросительные слова, «ээ».
_UNFINISHED = set("""
и а но или да либо что чтобы чем если когда пока потому поэтому так также тоже как будто словно хотя
причём притом зато который которая которое которые которого которой
в во на с со о об обо по для до от за из к ко у без через под над перед между при про около после вокруг среди
мне меня мой моя моё мое мои моего моей своё свое свой своя свои его её ее их этот эта это эти этого этой
какой какая какое какие какого сколько где куда откуда зачем почему кто чей
очень самый самая самое более менее ещё еще уже вот ну это типа значит например
э ээ эээ эм эмм мм ммм хм
""".split())


def looks_unfinished(text: str) -> bool:
    """Фраза оборвана на полуслове: «Спутник, напомни мне», «какая погода в», «и ещё…», «ээ».

    Только имя тоже считаем незаконченным: после «Спутник…» обычно следует просьба.
    """
    words = _WORD.findall(text.lower())
    if not words:
        return False
    if text.rstrip().endswith(("…", "...", ",", "-", "—")):
        return True
    if all(is_wake_word(w) for w in words):
        return True
    return words[-1] in _UNFINISHED
