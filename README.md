# yt-fact-check

An AI-agent workspace for fact-checking YouTube videos. Paste a link and the agent:

- pulls the transcript, channel info and sample frames;
- checks the video's main claims against linked primary sources;
- scores **accuracy**, **balance** (what a video leaves out), **authenticity**, **novelty** and **AI-assist likelihood** with a fixed rubric;
- logs the verdict and builds a small static website of all reviews.

If a video is too long to watch, ask for a summary as well: a short version, plus a detailed one you can open that goes through the video
part by part. Both link to each moment and note where the fact-check disagrees.

Every review reads the log of past reviews first, so scoring stays consistent and calibrates over time.
The rubric and the whole workflow are in [AGENTS.md](AGENTS.md). It works with any coding agent that can run
shell commands and search the web.

This repo holds only the tooling. Your reviews, scores and calibration notes all stay in one local, git-ignored folder: `data/`.

## 1. Install

You need **Linux or macOS** (on Windows, use WSL or [Docker](#windows-with-docker)), **Python 3.10+**, `bash`, `curl` and `git`.
You don't need sudo, pip or ffmpeg: setup installs everything into `.venv/` inside the folder.

```bash
git clone https://github.com/mqc25/yt-fact-check.git
cd yt-fact-check
scripts/setup.sh
.venv/bin/python -I scripts/doctor.py --online
```

`setup.sh` installs the pinned tools (yt-dlp, its deno JS runtime, a bundled ffmpeg, Markdown) and creates
the empty local data files. `doctor.py` checks it all and tests that YouTube can be read.
For the optional synthetic-voice check, run `scripts/setup.sh --audio` (CPU-only PyTorch, about 1 GB), or use a GPU:

### Voice check on an NVIDIA GPU

The voice check also runs on an NVIDIA GPU, which is much faster and leaves the processor free. Measured on an RTX 5070 Ti that was
also busy with other work: 4 s to score five videos, against 100 s on 8 processor threads (plus about 8 s to load the model either
way). Each scoring needs about 2.1 GB of GPU memory. All five verdicts were the same and the scores matched to within 0.0002, so
computers with and without a GPU can share one `data/` folder.

1. You need an NVIDIA driver that supports CUDA 13.2 or newer: see "CUDA" at the top right of what `nvidia-smi` prints.
   You don't need to install CUDA itself. In WSL, install the driver in Windows only.
2. Install the GPU packages (several GB) instead of `--audio`:
   `scripts/setup.sh --audio-gpu`
3. Check it: `.venv/bin/python -I scripts/doctor.py` should name your GPU on the `torch + transformers` line.

There is nothing else to switch on: `scripts/voice_check.py` uses the GPU when it finds one, writes what it used into
`cache/<id>/voice_check.md`, and goes on with the processor if the GPU fails or is out of memory. Put `YTR_DEVICE=cpu` before a
command to leave the GPU alone, or `YTR_DEVICE=cuda` to stop with an error when no GPU is found. To go back, run `scripts/setup.sh --audio`.

On Windows with Docker, do this instead, in PowerShell from the repo folder (after the setup below, and while no review is running, because step 1 restarts the container):

1. Let the container use the GPU:
   `Set-Content docker\.env 'COMPOSE_FILE=compose.yml;compose.gpu.yml'`
   then `cd docker; docker compose up -d; cd ..`
2. `docker exec yt-review-tools nvidia-smi` should show your GPU.
3. `docker exec yt-review-tools bash scripts/setup.sh --audio-gpu`
4. `docker exec yt-review-tools .venv/bin/python -I scripts/doctor.py`

### Windows with Docker

This runs the scripts in a Linux container, for a Windows PC whose `data/` is [shared](#sharing-your-reviews-between-computers)
from another computer. You need Docker Desktop and Git for Windows.

1. Clone the repo to `D:\yt-review`, and connect the share as a network drive. For another folder, drive or time zone, change
   the paths in `docker/compose.yml`, and pass `-Target` to the script in step 2.
2. `powershell -ExecutionPolicy Bypass -File docker\connect-share.ps1`
   It asks for the share's login, which Docker keeps unencrypted on this PC, and for administrator approval to create the `data` link.
   If Docker can't find the server by name, pass its address: `-Share //<ip>/<share>/<folder>`.

From Git Bash, the `.venv/bin/...` commands in this repo then work as written: they run inside the container.
For your own `docker exec` with a path in it (e.g. `-w /d/yt-review`), put `MSYS_NO_PATHCONV=1` in front, or Git Bash rewrites the path.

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
- `data/summaries/<videoId>.md`, only if you ask for a summary (e.g. "review and summarize <link>"), also for a video reviewed earlier;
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

### Keeping this copy up to date

`git pull && scripts/setup.sh` updates the scripts and rules. To have it done for you, run `scripts/auto_sync.sh install`
once (Linux with systemd, no sudo): it checks GitHub every 5 minutes while you are logged in. It pulls new
commits, but waits while a review is running or you have uncommitted edits. `scripts/auto_sync.sh status` shows what it did,
and `scripts/auto_sync.sh remove` stops it.

With `install --push` it also pushes your own commits to `main`, 5 minutes after the newest one. It refuses commits that
contain review data, reviewed video ids, your home folder path or an email address that isn't in the public history yet.
If both sides have new commits, it leaves the merge to you.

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
| `scripts/voice_check.py <id> […]` | Optional: scores the narration with an open AI-voice detector → `cache/<id>/voice_check.md`. Needs `scripts/setup.sh --audio` (about 1 GB of PyTorch, plus 1.3 GB of model weights on first use), or `--audio-gpu` for an NVIDIA GPU. |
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
