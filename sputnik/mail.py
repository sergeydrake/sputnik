"""Почта владельца (Яндекс и любая другая по IMAP): только чтение.

Адрес — в настройках окна, пароль приложения — в mail.json в папке данных (права 600, в окно не
возвращается). Ящик открывается только для чтения (EXAMINE), письма берутся через BODY.PEEK — Спутник
не помечает их прочитанными, не удаляет и не отправляет.
"""

import email
import email.header
import email.utils
import imaplib
import json
import re
import socket
from datetime import datetime
from email.message import Message

from . import config, web

KEYS = config.DATA_DIR / "mail.json"
SERVERS = {"yandex.ru": "imap.yandex.ru", "ya.ru": "imap.yandex.ru", "yandex.com": "imap.yandex.com",
           "mail.ru": "imap.mail.ru", "bk.ru": "imap.mail.ru", "inbox.ru": "imap.mail.ru", "list.ru": "imap.mail.ru",
           "gmail.com": "imap.gmail.com", "rambler.ru": "imap.rambler.ru"}
RECENT = 50  # сколько последних писем просматривать при поиске по отправителю или теме
TIMEOUT = 20
last_status = ""  # итог последней проверки входа — для настроек


def password() -> str:
    try:
        return json.loads(KEYS.read_text(encoding="utf-8")).get("password", "")
    except (OSError, ValueError):
        return ""


def save_password(value: str):
    KEYS.parent.mkdir(parents=True, exist_ok=True)
    KEYS.write_text(json.dumps({"password": value.replace(" ", "")}), encoding="utf-8")
    config.private(KEYS)


def connected() -> bool:
    return bool(config.MAIL_ADDRESS and password())


def _server() -> str:
    if config.MAIL_SERVER.strip():
        return config.MAIL_SERVER.strip()
    domain = config.MAIL_ADDRESS.rsplit("@", 1)[-1].lower()
    return SERVERS.get(domain, f"imap.{domain}")


class _Box:
    """Ящик «Входящие» только для чтения: with _Box() as imap: …"""

    def __enter__(self) -> imaplib.IMAP4_SSL:
        self.imap = imaplib.IMAP4_SSL(_server(), timeout=TIMEOUT)
        try:
            self.imap.login(config.MAIL_ADDRESS, password())
        except imaplib.IMAP4.error as e:
            self.imap.logout()
            raise PermissionError(_login_error(str(e))) from None
        self.imap.select("INBOX", readonly=True)
        return self.imap

    def __exit__(self, *exc):
        try:
            self.imap.logout()
        except Exception:
            pass


def _login_error(text: str) -> str:
    if "imap" in text.lower() and "disabled" in text.lower():
        return "в настройках почты выключен доступ по IMAP"
    return "почта не приняла адрес или пароль приложения"


def check() -> str:
    """Проверить вход: итог словами (и в last_status для настроек)."""
    global last_status
    try:
        with _Box() as imap:
            unseen = len(imap.search(None, "UNSEEN")[1][0].split())
        last_status = f"Вход выполнен, непрочитанных писем: {unseen}"
    except PermissionError as e:
        last_status = f"Не удалось войти: {e}"
    except socket.gaierror:
        last_status = (f"Не нашёл почтовый сервер {_server()}: проверьте адрес или впишите сервер IMAP "
                       "(почта на своём домене в Яндексе — imap.yandex.ru)")
    except OSError as e:
        last_status = f"Нет связи с почтовым сервером ({type(e).__name__})"
    return last_status


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for chunk, charset in email.header.decode_header(value):
        if isinstance(chunk, bytes):
            try:
                chunk = chunk.decode(charset or "utf-8", "replace")
            except LookupError:
                chunk = chunk.decode("utf-8", "replace")
        parts.append(chunk)
    return " ".join("".join(parts).split())


def sender(value: str) -> str:
    """«Иван Петров <ivan@x.ru>» → «Иван Петров»; без имени — адрес."""
    name, addr = email.utils.parseaddr(_decode(value))
    return name.strip("\"' ") or addr


def _date(value: str | None) -> datetime | None:
    try:
        return email.utils.parsedate_to_datetime(value).astimezone() if value else None
    except (TypeError, ValueError):
        return None


