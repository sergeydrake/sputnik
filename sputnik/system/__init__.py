"""Всё, что зависит от операционной системы: громкость, плеер, запуск приложений, папка «Документы».

У каждой системы свой модуль с одинаковыми функциями:
    documents_dir() -> Path
    volume_get() -> (уровень 0–100, звук выключен)
    volume_set(level), volume_step(delta), volume_mute(muted)
    media(action) -> текст для модели или None, если ни один плеер не открыт
    apps() -> {id: [названия в нижнем регистре]}, launch(id)
"""

import sys

if sys.platform == "win32":
    from .windows import *  # noqa: F401,F403
elif sys.platform == "darwin":
    from .macos import *  # noqa: F401,F403
else:
    from .linux import *  # noqa: F401,F403

NAME = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
