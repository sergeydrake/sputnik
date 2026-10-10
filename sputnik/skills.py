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


SKILLS: list[tuple[re.Pattern, Callable[[re.Match], str]]] = [
    (re.compile(r"(который|сколько) (сейчас )?(час|времени)|какое (сейчас )?время|время сколько", re.I), _time),
    (re.compile(r"какое (сегодня )?число|какой (сегодня )?день( недели)?|какая (сегодня )?дата|(сегодня|какое) .*число", re.I), _date),
]


def handle(text: str) -> str | None:
    """Ответ встроенного навыка или None, если запрос надо отдать LLM."""
    answers = [fn(m) for pattern, fn in SKILLS if (m := pattern.search(text))]
    return " ".join(answers) if answers else None

