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
       "acc_sourcing": "3", "balance": "4", "authenticity": "5", "novelty": "3", "ai_script": "5", "ai_voice": "5", "ai_visuals": "5",
       "ai_overall": "5", "verdict": "Reliable", "confidence": "high", "evidence": "transcript", "rubric": "v5",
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
rubric: v5
---

# A test

## Scores (rubric v5)

| Dimension | Score | Reason (test passed) |
|---|---|---|
| **Accuracy (overall)** | **3.85/5** | sum |
| Balance | 4/5 | side point |
| **Verdict** | **Reliable** | rule 6 |
| **Confidence** | **high** | |

## Summary

Invented.

## Claims checked

| # | Claim (timestamp) | Core? | Verdict | Source / note |
|---|---|---|---|---|
{CLAIMS}

**Totals:** 3 ✅ · 1 🟡 · 1 ❌ · 0 ❓

## Bias check

Cherry-picking on a side point (0:05).

## Sources

""" + "\n".join(f"- [Source {n}](https://example.org/{n})" for n in range(1, 6)) + "\n"


TEMPLATE_BIAS = (REPO / "templates/review.md").read_text(encoding="utf-8").split("## Bias check")[1].split("\n## ")[0].strip()

SUMMARY = """---
video_id: selftest001
---

# Summary: A test

## In short

Invented.

## Main points

