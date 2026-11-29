---
name: tracker-none
description: No ticket tracker - orchestrated tasks come from a plain list the user gives, and nothing is synced. Use only when ~/.claude/machine.json names tracker-none or names no tracker, when the orchestrator needs tickets.
---

# Tracker: none

Implements the tracker operations in `~/.claude/skills/orchestrate/trackers.md` without any tracker.

## fetch

The user's request is the ticket list: free-form items, a pasted list, or a file (read it). Give each item a key `NOTICKET-<n>` (1, 2, 3... in the order given), a short title, and a description with what to change and how to tell it is done. Ask the user once, for all items together, about anything too vague to implement. There is no URL.

## lookup

Nothing to look up: ask the user, listing all open questions in one message.

## move

Nothing to do: `NOTICKET-*` keys are never synced, so the engine does not ask.

## create

Not available: there is nowhere to create tickets. Suggest setting a tracker in `~/.claude/machine.json`.
