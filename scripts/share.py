"""Keep several copies of this repo (e.g. two computers) from colliding when they share one data/ folder.

  .venv/bin/python -I scripts/share.py                     # who holds what
  .venv/bin/python -I scripts/share.py claim <videoId> …   # before reviewing a video: nobody else may review it
  .venv/bin/python -I scripts/share.py release <videoId> … # give a claim back (apply_job.py does it after a merge)
  .venv/bin/python -I scripts/share.py lock                # before editing log.csv, channels.md, CALIBRATION.md, issues.md
  .venv/bin/python -I scripts/share.py unlock              # when those edits are done
  .venv/bin/python -I scripts/share.py busy                # exit code 4 if this copy is reviewing or merging

Exit code 4: another copy holds it (the message says which, and for how long). If that copy crashed or was switched
off, add --take-over: it is refused until the claim is 6 hours old, or the lock 1 hour.

Each claim or lock is a file in data/.locks/, created with "fail if it exists", which is atomic on local disks and on
NFS and SMB shares (flock is not reliable there). The owner is a repo copy, not a process, because a merge spans
several commands. So it does not separate two supervisor sessions working in the same copy.
"""
import argparse
import csv
import json
import os
import secrets
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LOCKS = DATA / ".locks"
STALE_HOURS = {"claim": 6, "merge": 1}  # from this age on, --take-over is allowed
HELD = 4  # exit code


def me() -> str:
    """This repo copy's identity: computer name, folder, and a random part in case two computers share both."""
    path = ROOT / ".copy_id"
    if not path.exists():
        tmp = ROOT / f".copy_id.{secrets.token_hex(4)}"
        tmp.write_text(secrets.token_hex(8), encoding="utf-8")
        try:
            os.link(tmp, path)  # never replaces one that a parallel worker just made
        except FileExistsError:
            pass
        tmp.unlink()
    return f"{socket.gethostname()}:{ROOT}#{path.read_text(encoding='utf-8')}"


def check_data() -> None:
    """Stop if the data folder isn't really there, e.g. a share that isn't mounted."""
    if not (DATA / "log.csv").exists():
        where = f" (a link to {os.readlink(DATA)})" if DATA.is_symlink() else ""
        sys.exit(f"data/log.csv not found{where}. If data/ is on a share, is it mounted? Otherwise run scripts/setup.sh.")


def read(path: Path) -> dict | None:
    """What a lock file says, or None if it is gone."""
    try:
        text, made = path.read_text(encoding="utf-8"), path.stat().st_mtime
    except FileNotFoundError:
        return None
    try:
        info = json.loads(text)
    except ValueError:  # being written at this moment, or its writer crashed
        info = {"owner": "unknown", "token": ""}
    return {**info, "hours": max(0.0, (time.time() - made) / 3600)}


def kind(name: str) -> str:
    return name.split("-", 1)[0]


def take(name: str, take_over: bool = False) -> dict | None:
    """Get the lock `name` for this copy ("merge" or "claim-<videoId>"). Returns None if we have it, else its holder."""
    LOCKS.mkdir(exist_ok=True)
    path = LOCKS / name
    while True:
        try:
            with open(path, "x", encoding="utf-8") as f:
                json.dump({"owner": me(), "token": secrets.token_hex(8)}, f)
            return None
        except FileExistsError:
            pass
        held = read(path)
        if held is None:
            continue  # released just now
        if held["owner"] == me():
            os.utime(path)  # still in use
            return None
        if not take_over or held["hours"] < STALE_HOURS[kind(name)]:
            return held
        remove_stale(name, held["token"])


def remove_stale(name: str, token: str) -> None:
    """Delete an abandoned lock. One copy at a time: otherwise a slow one could delete the lock that a faster one has
    just created in its place, and both would think they hold it."""
    guard = LOCKS / f".takeover-{name}"
    try:
        open(guard, "x").close()
    except FileExistsError:
        try:
            if time.time() - guard.stat().st_mtime > 600:  # its maker crashed (this normally takes milliseconds)
                guard.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        time.sleep(0.02)
        return
    try:
        held = read(LOCKS / name)
        if held and held["token"] == token and held["hours"] >= STALE_HOURS[kind(name)]:
            (LOCKS / name).unlink(missing_ok=True)
    finally:
        guard.unlink(missing_ok=True)


def drop(name: str) -> bool:
    """Release `name` if this copy holds it."""
    held = read(LOCKS / name)
    if held and held["owner"] == me():
        (LOCKS / name).unlink(missing_ok=True)
        return True
    return False


def holds(name: str) -> bool:
    return (read(LOCKS / name) or {}).get("owner") == me()


