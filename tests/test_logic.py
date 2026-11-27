"""Проверки логики без звука, видеокарты и сети: uv run python -m unittest discover -s tests"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

# Личные данные — во временную папку, до импорта config
_TMP = tempfile.mkdtemp()
os.environ["SPUTNIK_DATA_DIR"] = _TMP
os.environ["SPUTNIK_MEMORY_DB"] = os.path.join(_TMP, "memory.db")
os.environ["SPUTNIK_NOTES_FILE"] = os.path.join(_TMP, "notes.md")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sputnik import commands, lesson, llm, main, memory, skills, telegram, tools, tts, wake  # noqa: E402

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

    def test_end_talk(self):
        for text in ("Спутник, заверши диалог", "Спутник завершить разговор.", "Давай закончим разговор",
                     "Прекрати разговор", "Конец связи", "Всё, разговор окончен"):
            self.assertTrue(main.is_goodbye(text), text)
        for text in ("Как завершить диалог в Word?", "Закончи рассказ", "Разговор был интересный"):
            self.assertFalse(main.is_goodbye(text), text)

    def test_stop_ends(self):
        for text in ("Стоп", "Спутник, стоп.", "Хватит", "Всё, стоп", "Тихо. Пауза. Стоп.", "Замолчи"):
            self.assertTrue(main.is_stop_end(text), text)
        for text in ("Подожди", "Тихо", "Понял", "Стой, а сколько стоит", "Хватит болтать про погоду"):
            self.assertFalse(main.is_stop_end(text), text)


class Speech(unittest.TestCase):
    def say(self, text: str) -> str:
        return tts.numbers_to_words(tts.clean(text, latin=True))

    def test_minus_and_clock(self):
        self.assertEqual(self.say("Сейчас -5°C."), "Сейчас минус пять градусов.")
        self.assertEqual(self.say("В 19:00."), "В девятнадцать ноль-ноль.")
        self.assertEqual(self.say("В 7:05."), "В семь ноль пять.")
        self.assertEqual(self.say("CosyVoice3"), "CosyVoice3")

    def test_stress_mark_kept(self):
        # знак ударения из поля «как произносить» доходит до синтеза (и клон, и Piper его слушаются)
        self.assertEqual(self.say("Васили́са, привет!"), "Васили́са, привет!")
        self.assertEqual(tts.clean("Ми́рон"), "Ми́рон")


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



class Lessons(unittest.TestCase):
    def test_builtin_lessons_parse(self):
        files = lesson.lesson_files()
        self.assertTrue(files)
        for path in files:
            script = lesson.parse(path.read_text(encoding="utf-8"), path.stem)
            self.assertTrue(script.steps, path)
            self.assertTrue(script.phrases(), path)
            self.assertFalse([p for p in script.phrases() if "{" in p], path)  # все подстановки заменены

    def test_space_lesson(self):
        script = lesson.load("космос")
        kinds = {s.kind for s in script.steps}
        self.assertEqual(kinds, {"say", "quiz", "game", "skin", "free", "launch", "freeze"})
        self.assertEqual(script.skin, "sputnik")

    def test_shout_meter(self):
        def tone(db, seconds):
            return [np.full(512, 10 ** (db / 20), np.float32)] * round(seconds * 16000 / 512)

        def peak(chunks):
            meter = lesson.ShoutMeter(16000, 512)
            return max((x for x in map(meter.feed, chunks) if x is not None), default=0.0)

        need = lesson.Step(title="").loudness / 10
        self.assertEqual(peak(tone(-60, 3)), 0.0)  # тишина
        self.assertLess(peak(tone(-15, 3)), need)  # обычный разговор у ноутбука
        self.assertGreaterEqual(peak(tone(-6, 3)), need)  # крик хором
        self.assertLess(peak(tone(-60, 1) + tone(0, 0.1) + tone(-60, 1)), need)  # один хлопок
        self.assertEqual(peak(tone(0, 0.4) + tone(-60, 3)), 0.0)  # хвост «Один!» в начале не считается
        script = lesson.parse("## Ракета\nвид: запуск\nгромкость: 5")
        self.assertEqual(script.steps[0].loudness, 5)
        with self.assertRaises(lesson.ScriptError):
            lesson.parse("## Ракета\nвид: запуск\nгромкость: 11")

    def test_errors_have_line(self):
        cases = {
            "## Шаг\nвид: танец": 2,
            "## Шаг\nкартинка: динозавр": 2,
            "## Шаг\nскажи: Привет, {имя}!": 2,
            "название: Урок\n\n## Загадка\nвид: загадка\nскажи: Кто я?": 3,
            "## Шаг\nпросто строка": 2,
            "## Шаг\nцвет: синий": 2,
            "название: пусто": 1,
        }
        for text, line in cases.items():
            with self.assertRaises(lesson.ScriptError, msg=text) as err:
                lesson.parse(text)
            self.assertEqual(err.exception.line, line, text)

    def test_variables_and_lists(self):
        script = lesson.parse("папа: папа Маши\n## Шаг\nскажи: Меня научил {папа}!\nскажи: Игра! {папа} — робот.\n"
                              "ответы: луна, месяц\nподсказка: раз\nподсказка: два")
        step = script.steps[0]
        self.assertEqual(step.say, ["Меня научил папа Маши!", "Игра! Папа Маши — робот."])
        self.assertEqual(step.kind, "quiz")  # «ответы» без «вид: загадка»
        self.assertEqual(step.answers, ["луна", "месяц"])
        self.assertEqual(step.hints, ["раз", "два"])

    def test_correct_answers(self):
        yes = [("Луна!", ["луна"]), ("это луну", ["луна"]), ("Месяц", ["луна", "месяц"]),
               ("Гагарина", ["гагарин"]), ("юрий гагарин", ["юрий гагарин"]), ("Звезды", ["звёзды"]),
               ("ракета летит", ["ракета"]), ("Солнышко", ["солнце", "солнышко"]), ("Космонавты", ["космонавт"])]
        no = [("Солнце", ["луна"]), ("юрий", ["юрий гагарин"]), ("", ["луна"]), ("лук", ["луна"]),
              ("земляника", ["земля"]), ("кот", ["космонавт"])]
        for heard, answers in yes:
            self.assertTrue(lesson.is_correct(heard, answers), heard)
        for heard, answers in no:
            self.assertFalse(lesson.is_correct(heard, answers), heard)

    def test_pictures_match_art(self):
        art = (Path(lesson.__file__).parent / "ui" / "web" / "art.js").read_text(encoding="utf-8")
        import re
        drawn = set(re.findall(r'^  "([^"]+)": svg\(', art, re.M))
        self.assertEqual(drawn, set(lesson.PICTURES))

    def test_sounds(self):
        for name in lesson.SOUNDS:
            audio = lesson.sound(name)
            self.assertGreater(len(audio), 1000)
            self.assertLessEqual(float(abs(audio).max()), 1.0)

    def test_extra_lessons(self):
        self.assertEqual(lesson.load("ракета-к-луне").section, "Дополнительно")
        story = lesson.load("сказка")
        choices = [s for s in story.steps if s.kind == "choice"]
        self.assertEqual(len(choices), 2)
        for s in choices:
            for _, title in s.options:
                self.assertGreaterEqual(story.find(title), 0, title)

    def test_mazes_solvable(self):
        """Цель на каждой карте достижима в обход астероидов."""
        for path in lesson.lesson_files():
            for step in lesson.parse(path.read_text(encoding="utf-8")).steps:
                if step.kind != "maze":
                    continue
                grid = step.maze
                start = next((r, c) for r, row in enumerate(grid) for c, x in enumerate(row) if x == "R")
                seen, todo = {start}, [start]
                while todo:
                    r, c = todo.pop()
                    for dr, dc in lesson._DIRS.values():
                        n = (r + dr, c + dc)
                        if 0 <= n[0] < len(grid) and 0 <= n[1] < len(grid[0]) and n not in seen and grid[n[0]][n[1]] != "A":
                            seen.add(n)
                            todo.append(n)
                self.assertTrue(any(grid[r][c] == "T" for r, c in seen), step.title)

    def test_maze_commands(self):
        cases = {
            "вверх": (["up"], ""), "Вправо, вправо!": (["right", "right"], ""),
            "два раза вправо потом вверх": (["right", "right", "up"], ""),
            "вниз три раза": (["down", "down", "down"], ""), "налево и наверх": (["left", "up"], ""),
            "вправо пуск": (["right"], "run"), "сотри": ([], "undo"), "давай заново": ([], "clear"),
            "привет": ([], ""), "Поехали!": ([], "run"),
        }
        for text, want in cases.items():
            self.assertEqual(lesson.maze_commands(text), want, text)

    def test_new_kind_errors(self):
        cases = {
            "## М\nвид: маршрут\nкарта: Р . .": 1,  # нет цели
            "## М\nвид: маршрут\nкарта: Р . Ц\nкарта: . .": 1,  # строки разной длины
            "## М\nвид: маршрут\nкарта: Р ? Ц": 3,
            "## В\nвид: выбор\nвариант: Туда → Нет такого\nвариант: Сюда → В": 1,
            "## В\nвид: выбор\nвариант: только один": 3,
            "## З\nвид: запуск\nотсчёт: 50": 3,
            "## Ш\nдальше: Куда-то": 1,
        }
        for text, line in cases.items():
            with self.assertRaises(lesson.ScriptError, msg=text) as err:
                lesson.parse(text)
            self.assertEqual(err.exception.line, line, text)
        self.assertEqual(lesson.parse("## А\nдальше: конец\n## Б\nскажи: б").steps[0].goto, "конец")

    def test_new_year_keys(self):
        script = lesson.parse("слово: ЧУДО\nфон: зима\n"
                              "## Ч\nскажи: а\nнаграда: ч\n## У\nвид: правда\nскажи: Снег белый.\nответы: Правда\nнаграда: У\n"
                              "## Д\nвид: загадка\nскажи: …это крокодил!\nответы: белка\nподвох: крокодил\nнаграда: Д\n"
                              "## О\nвид: замри\nпоза: снеговиком\nпоза: пингвином\nнаграда: О\n"
                              "## Снежинка\nвид: снежинка\nкоманда: Спой песенку!\n## Зов\nвид: зов\n"
                              "## Ёлка\nвид: ёлка\n## Вьюга\nвид: вьюга\nкартинка: снеговик")
        self.assertEqual((script.word, script.theme), ("ЧУДО", "winter"))
        kinds = [s.kind for s in script.steps]
        self.assertEqual(kinds, ["say", "truth", "quiz", "freeze", "flake", "call", "tree", "blizzard"])
        self.assertEqual(script.steps[1].answers, ["правда"])
        self.assertEqual(script.steps[2].snare, ["крокодил"])
        phrases = script.phrases()
        for p in ("Замри снеговиком!", lesson.TRUTH_WRONG["правда"], lesson.SNARE[0], lesson.CALL_SAY[1],
                  lesson.TREE_TRIES[0], lesson.BLIZZARD_MORE, lesson.FLAKE_STOP[0], "Получилось слово: Чудо!"):
            self.assertIn(p, phrases)
        bad = {"слово: ЧУДО\n## А\nскажи: а\nнаграда: Ч": 1,  # не все буквы розданы
               "слово: ЧУ\n## А\nнаграда: Ч\n## Б\nнаграда: Ж": 4,  # нет такой буквы
               "## П\nвид: правда\nответы: может быть": 1, "## С\nвид: снежинка": 1, "фон: лето\n## А\nскажи: а": 1}
        for text, line in bad.items():
            with self.assertRaises(lesson.ScriptError, msg=text) as err:
                lesson.parse(text)
            self.assertEqual(err.exception.line, line, text)

    def test_truth_answer(self):
        cases = {"Правда!": "правда", "да, правда": "правда", "Небылица!": "небылица", "нет": "небылица",
                 "не правда": "небылица", "неправда!": "небылица", "правда небылица правда": "mixed",
                 "Небылицы": "небылица", "ура": ""}
        for text, want in cases.items():
            self.assertEqual(lesson.truth_answer(text), want, text)

    def test_blow_vs_voice(self):
        rng = np.random.default_rng(1)
        t = np.arange(512) / 16000
        wind = (rng.standard_normal(512) * 0.3).astype(np.float32)
        voice = sum(np.sin(2 * np.pi * 180 * k * t) / k for k in range(1, 12)).astype(np.float32) * 0.3
        b_wind, v_wind = lesson.blow_level(wind)
        b_voice, v_voice = lesson.blow_level(voice)
        self.assertGreater(b_wind, v_wind)
        self.assertGreater(v_voice, b_voice)
        self.assertLess(b_voice, 0.2)

    def test_new_year_games_run(self):
        """Ход игр без звука и микрофона: правда, слово, снежинка, зов, ёлка, вьюга доходят до конца."""
        import threading

        class UI:
            def __init__(self):
                self.events = []

            def emit(self, kind, **kw):
                self.events.append((kind, kw))

        class Assistant:
            memory, speaker, voice = None, None, None
            ui = UI()
            _interrupted = threading.Event()
            _speak_lock = threading.Lock()

            def _show_emotion(self, *a):
                pass

        brain, llm.Brain = llm.Brain, lambda *a, **kw: type("B", (), {"on_emotion": None})()
        waits, lesson.Lesson._wait = lesson.Lesson._wait, lambda self, s: False
        try:
            script = lesson.parse("слово: ДА\n## П\nвид: правда\nскажи: Снег белый.\nответы: правда\n"
                                  "подсказка: Снег белый.\nнаграда: Д\n"
                                  "## С\nвид: снежинка\nкоманда: Спой!\nкоманда: Попрыгай!\nраунды: 2\nнаграда: А\n"
                                  "## З\nвид: зов\n## Ё\nвид: ёлка\n## В\nвид: вьюга\nкартинка: снеговик")
            a = Assistant()
            les = lesson.Lesson(a, script)
            les.close()  # рабочий поток не нужен — вызываем шаги сами
            a._interrupted.clear()  # close() «перебивает» речь; рабочий поток сбрасывал бы это сам
            les.running = True
            les._enter(0)
            les._do_heard("Небылица!")
            self.assertEqual((les.verdict, les.answered, les.word_got), ("wrong", True, [True, False]))
            les._do_next(None)  # → снежинка, первый раунд сыгран
            self.assertEqual((les.flake["phase"], les.flake["round"]), ("task", 1))
            les._do_next(None)
            self.assertEqual(les.flake["round"], 2)
            les._do_next(None)
            self.assertEqual(les.flake["phase"], "done")
            self.assertEqual(les.word_got, [True, True])
            said = [kw.get("text") for k, kw in a.ui.events if k == "say"]
            self.assertIn("Получилось слово: Да!", said)
            les._do_next(None)  # → зов: без микрофона каждый уровень засчитывается
            self.assertEqual(les.call["phase"], "done")
            les._do_next(None)  # → ёлка
            self.assertEqual((les.tree["phase"], les.tree["lit"]), ("done", 1.0))
            les._do_next(None)  # → вьюга: без микрофона туча уходит сама во второй попытке
            les._chunk_s = 0.032
            self.assertEqual(les.blizzard["phase"], "done")
        finally:
            llm.Brain, lesson.Lesson._wait = brain, waits

    def test_new_year_fixes(self):
        """Облик без выбора, позы без повторов, ёлка по громкости, выключенный микрофон, одна строка «урок окончен»."""
        import threading

        from sputnik import llm

        class UI:
            def __init__(self):
                self.events = []

            def emit(self, kind, **kw):
                self.events.append((kind, kw))

        class Assistant:
            memory, speaker, voice = None, None, None
            ui = UI()
            _interrupted = threading.Event()
            _speak_lock = threading.Lock()

            def _show_emotion(self, *a):
                pass

        brain, llm.Brain = llm.Brain, lambda *a, **kw: type("B", (), {"on_emotion": None})()
        waits, lesson.Lesson._wait = lesson.Lesson._wait, lambda self, s: False
        measure = lesson.Lesson._measure
        try:
            script = lesson.parse("облик: снежный шар\n## О\nвид: облик\nскажи: Выбирайте!\n"
                                  "## З\nвид: замри\nраунды: 5\nпоза: снеговиком\nпоза: зайчиком\nпоза: ёлочкой\n"
                                  "верно: Ледяные фигурки!\n## Ё\nвид: ёлка\nскажи: Рассмешим!")
            phrases = script.phrases()
            self.assertIn(lesson.SKIN_STAY["snowglobe"], phrases)
            self.assertNotIn(lesson.FREEZE_END, phrases)  # у шага своя похвала
            a = Assistant()
            les = lesson.Lesson(a, script)
            les.close()
            a._interrupted.clear()
            les.running = True
            said = lambda: [kw.get("text") for k, kw in a.ui.events if k == "say"]
            les._enter(0)
            les._do_next(None)  # облик не выбрали — «Останусь снежным шаром!», дальше «Заморожу»
            self.assertIn("Останусь снежным шаром!", said())
            self.assertEqual(les.step.kind, "freeze")
            poses = [t for t in said() if t and t.startswith("Замри ")]
            self.assertEqual(len(poses), 5)
            self.assertEqual(len(set(poses[:3])), 3)  # первые три — все разные
            self.assertTrue(all(x != y for x, y in zip(poses, poses[1:])))  # подряд не повторяются
            self.assertEqual(said()[-1], "Ледяные фигурки!")
            # ёлка: тихо — «не услышала», громко — похвала
            peaks = iter([[0.01], [0.9], [0.5]])
            def fake(self, seconds):
                self._mic_alive, self._mic_rms = True, 0.05
                return next(peaks)
            lesson.Lesson._measure = fake
            les._do_next(None)
            after = said()[said().index("Рассмешим!"):]
            self.assertIn(lesson.TREE_QUIET, after)
            self.assertTrue(set(lesson.TREE_GOOD) & set(after))
            self.assertNotIn("Ёлочка у нас серьёзная", " ".join(after))
            # выключенный микрофон — цифровая тишина: ёлка проходится, ведущему предупреждение
            def dead(self, seconds):
                self._mic_alive, self._mic_rms = True, 0.0
                return [0.0]
            lesson.Lesson._measure = dead
            les._tree()
            self.assertTrue(les.mic_silent)
            self.assertEqual(les.tree["lit"], 1.0)
            self.assertNotIn(lesson.TREE_QUIET, said()[-4:])
            # «Стоп» и закрытие окна — одна строка в журнале
            logged = []
            les._log = logged.append
            les.running = True
            les.stop()
            les.close()
            self.assertEqual(logged.count("урок окончен"), 1)
        finally:
            llm.Brain, lesson.Lesson._wait, lesson.Lesson._measure = brain, waits, measure

    def test_music_file_missing(self):
        lesson.USER_DIR.mkdir(parents=True, exist_ok=True)
        path = lesson.USER_DIR / "проверка-музыки.txt"
        path.write_text("## Замри\nвид: замри\nмузыка: нет-такого.mp3\n", encoding="utf-8")
        try:
            with self.assertRaises(lesson.ScriptError) as err:
                lesson.load("проверка-музыки")
            self.assertIn("нет-такого.mp3", str(err.exception))
        finally:
            path.unlink()

    def test_music(self):
        music = lesson.dance_music()
        self.assertGreater(len(music), 24000 * 10)
        self.assertLess(float(abs(music).max()), 1.0)
        self.assertEqual(len(lesson.music_clip(6.5)), int(6.5 * 24000))

    def test_kid_block(self):
        self.assertTrue(llm.KID_BLOCK.search("а люди умирают в космосе?"))
        self.assertFalse(llm.KID_BLOCK.search("а на Луне есть люди?"))
        self.assertFalse(llm.KID_BLOCK.search("какого цвета Марс"))
        self.assertTrue(llm.KID_BLOCK.search("а у роботов есть кровь?"))
        for text in ("у космонавтов есть кровать?", "кто такие богатыри", "Бог есть?"):
            self.assertEqual(bool(llm.KID_BLOCK.search(text)), text.startswith("Бог"), text)


class SpokenDay(unittest.TestCase):
    def test_days(self):
        from datetime import date
        sat, wed = date(2026, 10, 17), date(2026, 10, 14)
        cases = {
            "напомни в пятницу в 7 утра": (sat, date(2026, 10, 23)),
            "завтра в 9": (sat, date(2026, 10, 18)),
            "послезавтра": (sat, date(2026, 10, 19)),
            "через три дня в 10": (sat, date(2026, 10, 20)),
            "через неделю в 8": (sat, date(2026, 10, 24)),
            "в субботу": (sat, date(2026, 10, 24)),  # в субботу — значит, в следующую
            "в пятницу": (wed, date(2026, 10, 16)),
            "в следующую пятницу": (wed, date(2026, 10, 23)),
            "во вторник": (wed, date(2026, 10, 20)),
        }
        for text, (today, want) in cases.items():
            self.assertEqual(tools.spoken_day(text, today), want, text)
        spans = {"какие дела на следующей неделе": (date(2026, 10, 19), 7), "что на этой неделе": (wed, 5),
                 "планы на выходные": (date(2026, 10, 17), 2)}
        for text, want in spans.items():
            self.assertEqual(tools.spoken_span(text, wed), want, text)
        self.assertEqual(tools.spoken_span("а на выходных?", sat), (sat, 2))
        asks = {("Спутник, доброе утро", False): "briefing", ("Что у меня сегодня?", False): "briefing",
                ("что у меня в пятницу?", False): "calendar", ("какие дела на следующей неделе", False): "calendar",
                ("а на выходных?", True): "calendar", ("а на выходных?", False): None,
                ("напомни завтра про встречу", False): None, ("доброе утро, как спал?", False): None,
                ("какая погода завтра", False): None, ("я завтра занят", False): None}
        for (text, followup), want in asks.items():
            self.assertEqual(tools.agenda_request(text, followup, wed), want, text)
        for text in ("купить средство для посуды в 18:00", "в 5 вечера", "напомни про пятничный отчёт"):
            self.assertIsNone(tools.spoken_day(text, sat), text)


class LoneWord(unittest.TestCase):
    def test_noise_and_replies(self):
        for word in ("Мечта.", "Физ.", "Слизь.", "Камурди.", "Менты."):
            self.assertTrue(main.is_lone_word(word), word)
        for text in ("Да.", "Нет.", "Хочу", "Спасибо.", "Стоп.", "Погода?", "Таймер", "Анекдот!", "Расскажи сказку"):
            self.assertFalse(main.is_lone_word(text), text)


class Commands(unittest.TestCase):
    def setUp(self):
        commands.FILE = Path(_TMP) / "commands-test.json"
        commands.FILE.unlink(missing_ok=True)
        self.planned = [{"say": "Доброе утро."}, {"tool": "set_timer", "args": {"minutes": 25}},
                        {"tool": "computer", "args": {"action": "shutdown", "minutes": 30}},
                        {"tool": "weather", "args": {"city": "Москва"}}]
        self.teacher = commands.Teacher(lambda text: list(self.planned), tools.is_yes)

    def test_teach_list_forget(self):
        t = self.teacher
        self.assertIsNone(t.handle("Какая погода?"))
        self.assertIn("Как назовём", t.handle("Спутник, научись новой команде"))
        self.assertIn("«рабочий режим»", t.handle("Рабочий режим."))
        reply = t.handle("скажи доброе утро, таймер на 25 минут, выключи комп и погода")
        self.assertIn("таймер на 25 мин; выключить компьютер через 30 мин; погода: Москва", reply)
        self.assertIn("Запомнил", t.handle("Да"))
        self.assertEqual(commands.find("рабочий режим, пожалуйста")["name"], "рабочий режим")
        self.assertEqual(commands.find("Давай рабочий режим!")["name"], "рабочий режим")
        self.assertIsNone(commands.find("включи рабочий режим кондиционера"))
        self.assertIn("«рабочий режим»", t.handle("Какие команды ты знаешь?"))
        self.assertIn("Забыл", t.handle("забудь команду рабочий режим"))
        self.assertEqual(commands.load(), [])

    def test_one_phrase_and_cancel(self):
        t = self.teacher
        self.assertIn("Сохранить?", t.handle("Научись: когда я скажу «отбой», скажи спокойной ночи и выключи компьютер"))
        self.assertEqual(t.name, "отбой")
        self.assertIn("не сохраняю", t.handle("Нет"))
        self.assertIsNone(commands.find("отбой"))
        t.handle("научись")
        self.assertIn("отменяю", t.handle("отмена"))
        self.assertEqual(t.stage, "")

    def test_verbatim(self):
        self.assertEqual(commands.verbatim("Бодое утро!", "скажи бодрое утро, поставь таймер"), "Бодрое утро.")
        self.assertEqual(commands.verbatim("Хорошего дня", "открой почту"), "Хорошего дня.")
        self.assertEqual(commands.verbatim("«Работаем двадцать пять минут».", "скажи «Работаем двадцать пять минут» и "
                                           "поставь таймер"), "Работаем двадцать пять минут.")
        # город для погоды — только если его назвали, иначе из настроек при запуске
        self.assertTrue(commands._mentioned("Казань", "скажи погоду в Казани"))
        self.assertFalse(commands._mentioned("Москва", "скажи погоду на сегодня"))

    def test_run_with_confirmation(self):
        brain = llm.Brain(memory.Memory(Path(_TMP) / "commands.db"))
        calls = []

        def call(name, args):
            calls.append(name)
            brain.tools._calling = (name, args)
            if name == "computer":
                return tools._confirm(brain.tools, "shutdown", "30", "Мне выключить компьютер?")
            return "ok"

        brain.tools.call = call
        brain.tools.route("отбой")
        messages = []
        gen = brain._run_command("отбой", self.planned, messages)
        said = []
        try:
            while True:
                said.append(next(gen))
        except StopIteration as stop:
            spoken, ran = stop.value
        self.assertEqual(said, ["Доброе утро."])
        self.assertEqual(calls, ["set_timer", "computer"])  # дальше — только после «да»
        self.assertTrue(ran)
        self.assertEqual(messages[0]["content"], "Доброе утро.")  # модель знает, что это уже сказано
        self.assertEqual(brain.tools.command_rest, ("отбой", self.planned[3:]))
        brain.tools.route("нет")
        self.assertTrue(brain.tools.declined())

        # «да» на вопрос: опасный шаг выполняет код, затем оставшиеся шаги команды; модель только пересказывает
        brain._stream = lambda messages, tools=True: iter([("Готово.", None)])
        calls[:] = []
        list(brain._run_command("отбой", self.planned, []))
        self.assertEqual(list(brain.ask("Да")), ["Готово."])
        self.assertEqual(calls, ["set_timer", "computer", "computer", "weather"])
        self.assertIsNone(brain.tools.command_rest)

        # Выученная команда целиком: фразу говорит код, модель её не повторяет
        commands.add("доброе утро", [{"say": "Доброе утро."}, {"tool": "set_timer", "args": {"minutes": 25}}])
        brain._stream = lambda messages, tools=True: iter([("Доброе утро! Таймер поставлен.", None)])
        self.assertEqual(list(brain.ask("Доброе утро!")), ["Доброе утро.", "Таймер поставлен."])


class Calendar(unittest.TestCase):
    """Повторы, исключения, переносы и отменённые встречи — как их записывает Google-календарь."""
    ICS = r"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
X-WR-TIMEZONE:Europe/Moscow
BEGIN:VEVENT
DTSTART;TZID=Europe/Moscow:20261006T100000
DTEND;TZID=Europe/Moscow:20261006T110000
RRULE:FREQ=WEEKLY;BYDAY=TU,SA
EXDATE;TZID=Europe/Moscow:20261020T100000
SUMMARY:Планёрка
UID:a1
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Europe/Moscow:20261027T150000
DTEND;TZID=Europe/Moscow:20261027T160000
RECURRENCE-ID;TZID=Europe/Moscow:20261027T100000
SUMMARY:Планёрка (перенос)
UID:a1
END:VEVENT
BEGIN:VEVENT
DTSTART:20261017T153000Z
DTEND:20261017T163000Z
SUMMARY:Стоматолог
LOCATION:ул. Ленина\, 5
UID:a2
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261023
DTEND;VALUE=DATE:20261024
SUMMARY:День рождения Маши
UID:a3
END:VEVENT
BEGIN:VEVENT
DTSTART:20261018T090000Z
DTEND:20261018T100000Z
STATUS:CANCELLED
SUMMARY:Отменённая
UID:a4
END:VEVENT
END:VCALENDAR
"""

    def setUp(self):
        from sputnik import agenda, config
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name) / "cal.ics"
        path.write_text(self.ICS.replace("\n", "\r\n"), encoding="utf-8", newline="")
        self.old, config.CALENDAR_URL = config.CALENDAR_URL, str(path)
        agenda._cache.clear()

    def tearDown(self):
        from sputnik import config
        config.CALENDAR_URL = self.old
        self.dir.cleanup()

    def test_events(self):
        from datetime import date, datetime, timezone
        from sputnik import agenda
        found = agenda.events(date(2026, 10, 17), date(2026, 10, 31))
        titles = [(e["start"] if e["all_day"] else e["start"].date(), e["title"]) for e in found]
        # планёрка по вторникам и субботам по Москве; 20.10 исключена, 27.10 перенесена на 15:00, отменённой нет
        msk = [(e["start"].astimezone(timezone.utc).strftime("%d %H:%M"), e["title"]) for e in found if not e["all_day"]]
        self.assertEqual(msk, [("17 07:00", "Планёрка"), ("17 15:30", "Стоматолог"), ("24 07:00", "Планёрка"),
                               ("27 12:00", "Планёрка (перенос)")])
        self.assertIn((date(2026, 10, 23), "День рождения Маши"), titles)
        self.assertEqual(agenda.describe(next(e for e in found if e["all_day"])), "весь день — День рождения Маши")
        self.assertIn("(ул. Ленина, 5)", agenda.describe(found[1]))
        self.assertIsInstance(found[0]["start"], datetime)

    def test_tool(self):
        t = tools.Tools(memory.Memory(Path(_TMP) / "calendar.db"), lambda p: "")
        t.said = "когда день рождения"
        self.assertIn("23.10", t.call("calendar", {"query": "день рождения"}))
        t.said = "что у меня во вторник"  # день из слов, а не из даты модели
        out = t.call("calendar", {"date": "2026-01-01"})
        self.assertNotIn("01.01", out)

    def test_wrong_link(self):
        from sputnik import agenda
        with self.assertRaisesRegex(ValueError, "Секретный адрес"):  # ссылка «поделиться» ведёт на страницу
            agenda._load("https://calendar.google.com/calendar/u/0?cid=YWJj")


