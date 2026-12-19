#!/usr/bin/env bash
# Installed as .venv/bin/<tool> on Windows: runs the same tool inside the yt-review-tools container, so the commands
# in AGENTS.md work unchanged from Git Bash.
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
name=yt-review-tools
if [[ "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null)" != true ]]; then
  if ! (cd "$root/docker" && docker compose up -d) >&2; then
    echo "The $name container isn't running. Is Docker Desktop started, and the share's computer on? (docker/connect-share.ps1 sets it up)" >&2
    exit 125
  fi
fi
dir="$PWD"; [[ "$dir" == "$root" || "$dir" == "$root"/* ]] || dir="$root"
pass=()
while IFS= read -r v; do pass+=(-e "$v"); done < <(compgen -e | grep '^YTR_')
exec docker exec -i -w "$dir" "${pass[@]}" "$name" "$root/.venv/bin/$(basename "$0")" "$@"
