#!/bin/bash
# Установка Спутника на macOS: код → ~/Library/Application Support/Sputnik/app, Python и библиотеки через uv,
# Ollama — если её нет. Модели скачиваются при первом запуске окна.
set -euo pipefail
RES="$(cd "$(dirname "$0")" && pwd)"
BUNDLE="$(cd "$RES/../.." && pwd)"
ROOT="$HOME/Library/Application Support/Sputnik"
APP="$ROOT/app"

echo
echo "  Устанавливаю Спутника. Это займёт несколько минут — окно закроется само."
echo

mkdir -p "$APP/models/cosyvoice3"
# код заменяем, скачанные модели и окружение не трогаем
rsync -a --exclude ".venv" --exclude "models/cosyvoice3" "$RES/app/" "$APP/"
cp "$RES/app/models/cosyvoice3/cosyvoice3.yaml" "$APP/models/cosyvoice3/"

if [ ! -x "$ROOT/bin/uv" ]; then
  echo "→ Скачиваю uv (установщик Python)…"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$ROOT/bin" UV_NO_MODIFY_PATH=1 sh >/dev/null
fi

# Клон голоса на Mac пока работает только на процессоре и не успевает за речью — ставим лёгкий набор
# без torch (голос Piper), это экономит больше гигабайта
GROUPS="--no-group clone"

echo "→ Устанавливаю Python и библиотеки…"
cd "$APP"
UV_PYTHON_INSTALL_DIR="$ROOT/python" UV_CACHE_DIR="$ROOT/cache" UV_PROJECT_ENVIRONMENT="$APP/.venv" \
  UV_PYTHON_PREFERENCE=only-managed "$ROOT/bin/uv" sync --frozen --project "$APP" $GROUPS

if [ ! -d /Applications/Ollama.app ] && [ ! -d "$HOME/Applications/Ollama.app" ]; then
  echo "→ Скачиваю Ollama (в ней работает мозг Спутника)…"
  DEST=/Applications
  [ -w "$DEST" ] || { DEST="$HOME/Applications"; mkdir -p "$DEST"; }
  TMP="$(mktemp -d)"
  if curl -fL --progress-bar -o "$TMP/Ollama.zip" https://ollama.com/download/Ollama-darwin.zip; then
    ditto -x -k "$TMP/Ollama.zip" "$DEST"
  else
    curl -fL --progress-bar -o "$TMP/Ollama.dmg" https://ollama.com/download/Ollama.dmg
    MNT="$(hdiutil attach -nobrowse -readonly "$TMP/Ollama.dmg" | tail -1 | cut -f3)"
    cp -R "$MNT/Ollama.app" "$DEST/"
    hdiutil detach "$MNT" >/dev/null
  fi
  rm -rf "$TMP"
  open -a "$DEST/Ollama.app" || true
fi

cp "$RES/app/VERSION" "$APP/VERSION"
echo
echo "  Готово. Запускаю Спутника — при первом запуске он скачает модели (до 10 ГБ)."
open "$BUNDLE"
