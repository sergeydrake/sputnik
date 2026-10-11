"""Телеграм от имени владельца (Telethon, протокол MTProto): найти контакт или чат по имени и отправить сообщение.

Спутник входит в аккаунт как ещё одно устройство — один раз, командой `uv run sputnik-telegram`:
нужны api_id и api_hash с my.telegram.org, номер телефона и код из Телеграма. Ключи лежат в
telegram.json, вход — в telegram.session в папке данных; оба файла читает только владелец (права 600).
Файл сессии даёт полный доступ к аккаунту: никому его не передавайте.

Telethon работает на asyncio, поэтому у клиента свой поток с циклом событий; снаружи — обычные функции.
"""

import asyncio
import json
import os
import re
import threading
from difflib import SequenceMatcher

from . import config

KEYS = config.DATA_DIR / "telegram.json"
SESSION = config.DATA_DIR / "telegram"  # Telethon допишет .session


def configured() -> bool:
    return KEYS.exists() and SESSION.with_suffix(".session").exists()


def _keys() -> tuple[int, str]:
    data = json.loads(KEYS.read_text(encoding="utf-8"))
    return int(data["api_id"]), data["api_hash"]


def _private(path):
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class _Client:
    """Один клиент на всю программу в отдельном потоке."""

    def __init__(self):
        from telethon import TelegramClient

        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="telegram").start()
        api_id, api_hash = _keys()
        self.client = self.run(self._connect(TelegramClient, api_id, api_hash))
        self._chats: list[dict] = []
        self._chats_at = 0.0

    async def _connect(self, cls, api_id, api_hash):
        client = cls(str(SESSION), api_id, api_hash, device_model="Спутник", app_version="sputnik")
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("вход в Телеграм не выполнен: запустите в терминале uv run sputnik-telegram")
        return client

    def run(self, coro, timeout: float = 30):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def chats(self) -> list[dict]:
        """Контакты и недавние чаты: [{id, name, kind}]. Список обновляем раз в 5 минут."""
        import time

        if time.monotonic() - self._chats_at < 300:
            return self._chats
        self._chats = self.run(self._load_chats())
        self._chats_at = time.monotonic()
        return self._chats

    async def _load_chats(self) -> list[dict]:
        from telethon.tl.functions.contacts import GetContactsRequest

        found: dict[int, dict] = {}
        async for d in self.client.iter_dialogs(limit=300):
            if d.name:
                kind = "user" if d.is_user else "group" if d.is_group else "channel"
                found[d.id] = {"id": d.id, "name": d.name, "kind": kind}
        contacts = await self.client(GetContactsRequest(hash=0))
        for u in contacts.users:
            name = " ".join(x for x in (u.first_name, u.last_name) if x)
            if name and u.id not in found:
                found[u.id] = {"id": u.id, "name": name, "kind": "user"}
        # в канал писать нельзя (если вы не его автор) — оставляем людей и группы
        return [c for c in found.values() if c["kind"] != "channel"]

    def send(self, chat_id: int, text: str):
        self.run(self.client.send_message(chat_id, text))


_client: _Client | None = None
_lock = threading.Lock()


def client() -> _Client:
    global _client
    with _lock:
        if _client is None:
            if not configured():
                raise RuntimeError("Телеграм не подключён: владелец должен один раз выполнить в терминале "
                                   "команду uv run sputnik-telegram")
            _client = _Client()
        return _client


# --- поиск контакта по имени, сказанному голосом: «Ване», «маме», «Ивану Петровичу» ---

_ENDINGS = re.compile(r"(ами|ями|ого|его|ому|ему|ой|ей|ом|ем|ую|юю|ая|яя|ов|ев|ам|ям|ах|ях|а|я|е|и|у|ю|ы|о|ь)$")


def _stem(word: str) -> str:
    word = word.lower().replace("ё", "е")
    stem = _ENDINGS.sub("", word)
    return stem if len(stem) >= 2 else word


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\wё]+", text.lower()) if w]


def _latin(word: str) -> str:
    """Основа слова латиницей: «Сержу» → «serj», чтобы находить контакты, записанные латиницей."""
    from .tools import _TRANSLIT

    latin = _stem(word).translate(_TRANSLIT).replace("zh", "j").replace("kh", "h").replace("x", "ks")
    return latin.rstrip("y") if len(latin) > 3 else latin  # «Alexey» и «Алексей» → «alekse»


def _word_score(a: str, b: str) -> float:
    if a == b:
        return 1.0
    def prefix(x: str, y: str) -> bool:  # «Плотников» и «Плотникову», но не «Пет(е)» и «Петрович»
        short, long_ = sorted((x, y), key=len)
        return len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) <= 2

    sa, sb = _stem(a), _stem(b)
    if sa == sb or prefix(sa, sb):
        return 0.95
    la, lb = _latin(a), _latin(b)
    if la == lb and len(la) >= 3 or prefix(la, lb):
        return 0.9
    return max(SequenceMatcher(None, sa, sb).ratio(), SequenceMatcher(None, la, lb).ratio()) * 0.9


def match(wanted: str, chats: list[dict]) -> list[tuple[float, dict]]:
    """Чаты по убыванию похожести на сказанное. Каждое сказанное слово ищем среди слов названия."""
    said = _words(wanted)
    if not said:
        return []
    scored = []
    for chat in chats:
        names = _words(chat["name"])
        if not names:
            continue
        score = sum(max(_word_score(w, n) for n in names) for w in said) / len(said)
        scored.append((score, chat))
    scored.sort(key=lambda x: (-x[0], x[1]["kind"] != "user", len(x[1]["name"])))
    return scored


def find(wanted: str) -> tuple[dict | None, list[dict]]:
    """(найденный чат, похожие варианты). None — если не нашли или не уверены, кого выбрать."""
    scored = match(wanted, client().chats())
    good = [c for s, c in scored if s >= 0.85]
    if len(good) == 1 or (good and scored[0][0] - scored[1][0] >= 0.1):
        return good[0], []
    return None, [c for s, c in scored[:4] if s >= 0.6]


def send(chat: dict, text: str):
    client().send(chat["id"], text)


# --- вход: uv run sputnik-telegram ---

def login():
    """Один раз: ключи приложения, номер, код из Телеграма (и пароль, если включена двухэтапная проверка)."""
    from getpass import getpass

    from telethon.sync import TelegramClient

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    print("Подключение Спутника к вашему Телеграму.\n")
    if KEYS.exists():
        api_id, api_hash = _keys()
    else:
        print("1. Откройте https://my.telegram.org → «API development tools» и создайте приложение\n"
              "   (название любое, например Sputnik). Там будут api_id и api_hash.\n")
        api_id = int(input("api_id: ").strip())
        api_hash = input("api_hash: ").strip()
        KEYS.write_text(json.dumps({"api_id": api_id, "api_hash": api_hash}), encoding="utf-8")
        _private(KEYS)
    with TelegramClient(str(SESSION), api_id, api_hash, device_model="Спутник", app_version="sputnik") as client:
        client.start(phone=lambda: input("Номер телефона (+7…): ").strip(),
                     code_callback=lambda: input("Код из Телеграма: ").strip(),
                     password=lambda: getpass("Пароль двухэтапной проверки: "))
        me = client.get_me()
        print(f"\nГотово: Спутник вошёл как {me.first_name or ''} {me.last_name or ''}".rstrip() + ".")
    _private(SESSION.with_suffix(".session"))
    print("Сеанс «Спутник» виден в Телеграме: Настройки → Устройства. Там же его можно завершить.")


if __name__ == "__main__":
    login()
