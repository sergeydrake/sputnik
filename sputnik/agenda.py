"""Календарь: встречи из Google-календаря (или любого другого) по секретной ссылке в формате iCal.

Ссылку владелец копирует в настройках Google-календаря («Секретный адрес в формате iCal») и вставляет
в настройки Спутника. Ссылок может быть несколько — через пробел; вместо ссылки годится и путь к .ics-файлу.
Календарь только читается. Повторяющиеся встречи, переносы отдельных встреч и часовые пояса раскрывает
recurring-ical-events.
"""

import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import icalendar
import recurring_ical_events

from . import config, web

CACHE_S = 300  # календарь меняется редко: не качаем его на каждый вопрос
_cache: dict[str, tuple[float, icalendar.Calendar]] = {}


def sources() -> list[str]:
    return config.CALENDAR_URL.split()


WRONG_LINK = ("в настройках ссылка на страницу календаря, а нужен «Секретный адрес в формате iCal» — "
              "он оканчивается на .ics. Google-календарь → «Настройки» → ваш календарь → «Интеграция календаря»")


def _load(source: str) -> icalendar.Calendar:
    hit = _cache.get(source)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    if "calendar.google.com" in source and "/ical/" not in source:  # «поделиться» (…/u/0?cid=…) или embed
        raise ValueError(WRONG_LINK)
    if re.match(r"(?:https?|webcal)://", source):
        resp = web.client.get(re.sub(r"^webcal://", "https://", source))
        resp.raise_for_status()
        data = resp.content
        if data.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):  # сайт отдал страницу, а не календарь
            raise ValueError(WRONG_LINK)
    else:
        data = Path(source).expanduser().read_bytes()
    cal = icalendar.Calendar.from_ical(data)
    _cache[source] = (time.time(), cal)
    return cal


def _local(value) -> datetime | date:
    """Время встречи в часовом поясе компьютера; дата (встреча на весь день) — как есть."""
    if isinstance(value, datetime):
        return value.astimezone()  # без пояса — уже местное время
    return value


def events(start: date, end: date) -> list[dict]:
    """Встречи с start по end (не включая end), по времени: {"start", "end", "all_day", "title", "place"}."""
    found = []
    for source in sources():
        for ev in recurring_ical_events.of(_load(source)).between(start, end):
            if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                continue
            begin = _local(ev.decoded("DTSTART"))
            finish = _local(ev.decoded("DTEND")) if ev.get("DTEND") else None
            all_day = not isinstance(begin, datetime)
            found.append({"start": begin, "end": finish, "all_day": all_day,
                          "title": str(ev.get("SUMMARY", "")).strip() or "без названия",
                          "place": str(ev.get("LOCATION", "")).strip()})
    found.sort(key=lambda e: (e["start"] if not e["all_day"] else
                              datetime.combine(e["start"], datetime.min.time()).astimezone()))
    return found


def describe(ev: dict) -> str:
    if ev["all_day"]:
        when = "весь день"
        if isinstance(ev["end"], date) and (ev["end"] - ev["start"]).days > 1:
            when += f", до {ev['end'] - timedelta(days=1):%d.%m}"
    else:
        start = f"{ev['start'].hour}:{ev['start']:%M}"
        when = f"с {start} до {ev['end'].hour}:{ev['end']:%M}" if isinstance(ev["end"], datetime) else f"в {start}"
    return f"{when} — {ev['title']}" + (f" ({ev['place']})" if ev["place"] else "")
