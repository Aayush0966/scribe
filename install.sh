#!/usr/bin/env bash
# scribe installer — Linux + PipeWire only.
# Creates .venv, installs dependencies, downloads the speech model (~650 MB),
# points the scribe shebang at the venv python, and symlinks scribe into
# ~/.local/bin so it works from anywhere. No sudo needed.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
MODEL_NAME="sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
MODEL_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/${MODEL_NAME}.tar.bz2"

fail() { echo "error: $*" >&2; exit 1; }

echo "== scribe installer =="

# --- prerequisites -----------------------------------------------------------
command -v python3 >/dev/null 2>&1 || fail "python3 not found — install Python 3.11 or newer"
PY_MAJOR=$(python3 -c "import sys; print(sys.version_info.major)")
PY_MINOR=$(python3 -c "import sys; print(sys.version_info.minor)")
if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]; }; then
    fail "Python 3.11+ is required (found $PY_MAJOR.$PY_MINOR) — scribe uses tomllib"
fi
for cmd in curl tar pactl parec; do
    command -v "$cmd" >/dev/null 2>&1 || fail "$cmd not found — install PipeWire (pipewire-pulse / pulseaudio-utils) and curl"
done
echo "prerequisites ok (python $PY_MAJOR.$PY_MINOR, curl, tar, pactl, parec)"

# --- virtualenv + dependencies ------------------------------------------------
if [ ! -x "$DIR/.venv/bin/python" ]; then
    echo "creating virtualenv..."
    python3 -m venv "$DIR/.venv" || fail "could not create .venv — install python3-venv (Debian/Ubuntu) or python3-full"
fi
echo "installing dependencies (this takes a minute)..."
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"

# --- speech model -------------------------------------------------------------
if [ -f "$DIR/models/$MODEL_NAME/tokens.txt" ]; then
    echo "model already present, skipping download"
else
    echo "downloading the speech model (~650 MB, one time)..."
    mkdir -p "$DIR/models"
    TMP_ARCHIVE="$DIR/models/${MODEL_NAME}.tar.bz2"
    curl -fL --progress-bar -o "$TMP_ARCHIVE" "$MODEL_URL" \
        || fail "model download failed — check your connection and try again"
    tar -xjf "$TMP_ARCHIVE" -C "$DIR/models"
    rm -f "$TMP_ARCHIVE"
    [ -f "$DIR/models/$MODEL_NAME/tokens.txt" ] \
        || fail "model extracted but tokens.txt is missing — the release layout may have changed"
    echo "model ready"
fi

# --- wire up the CLI -----------------------------------------------------------
# The scribe file ships with a generic #!/usr/bin/env python3 shebang;
# point it at this project's venv python so it always uses the right deps.
sed -i "1s|.*|#!$DIR/.venv/bin/python|" "$DIR/scribe"
chmod +x "$DIR/scribe" "$DIR/install.sh" "$DIR/run.sh" "$DIR/start-server.sh"

mkdir -p "$HOME/.local/bin"
ln -sf "$DIR/scribe" "$HOME/.local/bin/scribe"
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "note: $HOME/.local/bin is not on your PATH — add it or run scribe by its full path" ;;
esac

echo
echo "installed. Next steps:"
echo "  1. scribe setup     # pick your mic + meeting-audio sources"
echo "  2. scribe live      # start a meeting — words appear as they're said"
echo
echo "Your transcripts save to $DIR/transcripts/YYYY-MM-DD/ and never leave this machine."
