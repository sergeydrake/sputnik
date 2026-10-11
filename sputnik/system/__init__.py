"""Всё, что зависит от операционной системы: громкость, плеер, приложения, окна, питание, буфер обмена.

У каждой системы свой модуль с одинаковыми функциями:
    documents_dir() -> Path
    volume_get() -> (уровень 0–100, звук выключен)
    volume_set(level), volume_step(delta), volume_mute(muted)
    media(action) -> текст для модели или None, если ни один плеер не открыт
    apps() -> {id: [названия в нижнем регистре]}, launch(id)
    user_dir(kind) -> Path, open_path(путь или адрес)
    windows() -> [{id, title, app, pid, active}], window_do(id, action), show_desktop()
    lock_screen(), suspend(), power("shutdown" | "restart"), battery() -> (процент, от сети) или None
    clipboard_get() -> str, clipboard_set(text), paste(terminal) — нажать «вставить» в активном окне
"""

import sys

if sys.platform == "win32":
    from .windows import *  # noqa: F401,F403
elif sys.platform == "darwin":
    from .macos import *  # noqa: F401,F403
else:
    from .linux import *  # noqa: F401,F403

NAME = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
