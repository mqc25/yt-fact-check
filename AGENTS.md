# YouTube Review Workspace

Instructions for **any AI coding agent** (Claude Code, Codex, Gemini CLI, Cursor, Copilot, …) working in this folder.
Humans: start with [README.md](README.md).

This folder is for fact-checking YouTube videos. The user pastes one or more links. The supervisor (the agent
session the user talks to) gives each link to a fact-checker worker, which reviews the video for **accuracy,
balance, authenticity, novelty and AI-assist likelihood**. The supervisor then checks the work and logs the verdict.
The log is the memory of this project. Every new review reads it first, so judgment stays
consistent and gets better over time.

## Files

| Path | What it holds |
|---|---|
| `AGENTS.md` | **These instructions** (the single source). `CLAUDE.md` and `GEMINI.md` import it and add tool-specific notes. |
| **`data/`** | **Everything this project has learned, in one portable folder**: every `data/…` row in this table. |
| `data/log.csv` | One row per reviewed video. The source of truth for scores. Never delete rows; add a revision row instead. |
| `data/reviews/YYYY-MM-DD_<videoId>.md` | Full report for each video: claims checked, sources, reasoning. |
| `data/summaries/<videoId>.md` | Optional: what the video says, for a user who won't watch it. Written only when the user asks. Shown on the video's page. |
| `data/CALIBRATION.md` | What the project has learned: signals for each dimension, precedent examples for each score, verified reference values, topic benchmarks, rubric changes, and a lessons log. |
| `data/channels.md` | Track record for each channel, updated after every review. |
| `templates/review.md` | Skeleton for a new report. |
| `templates/summary.md` | Skeleton for the optional summary. |
| `templates/job.md` | Skeleton for a worker's hand-off: log row, proposed updates, hard calls, issues, supervisor review. |
| `data/jobs/<videoId>.md` | One hand-off per video. `status: submitted` → `applied` (or `returned`). Kept as the audit trail. |
| `data/issues.md` | Ledger of every issue workers report, with the supervisor's ruling and fix. |
| `.claude/agents/fact-checker.md` | Claude Code's sub-agent wrapper for the worker. It points back to this file. |
| `scripts/doctor.py` | Checks the setup (Python, `.venv` tools, data files; `--online` tests YouTube access) and lists what the agent must be able to do. |
| `scripts/gather.py` | **The worker's first command.** Runs `fetch.sh`, then `channel.py`, `frames.py` and `voice_check.py` at the same time in the background; `--wait` collects their results. State in `cache/<id>/gather.json`. |
| `scripts/slots.py` | Machine-wide queue used by those scripts, so parallel workers share the processor, memory and YouTube access. Limits scale with the machine; run it alone to see them and what is running. |
| `scripts/share.py` | Video claims and the merge lock, for when several copies of this repo (e.g. two computers) share one `data/` folder. State in `data/.locks/`. |
| `scripts/fetch.sh` | Metadata, description and transcript into `cache/<videoId>/` (`meta.md`, `transcript.txt`, `<id>.info.json`; the text is made by `scripts/summarize.py`, which doesn't write summaries). Metadata first, then manual English captions, then one auto track; each step retried once. |
| `scripts/channel.py` | Channel About text, subscriber count, recent uploads and upload cadence into `cache/<id>/channel.md`. |
| `scripts/frames.py` | Still frames (no captions, no player controls) into `cache/<id>/frames/<mm-ss>.jpg`; `--sheet` tiles the saved ones into `cache/<id>/sheets/`. |
| `scripts/voice_check.py` | Optional (`scripts/setup.sh --audio`, or `--audio-gpu` for an NVIDIA GPU, which it then uses by itself): a few audio clips into `cache/<id>/audio/`, scored by an open AI-voice detector into `cache/<id>/voice_check.md`. |
| `scripts/fetch_source.py` | One source page as text into `cache/<id>/src/`, with fair fallbacks when a site blocks scripts; prints the URL to cite. `--find` shows matches in context; `--links` lists the page's outbound links (a citations page's footnote URLs). |
| `scripts/check_review.py` | Mechanical checks on one review: structure, links, tallies, score arithmetic, verdict rules, and the summary if there is one. |
| `scripts/apply_job.py` | Supervisor only: re-checks a job, appends its log row (first adding any column that a newer rubric needs, blank for old rows), marks it applied, rebuilds the site. |
| `scripts/selftest.py` | Offline tests of the scoring rules, review check, merge, locks, site build and source reader, in a temporary copy that never touches `data/`. `.github/workflows/ci.yml` runs them on GitHub for every pull request and push to `main`. Run them after changing a script; when the rubric changes, update its expected scores too. |
| `requirements.txt` + `scripts/setup.sh` | Pinned Python dependencies (yt-dlp, deno, Markdown, a bundled ffmpeg) and the script that installs them into `.venv/`. `requirements-audio.txt` (CPU PyTorch, transformers) is the optional extra for `voice_check.py`, installed with `scripts/setup.sh --audio`; `requirements-audio-gpu.txt` is the same for an NVIDIA GPU (`--audio-gpu`; setup in README.md). Keep the versions in the two files in step. The model weights go to `.models/` (git-ignored). |
| `docker/` | Runs the scripts in a container on a Windows PC (setup in README.md). There, run the `.venv/bin/...` commands from Git Bash: they are wrappers that run inside the container. For your own Python helpers outside it, run them with `python -X utf8`, or non-ASCII text fails (`PYTHONUTF8=1` works too, but not together with `-I`, which ignores it). |
| `cache/` | Raw downloads. Can be deleted and fetched again. |
| `scripts/build_site.py` + `scripts/site_assets/` | Generates the website into `site/`. With `--watch` it keeps running and rebuilds whenever the data changes, also when another computer changed it. |
| `scripts/site_service.sh` | `install` / `remove` / `status`: runs that watcher in the background (Linux with systemd), for a web server that serves `site/`. The user's choice: don't install it unasked. |
| `scripts/auto_sync.sh` | `install` / `remove` / `status` / `now`: pulls new commits from GitHub every 5 minutes (Linux with systemd), never during a review or over uncommitted edits. Installed with `--push`, it also pushes commits, so **a commit on `main` is then published within minutes**: check it for private data first. Also the user's choice. |
| `scripts/serve.py` | Optional local web server for `site/` (`--lan` for other devices). It's for the user to run: it blocks until stopped, so an agent should only start it in the background when asked. |
| `site/` | **Generated**. Never edit by hand. Open `site/index.html` directly, or serve it with `scripts/serve.py` or any static web server. |

