"""Спутник: микрофон → GigaAM → Ollama → CosyVoice 3 → динамик."""

import argparse
import os
import queue
import re
import sys
import threading
import time
from difflib import SequenceMatcher

from . import commands, config, skills
from .tools import groups_for
from .wake import find_request, looks_unfinished


LOG_HOOKS: list = []  # окно приложения подписывается на системные сообщения


def log(who: str, text: str):
    print(f"[{time.strftime('%H:%M:%S')}] {who}: {text}", flush=True)
    for hook in LOG_HOOKS:
        hook(who, text)


_PUNCT = re.compile(r"[^\w\s-]+")


def _norm(text: str) -> str:
    return " ".join(_PUNCT.sub(" ", text.lower().replace("ё", "е")).split())


_POLITE = {"спасибо", "сэр", "ладно", "ну", "всего", "доброго", config.WAKE_WORD}


# Слова, которые можно добавить к прощанию: «всё, давай пока», «ну всё, отбой тогда».
_BYE_FILLER = _POLITE | {"давай", "так", "тогда", "ок", "окей", "ага"}
_BYE_PHRASES = sorted((p.split() for p in config.DIALOG_END), key=len, reverse=True)


# «Заверши диалог», «давай закончим разговор», «конец связи» — в любой форме глагола
_END_TALK = re.compile(r"(?:(?:заверш|законч|прекрат|прерв|останов)\w* (?:наш |этот )?(?:разговор|диалог|беседу|общение)"
                       r"|(?:разговор|диалог) (?:заверш|законч|окончен)\w*|конец (?:разговора|диалога|связи))")


def is_goodbye(text: str) -> bool:
    """«Спасибо, всё», «Всё, отбой», «Давай пока!» — да; «Пока не надо», «Всё хорошо», «Это всё?» — нет.
    Фраза целиком должна состоять из прощаний и слов-связок, и хотя бы одно прощание в ней есть."""
    if text.rstrip().endswith("?"):
        return False
    words = _norm(text).split()
    if _END_TALK.fullmatch(" ".join(w for w in words if w not in _BYE_FILLER | {"все"})):
        return True
    found, i = False, 0
    while i < len(words):
        phrase = next((p for p in _BYE_PHRASES if words[i:i + len(p)] == p), None)
        if phrase:
            found, i = True, i + len(phrase)
        elif words[i] in _BYE_FILLER:
            i += 1
        else:
            return False
    return found


def is_reset(text: str) -> bool:
    """Начать разговор заново. Только точные фразы: «забудь, что я…» — это уже про долговременную память."""
    return _norm(text) in config.DIALOG_RESET


def is_stop(text: str) -> bool:
    """«Стоп», «хватит», «подожди, Спутник» — перебили, чтобы Спутник замолчал. Короткая фраза со
    стоп-словом тоже считается: имя в ней распознаётся с ошибками («Фотник, стоп»)."""
    words = [w for w in _norm(text).split() if w not in _POLITE]
    return " ".join(words) in config.STOP_PHRASES or (len(words) <= 3 and bool(set(words) & config.STOP_WORDS))


_STOP_GLUE = {"все", "хорошо", "понятно", "пауза"}


def is_stop_end(text: str) -> bool:
    """«Стоп», «хватит», «всё, стоп», «тихо, пауза, стоп» — закончить разговор. Только «подожди», «тихо»,
    «понял» — просьба подождать; «стой, а сколько…» — уже новый вопрос."""
    words = [w for w in _norm(text).split() if w not in _POLITE]
    return (bool(set(words) & (config.STOP_WORDS - config.STOP_WAIT))
            and all(w in config.STOP_WORDS | config.STOP_WAIT | _STOP_GLUE for w in words))


def is_dictation_end(text: str) -> bool:
    words = [w for w in _norm(text).split() if w not in _POLITE]
    return " ".join(words) in config.DICTATION_END


def split_dictation_end(text: str) -> tuple[str, bool]:
    """«Привет, мой друг. Конец диктовки.» → («Привет, мой друг.», True): конец, сказанный той же фразой."""
    for phrase in sorted(config.DICTATION_END, key=len, reverse=True):
        if " " not in phrase:
            continue  # одно слово («стоп») в конце фразы может быть частью текста
        pattern = r"[\s,.!?-]*".join(map(re.escape, phrase.split()))
        m = re.search(rf"[\s,-]*\b{pattern}[\s.!?]*$", text.replace("ё", "е"), re.I)
        if m:
            return text[:m.start()].rstrip(" ,-"), True
    return text, False


def is_filler(text: str) -> bool:
    return _norm(text) in config.FILLERS


def is_lone_word(text: str) -> bool:
    """Одно слово, которое само по себе ни ответ, ни просьба: скорее обрывок шума («Мечта.», «Физ.»)."""
    words = _norm(text).split()
    return len(words) == 1 and words[0] not in config.SHORT_REPLIES and not groups_for(words[0])


def _free_gpu():
    """Отдать видеопамять выгруженного голоса, прежде чем грузить новый."""
    import gc

    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


