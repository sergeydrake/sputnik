"""Долговременная память: реплики, факты о пользователе и журнал разговоров в SQLite.

Реплики пишутся сразу. Когда разговор заканчивается (или перестаёт помещаться в контекст),
LLM «закрепляет» его одним вызовом: пишет сводку и решает, какие факты добавить, исправить или удалить.
"""

import json
import re
import sqlite3
import threading
import time
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, dialog TEXT NOT NULL, ts REAL NOT NULL,
    role TEXT NOT NULL, text TEXT NOT NULL, consolidated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY, text TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY, dialog TEXT NOT NULL UNIQUE, started REAL NOT NULL, ended REAL NOT NULL,
    summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY, created REAL NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, due REAL NOT NULL,
    created REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0);
"""

_CONSOLIDATE_PROMPT = """Ты ведёшь долговременную память голосового ассистента «{name}».
Ниже — то, что уже известно о пользователе, сводка начала разговора (если есть) и новые реплики.

Известные факты (номер: факт):
{facts}

Сводка начала разговора: {summary}

Новые реплики:
{dialog}

Задачи:
1. Факты — только устойчивые сведения о пользователе и его жизни, которые он сам сказал о себе и которые
   останутся верными и через месяц: имя, семья, работа, увлечения, предпочтения, планы, важные даты, просьбы
   на будущее. Не записывай сам разговор, общие знания, то, что пользователь спрашивает, делает или собирается
   сделать прямо сейчас («узнал погоду», «пошёл работать»), и просьбы к инструментам: заметка или напоминание —
   ещё не факт о пользователе.
   Источник фактов — только реплики «Пользователь». Реплики {name} — не источник: он может ошибаться.
   Если пользователь его поправил, верь пользователю. Если о чём-то (например, об имени) пользователь
   не говорил — ничего об этом не пиши и не угадывай.
   Один факт — одно сведение. Пиши коротко, от третьего лица, например: пользователь сказал «я живу в Казани» —
   факт «Пользователь живёт в Казани».
   Для каждого факта в add и update укажи quote — слова пользователя из реплик, дословно, откуда этот факт.
   - add — новые факты;
   - update — уточнение или исправление известного факта (номер, новый текст и quote);
   - delete — номера фактов, которые устарели, оказались неверными или которые пользователь попросил забыть.
   Если пользователь прямо просит запомнить — обязательно запиши. Ничего не выдумывай.
