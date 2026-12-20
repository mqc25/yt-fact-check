#!/usr/bin/env python3
"""Offline tests of the parts that can quietly damage the review history or give a wrong verdict. CI runs them.

Usage: .venv/bin/python -I scripts/selftest.py [-v]

Every test works in a temporary copy of the scripts and templates, with an invented review: the real data/ is never
touched, and nothing is downloaded.
"""
import contextlib
import csv
import gzip
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from fractions import Fraction
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
VID = "selftest001"
REPORT = f"reviews/2026-01-02_{VID}.md"
HELD = 4  # exit code of share.py when another copy holds a lock

ROW = {"date_reviewed": "2026-01-02", "video_id": VID, "revision": "0", "url": f"https://www.youtube.com/watch?v={VID}",
       "title": "A test, with a comma", "channel": "Test Channel", "upload_date": "2026-01-01", "duration": "10:00",
       "topic": "testing", "accuracy": "3.85", "acc_core": "4", "acc_precision": "4", "acc_framing": "4",
       "acc_sourcing": "3", "authenticity": "5", "novelty": "3", "ai_script": "5", "ai_voice": "5", "ai_visuals": "5",
       "ai_overall": "5", "verdict": "Reliable", "confidence": "high", "evidence": "transcript", "rubric": "v4",
       "report": REPORT, "note": ""}  # accuracy = 0.40*4 + 0.20*4 + 0.25*4 + 0.15*3

CLAIMS = "\n".join(f"| {n} | Claim {n} (0:0{n}) | {'core' if n < 3 else 'minor'} | {mark} | [Source {n}](https://example.org/{n}) |"
                   for n, mark in enumerate("✅✅🟡✅❌", 1))
BODY = f"""---
video_id: {VID}
url: {ROW['url']}
title: "{ROW['title']}"
channel: Test Channel
upload_date: 2026-01-01
duration: 10:00
date_reviewed: 2026-01-02
revision: 0
rubric: v4
---

# A test

## Scores (rubric v4)

| Dimension | Score | Reason (test passed) |
|---|---|---|
| **Accuracy (overall)** | **3.85/5** | sum |
| **Verdict** | **Reliable** | rule 6 |
| **Confidence** | **high** | |

## Summary

Invented.

## Claims checked

| # | Claim (timestamp) | Core? | Verdict | Source / note |
|---|---|---|---|---|
{CLAIMS}

**Totals:** 3 ✅ · 1 🟡 · 1 ❌ · 0 ❓

## Sources

""" + "\n".join(f"- [Source {n}](https://example.org/{n})" for n in range(1, 6)) + "\n"


