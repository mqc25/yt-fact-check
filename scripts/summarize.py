"""Turn yt-dlp output in cache/<id>/ into meta.md and transcript.txt.

Usage: .venv/bin/python -I scripts/summarize.py <cache-dir> <video-id>
"""
import html
import json
import re
import sys
from pathlib import Path


def vtt_to_text(vtt: str) -> str:
    """Strip VTT timing/markup and collapse the rolling duplicates of auto-captions.
    Keeps a [mm:ss] marker roughly every 30 seconds."""
    lines_out, last, last_mark = [], None, -30
    ts = 0
    for line in vtt.splitlines():
        m = re.match(r"(\d+):(\d+):(\d+)\.\d+ -->", line)
        if m:
            h, mi, s = map(int, m.groups())
            ts = h * 3600 + mi * 60 + s
            continue
        if not line.strip() or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        text = html.unescape(re.sub(r"<[^>]+>", "", line)).replace("\xa0", " ")
        text = re.sub(r"\s+", " ", text).strip()
        if not text or text == last:
            continue
        if ts - last_mark >= 30:
            lines_out.append(f"\n[{ts // 60:02d}:{ts % 60:02d}]")
            last_mark = ts
        lines_out.append(text)
        last = text
    return " ".join(lines_out).replace(" \n", "\n").strip()


def main() -> None:
    out, vid = Path(sys.argv[1]), sys.argv[2]
    info = json.loads((out / f"{vid}.info.json").read_text())

    def g(k, d="?"):
        v = info.get(k)
        return d if v in (None, "") else v

    dur = int(g("duration", 0) or 0)
    meta = [
        f"# {g('title')}",
        "",
        f"- URL: {g('webpage_url')}",
        f"- Channel: {g('channel')} ({g('uploader_id')}) — {g('channel_follower_count')} subscribers",
        f"- Channel URL: {g('channel_url')}",
        f"- Uploaded: {g('upload_date')}",
        f"- Duration: {dur // 60}:{dur % 60:02d}",
        f"- Views: {g('view_count')} · Likes: {g('like_count')} · Comments: {g('comment_count')}",
        f"- Categories: {', '.join(info.get('categories') or [])}",
        f"- Tags: {', '.join(info.get('tags') or [])}",
        f"- Live/Short: live_status={g('live_status')} · is_short={'/shorts/' in str(g('original_url'))}",
        "",
        "## Chapters",
    ]
    for c in info.get("chapters") or []:
        t = int(c["start_time"])
        meta.append(f"- {t // 60:02d}:{t % 60:02d} {c['title']}")
    meta += ["", "## Description", "", g("description", "")]

    comments = info.get("comments") or []
    if comments:
        meta += ["", "## Top comments"]
        for c in comments[:100]:
            meta.append(f"- ({c.get('like_count', 0)} likes) {c.get('author')}: {c.get('text', '').strip()}")

    (out / "meta.md").write_text("\n".join(meta))

    vtts = sorted(out.glob(f"{vid}*.vtt"), key=lambda p: (".en.vtt" not in p.name, p.name))
    if vtts:
        (out / "transcript.txt").write_text(vtt_to_text(vtts[0].read_text()))
        print(f"Transcript from {vtts[0].name}")
    else:
        print("No English subtitles found.")


if __name__ == "__main__":
    main()