def _pdf(text: str) -> bytes:
    """Простейший PDF с одной строкой латиницы (для проверки извлечения текста)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


class Documents(unittest.TestCase):
    def setUp(self):
        import docx

        from sputnik import config, documents
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        (root / "Договоры").mkdir()
        d = docx.Document()
        d.add_paragraph("Договор аренды квартиры. Арендатор платит 30 000 рублей до 5 числа.")
        d.save(root / "Договоры" / "Аренда 2026.docx")
        (root / "заметка.txt").write_bytes("Список покупок: хлеб, молоко".encode("cp1251"))
        (root / "invoice.pdf").write_bytes(_pdf("Invoice 42 total 1500 EUR"))
        (root / ".git").mkdir()
        (root / ".git" / "skip.txt").write_text("договор аренды", encoding="utf-8")
        self.old, config.DOC_DIRS = config.DOC_DIRS, f" {root} ; "
        documents.DB = root / "index.db"
        documents._state.update(at=0.0, running=False)
        documents.refresh()

    def tearDown(self):
        from sputnik import config
        config.DOC_DIRS = self.old
        self.dir.cleanup()

    def test_search(self):
        from sputnik import documents
        found = documents.search("договора аренды")  # другие окончания, слово из названия и из текста
        self.assertEqual([d["name"] for d in found], ["Аренда 2026.docx"])
        self.assertEqual(found[0]["folder"], "Договоры")
        self.assertEqual(documents.search("молоко")[0]["name"], "заметка.txt")  # cp1251
        self.assertEqual(documents.search("invoice total")[0]["name"], "invoice.pdf")
        self.assertEqual(documents.search("кенгуру"), [])

    def test_tool(self):
        t = tools.Tools(memory.Memory(Path(_TMP) / "documents.db"), lambda p: "")
        self.assertIn("1. Аренда 2026.docx", t.call("documents", {"action": "find", "query": "аренда"}))
        out = t.call("documents", {"action": "read", "number": 1})
        self.assertIn("30 000 рублей", out)
        # текст документа — модели, а в журнал и память только заголовок
        brief = tools.shown("documents", {"action": "read", "number": 1}, out)
        self.assertNotIn("рублей", brief)
        self.assertIn("Аренда 2026.docx", brief)

    def test_removed(self):
        from sputnik import documents
        (Path(self.dir.name) / "заметка.txt").unlink()
        documents.refresh()
        self.assertEqual(documents.search("молоко"), [])


class Mail(unittest.TestCase):
    RAW = ("From: =?utf-8?b?0JjQstCw0L0g0J/QtdGC0YDQvtCy?= <ivan@example.ru>\r\n"
           "Subject: =?utf-8?b?0KHRh9GR0YIg0LfQsCDQvtC60YLRj9Cx0YDRjA==?=\r\n"
           "Date: Fri, 16 Oct 2026 10:15:00 +0300\r\nMIME-Version: 1.0\r\n"
           "Content-Type: multipart/alternative; boundary=b\r\n\r\n"
           "--b\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>Оплатите <b>до пятницы</b>.</p>\r\n"
           "--b--\r\n")

    def test_parse(self):
        import email

        from sputnik import mail
        msg = email.message_from_bytes(self.RAW.encode())
        self.assertEqual(mail.sender(msg["From"]), "Иван Петров")
        self.assertEqual(mail._decode(msg["Subject"]), "Счёт за октябрь")
        self.assertIn("Оплатите до пятницы", mail.text_of(msg))  # только HTML — без разметки

    def test_quotes(self):
        from sputnik import mail
        self.assertEqual(mail._strip_quotes("Да, приеду.\n> цитата"), "Да, приеду.")
        self.assertEqual(mail._strip_quotes("Привет.\n\nИван Петров пишет:\n> вопрос"), "Привет.")

    def test_match(self):
        from sputnik import mail
        self.assertTrue(mail._matches("от Ивана", "Иван Петров", "ivan@example.ru", "Счёт"))
        self.assertTrue(mail._matches("счет", "Иван Петров", "", "Счёт за октябрь"))
        self.assertFalse(mail._matches("от Марии", "Иван Петров", "", "Счёт"))

    def test_letters(self):
        """Ответ IMAP-сервера: флаг «прочитано» до письма и после него; новые письма — первыми."""
        from sputnik import config, mail
        head = lambda who, subj, day: (f"From: {who}\r\nSubject: {subj}\r\n"
                                       f"Date: {day} Oct 2026 10:00:00 +0300\r\n\r\n").encode()
        raw = self.RAW.encode()

        class Fake:
            def __init__(self, *a, **k): pass
            def login(self, *a): pass
            def select(self, *a, **k): pass
            def logout(self): pass
            def search(self, charset, what):
                return "OK", [b"1 2" if what == "ALL" else b"2"]
            def fetch(self, ids, what):
                return "OK", [(b"1 (UID 7 FLAGS (\\Seen) BODY[HEADER] {9}", head("Ozon <a@ozon.ru>", "Zakaz", 15)), b")",
                              (b"2 (UID 8 BODY[HEADER] {9}", head("Ivan <i@x.ru>", "Schet", 16)), b" FLAGS ())"]
            def uid(self, cmd, uid, what):
                return "OK", [(b"1 (UID 8 BODY[] {9}", raw), b")"]

        old = (mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, mail.password)
        mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, mail.password = Fake, "me@yandex.ru", lambda: "x"
        try:
            found = mail.letters()
            self.assertEqual([(x["uid"], x["unread"]) for x in found], [("8", True), ("7", False)])
            self.assertEqual(mail.letters("от Озона")[0]["uid"], "7")
            head_, text = mail.body("8")
            self.assertEqual(head_["from"], "Иван Петров")
            self.assertIn("до пятницы", text)
            self.assertEqual(mail._server(), "imap.yandex.ru")
        finally:
            mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, mail.password = old

    def test_server(self):
        """Свой домен: сервер из настроек; не нашёлся — подсказка вписать сервер."""
        import socket
        from sputnik import config, mail

        def missing(*a, **k):
            raise socket.gaierror(-2, "Name or service not known")

        old = (mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, config.MAIL_SERVER)
        mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, config.MAIL_SERVER = missing, "me@chebnet.com", ""
        try:
            self.assertEqual(mail._server(), "imap.chebnet.com")
            self.assertIn("imap.chebnet.com", mail.check())
            self.assertIn("впишите сервер IMAP", mail.last_status)
            config.MAIL_SERVER = " imap.yandex.ru "
            self.assertEqual(mail._server(), "imap.yandex.ru")
        finally:
            mail.imaplib.IMAP4_SSL, config.MAIL_ADDRESS, config.MAIL_SERVER = old

    def test_not_connected(self):
        from sputnik import config
        old, config.MAIL_ADDRESS = config.MAIL_ADDRESS, ""
        try:
            t = tools.Tools(memory.Memory(Path(_TMP) / "mail.db"), lambda p: "")
            self.assertIn("не подключена", t.call("mail", {"action": "list", "unread": True}))
        finally:
            config.MAIL_ADDRESS = old


class FilesRequest(unittest.TestCase):
    def test_requests(self):
        """Что сделает код, если модель отказалась отвечать о документах или почте без инструмента."""
        cases = {
            "Найди резюме": ("documents", {"action": "find", "query": "резюме"}),
            "Что в инструкции к роутеру?": ("documents", {"action": "read", "query": "инструкции роутеру",
                                                           "question": "Что в инструкции к роутеру?"}),
            "Было что-нибудь от Озона?": ("mail", {"action": "list", "unread": False, "query": "озона"}),
            "Есть новые письма?": ("mail", {"action": "list", "unread": True}),
            "Удали письмо от Озона": None,  # менять почту Спутник не умеет — отказ модели верный
            "Отправь Ивану письмо": None,
        }
        for text, want in cases.items():
            self.assertEqual(tools.files_request(text), want, text)


class Budget(unittest.TestCase):
    def test_attach_all_fits(self):
        """Все группы не влезают: подключаются по важности, пока хватает места."""
        t = tools.Tools(memory.Memory(Path(_TMP) / "budget.db"), lambda p: "")
        t.route("найди договор")
        t.attach_all(1500)
        self.assertIn("documents", t.active)  # группа из слов фразы остаётся
        self.assertLessEqual(tools.schema_tokens(t.schemas), 1500 + 400)
        self.assertNotEqual(t.active, set(tools.GROUPS))
        t.attach_all()
        self.assertEqual(t.active, set(tools.GROUPS))


class EchoVoice(unittest.TestCase):
    """Эхо, распознанное другими словами, узнаётся по голосу Спутника; один отпечаток на фразу."""

    def test_echo_voice(self):
        import numpy as np
        from sputnik import main, voiceid

        calls = []
        vid = voiceid.VoiceID.__new__(voiceid.VoiceID)
        vid._last, vid._own, vid.meta = (None, None), [], {}
        vid.owner = np.array([1.0, 0.0])

        def embed(audio, rate=16000):
            calls.append(len(audio))
            v = np.array([audio[0], audio[1]], dtype=float)
            return v / np.linalg.norm(v)

        vid.embed = embed
        sputnik = main.Assistant.__new__(main.Assistant)
        sputnik.voiceid = None
        phrase = lambda x, y: np.concatenate([[x, y], np.zeros(32000)]).astype(np.float32)  # noqa: E731
        self.assertFalse(sputnik.is_echo_voice(phrase(0, 1)))  # без узнавания голоса — по словам, как раньше
        sputnik.voiceid = vid
        self.assertFalse(sputnik.is_echo_voice(phrase(0, 1)))  # Спутник ещё ничего не сказал
        vid.learn_own(phrase(0, 1), 16000)
        echo = phrase(0.2, 1)
        self.assertTrue(sputnik.is_echo_voice(echo))
        self.assertFalse(sputnik.is_echo_voice(phrase(1, 0.2)))  # голос владельца
        calls.clear()
        sputnik.is_echo_voice(echo)
        vid.similarity(echo)
        self.assertEqual(len(calls), 1)
        self.assertIsNone(vid.own_similarity(np.zeros(8000, dtype=np.float32)))  # короткая фраза


if __name__ == "__main__":
    unittest.main()
