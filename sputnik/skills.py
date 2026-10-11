"""Встроенные навыки: точные ответы без LLM (быстро и без галлюцинаций)."""

import re
from collections.abc import Callable
from datetime import datetime

from num2words import num2words

from . import config

from .llm import _MONTHS, _WEEKDAYS, _ordinal, _plural


def _time(_: re.Match) -> str:
    now = datetime.now()
    h, m = now.hour, now.minute
    part = "ночи" if h < 5 else "утра" if h < 12 else "дня" if h < 17 else "вечера"
    h12 = h % 12 or 12
    text = f"{num2words(h12, lang='ru')} {_plural(h12, 'час', 'часа', 'часов')}"
    if m:
        minutes = re.sub(r"\bодин\b", "одна", re.sub(r"\bдва\b", "две", num2words(m, lang="ru")))
        text += f" {minutes} {_plural(m, 'минута', 'минуты', 'минут')}"
    return f"Сейчас {text} {part}{config.phrase('addr')}."


def _date(_: re.Match) -> str:
    now = datetime.now()
    return f"Сегодня {_WEEKDAYS[now.weekday()]}, {_ordinal(now.day, 'neut')} {_MONTHS[now.month - 1]}{config.phrase('addr')}."


# Вопрос целиком, а не слова в нём: «сколько времени варить яйца» и «сколько времени в Токио» — к LLM.
_POLITE = r"(?:(?:а|ну|слушай|скажи|подскажи|напомни|пожалуйста|сэр|мне|ка|так|спасибо|хорошо|ладно|отлично|окей|ок)\s+)*"
_TAIL = r"(?:\s+(?:сейчас|сегодня|пожалуйста|сэр|подскажи|скажи))*"
SKILLS: list[tuple[re.Pattern, Callable[[re.Match], str]]] = [
    (re.compile(_POLITE + r"(?:который (?:сейчас )?час|сколько (?:сейчас )?(?:времени|время)|"
                r"какое (?:сейчас )?время|время сколько|время)" + _TAIL), _time),
    (re.compile(_POLITE + r"(?:какое (?:сегодня )?число|какой (?:сегодня )?день(?: недели)?|"
                r"какая (?:сегодня )?дата|какое число сегодня|какой день сегодня|дата|число)" + _TAIL), _date),
]


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s-]+", " ", text.lower().replace("ё", "е")).replace("-", " ").split())


def handle(text: str) -> str | None:
    """Ответ встроенного навыка или None, если запрос надо отдать LLM. «Который час и какое число?» —
    обе части; если хоть одна часть не про время или дату — вся фраза идёт к LLM."""
    answers = []
    for part in re.split(r"\s*(?:,|\bи\b|\bа также\b)\s*", _norm(text)):
        if not part:
            continue
        found = next((fn for pattern, fn in SKILLS if pattern.fullmatch(part)), None)
        if found is None:
            return None
        if found not in answers:
            answers.append(found)
    return " ".join(fn(None) for fn in answers) if answers else None
