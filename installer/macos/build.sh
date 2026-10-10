#!/bin/bash
# Сборка Спутник.app и .dmg (на macOS, в GitHub Actions). Использование: installer/macos/build.sh <stage/app> <версия>
set -euo pipefail
SRC="$1"; VERSION="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$(pwd)/dist"
APPDIR="$OUT/Спутник.app"
rm -rf "$APPDIR" && mkdir -p "$APPDIR/Contents/MacOS" "$APPDIR/Contents/Resources"
cp "$HERE/launcher.sh" "$APPDIR/Contents/MacOS/Sputnik"
cp "$HERE/install.sh" "$APPDIR/Contents/Resources/install.sh"
chmod +x "$APPDIR/Contents/MacOS/Sputnik" "$APPDIR/Contents/Resources/install.sh"
cp "$HERE/../icon.icns" "$APPDIR/Contents/Resources/icon.icns"
cp -R "$SRC" "$APPDIR/Contents/Resources/app"
cat > "$APPDIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Спутник</string>
  <key>CFBundleDisplayName</key><string>Спутник</string>
  <key>CFBundleIdentifier</key><string>local.sputnik.assistant</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Sputnik</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Спутник слушает микрофон, чтобы услышать обращение и ваши вопросы. Речь распознаётся на этом компьютере и никуда не отправляется.</string>
  <key>NSAppleEventsUsageDescription</key><string>Спутник управляет музыкой и громкостью по вашей просьбе.</string>
</dict>
</plist>
PLIST
# подпись «ad hoc»: без неё macOS на Apple Silicon считает пакет повреждённым
codesign --force --deep --sign - "$APPDIR"
STAGE="$(mktemp -d)"
cp -R "$APPDIR" "$STAGE/"
ln -s /Applications "$STAGE/Программы"
hdiutil create -volname "Спутник" -srcfolder "$STAGE" -ov -format UDZO "$OUT/Sputnik-$VERSION.dmg"
rm -rf "$STAGE"
echo "$OUT/Sputnik-$VERSION.dmg"