def busy() -> bool:
    """Whether this copy is reviewing or merging. Forgotten, stale claims don't count."""
    for path in LOCKS.glob("[cm]*"):
        held = read(path)
        if held and held["owner"] == me() and held["hours"] < STALE_HOURS[kind(path.name)]:
            return True
    return False


def age(hours: float) -> str:
    return f"{hours * 60:.0f} min" if hours < 2 else f"{hours:.1f} h"


def blocked(name: str, held: dict) -> str:
    what = "the merge lock" if name == "merge" else f"the claim on {name[6:]}"
    stale = held["hours"] >= STALE_HOURS[kind(name)]
    return (f"{held['owner'].split('#')[0]} holds {what}, last active {age(held['hours'])} ago. "
            + ("If that copy crashed or is switched off, re-run with --take-over." if stale else
               "Try again later." if name == "merge" else "Don't review this video here."))


def lock_merge(wait: float = 60, take_over: bool = False) -> None:
    """Hold the merge lock, or exit with code 4 if another copy keeps it for longer than `wait` seconds."""
    check_data()
    end = time.monotonic() + wait
    while held := take("merge", take_over):
        if time.monotonic() > end or held["hours"] >= STALE_HOURS["merge"]:
            print(blocked("merge", held), file=sys.stderr)
            sys.exit(HELD)
        time.sleep(1)


def claim(vid: str, take_over: bool = False) -> None:
    """Claim a video, or exit with code 4 if another copy is reviewing it."""
    check_data()
    if held := take(f"claim-{vid}", take_over):
        print(blocked(f"claim-{vid}", held), file=sys.stderr)
        sys.exit(HELD)


_reviewing = (0.0, 1)


def copies_reviewing() -> int:
    """How many copies have videos in progress, this one included. Cached, since the queue asks several times a second."""
    global _reviewing
    if time.monotonic() > _reviewing[0]:
        owners = {me()}
        try:
            for path in LOCKS.glob("claim-*"):
                held = read(path)
                if held and held["hours"] < STALE_HOURS["claim"]:
                    owners.add(held["owner"])
        except OSError:
            pass  # share unreachable
        _reviewing = (time.monotonic() + 10, len(owners))
    return _reviewing[1]


def status() -> None:
    print(f"data/ is {'a link to ' + os.readlink(DATA) if DATA.is_symlink() else 'a folder in this copy'}; "
          f"copies reviewing now, this one included: {copies_reviewing()}")
    rows = [(p.name, held) for p in sorted(LOCKS.glob("[cm]*")) if (held := read(p))]
    for name, held in rows:
        who = "this copy" if held["owner"] == me() else held["owner"].split("#")[0]
        print(f"  {name}: {who}, last active {age(held['hours'])} ago")
    if not rows:
        print("  no claims or locks")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", nargs="?", default="status", choices=("status", "claim", "release", "lock", "unlock", "busy"))
    ap.add_argument("video_ids", nargs="*", metavar="videoId")
    ap.add_argument("--wait", type=float, default=60, metavar="SECONDS", help="lock: how long to wait for another copy")
    ap.add_argument("--take-over", action="store_true", help="take a claim or lock left behind by a copy that is gone")
    args, extra = ap.parse_known_args()
    vids = args.video_ids + extra  # a video id may start with "-"
    if bad := [v for v in vids if len(v) != 11 or not v.replace("-", "a").replace("_", "a").isalnum()]:
        ap.error(f"not a video id: {' '.join(bad)}")
    if (args.action in ("claim", "release")) != bool(vids):
        ap.error("claim and release need video ids; the other actions take none")
    if args.action == "busy":  # for scripts/auto_sync.sh; an unreachable share means no review can be running
        sys.exit(HELD if busy() else 0)
    check_data()
    if args.action == "status":
        status()
    elif args.action == "lock":
        lock_merge(args.wait, args.take_over)
        print("You hold the merge lock. Re-read the shared files now (another copy may have changed them), edit, then: "
              "scripts/share.py unlock")
    elif args.action == "unlock":
        print("Merge lock released." if drop("merge") else "This copy did not hold the merge lock.")
    elif args.action == "release":
        for vid in vids:
            print(f"{vid}: " + ("released" if drop(f"claim-{vid}") else "not claimed by this copy"))
    else:
        code = 0
        for vid in vids:
            if held := take(f"claim-{vid}", args.take_over):
                print(f"{vid}: {blocked(f'claim-{vid}', held)}")
                code = HELD
                continue
            with open(DATA / "log.csv", encoding="utf-8", newline="") as f:
                revs = [r["revision"] for r in csv.DictReader(f) if r["video_id"] == vid]
            print(f"{vid}: claimed" + (f". Already reviewed (latest revision {revs[-1]}): re-score only if the user "
                                       "agrees, otherwise release it" if revs else ""))
        sys.exit(code)


if __name__ == "__main__":
    main()
