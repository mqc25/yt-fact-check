"""Build the static review site into site/ from data/ (log.csv, reviews/*.md, summaries/*.md, channels.md, CALIBRATION.md) and AGENTS.md.

  .venv/bin/python -I scripts/build_site.py            # build once, e.g. after a review
  .venv/bin/python -I scripts/build_site.py --watch    # keep running, and rebuild whenever the data changes

--watch also sees changes that another computer makes to a shared data/ folder. scripts/serve.py includes it;
scripts/site_service.sh runs it in the background. Everything in site/ is generated; don't edit it by hand.
"""
import csv
import fcntl
import html
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"  # all review data: the one folder to copy to carry this project's history elsewhere
SITE = ROOT / "site"
ASSETS = Path(__file__).resolve().parent / "site_assets"

VERDICTS = ["Reliable", "Mostly reliable", "Mixed", "Misleading", "False", "Not assessable"]
SUBS = [("acc_core", "Core claims"), ("acc_precision", "Precision"),
        ("acc_framing", "Framing"), ("acc_sourcing", "Sourcing")]
MARKS = {"✅": "ok", "🟡": "imprecise", "❌": "wrong", "❓": "unverifiable"}

esc = html.escape


def md(text: str) -> str:
    return markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])


def split_frontmatter(text: str):
    meta = {}
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        for line in fm.strip().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.split("#")[0].strip().strip('"')
        return meta, body
    return meta, text


def section(body: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1) if m else ""


def tally_claims(body: str) -> dict:
    counts = {v: 0 for v in MARKS.values()}
    core_wrong = 0
    for line in section(body, "Claims checked").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        for mark, name in MARKS.items():
            if mark in cells[3]:
                counts[name] += 1
                if name == "wrong" and cells[2].lower().startswith("core"):
                    core_wrong += 1
                break
    counts["total"] = sum(counts[v] for v in MARKS.values())
    counts["core_wrong"] = core_wrong
    return counts


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_videos():
    rows = list(csv.DictReader((DATA / "log.csv").open(newline="")))
    by_id = defaultdict(list)
    for r in rows:
        by_id[r["video_id"]].append(r)
    # log.csv is append-only, so a video's first row says when it was first reviewed. Dates have no time of day,
    # so same-day reviews are ordered by that row position (newest first); later revision rows don't move a video.
    first_row = {}
    for i, r in enumerate(rows):
        first_row.setdefault(r["video_id"], i)
    videos = []
    for vid, hist in by_id.items():
        hist.sort(key=lambda r: int(r.get("revision") or 0))
        cur = dict(hist[-1])
        cur["history"] = hist
        cur["first_reviewed"] = hist[0]["date_reviewed"]
        cur["seq"] = first_row[vid]
        report = DATA / cur.get("report", "") if cur.get("report") else None
        cur["body"], cur["fm"] = "", {}
        if report and report.is_file():
            cur["fm"], cur["body"] = split_frontmatter(report.read_text())
        cur["claims"] = tally_claims(cur["body"])
        summary = DATA / "summaries" / f"{vid}.md"  # optional: only when the user asked for one
        cur["summary"] = split_frontmatter(summary.read_text())[1] if summary.is_file() else ""
        videos.append(cur)
    videos.sort(key=lambda v: (v["first_reviewed"], v["seq"]), reverse=True)
    return videos


def verdict_class(v: str) -> str:
    return "v-" + re.sub(r"[^a-z]+", "-", (v or "na").lower()).strip("-")


