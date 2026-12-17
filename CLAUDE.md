# YouTube Review Workspace

This folder is for fact-checking YouTube videos. The user pastes one or more links. The supervisor (the main
Claude session) hands each link to a fact-checker worker, which reviews the video for **accuracy, authenticity,
novelty and AI-assist likelihood**. The supervisor then checks the work and logs the verdict.
The log is the memory of this project. Every new review reads it first, so judgment stays
consistent and gets better over time.

## Files

| Path | What it holds |
|---|---|
| `log.csv` | One row per reviewed video. The source of truth for scores. Never delete rows; add a revision row instead. |
| `reviews/YYYY-MM-DD_<videoId>.md` | Full report for each video: claims checked, sources, reasoning. |
| `CALIBRATION.md` | What the project has learned: signals for each dimension, precedent examples for each score, verified reference values, topic benchmarks, rubric changes, and a lessons log. |
| `channels.md` | Track record for each channel, updated after every review. |
| `templates/review.md` | Skeleton for a new report. |
| `templates/job.md` | Skeleton for a worker's hand-off: log row, proposed updates, hard calls, issues, supervisor review. |
| `jobs/<videoId>.md` | One hand-off per video. `status: submitted` → `applied` (or `returned`). Kept as the audit trail. |
| `issues.md` | Ledger of every issue workers report, with the supervisor's ruling and fix. |
| `.claude/agents/fact-checker.md` | The worker agent definition. |
| `scripts/check_review.py` | Mechanical checks on one review: structure, links, tallies, score arithmetic, verdict rules. |
| `scripts/apply_job.py` | Supervisor only: re-checks a job, appends its log row, marks it applied, rebuilds the site. |
| `scripts/fetch.sh` | Pulls metadata and transcript into `cache/<videoId>/` with the venv's `yt-dlp`. |
| `requirements.txt` + `scripts/setup.sh` | Pinned Python dependencies (yt-dlp, deno, Markdown) and the script that installs them into `.venv/`. |
| `cache/` | Raw downloads. Can be deleted and fetched again. |
| `scripts/build_site.py` + `scripts/site_assets/` | Generates the website into `site/`. |
| `site/` | **Generated**. Never edit by hand. Served at **http://ytreview.local/** (config in `lws.caddy`). |
| `lws.caddy` | Local web-server config with this machine's absolute path, so it's git-ignored. Recreate it on a new machine with `lws init ytreview --dir ./site`. |

## Setup

The folder is a git repo that holds **only the tooling** (rules, agent, templates, scripts). The review data
(`log.csv`, `reviews/`, `jobs/`, `channels.md`, `issues.md`, `CALIBRATION.md`) is local and git-ignored. Never commit
it. On a fresh clone, `scripts/setup.sh` creates those files from the empty starters in `templates/data/`. When a
rule, signal or rubric change should ship with the tooling, edit `templates/data/CALIBRATION.md` too, with no video ids.
Python dependencies are pinned in `requirements.txt` and live in `.venv/` (git-ignored, like `cache/` and `site/`). Create or update the venv with `scripts/setup.sh`. It needs no
sudo, no system pip and no python3-venv package. Run every script with `.venv/bin/python -I`.

## Roles

The workspace runs as a **supervisor** plus **one fact-checker worker per link**.

- **Supervisor**: the main Claude session the user talks to. It dispatches links to workers, checks their
  work, rules on the issues they report, and is the only one that edits shared files.
- **Worker**: the `fact-checker` agent ([.claude/agents/fact-checker.md](.claude/agents/fact-checker.md)), one per
  link, running in the background. It follows the **Worker procedure** below and hands back a job file.

| Files | Written by |
|---|---|
| `cache/<id>/`, `reviews/<date>_<id>.md`, `jobs/<id>.md` | worker (its own video only) |
| `log.csv`, `channels.md`, `CALIBRATION.md`, `issues.md`, `CLAUDE.md`, `templates/`, `scripts/`, `.claude/`, `site/` | supervisor only |

Workers can run in parallel because they never touch shared files. The supervisor merges one job at a time.

## Supervisor workflow (when the user posts one or more links)