2. conversation_summary — о чём был весь разговор (с учётом сводки начала), одно-три предложения
   от третьего лица: «Пользователь рассказал о…, спросил…, ассистент посоветовал…». Пустая строка — только
   если в разговоре не было ничего, кроме приветствия, вопроса о времени или дате и проверки связи."""

_SCHEMA_JSON = {
    "type": "object",
    "properties": {
        "add": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "quote": {"type": "string"}},
            "required": ["text", "quote"]}},
        "update": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "text": {"type": "string"}, "quote": {"type": "string"}},
            "required": ["id", "text", "quote"]}},
        "delete": {"type": "array", "items": {"type": "integer"}},
        "conversation_summary": {"type": "string"},
    },
    "required": ["add", "update", "delete", "conversation_summary"],
}


_SAME = 0.9  # насколько похожими должны быть два факта, чтобы считать их одним («Пользователь/Пользователя зовут …»)


def _key(fact: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", fact.lower().replace("ё", "е")).split())


def _duplicate(text: str, known: list[str]) -> bool:
    """Такой факт уже известен: почти тот же текст или его часть («интересуется …» при «Пользователь интересуется …»)."""
    key = _key(text)
    return any(key in _key(t) or SequenceMatcher(None, key, _key(t)).ratio() >= _SAME for t in known)


def _clean(fact: str) -> str:
    fact = fact.strip().rstrip(".")
    fact = re.sub(r"^пользователь зовут\b", "Пользователя зовут", fact, flags=re.I)  # частая ошибка T-lite
    return fact[:1].upper() + fact[1:]


def _grounded(text: str, quote: str, said: str) -> bool:
    """Факт взят из слов пользователя: цитата есть в его репликах (said — они же через _key),
    а имена собственные и числа из факта есть в цитате. Имена сравниваем по основе: «Сергей» — «Сергея»."""
    quote = _key(re.sub(r"^\s*пользователь\s*:", "", quote, flags=re.I))  # модель цитирует вместе с «Пользователь:»
    if not quote or f" {quote} " not in f" {said} ":
        return False
    names = [_key(w) for w in re.findall(r"\w+", text)[1:] if w[0].isupper() or w.isdigit()]
    return all(any(w.startswith(n[:max(3, len(n) - 2)]) for w in quote.split()) for n in names)


# Удалять факт при закреплении можно, только если пользователь сам что-то отменял или поправлял:
# иначе одна ошибка модели стирает то, что о нём известно.
_FORGET = re.compile(r"забуд|забыть|забыл|удали|сотри|вычеркн|не запоминай|не помни|неправ|неверн|ошиб|больше не|"
                     r"уже не|не так|теперь|переех|поменял|сменил|развел|бросил|уволил|не живу|не работаю", re.I)


def _short(role: str, text: str) -> str:
    """Реплика для запроса на закрепление. Длинные результаты инструментов (страницы, новости, буфер) не дают
    фактов о пользователе, но могут переполнить контекст — тогда Ollama молча отрежет начало, то есть задание."""
    limit = {"tool": 200, "assistant": 600}.get(role, 1500)
    return text if len(text) <= limit else text[:limit] + "…"


def _when(ts: float) -> str:
    """Когда был разговор, словами: «сегодня утром», «вчера вечером», «пять дней назад»."""
    dt = datetime.fromtimestamp(ts)
    days = (date.today() - dt.date()).days
    part = ("ночью", "утром", "днём", "вечером")[dt.hour // 6]
    if days == 0:
        return f"сегодня {part}"
    if days == 1:
        return f"вчера {part}"
    if days == 2:
        return f"позавчера {part}"
    from num2words import num2words

    from .llm import _plural

    return f"{num2words(days, lang='ru')} {_plural(days, 'день', 'дня', 'дней')} назад"


class Memory:
    def __init__(self, path: Path | None = None):
        path = path or Path(config.MEMORY_DB)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Пишут сюда и основной поток, и фоновое закрепление — соединение общее, под замком.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(_SCHEMA)
        config.private(path)
        self._lock = threading.Lock()

    # --- запись и чтение ---

    def add_message(self, dialog: str, role: str, text: str) -> int:
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO messages (dialog, ts, role, text) VALUES (?, ?, ?, ?)",
                                   (dialog, time.time(), role, text))
            return cur.lastrowid

    def facts(self) -> list[tuple[int, str]]:
        with self._lock:
            return self._db.execute("SELECT id, text FROM facts ORDER BY id").fetchall()

    def episodes(self, limit: int) -> list[tuple[float, str]]:
        with self._lock:
            rows = self._db.execute("SELECT ended, summary FROM episodes ORDER BY ended DESC LIMIT ?",
                                    (limit,)).fetchall()
        return rows[::-1]

    def pending_dialogs(self) -> list[str]:
        """Разговоры с незакреплёнными репликами — например, если программа упала."""
        with self._lock:
            return [r[0] for r in self._db.execute(
                "SELECT DISTINCT dialog FROM messages WHERE consolidated = 0 ORDER BY id")]

    def prompt_block(self, running_summary: str = "") -> str:
        """Кусок системного промпта: что известно о пользователе и о прошлых разговорах."""
        parts = []
        if facts := self.facts():
            parts.append("Что ты знаешь о пользователе (номер — для remember_fact и forget_fact, вслух его "
                         "не называй):\n" + "\n".join(f"- №{i}: {t}" for i, t in facts))
        if episodes := self.episodes(config.MEMORY_EPISODES):
            parts.append("Недавние разговоры:\n" + "\n".join(f"- {_when(ts)}: {s}" for ts, s in episodes))
        if running_summary:
            parts.append(f"Ранее в этом разговоре: {running_summary}")
        return "\n\n".join(parts)

    # --- факты о пользователе ---

    def add_fact(self, text: str) -> int | None:
        """Новый факт; None — если такой уже известен."""
        text = _clean(text)
        if not text or _duplicate(text, [t for _, t in self.facts()]):
            return None
        now = time.time()
        with self._lock, self._db:
            return self._db.execute("INSERT INTO facts (text, created, updated) VALUES (?, ?, ?)",
                                    (text, now, now)).lastrowid

    def update_fact(self, fact_id: int, text: str) -> bool:
        text = _clean(text)
        with self._lock, self._db:
            return bool(text) and self._db.execute("UPDATE facts SET text = ?, updated = ? WHERE id = ?",
                                                   (text, time.time(), fact_id)).rowcount > 0

    def delete_fact(self, fact_id: int) -> bool:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount > 0

    # --- заметки ---

    def add_note(self, text: str) -> int:
        with self._lock, self._db:
            note_id = self._db.execute("INSERT INTO notes (created, text) VALUES (?, ?)",
                                       (time.time(), text)).lastrowid
        self._export_notes()
        return note_id

    def notes(self) -> list[tuple[int, float, str]]:
        with self._lock:
            return self._db.execute("SELECT id, created, text FROM notes ORDER BY id").fetchall()

    def delete_note(self, note_id: int) -> bool:
        with self._lock, self._db:
            deleted = self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0
        self._export_notes()
        return deleted

    def _export_notes(self):
        """Копия заметок обычным файлом (config.NOTES_FILE) — чтобы их можно было открыть и прочитать."""
        notes_file = Path(config.NOTES_FILE)
        notes_file.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"- {datetime.fromtimestamp(ts):%d.%m.%Y %H:%M} — {text}" for _, ts, text in self.notes()]
        notes_file.write_text("# Заметки\n\n" + "\n".join(lines) + "\n", encoding="utf-8")

    # --- таймеры и напоминания ---

    def add_reminder(self, kind: str, text: str, due: float) -> int:
        with self._lock, self._db:
            return self._db.execute("INSERT INTO reminders (kind, text, due, created) VALUES (?, ?, ?, ?)",
                                    (kind, text, due, time.time())).lastrowid

    def reminders(self, due_before: float | None = None) -> list[tuple[int, str, str, float]]:
        """Несработавшие таймеры и напоминания: (id, kind, text, due), ближайшие первыми."""
        query = "SELECT id, kind, text, due FROM reminders WHERE done = 0"
        args: tuple = ()
        if due_before is not None:
            query, args = query + " AND due <= ?", (due_before,)
        with self._lock:
            return self._db.execute(query + " ORDER BY due", args).fetchall()

    def finish_reminder(self, reminder_id: int) -> bool:
        """Отметить сработавшим или отменённым."""
        with self._lock, self._db:
            return self._db.execute("UPDATE reminders SET done = 1 WHERE id = ? AND done = 0",
                                    (reminder_id,)).rowcount > 0

    # --- закрепление ---

    def consolidate(self, client, dialog: str, upto_id: int | None = None, summary: str = "",
                    final: bool = True) -> str:
        """Закрепить незакреплённые реплики разговора (до upto_id включительно).

        Возвращает сводку разговора. Если final — сводка попадает в журнал разговоров.
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, role, text FROM messages WHERE dialog = ? AND consolidated = 0"
                + (" AND id <= ?" if upto_id else "") + " ORDER BY id",
                (dialog, upto_id) if upto_id else (dialog,)).fetchall()
            started = self._db.execute("SELECT MIN(ts) FROM messages WHERE dialog = ?", (dialog,)).fetchone()[0]
        if not rows:
            return summary

        facts = self.facts()
        names = {"user": "Пользователь", "assistant": config.NAME, "tool": "Инструмент"}
        prompt = _CONSOLIDATE_PROMPT.format(
            name=config.NAME,
            facts="\n".join(f"{i}: {t}" for i, t in facts) or "пока ничего",
            summary=summary or "нет",
            dialog="\n".join(f"{names.get(role, role)}: {_short(role, text)}" for _, _, role, text in rows),
        )
        resp = client.post("/api/chat", json={
            "model": config.LLM_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "format": _SCHEMA_JSON,
            "keep_alive": "30m",
            "options": {"temperature": 0.2, "num_ctx": config.LLM_CTX},
        })
        resp.raise_for_status()
        result = json.loads(resp.json()["message"]["content"])

        from .main import log

        # Факт принимаем, только если он подтверждён словами пользователя: иначе модель додумывает
        # (однажды «вспомнила» имя, которого никто не называл).
        said = " | ".join(_key(text) for _, _, role, text in rows if role == "user")
        current = dict(facts)  # каким станет список фактов — чтобы не плодить дубли
        now = time.time()
        new_summary = result.get("conversation_summary", "").strip()
        with self._lock, self._db:
            updated = set()  # модель бывает ставит один номер и в update, и в delete — верим исправлению
            for item in result.get("update", []):
                fact_id, text = item.get("id"), _clean(item.get("text", ""))
                if fact_id not in current or not text or _key(text) == _key(current[fact_id]):
                    continue
                if not _grounded(text, item.get("quote", ""), said):
                    log("память", f"не исправляю №{fact_id} — пользователь этого не говорил: {text}")
                    continue
                updated.add(fact_id)
                if _duplicate(text, [t for i, t in current.items() if i != fact_id]):  # два дубля исправили одинаково
                    del current[fact_id]
                    self._db.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
                    continue
                current[fact_id] = text
                self._db.execute("UPDATE facts SET text = ?, updated = ? WHERE id = ?", (text, now, fact_id))
            asked_forget = any(role == "user" and _FORGET.search(text) for _, _, role, text in rows)
            for fact_id in result.get("delete", []):
                if fact_id in updated or fact_id not in current:
                    continue
                if not asked_forget:
                    log("память", f"не удаляю №{fact_id} — пользователь ничего не отменял: {current[fact_id]}")
                    continue
                del current[fact_id]
                self._db.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
            for item in result.get("add", []):
                text = _clean(item.get("text", ""))
                if not text or _duplicate(text, list(current.values())):  # модель иногда повторяет известный факт
                    continue
                if not _grounded(text, item.get("quote", ""), said):
                    log("память", f"не записываю — пользователь этого не говорил: {text}")
                    continue
                fact_id = self._db.execute("INSERT INTO facts (text, created, updated) VALUES (?, ?, ?)",
                                           (text, now, now)).lastrowid
                current[fact_id] = text
            self._db.execute(f"UPDATE messages SET consolidated = 1 WHERE id IN ({','.join('?' * len(rows))})",
                             [r[0] for r in rows])
            if final and new_summary:
                self._db.execute("INSERT OR REPLACE INTO episodes (dialog, started, ended, summary) "
                                 "VALUES (?, ?, ?, ?)", (dialog, started, rows[-1][1], new_summary))
        return new_summary
