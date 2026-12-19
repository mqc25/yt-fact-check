"""Gather all the evidence for one video, with the slow parts running in the background.

  .venv/bin/python -I scripts/gather.py <url or videoId> [--comments]
      Fetches metadata and transcript (scripts/fetch.sh), then returns. Meanwhile, in the background and all at
      once: channel facts (channel.py), still frames (frames.py) and the voice check (voice_check.py).
      Start on the transcript and the claims straight away.

  .venv/bin/python -I scripts/gather.py <videoId> --wait [seconds]
      Waits for the background steps (up to 100 s by default), then prints each one's result.
      Exit code 0: all finished. 3: still running, so do something else and call it again.

Every step takes its place in the machine-wide queue (scripts/slots.py), so several workers can gather at the same
time. Steps that already ran are not repeated; to start over, delete cache/<videoId>/. If the background part was
killed, --wait runs what is missing itself. State: cache/<videoId>/gather.json.
"""
import argparse
import fcntl
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from share import claim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
PY = [str(ROOT / ".venv" / "bin" / "python"), "-I"]
# step: (its output, how many files when complete)
STEPS = {"channel": ("channel.md", 1), "frames": ("frames/*.jpg", 7), "voice_check": ("voice_check.md", 1)}
_state_lock = threading.Lock()


def video_id(arg: str) -> str | None:
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})(?![\w-])", arg)
    return m.group(1) if m else arg if re.fullmatch(r"[\w-]{11}", arg) else None


def load(vid: str) -> dict:
    """Each step's state. Output from before gather.py existed counts as done, and so does a step that completed its
    output after the background process was killed."""
    cache = ROOT / "cache" / vid
    path = cache / "gather.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for step, (output, complete) in STEPS.items():
        found = len(list(cache.glob(output)))
        if (step not in state and found) or (state.get(step, {}).get("status") == "running" and found >= complete):
            state[step] = {"status": "ok", "seconds": 0, "output": f"already in cache/{vid}/"}
    return state


def save(vid: str, step: str, **result) -> None:
    with _state_lock:
        state = load(vid)
        state[step] = result
        path = ROOT / "cache" / vid / "gather.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(path)


def pending(vid: str) -> list[str]:
    state = load(vid)
    return [s for s in STEPS if state.get(s, {}).get("status") not in ("ok", "failed")]  # "running" = was killed


def lock(vid: str):
    """The per-video lock held while its background steps run. None if another process holds it."""
    f = open(ROOT / "cache" / vid / ".gather.lock", "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


def run_step(vid: str, step: str, held) -> None:
    save(vid, step, status="running", seconds=0, output="")
    start = time.monotonic()
    # The step shares the per-video lock: if this process is killed, the video stays locked until the step ends too,
    # so a re-run never collides with leftovers.
    r = subprocess.run([*PY, str(SCRIPTS / f"{step}.py"), vid], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, pass_fds=(held.fileno(),))
    text = (r.stdout if r.returncode == 0 else f"{r.stdout}\n{r.stderr}").strip()
    save(vid, step, status="ok" if r.returncode == 0 else "failed",
         seconds=round(time.monotonic() - start), output=text[-1500:])


def run_pending(vid: str, held) -> None:
    threads = [threading.Thread(target=run_step, args=(vid, s, held)) for s in pending(vid)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def background(vid: str) -> None:
    held = lock(vid)
    if held:
        run_pending(vid, held)
        held.close()


def start(arg: str, comments: bool) -> None:
    vid = video_id(arg)
    if vid:
        claim(vid)  # exits if another repo copy sharing data/ is reviewing this video
    cache = ROOT / "cache" / vid if vid else None
    if cache and (cache / "transcript.txt").exists() and (cache / f"{vid}.info.json").exists() and not comments:
        print(f"transcript already in cache/{vid}/")
    else:
        url = f"https://www.youtube.com/watch?v={vid}" if vid else arg
        r = subprocess.run([str(SCRIPTS / "fetch.sh"), url, *(["--comments"] if comments else [])],
                           stdout=subprocess.PIPE, text=True)
        print(r.stdout.strip())
        done = re.search(r"^Done: .*/([\w-]{11})$", r.stdout, re.M)
        if r.returncode != 0 or not done:
            sys.exit("fetch.sh failed: see AGENTS.md, worker step 2 (browser fallback)")
        vid = done.group(1)
        claim(vid)
    todo = pending(vid)
    if todo:
        proc = subprocess.Popen([*PY, __file__, vid, "--background"], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):  # until it holds the lock, so that an immediate --wait finds it running
            held = lock(vid)
            if held is None or proc.poll() is not None:
                break
            held.close()
            time.sleep(0.1)
        print(f"In the background: {', '.join(todo)}. Work on the transcript now; collect the results with\n"
              f"  .venv/bin/python -I scripts/gather.py {vid} --wait")
    else:
        print("channel, frames and voice check were already gathered")


def wait(vid: str, seconds: float) -> None:
    if not (ROOT / "cache" / vid).is_dir():
        sys.exit(f"nothing gathered for {vid}: run gather.py <url> first")
    end = time.monotonic() + seconds
    while not (held := lock(vid)):
        if time.monotonic() > end:
            print(f"Still running or waiting in the queue: {', '.join(pending(vid))}. Carry on with other work and "
                  "call --wait again (scripts/slots.py shows the queue).")
            sys.exit(3)
        time.sleep(0.5)
    if pending(vid):
        print(f"The background run was interrupted; running {', '.join(pending(vid))} now", flush=True)
        run_pending(vid, held)
    held.close()
    for step, s in load(vid).items():
        print(f"[{s['status']}] {step} ({s['seconds']} s)\n  " + s["output"].replace("\n", "\n  "))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", help="YouTube URL or video id")
    ap.add_argument("--comments", action="store_true", help="also fetch the top comments")
    ap.add_argument("--wait", nargs="?", type=float, const=100, metavar="SECONDS", help="collect the background results")
    ap.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.background or args.wait is not None:
        vid = video_id(args.video) or sys.exit(f"not a YouTube video id or URL: {args.video}")
        background(vid) if args.background else wait(vid, args.wait)
    else:
        start(args.video, args.comments)


if __name__ == "__main__":
    main()