- **Ore rose.** By a lot [01:05].
  **Review:** only a little ([Source 1](https://example.org/1)).

## Section by section

### [00:00] Start

""" + "Hello. " * 300 + """

### [08:20] End

Bye.

## Worth watching yourself

- [08:20]–[09:00]: the end.
"""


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
        shutil.copytree(REPO / "templates/data", self.root / "templates/data")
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
        header = (self.root / "templates/data/log.csv").read_text(encoding="utf-8").strip().split(",")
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

    def test_balance_limits_the_verdict_from_v5(self):
        expected_scores = load("check_review").expected_scores
        good = dict.fromkeys(("acc_core", "acc_precision", "acc_framing", "acc_sourcing", "authenticity"), "5")
        for change, verdict in (({"balance": "5"}, "Reliable"), ({"balance": "4"}, "Reliable"), ({"balance": "3"}, "Mostly reliable"),
                                ({"balance": "2"}, "Misleading"), ({"balance": "1"}, "Misleading"), ({"balance": "2", "acc_core": "1"}, "False"),
                                ({"balance": "3", "acc_core": "3"}, "Mixed"), ({"rubric": "v4"}, "Reliable"), ({"rubric": "v4", "balance": ""}, "Reliable")):
            with self.subTest(change):
                (accuracy, _), got = expected_scores({**good, "rubric": "v5", **change})
                self.assertEqual(got, verdict)
                if "acc_core" not in change:
                    self.assertEqual(accuracy, 5, "balance must not change accuracy")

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
                ("no balance score", BODY, {"balance": ""}, "balance must be 1-5"),
                ("balance NA with accuracy", BODY, {"balance": "NA"}, "exactly when accuracy is NA"),
                ("balance on an old rubric", BODY.replace("rubric: v5", "rubric: v4"), {"rubric": "v4"}, "has no balance score"),
                ("balance skipped with an old rubric", BODY, {"rubric": "v4", "balance": ""}, "must be the report's own"),
                ("misspelled rubric", BODY.replace("rubric: v5", "rubric: 5"), {"rubric": "5", "balance": ""}, "must be the report's own"),
                ("balance isn't a whole number", BODY.replace("| Balance | 4/5", "| Balance | 4.5/5"), {}, "says balance nothing"),
                ("balance missing in the report", BODY.replace("| Balance | 4/5 | side point |\n", ""), {}, "says balance nothing"),
                ("no bias check", BODY.replace("## Bias check", "## Other"), {}, "Bias check is missing, or still"),
                ("bias check not filled in", BODY.replace("Cherry-picking on a side point (0:05).", TEMPLATE_BIAS), {}, "template's instructions"),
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


class Summary(Workspace):
    def write_summary(self, text: str = SUMMARY):
        folder = self.root / "data/summaries"
        folder.mkdir(exist_ok=True)
        (folder / f"{VID}.md").write_text(text, encoding="utf-8")

    def test_good_summary_is_checked_and_shown(self):
        self.write_review()
        self.write_summary()
        code, out = self.run_script("check_review.py", VID)
        self.assertEqual(code, 0, out)
        self.assertIn("RESULT PASS: 0 error(s), 0 warning(s)", out)
        self.assertRegex(out, r"summary: \d+ words, plus \d+ in 2 detailed parts")
        code, out = self.run_script("apply_job.py", VID)
        self.assertEqual(code, 0, out)
        page = (self.root / f"site/v/{VID}.html").read_text(encoding="utf-8")
        self.assertIn('id="summary" open', page)
        short, detail = page.split('<details class="report summary" id="detail">')  # closed until the reader opens it
        self.assertIn("Ore rose.", short)
        self.assertNotIn("Hello.", short)
        self.assertIn("2 parts, about 1 min to read", detail)
        for link in ('<a href="#summary">Short summary', '<a href="#detail">Detailed summary'):
            self.assertIn(link, short)
        self.assertIn("<h2>Review in brief</h2>", page)  # the report's own section
        self.assertNotIn("<h2>Summary</h2>", page)
        self.assertIn('"summary": true', (self.root / "site/index.html").read_text(encoding="utf-8"))
        self.assertIn('<br><strong class="review">Review:</strong> only a little', page)
        self.assertIn(f'<a href="{ROW["url"]}&amp;t=500s">8:20</a>', page)

    def test_mistakes_are_caught(self):
        self.write_review()  # the video is 10:00 long
        for what, text, kind, message in (
                ("missing section", SUMMARY.replace("## In short", "## Intro"), "ERROR", "'## In short' is missing"),
                ("time after the end", SUMMARY.replace("[01:05]", "[10:05]"), "ERROR", "after the end"),
                ("point without a time", SUMMARY.replace(" [01:05]", ""), "ERROR", "main point without a time"),
                ("numbered point without a time", SUMMARY.replace("- **Ore", "1. **Ore").replace(" [01:05]", ""), "ERROR", "main point without a time"),
                ("time only in our note", SUMMARY.replace(" [01:05]", "").replace("only a little", "no [01:05]"), "ERROR", "main point without"),
                ("no list of points", SUMMARY.replace("- **Ore", "**Ore"), "ERROR", "has no list of points"),
                ("other heading", SUMMARY.replace("## Section by section", "## Section by section (long)"), "ERROR", "'## Section by section' is missing"),
                ("part without a time", SUMMARY.replace("### [08:20] End", "### End"), "ERROR", "needs a heading"),
                ("wrong order", SUMMARY.replace("### [00:00]", "### [09:00]"), "ERROR", "out of order"),
                ("end not covered", SUMMARY.replace("### [08:20]", "### [02:00]"), "WARN", "is the end covered"),
                ("detail too thin", SUMMARY.replace("Hello. ", ""), "WARN", "aim for about 450"),
                ("detail too long", SUMMARY.replace("Hello. ", "Hello. " * 3), "WARN", "aim for about 450"),
                ("short version too long", SUMMARY.replace("Invented.", "Invented. " * 900), "WARN", "aim for at most 600")):
            with self.subTest(what):
                self.write_summary(text)
                code, out = self.run_script("check_review.py", VID)
                self.assertEqual(code, 1 if kind == "ERROR" else 0, out)
                self.assertRegex(out, rf"{kind} .*{re.escape(message)}")

    def test_a_wrapped_point_is_fine(self):
        self.write_review()
        self.write_summary(SUMMARY.replace("By a lot [01:05]", "By a lot\n  in one year [01:05]"))
        code, out = self.run_script("check_review.py", VID)
        self.assertEqual(code, 0, out)

    def test_a_promised_summary_must_exist(self):
        self.write_review()
        job = self.root / f"data/jobs/{VID}.md"
        job.write_text(job.read_text(encoding="utf-8").replace("status: submitted", "status: submitted\nsummary: yes"), encoding="utf-8")
        code, out = self.run_script("check_review.py", VID)
        self.assertEqual(code, 1, out)
        self.assertIn("there is no data/summaries/", out)

    def test_times_become_links(self):
        link = load("build_site").link_times
        for text, expected in (("[00:05]", "[0:05](https://y/w?v=a&t=5s)"), ("[83:20]", "[1:23:20](https://y/w?v=a&t=5000s)"),
                               ("[1:23:20]", "[1:23:20](https://y/w?v=a&t=5000s)"), ("[12:34](x)", "[12:34](x)"), ("[note]", "[note]")):
            self.assertEqual(link(text, "https://y/w?v=a"), expected)


class Frames(unittest.TestCase):
    def test_sheet_alone_downloads_nothing(self):
        for args, downloads in ((["--sheet"], 0), (["--sheet", "--at", "0:05"], 1), (["--sheet", "--n", "2"], 1), ([], 1)):
            mod = load("frames")
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            mod.ROOT = mod.VENV_BIN = Path(tmp.name)
            (mod.ROOT / "ffmpeg").touch()
            got = subprocess.CompletedProcess([], 0, stdout=str(mod.ROOT / "video.mp4"), stderr="  Duration: 00:01:00.00, x")
            with mock.patch.object(mod, "ytdlp", return_value=got) as ytdlp, mock.patch.object(mod, "make_sheets") as sheets, \
                    mock.patch.object(mod.subprocess, "run", return_value=got), mock.patch.object(sys, "argv", ["frames.py", VID, *args]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.subTest(args):
                mod.main()
                self.assertEqual((ytdlp.call_count, sheets.call_count), (downloads, int("--sheet" in args)))


class LinkCheck(unittest.TestCase):
    def test_redirects_to_the_site_root(self):
        page = "https://example.org/txt/1"
        for final, kind in (("https://example.org/", "errors"), ("https://example.org/#top", "errors"),
                            ("https://example.org/#/", "errors"), ("https://example.org/#/detail?id=1", "warns")):
            mod = load("check_review")
            with mock.patch.object(mod, "fetch_link", return_value=(200, final, "")), self.subTest(final):
                mod.check_links([page])
                self.assertEqual({k: len(getattr(mod, k)) for k in ("errors", "warns")},
                                 {"errors": 0, "warns": 0, kind: 1})

    def test_overloaded_server_is_retried(self):
        archive, other = "https://web.archive.org/web/2026/https://example.org/a", "https://example.org/a"
        down, ok, gone = 503, 200, 404
        for url, codes, errors, warns in ((archive, (down, ok), 0, 0), (archive, (down, down), 0, 1),
                                          (archive, (gone,), 1, 0), (other, (down, down), 1, 0)):
            mod = load("check_review")
            with mock.patch.object(mod, "fetch_link", side_effect=[(c, url, "") for c in codes]), \
                    mock.patch.object(mod.time, "sleep"), self.subTest(url=url, codes=codes):
                mod.check_links([url])
                self.assertEqual((len(mod.errors), len(mod.warns)), (errors, warns))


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

    def old_log(self):
        """A log from before rubric v5: no balance column, one row."""
        old = {**{k: v for k, v in ROW.items() if k != "balance"}, "video_id": "oldvideo001", "rubric": "v4", "note": 'a "quoted", note\non two lines'}
        with open(self.log, "w", encoding="utf-8", newline="") as f:
            out = csv.DictWriter(f, list(old))
            out.writeheader()
            out.writerow(old)
        return old

    def test_first_v5_merge_upgrades_an_old_log(self):
        old = self.old_log()
        self.write_review()
        code, out = self.run_script("apply_job.py", VID)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows(), [{**old, "balance": ""}, ROW])
        self.assertEqual(list(self.rows()[0]), load("check_review").log_fields())
        self.assertIn("not scored", (self.root / "site/v/oldvideo001.html").read_text(encoding="utf-8"))
        self.assertNotIn("not scored", (self.root / f"site/v/{VID}.html").read_text(encoding="utf-8"))

    def test_blank_lines_and_a_byte_order_mark_are_fine(self):
        old = self.old_log()
        self.log.write_bytes(b"\xef\xbb\xbf" + self.log.read_bytes() + b"\r\n")
        self.write_review()
        code, out = self.run_script("apply_job.py", VID)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows(), [{**old, "balance": ""}, ROW])

    def test_a_log_that_does_not_fit_is_left_alone(self):
        for what, change in (("unknown column", lambda t: t.replace("novelty,", "novelty,sparkle,", 1)), ("short row", lambda t: t + "2026-01-02,x\r\n")):
            self.old_log()
            self.log.write_bytes(change(self.log.read_bytes().decode()).encode())
            before = self.log.read_bytes()
            self.write_review()
            code, out = self.run_script("apply_job.py", VID)
            with self.subTest(what):
                self.assertNotEqual(code, 0, out)
                self.assertEqual(self.log.read_bytes(), before)
                self.assertFalse((self.root / "data/.locks/merge").exists(), "the merge lock was left behind")

    def test_upgrade_by_hand_needs_the_lock(self):
        old = self.old_log()
        self.assertNotEqual(self.run_script("apply_job.py", "--upgrade-log")[0], 0)
        self.assertEqual(self.rows(), [old])
        self.run_script("share.py", "lock")
        code, out = self.run_script("apply_job.py", "--upgrade-log")
        self.assertEqual((code, self.rows()), (0, [{**old, "balance": ""}]), out)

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

    def test_dead_article_redirects_are_not_ok(self):
        art = "https://news.example/a/story"
        for final in ("http://news.example/", "https://news.example", "https://news.example/error", "https://news.example/404.html"):
            self.assertTrue(self.mod.dead_end(art, final), final)
        for asked, final in (("https://m.news.example/a/story", "https://news.example/"), ("https://blog.news.example/2019/post", "https://www.news.example/"),
                             ("https://news.example/en/", "https://news.example/error"), ("https://news.example/index.html", "https://news.example/404.html")):
            self.assertTrue(self.mod.dead_end(asked, final), asked)
        for asked, final in ((art, art + "/"), (art, "https://news.example/#/detail?id=1"), (art, "https://news.example/a/error-rates"),
                             ("https://news.example/", "https://www.news.example/"), ("https://news.example/?p=12", "https://news.example/"),
                             ("https://news.example/index.html", "https://news.example/"), ("https://news.example/en/", "https://news.example/"),
                             ("https://user.example/project/", "https://project.example/")):  # moved: accepted, with a note
            self.assertFalse(self.mod.dead_end(asked, final), final)

    def test_dead_article_falls_back_to_the_archive(self):
        page = b"<html><p>" + b"We have closed. " * 100 + b"</p></html>"
        story = b"<html><p>" + b"The real story. " * 100 + b"</p></html>"
        self.mod.http_get = lambda url, *a, **k: ("https://news.example/", "text/html", page) if "archive" not in url else (url, "text/html", story)
        self.mod.wayback = lambda url: ("https://web.archive.org/web/2026/x", "https://web.archive.org/web/2026id_/x", "Wayback Machine snapshot")
        log = []
        cite, _, text = self.mod.fetch("https://news.example/a/story", Path(os.devnull), log)
        self.assertIn("web.archive.org", cite)
        self.assertIn("The real story.", text)
        self.assertIn("home page", log[0])

    def test_document_link_to_a_moved_archives_front_page_falls_back_to_the_archive(self):
        story = b"<html><p>" + b"The real paper. " * 100 + b"</p></html>"
        self.mod.wayback = lambda url: ("https://web.archive.org/web/2026/x", "https://web.archive.org/web/2026id_/x", "Wayback Machine snapshot")
        asked, moved = "https://old.example/v1/p1.pdf", "https://new.example/journals/"
        short = b"<html><p>" + b"Browse our journals. " * 40 + b"</p>"
        has_document = (b'<a href="/p1.pdf">Paper</a>', b"<a href='/p1.pdf'>Paper</a>", b"<a href=/p1.pdf>Paper</a>", b'<a href="/doi/epdf/a.b/c">Paper</a>', b'<a href="/pdf/2101.00001v2">Paper</a>',
                        b'<a href="/p1.docx">Paper</a>', b'<meta name="citation_pdf_url" content="/x">',
                        b'<a href="/cgi/viewcontent.cgi?article=1">Paper</a>', b'<meta name="citation_title" content="Paper">')
        # kept, with a warning if it may be the wrong page: it has the document, is long, is on the same site, or no document was asked for
        for url, final, page, kept, warned in ((asked, moved, short, False, False), *((asked, moved, short + d, True, b"<meta" in d) for d in has_document),
                                               (asked, moved, short + b"<p>" + b"Full text. " * 400, True, True), (asked, "https://old.example/v1/p1", short, True, False),
                                               ("https://old.example/node/12", moved, short, True, True), ("https://old.example/a/b", "https://new.example/n/m/c", short, True, False),
                                               ("https://old.example/a/b", "https://new.example/story-12", short, True, False),
                                               ("https://old.example/a/b", "https://new.example/story?id=x", short, True, False),
                                               ("https://old.example/2012/05/why-ravens-ant.html", "https://new.example/why-ravens-ant/", short, True, False)):
            self.mod.http_get = lambda url, *a, **k: (final, "text/html", page) if "archive" not in url else (url, "text/html", story)
            log = []
            cite, _, text = self.mod.fetch(url, Path(os.devnull), log)
            with self.subTest(url=url, final=final, page=page[-60:]):
                self.assertEqual((cite, "The real paper." in text), (final, False) if kept else ("https://web.archive.org/web/2026/x", True))
                self.assertEqual(any("Check that it is the source" in line for line in log), warned, log)
        self.mod.http_get = lambda url, *a, **k: (moved, "", short) if "archive" not in url else (url, "text/html", story)
        self.assertIn("The real paper.", self.mod.fetch(asked, Path(os.devnull), [])[2])  # no type header: told by its content
        self.mod.http_get = lambda url, *a, **k: (moved, "", short + has_document[0])
        self.assertEqual(self.mod.fetch(asked, Path(os.devnull), [])[0], moved)  # cite the page that was read

    def test_an_item_sent_to_its_sites_list_page_is_flagged(self):
        item = "https://gems.example/gallery/kenya-sapphire"
        for asked, final, warned in ((item, "https://www.gems.example/gem-gallery/", True), (item, item + "/", False),
                                     (item, "https://gems.example/kenya-sapphire", False), (item, "https://gems.example/stones/kenya", False),
                                     (item, "https://gems.example/gems?id=x", False), (item, "https://gems.example/story-12", False),
                                     (item, "https://gems.example/gems/#top", False), (item, "https://other.example/gems/#top", False),
                                     (item, "https://other.example/gems/", True), (item, "https://gems.example/gal%C3%A9rie/", True),
                                     (item, "https://gems.example/Kenya_Sapphire.html", False), (item + "/amp", item, False),
                                     (item + "/print/", item, False), (item + "/index.html", item + "/", False),
                                     ("https://gems.example/en/index.html", "https://gems.example/en/", False),
                                     ("https://gems.example/en/home.html", "https://gems.example/", False),
                                     ("https://gems.example/gallery", "https://gems.example/gem-gallery/", False),
                                     ("https://gems.example/files/p1.pdf", "https://gems.example/paper", False)):
            with self.subTest(asked=asked, final=final):
                self.assertEqual("Check that it is the source" in self.mod.moved_note(asked, final), warned)

    def test_a_moved_pdf_is_read_whatever_its_type_header_says(self):
        self.mod.pdf_to_text = lambda raw, path: "[Scanned PDF]"
        self.mod.wayback = lambda url: None
        asked = "https://old.example/v1/p1.pdf"
        for ctype in ("application/pdf", "text/html"):
            self.mod.http_get = lambda url, *a, **k: ("https://cdn.example/files/x", ctype, b"%PDF-1.4 scan")
            log = []
            with self.subTest(ctype):
                self.assertEqual(self.mod.fetch(asked, Path(os.devnull), log), (asked, "direct", "[Scanned PDF]"), log)
                self.assertFalse([line for line in log if "Check that it is" in line], log)

    def test_a_refused_pages_links_are_not_saved_with_the_abstract(self):
        page = b'<html><p>' + b"Browse our journals. " * 40 + b'</p><a href="https://new.example/shop">Shop</a></html>'
        record = json.dumps({"resultList": {"result": [{"id": "1", "title": "Paper", "abstractText": "The abstract."}]}}).encode()
        self.mod.http_get = lambda url, *a, **k: (url, "application/json", record) if "ebi.ac.uk" in url else ("https://new.example/journals/", "text/html", page)
        _, route, _ = self.mod.fetch("https://old.example/10.1234/abc.pdf", Path(os.devnull), [])
        self.assertIn("abstract", route)
        self.assertEqual(self.mod.PAGE_LINKS, [])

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

    def test_a_loading_placeholder_is_flagged(self):
        self.temp_root()
        head, wait = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n", b"<p>Loading content, please wait...</p>"
        for name, words, flagged in (("shell", 100, True), ("article", 400, False)):
            url = self.serve(head, b"<html>", wait, b"<p>" + b"Real words. " * words + b"</p></html>")
            code, out = self.run_main(url, "--name", name)
            with self.subTest(name):
                self.assertEqual(code, 0, out)
                self.assertEqual("loading message" in out, flagged, out)

    def test_two_urls_never_share_a_cached_copy(self):
        src = self.temp_root() / "cache" / VID / "src"
        base = "https://example.org/"
        with mock.patch.object(self.mod, "fetch", side_effect=lambda url, pdf, log: (url, "direct", f"The page at {url[-1]}.")) as fetch:
            for extra in ((), ("--name", "same")):
                for url in [base + f"?p={n}" for n in (1, 2, 3)] * 2:  # the second round comes from the cache
                    code, out = self.run_main(url, "--find", "page at .", *extra)
                    with self.subTest(url, extra=extra):
                        self.assertEqual(code, 0, out)
                        self.assertIn(f"The page at {url[-1]}.", out)
            self.assertEqual(fetch.call_count, 6)
        self.assertEqual(len(list(src.glob("*.txt"))), 6)

    def test_find_skips_the_header_lines(self):
        self.temp_root()
        with mock.patch.object(self.mod, "fetch", return_value=("https://example.org/ruby", "direct", "One ruby here.")):
            for state in ("fetched", "cached"):
                code, out = self.run_main("https://example.org/ruby", "--find", "ruby")
                with self.subTest(state):
                    self.assertEqual(code, 0, out)
                    self.assertIn("1 match(es)", out)

    def test_files_saved_by_hand(self):
        url = "https://example.org/page"
        saved = self.temp_root() / "cache" / VID / "src" / "example-org-page.txt"
        saved.parent.mkdir(parents=True)
        with mock.patch.object(self.mod, "fetch", return_value=(url, "direct", "A new copy.")) as fetch:
            for text in ("Ore rose.\n\nMore text.", f"# source: {url}\nOre rose.\n\nMore text.", f"# source: {url}\nOre rose."):
                saved.write_text(text, encoding="utf-8")
                code, out = self.run_main(url, "--find", "ore rose")
                with self.subTest(text):
                    self.assertEqual(code, 0, out)
                    self.assertIn("1 match(es)", out)
            fetch.assert_not_called()
            saved.write_bytes(b"caf\xe9")  # not UTF-8: --refresh replaces it
            self.assertEqual(self.run_main(url, "--refresh")[0], 0)
            self.assertIn("A new copy.", saved.read_text(encoding="utf-8"))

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

    def test_other_compressions_are_unpacked_or_refused(self):
        import brotli
        import zstandard
        page = b"whole page " * 50
        frame = zstandard.ZstdCompressor().compress(page)
        for kind, body in (("br", brotli.compress(page)), ("zstd", frame), ("zstd", frame + frame)):
            url = self.serve(b"HTTP/1.1 200 OK\r\nContent-Encoding: %s\r\n\r\n" % kind.encode(), body)
            self.assertEqual(self.mod.http_get(url)[2], page * (2 if body == frame + frame else 1), kind)
        for kind, body in (("br", brotli.compress(page)[:-4]), ("zstd", frame[:-4]), ("zstd", b"not zstd"), ("deflate", page), ("gzip, br", page)):
            url = self.serve(b"HTTP/1.1 200 OK\r\nContent-Encoding: %s\r\n\r\n" % kind.encode(), body)
            with self.subTest(kind, body=body[:12]), self.assertRaises(OSError):
                self.mod.http_get(url)

        for kind in (b"utf-8", b"none", b"identity"):  # a wrong header on a page that isn't compressed
            self.assertEqual(self.mod.http_get(self.serve(b"HTTP/1.1 200 OK\r\nContent-Encoding: %s\r\n\r\n" % kind, page))[2], page)

    def test_character_sets(self):
        for label in ("ISO-8859-1", "iso8859-1", "iso_8859-1", "us-ascii", "windows-1252"):
            self.assertIn("10–20 percent, don’t", self.decode(f"<meta charset={label}><p>10–20 percent, don’t. {'Words. ' * 300}</p>".encode("cp1252")))
        page = "<html><meta charset=Shift_JIS><p>" + "温泉の湧出量。" * 200 + "</p></html>"
        self.assertIn("温泉の湧出量", self.decode(page.encode("shift_jis")))
        self.assertIn("温泉の湧出量", self.decode(page.encode("utf-8")))  # valid UTF-8 wins over a wrong label
        with self.assertRaisesRegex(OSError, "not readable"):
            self.decode(bytes(range(128, 256)) * 20)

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

    def test_nature_articles_are_looked_up_by_doi(self):
        for url in ("https://www.nature.com/articles/s41586-024-07566-y", "https://nature.com/articles/s41586-024-07566-y.pdf"):
            self.assertEqual(self.mod.europe_pmc(url), 'DOI:"10.1038/s41586-024-07566-y"')
        self.assertIsNone(self.mod.europe_pmc("https://www.nature.com/nature/volumes"))

    def test_word_file(self):
        raw = self.zipped("word/document.xml", "<w:p><w:t>Iron </w:t><w:t>ore</w:t></w:p><w:p><w:t>A &amp; B</w:t></w:p>")
        self.assertEqual(self.decode(raw, "application/octet-stream").split("\n"), ["Iron ore", "A & B"])
        with self.assertRaises(OSError):
            self.decode(self.zipped("xl/workbook.xml", "<x/>"), "application/octet-stream")


if __name__ == "__main__":
    unittest.main()
