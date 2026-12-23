#!/usr/bin/env bash
# Create the project's Python environment in .venv/, install requirements.txt into it,
# and create the local review-data files in data/ from templates/data/ if they don't exist yet.
# Usage: scripts/setup.sh            (safe to re-run; upgrades to the pinned versions)
#        scripts/setup.sh --audio    (also installs requirements-audio.txt for scripts/voice_check.py, about 1 GB)
#        scripts/setup.sh --audio-gpu    (the same, but with PyTorch for an NVIDIA GPU: several GB)
#
# Works without the system python3-venv / python3-pip packages: the venv is created
# --without-pip and pip is bootstrapped from the official get-pip.py.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"

if [[ ! -x "$PY" ]]; then
  python3 -m venv --without-pip "$VENV"
fi

if ! "$PY" -m pip --version >/dev/null 2>&1; then
  if "$PY" -c "import ensurepip" 2>/dev/null; then
    "$PY" -m ensurepip --upgrade
  else
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "$TMP/get-pip.py"
    "$PY" "$TMP/get-pip.py" --quiet
  fi
fi

"$PY" -m pip install --quiet --upgrade -r "$ROOT/requirements.txt"
if [[ "${1:-}" == "--audio" ]]; then
  "$PY" -m pip install --quiet --upgrade -r "$ROOT/requirements-audio.txt"
elif [[ "${1:-}" == "--audio-gpu" ]]; then
  "$PY" -m pip install --quiet --upgrade -r "$ROOT/requirements-audio-gpu.txt"
fi

# Put the bundled ffmpeg (imageio-ffmpeg) on the venv's PATH as .venv/bin/ffmpeg, for scripts/frames.py.
ln -sf "$("$PY" -I -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" "$VENV/bin/ffmpeg"

# Review data is local-only (git-ignored) and lives in data/. Older versions kept it in the project root: move it.
DATA="$ROOT/data"
if [[ -L "$DATA" && ! -e "$DATA/log.csv" ]]; then
  # Never start an empty history behind a link: the share may just not be mounted.
  echo "ERROR: data/ is a link to $(readlink "$DATA"), but there is no log.csv there. Is the share mounted?" >&2
  echo "To start a new shared history, copy the files from templates/data/ into it first." >&2
  exit 1
fi
mkdir -p "$DATA"
for f in log.csv channels.md issues.md CALIBRATION.md reviews jobs; do
  [[ -e "$ROOT/$f" ]] || continue
  if [[ -e "$DATA/$f" ]]; then
    echo "WARNING: both $f and data/$f exist. Only data/$f is used; merge or remove the old one." >&2
  else
    mv "$ROOT/$f" "$DATA/$f"
    echo "Moved $f to data/"
  fi
done
# On a fresh clone, start from the empty templates.
mkdir -p "$DATA/reviews" "$DATA/jobs" "$DATA/summaries"
for f in log.csv channels.md issues.md CALIBRATION.md; do
  [[ -e "$DATA/$f" ]] || { cp "$ROOT/templates/data/$f" "$DATA/$f"; echo "Created data/$f from templates/data/"; }
done
echo "Ready: $VENV"
echo "Next: .venv/bin/python -I scripts/doctor.py   (checks the tools and what your agent needs)"
