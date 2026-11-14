"""Спутник в окне: лицо, субтитры, журнал разговора, поле ввода и кнопка микрофона (Qt WebEngine).

Ядро то же, что в терминале (sputnik.main.Assistant), работает в фоновом потоке; окно получает
события через QWebChannel. Запуск: uv run sputnik-app (или ярлык «Спутник» в меню приложений).
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

from .. import config

WEB = Path(__file__).resolve().parent / "web"
DATA = config.DATA_DIR


class _Tee:
    """Печать и в терминал (если он есть), и в журнал data/sputnik.log."""

    def __init__(self, stream, file):
        self.stream, self.file = stream, file

    def write(self, text):
        if self.stream:
            try:
                self.stream.write(text)
            except (OSError, ValueError):
                pass
        self.file.write(text)
        return len(text)

    def flush(self):
        if self.stream:
            try:
                self.stream.flush()
            except (OSError, ValueError):
                pass
        self.file.flush()


def _single_instance():
    """Второй экземпляр подрался бы с первым за микрофон и видеопамять."""
    DATA.mkdir(parents=True, exist_ok=True)
    lock = open(DATA / "sputnik-app.lock", "a")
    try:
        if sys.platform == "win32":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


def install_shortcut():
    """Ярлык «Спутник» в меню приложений GNOME (~/.local/share/applications). На Windows и macOS ярлык
    создаёт установщик."""
    import shutil

    if sys.platform != "linux":
        print("ярлык на этой системе создаёт установщик")
        return

    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    project = Path(__file__).resolve().parent.parent.parent
    target = Path.home() / ".local" / "share" / "applications" / "sputnik.desktop"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"""[Desktop Entry]
