"""A small machine-wide queue, so parallel workers share this computer instead of fighting over it.

Work waits in one of three lanes. Each lane runs a limited number of jobs at a time, first come, first served,
across every worker and script in this folder:

  page    short YouTube requests (metadata, captions, channel page)
  media   video and audio downloads
  score   AI-voice scoring (scripts/voice_check.py): heavy on processor and memory

The limits are worked out from the machine each time (see limit()). Override one with an environment variable:
YTR_SLOTS_PAGE, YTR_SLOTS_MEDIA or YTR_SLOTS_SCORE.

  .venv/bin/python -I scripts/slots.py                          # show the limits and what is running
  .venv/bin/python -I scripts/slots.py run page -- <command>    # run a command inside a lane

A place in a lane is a file lock in cache/.queue/. The system drops it when its process ends, even after a crash
or a kill, so nothing ever needs cleaning up by hand.
"""
import fcntl
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from share import copies_reviewing  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "cache" / ".queue"
LANES = ("page", "media", "score")
SCORE_GB = 3.0        # memory one scoring needs (measured: 2.9 GB at its peak)
SCORE_THREADS = 6     # cores per scoring. Measured on 6 cores: 1 x 6, 2 x 3 and 3 x 2 threads finish the same work in
                      # the same time, so running several on few cores gains nothing and costs 3 GB each


def cores() -> int:
    try:
        return len(os.sched_getaffinity(0))  # respects taskset and container limits
    except AttributeError:
        return os.cpu_count() or 1


def memory_gb() -> tuple[float, float]:
    """(total, available) memory in GB."""
    try:
        kb = {k: int(v.split()[0]) for k, v in (line.split(":") for line in open("/proc/meminfo"))}
        return kb["MemTotal"] / 1048576, kb["MemAvailable"] / 1048576
    except (OSError, KeyError, ValueError):  # not Linux
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        return total, total / 2


def limit(lane: str) -> int:
    """How many jobs this lane may run at once on this machine."""
    override = os.environ.get(f"YTR_SLOTS_{lane.upper()}", "")
    if override.isdigit() and int(override) > 0:
        return int(override)
    if lane == "score":  # bounded by processor cores and by 60 % of the memory
        return max(1, min(cores() // SCORE_THREADS, int(memory_gb()[0] * 0.6 / SCORE_GB)))
    # YouTube answers too many parallel requests with "confirm you're not a bot", on any machine: stay low. Copies of
    # this repo that share data/ probably share an internet address too, so they split the allowance.
    most = max(2, min(4, cores() // 2)) if lane == "media" else 2
    return max(1, most // copies_reviewing())


def score_threads() -> int:
    """Threads for one scoring: an even share of the cores."""
    return max(1, cores() // limit("score"))


def _try_lock(path: Path):
    f = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


def _take(lane: str, label: str):
    """Lock a free place in the lane, or return None."""
    places = [_try_lock(QUEUE / f"{lane}-{i}.lock") for i in range(limit(lane))]
    free = [f for f in places if f]
    if not free:
        return None
    # Never start a second scoring that the free memory can't hold; a lone one always may start.
    if lane == "score" and len(free) < len(places) and memory_gb()[1] < SCORE_GB + 1:
        free_place = None
    else:
        free_place = free.pop(0)
    for f in free:
        f.close()
    if free_place:
        free_place.truncate(0)
        free_place.write(f"{label} (pid {os.getpid()}, since {time.strftime('%H:%M:%S')})\n")
        free_place.flush()
    return free_place


@contextmanager
def slot(lane: str, label: str = ""):
    """Hold a place in a lane while the block runs. Yields the seconds spent waiting for it."""
    if lane not in LANES:
        raise ValueError(f"unknown lane {lane!r}")
    QUEUE.mkdir(parents=True, exist_ok=True)
    start, place = time.monotonic(), None
    # The gate makes it a queue: only the process at its head looks for a free place, the rest wait behind it.
    with open(QUEUE / f"{lane}.gate", "a", encoding="utf-8") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        while not (place := _take(lane, label)):
            time.sleep(0.3)
    try:
        yield time.monotonic() - start
    finally:
        place.close()


def ytdlp(vid: str, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
    """yt-dlp for one video, inside the media lane. Reuses the links in its info.json when they still work (they
    expire after some hours), which saves a page request; otherwise it asks YouTube again."""
    venv = ROOT / ".venv" / "bin"
    env = dict(os.environ, PATH=f"{venv}{os.pathsep}{os.environ.get('PATH', '')}")
    info = ROOT / "cache" / vid / f"{vid}.info.json"
    sources = [["--load-info-json", str(info)]] if info.exists() else []
    with slot("media", f"download {vid}"):
        for source in [*sources, [f"https://www.youtube.com/watch?v={vid}"]]:
            r = subprocess.run([str(venv / "yt-dlp"), "-q", "--no-warnings", *args, *source],
                               capture_output=True, text=True, env=env, timeout=timeout)
            if r.returncode == 0:
                break
    return r


def status() -> None:
    total, avail = memory_gb()
    print(f"{cores()} cores, {total:.1f} GB memory ({avail:.1f} GB available); {score_threads()} threads per scoring")
    for lane in LANES:
        running = []
        for path in sorted(QUEUE.glob(f"{lane}-*.lock")):
            if f := _try_lock(path):
                f.close()
            else:
                running.append(path.read_text(encoding="utf-8").strip())
        print(f"  {lane:6s} {len(running)}/{limit(lane)} running" + "".join(f"\n           {r}" for r in running))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        status()
    elif len(sys.argv) > 4 and sys.argv[1] == "run" and sys.argv[2] in LANES and sys.argv[3] == "--":
        with slot(sys.argv[2], " ".join(Path(a).name for a in sys.argv[4:6])):
            code = subprocess.run(sys.argv[4:]).returncode
        sys.exit(code)
    else:
        sys.exit(__doc__)
