#!/usr/bin/env python3
"""Mechanical checks on one review: the supervisor's first pass, and the worker's self-check.

Usage: .venv/bin/python -I scripts/check_review.py <videoId> [--links]

Checks the report (data/reviews/*_<id>.md) and the scores row: the job hand-off's ## Log row
(data/jobs/<id>.md) if it exists, otherwise the latest log.csv revision for that id.
Also checks the optional summary (data/summaries/<id>.md): sections, times and length.
Prints ERROR / WARN / OK lines and exits 1 if there are any errors.
It checks structure, links and arithmetic only. Whether a claim is TRUE is the supervisor's job.
"""
import csv
import io
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from fractions import Fraction
from math import floor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"  # all review data: the one folder to copy to carry this project's history elsewhere
MARKS = ["✅", "🟡", "❌", "❓"]
FRONT_KEYS = ["video_id", "url", "title", "channel", "upload_date", "duration", "date_reviewed", "revision", "rubric"]
VERDICTS = ["Not assessable", "False", "Misleading", "Mixed", "Mostly reliable", "Reliable"]
MAX_CLAIMS = 15
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")

errors, warns, oks = [], [], []
err, warn, ok = errors.append, warns.append, oks.append


def split_frontmatter(text):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    meta = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.split("#")[0].strip().strip('"')
    return meta, text[end + 4:]


