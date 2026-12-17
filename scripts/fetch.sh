#!/usr/bin/env bash
# Fetch metadata + transcript for a YouTube video into cache/<id>/.
# Usage: scripts/fetch.sh <youtube-url> [--comments]
# Uses the project's .venv (create it with scripts/setup.sh).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
URL="${1:?usage: fetch.sh <url> [--comments]}"
WITH_COMMENTS="${2:-}"

YTDLP="$ROOT/.venv/bin/yt-dlp"
if [[ ! -x "$YTDLP" ]]; then
  echo "yt-dlp not found in .venv. Run scripts/setup.sh first." >&2
  exit 2
fi
export PATH="$ROOT/.venv/bin:$PATH"   # so yt-dlp finds deno (its JS runtime) in the venv

ID="$("$YTDLP" --get-id "$URL" | head -1)"
OUT="$ROOT/cache/$ID"
mkdir -p "$OUT"

ARGS=(--skip-download --write-info-json --write-subs --write-auto-subs
      --sub-langs "en.*,en" --sub-format vtt -o "$OUT/$ID.%(ext)s")
if [[ "$WITH_COMMENTS" == "--comments" ]]; then
  ARGS+=(--write-comments --extractor-args "youtube:max_comments=100,all,0;comment_sort=top")
fi
"$YTDLP" "${ARGS[@]}" "$URL"

"$ROOT/.venv/bin/python" -I "$ROOT/scripts/summarize.py" "$OUT" "$ID"
echo "Done: $OUT"