## Setup

The folder is a git repo that holds **only the tooling** (rules, agent wrappers, templates, scripts). The review data
all lives in **`data/`**, which is local and git-ignored. Never commit it.
`data/` is self-contained: copying that one folder into another clone carries the whole review history, so paths stored
inside it (the `report` column, links between its files) are relative to `data/`. Nothing else needs copying: `cache/`,
`site/`, `.models/` and `.venv/` can all be recreated. On a fresh clone, `scripts/setup.sh` creates the files in `data/`
from the empty starters in `templates/data/`, and never overwrites existing ones. When a rule, signal or rubric change should ship with the tooling, edit `templates/data/CALIBRATION.md` too, with no video ids.
Python dependencies are pinned in `requirements.txt` and live in `.venv/` (git-ignored, like `cache/` and `site/`).
Create or update the venv with `scripts/setup.sh`. It needs no sudo, no system pip and no python3-venv package.
Run every script with `.venv/bin/python -I`. If anything fails, run `.venv/bin/python -I scripts/doctor.py --online` first.

## Agent capabilities

What the agent needs, and what to do when it lacks one. Never pretend a step was done.

| Capability | Needed for | Without it |
|---|---|---|
| Shell commands with network access | every script, link checks | **Can't run.** Tell the user to enable it (see README.md). |
| Read and write files here | reports, jobs, log | **Can't run.** |
| Web search + opening web pages | checking claims against sources | **Can't run reliably.** Don't score from memory. Tell the user. `curl` from the shell can still open a known URL. |
| Viewing images | inspecting `scripts/frames.py` output | Visuals count as **not inspected**: `ai_visuals` stays 10–30, no visual authenticity deductions, and the report says so. |
| Sub-agents | one worker per video, in parallel | **Single-agent mode** (below). |
| Browser automation | fallback when yt-dlp breaks | Report the yt-dlp failure as an issue. Review from metadata + outside sources at `low` confidence, or stop and ask the user. |

## Roles

The workspace runs as a **supervisor** plus **one fact-checker worker per link**.

- **Supervisor**: the agent session the user talks to. It dispatches links to workers, checks their
  work, rules on the issues they report, and is the only one that edits shared files.
- **Worker**: a sub-agent given one link. It follows the **Worker procedure** below and hands back a job file.

| Files | Written by |
|---|---|
| `cache/<id>/`, `data/reviews/<date>_<id>.md`, `data/jobs/<id>.md`, `data/summaries/<id>.md` (if asked for, or already there) | worker (its own video only) |
| `data/log.csv`, `data/channels.md`, `data/CALIBRATION.md`, `data/issues.md`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `templates/`, `scripts/`, `.claude/`, `site/` | supervisor only |

Workers can run in parallel because they never touch shared files. The supervisor merges one job at a time.

**Several supervisors.** `data/` may be a link to a folder that another copy of this repo (another computer) uses too, so
always act as if one is. `scripts/share.py` keeps them apart: a **claim** per video, and one **merge lock** for the shared
files in `data/`. Exit code 4 means the other copy holds it: tell the user which one, and don't work around it. Use
`--take-over` only when the script offers it **and** the user confirms that the other copy isn't working. Run only one
supervisor session per repo copy, because claims and the lock belong to the copy.

**Single-agent mode.** If the agent can't start sub-agents, the one session does both roles, one video at a time:
run the Worker procedure (steps 1–8) for the video, then switch to supervisor and run the Supervisor workflow
from step 2. In step 2, re-open the cited pages instead of trusting what you wrote. Say "single-agent mode" in
the job's `## Supervisor review`, since the check isn't independent.

## Supervisor workflow (when the user posts one or more links)

