#!/usr/bin/env bash
# Keep this copy of the repo in sync with GitHub (background service: Linux with systemd).
# Usage: scripts/auto_sync.sh install [--push] | remove | status | now [--push]
#
# install checks every 5 minutes while you are logged in; now checks once. It pulls only when that is safe: on the
# main branch, with no uncommitted edits, and no review running in this copy (so the rules never change halfway).
# Otherwise it says why and tries again next time. Updates the Python packages too if their pins changed.
# With --push it also pushes your commits once the newest is 5 minutes old (time to undo one), unless they contain
# something private: see private_content below. It never commits, and never merges when both sides have new commits.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
NAME=yt-fact-check-sync
SITE=yt-fact-check-site.service
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

private_content() {
  # Says what must not be published in the commits $1, or nothing if they are fine.
  local names added text known email
  names="$(git log -m --name-only --format= "$1")"
  added="$(git log -m -p --format= "$1" | grep -a '^+' || true)"
  text="$added"$'\n'"$(git log --format=%B "$1")"
  if grep -qE '^(data|reviews|jobs|cache|site|\.secrets|\.models|\.venv)(/|$)|^(log\.csv|channels\.md|issues\.md|CALIBRATION\.md|\.copy_id.*)$' <<<"$names"; then
    echo "review data or local files"
  fi
  if [[ ! -e data/log.csv ]]; then
    echo "possibly reviewed video ids (data/ can't be read to check)"
  elif grep -qaF -f <("$PY" -I -c 'import csv; [print(r["video_id"]) for r in csv.DictReader(open("data/log.csv", encoding="utf-8"))]') <<<"$text"; then
    echo "the id of a reviewed video"
  fi
  ! grep -qaF -- "$HOME" <<<"$text" || echo "your home folder path"
  known="$(git log --format='%ae%n%ce' "${1%%..*}")"
  while read -r email; do
    grep -qxF -- "$email" <<<"$known" || echo "an email address that isn't public yet"
  done < <(git log --format='%ae%n%ce' "$1" | sort -u)
}

push_own() {
  local range="$1..HEAD" found
  if (( $(date +%s) - $(git log -1 --format=%ct) < 300 )); then
    echo "Waiting: your newest commit is under 5 minutes old."; return
  fi
  found="$(private_content "$range")" || { echo "NOT PUSHED: the privacy check failed to run."; return; }
  if [[ -n "$found" ]]; then
    echo "NOT PUSHED: your commits contain $(paste -sd, <<<"$found" | sed 's/,/, /g'). Fix them, or push by hand."; return
  fi
  if timeout 120 git push --quiet origin HEAD:main; then
    echo "Pushed $(git rev-list --count "$range") commit(s): GitHub is at $(git log -1 --format='%h %s')"
  else
    echo "Skipped: the push failed (see above)."
  fi
}

sync_now() {
  cd "$ROOT"
  export GIT_TERMINAL_PROMPT=0  # never wait for a password in the background
  local todo before after changed flag=""
  todo="$(git rev-parse --absolute-git-dir)/setup-needed"  # left behind if a package update fails
  [[ "$(git branch --show-current)" == main ]] || { echo "Skipped: not on the main branch."; return; }
  timeout 60 git fetch --quiet origin main || { echo "Skipped: GitHub can't be reached."; return; }
  before="$(git rev-parse HEAD)"; after="$(git rev-parse FETCH_HEAD)"
  if [[ "$before" != "$after" ]]; then
    if git merge-base --is-ancestor "$after" "$before"; then
      if [[ "${1:-}" == --push ]]; then push_own "$after"
      else echo "Nothing to pull. This copy has commits that aren't pushed."; fi
    elif ! git merge-base --is-ancestor "$before" "$after"; then
      echo "Skipped: this copy and GitHub both have new commits. Merge them by hand (git pull)."; return
    elif [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
      echo "Skipped: new commits are waiting, but there are uncommitted edits here."; return
    elif ! "$PY" -I scripts/share.py busy; then
      echo "Skipped: new commits are waiting, but a review is running here."; return
    else
      changed="$(git diff --name-only "$before" "$after")"
      ! grep -q '^requirements' <<<"$changed" || touch "$todo"
      git merge --quiet --ff-only "$after" || { echo "Skipped: git could not update the files (see above)."; return; }
      echo "Pulled $(git rev-list --count "$before..$after") commit(s): now at $(git log -1 --format='%h %s')"
      if grep -q '^scripts/build_site.py$' <<<"$changed"; then
        systemctl --user try-restart "$SITE" 2>/dev/null || true  # it runs the old code until restarted
      fi
    fi
  fi
  if [[ -e "$todo" ]]; then
    case "$("$PY" -I -c 'import importlib.metadata as m; print(m.version("torch"))' 2>/dev/null || true)" in
      "") ;;
      *+cu*) flag=--audio-gpu ;;
      *) flag=--audio ;;
    esac
    if scripts/setup.sh $flag; then
      rm -f "$todo"
    else
      echo "Updating the Python packages failed: trying again next time."
    fi
  fi
}

case "${1:-}" in
  now) sync_now "${2:-}" ;;
  install)
    [[ "${2:-}" =~ ^(--push)?$ ]] || { echo "Unknown option: $2" >&2; exit 1; }
    [[ -x "$PY" ]] || { echo "Run scripts/setup.sh first." >&2; exit 1; }
    ESC="${ROOT//%/%%}"  # systemd expands %
    mkdir -p "$UNITS"
    cat > "$UNITS/$NAME.service" <<UNIT
[Unit]
Description=Sync yt-fact-check with GitHub

[Service]
Type=oneshot
ExecStart="$ESC/scripts/auto_sync.sh" now ${2:-}
Nice=10
UNIT
    cat > "$UNITS/$NAME.timer" <<UNIT
[Unit]
Description=Check GitHub for new yt-fact-check commits

[Timer]
OnActiveSec=5s
OnUnitInactiveSec=5min

[Install]
WantedBy=timers.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --quiet "$NAME.timer"
    systemctl --user restart "$NAME.timer"
    echo "Running: this copy now $([[ -n "${2:-}" ]] && echo "pulls from and pushes to" || echo "pulls from") GitHub. Log: journalctl --user -u $NAME"
    ;;
  remove)
    systemctl --user disable --now --quiet "$NAME.timer" 2>/dev/null || true
    rm -f "$UNITS/$NAME.timer" "$UNITS/$NAME.service"
    systemctl --user daemon-reload
    echo "Removed. Use git pull and git push from now on."
    ;;
  status)
    systemctl --user list-timers --no-pager "$NAME.timer"
    journalctl --user -u "$NAME" -n 10 --no-pager -o short
    ;;
  *)
    sed -n '2,9p' "$0" | cut -c3-
    exit 1
    ;;
esac
exit  # git may have replaced this file meanwhile: read no further
