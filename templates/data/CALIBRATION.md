# Calibration notes

This file holds what this project has learned about judging videos. Before every review, read
§1, §2 and §5–§7 in full and search §3 and §4 (see AGENTS.md, Worker procedure step 1). Update it after every review (step 7).

**Tags show where each item came from**, so you can tell tested knowledge from untested assumptions:

- `[seed]`: a starting assumption from general fact-checking practice, not yet seen in a reviewed video.
- `[learned: <videoId>]`: seen in a review. When a seed item shows up in a review, add the video id to it.
- Never delete items. If an item turns out wrong, strike it through (`~~…~~`) and add a dated reason.

Contents: 1. Signals by dimension · 2. Precedents · 3. Reference values · 4. Topic benchmarks ·
5. Rubric changes · 6. Verdict-rule disagreements · 7. Lessons log

---

## 1. Signals by dimension

### Accuracy · core claims: where theses go wrong
- `[seed]` The thesis rests on a single study, a preprint or an animal or cell-culture result presented as settled human fact.
- `[seed]` Extraordinary claims ("everything you knew is wrong", a cure, a breakthrough) with no primary source.
- `[seed]` Claims that trace back only to other YouTubers, podcasts or press releases. Score these ❓, not ✅.
- `[seed]` A known misconception repeated as fact. Check the topic's misconception list in §4 first.
- `[seed]` **An input assumed to fall with its output** ("less steel means less ore"). Check the input's own trade data:
  stockpiling, falling domestic mining and changing grades can push imports up while output falls.

### Accuracy · precision: where number errors cluster
- `[seed]` Unit mix-ups: °C vs K, billion vs trillion, per second vs per minute, mass vs molecule count.
- `[seed]` "X times more" vs "X% more". Also relative vs absolute risk.
- `[seed]` Dates of "firsts". Discovery dates are often contested or misremembered.
- **Habit:** recompute any number you can derive yourself (thermal speed, molecule counts, time conversions), and log it in §3.

### Accuracy · framing: red flags for overstatement
- `[seed]` Hype words: "lying to us", "everything you knew is wrong", "scientists baffled", "the secret to", "finally proven", "cure", "destroys".

### Accuracy · sourcing: what counts as checkable
- `[seed]` On-screen citations that are too small or too brief to read count only if the paper can be identified from them.
- A source list for level 5 can be linked (description, pinned comment) **or** on screen: full citations (authors, title, venue or
  DOI) on the slides for the main claims count. A name or outlet alone is not a citation.