1. **Dispatch.** For each link, check `data/log.csv` (already reviewed? Ask whether to re-score it as a new
   revision) and `data/jobs/` (already in progress?). Claim the videos with
   `.venv/bin/python -I scripts/share.py claim <id> …` and skip any that another copy holds. Then start one worker per
   link, in parallel if the agent can, with this prompt:
   > You are a fact-checker worker. Read `AGENTS.md` and follow the **Worker procedure** exactly, for this one video: `<url>`
   - If the user asks for a summary ("summarize", "too long to watch"), add this line to the prompt:
     > The user also wants a summary: do the Summary step too.

     For a video that is already in the log, only the summary is needed: see **Adding a summary later** below.
   - Use the agent's own way to start sub-agents (Claude Code: see `CLAUDE.md`). With none, use single-agent mode.
   - Tell the user which jobs started. Handle each hand-back as it arrives; don't wait for all of them.
   - If a review is dropped, give the claim back: `.venv/bin/python -I scripts/share.py release <id>`.
2. **Check each hand-back.**
   1. *Mechanical:* `.venv/bin/python -I scripts/check_review.py <id> --links`. Fix trivial errors yourself
      (a tally, a missing Sources entry, a typo). Send anything that needs more research back to the worker
      (if the agent can message a running worker; otherwise start a new worker with the job file and the
      list of fixes) and set the job's `status: returned`.
   2. *Judgment*, in this order:
      - every **hard call** listed in the job: re-test it against the rubric anchors and the §2 precedents;
      - every **❌** and every **core 🟡**: open the cited source and confirm it says what the report says;
      - **2 more claims at random**, at least one of them ✅;
      - **consistency**: is the same kind of evidence scored the same way as in earlier `data/log.csv` rows?
      - **the bias check**: ask its questions yourself about the main points. Is a bias missing, or claimed without a named case or fact?
      - **AI-assist and authenticity**: do the listed signals justify the band and the deductions?
      - **the summary**, if there is one: check it against the transcript at the times given: "In short", every main point, and the detailed
        version. Is it what the speaker said, credited to the right person, with their own caveats? Is an important part missing or vague?
   3. Write the outcome in the job's `## Supervisor review`: what was re-verified, what changed, and why.
      If a score changes, edit the report **and** the job's log row, re-run the check, and add a
      "supervisor adjustment" line to the report's Revision log.
3. **Take the merge lock** before editing any shared file in `data/`: `.venv/bin/python -I scripts/share.py lock`. Then
   **re-read the files you are about to edit**: what you read earlier may be out of date. Do slow work (reproducing
   issues, opening sources) before taking it, because another copy can't merge meanwhile.
4. **Rule on every reported issue.** Reproduce it if you can, then add it to `data/issues.md` with a ruling.
   Fix valid issues at the right level:
   - one report wrong: fix the report;
   - a script bug: fix the script and re-run the check;
   - a rule gap or conflict: edit `AGENTS.md` or a template, and add a `data/CALIBRATION.md` §5 or §7 entry.

   Look for repeats in `data/issues.md` first. An issue that keeps coming back needs a rule or script fix, not another one-off.
5. **Merge**, one job at a time: `.venv/bin/python -I scripts/apply_job.py <id>`. This re-checks the job, appends the
   log row, marks the job `applied` and rebuilds the site. Then apply the job's proposed `data/channels.md` and
   `data/CALIBRATION.md` changes by hand, against what is already there (workers running in parallel may propose
   the same item). If you edit after applying, rebuild: `.venv/bin/python -I scripts/build_site.py`.
   Then release the lock, also if something went wrong: `.venv/bin/python -I scripts/share.py unlock`.
6. **Reply** for each video: the scores table, the verdict, the 3 most important findings, the confidence,
   the page link that `apply_job.py` printed, what the supervisor changed, and the issues with their rulings.
   If there is a summary, put its "In short" and main points first: that is what the user asked to read.

**Adding a summary later.** For a video that is already in the log: claim it, run `scripts/gather.py` if its transcript is no longer in
`cache/`, and write the summary as in the Worker procedure's Summary step, using the existing report for the **Review:** notes (a worker
or the supervisor can do it). Then run `check_review.py <id>`, check the summary as in step 2.2, rebuild the site and release the claim.
The scores, the log and the job stay as they are. A user who wants only a summary of a new video gets it in the chat and in
`data/summaries/<id>.md`; say that nothing in it was fact-checked, and release the claim. It has no page on the site until the video is reviewed.

If the user disagrees with a verdict, or later evidence shows it was wrong: add a revision row
to `data/log.csv` with the same `video_id`, `revision` + 1, and a note. It uses the current rubric, so a review from before v5 needs a bias check, a balance score, and
a framing score without the one-sided evidence that v4 counted there.
If `data/log.csv` has no `balance` column yet, first run `.venv/bin/python -I scripts/apply_job.py --upgrade-log`. Record the lesson in `data/CALIBRATION.md`.
Hold the merge lock (step 3) for these edits too.

## Worker procedure (what each fact-checker does for its one link)

You write **only** `cache/<id>/`, `data/reviews/<today>_<id>.md`, `data/jobs/<id>.md` and, if asked for or already there, `data/summaries/<id>.md`. **Never edit** shared files
(see Roles), even if a script or rule blocks you: record it as an issue instead. Other workers may be running
at the same time, and the supervisor serialises all shared-file changes. Leave leftover files in `cache/` alone: it is
disposable, and a delete command can be blocked by a safety check.