Type=Application
Name=Спутник
Comment=Локальный голосовой ассистент
Exec={uv} run --project {project} sputnik-app
Icon={WEB / "icon.svg"}
Terminal=false
Categories=Utility;
StartupWMClass=sputnik
StartupNotify=true
""")
    print(f"ярлык создан: {target}")


def _options() -> dict:
    """Варианты для раздела настроек: стили, модели Ollama, голоса."""
    import httpx

    models = []
    try:
        tags = httpx.get(f"{config.OLLAMA_URL}/api/tags", timeout=3).json().get("models", [])
        for m in sorted(tags, key=lambda m: (m["name"].removesuffix(":latest") != config.LLM_MODEL, m["name"])):
            name = m["name"].removesuffix(":latest")
            models.append({"name": name, "size_gb": round(m.get("size", 0) / 1e9, 1),
                           "note": MODEL_NOTES.get(name, "")})
    except Exception:
        pass
    if config.LLM_MODEL not in [m["name"] for m in models]:
        models.insert(0, {"name": config.LLM_MODEL, "size_gb": None, "note": ""})
    return {
        "styles": [{"id": k, "title": v["title"], "about": v["about"]} for k, v in config.STYLES.items()],
        "models": models,
        "voices": [{"id": "clone", "title": "Клон", "about": "CosyVoice 3, голос из voices/jarvis.wav"},
                   {"id": "piper", "title": "Piper", "about": "Быстрее и легче, голос Дмитрий"}],
    }


# Пояснения к знакомым моделям в списке выбора
MODEL_NOTES = {
    "sputnik-tlite": "T-lite с исправленным шаблоном — рекомендуется",
    "hf.co/t-tech/T-lite-it-2.1-GGUF:Q4_K_M": "исходная T-lite, шаблон не исправлен",
}


def main():
    p = argparse.ArgumentParser(description="Спутник в окне")
    p.add_argument("--install-shortcut", action="store_true", help="добавить Спутника в меню приложений и выйти")
    p.add_argument("--always", action="store_true", help="реагировать на любую речь, без обращения по имени")
    p.add_argument("--model", help="модель Ollama")
    p.add_argument("--tts", choices=["eleven", "piper", "clone"], help="голос")
    p.add_argument("--no-voice", action="store_true", help="без микрофона и голоса: только окно и текст")
    args = p.parse_args()
    if args.install_shortcut:
        install_shortcut()
        return

    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    # Окно рисует встроенная графика Intel, видеопамять NVIDIA остаётся LLM и голосу.
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--ignore-gpu-blocklist")

    from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
    from PySide6.QtGui import QIcon, QKeySequence, QShortcut
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("Спутник")
    app.setDesktopFileName("sputnik")
    icon = QIcon(str(WEB / "icon.svg"))
    app.setWindowIcon(icon)

    lock = _single_instance()
    if lock is None:
        QMessageBox.information(None, "Спутник", "Спутник уже запущен.")
        return

    log_path = DATA / "sputnik.log"
    try:  # журнал не растёт бесконечно: больше 5 МБ — в sputnik.log.1, прежний .1 удаляется
        if log_path.stat().st_size > 5 * 2**20:
            log_path.replace(log_path.with_suffix(".log.1"))
    except OSError:
        pass
    log_file = open(log_path, "a", buffering=1, encoding="utf-8")
    config.private(log_path)
    sys.stdout = _Tee(sys.__stdout__ if sys.__stdout__ and sys.__stdout__.isatty() else None, log_file)
    sys.stderr = _Tee(sys.__stderr__ if sys.__stderr__ and sys.__stderr__.isatty() else None, log_file)
    print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} запуск окна ===", flush=True)

    from .. import commands, documents, mail, settings
    from ..main import LOG_HOOKS, Assistant, log

    # Сохранённые настройки окна; аргументы командной строки действуют поверх них на один запуск.
    prefs = settings.load()
    settings.apply(prefs, skip=tuple(k for k, v in {"tts": args.tts, "model": args.model}.items() if v))
    if args.tts:
        config.TTS_ENGINE = args.tts
    if args.model:
        config.LLM_MODEL = args.model
    always = args.always or prefs["always_listen"]

    class Bridge(QObject):
        """События ядра → страница (сигнал event с JSON), действия пользователя ← страница (слоты)."""

        event = Signal(str)
        _post = Signal(str)
        quit = Signal()

        def __init__(self):
            super().__init__()
            self._post.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
            self._ready = False
            self._backlog: list[str] = []
            self._state = None
            self.system_log = prefs["system_log"]
            self.assistant: Assistant | None = None

        def emit(self, kind: str, **data):
            """Из любого потока."""
            if kind == "state":
                if data["state"] == self._state:
                    return
                self._state = data["state"]
            self._post.emit(json.dumps({"type": kind, **data}, ensure_ascii=False))

        @Slot(str)
        def _deliver(self, payload: str):
            if self._ready:
                self.event.emit(payload)
            else:
                self._backlog.append(payload)

        @Slot()
        def ready(self):
            self._ready = True
            for payload in self._backlog:
                self.event.emit(payload)
            self._backlog.clear()

        @Slot(str)
        def sendText(self, text: str):
            if not self.assistant:
                self.emit("log", text="Ещё загружаюсь, секунду.")
                return
            threading.Thread(target=self._typed, args=(text,), daemon=True).start()

        def _typed(self, text: str):
            try:
                self.assistant.respond_typed(text)
            except Exception as e:
                log("система", f"ошибка: {e}")

        @Slot()
        def getSettings(self):
            threading.Thread(target=self._send_settings, daemon=True).start()

        def _send_settings(self):
            values = settings.load()
            values.update(model=config.LLM_MODEL, tts=config.TTS_ENGINE)  # с учётом аргументов запуска
            options = _options()
            options["voice"] = (self.assistant.voice_status() if self.assistant and not args.no_voice
                                else {"enrolled": False, "available": False})
            options["commands"] = [{"name": c["name"], "steps": commands.readback(c["steps"])} for c in commands.load()]
            options["documents"] = documents.status()
            options["mail"] = {"password": bool(mail.password()), "status": mail.last_status}
            self.emit("settings", values=values, options=options)

        @Slot()
        def pickFolder(self):
            """Выбрать папку с документами системным окном и добавить её в настройку."""
            from PySide6.QtWidgets import QFileDialog

            folder = QFileDialog.getExistingDirectory(None, "Папка с документами", str(Path.home()))
            if not folder:
                return
            dirs = [d for d in config.DOC_DIRS.split(";") if d.strip()]
            if folder not in dirs:
                self.saveSettings(json.dumps({"doc_dirs": ";".join(dirs + [folder])}))

        @Slot(str)
        def saveMailPassword(self, value: str):
            mail.save_password(value.strip())
            log("система", "пароль почты сохранён — проверяю вход")
            threading.Thread(target=self._check_mail, daemon=True).start()

        @Slot()
        def checkMail(self):
            threading.Thread(target=self._check_mail, daemon=True).start()

        def _check_mail(self):
            mail.last_status = "Проверяю…"
            self._send_settings()
            log("система", f"почта: {mail.check()}")
            self._send_settings()

        @Slot(str)
        def deleteCommand(self, name: str):
            if commands.remove(name):
                log("система", f"команда «{name}» удалена")
            self._send_settings()

        @Slot(str, str)
        def renameCommand(self, old: str, new: str):
            if commands.rename(old, new):
                log("система", f"команда «{old}» теперь называется «{commands.clean_name(new)}»")
            self._send_settings()

        @Slot()
        def startEnroll(self):
            if self.assistant and not args.no_voice:
                self.assistant.start_enroll()

        @Slot()
        def cancelEnroll(self):
            if self.assistant:
                self.assistant.cancel_enroll()

        @Slot()
        def confirmOwner(self):
            if self.assistant:
                self.assistant.confirm_owner()

        @Slot()
        def forgetVoice(self):
            if self.assistant:
                self.assistant.forget_voice()
                self._send_settings()

        @Slot(str)
        def saveSettings(self, payload: str):
            changes = json.loads(payload)
            settings.save(changes)
            if "system_log" in changes:
                self.system_log = bool(changes["system_log"])
            if self.assistant:
                threading.Thread(target=self._apply, args=(changes,), daemon=True).start()
            else:
                settings.apply(changes)

        def _apply(self, changes: dict):
            try:
                self.assistant.update_settings(changes)
            except Exception as e:
                log("система", f"не удалось применить настройки: {e}")
            self._send_settings()

        @Slot()
        def interrupt(self):
            if self.assistant:
                self.assistant.interrupt()

        @Slot(bool)
        def setMuted(self, muted: bool):
            if self.assistant:
                self.assistant.set_muted(muted)

        # --- урок (sputnik/lesson.py) ---

        @Slot()
        def lessonList(self):
            from .. import lesson

            items = []
            for path in lesson.lesson_files():
                item = {"name": path.stem, "title": path.stem, "builtin": path.parent == lesson.BUILTIN_DIR}
                try:
                    script = lesson.parse(path.read_text(encoding="utf-8"), path.stem)
                    item.update(title=script.title, steps=len(script.steps), section=script.section)
                except Exception as e:
                    item["error"] = str(e)
                items.append(item)
            self.emit("lessons", items=items, folder=str(lesson.USER_DIR))

        @Slot(str)
        def lessonOpen(self, name: str):
            if not self.assistant:
                self.emit("log", text="Ещё загружаюсь, секунду.")
                return
            try:
                self.assistant.open_lesson(name)
            except Exception as e:
                self.emit("lesson_error", name=name, text=str(e))

        @Slot()
        def lessonPrepare(self):
            if self.assistant and self.assistant.lesson:
                self.assistant.lesson.command("prepare")

        @Slot(bool)
        def lessonStart(self, rehearsal: bool):
            a = self.assistant
            if not (a and a.lesson):
                return
            a.start_lesson(rehearsal)
            open_stage(a.lesson.script.skin)

        @Slot()
        def lessonStage(self):
            """Окно для телевизора закрыли посреди урока — открыть снова, урок продолжается с того же места."""
            a = self.assistant
            if a and a.lesson and a.lesson.running:
                open_stage(a.lesson.skin)
                a.lesson.emit()

        @Slot()
        def lessonStop(self):
            if self.assistant and self.assistant.lesson:
                self.assistant.lesson.stop()
            close_stage()

        @Slot()
        def lessonClose(self):
            if self.assistant:
                self.assistant.close_lesson()
            close_stage()

        @Slot(str, str)
        def lessonKey(self, name: str, arg: str):
            lesson = self.assistant and self.assistant.lesson
            if lesson and (lesson.running or name in ("play", "resynth", "hush", "goto")):
                lesson.command(name, arg or None)

        @Slot(bool)
        def lessonListen(self, on: bool):
            if self.assistant and self.assistant.lesson:
                self.assistant.lesson.listen(on)

        @Slot()
        def lessonSync(self):
            if self.assistant and self.assistant.lesson:
                self.assistant.lesson.emit()
            else:
                self.emit("lesson", open=False, running=False)

        @Slot()
        def lessonFolder(self):
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            from .. import lesson

            lesson.USER_DIR.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(lesson.USER_DIR)))

    bridge = Bridge()
    # Системные сообщения о загрузке и сбоях — в журнал разговора, остальное только в лог-файл.
    LOG_HOOKS.append(lambda who, text: who == "система" and bridge.system_log
                     and not text.startswith("до первого звука") and bridge.emit("log", text=text))

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            print(f"[окно] {message} ({Path(source).name}:{line})", flush=True)

    class Window(QMainWindow):
        def closeEvent(self, event):
            on_close(event)

    window = Window()
    window.setWindowTitle("Спутник")
    window.setWindowIcon(icon)
    window.resize(1280, 820)
    window.setStyleSheet("background: #0D1730;")
    view = QWebEngineView()
    view.setPage(Page(view))
    web = view.settings()
    web.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
    web.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
    web.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
    view.page().setBackgroundColor(Qt.GlobalColor.black)
    channel = QWebChannel(view.page())
    channel.registerObject("bridge", bridge)
    view.page().setWebChannel(channel)
    url = QUrl.fromLocalFile(str(WEB / "index.html"))
    url.setQuery(f"look={prefs['skin']}&theme={prefs['sky_theme']}")  # облик и фон сразу, без мелькания прежних
    view.load(url)
    window.setCentralWidget(view)
    window.show()

    # Сцена урока: второе окно для телевизора или проектора — только лицо Спутника и картинки.
    # Если подключён второй экран, сцена открывается на нём во весь экран; иначе — обычным окном.
    stage: dict = {"window": None}

    def open_stage(skin: str):
        if stage["window"] and stage["window"].isVisible():
            return
        close_stage()  # сцену закрыли крестиком посреди урока — открываем заново
        w = QMainWindow()
        w.setWindowTitle("Спутник — урок")
        w.setWindowIcon(icon)
        w.setStyleSheet("background: #050A16;")
        sview = QWebEngineView()
        sview.setPage(Page(sview))
        sview.settings().setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        sview.page().setBackgroundColor(Qt.GlobalColor.black)
        schannel = QWebChannel(sview.page())
        schannel.registerObject("bridge", bridge)
        sview.page().setWebChannel(schannel)
        surl = QUrl.fromLocalFile(str(WEB / "index.html"))
        surl.setQuery(f"stage=1&look={skin}&theme={settings.load()['sky_theme']}")
        sview.load(surl)
        w.setCentralWidget(sview)
        other = [s for s in app.screens() if s is not window.screen()]
        if other:
            w.setGeometry(other[0].geometry())
            w.show()
            w.windowHandle().setScreen(other[0])
            w.showFullScreen()
        else:
            w.resize(1280, 720)
            w.show()
        QShortcut(QKeySequence(Qt.Key.Key_F11), w, lambda: w.showNormal() if w.isFullScreen() else w.showFullScreen())
        stage.update(window=w, channel=schannel)
        window.activateWindow()  # клавиши ведущего — в окне на ноутбуке

    def close_stage():
        w = stage.get("window")
        if w:
            stage.update(window=None, channel=None)
            w.close()
            w.deleteLater()

    def run():
        try:
            from .. import firstrun

            bridge.emit("state", state="loading")
            if not firstrun.run(bridge, log, forced_voice=args.tts):
                return
            assistant = Assistant(speak=not args.no_voice, ui=bridge)
            bridge.assistant = assistant
            if args.no_voice:
                bridge.emit("state", state="idle")
                log("система", "готов: пишите сообщения внизу")
            else:
                assistant.run_voice(always_listen=always)
        except Exception as e:
            log("система", f"Спутник остановился с ошибкой: {e}")
            import traceback
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()

    # Закрытие окна: сначала сохраняем память (закрепление разговора), потом выходим.
    closing = {"started": False}

    # app.quit() в Qt 6 сначала закрывает окна, а закрытие окна мы откладываем — выходим через exit()
    bridge.quit.connect(lambda: app.exit(0), Qt.ConnectionType.QueuedConnection)

    def on_close(event):
        if closing["started"]:  # закрыли ещё раз, пока сохраняется память, — выходим сразу
            log("система", "выход без ожидания: незакреплённое закрепится при следующем запуске")
            event.ignore()
            bridge.quit.emit()
            return
        assistant = bridge.assistant
        if assistant is None:
            event.accept()
            return
        event.ignore()
        closing["started"] = True
        bridge.emit("state", state="saving")
        if assistant.speaker:
            assistant.speaker.stop()

        def finish():
            try:
                assistant.close()
            finally:
                log("система", "до связи, сэр.")
                bridge.quit.emit()

        threading.Thread(target=finish, daemon=True).start()

    QShortcut(QKeySequence(Qt.Key.Key_F11), window,
              lambda: window.showNormal() if window.isFullScreen() else window.showFullScreen())

    app.exec()
    os._exit(0)  # фоновые потоки (микрофон, распознавание) не держат процесс


if __name__ == "__main__":
    main()
