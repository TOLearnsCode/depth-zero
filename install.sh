#!/bin/bash
# One-line install (or update) on any Mac, in Terminal:
#   curl -fsSL https://raw.githubusercontent.com/tolearnscode/depth-zero/main/install.sh | bash
# Downloads the app to ~/Scripture (keeps its data and settings on an update), then runs
# scripts/install_mac.sh. No git, no Python install needed beforehand.
set -euo pipefail
DEST="${SCRIPTURE_DIR:-$HOME/Scripture}"
URL="https://github.com/tolearnscode/depth-zero/archive/refs/heads/main.tar.gz"

echo "Downloading Scripture to $DEST ..."
mkdir -p "$DEST"
curl -fsSL "$URL" | tar -xz -C "$DEST" --strip-components 1

# piped into bash, stdin is the download: answer the installer's questions from the keyboard
if (exec </dev/tty) 2>/dev/null; then
  exec bash "$DEST/scripts/install_mac.sh" </dev/tty
fi
exec bash "$DEST/scripts/install_mac.sh"
