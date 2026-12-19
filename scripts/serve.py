"""Serve the review site over HTTP, using only Python's standard library.

Usage:
  .venv/bin/python -I scripts/serve.py              # http://127.0.0.1:8000, this computer only
  .venv/bin/python -I scripts/serve.py --lan        # also reachable from phones/computers on your network
  .venv/bin/python -I scripts/serve.py --port 8080 --no-build

Builds site/ first and rebuilds it whenever the data changes (unless --no-build). While it runs, it writes the site's address to .site_url
(git-ignored), so scripts/apply_job.py prints links that point at this server. Stop it with Ctrl+C.
You don't need this to read the reviews: opening site/index.html as a file works too.
"""
import argparse
import functools
import http.server
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from build_site import watch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
URL_FILE = ROOT / ".site_url"


def lan_ip() -> str:
    """This machine's address on the local network. A UDP connect sends no packets; it only picks a route."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # only log errors
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="first port to try (default 8000)")
    ap.add_argument("--lan", action="store_true", help="listen on all interfaces, for other devices on your network")
    ap.add_argument("--no-build", action="store_true", help="serve site/ as it is, and never rebuild it")
    args = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # show the address at once, even when output goes to a file

    if not args.no_build:
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "build_site.py")], cwd=ROOT, check=True)
    if not (SITE / "index.html").exists():
        sys.exit("site/index.html not found: run scripts/build_site.py first")

    bind = "0.0.0.0" if args.lan else "127.0.0.1"
    handler = functools.partial(QuietHandler, directory=str(SITE))
    server = None
    for port in range(args.port, args.port + 20):  # skip ports already in use
        try:
            server = http.server.ThreadingHTTPServer((bind, port), handler)
            break
        except OSError:
            continue
    if server is None:
        sys.exit(f"no free port in {args.port}-{args.port + 19}")
    port = server.server_address[1]

    url = f"http://{lan_ip() if args.lan else '127.0.0.1'}:{port}"
    URL_FILE.write_text(url + "\n", encoding="utf-8")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so `kill` also cleans up
    print(f"Serving {SITE.relative_to(ROOT)}/ at {url}/" + ("  (reachable from your local network)" if args.lan else ""))
    if args.lan:
        print("Anyone on this network can read the reviews. If other devices can't connect, allow the port in your firewall.")
    if not args.no_build:
        threading.Thread(target=watch, daemon=True).start()
    print("Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if URL_FILE.exists() and URL_FILE.read_text(encoding="utf-8").strip() == url:
            URL_FILE.unlink()  # only our own address: another serve.py may have started since
        print("\nStopped.")


if __name__ == "__main__":
    main()
