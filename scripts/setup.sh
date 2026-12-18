#!/usr/bin/env bash
# Create the project's Python environment in .venv/, install requirements.txt into it,
# and create the local review-data files from templates/data/ if they don't exist yet.
# Usage: scripts/setup.sh            (safe to re-run; upgrades to the pinned versions)
#        scripts/setup.sh --audio    (also installs requirements-audio.txt for scripts/voice_check.py, about 1 GB)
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
fi

# Put the bundled ffmpeg (imageio-ffmpeg) on the venv's PATH as .venv/bin/ffmpeg, for scripts/frames.py.
ln -sf "$("$PY" -I -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" "$VENV/bin/ffmpeg"

# Review data is local-only (git-ignored). On a fresh clone, start from the empty templates.
mkdir -p "$ROOT/reviews" "$ROOT/jobs"
for f in log.csv channels.md issues.md CALIBRATION.md; do
  [[ -e "$ROOT/$f" ]] || { cp "$ROOT/templates/data/$f" "$ROOT/$f"; echo "Created $f from templates/data/"; }
done
echo "Ready: $VENV"
echo "Next: .venv/bin/python -I scripts/doctor.py   (checks the tools and what your agent needs)"