1. **Read the history first**: `data/CALIBRATION.md` (everything except §3 in full, in parts if it doesn't fit in one read; **search** §3,
   by far the longest section), the channel's entry in `data/channels.md`, `data/log.csv`
   (look for similar topics or the same channel), `templates/review.md` and `templates/job.md`. In particular:
   - Use §1 *Signals* as a checklist while reading the transcript.
   - Compare draft scores against the §2 *Precedents* rows.
   - Check §4 *Topic benchmarks* for existing coverage and known myths.
   - Search §3 *Reference values* once you have the claims, before looking up any number on the web. Ignore case and try several words for each
     claim (subject, place, unit, a synonym): one search without a match doesn't mean the value isn't there. Read the rows just above and below
     a match too, because some rows depend on them ("same paper", "don't mix with the row above").
   - Read the *Voice check* part at the end of §3 (if there is one yet) in full before scoring `ai_voice`: a search for a claim won't find it.
2. **Gather evidence**, best source first:
   - **Start with `.venv/bin/python -I scripts/gather.py <url>`.** It returns within seconds with the metadata, description
     and transcript, and runs the slow scripts (channel, frames, voice check) in the background, all at once. **Don't wait
     for them**: go on to the claims (step 3) and the source checks (step 4). Before scoring (step 5), collect the results with
     `.venv/bin/python -I scripts/gather.py <id> --wait`. Exit code 3 means some are still running or queued: carry on and call it
     again later. The scripts take turns through a machine-wide queue (`scripts/slots.py`), so a wait there is normal when
     several workers are running; never bypass it or raise its limits. Exit code 4 means another copy of
     this repo is reviewing the video: stop and hand that back. A step marked `failed` can be re-run with its own
     script below.
   - `scripts/fetch.sh <url>` (run by `gather.py`): writes `cache/<id>/meta.md`, `transcript.txt` and `<id>.info.json`.
   - `.venv/bin/python -I scripts/channel.py <id>` (run by `gather.py`): the channel's About text and recent uploads, with the
     runtime uploaded in the last 14 days (an AI-assist signal). Writer, narrator and studio credits are
     usually in the video description (`meta.md`).
   - `.venv/bin/python -I scripts/frames.py <id>` (run by `gather.py`): 7 evenly spaced frames (by hand: `--n 10`, or `--at 1:05,6:10` for
     specific moments, e.g. to zoom in on a possible watermark). With many frames, `--sheet` tiles the saved ones 9 to an image in
     `cache/<id>/sheets/`, without downloading again (add `--at` to save new frames first). **View the images** if you can; otherwise
     treat visuals as not inspected (see Agent capabilities).
     Evenly spaced frames miss short graphics: before writing that the video leaves something out or gets it wrong, view the frame at that
     moment (`--at`), because the graphic can say more than the narration.
   - `.venv/bin/python -I scripts/voice_check.py <id>` (run by `gather.py`; ignore it if the video has no narration): scores 3 clips of 30 s with an open
     AI-voice detector (`P(AI voice)`, verdict `ai` / `uncertain` / `human`). Above 0.5 it re-scores the clips with the lows removed
     (pass 2), because heavily cleaned-up human narration can score as AI on pass 1. If it says it needs the audio extras, the
     voice counts as **not inspected**. Quote both pass scores and the verdict in the AI-assist row. It is one signal, not
     proof: weigh it with the voice's own traits and the data/CALIBRATION.md §3 voice-check row for known channels. It scores
     only the original-language track (`Audio track` line in `voice_check.md`): YouTube's auto-dubs are synthetic and never count.
     When the verdict is `ai` and no narrator is credited, score 2–3 of the channel's other uploads as controls, at least one of them
     several years old (or the oldest there is): `voice_check.py <id> <id> …` with their video ids (about 25 s each; the clips go to those videos' `cache/`
     folders, which is fine). Don't download them yourself and use `--file`, which scores the whole file and takes minutes.
   - To compare against the channel's other uploads (a script template, a recurring voice), save their captions to
     `cache/<id>/related/` (e.g. `yt-dlp --skip-download --write-auto-subs --sub-langs en-orig -P cache/<id>/related <url>`).
   - If `fetch.sh` fails (YouTube changes break yt-dlp; the supervisor bumps the pin in `requirements.txt`
     and re-runs `scripts/setup.sh`), report it as an issue and use a browser if the agent has one
     (**Browser fallback** below). **Save the transcript at once** to `cache/<id>/transcript.txt` (plus
     `meta.md` with title, channel, date, length, description), before extracting claims. A context reset
     must never force a second fetch.
   - If the description links a source list (often a Google Doc), save it with
     `scripts/fetch_source.py <id> <doc url> --name source_list --links` (a Google Doc is read through its text
     export; for a footnoted script or citations page, `--links` lists each footnote's URL). Quotes in it help
     find a passage, but they are the channel's own: confirm against the source itself where it can be opened, and
     say so when it can't.
   - Plain web fetch of the watch page returns only the page frame. oEmbed
     (`youtube.com/oembed?url=…&format=json`) does give the title and channel.
   - Use web search for checking the claims themselves.
   - Write down which sources were actually used. **Less evidence means a lower confidence**,
     and the report must say so.
3. **Pull out the claims.** Pick the 5–15 claims that carry the video. Mark each one as core or minor.
   **15 is a hard cap**: fold related minor claims (e.g. several anatomy facts) into one row.
4. **Check the claims** against primary or authoritative sources: papers, official data,
   reputable reference works. Give each one a verdict: ✅ correct · 🟡 imprecise / oversimplified ·
   ❌ wrong · ❓ unverifiable.
   **Every Source/note cell must contain at least one markdown hyperlink** to the exact page used
   (paper, PMC or PubMed entry, BioNumbers record, official stats page, encyclopedia article), written as
   `[Short label](url)`. Not acceptable: "textbook", "well known", or a source named without a URL.
   If no source was found, say so: "**No source found**" or "**Own estimate/calculation, no direct
   citation found**", and show the calculation. Never cite from memory without a link.
   **Confirm every cited figure on the cited page itself** (open it and find the number or quote).
   Search-result summaries often attach a figure to the wrong URL. A link that only "looks right" from
   a search snippet is not a source.
   Encode parentheses in URLs (`(` → `%28`, `)` → `%29`).
   The report's `## Sources` section lists every link used, with no duplicates.
   **Speed:** search `data/CALIBRATION.md` §3 first (step 1) and reuse its links instead of re-searching. Run the
   remaining searches in parallel if the agent can, not one at a time. Prefer one authoritative
   page that covers many claims (an encyclopedia entry or review paper) over a search per claim.
   Check all links once, at the end, with a single `curl` loop. A 403 from publishers that block bots
   (Wiley/doi.org, APS, some university sites) is fine if the page opens in a browser.
   **Read sources with** `.venv/bin/python -I scripts/fetch_source.py <id> <url> [--find REGEX]`. It saves the text
   to `cache/<id>/src/` (reused on re-runs), and when a site blocks scripts it falls back to a fair copy of the same
   document: a Google Doc's text export, govinfo.gov for the Federal Register, Europe PMC / PMC for papers (full
   text, else the abstract, which it flags), then the Wayback Machine. **Cite the URL it prints** (the copy actually
   read). `--find` prints the first 5 matches in context (`--max 20` for more), the quickest way to confirm a figure is on the cited page.
   It flags scanned PDFs (render pages with the `pdftoppm` command it prints, then view them) and short landing
   pages that link to the real PDF. It never tries to defeat a bot wall; if every route fails, use the Browser
   fallback or another source. Other known copies are in `data/CALIBRATION.md` §7 (e.g. IEA reports as
   `iea.blob.core.windows.net` PDFs, DOJ releases through Reuters/AP). Use Python `re` or `--find` for context
   searches: some `grep` builds (ugrep) reject bounded repeats like `.{0,150}`.
