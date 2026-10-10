#!/bin/bash
# Исполняемый файл Спутник.app. Первый запуск и обновление — установка в Терминале (виден ход),
# дальше — сразу окно. Python запускается через exec в этом же процессе: так разрешение на микрофон
# macOS спрашивает от имени Спутник.app.
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
ROOT="$HOME/Library/Application Support/Sputnik"
APP="$ROOT/app"

if [ ! -x "$APP/.venv/bin/python" ] || [ "$(cat "$APP/VERSION" 2>/dev/null)" != "$(cat "$RES/app/VERSION")" ]; then
  osascript - "$RES/install.sh" <<'OSA'
on run argv
  tell application "Terminal"
    activate
    do script "bash " & quoted form of (item 1 of argv)
  end tell
end run
OSA
  exit 0
fi

cd "$APP" || exit 1
exec "$APP/.venv/bin/python" -m sputnik.ui.app
