---
name: doc-to-tickets
description: Turn a source (Notion page or section, Confluence page, local file, pasted text) into a PROPOSAL for a project plus tickets, with dependencies and blockers, in the ticket tracker this machine uses. Never creates anything in the tracker without explicit approval. Use when the user runs /doc-to-tickets or asks to break a doc into a project and tickets.
---

# Doc to tickets

Input: a source: a Notion URL/page (or a named section of it), a Confluence page, a local file or pasted text. If the source is ambiguous (which section? which scope?), ask one short question; otherwise go.

The user may also name a design (for example `design: diagrams/ui-redesign`); see **Designs**.

Output: a **proposal only**. Nothing is created in the tracker until the user explicitly approves it (step 6). Approval of the proposal is not approval to create; ask separately and wait for a clear yes.

## Defaults

- Tracker: `tracker.skill` in `~/.claude/machine.json` (`tracker-jira`, `tracker-linear` or `tracker-none`; no file means `tracker-none`). Its **create** section says how the project, tickets, team and dependencies are made on that tracker. Team and project come from `tracker.team` / `tracker.project` in the same file; never hard-code them.
- Source tools: whatever reads the source on this machine (Notion MCP `notion-fetch`, Confluence through the tracker skill's lookup, or a file). Load deferred tools with ToolSearch.
- `tracker-none` (or a tracker whose **create** is unavailable): stop after the proposal; the user files the tickets by hand.

## Designs

Where designs live is set by `design` in `~/.claude/machine.json`, for example `{ "source": "repo", "path": "~/code/design-explorations" }`. No `design` entry and no design named: write tickets without a Design block. A design named on a machine with no entry, or with a `source` not described here: say so and ask.

`repo`: a git repo with one folder per feature (`<app>/<feature>/` with `README.md`, `screens/`, `explorations/`); its `CLAUDE.md` has the rules. The design the user names is a folder in it (if they name none but the source is inside the repo, use the source's folder).

- Only merged designs count. `git -C <path> fetch` first, and read files from `origin/main` (`git -C <path> show origin/main:<file>`), so a stale local checkout does not matter. If the feature is not there (its PR is still open), say so and stop.
- Read the feature README, and use only `screens/`, never `explorations/`. If its status is `draft`, say so in the proposal.
- Pin the version: `git -C <path> log -1 --format=%h origin/main -- <app>/<feature> <app>/brand.md`.
- Every ticket that changes UI gets this block, with only the screens it builds:

```
**Design** (repo `<path>`, commit `<sha>`)
- <app>/<feature>/screens/<NN-name>.html
- <app>/brand.md
- Screenshot: screens/<NN-name>.png
```

In the proposal the screenshot is a file name; when the tracker creates the ticket, it uploads the image.

## Steps

1. **Read the source** fully (`notion-fetch`; for a section, only that section, but read enough around it to understand context). Pull out goal, scope, requirements, decisions, open questions, non-goals.
2. **Ground it in code** where useful: find the repos/files/functions the work touches (`rg`, `ast-grep`, Sourcegraph/GitHub search) so the implementation notes cite real paths. Only reference what you verified exists. Do not read more code than needed.
3. **Slice into tickets.** Each ticket is a shippable, reviewable unit (roughly one PR). Prefer vertical slices over "all backend, then all frontend". Split when a unit has a different owner area, a different risk, or can ship behind a flag independently. Don't pad: few well-scoped tickets beat many tiny ones. When `ephemeral` is in `verify.backends` of `~/.claude/machine.json`, a database migration is its own ticket, without code, blocking the ticket that uses it. Mark each ticket as **Backend**, **Frontend**, **Infra/Config** or **Docs/Other**.
4. **Map dependencies.** For each ticket, list `blocked by` / `blocks` with the proposal's local IDs (T1, T2…), and say why in a few words. Flag what can run in parallel and the critical path. Call out external blockers (other teams, design, pending decisions).
5. **Present the proposal** (format below) in the terminal. Include open questions and assumptions you made. Then stop and ask: "Approve, or what should change?" Iterate on feedback until the user approves.
6. **Only after explicit approval to create**: follow the tracker skill's **create** (project first, then the tickets in it, then the dependency links). Report the keys and URLs. If a field (team, parent) can't be set, say so rather than silently dropping it.

## Proposal format

```
## Project: <title>
Goal: <1-2 sentences>   Team: <tracker.team, if any>   Source: <link>

### Overview
| ID | Title | Type | Blocked by | Notes |
(one row per ticket)

Critical path: T1 → T3 → T5     Parallelisable: T2, T4

### T1 · <title>  [Backend]
Blocked by: none   Blocks: T3 (<why>)

**Summary**
<Brief: what this achieves and why, 1-3 sentences.>

**Details**
<Implementation detail: approach, decisions from the source, code references
(`path/to/file.go:Func`), API/schema/contract changes, rollout/flag notes.
Link the relevant part of the source.>

**Changes**
- <the concrete changes this ticket makes: endpoint, field, table, component, flag, event...>

**Acceptance criteria**
- [ ] <one observable behaviour per line, with concrete values where the source gives them>
- [ ] <failure and edge behaviour, one per line>

**Design** (UI tickets with a design only; see Designs)
```

### Open questions / assumptions
- ...
```

## Ticket content rules

- **Lint, tests and build are assumed** on every ticket: never list them. A specific behaviour that new tests must cover is written as behaviour.
- **Changes** lists what the ticket changes, concretely, so a reviewer can diff it against the PR.
- **Acceptance criteria** are observable behaviours, written from the outside (what a caller, a user or the next system sees), not implementation steps. Concrete where the source supports it ("returns 409 when the consent already exists"), abstract enough that whoever builds and verifies the ticket can choose how to test it. Do not prescribe test tools, environments or test types.
- Cover failure paths, not only the happy one: errors, invalid input, authorization, empty and missing data.
- If the ticket is behind a feature flag, say what happens with it off and on. If it migrates data, say what must hold for existing data. For UI, say what the user sees in each state (empty, error, loading, no permission).
- Use "Backend" for any ticket deployed via service-charts.
- Don't invent criteria the source doesn't support; put doubts in Open questions.

## Don't

- Don't create, edit, link or transition anything in the tracker before explicit approval to create.
- Don't assign tickets to individuals; only the team (when the tracker has one).
- Don't pad with generic boilerplate in Details; if the source has no implementation detail, say "to be refined" and list what needs deciding.