def section(body, heading):
    m = re.search(rf"^## {re.escape(heading)}.*?$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1) if m else ""


def table_rows(text):
    for line in text.splitlines():
        if line.strip().startswith("|"):
            yield [c.strip() for c in line.strip().strip("|").split("|")]


def num(v):
    try:
        return Fraction(v)
    except (TypeError, ValueError):
        return None


def log_fields():
    """The current columns of log.csv. An older data/log.csv lacks the newest until apply_job.py adds them."""
    with open(ROOT / "templates/data/log.csv", encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


def has_balance(row):
    """Whether this row's rubric scores balance (v5 and later)."""
    m = re.fullmatch(r"v(\d+)", row.get("rubric") or "")
    return bool(m) and int(m.group(1)) >= 5


def expected_scores(row):
    """Recompute overall accuracy and verdict from the sub-scores (AGENTS.md rubric).

    v2/v3 round accuracy half up to 0.5; v4 keeps the exact value. The verdicts are the same either way:
    v4's cutoffs (3.25, 3.75) sit exactly where the 0.5 rounding flipped. v5 adds balance, which limits the verdict only.
    """
    c, p, f, s = (num(row[k]) for k in ("acc_core", "acc_precision", "acc_framing", "acc_sourcing"))
    auth = num(row["authenticity"])
    balance = num(row.get("balance")) if has_balance(row) else None
    if None in (c, p, f, s):
        return None, "Not assessable"
    raw = (40 * c + 20 * p + 25 * f + 15 * s) / 100
    exact = row.get("rubric") not in ("v1", "v2", "v3")
    acc = c if c <= 2 else raw if exact else Fraction(floor(raw * 2 + Fraction(1, 2)), 2)
    if c == 1:
        v = "False"
    elif c <= 2 or f <= 2 or any(x is not None and x <= 2 for x in (balance, auth)):
        v = "Misleading"
    elif c == 3 or raw < Fraction(13, 4):  # v3: rounded accuracy <= 3
        v = "Mixed"
    elif raw < Fraction(15, 4) or f == 3 or balance == 3 or p <= 2:  # v3: rounded accuracy = 3.5
        v = "Mostly reliable"
    else:
        v = "Reliable"
    return (acc, raw), v


def fmt(x):
    return f"{float(x):g}"


SUMMARY_SECTIONS = ["In short", "Main points", "Worth watching yourself", "Section by section"]
TIME_RE = re.compile(r"\[(\d+(?::\d\d){1,2})\]")


def seconds(time_text):
    """'12:34', '94:03' or '1:34:03' as seconds; 0 if it isn't a time."""
    if not re.fullmatch(r"\d+(:\d\d){1,2}", time_text or ""):
        return 0
    return sum(int(part) * 60 ** i for i, part in enumerate(reversed(time_text.split(":"))))


def check_summary(text, length):
    """The optional summary of a video that is `length` seconds long (0 = unknown). Returns the links in it."""
    before = len(errors)
    body = split_frontmatter(text)[1]
    for name in SUMMARY_SECTIONS:
        # The exact heading: the site looks for "Section by section" to show it as the detailed version.
        if not re.search(rf"^## {name}[ \t]*$", body, re.M) or not section(body, name).strip():
            err(f"summary: section '## {name}' is missing or empty")
    points = re.split(r"^(?=(?:[-*+]|\d+[.)]) )", section(body, "Main points"), flags=re.M)[1:]
    if not points:
        err("summary: '## Main points' has no list of points")
    for point in points:  # with its wrapped lines, but a time in our own note doesn't count
        if not TIME_RE.search(point.split("**Review:**")[0]):
            err(f"summary: main point without a time like [12:34]: {point.splitlines()[0][:60]}")
    for t in TIME_RE.findall(body):
        if length and seconds(t) > length:
            err(f"summary: [{t}] is after the end of the video")
    parts = re.findall(r"^### (.*)$", section(body, "Section by section"), re.M)
    times = [TIME_RE.match(p) for p in parts]
    if not parts or not all(times):
        err("summary: every part under '## Section by section' needs a heading like '### [12:34] Topic'")
    else:
        starts = [seconds(m.group(1)) for m in times]
        if starts != sorted(starts):
            err("summary: the parts under '## Section by section' are out of order")
        if length and starts[-1] < length * 0.6:
            warn("summary: the last part starts before 60% of the video: is the end covered?")
    detail = len(LINK_RE.sub(r"\1", section(body, "Section by section")).split())
    short = len(LINK_RE.sub(r"\1", body).split()) - detail
    if short > 800:
        warn(f"summary: the short version has {short} words, aim for at most 600")
    if length and not 25 <= detail / (length / 60) <= 60:
        warn(f"summary: 'Section by section' has {detail} words, aim for about {length / 60 * 45:.0f} (45 per minute of video)")
    if len(errors) == before:
        ok(f"summary: {short} words, plus {detail} in {len(parts)} detailed parts")
    return {u for _, u in LINK_RE.findall(body)}


RUBRIC = "v5"  # current rubric version (AGENTS.md); bump together

SOFT_404 = re.compile(r"not found|\b404\b|page you requested|page does not exist|no longer available", re.I)
# A redirect to another host matching this is a bot wall (federalregister.gov -> unblock.federalregister.gov), not a dead page.
# Snapshot hosts: a connection failure there is the archive being down, not the snapshot going dead.
ARCHIVE_HOSTS = {"web.archive.org", "archive.org", "archive.ph", "archive.today"}
BOT_GATE = re.compile(r"unblock|captcha|challenge|are-you-human|bot-?check|validate\.perfdrive", re.I)


def fetch_link(u):
    """Return (code, final_url, soft404_reason). code is an int or an exception class name."""
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (fact-check link checker)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read(65536)
            ctype = r.headers.get("Content-Type", "")
            reason = ""
            if "html" in ctype:
                head = raw.decode("utf-8", "ignore")
                m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
                title = m.group(1).strip() if m else ""
                text = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<[^>]+>", " ", head)
                text = re.sub(r"\s+", " ", text)
                if SOFT_404.search(title):
                    reason = f"title '{title[:60]}'"
                elif len(text) < 3000 and SOFT_404.search(text):  # short page saying "not found"
                    reason = f"short page: '{SOFT_404.search(text).group(0)}'"
            return r.status, r.geturl(), reason
    except urllib.error.HTTPError as e:
        return e.code, u, ""
    except urllib.error.URLError as e:  # DNS, TLS, or a timeout wrapped by urllib
        slow = isinstance(e.reason, TimeoutError) or "timed out" in str(e.reason)
        return ("TimeoutError" if slow else "URLError"), u, ""
    except Exception as e:  # timeout while reading, etc.
        return type(e).__name__, u, ""


def check_links(urls):
    for u in urls:
        code, final, soft = fetch_link(u)
        if code in ("TimeoutError", "URLError", 502, 503, 504):
            if code != "TimeoutError":
                time.sleep(5)  # refused, reset or overloaded: often short-lived (web.archive.org)
            code, final, soft = fetch_link(u)  # one retry
        if isinstance(code, int) and 200 <= code < 400:
            # Soft 404: HTTP 200 with a "not found" page, or a redirect to the site's homepage.
            orig, dest = urllib.parse.urlparse(u), urllib.parse.urlparse(final)
            orig_path, final_path = orig.path.strip("/"), dest.path.strip("/")
            if dest.netloc != orig.netloc and BOT_GATE.search(dest.netloc + "/" + final_path):
                # e.g. federalregister.gov -> unblock.federalregister.gov: a bot wall, not a dead page
                warn(f"link redirects scripts to a bot gate (confirm it opens in a browser): {u} -> {final}")
            elif soft:
                err(f"link soft 404 ({soft}): {u}")
            elif orig_path and not final_path and re.match(r"!?/\w", dest.fragment):
                # e.g. kokkai.ndl.go.jp/txt/… -> /#/detail?minId=…: the page's scripts pick the record, so it can't be checked here
                warn(f"link opens a page inside a script-only site (confirm it opens in a browser): {u} -> {final}")
            elif orig_path and not final_path:
                err(f"link redirects to the site homepage (dead page?): {u} -> {final}")
            continue
        if code in (401, 403, 429):
            warn(f"link {code} (bot-blocked? confirm it opens in a browser): {u}")
        elif code == "TimeoutError":
            warn(f"link {code} twice (slow or bot-blocking site? confirm it opens in a browser): {u}")
        elif code in ("URLError", 502, 503, 504) and urllib.parse.urlparse(u).netloc in ARCHIVE_HOSTS:
            # A snapshot can't go dead; failing twice this way means the archive is down or rate-limiting.
            warn(f"link {code} twice: the archive is unreachable just now (re-check later): {u}")
        else:
            err(f"link {code}: {u}")


def check_balance(row, body, origin):
    value = row.get("balance") or ""
    if (value == "NA") != (row["acc_core"] == "NA"):
        err(f"{origin}: balance must be NA exactly when accuracy is NA, got {value!r}")
    elif value not in ("NA", "1", "2", "3", "4", "5"):
        err(f"{origin}: balance must be 1-5 or NA, got {value!r}")
    m = re.search(r"^\|\s*\**Balance\**\s*\|\s*\**([1-5]|NA)(?![\d.])", section(body, "Scores"), re.M)
    if not m or m.group(1) != value:
        err(f"report's scores table says balance {m.group(1) if m else 'nothing'}, {origin} says {value!r}")
    found = section(body, "Bias check").strip()
    if not found or "(Ask the questions in" in found:
        err("## Bias check is missing, or still has the template's instructions")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        sys.exit(__doc__)
    vid = args[0]
    reports = sorted(DATA.glob(f"reviews/*_{vid}.md"))
    if not reports:
        sys.exit(f"ERROR no report data/reviews/*_{vid}.md")
    report = reports[-1]
    text = report.read_text(encoding="utf-8")
    meta, body = split_frontmatter(text)

    # Frontmatter
    missing = [k for k in FRONT_KEYS if not meta.get(k)]
    if missing:
        err(f"frontmatter missing: {', '.join(missing)}")
    if meta.get("video_id") and meta["video_id"] != vid:
        err(f"frontmatter video_id {meta['video_id']} != {vid}")
    if meta.get("rubric") != RUBRIC:
        warn(f"rubric is {meta.get('rubric')!r}, expected {RUBRIC}")

    # Claims table
    claims = section(body, "Claims checked")
    rows = list(table_rows(claims))
    if not rows or [c.lower() for c in rows[0][:5]][:1] != ["#"]:
        err("claims table header missing (needs columns # | Claim | Core? | Verdict | Source)")
    data = [r for r in rows if r and r[0].isdigit()]
    tally = {m: 0 for m in MARKS}
    core_tally = {m: 0 for m in MARKS}
    claim_urls = []
    for r in data:
        n = r[0]
        if len(r) < 5:
            err(f"claim {n}: expected 5 columns, got {len(r)}")
            continue
        core = r[2].lower()
        if core not in ("core", "minor"):
            err(f"claim {n}: Core? must be 'core' or 'minor', got {r[2]!r}")
        marks = [m for m in MARKS if m in r[3]]
        if len(marks) != 1:
            err(f"claim {n}: verdict must contain exactly one of {' '.join(MARKS)}, got {r[3]!r}")
        else:
            tally[marks[0]] += 1
            if core == "core":
                core_tally[marks[0]] += 1
        src = r[4]
        urls = [u for _, u in LINK_RE.findall(src)]
        claim_urls += urls
        if not urls and "No source found" not in src and "Own estimate" not in src:
            err(f"claim {n}: source cell has no link and no 'No source found' / 'Own estimate' note")
        if "(" in "".join(urls):
            err(f"claim {n}: unencoded '(' in a URL (use %28 / %29)")
    if not data:
        err("no claim rows found")
    elif len(data) > MAX_CLAIMS:
        warn(f"{len(data)} claims; the cap is {MAX_CLAIMS} (reviews before the cap are exempt)")
    elif len(data) < 5:
        warn(f"only {len(data)} claims; the workflow asks for 5-15")
    else:
        ok(f"{len(data)} claims, all with a verdict and a source")
    counted = " · ".join(f"{tally[m]} {m}" for m in MARKS)
    tot = re.search(r"\*\*Totals:\*\*\s*(.+)", claims)
    if tot:
        stated = [int(x) for x in re.findall(r"(\d+)\s*[✅🟡❌❓]", tot.group(1))[:4]]
        if stated != [tally[m] for m in MARKS]:
            err(f"Totals line says {tot.group(1).split('(')[0].strip()} but the table has {counted}")
        else:
            ok(f"totals match the table: {counted}")
    else:
        warn(f"no **Totals:** line under the claims table (table has {counted})")

    # Sources section
    src_links = [u for _, u in LINK_RE.findall(section(body, "Sources"))]
    dups = sorted({u for u in src_links if src_links.count(u) > 1})
    for u in dups:
        err(f"Sources lists a URL twice: {u}")
    for u in sorted(set(claim_urls) - set(src_links)):
        err(f"used in claims table but missing from ## Sources: {u}")
    all_urls = set(LINK_RE.findall(body))
    all_urls = {u for _, u in all_urls}
    if src_links and not dups and set(claim_urls) <= set(src_links):
        ok(f"## Sources has {len(src_links)} unique links covering every claim link")

    # Scores row: an unmerged job hand-off first, else the latest log.csv revision
    # (once a job is applied, later revisions live only in log.csv).
    header = log_fields()
    job = DATA / "jobs" / f"{vid}.md"
    row, origin = None, None
    job_applied = job.exists() and re.search(r"^status:\s*applied", job.read_text(encoding="utf-8"), re.M)
    if job.exists() and not job_applied:
        m = re.search(r"## Log row.*?```csv\s*\n(.*?)\n```", job.read_text(encoding="utf-8"), re.S)
        line = m.group(1).strip() if m else ""
        if not line:
            err(f"{job.relative_to(ROOT)}: no CSV line under ## Log row")
        else:
            vals = next(csv.reader(io.StringIO(line)))
            if len(vals) != len(header):
                err(f"job log row has {len(vals)} fields, templates/data/log.csv has {len(header)} (quote fields with commas)")
            else:
                row, origin = dict(zip(header, vals)), "job log row"
    else:
        rows_ = [r for r in csv.DictReader(open(DATA / "log.csv", encoding="utf-8")) if r["video_id"] == vid]
        if rows_:
            row, origin = max(rows_, key=lambda r: int(r["revision"] or 0)), "log.csv"
        else:
            err(f"no data/jobs/{vid}.md and no log.csv row for {vid}")

    if row:
        if row["video_id"] != vid:
            err(f"{origin}: video_id {row['video_id']} != {vid}")
        if row["report"] != str(report.relative_to(DATA)):  # stored relative to data/
            err(f"{origin}: report column {row['report']!r} != {report.relative_to(DATA)}")
        for k in ("acc_core", "acc_precision", "acc_framing", "acc_sourcing", "authenticity", "novelty"):
            v = num(row[k])
            if row[k] != "NA" and (v is None or v not in range(1, 6)):
                err(f"{origin}: {k} must be 1-5 or NA, got {row[k]!r}")
        if not re.fullmatch(r"v\d+", row["rubric"]) or row["rubric"] != meta.get("rubric"):
            err(f"{origin}: rubric {row['rubric']!r} must be the report's own ({meta.get('rubric')!r}), like {RUBRIC!r}")
        if has_balance(row):
            check_balance(row, body, origin)
        elif row.get("balance"):
            err(f"{origin}: rubric {row['rubric']} has no balance score; use {RUBRIC} or leave it blank")
        for k in ("ai_script", "ai_voice", "ai_visuals", "ai_overall"):
            v = num(row[k])
            if v is None or not 0 <= v <= 100:
                err(f"{origin}: {k} must be 0-100, got {row[k]!r}")
        if row["confidence"] not in ("high", "medium", "low"):
            err(f"{origin}: confidence must be high/medium/low, got {row['confidence']!r}")
        if row["verdict"] not in VERDICTS:
            err(f"{origin}: unknown verdict {row['verdict']!r}")
        acc, verdict = expected_scores(row)
        if acc is None:
            if row["accuracy"] != "NA":
                err(f"{origin}: accuracy should be NA when sub-scores are NA")
        else:
            if num(row["accuracy"]) != acc[0]:
                err(f"{origin}: accuracy {row['accuracy']} but formula gives {fmt(acc[1])} -> {fmt(acc[0])}")
            else:
                ok(f"accuracy {row['accuracy']} matches the formula ({fmt(acc[1])})")
        if row["verdict"] != verdict:
            err(f"{origin}: verdict {row['verdict']!r} but the rules give {verdict!r}")
        else:
            ok(f"verdict {verdict!r} matches the rules")
        # Report's own scores table must agree with the row
        scores = section(body, "Scores")
        m = re.search(r"\*\*Accuracy \(overall\)\*\*\s*\|\s*\*\*([\d.]+|NA)", scores)
        if m and m.group(1) != row["accuracy"] and num(m.group(1)) != num(row["accuracy"]):
            err(f"report says overall accuracy {m.group(1)}, {origin} says {row['accuracy']}")
        m = re.search(r"\*\*Verdict\*\*\s*\|\s*\*\*([^*]+)\*\*", scores)
        if m and m.group(1).strip() != row["verdict"]:
            err(f"report verdict {m.group(1).strip()!r} != {origin} {row['verdict']!r}")
        m = re.search(r"\*\*Confidence\*\*\s*\|\s*\*\*([^*]+)\*\*", scores)
        if m and m.group(1).strip().lower() != row["confidence"]:
            err(f"report confidence {m.group(1).strip()!r} != {origin} {row['confidence']!r}")

    summary = DATA / "summaries" / f"{vid}.md"
    if summary.exists():
        all_urls |= check_summary(summary.read_text(encoding="utf-8"), seconds(meta.get("duration")))
    elif job.exists() and split_frontmatter(job.read_text(encoding="utf-8"))[0].get("summary") == "yes":
        err(f"the job says 'summary: yes' but there is no {summary.relative_to(ROOT)}")

    if "--links" in sys.argv:
        check_links(sorted(all_urls))
        if not any(e.startswith("link") for e in errors):
            ok(f"{len(all_urls)} links checked")

    print(f"Checking {report.relative_to(ROOT)}" + (f" against {origin}" if origin else ""))
    for e in errors:
        print("ERROR", e)
    for w in warns:
        print("WARN ", w)
    for o in oks:
        print("OK   ", o)
    print(f"RESULT {'FAIL' if errors else 'PASS'}: {len(errors)} error(s), {len(warns)} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
