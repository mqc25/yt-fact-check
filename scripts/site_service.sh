#!/usr/bin/env bash
# Keep site/ up to date in the background, for when your own web server serves it (Linux with systemd).
# Usage: scripts/site_service.sh install | remove | status
#
# Runs "scripts/build_site.py --watch" as a user service: no sudo, starts when you log in, restarts if it fails.
# You don't need it with scripts/serve.py, which does the same while it runs.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME=yt-fact-check-site.service
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$NAME"

case "${1:-}" in
  install)
    [[ -x "$ROOT/.venv/bin/python" ]] || { echo "Run scripts/setup.sh first." >&2; exit 1; }
    ESC="${ROOT//%/%%}"  # systemd expands %
    mkdir -p "$(dirname "$UNIT")"
    cat > "$UNIT" <<UNIT_FILE
[Unit]
Description=Rebuild the yt-fact-check site when its data changes

[Service]
ExecStart="$ESC/.venv/bin/python" -I "$ESC/scripts/build_site.py" --watch
Restart=always
RestartSec=10
Nice=10

[Install]
WantedBy=default.target
UNIT_FILE
    systemctl --user daemon-reload
    systemctl --user enable --quiet "$NAME"
    systemctl --user restart "$NAME"
    echo "Running: site/ now follows data/. Log: journalctl --user -u $NAME"
    ;;
  remove)
    systemctl --user disable --now --quiet "$NAME" 2>/dev/null || true
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "Removed. site/ is only rebuilt by scripts/build_site.py and scripts/apply_job.py now."
    ;;
  status)
    systemctl --user status --no-pager "$NAME"
    ;;
  *)
    sed -n '2,6p' "$0" | cut -c3-
    exit 1
    ;;
esac
