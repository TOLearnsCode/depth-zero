#!/bin/bash
# One-time setup on any Mac. Works out the chip and macOS version and installs the
# right speech engine:
#   Apple Silicon (M1-M4)       MLX, everything on
#   Intel, macOS 10.15 or later faster-whisper
#   Intel, macOS 10.12-10.14    faster-whisper without the silence filter
#   older                       not supported (too slow for speech recognition anyway)
# Needs Python 3.10+ from python.org (3.11 installer: macOS 10.9 and later).
# Usage:  bash scripts/install_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."

ver=$(sw_vers -productVersion)
IFS=. read -r major minor _ <<< "$ver"
minor=${minor:-0}
arch=$(uname -m)
echo "This Mac: macOS $ver, $arch"

PY=""
for p in python3.12 python3.11 python3.10 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    PY=$p; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 or newer is needed. Install Python 3.11 from https://www.python.org/downloads/macos/"
  echo "(the 'macOS 64-bit universal2 installer'), then run this again."
  exit 1
fi

if [ "$arch" = "arm64" ] && [ "$major" -lt 13 ]; then
  echo "This M-chip Mac has macOS $ver; the speech engine (MLX) needs macOS 13 Ventura or later."
  echo "Every M-chip Mac can update: Apple menu > System Settings > General > Software Update."
  exit 1
elif [ "$arch" = "arm64" ]; then
  kind=mlx
elif [ "$major" -ge 11 ] || { [ "$major" -eq 10 ] && [ "$minor" -ge 15 ]; }; then
  kind=intel
elif [ "$major" -eq 10 ] && [ "$minor" -ge 12 ]; then
  kind=intel-old
else
  echo "macOS $ver is too old for the speech engine (needs 10.12 or later)."
  echo "If this Mac can be updated: Apple menu > System Preferences > Software Update."
  exit 1
fi
echo "Installing: $kind (using $PY)"

"$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
# ready-made builds only: an old Mac has no compiler, so never try to build from source
PIP=(.venv/bin/python -m pip install --only-binary=:all:)
case $kind in
  mlx)       "${PIP[@]}" -r requirements-mac.txt ;;
  intel)     "${PIP[@]}" -r requirements-intel.txt ;;
  intel-old) "${PIP[@]}" -r requirements-intel-old.txt
             "${PIP[@]}" --no-deps faster-whisper ;;
esac

[ -f data/bible.sqlite ] || .venv/bin/python scripts/build_bible_db.py --translation KJV
if [ "$kind" = mlx ] && [ ! -f data/verses.faiss ]; then
  .venv/bin/python scripts/build_index.py
fi
echo
echo "Done. Start it with:"
echo "  .venv/bin/uvicorn app.server:app --host 0.0.0.0 --port 8000"
echo "then open http://localhost:8000/ (the speech model downloads on the first Start)."