def _matches(query: str, *fields: str) -> bool:
    """Все слова запроса есть в отправителе или теме: по основе слова («от Ивана» → «Иван») или латиницей
    («от Озона» → «Ozon»)."""
    from .telegram import _latin, _stem

    hay = " ".join(fields).lower().replace("ё", "е")
    words = [w for w in re.findall(r"\w+", query.lower().replace("ё", "е")) if w not in {"от", "про", "о", "по"}]
    return all(_stem(w) in hay or _latin(w) in hay for w in words)


def letters(query: str = "", unread: bool = False, limit: int = 5) -> list[dict]:
    """Последние письма (новые сверху): все, непрочитанные или от отправителя / по теме из query."""
    with _Box() as imap:
        ids = imap.search(None, "UNSEEN" if unread else "ALL")[1][0].split()
        ids = ids[-RECENT:]
        if not ids:
            return []
        typ, data = imap.fetch(b",".join(ids), "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
    # Ответ сервера: (заголовок ответа, письмо), за ним — хвост «)». FLAGS одни серверы ставят до письма,
    # другие — в хвосте после него, поэтому хвост приклеиваем к своему письму.
    entries = []
    for item in data:
        if isinstance(item, tuple):
            entries.append([item[0], item[1]])
        elif isinstance(item, bytes) and entries:
            entries[-1][0] += item
    found = []
    for meta, raw in entries:
        uid = re.search(rb"UID (\d+)", meta)
        head = email.message_from_bytes(raw)
        letter = {"uid": uid.group(1).decode() if uid else "", "from": sender(head["From"]),
                  "subject": _decode(head["Subject"]) or "без темы", "date": _date(head["Date"]),
                  "unread": b"\\Seen" not in meta}
        if not query or _matches(query, letter["from"], head["From"] or "", letter["subject"]):
            found.append(letter)
    found.sort(key=lambda x: x["date"] or datetime.min.astimezone(), reverse=True)
    return found[:limit]


def body(uid: str) -> tuple[dict, str]:
    """Письмо целиком: заголовок и текст (без цитат прошлой переписки)."""
    with _Box() as imap:
        typ, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
    raw = next((item[1] for item in data if isinstance(item, tuple)), None)
    if raw is None:
        raise LookupError("письмо не найдено — возможно, его удалили")
    msg = email.message_from_bytes(raw)
    head = {"from": sender(msg["From"]), "subject": _decode(msg["Subject"]) or "без темы", "date": _date(msg["Date"]),
            "attachments": [_decode(p.get_filename()) for p in msg.walk() if p.get_filename()]}
    return head, _strip_quotes(text_of(msg))


def text_of(msg: Message) -> str:
    """Текст письма: text/plain, а если его нет — text/html без разметки."""
    plain = html = None
    for part in msg.walk():
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        kind = part.get_content_type()
        if kind not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True) or b""
        try:
            text = payload.decode(part.get_content_charset() or "utf-8", "replace")
        except LookupError:
            text = payload.decode("utf-8", "replace")
        if kind == "text/plain" and plain is None:
            plain = text
        elif kind == "text/html" and html is None:
            html = text
    if plain and plain.strip():
        return plain
    return web.html_to_text(html)[1] if html else ""


_QUOTE_START = re.compile(r"^(?:-{2,}\s*(?:Original Message|Исходное сообщение|Пересылаемое сообщение)|"
                          r".{0,80}(?:пишет|написал\(а\)|wrote):\s*$)", re.I)


def _strip_quotes(text: str) -> str:
    """Убрать цитату прошлой переписки: строки с «>» и всё после «… пишет:»."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if _QUOTE_START.match(line.strip()):
            break
        if not line.lstrip().startswith(">"):
            lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def when(moment: datetime | None) -> str:
    """Дата письма словами, как удобно сказать: «сегодня в 10:15», «вчера в 18:00», «12.10»."""
    if not moment:
        return ""
    days = (datetime.now().astimezone().date() - moment.date()).days
    if days == 0:
        return f"сегодня в {moment.hour}:{moment:%M}"
    if days == 1:
        return f"вчера в {moment.hour}:{moment:%M}"
    return f"{moment:%d.%m}"
