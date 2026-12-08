# Ticket trackers

The orchestrator never talks to a tracker directly. It uses the **tracker skill** this machine names in
`~/.claude/machine.json` (untracked, one per machine; `bootstrap.sh` creates it from `docs/machine.example.json`):

```json
{ "tracker": { "skill": "tracker-linear", "team": "ENG" } }
```

No file or no `tracker` entry means `tracker-none`: tasks come from a plain list and nothing is synced.

## What every tracker skill provides

A tracker skill is `skills/tracker-<name>/` with a `SKILL.md` that implements these operations, and a
`tracker.json` that `orch.py` reads:

| Operation | Input | Output / effect |
|---|---|---|
| **fetch** | ticket keys, URLs or a search the user gave | per ticket: `key`, `title`, `description` (with acceptance criteria), `url`, `links` (blocks / blocked by), `parent`, `labels`, `assignee`, current `status` mapped to `none`/`in_progress`/`in_review`/`done` |
| **move** | `{key, to, assign}` from the engine's `ticket` output; `to` is `in_progress`, `in_review` or `done` | moves the ticket forward (never backwards), assigns it to the user when `assign` is true and it is unassigned, then records the result with `orch.py set-ticket <KEY> <to>` or `orch.py set-ticket <KEY> failed:<to>` |
| **create** (optional) | a proposal the user approved in `doc-to-tickets` (project, tickets, dependencies) | creates the project (a Linear project, not a parent issue), the tickets in it and the dependency links, with `tracker.team` / `tracker.project` from `machine.json`; returns keys and URLs |
| **lookup** | a question about a ticket | reads comments, linked tickets, parent and linked documents, so the orchestrator asks the user only what the tracker cannot answer |

`tracker.json`:

```json
{
  "key_pattern": "^[A-Z][A-Z0-9]+-\\d+$",
  "allow": ["mcp__<server>__<tool>", "..."],
  "deny":  ["mcp__<server>__<destructive tool>"]
}
```

- `key_pattern`: what a real ticket key looks like. Keys that do not match, and `NOTICKET-*` placeholders, are never synced.
- `allow` / `deny`: the MCP tools the orchestrator session may use. Keep `allow` to reads plus status and assignee writes.
- Any of these can be overridden per machine inside `machine.json`'s `tracker` object.

## Adding a tracker

Copy `tracker-none` (the smallest), implement the operations with that tracker's MCP tools, fill `tracker.json`,
and point `machine.json` at it. Nothing in `orch.py` or the agents changes.
