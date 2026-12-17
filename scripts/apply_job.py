#!/usr/bin/env python3
"""Supervisor only: merge a checked job into the shared log, then rebuild the site.

Usage: .venv/bin/python -I scripts/apply_job.py <videoId>

1. Runs check_review.py on the job; stops if it fails.
2. Appends the job's ## Log row to log.csv (refuses if that video_id + revision is already there).
3. Sets the job's status to "applied".
4. Rebuilds the site.
channels.md, CALIBRATION.md and issues.md are NOT touched: those need judgment, so the supervisor edits them.
"""
import csv
import io
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def page_link(vid: str) -> str:
    """The review page's address: SITE_URL if set, else a local web-server config (lws.caddy), else the file."""
    base = os.environ.get("SITE_URL", "").rstrip("/")
    caddy = ROOT / "lws.caddy"
    if not base and caddy.exists():
        m = re.search(r"https?://[A-Za-z0-9.-]+", caddy.read_text(encoding="utf-8"))
        base = m.group(0) if m else ""
    return f"{base}/v/{vid}.html" if base else (ROOT / "site" / "v" / f"{vid}.html").as_uri()


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    vid = sys.argv[1]
    job = ROOT / "jobs" / f"{vid}.md"
    if not job.exists():
        sys.exit(f"no {job.relative_to(ROOT)}")
    check = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/check_review.py"), vid], cwd=ROOT)
    if check.returncode:
        sys.exit("check failed: fix the job (or return it to the worker) before applying")

    text = job.read_text(encoding="utf-8")
    line = re.search(r"## Log row.*?```csv\s*\n(.*?)\n```", text, re.S).group(1).strip()
    new = next(csv.reader(io.StringIO(line)))
    with open(ROOT / "log.csv", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    rec = dict(zip(header, new))
    if any(r[1] == rec["video_id"] and r[2] == rec["revision"] for r in rows[1:]):
        sys.exit(f"log.csv already has {rec['video_id']} revision {rec['revision']}: bump the revision for a re-score")
    with open(ROOT / "log.csv", "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(new)
    job.write_text(re.sub(r"^status:.*$", "status: applied", text, count=1, flags=re.M), encoding="utf-8")
    print(f"appended {rec['video_id']} rev {rec['revision']} to log.csv; job marked applied")

    subprocess.run([sys.executable, "-I", str(ROOT / "scripts/build_site.py")], cwd=ROOT, check=True)
    print(f"page: {page_link(vid)}")
    print("still to do by hand: channels.md, CALIBRATION.md, issues.md")


if __name__ == "__main__":
    main()