1. **Dispatch.** For each link, check `log.csv` (already reviewed? Ask whether to re-score it as a new
   revision) and `jobs/` (already in progress?). Then start one worker per link, all in the same message
   so they run in parallel:
   `Agent(subagent_type: "fact-checker", run_in_background: true, description: "Fact-check <id>", prompt: "<url>")`.
   - If the `fact-checker` type isn't offered (agent definitions load when a session starts), use
     `general-purpose` with the prompt: "You are a fact-checker worker. Read and follow
     `.claude/agents/fact-checker.md` exactly. Video: <url>".
   - If the user asks for visible sessions, start one app session per link with that same prompt instead.
   - Tell the user which jobs started. Handle each hand-back as it arrives; don't wait for all of them.
2. **Check each hand-back.**
   1. *Mechanical:* `.venv/bin/python -I scripts/check_review.py <id> --links`. Fix trivial errors yourself
      (a tally, a missing Sources entry, a typo). Send anything that needs more research back to the worker
      (`SendMessage` to its agent id) and set the job's `status: returned`.
   2. *Judgment*, in this order:
      - every **hard call** listed in the job: re-test it against the rubric anchors and the §2 precedents;
      - every **❌** and every **core 🟡**: open the cited source and confirm it says what the report says;
      - **2 more claims at random**, at least one of them ✅;
      - **consistency**: is the same kind of evidence scored the same way as in earlier `log.csv` rows?
      - **AI-assist and authenticity**: do the listed signals justify the band and the deductions?
   3. Write the outcome in the job's `## Supervisor review`: what was re-verified, what changed, and why.
      If a score changes, edit the report **and** the job's log row, re-run the check, and add a
      "supervisor adjustment" line to the report's Revision log.
3. **Rule on every reported issue.** Reproduce it if you can, then add it to `issues.md` with a ruling.
   Fix valid issues at the right level:
   - one report wrong: fix the report;
   - a script bug: fix the script and re-run the check;
   - a rule gap or conflict: edit `CLAUDE.md`, the agent file or a template, and add a `CALIBRATION.md` §5 or §7 entry.

   Look for repeats in `issues.md` first. An issue that keeps coming back needs a rule or script fix, not another one-off.
4. **Merge**, one job at a time: `.venv/bin/python -I scripts/apply_job.py <id>`. This re-checks the job, appends the
   log row, marks the job `applied` and rebuilds the site. Then apply the job's proposed `channels.md` and
   `CALIBRATION.md` changes by hand, against what is already there (workers running in parallel may propose
   the same item). If you edit after applying, rebuild: `.venv/bin/python -I scripts/build_site.py`.
5. **Reply** for each video: the scores table, the verdict, the 3 most important findings, the confidence,
   the page link `http://ytreview.local/v/<videoId>.html`, what the supervisor changed, and the issues with their rulings.

If the user disagrees with a verdict, or later evidence shows it was wrong: add a revision row
to `log.csv` with the same `video_id`, `revision` + 1, and a note. Record the lesson in `CALIBRATION.md`.

## Worker procedure (what each fact-checker does for its one link)

1. **Read the history first**: all of `CALIBRATION.md`, the channel's entry in `channels.md`, and `log.csv`
   (look for similar topics or the same channel). In particular:
   - Use §1 *Signals* as a checklist while reading the transcript.
   - Check §3 *Reference values* before searching for a number.
   - Check §4 *Topic benchmarks* for existing coverage and known myths.
   - Compare draft scores against the §2 *Precedents* rows.