5. **Score** using the rubric below: tag the claims, run the **Bias check** (under Balance) on the main points, then score (calculate `accuracy` and the verdict with the
   formulas). Write `data/reviews/<date>_<id>.md` from the template, with the arithmetic and the bias check's results.
6. **Summary: only if the dispatch prompt asks for one.** If `data/summaries/<id>.md` already exists, though, always bring its **Review:** notes
   in line with your findings: the site will show it, and a missing note reads as agreement. To make one,
   use `templates/summary.md` and write for someone who won't watch the video:
   - Say what the video says, not what you think of it. Work from the whole transcript, not from the claims table: the claims are the
     checkable parts, which are often not the main ones.
   - Credit views to the person who holds them ("the guest argues…"), and keep their hedges ("probably", "my guess"). Auto-captions have
     no speaker names and misspell people and products: use the show's own transcript if there is one, and say when a name or speaker is unclear.
   - Put your findings only in the **Review:** notes, so the reader can always tell the video's words from the fact-check.
   - It has two levels. The **short version** ("In short", "Main points", "Worth watching yourself") is at most about 600 words. The
     **detailed version** ("Section by section") replaces watching: about 45 words per minute of video. The site shows it closed, to open.
   - In the detailed version, start a new part whenever the topic changes (about every 3–5 minutes) and cover the video to its end. For
     each point give the claim **and** the reasoning, examples, numbers and names behind it, what the other speaker pushed back on, and what was left
     open. "They discuss X" is too vague: say what was said about X. Explain a technical term the first time it is needed.
   - Give a time for every main point and part, as `[12:34]` or `[1:02:34]`, copied from the transcript. The site turns them into links.
     In a long part, add times inside the text too.
   - Paraphrase. Quote only short phrases where the wording matters.
7. **Write the job hand-off** `data/jobs/<id>.md` from `templates/job.md`:
   - the `data/log.csv` row as one CSV line that matches the `templates/data/log.csv` header exactly (27 fields, revision 0,
     `report` written relative to `data/`: `reviews/<date>_<id>.md`,
     rubric v5; quote fields containing commas);
   - the 3 most important findings;
   - `summary: yes` in its front matter if the prompt asked for a summary, else `summary: no`;
   - the proposed `data/channels.md` row or change;
   - proposed `data/CALIBRATION.md` additions, **only what is new** (a signal not already listed, a score level or
     hard call not yet in §2, a number not yet in §3, a topic block for §4, §6 rule disagreements, §7 lessons);
   - the scores you hesitated over (hard calls);
   - **every issue you ran into**, with evidence and a suggested fix: tool failures, dead or paywalled sources,
     sources that contradict each other, unclear or conflicting rules, script bugs, anything that slowed you
     down. "None" is a valid answer only if nothing went wrong.
