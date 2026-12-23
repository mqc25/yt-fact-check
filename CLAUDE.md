@AGENTS.md

## Claude Code notes

`AGENTS.md` (imported above) holds all the instructions. These notes only map its generic steps to Claude Code's tools.

- **Dispatch (Supervisor step 1):** start one worker per link, all in the same message so they run in parallel:
  `Agent(subagent_type: "fact-checker", run_in_background: true, description: "Fact-check <id>", prompt: "<url>")`.
  - If the user wants a summary too, add the summary line from `AGENTS.md` step 1 to the prompt.
  - If the `fact-checker` type isn't offered (agent definitions load when a session starts), use
    `general-purpose` with the dispatch prompt from `AGENTS.md`.
  - If the user asks for visible sessions, start one app session per link with that same prompt instead.
- **Returning a job (Supervisor step 2.1):** `SendMessage` to the worker's agent id.
- **Background work:** `scripts/gather.py` already runs the slow scripts in the background, so call it normally
  (no `run_in_background`).
- **Viewing frames:** open the `cache/<id>/frames/*.jpg` files with the Read tool.
- **Browser fallback:** Claude in Chrome. Read page text with `get_page_text` (JS return values are cut off around 1 KB).