2. **Gather evidence**, best source first:
   - `scripts/fetch.sh <url>` gets metadata, description and transcript in seconds (yt-dlp from `.venv`).
     Always try it first. It writes `cache/<id>/meta.md` and `transcript.txt` for you.
   - If it fails (YouTube changes break yt-dlp; the supervisor bumps the pin in `requirements.txt`
     and re-runs `scripts/setup.sh`), report it as an issue and use Chrome (claude-in-chrome).
     Chrome is still needed for the channel About page and frame sampling. This method worked on 2026-12-17:
     open the watch page in a new tab; read `window.ytInitialPlayerResponse.videoDetails` (title,
     length, views, keywords, `shortDescription`) and `.microformat` (dates, category). Click the
     "Show transcript" button and read the `transcript-segment-view-model` /
     `ytd-transcript-segment-renderer` elements. Fetching the caption track's `baseUrl` directly
     returns an empty body, so don't bother with that. JS return values get cut off around 1 KB:
     put the text in a `<pre>` in the page and read it with `get_page_text`. Close the tab afterwards.
     If the transcript panel doesn't open (e.g. during a pre-roll ad), click the button from JS
     (`scrollIntoView()` + `click()`). Once it's open, `get_page_text` gives clean timestamp + text lines.
     The segment children's class names change, so don't rely on them.
   - **Save the transcript at once** to `cache/<id>/transcript.txt` (plus `meta.md` with title, channel,
     date, length, description), before extracting claims. A context reset must never force a second fetch.
   - In the same browser visit, read the channel's About page (`/@handle/about`): writer, narrator and
     studio credits, and the runtime uploaded in the last 2 weeks (an AI-assist signal). Sample 5–7 frames
     with `video.currentTime` + screenshot, rather than watching. First mute the video and wait until
     `.ad-showing` is gone (pre-roll ads block seeking), and inject CSS hiding `.ytp-caption-window-container`
     and the player controls, so captions don't cover the frames.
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
   Encode parentheses in URLs (`(` → `%28`, `)` → `%29`).
   The report's `## Sources` section lists every link used, with no duplicates.
   **Speed:** look in `CALIBRATION.md` §3 first and reuse its links instead of re-searching. Send all the
   remaining searches together in one turn (in parallel), not one at a time. Prefer one authoritative
   page that covers many claims (an encyclopedia entry or review paper) over a search per claim.
   Check all links once, at the end, with a single `curl` loop. A 403 from publishers that block bots
   (Wiley/doi.org, APS, some university sites) is fine if the page opens in a browser.
5. **Score** using the rubric below (calculate `accuracy` and the verdict with the formulas; show the arithmetic in the report), then write `reviews/<date>_<id>.md` from the template.
6. **Write the job hand-off** `jobs/<id>.md` from `templates/job.md`:
   - the `log.csv` row as one CSV line (26 fields, revision 0, rubric v3);
   - the 3 most important findings;
   - the proposed `channels.md` row or change;
   - proposed `CALIBRATION.md` additions, **only what is new** (a signal not already listed, a score level or
     hard call not yet in §2, a number not yet in §3, a topic block for §4, §6 rule disagreements, §7 lessons);
   - the scores you hesitated over (hard calls);
   - **every issue you ran into**, with evidence and a suggested fix.
7. **Self-check:** `.venv/bin/python -I scripts/check_review.py <id> --links`. Fix every ERROR, and explain any WARN in the job.
8. **Hand back** with the short message format in the agent file. Never edit shared files (see Roles).

## Rubric (v3)

Every score gets a one-line reason. Scores are whole numbers 1–5 (5 = best) unless noted.
The anchors below are tests, not vibes: pick the **highest level whose test the video fully passes**.

### Accuracy: four sub-scores, then a calculated overall

Tag each row of the claims table first (✅ / 🟡 / ❌ / ❓, core or minor). The sub-scores come from those tags.

**`acc_core`: are the claims that carry the thesis true?**
| Score | Test |
|---|---|
| 5 | Every core claim is ✅ |
| 4 | No core ❌. Some core 🟡, but the thesis still stands exactly as stated |
| 3 | One core ❌, **or** core 🟡s that weaken the thesis (it's only true with a caveat the video doesn't give) |
| 2 | Two or more core ❌, **or** the thesis rests on a ❌ claim |
| 1 | The thesis itself is false |

**`acc_precision`: are the numbers, dates, names and quantities right?**
- A **minor slip** is off by less than 2×, a date off by under about 10%, or loose wording of a number.
- A **major error** is off by 2× or more, the wrong order of magnitude, the wrong unit or sign, or the wrong person or event.

| Score | Test |
|---|---|
| 5 | No precision issues |
| 4 | Minor slips only, **or** a single major error on a minor claim |
| 3 | 2–3 major errors on minor claims, **or** 1 major error on a core claim |
| 2 | 4+ major errors, **or** 2+ major errors on core claims |
| 1 | Numbers look invented or are systematically wrong |

