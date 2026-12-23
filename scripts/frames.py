"""Sample still frames from a video so any agent that can view images can inspect the visuals.

Downloads the smallest video-only stream (about 360p) into cache/<id>/, extracts JPEG frames into
cache/<id>/frames/<mm-ss>.jpg, then deletes the video. Frames carry no captions or player controls.

Usage:
  .venv/bin/python -I scripts/frames.py <videoId>                 # 7 evenly spaced frames
  .venv/bin/python -I scripts/frames.py <videoId> --n 10          # 10 evenly spaced frames
  .venv/bin/python -I scripts/frames.py <videoId> --at 6:10,8:48  # specific timestamps (m:ss or seconds)
  .venv/bin/python -I scripts/frames.py <videoId> --sheet         # tile the saved frames, 9 to an image (no download)
  .venv/bin/python -I scripts/frames.py <videoId> --at 6:10 --sheet  # save those frames first, then tile everything saved
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from slots import ytdlp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"


def to_seconds(t: str) -> float:
    parts = [float(p) for p in t.strip().split(":")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def make_sheets(cache: Path, ffmpeg: str) -> None:
    """Tile every saved frame, in time order, into cache/<id>/sheets/sheet_NN.jpg (3 x 3, left to right, then down)."""
    key = lambda p: [int(x) for x in p.stem.split("-")]  # mm-ss or mm-ss-k
    frames = sorted((cache / "frames").glob("*.jpg"), key=key)
    if not frames:
        sys.exit("no saved frames: run frames.py without --sheet first")
    out = cache / "sheets"
    out.mkdir(exist_ok=True)
    for old in out.glob("sheet_*.jpg"):
        old.unlink()
    for i in range(0, len(frames), 9):
        group, sheet = frames[i:i + 9], out / f"sheet_{i // 9 + 1:02d}.jpg"
        r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-i", "-",
                            "-vf", "scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:-1:-1,tile=3x3",
                            "-frames:v", "1", "-q:v", "3", str(sheet)],
                           input=b"".join(p.read_bytes() for p in group), capture_output=True)
        if r.returncode != 0 or not sheet.exists():
            sys.exit(f"tiling failed: {r.stderr.decode(errors='replace')[-300:]}")
        print(f"{sheet.relative_to(ROOT)}: " + " ".join(p.stem for p in group))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video_id")
    ap.add_argument("--n", type=int, help="evenly spaced frames (default 7)")
    ap.add_argument("--at", help="comma-separated timestamps, e.g. 1:05,6:10")
    ap.add_argument("--sheet", action="store_true", help="tile the saved frames, 9 to an image; downloads only if --at or --n is given too")
    args = ap.parse_args()

    vid = args.video_id
    cache = ROOT / "cache" / vid
    frames_dir = cache / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = str(VENV_BIN / "ffmpeg")
    if not Path(ffmpeg).exists():
        sys.exit("ffmpeg not found in .venv: run scripts/setup.sh")
    if args.sheet and not args.at and args.n is None:
        make_sheets(cache, ffmpeg)
        return

    tmpl = str(cache / "video.%(ext)s")
    # Prefer a plain file (protocol https): the m3u8 streams come in hundreds of pieces and can take minutes.
    dl = ytdlp(vid, "-f", "worstvideo[height>=360][protocol=https]/worstvideo[height>=360]/worst[height>=360]/"
                          "worstvideo/worst",
               "-o", tmpl, "--print", "after_move:filepath", "--no-simulate")
    if dl.returncode != 0:
        sys.exit(f"download failed:\n{dl.stderr[-800:]}")
    video = Path(dl.stdout.strip().splitlines()[-1])

    probe = subprocess.run([ffmpeg, "-i", str(video)], capture_output=True, text=True)
    dur = 0.0
    for line in probe.stderr.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            dur = int(h) * 3600 + int(m) * 60 + float(s)
            break

    if args.at:
        times = [to_seconds(t) for t in args.at.split(",") if t.strip()]
    else:
        n = max(1, 7 if args.n is None else args.n)
        start, end = dur * 0.03, dur * 0.97  # skip the very first and last seconds
        times = [start + (end - start) * i / max(1, n - 1) for i in range(n)] if n > 1 else [dur / 2]

    written = []
    for t in times:
        stem = f"{int(t) // 60:02d}-{int(t) % 60:02d}"
        out, k = frames_dir / f"{stem}.jpg", 1
        while out.exists():  # never overwrite: an earlier frame from the same second may show another scene
            k += 1
            out = frames_dir / f"{stem}-{k}.jpg"
        r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                            "-frames:v", "1", "-q:v", "3", str(out)], capture_output=True, text=True)
        if r.returncode == 0 and out.exists():
            written.append(out)
        else:
            print(f"frame at {t:.0f}s failed: {r.stderr.strip()[-200:]}", file=sys.stderr)

    video.unlink(missing_ok=True)
    print(f"{len(written)} frame(s) -> {frames_dir.relative_to(ROOT)}/")
    for p in written:
        print(f"  {p.relative_to(ROOT)}")
    if args.sheet:
        make_sheets(cache, ffmpeg)


if __name__ == "__main__":
    main()
