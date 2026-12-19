# yt-fact-check

An AI-agent workspace for fact-checking YouTube videos. Paste a link and the agent:

- pulls the transcript, channel info and sample frames;
- checks the video's main claims against linked primary sources;
- scores **accuracy**, **authenticity**, **novelty** and **AI-assist likelihood** with a fixed rubric;
- logs the verdict and builds a small static website of all reviews.

Every review reads the log of past reviews first, so scoring stays consistent and calibrates over time.
The rubric and the whole workflow are in [AGENTS.md](AGENTS.md). It works with any coding agent that can run
shell commands and search the web.

This repo holds only the tooling. Your reviews, scores and calibration notes all stay in one local, git-ignored folder: `data/`.

## 1. Install

You need **Linux or macOS** (on Windows, use WSL), **Python 3.10+**, `bash`, `curl` and `git`.
You don't need sudo, pip or ffmpeg: setup installs everything into `.venv/` inside the folder.

```bash
git clone https://github.com/mqc25/yt-fact-check.git
cd yt-fact-check
scripts/setup.sh
.venv/bin/python -I scripts/doctor.py --online
```

`setup.sh` installs the pinned tools (yt-dlp, its deno JS runtime, a bundled ffmpeg, Markdown) and creates
the empty local data files. `doctor.py` checks it all and tests that YouTube can be read.
For the optional synthetic-voice check, run `scripts/setup.sh --audio` (CPU-only PyTorch, about 1 GB).

## 2. Set up your agent

Whatever agent you use, it must be able to do the following:

| Capability | Why | If missing |
|---|---|---|
| **Run shell commands, with network access** | the scripts fetch from YouTube; link checks use `curl` | won't work |
| **Read and write files** in this folder | reports, job files, log | won't work |
| **Web search and open web pages** | checking claims against sources | won't work reliably |
| View images | inspecting video frames | visuals marked "not inspected" |
| Start sub-agents | several videos in parallel | reviews one video at a time |
| Control a browser | fallback when a YouTube change breaks yt-dlp | lower-confidence reviews until yt-dlp is updated |

The instructions live in **`AGENTS.md`**. `CLAUDE.md` and `GEMINI.md` just import it.

