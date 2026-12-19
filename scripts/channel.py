"""Channel facts for the AI-assist and authenticity checks, without a browser.

Writes cache/<id>/channel.md: the channel's About text, subscriber count, and its recent uploads with
an approximate upload-cadence figure (uploads and total runtime in the last 14 days).

Usage: .venv/bin/python -I scripts/channel.py <videoId>     (run scripts/fetch.sh <url> first)
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from slots import slot  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"
RECENT = 30          # uploads to list
WINDOW_DAYS = 14     # cadence window


def ytdlp_json(url: str, *extra: str) -> dict:
    env = dict(os.environ, PATH=f"{VENV_BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    out = subprocess.run([str(VENV_BIN / "yt-dlp"), "-J", "--flat-playlist", *extra, url],
                         capture_output=True, text=True, env=env, timeout=300)
    if out.returncode != 0:
        sys.exit(f"yt-dlp failed for {url}:\n{out.stderr[-800:]}")
    return json.loads(out.stdout)


def fmt_dur(sec) -> str:
    if not sec:
        return "?"
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    vid = sys.argv[1]
    cache = ROOT / "cache" / vid
    info_path = cache / f"{vid}.info.json"
    if not info_path.exists():
        sys.exit(f"{info_path.relative_to(ROOT)} not found: run scripts/fetch.sh <url> first")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    chan_url = info.get("channel_url") or info.get("uploader_url")
    if not chan_url:
        sys.exit("no channel_url in the video's info.json")

    with slot("page", f"channel {vid}"):
        about = ytdlp_json(chan_url, "--playlist-items", "0")
        vids = ytdlp_json(f"{chan_url.rstrip('/')}/videos", "--playlist-end", str(RECENT),
                          "--extractor-args", "youtubetab:approximate_date")
    entries = vids.get("entries") or []

    now = time.time()
    recent = [e for e in entries if e.get("timestamp") and now - e["timestamp"] <= WINDOW_DAYS * 86400]
    runtime = sum(e.get("duration") or 0 for e in recent)

    lines = [
        f"# Channel: {info.get('channel', '?')}",
        "",
        f"- URL: {chan_url}",
        f"- Handle: {info.get('uploader_id', '?')}",
        f"- Subscribers: {info.get('channel_follower_count', '?')}",
        f"- Fetched: {time.strftime('%Y-%m-%d')}",
        f"- **Cadence (last {WINDOW_DAYS} days, long-form videos tab, approximate dates):** "
        f"{len(recent)} uploads, total runtime {fmt_dur(runtime)}",
        "",
        "## About text",
        "",
        (about.get("description") or "(empty)").strip(),
        "",
        f"## Recent uploads (newest first, up to {RECENT})",
        "",
        "| Approx. date | Length | Title | Id |",
        "|---|---|---|---|",
    ]
    for e in entries:
        d = time.strftime("%Y-%m-%d", time.gmtime(e["timestamp"])) if e.get("timestamp") else "?"
        title = (e.get("title") or "").replace("|", "/")
        lines.append(f"| {d} | {fmt_dur(e.get('duration'))} | {title} | {e.get('id')} |")
    lines += ["", "Credits (writer, narrator, studio) are usually in the *video* description: see meta.md."]

    out = cache / "channel.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(recent)} uploads / {fmt_dur(runtime)} in the last {WINDOW_DAYS} days -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
