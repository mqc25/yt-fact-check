#!/usr/bin/env python3
"""Supervisor only: merge a checked job into the shared log, then rebuild the site.

Usage: .venv/bin/python -I scripts/apply_job.py <videoId>
       .venv/bin/python -I scripts/apply_job.py --upgrade-log   # only before adding a revision row by hand (hold the merge lock)

1. Runs check_review.py on the job; stops if it fails.
2. Takes the merge lock (scripts/share.py), waiting up to a minute if another repo copy sharing data/ has it.
3. Appends the job's ## Log row to log.csv (refuses if that video_id + revision is already there). If the rubric has gained
   a column since log.csv was made, adds it first, blank for the rows already there.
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
from check_review import log_fields  # noqa: E402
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


def upgrade_log() -> None:
    """Give log.csv the current columns, blank in the rows already there. Changes nothing if a row doesn't fit."""
    log, fields = DATA / "log.csv", log_fields()
    with open(log, encoding="utf-8-sig", newline="") as f:  # a spreadsheet program may have added a byte-order mark
        header, *rows = [row for row in csv.reader(f) if row]
    if header == fields:
        return
    if set(header) - set(fields):
        sys.exit(f"log.csv has columns this copy doesn't know ({', '.join(sorted(set(header) - set(fields)))}): update this copy of the repo first")
    for n, row in enumerate(rows, 2):
        if len(row) != len(header):
            sys.exit(f"log.csv record {n} has {len(row)} fields, its header has {len(header)}: fix that row first")
    tmp = log.with_name("log.csv.new")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fields, restval="")
        out.writeheader()
        out.writerows(dict(zip(header, row)) for row in rows)
    tmp.replace(log)  # in one step, so nobody reads a half-written log
    print(f"log.csv: added {', '.join(k for k in fields if k not in header)} (blank in the {len(rows)} rows already there)")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--upgrade-log":
        if not holds("merge"):
            sys.exit("take the merge lock first: scripts/share.py lock")
        upgrade_log()
        return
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
    rec = dict(zip(log_fields(), new))
    with open(DATA / "log.csv", encoding="utf-8", newline="") as f:
        if any((r["video_id"], r["revision"]) == (rec["video_id"], rec["revision"]) for r in csv.DictReader(f)):
            sys.exit(f"log.csv already has {rec['video_id']} revision {rec['revision']}: bump the revision for a re-score")
    upgrade_log()
    with open(DATA / "log.csv", "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(new)
    job.write_text(re.sub(r"^status:.*$", "status: applied", text, count=1, flags=re.M), encoding="utf-8")
    print(f"appended {rec['video_id']} rev {rec['revision']} to log.csv; job marked applied")

    subprocess.run([sys.executable, "-I", str(ROOT / "scripts/build_site.py")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