8. **Self-check:** `.venv/bin/python -I scripts/check_review.py <id> --links`. Fix every ERROR, and explain any WARN in the job.
9. **Hand back** with this short message (in single-agent mode, go on to the supervisor check instead):
   ```
   JOB <id>: <verdict> · accuracy <x> (core/prec/framing/sourcing) · balance <b> · auth <a> · novelty <n> · AI <ai>% · confidence <c>
   Report: data/reviews/<date>_<id>.md · Job: data/jobs/<id>.md · Summary: <data/summaries/<id>.md, or not asked for>
   Self-check: <PASS | n errors fixed, n warnings explained>
   Hard calls: <dimension: a vs b, one line each, or none>
   Issues: <count>, one line each with type
   Top findings: 1. … 2. … 3. …
   ```

### Browser fallback (only when the scripts fail)

Work in **your own new tab** (other workers may share the browser) and close it when done. This worked on 2026-12-17:
- Open the watch page. Read `window.ytInitialPlayerResponse.videoDetails` (title, length, views, keywords,
  `shortDescription`) and `.microformat` (dates, category).
- Transcript: click "Show transcript" (if the panel doesn't open, e.g. during a pre-roll ad, run
  `scrollIntoView()` + `click()` on the button from JS), then read the page text: it gives clean timestamp +
  text lines. The `transcript-segment-view-model` / `ytd-transcript-segment-renderer` elements hold the
  segments; their children's class names change, so don't rely on them. Fetching the caption track's
  `baseUrl` directly returns an empty body. If JS return values get cut off, put the text in a `<pre>` in
  the page and read the page text instead.
- Channel: the About page (`/@handle/about`).
- Frames: mute the video and wait until `.ad-showing` is gone (pre-roll ads block seeking), inject CSS hiding
  `.ytp-caption-window-container` and the player controls, then set `video.currentTime` and screenshot, 5–7 times.

## Rubric (v5)

Every score gets a one-line reason. Scores are whole numbers 1–5 (5 = best) unless noted.
The anchors below are tests, not vibes: pick the **highest level whose test the video fully passes**.

### Accuracy: four sub-scores, then a calculated overall

Tag each row of the claims table first (✅ / 🟡 / ❌ / ❓, core or minor). The sub-scores come from those tags.

