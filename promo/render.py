"""Кадры ролика: страница sputnik/ui/web/promo/ в Qt WebEngine, покадрово в promo/build/frames/.

uv run python -m promo.render                 # все кадры
uv run python -m promo.render --every 30      # только каждый 30-й (быстрая проверка вида)
"""

import argparse
import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGE = ROOT.parent / "sputnik" / "ui" / "web" / "promo" / "index.html"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--every", type=int, default=1, help="сохранять каждый N-й кадр")
    p.add_argument("--until", type=float, default=None, help="остановиться на этой секунде")
    p.add_argument("--out", default=str(ROOT / "build" / "frames"))
    # другой ролик (promo/lesson_video.py): своя страница, сценарий и реплики
    p.add_argument("--page", default=str(PAGE))
    p.add_argument("--timeline", default=str(ROOT / "timeline.json"))
    p.add_argument("--lines", default=str(ROOT / "build" / "voice" / "lines.json"))
    args = p.parse_args()

    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    timeline = json.loads(Path(args.timeline).read_text(encoding="utf-8"))
    lines = json.loads(Path(args.lines).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.jpg"):
        old.unlink()

    app = QApplication(sys.argv)
    view = QWebEngineView()
    s = view.settings()
    s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
    s.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
    view.resize(timeline["width"] * 3 // 8, timeline["height"] * 3 // 8)
    view.setWindowTitle("Спутник — рендер ролика")
    view.show()

    state = {"total": 0, "i": 0}
    last = int((args.until or timeline["duration"]) * timeline["fps"])

    def poll_ready():
        view.page().runJavaScript("window.__total || 0", got_ready)

    def got_ready(total):
        if not total:
            QTimer.singleShot(200, poll_ready)
            return
        state["total"] = min(int(total), last)
        print(f"кадров: {state['total']}", flush=True)
        next_frame()

    def next_frame():
        i = state["i"]
        if i >= state["total"]:
            print("готово", flush=True)
            app.quit()
            return
        keep = i % args.every == 0
        view.page().runJavaScript("promo.frame()" if keep else "promo.skip(1)", lambda r: saved(i, r, keep))

    def saved(i, result, keep):
        if keep:
            if not isinstance(result, str) or not result.startswith("data:image/jpeg"):
                print(f"кадр {i}: страница не вернула изображение ({str(result)[:80]})", flush=True)
                app.exit(1)
                return
            (out / f"{i:05d}.jpg").write_bytes(base64.b64decode(result.split(",", 1)[1]))
            if i % 150 == 0:
                print(f"  {i / timeline['fps']:.1f} с", flush=True)
        state["i"] += 1
        next_frame()

    def loaded(ok):
        if not ok:
            print("страница не загрузилась", flush=True)
            app.exit(1)
            return
        arg = json.dumps(timeline, ensure_ascii=False), json.dumps(lines, ensure_ascii=False)
        view.page().runJavaScript(f"promo.start({arg[0]}, {arg[1]}).then(n => window.__total = n)"
                                  ".catch(e => console.error(e))")
        poll_ready()

    view.loadFinished.connect(loaded)
    view.load(QUrl.fromLocalFile(str(Path(args.page).resolve())))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