Interviewees' numbers count the same as the host's: the channel chose to include them.

**`acc_framing`: is certainty matched to the evidence? (overstatement, missing caveats, cherry-picking)**
| Score | Test |
|---|---|
| 5 | Certainty matches the evidence; caveats where needed; no hype |
| 4 | A hype hook or title that the body later corrects, **or** an overstatement on a side point, **or** a strong claim hedged as "some scientists think". A casual viewer still leaves with the right idea |
| 3 | One overstatement or missing caveat **on a main point** that would leave a casual viewer with a wrong idea |
| 2 | Systematic exaggeration, one-sided evidence, or treating correlation as cause on main points |
| 1 | Framing built to mislead: cherry-picked, out-of-context quotes, conspiratorial |

**`acc_sourcing`: could a viewer check the claims?**
| Score | Test |
|---|---|
| 5 | A checkable source list (description, on screen or pinned) for the main claims, **and** experts named with their affiliation |
| 4 | Named experts, institutions or credited data, but no checkable source list |
| 3 | Vague attribution for main claims ("scientists say", "studies show") |
| 2 | Main claims presented as fact with no attribution |
| 1 | Fake, misattributed or misrepresented sources |

**`accuracy` (overall)** = 0.40·core + 0.20·precision + 0.25·framing + 0.15·sourcing, **rounded to the nearest 0.5**.
Cap: if `acc_core` ≤ 2, then `accuracy` = `acc_core`. Good sourcing can't rescue a false thesis.
`NA` for all five scores when there are no checkable factual claims (opinion, entertainment).

### Authenticity: is the video what it says it is? (start at 5, subtract, minimum 1)
- −1: the title or thumbnail promises something the video doesn't deliver, or misrepresents it
- −1: sponsorship or affiliate links not disclosed
- −1: footage from identifiable **other creators** (news outlets and broadcasters, other YouTubers, documentaries,
  films, agencies' news clips) not credited, or any third-party footage presented as the channel's own.
  *Generic licensed stock footage (agency B-roll) needs no credit* (v3). If you can't tell whether a clip is stock or
  someone's news or footage, look for a watermark or logo, or reverse-search a frame. With no evidence it's another creator's, don't deduct.
- −2: AI-generated or synthetic voice, faces or footage shown as real without disclosure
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
`CALIBRATION.md` §1 → "AI-assist: signals" that you saw.
| Band | Test |
|---|---|
| 0–10 | Strong human signals, no AI signals |
| 10–30 | Mostly human; AI tools plausible for polish (editing, captions, upscaling, B-roll) |
| 30–60 | Mixed: some AI-typical traits alongside human ones |
| 60–85 | Several clear AI signals |
| 85–100 | Fully synthetic signals (TTS voice, AI visuals, template script), or disclosed AI |

`ai_overall` is judged, **not** averaged. Weight each component by how much of the video it covers.
A component you couldn't inspect (for example, visuals not viewed) stays in the 10–30 band unless the channel's
track record suggests otherwise, and the report says it wasn't inspected.
AI help isn't automatically bad: this measures likelihood, not quality.

### Verdict: worked out from the scores, checking each rule in order
1. `Not assessable`: accuracy is NA
2. `False`: `acc_core` = 1
3. `Misleading`: `acc_core` ≤ 2, **or** `acc_framing` ≤ 2, **or** authenticity ≤ 2
4. `Mixed`: `acc_core` = 3, **or** `accuracy` ≤ 3
5. `Mostly reliable`: `accuracy` = 3.5, **or** `acc_framing` = 3, **or** `acc_precision` ≤ 2
6. `Reliable`: everything else (which means core ≥ 4, accuracy ≥ 4, framing ≥ 4, precision ≥ 3, authenticity ≥ 3)

If judgment disagrees with the rule, keep the rule's verdict, explain the disagreement in the report,
and add it to `CALIBRATION.md` §6. Repeated disagreements are how the rubric gets fixed.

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
  say why in `CALIBRATION.md`.
- Bump the rubric version (v2 → v3, and `RUBRIC` in `scripts/check_review.py`) when the rubric changes, and record it in `CALIBRATION.md`. The `rubric` column in `log.csv` tracks which version each row used.
