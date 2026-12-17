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
      --sub-langs "en,en-US,en-GB,en-orig" --sub-format vtt -o "$OUT/$ID.%(ext)s")
# Not "en.*": that also matches YouTube's machine-translated tracks (en-de, en-fr, ...), and one
# rate-limited (HTTP 429) translated track is enough to fail the whole fetch.
if [[ "$WITH_COMMENTS" == "--comments" ]]; then
  ARGS+=(--write-comments --extractor-args "youtube:max_comments=100,all,0;comment_sort=top")
fi
if ! "$YTDLP" "${ARGS[@]}" "$URL"; then
  # A failed subtitle track shouldn't lose the metadata: carry on if the info.json was written.
  [[ -s "$OUT/$ID.info.json" ]] || { echo "yt-dlp failed and wrote no metadata for $ID" >&2; exit 1; }
  echo "WARNING: yt-dlp reported an error (see above); continuing with what was fetched" >&2
fi

"$ROOT/.venv/bin/python" -I "$ROOT/scripts/summarize.py" "$OUT" "$ID"
echo "Done: $OUT"
