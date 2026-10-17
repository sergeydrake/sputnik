"""Документы владельца: поиск и чтение файлов в папках, которые он выбрал в настройках.

Читаются PDF, Word (.docx), текст и Markdown. Текст файлов один раз извлекается в документы.db в папке
данных (полнотекстовый индекс SQLite FTS5) и обновляется, когда файл меняется. Файлы только читаются.
Индекс строится в фоне: при запуске, при смене папок и не чаще раза в минуту по запросу.
"""

import os
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config

DB = config.DATA_DIR / "documents.db"
EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages", "dist", "build", "target"}
MAX_FILES = 5000  # больше — значит, выбрана папка с программами или резервными копиями, а не документы
MAX_BYTES = 50_000_000
MAX_CHARS = 400_000  # сколько текста файла хранить: для поиска и пересказа хватает с запасом
REFRESH_S = 60

_lock = threading.Lock()  # одна сборка индекса за раз
_state = {"done": 0, "total": 0, "running": False, "at": 0.0}


def folders() -> list[Path]:
    """Папки из настроек: через «;» (в путях бывают пробелы)."""
    return [Path(p.strip()).expanduser() for p in config.DOC_DIRS.split(";") if p.strip()]


def _norm(text: str) -> str:
    return text.lower().replace("ё", "е")


def _connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, check_same_thread=False)
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime REAL, size INTEGER, chars INTEGER)")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(path UNINDEXED, name, body, "
               "tokenize='unicode61 remove_diacritics 2')")
    config.private(DB)
    return db


def extract(path: Path) -> str:
    """Текст файла. PDF без текстового слоя (скан) даёт пустую строку."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader, parts, size = PdfReader(path), [], 0
        for page in reader.pages:
            text = page.extract_text() or ""
            parts.append(text)
            size += len(text)
            if size > MAX_CHARS:
                break
        return "\n".join(parts)
    if ext == ".docx":
        import docx

        doc = docx.Document(path)
        lines = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(lines)
    data = path.read_bytes()
    for encoding in ("utf-8", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def _walk() -> list[Path]:
    found = []
    for root in folders():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
            for name in filenames:
                if Path(name).suffix.lower() in EXTENSIONS and not name.startswith((".", "~$")):
                    found.append(Path(dirpath) / name)
                    if len(found) >= MAX_FILES:
                        return found
    return found


def refresh():
    """Добавить новые и изменённые файлы, убрать удалённые."""
    from .main import log

    if not _lock.acquire(blocking=False):
        return
    try:
        _state.update(running=True, done=0)
        files = _walk()
        _state["total"] = len(files)
        db = _connect()
        known = {path: (mtime, size) for path, mtime, size in db.execute("SELECT path, mtime, size FROM files")}
        seen, skipped = set(), []
        for n, path in enumerate(files, 1):
            _state["done"] = n
            key = str(path)
            seen.add(key)
            try:
                st = path.stat()
            except OSError:
                continue
            if known.get(key) == (st.st_mtime, st.st_size):
                continue
            text = ""
            if st.st_size <= MAX_BYTES:
                try:
                    text = extract(path)[:MAX_CHARS]
                except Exception:  # повреждённый или зашифрованный файл — не повод останавливать индекс
                    skipped.append(path.name)
            with db:
                db.execute("DELETE FROM docs WHERE path = ?", (key,))
                db.execute("INSERT INTO docs (path, name, body) VALUES (?, ?, ?)", (key, _norm(path.stem), _norm(text)))
                db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", (key, st.st_mtime, st.st_size, len(text)))
        with db:
            for key in set(known) - seen:
                db.execute("DELETE FROM docs WHERE path = ?", (key,))
                db.execute("DELETE FROM files WHERE path = ?", (key,))
        db.close()
        if skipped:
            log("система", f"документы: не прочитано {len(skipped)} (повреждены или зашифрованы): "
                           + ", ".join(skipped[:3]) + ("…" if len(skipped) > 3 else ""))
    finally:
        _state.update(running=False, at=time.time())
        _lock.release()


def refresh_soon(force: bool = False):
    """Обновить индекс в фоне, если давно не обновляли (force — сейчас: сменились папки)."""
    if folders() and not _state["running"] and (force or time.time() - _state["at"] > REFRESH_S):
        threading.Thread(target=refresh, daemon=True).start()


def status() -> str:
    """Для настроек: сколько файлов прочитано."""
    if not folders():
        return ""
    if _state["running"]:
        return f"Читаю документы: {_state['done']} из {_state['total']}"
    try:
        db = _connect()
        count, empty = db.execute("SELECT COUNT(*), SUM(chars = 0) FROM files").fetchone()
        db.close()
    except sqlite3.Error:
        return ""
    if not _state["at"]:
        return f"В указателе {count} документов"
    note = f", без текста (сканы, пустые или зашифрованные): {empty}" if empty else ""
    more = f". Найдено больше {MAX_FILES} файлов — выберите папки поуже" if _state["total"] >= MAX_FILES else ""
    return f"Прочитано документов: {count}{note}{more}"


def _wait(seconds: float = 15):
    """Первый запрос после запуска: подождать, пока индекс соберётся (не дольше seconds)."""
    refresh_soon()
    end = time.time() + seconds
    while _state["running"] and time.time() < end:
        time.sleep(0.2)


def _terms(query: str) -> list[str]:
    """Слова запроса без окончаний: «договора аренды» → «догово*», «арен*» (FTS5 ищет по началу слова)."""
    words = [w for w in re.findall(r"\w+", _norm(query)) if len(w) > 2 or w.isdigit()]
    return [f'"{w[:max(4, len(w) - 2)] if len(w) > 5 else w}"*' for w in words]


def search(query: str, limit: int = 5) -> list[dict]:
    """Документы по словам из названия или текста: сначала со всеми словами, иначе с любым из них."""
    _wait()
    terms = _terms(query)
    if not terms:
        return []
    db = _connect()
    try:
        for joiner in (" AND ", " OR "):
            # совпадение в названии файла весит в пять раз больше, чем в тексте
            rows = db.execute("SELECT path, snippet(docs, 2, '', '', '…', 12) FROM docs WHERE docs MATCH ? "
                              "ORDER BY bm25(docs, 0, 5, 1) LIMIT ?", (joiner.join(terms), limit)).fetchall()
            if rows:
                break
    finally:
        db.close()
    found = []
    for path, snippet in rows:
        p = Path(path)
        try:
            changed = datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            continue
        found.append({"path": p, "name": p.name, "folder": p.parent.name, "changed": changed,
                      "snippet": " ".join(snippet.split())})
    return found


def text_of(path: Path) -> str:
    """Текст документа для пересказа — заново из файла: в указателе он в нижнем регистре."""
    return extract(path)[:MAX_CHARS]


def open_file(path: Path):
    """Открыть документ программой по умолчанию."""
    import subprocess

    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
