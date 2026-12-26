---
name: scorecard
description: Show in the terminal how the orchestrate setup is doing over time (cost and friction trend, latest runs) and which runs are in progress. Only runs when the user types /scorecard.
disable-model-invocation: true
---

# Scorecard

Run:

```bash
python3 ~/.claude/skills/orchestrate/scripts/orch.py scorecard
```

Reply with its whole output in a code block, unchanged (the user does not see tool output). Then at most two lines: which way cost and friction are going, and what is running now. Where it says there is no data or not enough, say that; never estimate a value.

This skill only reads. Do not run `history backfill`, `note`, `retry` or any other command; if past runs are missing, mention that `orch.py history backfill` would add them and leave it to the user.

A non-zero exit is an error: show it and stop.
