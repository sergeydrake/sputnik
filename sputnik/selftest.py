"""Самопроверка: что за компьютер, работают ли части Спутника на этой системе.

    uv run python -m sputnik.selftest          # отчёт в терминал и в файл selftest.txt в папке данных
    uv run python -m sputnik.selftest --ci     # для GitHub Actions: без звука и сети, ошибка — код 1

Отчёт можно переслать разработчику вместе с журналом sputnik.log (он лежит в той же папке).
"""

import argparse
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import config

lines: list[str] = []
failed: list[str] = []


def out(text: str = ""):
    print(text, flush=True)
    lines.append(text)


def check(name: str, fn, required: bool = True):
    t = time.monotonic()
    try:
        result = fn()
        out(f"  ок   {name}: {result}  ({time.monotonic() - t:.1f} с)")
    except Exception as e:
        mark = "ОШИБКА" if required else "нет "
        out(f"  {mark} {name}: {type(e).__name__}: {e}")
        if required:
            failed.append(name)
            lines.append(traceback.format_exc())


def main():
    p = argparse.ArgumentParser(description="Самопроверка Спутника")
    p.add_argument("--ci", action="store_true", help="без звуковых устройств и сети")
    args = p.parse_args()

    import numpy as np

    from . import firstrun, system

    out(f"Спутник: самопроверка {time.strftime('%Y-%m-%d %H:%M')}")
    out(f"  система: {platform.platform()}, Python {platform.python_version()}")
    hw = firstrun.hardware()
    out(f"  компьютер: {firstrun.describe(hw)}; torch: {'есть' if hw['torch'] else 'нет'}")
    out(f"  голос по железу: {firstrun.voice_for(hw)}")
    out(f"  данные: {config.DATA_DIR}")
    out(f"  модели: {config.MODELS_DIR}")
    out()

    check("папка «Документы»", lambda: system.documents_dir())
    check("приложения", lambda: f"{len(apps := system.apps())}, например: " + ", ".join(
        names[0] for names in list(apps.values())[:5]), required=not args.ci)
    check("громкость", lambda: system.volume_get(), required=not args.ci)
    check("плеер", lambda: system.media("status") or "ни один не открыт", required=False)
    if sys.platform == "win32":
        def now_playing():
            # Ошибку скрипта плеер молча принимает за «ничего не играет», поэтому проверяем его отдельно
            from .system.windows import _NOW_PLAYING

            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _NOW_PLAYING],
                               capture_output=True, timeout=30)
            if r.returncode or r.stderr.strip():
                raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:400] or f"код {r.returncode}")
            return r.stdout.decode("utf-8", "replace").strip() or "медиасеансов нет"

        check("что играет (WinRT)", now_playing)
    check("папка «Загрузки»", lambda: system.user_dir("downloads"))
    check("батарея", lambda: system.battery() or "нет (работает от сети)")
    check("окна", lambda: f"{len(wins := system.windows())}: " + ", ".join(w["app"] or w["title"][:20] for w in wins[:5]),
          required=False)
    check("буфер обмена", lambda: f"{len(system.clipboard_get())} знаков", required=False)

    def calendar():
        # повторяющаяся встреча с часовым поясом: на Windows поясам нужен пакет tzdata
        import tempfile
        from datetime import date

        from . import agenda, config

        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Проверка\r\n"
               "DTSTART;TZID=Europe/Moscow:20260105T100000\r\nDTEND;TZID=Europe/Moscow:20260105T110000\r\n"
               "RRULE:FREQ=WEEKLY;BYDAY=MO\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.ics"
            path.write_text(ics, encoding="utf-8", newline="")
            old, config.CALENDAR_URL = config.CALENDAR_URL, str(path)
            try:
                found = agenda.events(date(2026, 3, 1), date(2026, 3, 31))
            finally:
                config.CALENDAR_URL = old
        if len(found) != 5:
            raise RuntimeError(f"в марте пять понедельников, найдено {len(found)}")
        return f"повторы и пояса: {agenda.describe(found[0])}"

    def docs():
        # Word-файл создаём, читаем и ищем во временной папке; PDF — что библиотека есть
        import tempfile

        import docx
        import pypdf

        from . import config, documents

        with tempfile.TemporaryDirectory() as tmp:
            d = docx.Document()
            d.add_paragraph("Договор поставки: 100 ящиков")
            d.save(Path(tmp) / "Договор.docx")
            old = config.DOC_DIRS, documents.DB
            config.DOC_DIRS, documents.DB = tmp, Path(tmp) / "index.db"
            try:
                documents.refresh()
                found = [x["name"] for x in documents.search("договора поставки")]
            finally:
                config.DOC_DIRS, documents.DB = old
        if found != ["Договор.docx"]:
            raise RuntimeError(f"поиск вернул {found}")
        return f"Word и поиск работают, pypdf {pypdf.__version__}"

    def vad():
        from .stt import SileroVAD

        v = SileroVAD()
        return f"тишина → {v(np.zeros(512, dtype=np.float32)):.3f}"

    def fbank():
        from .voiceid import fbank as fb

        return f"признаки {fb(np.random.default_rng(0).normal(0, 0.1, 16000).astype(np.float32)).shape}"

    def onnx():
        import onnxruntime

        return ", ".join(onnxruntime.get_available_providers())

    def qt():
        from PySide6 import __version__ as v
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401

        return f"PySide6 {v}, WebEngine есть"

    def audio():
        from . import audio as a

        if a.PIPEWIRE:
            return "PipeWire"
        import sounddevice as sd

        return (f"PortAudio; вход: {sd.query_devices(kind='input')['name']}; "
                f"выход: {sd.query_devices(kind='output')['name']}")

    def ollama():
        return "работает" if firstrun._ollama_up() else "не запущена"

    def recognizer():
        from .stt import Recognizer

        r = Recognizer()
        return f"GigaAM загружен, тишина → «{r(np.zeros(16000, dtype=np.float32))}»"

    check("календарь (iCal)", calendar)
    check("документы (Word, PDF)", docs)
    check("детектор речи (Silero)", vad)
    check("признаки голоса", fbank)
    check("onnxruntime", onnx)
    check("окно (Qt)", qt)
    check("звук", audio, required=not args.ci)
    if not args.ci:
        check("Ollama", ollama, required=False)
        check("распознавание речи", recognizer, required=False)
        check("недостающие модели", lambda: firstrun.needed(firstrun.voice_for(hw)) or "всё на месте",
              required=False)

    out()
    out("Итог: " + ("всё в порядке" if not failed else "ошибки: " + ", ".join(failed)))
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        report = config.DATA_DIR / "selftest.txt"
        report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Отчёт: {report}")
    except OSError:
        pass
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