class NoUI:
    """Без окна события никуда не идут."""

    def emit(self, kind: str, **data):
        pass


def _known(w: str, said) -> bool:
    """Слово w есть среди сказанного said: то же или почти то же (распознавание эха неточное), либо
    конец длинного слова — подавление эха съедает начало, и от «аплодисменты» остаётся «менты»."""
    return w in said or len(w) >= 4 and any(
        abs(len(w) - len(s)) <= 2 and SequenceMatcher(None, w, s).ratio() >= 0.8 or
        len(s) > len(w) and SequenceMatcher(None, w, s[-len(w):]).ratio() >= 0.8 for s in said)


class Assistant:
    def __init__(self, speak: bool = True, ui=None):
        from . import documents
        from .llm import Brain
        from .memory import Memory

        documents.refresh_soon()  # указатель документов собирается в фоне, пока грузятся модели

        self.ui = ui or NoUI()
        self.muted = False  # кнопка микрофона в окне: фразы не распознаются
        self.memory = Memory()
        self.brain = Brain(self.memory)
        self.guest_brain = Brain(self.memory, guest=True)  # чужой голос: без памяти о владельце
        if ui:
            self.brain.on_emotion = self.guest_brain.on_emotion = self._show_emotion
        self.voiceid = None  # узнавание голоса владельца — загружается вместе с микрофоном
        self.speaker_who = "owner"  # с кем сейчас разговор: owner | guest
        self.owner_confirmed = False  # владелец нажал на метку «Гость» в окне — до конца разговора это он
        self.guest_heard: list[str] = []  # что спрашивал гость — расскажем владельцу
        self._enroll = threading.Event()  # из окна попросили записать образец голоса
        self._enroll_cancel = threading.Event()
        self._enrolling = threading.Event()  # идёт запись образца: напоминания ждут
        # Реплика из окна и реплика голосом обрабатываются по очереди.
        self._turn_lock = threading.Lock()
        self.voice = self.speaker = None
        from .audio import EchoCancel

        self.echo = EchoCancel()  # запускается вместе с голосом
        # Говорить может и ответ, и сработавшее напоминание из фонового потока — по очереди.
        self._speak_lock = threading.RLock()
        self._spoke_until = 0.0  # когда Спутник последний раз закончил говорить (time.monotonic)
        self._interrupted = threading.Event()  # пользователь перебил: замолчать и не дописывать ответ
        self._speaking = False  # прямо сейчас играет звук
        self._turn_text, self._turn_played = "", False  # текущий запрос и успел ли Спутник что-то сказать
        self._spoken: list[tuple[float, str]] = []  # что Спутник говорил недавно — чтобы узнать своё эхо
        self.dialog_until = 0.0  # до какого момента идёт разговор; 0 — разговора нет
        self.always_listen = False  # реагировать на любую речь, без обращения по имени
        self.lesson = None  # открытый в окне урок (sputnik/lesson.py)
        if speak:
            from .audio import Speaker
            from .tts import Voice

            log("система", f"загружаю голос ({config.TTS_ENGINE})…")
            try:
                self.voice = Voice()
            except Exception as e:
                if config.TTS_ENGINE == "piper":
                    raise
                log("система", f"голос {config.TTS_ENGINE} не загрузился ({e}) — переключаюсь на piper")
                config.TTS_ENGINE = "piper"
                self.voice = Voice()
            if config.TTS_ENGINE == "clone" and not self._clone_fast_enough():
                from . import settings

                log("система", "клон голоса на этом компьютере слишком медленный для разговора — "
                               "перехожу на Piper (вернуть клон можно в настройках)")
                settings.save({"tts": "piper"})
                config.TTS_ENGINE = "piper"
                self.voice = None
                _free_gpu()
                self.voice = Voice()
            from .audio import EC_SINK

            if self.echo.start():
                log("система", "подавление эха включено — Спутника можно перебивать голосом")
            else:
                log("система", "подавление эха не запустилось — перебивать можно кнопкой или Esc")
            self.speaker = Speaker(target=EC_SINK if self.echo.active else None)
        log("система", f"загружаю {config.LLM_MODEL} в видеопамять…")
        self.brain.warmup()
        threading.Thread(target=self._reminder_loop, daemon=True).start()

    def _clone_fast_enough(self) -> bool:
        """Без NVIDIA (Mac, процессор) клон может не успевать: фраза синтезируется дольше, чем звучит.
        Проверяем на фразе средней длины; с видеокартой NVIDIA не проверяем — там запас большой."""
        try:
            import torch

            if torch.cuda.is_available():
                return True
        except ImportError:
            return False
        t = time.monotonic()
        audio = self.voice._engine("Проверяю, успеваю ли я говорить без пауз между фразами.")
        spent, length = time.monotonic() - t, len(audio) / self.voice.rate
        log("система", f"клон голоса: {spent:.1f} с на {length:.1f} с речи")
        return spent < length * 0.9

    def _show_emotion(self, emotion: str):
        log("лицо", emotion)
        self.ui.emit("emotion", emotion=emotion)

    def is_echo(self, heard: str) -> bool:
        """Услышанное — это эхо собственных слов Спутника (подавление эха пропускает начало фраз)
        или шум без слов. Сравниваем слова с тем, что он говорил последние 20 секунд."""
        words = [w for w in _norm(heard).split() if len(w) > 1]
        if not words:
            return True
        said = {w for _, text in self._spoken for w in _norm(text).split()}

        hits = sum(_known(w, said) for w in words)
        return hits == len(words) if len(words) <= 2 else hits > len(words) / 2

    def is_echo_tail(self, heard: str) -> bool:
        """Услышанное — конец последней фразы Спутника: эхо последних слов доходит до микрофона
        с опозданием. Сравниваем только с концом фразы — те же слова, сказанные раньше, могут быть
        ответом человека («…как она ожила, вдруг сама?» — «Она сама ожила»)."""
        words = [w for w in _norm(heard).split() if len(w) > 1]
        if not words:
            return True
        if not self._spoken:
            return False
        said = _norm(self._spoken[-1][1]).split()[-8:]
        hits = sum(_known(w, said) for w in words)
        return hits == len(words) if len(words) <= 2 else hits >= len(words) * 0.8

    def is_echo_voice(self, audio) -> bool:
        """Фраза сказана голосом Спутника, а не владельца: его эхо, распознанное другими словами."""
        if not self.voiceid:
            return False
        own = self.voiceid.own_similarity(audio)
        if own is None:
            return False
        owner = self.voiceid.similarity(audio)
        echo = own >= config.ECHO_VOICE_MIN and (owner is None or own > owner)
        log("голос", f"{'эхо' if echo else 'не эхо'}: на Спутника {own:.2f}"
                     + (f", на владельца {owner:.2f}" if owner is not None else ""))
        return echo

    def busy(self) -> bool:
        """Спутник отвечает (думает или говорит) либо объявляет напоминание."""
        return self._turn_lock.locked() or self._speaking

    def interrupt(self):
        """Перебить: замолчать сразу и бросить недосказанный ответ (Esc или кнопка в окне, голос)."""
        self._interrupted.set()
        if self.speaker:
            self.speaker.cut()
        self.ui.emit("hush")
        log("система", "перебили — замолкаю")

    def _play(self, audio, text: str = ""):
        if self._interrupted.is_set():
            return
        with self._speak_lock:
            if not isinstance(self.ui, NoUI):
                from .lipsync import FPS, mouth_frames

                self.ui.emit("state", state="speaking")
                self.ui.emit("say", text=text, fps=FPS, frames=mouth_frames(audio, self.voice.rate),
                             delay=config.LIP_DELAY)
            self._speaking, self._turn_played = True, True
            now = time.monotonic()
            self._spoken = [(t, x) for t, x in self._spoken if now - t < 20] + [(now, text)]
            if self.voiceid:
                threading.Thread(target=self.voiceid.learn_own, args=(audio, self.voice.rate), daemon=True).start()
            try:
                self.speaker.play(audio, self.voice.rate)
            finally:
                self._speaking = False
            self._spoke_until = time.monotonic()

    def say(self, text: str):
        log(config.NAME, text)
        if self.voice:
            audio = self.voice.synth(text)
            if audio is not None:
                self._play(audio, text)
                return
        self.ui.emit("say", text=text)

    # --- таймеры и напоминания ---

    def _reminder_loop(self):
        while True:
            # голос Спутника не должен попасть в образец голоса владельца; на уроке напоминания ждут конца урока
            if self._enrolling.is_set() or self.lesson and self.lesson.running:
                time.sleep(1)
                continue
            for rid, kind, text, due in self.memory.reminders(due_before=time.time()):
                if self.memory.finish_reminder(rid):
                    try:
                        self._announce(kind, text, due)
                    except Exception as e:  # сбой объявления не должен останавливать остальные напоминания
                        log("система", f"не удалось объявить напоминание: {e}")
            time.sleep(1)

    def _announce(self, kind: str, text: str, due: float):
        if time.time() - due > 120:  # сработало, пока программа была выключена
            phrase = config.phrase("missed", text)
        elif kind == "timer":
            phrase = config.phrase("timer", text)
        else:
            phrase = config.phrase("reminder", text)
        self.ui.emit("notice", text=phrase)
        with self._speak_lock:
            self._interrupted.clear()
            if self.voice:
                from .audio import alarm_sound

                self.speaker.play(*alarm_sound())
            self.say(phrase)
            self.ui.emit("state", state="dialog")
        self.brain.add_assistant(phrase)  # чтобы «отложи на десять минут» было понятно, о чём речь
        self.dialog_until = time.monotonic() + config.DIALOG_S  # ответить можно без обращения

    def respond(self, text: str, guest: bool = False, brain=None) -> str:
        """Ответить и вернуть текст ответа. LLM генерирует предложения, следующее синтезируется,
        пока играет текущее. guest — говорит не владелец (см. sputnik/voiceid.py); brain — свой мозг
        (детский режим урока)."""
        self._interrupted.clear()
        self._turn_text, self._turn_played = text, False
        brain = brain or (self.guest_brain if guest else self.brain)
        self.ui.emit("user", text=text, guest=guest or brain.guest)
        self.ui.emit("state", state="thinking")
        if brain.kid:  # на уроке — только модель в детском режиме, без команд и навыков взрослого Спутника
            pass
        elif is_reset(text):
            brain.reset()
            answer = config.phrase("reset")
            self.say(answer)
            return answer
        elif answer := skills.handle(text):
            brain.remember(text, answer)
            self.say(answer)
            return answer

        started = time.monotonic()
        said: list[str] = []
        if not self.voice:
            for sentence in brain.ask(text):
                if self._interrupted.is_set():
                    break
                log(config.NAME, sentence)
                said.append(sentence)
                self.ui.emit("say", text=sentence)
            return " ".join(said)

        audio_q: queue.Queue = queue.Queue(maxsize=3)

        def speak(chunk: str):
            try:
                audio = self.voice.synth(chunk)
            except Exception as e:  # не роняем ответ из-за одной фразы
                log("система", f"TTS не справился с фразой: {e}")
                return
            if audio is not None:
                audio_q.put((audio, chunk))

        def produce():
            answer = brain.ask(text)
            try:
                pending, spoken = "", False
                for sentence in answer:
                    if self._interrupted.is_set():
                        pending = ""
                        break
                    log(config.NAME, sentence)
                    said.append(sentence)
                    sentence = f"{pending} {sentence}".strip()
                    if len(sentence) < self.voice.min_chunk:
                        pending = sentence  # слишком коротко для синтеза — ждём следующее предложение
                        continue
                    pending = ""
                    for chunk in self.voice.chunks(sentence, first=not spoken):
                        speak(chunk)
                        spoken = True
                if pending:
                    speak(pending)
            except Exception as e:
                log("система", f"ошибка LLM: {e}")
                speak(config.phrase("brain_down"))
            finally:
                answer.close()  # перебили — генерация останавливается, в историю идёт сказанное
                audio_q.put(None)

        threading.Thread(target=produce, daemon=True).start()
        first = True
        with self._speak_lock:  # напоминание не должно вклиниться посреди ответа
            while (item := audio_q.get()) is not None:
                if first:
                    log("система", f"до первого звука {time.monotonic() - started:.1f} с")
                    first = False
                self._play(*item)
        return " ".join(said)

    def _dictate(self, text: str, addressed: bool, request: str, audio) -> bool:
        """Диктовка: напечатать фразу в активное окно. False — фраза не для диктовки, а Спутнику."""
        tools = self.brain.tools
        said = text
        text, ends = split_dictation_end(text)
        if text and ends and not addressed:
            self._type_dictated(text, audio)  # «…текст. Конец диктовки» — текст печатаем, потом выходим
        if ends or is_dictation_end(request):
            tools.dictating = False
            log("система", "диктовка окончена")
            if not (text and not addressed):
                self.ui.emit("user", text=said)
            self.say("Диктовка окончена.")
            self.dialog_until = time.monotonic() + config.DIALOG_S
            return True
        if addressed:  # «Спутник, …» — уже не диктовка, а просьба
            tools.dictating = False
            log("система", "диктовка окончена: обращение по имени")
            return False
        if is_filler(text):
            log("фон", f"{text}  (междометие — не печатаю)")
            return True
        self._type_dictated(text, audio)
        return True

    def _type_dictated(self, text: str, audio):
        from .tools import type_text

        tools = self.brain.tools
        if self._who(audio) == "guest":
            log("фон", f"{text}  (чужой голос — не печатаю)")
            return
        newline = _norm(text) in config.DICTATION_NEWLINE
        piece = "\n" if newline else (" " if tools.typed else "") + text
        try:
            where = type_text(piece, tools.dictation_window)
        except Exception as e:
            tools.dictating = False
            log("система", f"диктовка остановлена: {e}")
            self.say(f"Не получается печатать: {e}.")
            return
        tools.typed = 0 if newline else tools.typed + 1
        log("диктовка", f"{'(новая строка)' if newline else text}  → {where}")
        self.ui.emit("user", text=text)
        self.ui.emit("state", state="dialog")
        self.dialog_until = time.monotonic() + config.DICTATION_S

    def respond_typed(self, text: str):
        """Сообщение из окна приложения: отвечаем и продолжаем разговор без обращения по имени."""
        with self._turn_lock:
            log("Вы", f"{text}  (написано)")
            if is_goodbye(text) and not commands.find(text):
                self.ui.emit("user", text=text)
                self._end_dialog("прощание")
                return
            self.respond(text)
            self.dialog_until = time.monotonic() + config.DIALOG_S
            self.ui.emit("state", state="dialog")

    # --- настройки из окна ---

    def update_settings(self, changes: dict):
        """Применить изменённые настройки. Модель и голос перезагружаются; остальное действует сразу."""
        from . import settings

        old_model, old_tts = config.LLM_MODEL, config.TTS_ENGINE
        settings.apply(changes)
        if "doc_dirs" in changes:  # другие папки — перечитать документы сейчас, а не к первому вопросу
            from . import documents

            documents.refresh_soon(force=True)
        if "always_listen" in changes:
            self.always_listen = bool(changes["always_listen"])
        if config.LLM_MODEL != old_model:
            with self._turn_lock:
                log("система", f"переключаю мозг: {old_model} → {config.LLM_MODEL}…")
                self.ui.emit("state", state="loading")
                try:
                    self.brain.unload(old_model)
                    self.brain.warmup()
                    log("система", f"мозг готов: {config.LLM_MODEL}")
                except Exception as e:
                    log("система", f"модель {config.LLM_MODEL} не загрузилась ({e}) — возвращаю {old_model}")
                    config.LLM_MODEL = old_model
                    settings.save({"model": old_model})
                    self.brain.warmup()
                self.ui.emit("state", state="idle")
        if config.TTS_ENGINE != old_tts and self.voice:
            with self._turn_lock, self._speak_lock:
                log("система", f"переключаю голос: {old_tts} → {config.TTS_ENGINE}…")
                self.ui.emit("state", state="loading")
                from .tts import Voice

                self.voice = None
                _free_gpu()
                try:
                    self.voice = Voice()
                    log("система", "голос готов")
                except Exception as e:
                    log("система", f"голос {config.TTS_ENGINE} не загрузился ({e}) — возвращаю {old_tts}")
                    config.TTS_ENGINE = old_tts
                    settings.save({"tts": old_tts})
                    self.voice = Voice()
                self.ui.emit("state", state="idle")

    def set_muted(self, muted: bool):
        self.muted = muted
        log("система", "микрофон выключен" if muted else "микрофон включён")
        self.ui.emit("muted", muted=muted)

    def _end_dialog(self, reason: str, quiet: bool = False):
        self._interrupted.clear()
        if not quiet:
            self.say(config.phrase("bye"))
        log("система", f"разговор окончен ({reason})")
        self.dialog_until = 0.0
        self.brain.end_dialog()
        self.guest_brain.end_dialog()
        self.ui.emit("state", state="idle")

    # --- урок ---

    def open_lesson(self, name: str):
        """Открыть урок в окне: можно листать шаги, слушать и готовить фразы. Идёт он после start_lesson."""
        from . import lesson

        script = lesson.load(name)
        self.close_lesson()
        self.lesson = lesson.Lesson(self, script)
        self.lesson.emit()
        return self.lesson

    def start_lesson(self, rehearsal: bool):
        if not self.lesson:
            return
        self.interrupt()
        self.dialog_until = 0.0
        self.brain.end_dialog()
        self.guest_brain.end_dialog()
        self.lesson.start(rehearsal)

    def close_lesson(self):
        if self.lesson:
            self.lesson.close()
            self.lesson.kid_brain.end_dialog()
            self.lesson = None
            self.ui.emit("lesson", open=False, running=False)

    def close(self):
        log("система", "сохраняю память…")
        self.brain.end_dialog(wait=30)  # зависшая Ollama не должна держать выход
        self.echo.stop()

    # --- режимы работы ---

    def run_text(self):
        log("система", "текстовый режим, пишите сообщения (Ctrl+C — выход)")
        while True:
            try:
                text = input("> ").strip()
            except EOFError:
                return
            if text:
                self.respond(text)

    # --- узнавание голоса ---

    def _who(self, audio) -> str:
        """Кто говорит: owner или guest. Без образца голоса — всегда владелец."""
        if not (config.VOICE_ID and self.voiceid and self.voiceid.owner is not None):
            return "owner"
        if self.owner_confirmed and time.monotonic() < self.dialog_until:
            return "owner"
        self.owner_confirmed = False
        who, sim = self.voiceid.classify(audio)
        sim_text = f"{sim:.2f}" if sim is not None else "фраза короткая"
        if who is None:  # не уверен — продолжаем разговор с тем же, с кем он идёт
            who = self.speaker_who if time.monotonic() < self.dialog_until else "owner"
            log("голос", f"{'владелец' if who == 'owner' else 'гость'}? ({sim_text}, как в разговоре)")
        else:
            log("голос", f"{'владелец' if who == 'owner' else 'гость'} ({sim_text})")
        if who != self.speaker_who:
            self.speaker_who = who
            self.ui.emit("guest", on=who == "guest")
            if who == "guest":
                self.ui.emit("notice", text="Говорит не владелец — гостевой режим: личное скрыто")
        return who

    def confirm_owner(self):
        """Из окна: «это я» — владелец за компьютером. Голосом так нельзя: гость сказал бы то же самое."""
        self.owner_confirmed = True
        self.speaker_who = "owner"
        self.dialog_until = max(self.dialog_until, time.monotonic() + config.DIALOG_S)
        self.guest_heard.clear()
        self.guest_brain.end_dialog()
        self.ui.emit("guest", on=False)
        log("голос", "владелец подтвердил себя в окне — до конца разговора это он")

    def _report_guest(self):
        """Владелец вернулся: рассказать, что спрашивал гость."""
        if not self.guest_heard:
            return
        def short(q: str) -> str:
            words = q.rstrip(".!?…").split()
            return " ".join(words[:8]) + ("…" if len(words) > 8 else "")

        asked = ", ".join(f"«{short(q)}»" for q in self.guest_heard[-3:])
        if len(self.guest_heard) > 3:
            asked += f" и ещё {len(self.guest_heard) - 3}"
        self.guest_heard.clear()
        self.guest_brain.end_dialog()
        phrase = config.phrase("guest_report", asked)
        self.say(phrase)
        self.brain.add_assistant(phrase)

    ENROLL_PHRASES = (
        "Спутник, какая сегодня погода у меня в городе?",
        "Напомни мне завтра в девять утра позвонить на работу.",
        "Съешь же ещё этих мягких французских булок да выпей чаю.",
        "Расскажи что-нибудь интересное про космос и далёкие звёзды.",
        "Я хочу, чтобы ты узнавал мой голос среди других людей.",
    )

    def start_enroll(self):
        self._enroll_cancel.clear()
        self._enroll.set()

    def cancel_enroll(self):
        self._enroll_cancel.set()

    def _run_enroll(self, listener, recognizer):
        """Записать образец голоса: владелец читает фразы с экрана, по одной."""
        self._enrolling.set()
        try:
            self._record_enroll(listener, recognizer)
        finally:
            self._enrolling.clear()

    def _record_enroll(self, listener, recognizer):
        from .voiceid import VoiceID

        self._enroll.clear()
        total = len(self.ENROLL_PHRASES)
        phrases = []
        self.ui.emit("state", state="listening")
        for step, phrase in enumerate(self.ENROLL_PHRASES, 1):
            while True:
                self.ui.emit("enroll", status="listen", step=step, total=total, phrase=phrase)
                audio = None
                while audio is None and not self._enroll_cancel.is_set():
                    audio = listener.listen(timeout=1.0)
                if self._enroll_cancel.is_set():
                    self.ui.emit("enroll", status="cancel")
                    log("система", "запись образца голоса отменена")
                    return
                text = recognizer(audio)
                if len(audio) >= 1.5 * config.MIC_RATE and len(_norm(text).split()) >= 4:
                    phrases.append(audio)
                    break
                self.ui.emit("enroll", status="retry", step=step, total=total, phrase=phrase, heard=text)
                time.sleep(1.2)
        if self.voiceid is None:
            self.voiceid = VoiceID()
        meta = self.voiceid.enroll(phrases)
        log("система", f"образец голоса записан: похожесть фраз {', '.join(f'{x:.2f}' for x in meta['scores'])}; "
                        f"порог владельца {meta['owner_min']:.2f}")
        self.ui.emit("enroll", status="done", **meta)
        self.speaker_who = "owner"

    def forget_voice(self):
        if self.voiceid:
            self.voiceid.forget()
        log("система", "образец голоса удалён — узнавание выключено")

    def voice_status(self) -> dict:
        vid = self.voiceid
        if vid is None or vid.owner is None:
            return {"enrolled": False, "available": vid is not None}
        return {"enrolled": True, "available": True, "date": vid.meta.get("date", ""),
                "owner_min": vid.owner_min}

    def run_voice(self, always_listen: bool):
        from .audio import EC_SOURCE, Microphone
        from .stt import PhraseListener, Recognizer

        self.always_listen = always_listen
        log("система", "загружаю распознавание речи (GigaAM v3)…")
        recognizer = Recognizer()
        mic = Microphone(rate=config.MIC_RATE, target=EC_SOURCE if self.echo.active else None)
        listener = PhraseListener(mic)
        try:
            from .voiceid import VoiceID

            self.voiceid = VoiceID()
            if self.voiceid.owner is not None:
                log("система", "узнаю голос владельца — с чужими говорю в гостевом режиме")
        except Exception as e:
            log("система", f"узнавание голоса недоступно: {e}")

        hint = "просто говорите" if self.always_listen else f"обратитесь по имени: «{config.NAME}, …»"
        self.ui.emit("state", state="dialog" if self.always_listen else "idle")
        self.say(config.phrase("greeting"))
        log("система", f"слушаю — {hint} (Ctrl+C — выход)")
        mic.clear()

        heard: dict = {}  # распознанное при проверке паузы, чтобы не распознавать ту же фразу дважды
        turn: dict = {"asked": False, "worker": None, "glue": "", "busy_start": False, "who": "owner"}

        def is_complete(audio) -> bool:
            heard["len"], heard["text"] = len(audio), recognizer(audio)
            if looks_unfinished(heard["text"]):
                log("фон", f"{heard['text']}  (пауза посреди фразы — жду продолжения)")
                return False
            return True

        def can_barge() -> bool:
            return config.BARGE in ("name", "any") and self.echo.active

        def accept_barge(audio) -> bool:
            """Перебивают ли Спутника: начало речи распознаём сразу, своё эхо и шум пропускаем."""
            if not can_barge() or self.muted:
                return True  # решит on_speech: без перебивания такая фраза всё равно отбрасывается
            heard = recognizer(audio)
            if config.BARGE == "name":
                # только по имени или стоп-слову: эхо собственной речи их почти никогда не содержит
                if not (find_request(heard)[0] or is_stop(heard)) or self.is_echo(heard):
                    if heard:
                        log("фон", f"{heard}  (не обращение или эхо — не перебиваю)")
                    return False
            elif self.is_echo(heard):
                log("фон", f"{heard or '(шум)'}  (эхо своей речи — не перебиваю)")
                return False
            return True

        def on_speech():
            turn["busy_start"] = busy = self.busy()
            if self.muted or (busy and not can_barge()):
                return
            if busy:
                # Перебили, пока Спутник ещё думал и не сказал ни звука, — это продолжение запроса.
                if not self._turn_played and self._turn_text:
                    turn["glue"] = self._turn_text
                self.interrupt()
            self.ui.emit("state", state="listening")

        def answer(text: str, request: str, who: str):
            try:
                _answer(text, request, who)
            except Exception as e:  # сбой синтеза или звука — сообщаем и слушаем дальше
                log("система", f"не получилось ответить: {e}")
                self.ui.emit("state", state="dialog")

        def _answer(text: str, request: str, who: str):
            guest = who == "guest"
            with self._turn_lock:
                if not guest:
                    self._report_guest()
                elif request:
                    self.guest_heard.append(request)
                # Выученная команда владельца важнее прощания: её могли назвать «отбой»
                if request and is_goodbye(request) and (guest or not commands.find(request)):
                    self.ui.emit("user", text=text, guest=guest)
                    self._end_dialog("прощание")
                    turn["asked"] = False
                    return
                reply = self.respond(request, guest=guest) if request else ""
                if not request:
                    self.ui.emit("user", text=text, guest=guest)
                    self.say(config.phrase("listening"))
            turn["asked"] = reply.rstrip().endswith("?")
            self.dialog_until = time.monotonic() + (config.DICTATION_S if self.brain.tools.dictating
                                                    else config.DIALOG_S)

        while True:
            if self.lesson and self.lesson.running:
                # Урок: микрофон пишет, только пока ведущий держит пробел, — ответ выбирает сценарий
                if turn["worker"]:
                    turn["worker"].join()
                self.lesson.run_mic(mic, recognizer)
                mic.clear()
                continue
            if self._enroll.is_set():
                if turn["worker"]:
                    turn["worker"].join()
                self._run_enroll(listener, recognizer)
                mic.clear()
                continue
            in_dialog = self.always_listen or time.monotonic() < self.dialog_until
            if not self.busy():
                self.ui.emit("state", state="dialog" if in_dialog else "idle")
            # Ждём речь короткими отрезками: разговор может начаться или продлиться из окна приложения.
            # Пока Спутник говорит, слушаем строже: перебивает только устойчивая речь.
            audio = listener.listen(timeout=1.0, on_speech=on_speech, strict=self.busy, accept=accept_barge,
                                    is_complete=None if self.muted or not config.SMART_PAUSE else is_complete)
            if audio is None:
                if self.dialog_until and time.monotonic() >= self.dialog_until and not self.busy():
                    log("система", f"разговор окончен (тишина {config.DIALOG_S:.0f} с)")
                    self.dialog_until, turn["asked"] = 0.0, False
                    self.brain.end_dialog()
                    self.guest_brain.end_dialog()
                continue
            if self.muted or self.lesson and self.lesson.running:
                continue
            barged = turn["busy_start"] and can_barge()
            # Когда фраза началась: слушатель может отставать от микрофона, если распознавание было занято.
            onset = time.monotonic() - mic.lag() - len(audio) / config.MIC_RATE
            after_speech = onset - self._spoke_until  # < 0 — началась, пока Спутник ещё звучал
            # Без подавления эха фраза, начатая, пока Спутник говорил, — это его собственный голос.
            if not barged and (turn["busy_start"] or after_speech < -0.3):
                log("фон", "эхо собственной речи — пропускаю")
                continue
            if turn["worker"]:
                turn["worker"].join()  # перебитый ответ дописывает историю
            in_dialog = barged or self.always_listen or time.monotonic() < self.dialog_until

            t0 = time.monotonic()
            text = heard["text"] if heard.get("len") == len(audio) else recognizer(audio)
            heard.clear()
            glue, turn["glue"] = turn["glue"], ""
            if not text:
                self.ui.emit("state", state="dialog" if in_dialog else "idle")
                continue
            addressed, request = find_request(text)
            # Хвост собственной речи: эхо последних слов доходит до микрофона позже, чем закончилось
            # воспроизведение (буферы звука, подавление эха). Свои же слова сразу после речи — не реплика.
            if not barged and not addressed and after_speech < config.ECHO_TAIL_S and self.is_echo_tail(text):
                log("фон", f"{text}  (эхо своих слов через {after_speech:.1f} с — пропускаю)")
                continue
            if not barged and not addressed and after_speech < config.ECHO_VOICE_S and self.is_echo_voice(audio):
                log("фон", f"{text}  (эхо своего голоса через {after_speech:.1f} с — пропускаю)")
                continue
            if self.brain.tools.dictating and self._dictate(text, addressed, request, audio):
                continue
            if not (addressed or in_dialog):
                log("фон", f"{text}  (без обращения — пропускаю)")
                continue
            # Перебили одним словом: пока Спутник ещё звучит, подавление эха съедает часть слов
            # («Спутник, стоп» → «Потник»), поэтому короткое перебивание — просьба замолчать.
            if barged and self.is_echo(text) and not is_stop(request):
                log("фон", f"{text}  (эхо своей речи — пропускаю)")
                self.ui.emit("state", state="dialog")
                continue
            # «Стоп», «хватит», «замолчи» — разговор окончен: дальше слушаем только по имени.
            # Перебили или нет — неважно: Спутник мог уже договорить, а «стоп» ушёл бы в модель.
            if request and is_stop_end(request) and not commands.find(request):
                log("Вы", f"{text}  (стоп — заканчиваю разговор)")
                self.ui.emit("user", text=text)
                self._end_dialog("стоп", quiet=True)
                turn["asked"] = False
                continue
            if barged and (is_stop(request) or len(_norm(request).split()) <= 1):
                log("Вы", f"{text}  (перебили — молчу)")
                self.ui.emit("state", state="dialog")
                self.dialog_until = time.monotonic() + config.DIALOG_S
                continue
            if not addressed and is_filler(request) and not turn["asked"]:
                log("фон", f"{text}  (междометие — пропускаю)")
                continue
            if not addressed and not barged and is_lone_word(request) and not turn["asked"]:
                log("фон", f"{text}  (одно слово без вопроса — похоже на шум, пропускаю)")
                continue
            who = self._who(audio)
            if who == "guest" and config.GUESTS == "ignore":
                log("фон", f"{text}  (чужой голос — гостям не отвечаю)")
                continue
            # Продолжение запроса — только от того же человека, что задал его
            if glue and request and who == turn["who"]:
                request = f"{glue} {request}"
                text = request

            gap = f", через {after_speech:.1f} с после меня" if 0 <= after_speech < 5 else ""
            log("Вы" if who == "owner" else "Гость", f"{text}  → «{request}»  ({time.monotonic() - t0:.2f} с{gap})")
            turn["who"] = who
            turn["worker"] = threading.Thread(target=answer, args=(text, request, who), daemon=True)
            turn["worker"].start()
            if not can_barge():
                # Без подавления эха не слушаем, пока отвечаем: ждём ответ, пока эхо стихнет,
                # и выбрасываем всё, что микрофон услышал за это время.
                turn["worker"].join()
                time.sleep(0.3)
                mic.clear()


