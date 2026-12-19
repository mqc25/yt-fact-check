#!/usr/bin/env python3
"""Supervisor only: merge a checked job into the shared log, then rebuild the site.

Usage: .venv/bin/python -I scripts/apply_job.py <videoId>

1. Runs check_review.py on the job; stops if it fails.
2. Takes the merge lock (scripts/share.py), waiting up to a minute if another repo copy sharing data/ has it.
3. Appends the job's ## Log row to log.csv (refuses if that video_id + revision is already there).
4. Sets the job's status to "applied".
5. Rebuilds the site and releases the claim on the video. The merge lock stays: run "share.py unlock" after the edits below.
channels.md, CALIBRATION.md and issues.md are NOT touched: those need judgment, so the supervisor edits them.
"""
import csv
import io
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from share import HELD, blocked, drop, holds, lock_merge, read, LOCKS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"  # all review data: the one folder to copy to carry this project's history elsewhere


def running_server() -> str:
    """The address scripts/serve.py wrote to .site_url, if that server still answers."""
    f = ROOT / ".site_url"
    if not f.exists():
        return ""
    url = f.read_text(encoding="utf-8").strip().rstrip("/")
    try:
        urllib.request.urlopen(f"{url}/index.html", timeout=2).close()
        return url
    except (OSError, ValueError):
        return ""  # stale file: the server was killed without cleaning up


def page_link(vid: str) -> str:
    """The review page's address, first match wins: SITE_URL, a running scripts/serve.py,
    a local web-server config (lws.caddy), else the file itself."""
    base = os.environ.get("SITE_URL", "").rstrip("/") or running_server()
    caddy = ROOT / "lws.caddy"
    if not base and caddy.exists():
        m = re.search(r"https?://[A-Za-z0-9.-]+", caddy.read_text(encoding="utf-8"))
        base = m.group(0) if m else ""
    return f"{base}/v/{vid}.html" if base else (ROOT / "site" / "v" / f"{vid}.html").as_uri()


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    vid = sys.argv[1]
    job = DATA / "jobs" / f"{vid}.md"
    if not job.exists():
        sys.exit(f"no {job.relative_to(ROOT)}")
    check = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/check_review.py"), vid], cwd=ROOT)
    if check.returncode:
        sys.exit("check failed: fix the job (or return it to the worker) before applying")

    had_lock = holds("merge")
    lock_merge()
    try:
        merge(vid, job)
    except BaseException:
        if not had_lock:
            drop("merge")
        raise
    drop(f"claim-{vid}")
    print(f"page: {page_link(vid)}")
    print("still to do by hand: channels.md, CALIBRATION.md, issues.md (re-read them first: another copy may have "
          "changed them).\nThis copy holds the merge lock: when done, run scripts/share.py unlock")


def merge(vid: str, job: Path) -> None:
    claimed = read(LOCKS / f"claim-{vid}")
    if claimed and not holds(f"claim-{vid}"):
        print(blocked(f"claim-{vid}", claimed), file=sys.stderr)
        sys.exit(HELD)
    text = job.read_text(encoding="utf-8")
    line = re.search(r"## Log row.*?```csv\s*\n(.*?)\n```", text, re.S).group(1).strip()
    new = next(csv.reader(io.StringIO(line)))
    with open(DATA / "log.csv", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    rec = dict(zip(header, new))
    if any(r[1] == rec["video_id"] and r[2] == rec["revision"] for r in rows[1:]):
        sys.exit(f"log.csv already has {rec['video_id']} revision {rec['revision']}: bump the revision for a re-score")
    with open(DATA / "log.csv", "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(new)
    job.write_text(re.sub(r"^status:.*$", "status: applied", text, count=1, flags=re.M), encoding="utf-8")
    print(f"appended {rec['video_id']} rev {rec['revision']} to log.csv; job marked applied")

    subprocess.run([sys.executable, "-I", str(ROOT / "scripts/build_site.py")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
