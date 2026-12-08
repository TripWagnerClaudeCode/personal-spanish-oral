#!/usr/bin/env bash
# One-time setup on a Mac (Apple Silicon). From this folder run:  ./setup_mac.sh
set -euo pipefail

[ "$(uname -s)" = "Darwin" ] || { echo "This script is for macOS."; exit 1; }
# Apple Silicon only: onnxruntime 1.30.0 and av 19 (pinned) have no Intel-Mac build.
# hw.optional.arm64 is 1 on Apple Silicon even when Terminal runs under Rosetta.
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" != "1" ]; then
  echo "This Mac has an Intel processor. Spanish Practice needs a Mac with Apple Silicon"
  echo "(M1 or later): some of the pinned packages (onnxruntime) have no Intel-Mac build."
  exit 1
fi
if [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = "1" ]; then
  if [ -z "${SPANISH_SETUP_REEXEC:-}" ]; then
    echo "This Terminal runs in Intel mode (Rosetta); running the setup as Apple Silicon instead."
    SPANISH_SETUP_REEXEC=1 exec arch -arm64 /bin/bash "$0"
  fi
  echo "This Terminal runs in Intel mode (Rosetta). Turn off \"Open using Rosetta\" for"
  echo "Terminal (Finder > Applications > Utilities > Terminal > Get Info), then try again."
  exit 1
fi
# The pinned onnxruntime and av wheels are built for macOS 14 (Sonoma) and later.
macos="$(SYSTEM_VERSION_COMPAT=0 sw_vers -productVersion 2>/dev/null || echo 0)"
major="${macos%%.*}"
case "$major" in ''|*[!0-9]*) major=0 ;; esac
if [ "$major" -lt 14 ]; then
  echo "Spanish Practice needs macOS 14 Sonoma or later; this Mac has macOS $macos."
  echo "Some of the pinned packages (onnxruntime, av) are only built for macOS 14 and later."
  echo "Update macOS (Apple menu > System Settings > General > Software Update), then"
  echo "run ./setup_mac.sh again."
  exit 1
fi

cd "$(dirname "$0")"
# uv installs Python and the packages. If it is missing, offer the official
# installer (https://docs.astral.sh/uv/), which puts it in ~/.local/bin.
find_uv() {
  command -v uv 2>/dev/null && return 0
  for c in "${XDG_BIN_HOME:-$HOME/.local/bin}/uv" "$HOME/.local/bin/uv"; do
    [ -x "$c" ] && { echo "$c"; return 0; }
  done
  return 0
}
UV="$(find_uv)"
if [ -z "$UV" ]; then
  echo "This setup needs uv, a small tool that installs Python and the packages."
  answer=""
  read -r -p "Install it now with the official installer from astral.sh? [y/N] " answer || answer=""
  case "$answer" in
    [yY]*)
      if ! curl -LsSf https://astral.sh/uv/install.sh | sh; then
        echo "Installing uv failed. Check the internet connection and run ./setup_mac.sh again."
        exit 1
      fi
      UV="$(find_uv)"
      [ -n "$UV" ] || UV="$HOME/.local/bin/uv"
      [ -x "$UV" ] || { echo "uv is not at $UV after installing. Open a new Terminal window and run ./setup_mac.sh again."; exit 1; }
      ;;
    *)
      echo "Install uv (https://docs.astral.sh/uv/ or: brew install uv), then run ./setup_mac.sh again."
      exit 1
      ;;
  esac
fi

echo "== Python environment (.venv, exact versions from requirements.lock)"
# uv's own Python 3.12: Homebrew's python3.12 has no tkinter (the window needs it).
# --allow-existing lets this script be re-run; it repoints an older .venv too.
uv_failed() {
  echo
  echo "$1 failed (see the message above). Check the internet connection and run"
  echo "./setup_mac.sh again. If uv says an option is unknown, uv is too old: update it"
  echo "(brew upgrade uv, or: uv self update) and run ./setup_mac.sh again."
  exit 1
}
"$UV" python install 3.12 || uv_failed "Installing Python 3.12"
"$UV" venv --managed-python --allow-existing --python 3.12 .venv || uv_failed "Making .venv"
"$UV" pip install --python .venv/bin/python -r requirements.lock || uv_failed "Installing the packages"

echo "== Kokoro voice models -> models/"
# Same files as the Windows install; checked against the hashes it verified.
BASE="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
mkdir -p models
fetch() {
  local f="$1" sum="$2"
  if [ -f "models/$f" ] && echo "$sum  models/$f" | shasum -a 256 -c --status; then
    echo "$f already here"
    return
  fi
  echo "Downloading $f ..."
  if ! curl -fL --retry 3 -o "models/$f.part" "$BASE/$f"; then
    rm -f "models/$f.part"
    echo "Downloading $f failed. Check the internet connection and run ./setup_mac.sh again."
    exit 1
  fi
  if ! echo "$sum  models/$f.part" | shasum -a 256 -c --status; then
    rm -f "models/$f.part"
    echo "Checksum mismatch for $f: deleted it. Do not use a file that fails this check."
    exit 1
  fi
  mv -f "models/$f.part" "models/$f"
  echo "$f OK"
}
fetch kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
fetch voices-v1.0.bin  bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d

chmod +x "Spanish Practice.command"

echo "== Whisper speech model (scores what you say; about 470 MB, downloaded once)"
if ! .venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"; then
  echo "Downloading the Whisper model failed. Check the internet connection and run ./setup_mac.sh again."
  exit 1
fi

# Unit tests are for development; run them with  RUN_TESTS=1 ./setup_mac.sh
if [ "${RUN_TESTS:-}" = "1" ]; then
  echo "== Checking it all works"
  echo "   One test opens the microphone for a moment: if macOS asks to let"
  echo "   Terminal use the microphone, click Allow (the app needs it)."
  if ! .venv/bin/python -m unittest discover -s tests; then
    echo
    echo "Setup finished, but some tests failed (see above). The app may still work: try it."
    exit 2
  fi
fi

echo
echo "Done. Double-click 'Spanish Practice.command' to start."
echo "If macOS asks to let Terminal use the microphone, allow it. If you clicked"
echo "Don't Allow: System Settings > Privacy & Security > Microphone > Terminal."
