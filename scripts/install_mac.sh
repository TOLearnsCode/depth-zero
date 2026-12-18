#!/bin/bash
# One-time setup on any Mac. Works out the chip and macOS version and installs the
# right speech engine:
#   Apple Silicon (M1-M4)       MLX, everything on
#   Intel, macOS 10.15 or later faster-whisper + paraphrase matching through onnxruntime
#   Intel, macOS 10.12-10.14    faster-whisper without the silence filter, no paraphrase matching
#   older                       not supported (too slow for speech recognition anyway)
# Python: uses uv (downloaded here) to fetch Python 3.11 and install everything fast;
# falls back to a Python 3.10+ already on the Mac (python.org) if uv can't run.
# Usage:  curl -fsSL https://raw.githubusercontent.com/tolearnscode/depth-zero/main/install.sh | bash
#         or double-click "Install Scripture.command", or: bash scripts/install_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."

ver=$(sw_vers -productVersion)
IFS=. read -r major minor _ <<< "$ver"
minor=${minor:-0}
arch=$(uname -m)
echo "This Mac: macOS $ver, $arch"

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
echo "Installing: $kind"

# uv: one small download that brings its own Python and installs packages much faster
UV=$(command -v uv || echo "$HOME/.local/bin/uv")
if [ ! -x "$UV" ]; then
  echo "Getting uv (installs Python and the parts) ..."
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 || true
fi
[ -x "$UV" ] || UV=""
if [ ! -x .venv/bin/python ]; then
  if [ -z "$UV" ] || ! "$UV" venv --seed --python 3.11 .venv; then
    UV=""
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
    "$PY" -m venv .venv
  fi
fi
# ready-made builds only: an old Mac has no compiler, so never try to build from source
if [ -n "$UV" ]; then
  PIP=("$UV" pip install --python .venv/bin/python --only-binary :all:)
else
  .venv/bin/python -m pip install --upgrade pip
  PIP=(.venv/bin/python -m pip install --only-binary=:all:)
fi
case $kind in
  mlx)       "${PIP[@]}" -r requirements-mac.txt ;;
  intel)     "${PIP[@]}" -r requirements-intel.txt ;;
  intel-old) "${PIP[@]}" -r requirements-intel-old.txt
             "${PIP[@]}" --no-deps faster-whisper ;;
esac

# Scripture's own window (pywebview). Optional: if it can't be installed the app opens the panel
# in a browser instead. Not on 10.12-10.14 (that Mac only runs ProPresenter). proxy_tools is pure
# Python but only comes as source, so it is the one package allowed to build.
if [ "$kind" != intel-old ]; then
  "${PIP[@]}" --no-binary proxy_tools -r requirements-window.txt \
    || echo "Note: couldn't add Scripture's own window; it will open in your browser instead."
fi

[ -f data/bible.sqlite ] || .venv/bin/python scripts/build_bible_db.py --translation KJV
if [ "$kind" = mlx ] && [ ! -f data/verses.npy ] && [ ! -f data/verses.faiss ]; then
  .venv/bin/python scripts/build_index.py
fi
# Intel (10.15+): paraphrase matching through onnxruntime. Reading all 31,000 verses once takes
# a few minutes on these Macs. If anything fails the install still succeeds, paraphrase is just
# off (spoken references and exact quotes still work). Not on 10.12-10.14: no onnxruntime there.
if [ "$kind" = intel ] && [ ! -f data/verses.npy ]; then
  echo "Preparing paraphrase matching (one time; roughly 5-10 minutes on this Mac, please wait) ..."
  .venv/bin/python scripts/build_index.py ||
    echo "Note: paraphrase matching is off on this Mac; references and exact quotes still work."
fi

# Backup speech models, so a Sunday never needs internet to fall back. Slow on a slow
# connection, so say so; a failed download only warns (the app downloads it when needed).
echo "Downloading the speech models (a few GB the first time; this can take a while) ..."
.venv/bin/python scripts/download_models.py "$kind" ||
  echo "Some speech models could not be downloaded; Scripture will fetch them when needed."

# The Scripture app icon: double-click to start (no Terminal needed after this).
ask() {  # ask "question" -> 0 for yes; "no" when nobody is there to answer
  local a=""
  [ -t 0 ] && read -r -p "$1 [y/N] " a
  [[ "$a" =~ ^[Yy] ]]
}
ask_yes() {  # same, but Return means yes
  local a="y"
  [ -t 0 ] && read -r -p "$1 [Y/n] " a
  [[ ! "$a" =~ ^[Nn] ]]
}
opts=()
ask_yes "Put Scripture in the Dock?" && opts+=(--dock)
ask "Open Scripture automatically when this Mac logs in?" && opts+=(--login)
bash scripts/make_app.sh ${opts[@]+"${opts[@]}"}
echo
echo "Done. Open Scripture from Applications (or the Dock). The first time, allow the"
echo "microphone when macOS asks. The speech model downloads on the first Start listening."
