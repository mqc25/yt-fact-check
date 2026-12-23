"""Check that this workspace is ready, and list what your AI agent must be able to do.

Usage:
  .venv/bin/python -I scripts/doctor.py            # local checks
  .venv/bin/python -I scripts/doctor.py --online   # also fetch a real video's metadata through yt-dlp

Exit code 0 when every required check passes. Works with python3 too, before setup.sh has run.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"
TEST_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo": first YouTube video, stable

failures = 0


def report(ok: bool, label: str, detail: str = "", required: bool = True) -> None:
    global failures
    mark = "OK  " if ok else ("FAIL" if required else "warn")
    if not ok and required:
        failures += 1
    print(f"  [{mark}] {label}" + (f": {detail}" if detail else ""))


def run(cmd: list, timeout: int = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ, PATH=f"{VENV_BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def version_of(exe: Path, arg: str = "--version") -> str:
    try:
        r = run([str(exe), arg])
        return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def main() -> None:
    online = "--online" in sys.argv

    print("System")
    report(sys.version_info >= (3, 10), "Python 3.10+", sys.version.split()[0])
    for tool in ("bash", "curl", "git"):
        report(shutil.which(tool) is not None, tool, shutil.which(tool) or "not on PATH", required=tool != "git")
    for tool, why in (("pdftotext", "PDF sources in fetch_source.py"), ("pdftoppm", "pages of scanned PDFs")):
        where = shutil.which(tool)
        report(where is not None, f"{tool} ({why})", where or "not on PATH (optional: poppler-utils)", required=False)

    print("Project environment (.venv, from scripts/setup.sh)")
    py = VENV_BIN / "python"
    report(py.exists(), ".venv", "present" if py.exists() else "missing: run scripts/setup.sh")
    if py.exists():
        for exe, label, why in (("yt-dlp", "yt-dlp", "metadata, transcripts, channel info"),
                                ("deno", "deno", "JS runtime yt-dlp needs for YouTube"),
                                ("ffmpeg", "ffmpeg", "frame sampling (scripts/frames.py)")):
            v = version_of(VENV_BIN / exe, "-version" if exe == "ffmpeg" else "--version")
            report(bool(v), f"{label} ({why})", v[:60] or "missing: run scripts/setup.sh")
        r = run([str(py), "-I", "-c", "import markdown; print(markdown.__version__)"])
        report(r.returncode == 0, "Markdown (site builder)", r.stdout.strip() or "missing: run scripts/setup.sh")
        r = run([str(py), "-I", "-c", "import brotli, zstandard; print(zstandard.__version__)"])
        report(r.returncode == 0, "Brotli + zstandard (compressed pages in fetch_source.py)", r.stdout.strip() or "missing: run scripts/setup.sh")
        r = run([str(py), "-I", "-c", "import torch, transformers as t; print(torch.__version__, t.__version__, "
                 "'on ' + torch.cuda.get_device_name() if torch.cuda.is_available() else 'on the processor')"])
        report(r.returncode == 0, "torch + transformers (scripts/voice_check.py)",
               r.stdout.strip() or "not installed (optional: scripts/setup.sh --audio or --audio-gpu)", required=False)

    print("Review data in data/ (git-ignored; created by scripts/setup.sh)")
    for name in ("log.csv", "channels.md", "issues.md", "CALIBRATION.md", "reviews", "jobs"):
        found = (ROOT / "data" / name).exists()
        report(found, f"data/{name}", "" if found else "missing: run scripts/setup.sh")

    if (ROOT / "data").is_symlink():
        there = (ROOT / "data" / "log.csv").exists()
        report(there, f"data/ is a link to {os.readlink(ROOT / 'data')}", "" if there else "not reachable: is the share mounted?")

    if online:
        print("Network")
        if (VENV_BIN / "yt-dlp").exists():
            try:
                r = run([str(VENV_BIN / "yt-dlp"), "--skip-download", "--print", "title", TEST_URL], timeout=120)
                ok = r.returncode == 0 and r.stdout.strip()
                report(bool(ok), "yt-dlp can read YouTube",
                       r.stdout.strip() if ok else (r.stderr.strip().splitlines() or ["no output"])[-1][:160])
            except subprocess.TimeoutExpired:
                report(False, "yt-dlp can read YouTube", "timed out")
        else:
            report(False, "yt-dlp can read YouTube", "yt-dlp missing")

    print("""
What your AI agent must be able to do (this script can't test the agent itself; see README.md)
  Required
    - run shell commands in this folder, with network access (yt-dlp, curl link checks)
    - read and write files in this folder
    - search the web, and open web pages (to check claims against sources)
  Recommended
    - view images (to inspect frames from scripts/frames.py); without it, visuals count as not inspected
    - start sub-agents (one worker per video, in parallel); without it, review one video at a time
  Optional
    - drive a browser (fallback when yt-dlp is broken by a YouTube change)""")

    print(f"\n{'All required checks passed.' if not failures else f'{failures} required check(s) failed.'}"
          + ("" if online else " Add --online to test YouTube access."))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
