#!/usr/bin/env bash
# Fetch metadata + transcript for a YouTube video into cache/<id>/.
# Usage: scripts/fetch.sh <youtube-url> [--comments]
# Uses the project's .venv (create it with scripts/setup.sh).
#
# Three small yt-dlp calls instead of one, so a rate-limited caption track (HTTP 429) can't cost the metadata:
#   1. info.json (and comments); 2. manual English captions; 3. only if there are none, one auto-caption track.
# Each call is retried once after a pause. Steps 2-3 reuse the info.json instead of extracting the page again.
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

# Wait for a place in the machine-wide queue (scripts/slots.py), then run again inside it.
if [[ -z "${YTR_IN_SLOT:-}" ]]; then
  YTR_IN_SLOT=1 exec "$ROOT/.venv/bin/python" -I "$ROOT/scripts/slots.py" run page -- "$ROOT/scripts/fetch.sh" "$@"
fi

if [[ "$URL" =~ (v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})([^A-Za-z0-9_-]|$) ]]; then
  ID="${BASH_REMATCH[2]}"
else
  ID="$("$YTDLP" --get-id "$URL" | head -1)"
fi
OUT="$ROOT/cache/$ID"
INFO="$OUT/$ID.info.json"
mkdir -p "$OUT"

retry() {  # run yt-dlp; on failure wait and try once more
  "$YTDLP" "$@" && return 0
  echo "yt-dlp failed; retrying once in 20 s" >&2
  sleep 20
  "$YTDLP" "$@"
}

ARGS=(--skip-download --write-info-json -o "$OUT/$ID.%(ext)s")
if [[ "$WITH_COMMENTS" == "--comments" ]]; then
  ARGS+=(--write-comments --extractor-args "youtube:max_comments=100,all,0;comment_sort=top")
fi
if ! retry "${ARGS[@]}" "$URL"; then
  [[ -s "$INFO" ]] || { echo "yt-dlp failed and wrote no metadata for $ID" >&2; exit 1; }
  echo "WARNING: yt-dlp reported an error (see above); continuing with what was fetched" >&2
fi

SUBS=(--skip-download --load-info-json "$INFO" --sub-format vtt -o "$OUT/$ID.%(ext)s")
# Not "en.*": that also matches YouTube's machine-translated tracks (en-de, en-fr, ...).
retry "${SUBS[@]}" --write-subs --sub-langs "en,en-US,en-GB" \
  || echo "WARNING: manual captions failed (see above)" >&2
for LANG_ in en-orig en; do  # one auto track: the original-language ASR first
  compgen -G "$OUT/$ID*.vtt" > /dev/null && break
  retry "${SUBS[@]}" --write-auto-subs --sub-langs "$LANG_" || echo "WARNING: auto captions ($LANG_) failed" >&2
done
compgen -G "$OUT/$ID*.vtt" > /dev/null || echo "WARNING: no captions fetched; transcript.txt will be missing" >&2

"$ROOT/.venv/bin/python" -I "$ROOT/scripts/summarize.py" "$OUT" "$ID"
echo "Done: $OUT"
