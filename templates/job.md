---
video_id:
url:
report: reviews/YYYY-MM-DD_<videoId>.md   # relative to data/
status: submitted        # worker sets "submitted"; supervisor sets "applied" or "returned"
submitted: YYYY-MM-DD
summary: no              # "yes" if the dispatch prompt asked for a summary (data/summaries/<videoId>.md)
---

# Job <videoId>

## Log row

One CSV line matching the `templates/data/log.csv` header (27 fields, revision 0, rubric v5). Quote fields that contain commas.

```csv

```

## Top findings

The 3 most important findings, for the supervisor's chat reply.

1.
2.
3.

## Proposed channels.md update

A new row, or the exact change to the channel's existing row (videos reviewed, averages, notes).

## Proposed CALIBRATION.md additions

Only what is **new**. Group by section; write each item as it should appear.

- §1 signals:
- §2 precedents:
- §3 reference values:
- §4 topic benchmarks:
- §6 verdict-rule disagreements:
- §7 lessons:

## Hard calls

Scores where you hesitated between two levels, and why. The supervisor re-checks these first.

## Issues encountered

Types: `tool` (fetch, browser, search failure) · `source` (dead link, paywall, contradicting sources) ·
`rule` (AGENTS.md or rubric unclear or conflicting) · `script` (check or build script bug) · `other`.

| # | Type | What happened | Evidence | Suggested fix |
|---|---|---|---|---|

## Self-check output

Paste the final `scripts/check_review.py <id> --links` summary, and explain any WARN lines.

## Supervisor review

(Filled in by the supervisor: check result, claims re-verified, score changes, issue rulings, fixes applied.)
