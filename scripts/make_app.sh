#!/bin/bash
# Builds "Scripture.app" so nobody needs Terminal on a Sunday: double-click it and it starts
# the app in the background (if it isn't running yet) and opens the operator panel in its
# own native window (pywebview; a browser window if that isn't installed). Run by install_mac.sh; run it again if this folder moves.
#   bash scripts/make_app.sh                # into /Applications (or ~/Applications)
#   bash scripts/make_app.sh --login        # ...and open it when this Mac logs in
#   bash scripts/make_app.sh --dock         # ...and put it in the Dock
#   bash scripts/make_app.sh --dest <dir>   # somewhere else (tests)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${SCRIPTURE_APP_PORT:-8000}"
LOGIN=0
DOCK=0
DEST=""
while [ $# -gt 0 ]; do
  case $1 in
    --login) LOGIN=1 ;;
    --dock) DOCK=1 ;;
    --dest) DEST=$2; shift ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done
if [ -z "$DEST" ]; then
  if [ -w /Applications ]; then DEST=/Applications; else DEST="$HOME/Applications"; fi
fi
mkdir -p "$DEST"
APP="$DEST/Scripture.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
ICON="$REPO/app/assets/icon/Scripture.icns"
[ -f "$ICON" ] && cp "$ICON" "$APP/Contents/Resources/Scripture.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Scripture</string>
  <key>CFBundleDisplayName</key><string>Scripture</string>
  <key>CFBundleIdentifier</key><string>org.church.scripture</string>
  <key>CFBundleExecutable</key><string>Scripture</string>
  <key>CFBundleIconFile</key><string>Scripture</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>10.12</string>
  <key>NSMicrophoneUsageDescription</key>
  <string>Scripture listens to the sermon to find the Bible verses being read.</string>
</dict>
</plist>
PLIST

# The launcher. The server runs as a child of this app, so macOS asks for the microphone
# on behalf of "Scripture" (not Terminal).
cat > "$APP/Contents/MacOS/Scripture" <<LAUNCHER
#!/bin/bash
REPO="$REPO"
PORT=$PORT
URL="http://localhost:\$PORT/"
LOG="\$REPO/data/logs/server.log"

alert() {
  osascript -e "display dialog \"\$1\" with title \"Scripture\" buttons {\"OK\"} default button 1 with icon caution" >/dev/null 2>&1
}
running() { curl -fs -o /dev/null --max-time 2 "\$URL"; }

if [ ! -x "\$REPO/.venv/bin/python" ]; then
  alert "Scripture isn't installed in \$REPO any more. Run the installer again."
  exit 1
fi
if ! running; then
  mkdir -p "\$(dirname "\$LOG")"
  cd "\$REPO"
  nohup "\$REPO/.venv/bin/python" -m uvicorn app.server:app --host 0.0.0.0 --port \$PORT \\
    >> "\$LOG" 2>&1 &
  for _ in \$(seq 1 90); do running && break; sleep 1; done
  if ! running; then
    alert "Scripture didn't start. The details are in data/logs/server.log in the Scripture folder."
    exit 1
  fi
fi

# Its own native window (app/window.py, pywebview). exec keeps this process, so the Dock and
# menu bar show "Scripture". If pywebview is missing or can't start, window.py itself falls
# back to Chrome/Edge/Brave (--app) or the default browser. Opening the app again while its
# window is open just brings that window forward (macOS runs one copy of an app).
cd "\$REPO"
exec "\$REPO/.venv/bin/python" -m app.window "\$URL"
LAUNCHER
chmod +x "$APP/Contents/MacOS/Scripture"
touch "$APP"   # make Finder pick up the icon

if [ "$LOGIN" = 1 ]; then
  osascript -e "tell application \"System Events\" to delete (every login item whose name is \"Scripture\")" >/dev/null 2>&1 || true
  osascript -e "tell application \"System Events\" to make login item at end with properties {path:\"$APP\", hidden:false}" >/dev/null \
    && echo "Scripture will open when this Mac logs in."
fi
if [ "$DOCK" = 1 ] && ! defaults read com.apple.dock persistent-apps 2>/dev/null | grep -q "Scripture.app"; then
  defaults write com.apple.dock persistent-apps -array-add \
    "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$APP</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"
  killall Dock && echo "Added Scripture to the Dock."
fi
echo "Made $APP"
