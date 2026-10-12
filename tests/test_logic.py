"""Проверки логики без звука, видеокарты и сети: uv run python -m unittest discover -s tests"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

# Личные данные — во временную папку, до импорта config
_TMP = tempfile.mkdtemp()
os.environ["SPUTNIK_DATA_DIR"] = _TMP
os.environ["SPUTNIK_MEMORY_DB"] = os.path.join(_TMP, "memory.db")
os.environ["SPUTNIK_NOTES_FILE"] = os.path.join(_TMP, "notes.md")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sputnik import llm, main, memory, skills, telegram, tools, tts, wake  # noqa: E402

main.log = lambda *args: None  # журнал в тестах не нужен


class Confirmation(unittest.TestCase):
    def test_yes(self):
        for text in ("Да", "Да, отправляй", "Конечно", "Давай", "Ага.", "Так точно"):
            self.assertTrue(tools.is_yes(text), text)

    def test_no(self):
        for text in ("Нет", "Да нет, не надо", "Конечно нет", "Давай не будем", "Точно не надо",
                     "Да, но поменяй текст", "Подожди", "Не надо"):
            self.assertFalse(tools.is_yes(text), text)


class TelegramOutbox(unittest.TestCase):
    def setUp(self):
        self.chat = {"id": 1, "name": "Ваня", "kind": "user"}
        self.sent = []
        self._find, self._send = telegram.find, telegram.send
        telegram.find = lambda who: (self.chat, [])
        telegram.send = lambda chat, text: self.sent.append(text)
        self.tools = tools.Tools(memory.Memory(Path(_TMP) / "outbox.db"), llm=None)

    def tearDown(self):
        telegram.find, telegram.send = self._find, self._send

    def say(self, text: str, call: dict | None = None) -> str:
        self.tools.route(text)
        if call is None and (confirmed := self.tools.confirmed()):
            return self.tools.call(*confirmed)
        return self.tools.call("send_message", call) if call else ""

    def test_new_text_after_refusal(self):
        self.say("Напиши Ване: привет", {"to": "Ване", "text": "привет"})
        self.say("Нет, не надо")
        question = self.say("Напиши Ване: я опоздаю", {"to": "Ване", "text": "я опоздаю"})
        self.assertIn("«я опоздаю»", question)
        self.say("Да")
        self.assertEqual(self.sent, ["я опоздаю"])

    def test_no_after_question(self):
        self.say("Напиши Ване: привет", {"to": "Ване", "text": "привет"})
        self.say("Да нет, не надо")
        self.assertEqual(self.sent, [])


class Skills(unittest.TestCase):
    def test_answers(self):
        for text in ("Который час?", "Подскажи, сколько сейчас времени?", "Спасибо. Сколько времени?",
                     "Какое сегодня число?", "Какой сегодня день недели?"):
            self.assertIsNotNone(skills.handle(text), text)
        both = skills.handle("Который час и какое число?")
        self.assertIn("Сейчас", both)
        self.assertIn("Сегодня", both)

    def test_not_about_now(self):
        for text in ("Сколько времени варить яйца?", "Сколько времени займёт дорога до Москвы?",
                     "Сколько сейчас времени в Токио?", "Какой день недели был девятого мая?",
                     "Сегодня я загадал число семь"):
            self.assertIsNone(skills.handle(text), text)


class Wake(unittest.TestCase):
    def test_request(self):
        cases = {
            "Спутник, расскажи про спутники Юпитера": "расскажи про спутники Юпитера",
            "Спутник, когда запустили первый спутник?": "когда запустили первый спутник?",
            "бла-бла. Спутник, где погода?": "где погода?",
            "Как дела, Спутник?": "Как дела?",
            "Спутник": "",
            "я читал про спутник Земли. Спутник, который час?": "который час?",
        }
        for text, request in cases.items():
            self.assertEqual(wake.find_request(text), (True, request), text)

    def test_not_a_name(self):
        self.assertFalse(wake.find_request("Какое спутниковое телевидение лучше?")[0])
        self.assertFalse(wake.find_request("Расскажи про спутники Юпитера")[0])

    def test_unfinished(self):
        for text in ("Спутник, напомни мне", "какая погода в", "Спутник.", "и ещё…"):
            self.assertTrue(wake.looks_unfinished(text), text)
        for text in ("Да.", "Где?", "Спутник, пока.", "Ты работаешь, да?", "Нет."):
            self.assertFalse(wake.looks_unfinished(text), text)


class Dialog(unittest.TestCase):
    def test_goodbye(self):
        for text in ("Всё", "Спасибо, пока", "Отбой, сэр", "Всё, отбой.", "Всё, давай пока.", "Давай, пока!",
                     "Ну всё, отбой тогда", "Спутник, всё, спасибо", "Всё, до связи"):
            self.assertTrue(main.is_goodbye(text), text)
        for text in ("Это всё?", "Пока нет", "Пока не надо", "Всё хорошо", "Давай", "Всё, давай дальше",
                     "Давай пока музыку включим", "Спасибо"):
            self.assertFalse(main.is_goodbye(text), text)


class Speech(unittest.TestCase):
    def say(self, text: str) -> str:
        return tts.numbers_to_words(tts.clean(text, latin=True))

    def test_minus_and_clock(self):
        self.assertEqual(self.say("Сейчас -5°C."), "Сейчас минус пять градусов.")
        self.assertEqual(self.say("В 19:00."), "В девятнадцать ноль-ноль.")
        self.assertEqual(self.say("В 7:05."), "В семь ноль пять.")
        self.assertEqual(self.say("CosyVoice3"), "CosyVoice3")


class Answers(unittest.TestCase):
    """Brain.ask с подменённой моделью: что прозвучит."""

    def brain(self, replies):
        brain = llm.Brain(memory.Memory(Path(_TMP) / f"brain-{id(replies)}.db"))
        replies = iter(replies)
        brain._stream = lambda messages, tools=True: next(replies)(tools)
        return brain

    def test_similar_answer_is_spoken(self):
        first, second = "Сейчас в Москве плюс пять градусов, пасмурно.", "Сейчас в Москве плюс семь градусов, пасмурно."
        brain = self.brain([lambda _: [(first, None)], lambda _: [(second, None)]])
        self.assertEqual(list(brain.ask("Какая погода в Москве?")), [first])
        self.assertEqual(list(brain.ask("А сейчас какая погода?")), [second])

    def test_promised_timer_is_nudged(self):
        brain = self.brain([lambda _: [("Таймер на пять минут поставлен, сэр.", None)],
                            lambda _: [("", {"function": {"name": "set_timer", "arguments": {"minutes": 5}}})],
                            lambda _: [("Поставил таймер на пять минут.", None)]])
        list(brain.ask("Поставь таймер на пять минут"))
        self.assertEqual([kind for _, kind, _, _ in brain.memory.reminders()], ["timer"])

    def test_after_tool_rounds_model_answers(self):
        call = {"function": {"name": "list_reminders", "arguments": {}}}
        tool_round = lambda tools: [("", call)] if tools else [("Активных напоминаний нет.", None)]  # noqa: E731
        brain = self.brain([tool_round] * 10)
        self.assertEqual(list(brain.ask("Какие у меня напоминания?")), ["Активных напоминаний нет."])

    def test_clipboard_not_stored(self):
        call = {"function": {"name": "clipboard", "arguments": {"action": "read"}}}
        brain = self.brain([lambda _: [("", call)], lambda _: [("Там пароль.", None)]])
        from sputnik import system
        saved, system.clipboard_get = system.clipboard_get, lambda: "секретный-пароль-123"
        try:
            list(brain.ask("Что у меня в буфере?"))
        finally:
            system.clipboard_get = saved
        stored = [text for (text,) in brain.memory._db.execute("SELECT text FROM messages")]
        self.assertFalse(any("секретный" in str(t) for t in stored))


class Timers(unittest.TestCase):
    def test_label_case(self):
        mem = memory.Memory(Path(_TMP) / "timers.db")
        t = tools.Tools(mem, llm=None)
        for minutes in (1, 1.5, 2, 5, 21):
            t.call("set_timer", {"minutes": minutes})
        self.assertEqual([text for _, _, text, _ in mem.reminders()],
                         ["таймер на одну минуту", "таймер на одну минуту тридцать секунд", "таймер на две минуты",
                          "таймер на пять минут", "таймер на двадцать одну минуту"])


class Music(unittest.TestCase):
    def test_request(self):
        cases = {"включи мне песню Сергей Дрейк": "Сергей Дрейк", "Давай включи кино «Группа крови».": "кино Группа крови",
                 "поставь музыку для работы": "музыка для работы", "Включи песню «Кукушка»": "Кукушка"}
        for text, query in cases.items():
            self.assertEqual(tools.music_request(text), query, text)
        for text in ("Песню какую-нибудь включи.", "включи таймер на пять минут", "запусти калькулятор",
                     "включи кино", "включи свет", "поставь напоминание на семь"):
            self.assertIsNone(tools.music_request(text), text)


class Actions(unittest.TestCase):
    """Действие делает код, а не обещание модели."""

    def setUp(self):
        self.played = []
        self._play = tools._TOOLS["play_music"]
        tools._TOOLS["play_music"] = (lambda self_, query: self.played.append(query) or f"Открыл «{query}».",
                                      self._play[1])

    def tearDown(self):
        tools._TOOLS["play_music"] = self._play

    def brain(self, replies):
        brain = llm.Brain(memory.Memory(Path(_TMP) / f"act-{self.id()}.db"))
        seen = []
        replies = iter(replies)

        def stream(messages, tools=True):
            seen.append(list(messages))
            return next(replies)(tools)
        brain._stream = stream
        return brain, seen

    def test_music_without_model(self):
        brain, _ = self.brain([lambda _: [("Включил «Сергей Дрейк», сейчас заиграет.", None)]])
        said = list(brain.ask("включи мне песню Сергей Дрейк"))
        self.assertEqual(self.played, ["Сергей Дрейк"])
        self.assertEqual(said[-1], "Включил «Сергей Дрейк», сейчас заиграет.")

    def test_promise_without_call(self):
        call = {"function": {"name": "play_music", "arguments": {"query": "Цой"}}}
        brain, seen = self.brain([lambda _: [("Сейчас включу Цоя.", None)], lambda _: [("", call)],
                                  lambda _: [("Включил Цоя.", None)]])
        said = list(brain.ask("А включи-ка Цоя"))
        self.assertEqual(self.played, ["Цой"])
        self.assertEqual(said, ["Сейчас включу Цоя.", "Включил Цоя."])
        self.assertEqual(seen[1][-1]["content"], llm._NUDGE)

    def test_chat_is_not_nudged(self):
        brain, seen = self.brain([lambda _: [("Готово — это хорошее слово.", None)]])
        list(brain.ask("Как дела?"))
        self.assertEqual(len(seen), 1)


class FakeClient:
    def __init__(self, result: dict):
        self.result = result

    def post(self, url, **kwargs):
        result = self.result

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"message": {"content": json.dumps(result)}}
        return Resp()


class Consolidation(unittest.TestCase):
    def setUp(self):
        self.mem = memory.Memory(Path(_TMP) / f"cons-{self.id()}.db")
        self.fact = self.mem.add_fact("Пользователь живёт в Казани")

    def consolidate(self, said: str):
        self.mem.add_message("d1", "user", said)
        self.mem.consolidate(FakeClient({"add": [], "update": [], "delete": [self.fact],
                                         "conversation_summary": ""}), "d1")
        return [t for _, t in self.mem.facts()]

    def test_delete_without_request_is_ignored(self):
        self.assertEqual(self.consolidate("Какая завтра погода?"), ["Пользователь живёт в Казани"])

    def test_delete_when_asked(self):
        self.assertEqual(self.consolidate("Забудь, где я живу"), [])


if __name__ == "__main__":
    unittest.main()
