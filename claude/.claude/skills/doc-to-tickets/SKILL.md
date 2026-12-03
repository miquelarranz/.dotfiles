---
name: doc-to-tickets
description: Turn a source (Notion page or section, Confluence page, local file, pasted text) into a PROPOSAL for an epic plus tickets, with dependencies and blockers, in the ticket tracker this machine uses. Never creates anything in the tracker without explicit approval. Use when the user runs /doc-to-tickets or asks to break a doc into an epic and tickets.
---

# Doc to tickets

Input: a source: a Notion URL/page (or a named section of it), a Confluence page, a local file or pasted text. If the source is ambiguous (which section? which scope?), ask one short question; otherwise go.

Output: a **proposal only**. Nothing is created in the tracker until the user explicitly approves it (step 6). Approval of the proposal is not approval to create; ask separately and wait for a clear yes.

## Defaults

- Tracker: `tracker.skill` in `~/.claude/machine.json` (`tracker-jira`, `tracker-linear` or `tracker-none`; no file means `tracker-none`). Its **create** section says how tickets, epic/parent, team, project and dependencies are made on that tracker. Team and project come from `tracker.team` / `tracker.project` in the same file; never hard-code them.
- Source tools: whatever reads the source on this machine (Notion MCP `notion-fetch`, Confluence through the tracker skill's lookup, or a file). Load deferred tools with ToolSearch.
- `tracker-none` (or a tracker whose **create** is unavailable): stop after the proposal; the user files the tickets by hand.

## Steps

1. **Read the source** fully (`notion-fetch`; for a section, only that section, but read enough around it to understand context). Pull out goal, scope, requirements, decisions, open questions, non-goals.
2. **Ground it in code** where useful: find the repos/files/functions the work touches (`rg`, `ast-grep`, Sourcegraph/GitHub search) so the implementation notes cite real paths. Only reference what you verified exists. Do not read more code than needed.
3. **Slice into tickets.** Each ticket is a shippable, reviewable unit (roughly one PR). Prefer vertical slices over "all backend, then all frontend". Split when a unit has a different owner area, a different risk, or can ship behind a flag independently. Don't pad: few well-scoped tickets beat many tiny ones. Mark each ticket as **Backend**, **Frontend**, **Infra/Config** or **Docs/Other**.
4. **Map dependencies.** For each ticket, list `blocked by` / `blocks` with the proposal's local IDs (T1, T2…), and say why in a few words. Flag what can run in parallel and the critical path. Call out external blockers (other teams, design, pending decisions).
5. **Present the proposal** (format below) in the terminal. Include open questions and assumptions you made. Then stop and ask: "Approve, or what should change?" Iterate on feedback until the user approves.
6. **Only after explicit approval to create**: follow the tracker skill's **create** (epic or parent first, then the tickets under it, then the dependency links). Report the keys and URLs. If a field (team, parent) can't be set, say so rather than silently dropping it.

## Proposal format

```
## Epic: <title>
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

**Acceptance criteria**
- [ ] ...specific, verifiable behaviours for this ticket...
- [ ] Linter passes (`make lint` / repo equivalent)
- [ ] Tests added/updated and passing (`make test` / repo equivalent), including tests that cover the new code introduced by this ticket
- [ ] (Frontend only) Manually validated by the assignee: <the concrete flow/states to check in the browser>
- [ ] Happy path and failure paths covered (errors, invalid input, edge cases): <the concrete ones for this ticket>
- [ ] (If flagged) Tested with the feature flag off and on
- [ ] (If it has a migration) Migration run locally, no issues
- [ ] (Backend only, if this machine has the `engineering:ephemeral-envs` skill) Tested on an ephemeral env (`tf env dev`, or `tf env deploy` with the PR's `dev-<hash>` image): <the concrete scenario to verify>
```

### Open questions / assumptions
- ...
```

## Acceptance criteria rules

- Every ticket: ticket-specific, verifiable criteria first, then the standard ones.
- **Standard on every ticket**: linter passes; tests added/updated and passing. Use the repo's real commands (check the Makefile / `package.json`; for frontend tickets say lint + typecheck + tests).
- **Backend tickets additionally**: where the `engineering:ephemeral-envs` skill exists, tested on an ephemeral environment, with the concrete scenario to exercise spelled out, not just "tested on ephemeral"; elsewhere, tested against a running instance with the concrete scenario spelled out. Use the term "Backend" for any ticket deployed via service-charts.
- **Frontend tickets additionally**: manual validation of the change by whoever executes the ticket (also when they work with agents; an agent's passing tests don't replace it). Spell out the flows and states to check (happy path, empty/error/loading states, permissions, responsive/a11y basics where relevant). This is a requirement written into the ticket, not a step the skill performs.
- **Failure paths on every ticket**: not just the happy path. Name the concrete errors, invalid inputs and corner cases for that ticket. Keep this domain-generic.
- **Feature flag (conditional)**: if the ticket adds, changes or is gated by a feature flag, require testing with the flag off and on.
- **Migration (conditional)**: if the ticket includes a DB migration, require running it locally and checking for issues.
- **New code needs new tests**, not just a green existing suite: say which behaviours the new tests must cover.
- Don't invent criteria the source doesn't support; put doubts in Open questions.

## Don't

- Don't create, edit, link or transition anything in the tracker before explicit approval to create.
- Don't assign tickets to individuals; only the team (when the tracker has one).
- Don't pad with generic boilerplate in Details; if the source has no implementation detail, say "to be refined" and list what needs deciding.