| Agent | Reads | What to set up |
|---|---|---|
| **Claude Code** | `CLAUDE.md` → `AGENTS.md` | Nothing extra: web search, web fetch, image viewing and sub-agents are built in. The worker sub-agent is `.claude/agents/fact-checker.md`. Optional: the Claude in Chrome extension for the browser fallback. |
| **OpenAI Codex CLI** | `AGENTS.md` | Its default sandbox blocks network access and uses cached web search. Enable both in `~/.codex/config.toml`: `web_search = "live"` and `[sandbox_workspace_write]` `network_access = true`. Or once per run: `codex --search -c sandbox_workspace_write.network_access=true` ([config reference](https://developers.openai.com/codex/config-reference)). |
| **Gemini CLI** | `GEMINI.md` → `AGENTS.md` | Web search and fetch are built in. Runs in single-agent mode (one video at a time). |
| **Others** (Cursor, GitHub Copilot agent mode, Windsurf, Aider, …) | `AGENTS.md` (or point the agent at it) | Turn on terminal commands and web search or browsing. Approve or allow-list `scripts/*` and `.venv/bin/python`. |

Check your agent's own docs for the current setting names; they change between versions.

## 3. Use it

Start your agent in this folder and paste one or more YouTube links. For each video it writes:

- `data/reviews/<date>_<videoId>.md`: the full report, with claims, sources and scores;
- `data/jobs/<videoId>.md`: the worker's hand-off, plus the supervisor's check;
- a row in `data/log.csv`, and updates to `data/channels.md` and `data/CALIBRATION.md`.

### Moving your reviews to another computer

Everything this workspace has learned is in `data/`: the log, reports, channel records, calibration notes and issues.
Clone the repo on the other computer, copy your `data/` folder into it, then run `scripts/setup.sh` and
`.venv/bin/python -I scripts/build_site.py`. Setup only creates files that are missing, so it keeps the ones you copied.
`data/` isn't on GitHub, so back it up yourself.

### Sharing your reviews between computers

Two or more computers can use one `data/` folder on a network share (SMB or NFS), even at the same time:

1. On the first computer, move `data/` to the share and put a link in its place:
   `mv data /path/to/share/yt-data && ln -s /path/to/share/yt-data data`
2. On each other computer, clone the repo, create the same kind of link, then run `scripts/setup.sh`.

Each computer claims a video before reviewing it, and only one at a time may change the shared files. While several are
reviewing, they also split the YouTube request limit. `.venv/bin/python -I scripts/share.py` shows who holds what.

- Keep every copy on the same version of this repo, so they all score by the same rules.
- Link only `data/`. Each computer needs its own `.venv/`, and builds its own `site/` (see "Viewing the reviews"
  for keeping it up to date automatically).
- Don't use a sync app (Dropbox, Syncthing, …) for this: it copies files later, so the locks don't work.
- Everyone who can write to the share can change your reviews.

### Viewing the reviews

The reviews are also built into a small website in `site/`. Pick one of these ways to open it:

| Option | Command | Open |
|---|---|---|
| **As a file** (no server) | `.venv/bin/python -I scripts/build_site.py` | `site/index.html` in any browser |
| **Local web server**, this computer only | `.venv/bin/python -I scripts/serve.py` | http://127.0.0.1:8000/ |
| **Local web server, whole network** (phones, other computers) | `.venv/bin/python -I scripts/serve.py --lan` | the `http://<your-ip>:8000/` address it prints |
| **Your own web server** | serve the `site/` folder with it, and set `SITE_URL=<its address>` | your address |

`serve.py` builds the site and keeps it up to date while it runs, using only Python's standard library; stop it with Ctrl+C.
It uses the next free port if 8000 is taken (`--port` picks another). While it runs, the review links that
the agent prints point to it. `--lan` makes the reviews readable by anyone on your network; if other
devices can't connect, allow the port in your firewall.

**With your own web server**, run `scripts/site_service.sh install` once (Linux with systemd, no sudo). A background service
then rebuilds `site/` a few seconds after the data changes, also when another computer sharing `data/` changed it. It runs
while you are logged in; `scripts/site_service.sh remove` stops it. On other systems, keep
`.venv/bin/python -I scripts/build_site.py --watch` running instead. Open pages reload themselves within about 15 seconds.

## Scripts

All are run with `.venv/bin/python -I` (or directly, for the `.sh` files). The agent runs these itself; you rarely need to.

| Script | Does |
|---|---|
| `scripts/setup.sh` | Create or update `.venv` and the local data files. Re-run after changing `requirements.txt`. |
| `scripts/doctor.py [--online]` | Check the setup; list the agent capabilities needed. |
| `scripts/gather.py <url>` | All the evidence at once: returns when the transcript is ready, and runs the next three scripts in the background. `gather.py <id> --wait` collects the results. |
| `scripts/slots.py` | Show the queue that shares this computer between parallel reviews. Its limits depend on your processor and memory; set `YTR_SLOTS_PAGE`, `YTR_SLOTS_MEDIA` or `YTR_SLOTS_SCORE` to override one. |
| `scripts/fetch.sh <url>` | Metadata + transcript → `cache/<id>/`. |
| `scripts/channel.py <id>` | Channel About text, recent uploads, upload cadence → `cache/<id>/channel.md`. |
| `scripts/frames.py <id> [--n 7 \| --at 1:05,6:10]` | Still frames → `cache/<id>/frames/`. |
| `scripts/voice_check.py <id> […]` | Optional: scores the narration with an open AI-voice detector → `cache/<id>/voice_check.md`. Needs `scripts/setup.sh --audio` (about 1 GB of PyTorch, plus 1.3 GB of model weights on first use). |
| `scripts/fetch_source.py <id> <url> [--find REGEX]` | One source as text → `cache/<id>/src/`. Falls back to a Doc export, govinfo, Europe PMC/PMC or the Wayback Machine when a site blocks scripts, and prints the URL to cite. `--links` lists the page's outbound links. |
| `scripts/check_review.py <id> [--links]` | Mechanical checks on a report: structure, arithmetic, verdict rules, dead links. |
| `scripts/apply_job.py <id>` | Merge a checked review into `data/log.csv` and rebuild the site. |
| `scripts/build_site.py` | Rebuild `site/`. |
| `scripts/serve.py [--lan] [--port N]` | Rebuild and serve `site/` over HTTP. |

## Troubleshooting

- **The fetch fails or returns no transcript.** YouTube changes often break yt-dlp. Bump the
  `yt-dlp` pin in `requirements.txt` to the [latest release](https://pypi.org/project/yt-dlp/),
  re-run `scripts/setup.sh`, then `scripts/doctor.py --online`.
- **The agent says it can't search or reach the network.** Check its sandbox and network settings (step 2).
- **No transcript exists** (captions turned off): the review falls back to metadata and outside sources, at `low` confidence.