def load(script: str):
    """Import one script from this repo as a module."""
    spec = importlib.util.spec_from_file_location(script, REPO / "scripts" / f"{script}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Workspace(unittest.TestCase):
    """A throwaway copy of the repo with an empty history, as after scripts/setup.sh on a fresh clone."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(REPO / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "templates/data", self.root / "data")
        shutil.copy(REPO / "AGENTS.md", self.root)
        (self.root / "data/reviews").mkdir()
        (self.root / "data/jobs").mkdir()
        self.log = self.root / "data/log.csv"

    def run_script(self, name: str, *args: str):
        env = {k: v for k, v in os.environ.items() if k != "SITE_URL"}
        r = subprocess.run([sys.executable, "-I", str(self.root / "scripts" / name), *args], cwd=self.root, env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        return r.returncode, r.stdout + r.stderr

    def write_review(self, body: str = BODY, **changes: str):
        line = io.StringIO()
        header = self.log.read_text(encoding="utf-8").splitlines()[0].split(",")
        csv.writer(line, lineterminator="").writerow([{**ROW, **changes}[k] for k in header])
        (self.root / "data" / REPORT).write_text(body, encoding="utf-8")
        (self.root / f"data/jobs/{VID}.md").write_text(
            f"---\nvideo_id: {VID}\nstatus: submitted\n---\n\n## Log row\n\n```csv\n{line.getvalue()}\n```\n", encoding="utf-8")

    def held_by_another_copy(self, name: str):
        locks = self.root / "data/.locks"
        locks.mkdir(exist_ok=True)
        (locks / name).write_text(json.dumps({"owner": "other-pc:/repo#1", "token": "t"}), encoding="utf-8")


class Rubric(unittest.TestCase):
    def test_accuracy_and_verdict(self):
        expected_scores = load("check_review").expected_scores
        for (core, prec, framing, sourcing, auth), accuracy, verdict in (
                ((5, 5, 5, 5, 5), "5", "Reliable"),
                ((4, 4, 4, 3, 5), "3.85", "Reliable"),
                ((4, 3, 4, 3, 5), "3.65", "Mostly reliable"),   # accuracy under 3.75
                ((5, 5, 3, 5, 5), "4.5", "Mostly reliable"),    # framing 3
                ((5, 2, 5, 5, 5), "4.4", "Mostly reliable"),    # precision 2
                ((3, 5, 5, 5, 5), "4.2", "Mixed"),              # core 3
                ((4, 2, 3, 2, 5), "3.05", "Mixed"),             # accuracy under 3.25
                ((2, 5, 5, 5, 5), "2", "Misleading"),           # core 2 caps accuracy
                ((5, 5, 2, 5, 5), "4.25", "Misleading"),        # framing 2
                ((5, 5, 5, 5, 2), "5", "Misleading"),           # authenticity 2
                ((1, 5, 5, 5, 5), "1", "False")):
            with self.subTest(core=core, precision=prec, framing=framing, sourcing=sourcing, authenticity=auth):
                row = dict(zip(("acc_core", "acc_precision", "acc_framing", "acc_sourcing", "authenticity"),
                               map(str, (core, prec, framing, sourcing, auth))), rubric="v4")
                got, got_verdict = expected_scores(row)
                self.assertEqual((got[0], got_verdict), (Fraction(accuracy), verdict))
        na = dict.fromkeys(("acc_core", "acc_precision", "acc_framing", "acc_sourcing"), "NA")
        self.assertEqual(expected_scores({**na, "authenticity": "5", "rubric": "v4"}), (None, "Not assessable"))

    def test_same_version_everywhere(self):
        version = load("check_review").RUBRIC
        self.assertIn(f"## Rubric ({version})", (REPO / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertRegex((REPO / "templates/review.md").read_text(encoding="utf-8"), rf"(?m)^rubric: {version}$")


class CheckReview(Workspace):
    def test_good_review_passes(self):
        self.write_review()
        code, out = self.run_script("check_review.py", VID)
        self.assertEqual(code, 0, out)
        self.assertIn("RESULT PASS: 0 error(s), 0 warning(s)", out)

    def test_mistakes_are_caught(self):
        for what, body, changes, message in (
                ("wrong accuracy", BODY, {"accuracy": "4.00"}, "formula gives"),
                ("wrong verdict", BODY, {"verdict": "Mixed"}, "the rules give"),
                ("score out of range", BODY, {"novelty": "6"}, "novelty must be 1-5"),
                ("wrong totals", BODY.replace("3 ✅ · 1 🟡", "4 ✅ · 0 🟡"), {}, "Totals line says"),
                ("claim without a source", BODY.replace("| ❌ | [Source 5](https://example.org/5) |", "| ❌ | well known |"), {},
                 "source cell has no link"),
                ("link missing from Sources", BODY.replace("- [Source 5](https://example.org/5)\n", ""), {},
                 "missing from ## Sources"),
                ("report and log disagree", BODY.replace("**Reliable**", "**Mixed**"), {}, "report verdict")):
            with self.subTest(what):
                self.write_review(body, **changes)
                code, out = self.run_script("check_review.py", VID)
                self.assertEqual(code, 1, out)
                self.assertRegex(out, rf"ERROR .*{re.escape(message)}")


class Merge(Workspace):
    def rows(self):
        with open(self.log, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def test_merge_once(self):
        self.write_review()
        code, out = self.run_script("apply_job.py", VID)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows(), [ROW])
        job = (self.root / f"data/jobs/{VID}.md").read_text(encoding="utf-8")
        self.assertIn("status: applied", job)
        self.assertIn("Claim 5", (self.root / f"site/v/{VID}.html").read_text(encoding="utf-8"))
        self.assertIn(VID, (self.root / "site/index.html").read_text(encoding="utf-8"))
        code, out = self.run_script("apply_job.py", VID)
        self.assertNotEqual(code, 0, "the same revision was merged twice")
        self.assertEqual(self.rows(), [ROW])

    def test_bad_review_is_not_merged(self):
        self.write_review(verdict="Mixed")
        code, _ = self.run_script("apply_job.py", VID)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.rows(), [])

    def test_another_copys_claim_blocks_the_merge(self):
        self.write_review()
        self.held_by_another_copy(f"claim-{VID}")
        code, out = self.run_script("apply_job.py", VID)
        self.assertEqual(code, HELD, out)
        self.assertEqual(self.rows(), [])
        self.assertFalse((self.root / "data/.locks/merge").exists(), "the merge lock was left behind")


class Locks(Workspace):
    def test_own_lock(self):
        for args, expected in ((("claim", VID), 0), (("busy",), HELD), (("release", VID), 0), (("busy",), 0),
                               (("lock",), 0), (("busy",), HELD), (("unlock",), 0), (("busy",), 0)):
            code, out = self.run_script("share.py", *args)
            self.assertEqual(code, expected, f"{args}: {out}")

    def test_another_copys_lock_is_respected(self):
        for name, args in (("merge", ("lock", "--wait", "0")), (f"claim-{VID}", ("claim", VID))):
            self.held_by_another_copy(name)
            for extra in ((), ("--take-over",)):  # it is fresh, so it can't be taken over either
                code, out = self.run_script("share.py", *args, *extra)
                self.assertEqual(code, HELD, out)
            self.run_script("share.py", *(("unlock",) if name == "merge" else ("release", VID)))
            self.assertTrue((self.root / "data/.locks" / name).exists(), f"removed another copy's {name} lock")


class Site(Workspace):
    def test_builds_from_the_empty_starters(self):
        code, out = self.run_script("build_site.py")
        self.assertEqual(code, 0, out)
        for name in ("index", "channels", "calibration", "method"):
            self.assertTrue((self.root / f"site/{name}.html").is_file(), name)


class SourceReader(unittest.TestCase):
    def setUp(self):
        self.mod = load("fetch_source")

    def decode(self, raw: bytes, ctype: str = "text/html"):
        return self.mod.decode("https://example.org/page", ctype, raw, Path(os.devnull))

    @staticmethod
    def zipped(name: str, text: str) -> bytes:
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as z:
            z.writestr(name, text)
        return raw.getvalue()

    def test_article(self):
        text = self.decode(b"<html><script>hidden()</script><p>Ore rose 12%.</p><p>" + b"Real words. " * 100 + b"</p></html>")
        self.assertIn("Ore rose 12%.", text)
        self.assertNotIn("hidden", text)

    def test_blocked_pages_are_not_saved_as_articles(self):
        wall = b"<html><p>Checking the security of your connection.</p><p>" + b"Please wait. " * 100 + b"</p></html>"
        for page in (wall, b"<html><div id=app></div></html>"):
            with self.assertRaises(self.mod.Blocked):
                self.decode(page)

    def serve(self, *parts: bytes, trickle: bytes = b"") -> str:
        """A local site that answers one request with `parts`, then repeats `trickle` for 10 s or until the test ends."""
        site, over = socket.create_server(("127.0.0.1", 0)), threading.Event()
        self.addCleanup(site.close)
        self.addCleanup(over.set)

        def answer():
            with contextlib.suppress(OSError):
                conn, _ = site.accept()
                with conn:
                    conn.recv(65536)
                    conn.sendall(b"".join(parts))
                    end = time.monotonic() + 10  # so a missing time limit fails the test instead of hanging it
                    while trickle and time.monotonic() < end and not over.wait(0.05):
                        conn.sendall(trickle)
        threading.Thread(target=answer, daemon=True).start()
        return f"http://127.0.0.1:{site.getsockname()[1]}/page"

    def run_main(self, *args):
        """Run the script's main() with its cache in a temporary folder; return (exit code, output)."""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fetch_source.py", VID, *args]), contextlib.redirect_stdout(out):
            try:
                self.mod.main()
                code = 0
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def temp_root(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mod.ROOT = Path(tmp.name)
        return self.mod.ROOT

    def test_a_trickling_site_hits_the_time_limit(self):
        self.mod.REQUEST_LIMIT = 0.5
        ok = b"HTTP/1.1 200 OK\r\n"
        for stage, parts, trickle in (("headers", (ok,), b"X-A: b\r\n"), ("body", (ok, b"\r\n"), b"x"),
                                      ("redirect", (b"HTTP/1.1 302 Found\r\nLocation: /next\r\n\r\n",), b"x")):
            url, start = self.serve(*parts, trickle=trickle), time.monotonic()
            with self.subTest(stage), self.assertRaisesRegex(OSError, "time limit"):
                self.mod.http_get(url)
            self.assertLess(time.monotonic() - start, 5, stage)

    def test_whole_and_cut_off_downloads(self):
        ok, page = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n", b"whole page " * 50
        packed = gzip.compress(page)
        zipped = ok + b"Content-Encoding: gzip\r\n\r\n"
        for head, body in ((ok + b"Content-Length: %d\r\n\r\n" % len(page), page), (ok + b"\r\n", page), (zipped, packed),
                           (ok + b"Content-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(page), packed)):  # unpacked size
            url = self.serve(head, body)
            self.assertEqual(self.mod.http_get(url), (url, "text/plain", page))
        for head, body in ((ok + b"Content-Length: 900\r\n\r\n", page), (zipped, packed[:-12]),
                           (ok + b"Transfer-Encoding: chunked\r\n\r\n", b"ff\r\nonly this")):
            with self.subTest(head), self.assertRaises(OSError):
                self.mod.http_get(self.serve(head, body))

    def test_a_late_request_gets_only_the_time_left(self):
        self.mod.DEADLINE = time.monotonic() + 0.5
        url, start = self.serve(b"HTTP/1.1 200 OK\r\n\r\n", trickle=b"x"), time.monotonic()
        self.mod.REQUEST_LIMIT = 8  # short enough to fail, not hang, if the time left is ignored
        with self.assertRaisesRegex(OSError, "time limit"):
            self.mod.http_get(url)
        self.assertLess(time.monotonic() - start, 5)

    def test_all_routes_share_one_time_limit(self):
        self.temp_root()
        self.mod.RUN_LIMIT = 0  # used up at once, so no route may send a request
        code, out = self.run_main(self.serve(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n", b"a page"))
        self.assertEqual(code, 1, out)
        self.assertIn("time limit reached", out)

    def test_a_slow_pdf_conversion_is_a_failed_route(self):
        pdf = self.temp_root() / "a.pdf"
        self.mod.DEADLINE = time.monotonic()  # nothing left, but a PDF already here still gets PDF_MIN
        with mock.patch.object(self.mod.shutil, "which", return_value="pdftotext"), \
                mock.patch.object(self.mod.subprocess, "run", side_effect=subprocess.TimeoutExpired("pdftotext", 1)) as run:
            with self.assertRaisesRegex(OSError, "took too long"):
                self.mod.pdf_to_text(b"%PDF-", pdf)
        self.assertEqual(run.call_args.kwargs["timeout"], self.mod.PDF_MIN)

    def test_max_option(self):
        saved = self.temp_root() / "cache" / VID / "src" / "page.txt"
        saved.parent.mkdir(parents=True)
        saved.write_text("ore rose. " * 8, encoding="utf-8")
        for option, shown in (((), 5), (("--max", "7"), 7)):
            code, out = self.run_main("https://example.org/page", "--name", "page", "--find", "rose", *option)
            self.assertEqual((code, out.count("  …")), (0, shown), out)
        self.assertNotEqual(self.run_main("https://example.org/page", "--max", "0")[0], 0)

    def test_find_limit(self):
        for limit, shown in ((5, 5), (7, 7), (20, 8)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.mod.find("ore rose. " * 8, ["rose"], limit=limit)
            self.assertEqual(out.getvalue().count("  …"), shown)

    def test_word_file(self):
        raw = self.zipped("word/document.xml", "<w:p><w:t>Iron </w:t><w:t>ore</w:t></w:p><w:p><w:t>A &amp; B</w:t></w:p>")
        self.assertEqual(self.decode(raw, "application/octet-stream").split("\n"), ["Iron ore", "A & B"])
        with self.assertRaises(OSError):
            self.decode(self.zipped("xl/workbook.xml", "<x/>"), "application/octet-stream")


if __name__ == "__main__":
    unittest.main()