- `[seed]` A source list that is padded (unrelated links, or only the channel's own videos) doesn't count as a source list.
- Most main claims derived step by step from checkable inputs, backed by the creator's own measurements shown with their method and
  data, or otherwise credited = **4**, even with no sources named. Sums built on unsourced figures ("let's say…" included, when the
  conclusion is about the real world), and figures that are only stated, don't count.

### Balance: what gets left out, and how evidence is picked
Rubric v5 split this from framing. Scores quoted in entries from before v5 were framing scores: the same level means the same here (side point = 4, main point = 3).

- `[seed]` Numbers without a denominator, or missing a baseline or comparison group.
- `[seed]` One anecdote or one case standing in for a trend. Correlation presented as cause.
- `[seed]` Only one side of a debated question is shown, with no mention that it's debated.
- `[seed]` **A share compared only with its starting year, leaving out a higher peak in between** ("35% to almost 37%, more
  dependent than ever before"). Read the whole series, including the video's own chart: the endpoints can be right and the superlative wrong.
- `[seed]` **Survivorship bias: lessons drawn only from the winners.** When a video finds what successful cases share and recommends it, ask whether
  failing cases had it too, and look for one in the video's own evidence. It counts once you can name a failing case that had it. The advice is then
  unproven, not false.

### Authenticity: deception signals and how to check
- `[seed]` Footage presented as original but found elsewhere. Check by reverse image search on thumbnails or key frames (Google Lens, TinEye).
- `[seed]` "Experts" with no findable affiliation or publications. Check by searching name plus field, Google Scholar, or the institution's page.
- `[seed]` Clips cut mid-sentence or reordered, and quotes without context. Check by finding the original interview or speech.
- `[seed]` A re-upload of another creator's video, or a channel name that imitates a known brand.
- `[seed]` A sponsor segment with no "sponsored by" line, or affiliate links that aren't labelled (also when they lead to the creator's own products).

### Novelty: how to judge what's "already covered"
- **Habit:** before scoring, search "<topic> explained" on YouTube and the web. Note the 2–3 best existing treatments in §4.
- `[seed]` A news hook only ("new study shows…") with no analysis beyond the press release = 3 at most.
- `[seed]` A compilation of other people's clips, even with commentary = 2 unless the commentary is substantial.

### AI-assist: signals
These raise the likelihood:

- `[seed]` Script: generic hooks ("In this video we'll explore…"), list-like structure with even pacing, confident claims with no hedging or named sources, the same filler phrases repeated, made-up statistics, "delve / tapestry / testament to" style wording.
- `[seed]` Voice: flat or perfectly even narration, odd stress on names and numbers, no breaths or mouth sounds, a known TTS voice, the same voice across many unrelated faceless channels.
- `[seed]` Visuals: stock clips loosely matched to narration, AI image artifacts (hands, text, melting detail), slow zoom on still images, generic AI thumbnails.
- `[seed]` Channel: very high upload rate, faceless, recently created, topics that jump around for clicks.
- `[tooling]` **YouTube's auto-dubbed audio tracks are synthetic** (format note "dubbed-auto"). Many human-narrated channels
  carry 20+ of them. They say nothing about the channel's own voice: `scripts/voice_check.py` scores only the original-language
  track and stops if it gets a dub. Never score audio fetched with `worstaudio`, which picks a dub on such videos.
- `[tooling]` **Cleaned-up human narration can score as AI** on `voice_check.py` pass 1 (noise removal, missing high frequencies; music
  alone doesn't do it). Pass 2 catches most of these: real AI voices stay near 1.00 with the lows removed, cleaned-up human voices drop.
  Check the narrator credit, and score one of the channel's uploads from before about 2022 for comparison.

These lower the likelihood:

- `[seed]` Corrections pinned in the comments, or a source list in the description.

---

## 2. Precedents: concrete examples for each score level

Use these to compare a new video against past ones. Add a row whenever a score sets or tests a precedent.

| Dimension | Score | Video | Why it got this score |
|---|---|---|---|

(None yet.) Treat the first reviews at each score level as setting precedent, and explain them carefully.

---

## 3. Reference values: numbers already checked, for reuse

Before searching for a number, check here first. Add every number you verify, with its link.
If a newer source disagrees, keep both and note it.

| Quantity | Value | Source | Verified in |
|---|---|---|---|

---

## 4. Topic benchmarks: existing coverage and known misconceptions

Use this to score novelty and to spot repeated myths. One block per topic, added the first time a topic is reviewed.

(None yet.)

---

## 5. Rubric changes

- **v1:** first rubric.
- **v2:** Accuracy split into `acc_core`, `acc_precision`, `acc_framing` and `acc_sourcing`, each with test-style anchors;
  the overall score is calculated (0.40/0.20/0.25/0.15, rounded to 0.5, capped at core when core ≤ 2). Precision
  defines minor slips (under 2×) and major errors (2× or more). Authenticity became a deduction checklist, with sourcing
  moved to `acc_sourcing`. Novelty and AI-assist bands got explicit tests; the verdict comes from ordered rules; every
  claim needs a linked source.
- **v3:** authenticity's "not credited" deduction covers only footage from identifiable other creators (news outlets,
  broadcasters, YouTubers, documentaries, films) or footage presented as the channel's own. Generic licensed stock
  needs no credit, and a deduction needs evidence that a clip is someone else's.
- **v4:** overall `accuracy` is no longer rounded to 0.5; it is the exact weighted score (two decimals). The verdict
  cutoffs moved to where rounding used to flip (Mixed below 3.25; Mostly reliable below 3.75), so verdicts are unchanged.

---
- **v4 clarification (no version change):** a disclosed sponsorship counts as disclosed even when the host's stake in the
  sponsor isn't mentioned; note the stake, don't deduct. A clip's own broadcaster logo or lower third, or a channel-added
  label naming the outlet, counts as a credit for third-party footage.
- **v4 clarification (no version change):** for `acc_sourcing`, main claims derived on screen from checkable inputs, or measured by the
  creator with method and data shown, count as credited. With otherwise credited claims they give a 4 if they cover most main claims.
- **v4 clarification (no version change):** an undisclosed synthetic narrator costs no authenticity points, even when it speaks in the first
  person; it counts only under AI-assist. The −2 stays for synthetic faces or footage shown as real, and for fake quotes or interviews.
- **v4 clarification (no version change):** general claims in viewer comments that the host reads out uncorrected count like the host's own; a
  commenter's personal story is ❓ unless documents are shown.
- **v4 clarification (no version change):** figures in a film or TV clip used as evidence count like an interviewee's. Text taken nearly word for word
  from an unnamed source counts under sourcing (no 5) and novelty, not authenticity.
- **v4 clarification (no version change):** unlabelled AI-made illustrations cost no authenticity points when the video doesn't present them as a real
  person, event or piece of evidence. Note them in the report and count them under `ai_visuals`.
- **v4 clarification (no version change):** a name misspoken once, in a passage that otherwise names the subject correctly, is a minor slip. A wrong
  quantity counts as spoken, even if the graphic is right.
- **v5:** new **Balance** score (1–5), beside accuracy and not part of its formula: what the video leaves out and how it picked its evidence, found with
  the 12 questions of the Bias check. Framing now covers only hype, overstatement and dropped hedges. The verdict treats balance as it treats framing
  (3 = at best Mostly reliable, 2 or lower = Misleading). A claim's mark depends on its wording alone. Older rows leave balance blank; their
  framing scores include one-sided evidence.

## 6. Verdict-rule disagreements

Log every case where the rule-based verdict felt wrong. Three similar entries mean the rule needs changing.

(None yet.)

---

## 7. Lessons log (dated, newest last)

(None yet.)