def page(title: str, body: str, active: str, depth: int = 0) -> str:
    up = "../" * depth
    nav = "".join(
        f'<a href="{up}{href}" class="{"on" if key == active else ""}">{label}</a>'
        for key, href, label in [
            ("index", "index.html", "Reviews"),
            ("channels", "channels.html", "Channels"),
            ("calibration", "calibration.html", "Calibration"),
            ("method", "method.html", "Method"),
        ]
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · YouTube Fact-Check</title>
<link rel="stylesheet" href="{up}assets/style.css">
</head><body>
<header class="top"><div class="wrap">
<a class="brand" href="{up}index.html"><span class="dot"></span>Fact-Check Log</a>
<nav>{nav}</nav></div></header>
<main class="wrap">{body}</main>
<footer class="wrap foot">Generated from <code>data/</code> by <code>scripts/build_site.py</code>.</footer>
<script src="{up}assets/app.js"></script>
</body></html>"""


def score_tile(label, value, scale="/5", kind="score"):
    v = num(value)
    shown = "NA" if v is None else (f"{v:g}%" if kind == "ai" else f"{v:g}")
    level = ""
    if v is not None and kind == "score":
        hi, mid = (3.75, 2.75) if label.endswith("ccuracy") else (4, 3)  # exact accuracy (v4): v3's rounding cutoffs
        level = "hi" if v >= hi else "mid" if v >= mid else "lo"
    if v is not None and kind == "ai":
        level = "lo-ai" if v < 30 else "mid-ai" if v < 70 else "hi-ai"
    suffix = scale if kind == "score" and v is not None else ""
    return f'<div class="tile {level}"><div class="tl">{label}</div><div class="tv">{shown}<small>{suffix}</small></div></div>'


def balance_tile(v: dict) -> str:
    if v.get("balance"):
        return score_tile("Balance", v["balance"])
    return '<div class="tile" title="Reviewed before rubric v5, which added this score"><div class="tl">Balance</div><div class="tv"><small>not scored</small></div></div>'


def claims_bar(c: dict) -> str:
    if not c["total"]:
        return '<span class="muted">no claims table</span>'
    segs = "".join(
        f'<span class="seg {k}" style="flex:{c[k]}" title="{c[k]} {k}"></span>'
        for k in MARKS.values() if c[k]
    )
    legend = " ".join(
        f'<span class="lg {k}">{m} {c[k]}</span>' for m, k in MARKS.items() if c[k]
    )
    return f'<div class="cbar">{segs}</div><div class="legend">{legend}</div>'


def breakdown(v: dict) -> str:
    if all(num(v.get(k)) is None for k, _ in SUBS):
        return ""
    bars = ""
    for k, label in SUBS:
        x = num(v.get(k))
        lv = "" if x is None else "hi" if x >= 4 else "mid" if x >= 3 else "lo"
        w = 0 if x is None else x / 5 * 100
        bars += (f'<div class="sub-row"><span class="sub-l">{label}</span>'
                 f'<span class="sub-track"><span class="sub-fill {lv}" style="width:{w:.0f}%"></span></span>'
                 f'<span class="sub-v">{"NA" if x is None else f"{x:g}"}<small>/5</small></span></div>')
    acc = num(v.get("accuracy"))
    return (f'<section class="card"><h3>Accuracy breakdown <span class="muted">→ {"NA" if acc is None else f"{acc:g}"}/5 overall'
            f' (0.40·core + 0.20·precision + 0.25·framing + 0.15·sourcing)</span></h3>{bars}</section>')


def link_times(text: str, url: str) -> str:
    """Turn times like [12:34] or [1:02:34] into links to that moment, written the way YouTube shows them."""
    def link(m):
        s = sum(int(part) * 60 ** i for i, part in enumerate(reversed(m.group(1).split(":"))))
        shown = f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
        return f"[{shown}]({url}{'&' if '?' in url else '?'}t={s}s)"
    return re.sub(r"\[(\d+(?::\d\d){1,2})\](?!\()", link, text)


def split_summary(text: str) -> tuple[str, str]:
    """A summary's short version and its detailed one ("Section by section")."""
    body = re.sub(r"^# .*$", "", text, count=1, flags=re.M)
    found = re.search(r"^## Section by section[ \t]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return (body.replace(found.group(0), ""), found.group(1)) if found else (body, "")


def reading_minutes(text: str) -> int:
    return max(1, round(len(text.split()) / 230))


def summary_buttons(v: dict) -> str:
    """Links at the top of the page to the two versions; app.js opens the one that is clicked."""
    if not v["summary"]:
        return ""
    versions = zip(("summary", "detail"), ("Short summary", "Detailed summary"), split_summary(v["summary"]))
    return '<div class="jump">' + "".join(
        f'<a href="#{target}">{label} <small>{reading_minutes(text)} min read</small></a>' for target, label, text in versions if text.strip()) + "</div>"


def video_summary(v: dict) -> str:
    if not v["summary"]:
        return ""
    short, detail = split_summary(v["summary"])

    def show(text):
        return md(link_times(text, v["url"])).replace("<strong>Review:</strong>", '<br><strong class="review">Review:</strong>').replace("<p><br>", "<p>")

    more = ""
    if detail.strip():  # closed at first: the short version is for deciding whether to read this
        parts, minutes = len(re.findall(r"^### ", detail, re.M)), reading_minutes(detail)
        more = (f'<details class="report summary" id="detail"><summary>Detailed summary'
                f' <span class="muted">{parts} parts, about {minutes} min to read</span></summary>{show(detail)}</details>')
    return (f'<details class="report summary" id="summary" open><summary>Short summary</summary>'
            f'{show(short)}</details>{more}')


def build_video_page(v: dict) -> str:
    vid = v["video_id"]
    body = v["body"]
    body = re.sub(r"^# .*$", "", body, count=1, flags=re.M)  # title shown in header
    body = re.sub(r"^## Summary[ \t]*$", "## Review in brief", body, count=1, flags=re.M)  # not to be mistaken for the video's summary
    rendered = md(body)
    hist_rows = "".join(
        f"<tr><td>{esc(h['revision'])}</td><td>{esc(h['date_reviewed'])}</td>"
        f"<td>{esc(h['accuracy'])}</td><td class='muted'>{esc('/'.join(h.get(k) or '–' for k, _ in SUBS))}</td><td>{esc(h.get('balance') or '–')}</td><td>{esc(h['authenticity'])}</td><td>{esc(h['novelty'])}</td>"
        f"<td>{esc(h['ai_overall'])}%</td><td>{esc(h['rubric'])}</td><td><span class='badge {verdict_class(h['verdict'])}'>{esc(h['verdict'])}</span></td>"
        f"<td>{esc(h['note'])}</td></tr>"
        for h in reversed(v["history"])
    )
    evidence = esc(v.get("evidence", ""))
    content = f"""
<p class="crumbs"><a href="../index.html">Reviews</a> / {esc(v['channel'])}</p>
<section class="hero">
  <a class="thumb" href="{esc(v['url'])}" target="_blank" rel="noopener">
    <img src="https://i.ytimg.com/vi/{esc(vid)}/hqdefault.jpg" alt="" loading="lazy"><span class="play">▶ Watch on YouTube</span></a>
  <div class="hero-info">
    <h1>{esc(v['title'])}</h1>
    <p class="meta"><a href="../channels.html#{esc(slug(v['channel']))}">{esc(v['channel'])}</a>
      · uploaded {esc(v['upload_date'])} · {esc(v['duration'])} · {esc(v['topic'])}</p>
    <div class="verdict-row"><span class="badge big {verdict_class(v['verdict'])}">{esc(v['verdict'])}</span>
      <span class="conf">Confidence: <b>{esc(v['confidence'])}</b></span></div>
    <div class="tiles">
      {score_tile('Accuracy', v['accuracy'])}
      {balance_tile(v)}
      {score_tile('Authenticity', v['authenticity'])}
      {score_tile('Novelty', v['novelty'])}
      {score_tile('AI-assist', v['ai_overall'], kind='ai')}
    </div>
    <div class="ai-split">AI split — script {esc(v['ai_script'])}% · voice {esc(v['ai_voice'])}% · visuals {esc(v['ai_visuals'])}%</div>
    {summary_buttons(v)}
  </div>
</section>
{video_summary(v)}
{breakdown(v)}
<section class="card claims-sum"><h3>Claims checked ({v['claims']['total']})</h3>{claims_bar(v['claims'])}</section>
<section class="card small-meta">
  <div><span>Reviewed</span>{esc(v['date_reviewed'])}</div>
  <div><span>Revision</span>{esc(v['revision'])}</div>
  <div><span>Rubric</span>{esc(v['rubric'])}</div>
  <div class="wide"><span>Evidence used</span>{evidence}</div>
</section>
<article class="report">{rendered}</article>
<section class="card"><h3>Revision history</h3>
<div class="tablewrap"><table><thead><tr><th>Rev</th><th>Date</th><th>Acc</th><th>Core/Prec/Frame/Src</th><th>Bal</th><th>Auth</th><th>Nov</th><th>AI</th><th>Rubric</th><th>Verdict</th><th>Note</th></tr></thead>
<tbody>{hist_rows}</tbody></table></div></section>
"""
    return page(v["title"], content, "index", depth=1)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def build_index(videos) -> str:
    data = [
        {
            "id": v["video_id"], "title": v["title"], "channel": v["channel"], "url": v["url"],
            "topic": v["topic"], "upload": v["upload_date"], "reviewed": v["first_reviewed"], "seq": v["seq"],
            "duration": v["duration"], "acc": num(v["accuracy"]), "bal": num(v.get("balance")), "auth": num(v["authenticity"]),
            "nov": num(v["novelty"]), "ai": num(v["ai_overall"]), "verdict": v["verdict"],
            "vclass": verdict_class(v["verdict"]), "conf": v["confidence"], "note": v["note"],
            "rev": v["revision"], "claims": v["claims"], "rubric": v.get("rubric", ""),
            "summary": bool(v["summary"]),
            "subs": {k: num(v.get(k)) for k, _ in SUBS},
        }
        for v in videos
    ]
    channels = sorted({v["channel"] for v in videos})
    verdict_counts = {k: sum(1 for v in videos if v["verdict"] == k) for k in VERDICTS}
    accs = [num(v["accuracy"]) for v in videos if num(v["accuracy"]) is not None]
    ais = [num(v["ai_overall"]) for v in videos if num(v["ai_overall"]) is not None]
    total_claims = sum(v["claims"]["total"] for v in videos)
    wrong_claims = sum(v["claims"]["wrong"] for v in videos)
    vbar = "".join(
        f'<span class="seg {verdict_class(k)}" style="flex:{n}" title="{k}: {n}"></span>'
        for k, n in verdict_counts.items() if n
    )
    vlegend = " ".join(
        f'<span class="lg"><i class="sw {verdict_class(k)}"></i>{k} {n}</span>'
        for k, n in verdict_counts.items() if n
    )
    avg = lambda xs: f"{sum(xs) / len(xs):.1f}" if xs else "–"
    opts_v = "".join(f'<option>{esc(k)}</option>' for k in VERDICTS)
    opts_c = "".join(f'<option>{esc(c)}</option>' for c in channels)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    content = f"""
<section class="stats">
  <div class="stat"><div class="sv">{len(videos)}</div><div class="sl">videos reviewed</div></div>
  <div class="stat"><div class="sv">{len(channels)}</div><div class="sl">channels</div></div>
  <div class="stat"><div class="sv">{avg(accs)}<small>/5</small></div><div class="sl">avg accuracy</div></div>
  <div class="stat"><div class="sv">{avg(ais)}<small>%</small></div><div class="sl">avg AI-assist</div></div>
  <div class="stat"><div class="sv">{total_claims}</div><div class="sl">claims checked · {wrong_claims} wrong</div></div>
  <div class="stat wide"><div class="sl">verdicts</div><div class="cbar">{vbar}</div><div class="legend">{vlegend}</div></div>
</section>
<section class="filters">
  <input id="q" type="search" placeholder="Search title, channel, topic, notes…">
  <select id="fv"><option value="">All verdicts</option>{opts_v}</select>
  <select id="fc"><option value="">All channels</option>{opts_c}</select>
  <select id="sort">
    <option value="reviewed">Newest review</option>
    <option value="upload">Newest upload</option>
    <option value="acc-">Accuracy: low → high</option>
    <option value="acc">Accuracy: high → low</option>
    <option value="ai">AI-assist: high → low</option>
    <option value="acc_core">Weakest core claims</option>
    <option value="acc_precision">Weakest precision</option>
    <option value="acc_framing">Weakest framing</option>
    <option value="acc_sourcing">Weakest sourcing</option>
    <option value="bal">Weakest balance</option>
    <option value="wrong">Most wrong claims</option>
  </select>
  <span id="count" class="muted"></span>
</section>
<section id="list" class="list"></section>
<script id="data" type="application/json">{payload}</script>
"""
    return page("Reviews", content, "index")


def build_channels(videos) -> str:
    notes = {}
    cm = DATA / "channels.md"
    if cm.exists():
        for line in cm.read_text().splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 7 and cells[0] not in ("Channel",) and not set(cells[0]) <= set("-"):
                notes[cells[0].split("(")[0].strip()] = {"who": cells[2], "notes": cells[6], "handle": cells[1]}
    groups = defaultdict(list)
    for v in videos:
        groups[v["channel"]].append(v)
    cards = []
    for ch, vs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        def avg(key):
            xs = [num(x.get(key)) for x in vs if num(x.get(key)) is not None]
            return f"{sum(xs) / len(xs):.1f}" if xs else "–"
        n = notes.get(ch, {})
        items = "".join(
            f'<li><a href="v/{esc(x["video_id"])}.html">{esc(x["title"])}</a> '
            f'<span class="badge {verdict_class(x["verdict"])}">{esc(x["verdict"])}</span></li>'
            for x in vs
        )
        cards.append(f"""
<section class="card channel" id="{slug(ch)}">
  <h2>{esc(ch)} <span class="muted">{esc(n.get('handle', ''))}</span></h2>
  <p class="muted">{esc(n.get('who', ''))}</p>
  <div class="tiles">
    {score_tile('Videos', len(vs), scale='', kind='count')}
    {score_tile('Avg accuracy', avg('accuracy'))}
    {score_tile('Avg core', avg('acc_core'))}
    {score_tile('Avg precision', avg('acc_precision'))}
    {score_tile('Avg framing', avg('acc_framing'))}
    {score_tile('Avg sourcing', avg('acc_sourcing'))}
    {score_tile('Avg balance', avg('balance')) if any(x.get('balance') for x in vs) else ''}
    {score_tile('Avg authenticity', avg('authenticity'))}
    {score_tile('Avg novelty', avg('novelty'))}
    {score_tile('Avg AI-assist', avg('ai_overall'), kind='ai')}
  </div>
  {'<p class="note">' + esc(n['notes']) + '</p>' if n.get('notes') else ''}
  <ul class="vids">{items}</ul>
</section>""")
    return page("Channels", "<h1>Channels</h1>" + "".join(cards), "channels")


def link_videos(html_text: str, ids: set) -> str:
    """Point reviews/*.md links at the video pages, and link bare video ids in text."""
    html_text = re.sub(r'href="reviews/[^"]*?_([A-Za-z0-9_-]{11})\.md"', r'href="v/\1.html"', html_text)
    if not ids:
        return html_text
    pat = re.compile(r"(?<![\w/-])(" + "|".join(map(re.escape, ids)) + r")(?![\w-])")
    parts = re.split(r"(<a\b.*?</a>|<[^>]+>)", html_text, flags=re.S)
    return "".join(
        part if part.startswith("<") else pat.sub(r'<a href="v/\1.html">\1</a>', part)
        for part in parts
    )


def build_doc(path: Path, title: str, key: str, only_from: str | None = None, ids: set = frozenset()) -> str:
    text = path.read_text() if path.exists() else ""
    if only_from and only_from in text:
        text = text[text.index(only_from):]
    return page(title, f'<article class="report doc">{link_videos(md(text), set(ids))}</article>', key)


def build() -> None:
    """Make every page in memory first, then replace only the files that changed. So a failed build leaves the old
    site as it was, and someone reading it never meets a half-built one."""
    videos = load_videos()
    files = {f"assets/{p.name}": p.read_bytes() for p in ASSETS.iterdir() if p.is_file()}
    pages = {
        "index.html": build_index(videos),
        "channels.html": build_channels(videos),
        "calibration.html": build_doc(DATA / "CALIBRATION.md", "Calibration", "calibration", ids={v["video_id"] for v in videos}),
        "method.html": build_doc(ROOT / "AGENTS.md", "Method", "method", only_from="## Rubric"),
        **{f"v/{v['video_id']}.html": build_video_page(v) for v in videos},
    }
    files.update({name: text.encode() for name, text in pages.items()})
    for name, content in files.items():
        path = SITE / name
        if path.is_file() and path.read_bytes() == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    for path in [p for p in SITE.rglob("*") if p.is_file() and p.relative_to(SITE).as_posix() not in files]:
        path.unlink()
    print(f"Built {len(videos)} video page(s) into {SITE}")


def snapshot() -> dict | None:
    """When each file the site is made from last changed. None if the data can't be read, e.g. a share that is offline."""
    try:
        (DATA / "log.csv").stat()
        paths = [DATA / "log.csv", DATA / "channels.md", DATA / "CALIBRATION.md", *(DATA / "reviews").glob("*.md"),
                 *(DATA / "summaries").glob("*.md"),
                 ROOT / "AGENTS.md", Path(__file__), *ASSETS.iterdir()]
        return {str(p): (p.stat().st_mtime_ns, p.stat().st_size) for p in paths if p.exists()}
    except OSError:
        return None


def watch(every: float = 2) -> None:
    """Rebuild whenever the data changes. It polls, because change notifications don't cross a network share."""
    built = failed = last = None
    retry_at, offline = 0.0, False
    while True:
        now = snapshot()
        if (now is None) != offline:
            offline = now is None
            print("data/ can't be read (is the share mounted?): keeping the site as it is" if offline else
                  "data/ is back", flush=True)
        # Wait until nothing changed between two looks, so a file isn't read while it is being written.
        if now and now != built and now == last and (now != failed or time.monotonic() >= retry_at):
            r = subprocess.run([sys.executable, "-I", __file__], capture_output=True, text=True)  # newest code
            print(time.strftime("%H:%M:%S ") + (r.stdout.strip() if r.returncode == 0 else
                  f"build failed, trying again in 30 s: {(r.stderr.strip().splitlines() or ['?'])[-1]}"), flush=True)
            built, failed = (now, None) if r.returncode == 0 else (None, now)
            retry_at = time.monotonic() + 30
        last = now
        time.sleep(every)


def main():
    if sys.argv[1:] == ["--watch"]:
        try:
            watch()
        except KeyboardInterrupt:
            pass
    elif len(sys.argv) > 1:
        sys.exit(__doc__)
    else:
        SITE.mkdir(exist_ok=True)
        with open(ROOT / ".site.lock", "w") as lock:  # one build at a time: the watcher and apply_job.py may coincide
            fcntl.flock(lock, fcntl.LOCK_EX)
            build()


if __name__ == "__main__":
    main()
