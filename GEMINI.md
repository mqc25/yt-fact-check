@./AGENTS.md

## Gemini CLI notes

`AGENTS.md` (imported above) holds all the instructions. Gemini CLI has no background sub-agents here, so use
**single-agent mode**: one video at a time, worker procedure first, then the supervisor check.
View frames by reading the `cache/<id>/frames/*.jpg` files.