**`acc_core`: are the claims that carry the thesis true?**
| Score | Test |
|---|---|
| 5 | Every core claim is ✅ |
| 4 | No core ❌. Some core 🟡, but the thesis still stands exactly as stated |
| 3 | One core ❌, **or** core 🟡s that weaken the thesis (as worded, it's only partly true) |
| 2 | Two or more core ❌, **or** the thesis rests on a ❌ claim |
| 1 | The thesis itself is false |

A core ❓ counts like a core 🟡: the thesis may still stand, but not with a 5.

**`acc_precision`: are the numbers, dates, names and quantities right?**

- A **minor slip** is off by less than 2×, a date off by under about 10%, or loose wording of a number.
- A **major error** is off by 2× or more, the wrong order of magnitude, the wrong unit or sign, or the wrong person or event.
- A name misspoken once, in a passage that otherwise names the subject correctly, is a minor slip. A wrong quantity counts as spoken, even if the graphic is right.

| Score | Test |
|---|---|
| 5 | No precision issues |
| 4 | Minor slips only, **or** a single major error on a minor claim |
| 3 | 2–3 major errors on minor claims, **or** 1 major error on a core claim |
| 2 | 4+ major errors, **or** 2+ major errors on core claims |
| 1 | Numbers look invented or are systematically wrong |

Interviewees' numbers count the same as the host's: the channel chose to include them. So do claims about how something works in viewer comments
that the host reads out without correcting. A commenter's own story is ❓ unless documents are shown.
Figures in a film or TV clip that the video uses as evidence count too.

**`acc_framing`: is certainty matched to the evidence? (hype, overstatement, dropped hedges; what the video leaves out is Balance)**
| Score | Test |
|---|---|
| 5 | Certainty matches the evidence; hedges where needed; no hype |
| 4 | A hype hook or title that the body later corrects, **or** an overstatement on a side point, **or** a strong claim hedged as "some scientists think". A casual viewer still leaves with the right idea |
| 3 | An overstatement or dropped hedge **on one or more main points**, but on no more than half of them, that would leave a casual viewer with a wrong idea |
| 2 | Systematic exaggeration: overstatement on more than half of the main points |
| 1 | Framing built to mislead, e.g. conspiratorial, quotes out of context on a main point, or certain about what its own sources call open |

**`acc_sourcing`: could a viewer check the claims?**
| Score | Test |
|---|---|
| 5 | A checkable source list (description, on screen or pinned) for the main claims, **and** experts named with their affiliation |
| 4 | Named experts, institutions or credited data, but no checkable source list |
| 3 | Vague attribution for main claims ("scientists say", "studies show") |
| 2 | Main claims presented as fact with no attribution |
| 1 | Fake, misattributed or misrepresented sources |

A main claim also counts as credited when the video derives it step by step from checkable inputs (definitions, standard constants or
sourced values), or shows the creator's own measurements with their method and data. Openly assumed values are fine only if the claim
is about that example, not about the real world. A sum built on unsourced figures, or a figure that is only stated, doesn't count.
Give a 4 on this basis only when the derived, measured and otherwise credited claims together cover most of the main claims; if they
don't, leave the derived and measured ones out and score the rest by the table. Errors in a derivation count under core or precision,
not here. A 5 still needs everything in its own test.

Text taken nearly word for word from a source the video never names rules out a 5, and those passages count as existing coverage under novelty.
Give the timestamps and the link in the report. It is not an authenticity deduction.

**`accuracy` (overall)** = 0.40·core + 0.20·precision + 0.25·framing + 0.15·sourcing, **not rounded** (since v4): keep
the exact value, written with two decimals (3.75, 3.80, 4.00).
Cap: if `acc_core` ≤ 2, then `accuracy` = `acc_core`. Good sourcing can't rescue a false thesis.
`NA` for all five scores when there are no checkable factual claims (opinion, entertainment).

### Balance: does the video show the evidence that matters, or only what fits its point? (v5)

Accuracy asks whether what the video says is right. Balance asks what it leaves out. It is shown beside accuracy, is not part of that calculation, and limits the verdict.

**Bias check (every review).** Ask these questions about every row of the claims table. The core rows are the **main points**; a minor row is a side point. If the
video's lesson, cause or prediction isn't a row yet, make it one (within the 15).

| Bias | Ask |
|---|---|
| Survivorship | Lessons from winners only: did failing cases do the same thing? |
| Cherry-picking | Would another start year, place, measure or example change the conclusion? |
| One-sided evidence (what confirmation bias looks like from outside) | What is the strongest evidence against the point, and does the video mention it? |
| Correlation as cause | Could something else cause both, could the cause run the other way, or did several things change at once? |
| Unrepresentative sample | Who was studied or asked, who was left out, and is the result stretched to everyone? |
| Anecdote or vivid case | Is one memorable story standing in for how common something is? |
| Missing base rate | Out of how many, and compared with what is normal? |
| Regression to the mean | Was the starting point an unusual high or low that would have moved back anyway? |
| Hindsight or outcome bias | Is a past result called obvious, or a decision judged by its result instead of what was known then? |
| Single study | Do reviews or later studies agree, or is one striking result carrying the point? |
| Interested source | Does a person or body cited as evidence gain from the claim, and does the video say so? (The host's own stake in a sponsor belongs under authenticity.) |
| False balance | Is a fringe view presented as equal to a well-supported one? |

- Look for the counterexample in the video's own evidence first, then in the sources already opened for the claims.
- Count a bias only if **both** hold: you can name the missing case, fact or comparison, with a link or a timestamp, **and** knowing it would change what a casual viewer
  concludes about that point. Every video leaves something out. "Could be biased" is not a finding, and "none found" is a valid result.
- Count it on the row that draws the conclusion, not on the rows that are only its evidence: five true facts about winners and one lesson drawn from them is one biased row.
- Describe what the video does, not the creator's motives.

| Score | Test |
|---|---|
| 5 | No bias found |
| 4 | Bias on side points only, **or** the video itself gives the missing side of a main point, but too briefly |
| 3 | Bias on one or more main points, but on no more than half of them, **and** the thesis still has support without the biased evidence |
| 2 | Bias on more than half of the main points, **or** the thesis has no support left once the biased evidence is set aside; level 1 doesn't apply |
| 1 | Bias as in level 2, **and** the video hides that a source it uses says the opposite |

**Which score does a fault belong to?**

- *What the words say* is `acc_core` and `acc_precision`. Tag a claim row by its wording alone: ✅ if it is true as stated, even when something important is left out.
  A bias leaves a claim unproven, not false, so it never turns a ✅ into a 🟡 or a ❌ by itself.
- *How sure it sounds* is `acc_framing`: hype, a dropped "may" or "in mice", a guess told as fact.
- *What it leaves out or how it picked its evidence* is Balance: the missing case, fact, comparison or other side. If a Bias check question fits, the fault goes here, even
  when the claim also sounds too sure ("X causes Y" from a correlation, a trend from one study).
- Score one fault once, even if several bias names fit it. A claim that is both wrong as worded and one-sided has two faults, and each counts in its own place:
  "scores did not drop" when they did is a core ❌, and leaving out the country that contradicts the lesson is Balance.
- Clips cut or quoted out of context are never Balance: they are an authenticity deduction, and on a main point also framing 1.

`NA` when accuracy is NA.

### Authenticity: is the video what it says it is? (start at 5, subtract, minimum 1)
- −1: the title or thumbnail promises something the video doesn't deliver, or misrepresents it
- −1: sponsorship or affiliate links not disclosed. An affiliate link to the creator's own product (e.g. their book on Amazon) counts
  too; a plain link to it doesn't. A disclosed sponsorship counts as disclosed even if the host's own stake
  in the sponsor (e.g. a creator-owned platform) isn't mentioned: note the stake in the report, don't deduct.
- −1: footage from identifiable **other creators** (news outlets and broadcasters, other YouTubers, documentaries,
  films, agencies' news clips) not credited, or any third-party footage presented as the channel's own.
  *Generic licensed stock footage (agency B-roll) needs no credit* (v3). If you can't tell whether a clip is stock or
  someone's news or footage, look for a watermark or logo, or reverse-search a frame. With no evidence it's another creator's, don't deduct.
  A clip showing its broadcaster's own logo or lower third, or a channel-added label naming the outlet, counts as credited.
- −2: AI-generated or synthetic faces or footage shown as real without disclosure, or a synthetic voice presented as someone else's real
  words (a fake interview or quote).
  *An undisclosed synthetic narrator costs nothing here*, even one that speaks as a person ("personally saved me hours"): score it under
  AI-assist and mention it in the report.
  *Unlabelled AI-made illustrations cost nothing here either*, as long as the video doesn't present them as a real person, event or piece of
  evidence (e.g. a generic family beside a statistic): count them under `ai_visuals` and note them in the report
- −2: misleading edits (out-of-context clips, spliced quotes)
- = 1 regardless: impersonation, fabricated footage, or a staged event presented as real

Sourcing is **not** scored here. It's `acc_sourcing`.

### Novelty: what does it add beyond existing coverage?
| Score | Test |
|---|---|
| 5 | Original research, data or investigative reporting that others would cite |
| 4 | Known topic **plus** at least one substantial original contribution: own expert interviews, an experiment or demo, field footage, or a genuinely new argument or synthesis |
| 3 | A clear, correct explanation of known material with no original contribution |
| 2 | A thin rehash of widely available content |
| 1 | A reupload, scraped or a near-copy |

### AI-assist likelihood: 0–100%, the estimated chance that AI did a lot of the work
Score `ai_script`, `ai_voice` and `ai_visuals` separately against these bands. List the signals from
`data/CALIBRATION.md` §1 → "AI-assist: signals" that you saw.
| Band | Test |
|---|---|
| 0–10 | Strong human signals, no AI signals |
| 10–30 | Mostly human; AI tools plausible for polish (editing, captions, upscaling, B-roll) |
| 30–60 | Mixed: some AI-typical traits alongside human ones |
| 60–85 | Several clear AI signals |
| 85–100 | Fully synthetic signals (TTS voice, AI visuals, template script), or disclosed AI |

`ai_overall` is judged, **not** averaged. Weight each component by how much of the video it covers.
A component you couldn't inspect (for example, visuals not viewed) stays in the 10–30 band unless the channel's
track record suggests otherwise, and the report says it wasn't inspected. *Track record* means this channel's earlier
reviews (`data/channels.md`) or its own disclosure of how that component is made. A new channel's upload rate and facelessness
count toward `ai_script` and `ai_overall`, not toward the component nobody inspected.
`ai_voice` from `scripts/voice_check.py`: verdict `ai` puts the voice in the 85–100 band unless a human signal
contradicts it (a credited or on-camera narrator, a known human voice); `human` is a human signal (0–30, with other
evidence); `uncertain` decides nothing, even when pass 1 is near 1.00: a high pass 1 with a failed pass 2 is typical of
cleaned-up human narration, but a real AI voice under loud music can look the same. `ai` can still be wrong on a human voice
after extreme noise removal, so look for a narrator credit first. A narrator heard by the user or reviewer outranks the detector.
AI help isn't automatically bad: this measures likelihood, not quality.

### Verdict: worked out from the scores, checking each rule in order
1. `Not assessable`: accuracy is NA
2. `False`: `acc_core` = 1
3. `Misleading`: `acc_core` ≤ 2, **or** `acc_framing` ≤ 2, **or** balance ≤ 2, **or** authenticity ≤ 2
4. `Mixed`: `acc_core` = 3, **or** `accuracy` < 3.25
5. `Mostly reliable`: `accuracy` < 3.75, **or** `acc_framing` = 3, **or** balance = 3, **or** `acc_precision` ≤ 2
6. `Reliable`: everything else (which means core ≥ 4, accuracy ≥ 3.75, framing ≥ 4, balance ≥ 4, precision ≥ 3, authenticity ≥ 3)

The 3.25 and 3.75 cutoffs are where v3's rounding to 0.5 flipped, so v4 gives the same verdicts as v3.
v5 gives balance the limits that framing has, because one-sided evidence used to count there. Reviews before v5 have no balance score: their rows leave it
blank, and their framing scores include it, so compare framing across versions with care.

If judgment disagrees with the rule, keep the rule's verdict, explain the disagreement in the report,
and add it to `data/CALIBRATION.md` §6. Repeated disagreements are how the rubric gets fixed.

### Confidence
- `high`: full transcript, and every core claim checked against a linked source
- `medium`: partial transcript, or some core claims unchecked
- `low`: no transcript (metadata and outside sources only)

Always say what couldn't be inspected (for example, visuals not viewed), even when confidence is high.

## Rules

- Workers never edit shared files; the supervisor never skips the check step, even for a job that passed its self-check.
- Never score claims you haven't seen. If the transcript wasn't available, say what the review was based on.
- Prefer primary sources. If a claim can only be checked against other YouTubers, it counts as ❓.
- Keep scoring consistent with past rows. If a new score breaks an earlier precedent on purpose,
  say why in `data/CALIBRATION.md`.
- Bump the rubric version (v5 → v6, and `RUBRIC` in `scripts/check_review.py`) when the rubric changes, and record it in `data/CALIBRATION.md`. The `rubric` column in `data/log.csv` tracks which version each row used.
- Never claim a step you couldn't do (no frames viewed, no search tool): say so in the report and lower confidence where the rubric says to.