def main():
    # Клон голоса и LLM делят 8 ГБ видеопамяти: так PyTorch меньше теряет на фрагментации.
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    p = argparse.ArgumentParser(description=f"{config.NAME} — локальный голосовой ассистент")
    p.add_argument("--text", action="store_true", help="писать с клавиатуры вместо микрофона")
    p.add_argument("--mute", action="store_true", help="не озвучивать ответы (только с --text)")
    p.add_argument("--always", action="store_true", help="реагировать на любую речь, без обращения по имени")
    p.add_argument("--model", help=f"модель Ollama (по умолчанию {config.LLM_MODEL})")
    p.add_argument("--tts", choices=["eleven", "piper", "clone"],
                   help=f"голос (по умолчанию {config.TTS_ENGINE}): eleven — облачный ElevenLabs, "
                        "piper — локальный, clone — локальный клон voices/jarvis.wav")
    args = p.parse_args()

    # Настройки, сохранённые в окне приложения (стиль, пауза и т. д.); аргументы запуска важнее.
    from . import settings

    prefs = settings.load()
    settings.apply(prefs, skip=tuple(k for k, v in {"tts": args.tts, "model": args.model}.items() if v))
    if args.tts:
        config.TTS_ENGINE = args.tts

    if args.model:
        config.LLM_MODEL = args.model

    from . import firstrun

    if not firstrun.run(NoUI(), log, forced_voice=args.tts):
        sys.exit(1)
    assistant = Assistant(speak=not (args.text and args.mute))
    try:
        if args.text:
            assistant.run_text()
        else:
            assistant.run_voice(always_listen=args.always or prefs["always_listen"])
    except KeyboardInterrupt:
        print()
    assistant.close()
    log("система", "до связи, сэр.")
    sys.stdout.flush()
    os._exit(0)  # фоновые потоки (микрофон, недосказанный ответ) не держат процесс и не роняют его при выходе


if __name__ == "__main__":
    main()
