---
name: doc-to-tickets
description: Turn a source (Notion page or section, Confluence page, local file, pasted text) into a PROPOSAL for a project plus tickets, with dependencies and blockers, in the ticket tracker this machine uses. Never creates anything in the tracker without explicit approval. Use when the user runs /doc-to-tickets or asks to break a doc into a project and tickets.
---

# Doc to tickets

Input: a source: a Notion URL/page (or a named section of it), a Confluence page, a local file or pasted text. If the source is ambiguous (which section? which scope?), ask one short question; otherwise go.

Output: a **proposal only**. Nothing is created in the tracker until the user explicitly approves it (step 6). Approval of the proposal is not approval to create; ask separately and wait for a clear yes.

## Defaults

- Tracker: `tracker.skill` in `~/.claude/machine.json` (`tracker-jira`, `tracker-linear` or `tracker-none`; no file means `tracker-none`). Its **create** section says how tickets, project, team, project and dependencies are made on that tracker. Team and project come from `tracker.team` / `tracker.project` in the same file; never hard-code them.
- Source tools: whatever reads the source on this machine (Notion MCP `notion-fetch`, Confluence through the tracker skill's lookup, or a file). Load deferred tools with ToolSearch.
- `tracker-none` (or a tracker whose **create** is unavailable): stop after the proposal; the user files the tickets by hand.

## Steps

1. **Read the source** fully (`notion-fetch`; for a section, only that section, but read enough around it to understand context). Pull out goal, scope, requirements, decisions, open questions, non-goals.
2. **Ground it in code** where useful: find the repos/files/functions the work touches (`rg`, `ast-grep`, Sourcegraph/GitHub search) so the implementation notes cite real paths. Only reference what you verified exists. Do not read more code than needed.
3. **Slice into tickets.** Each ticket is a shippable, reviewable unit (roughly one PR). Prefer vertical slices over "all backend, then all frontend". Split when a unit has a different owner area, a different risk, or can ship behind a flag independently. Don't pad: few well-scoped tickets beat many tiny ones. Mark each ticket as **Backend**, **Frontend**, **Infra/Config** or **Docs/Other**.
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
- [ ] <one observable behaviour per line, with concrete values: input and expected status/result>

**To verify**
(What a validator must exercise on the running change. Tag each line with its kind, name the concrete input and expected result, and include failure paths.)
- [api] `POST /accounts/{id}/consents` with a valid body -> 201, `status: subscribed`
- [api] same call without a token -> 401; another account's id -> 403/404
- [mcp] tool `<name>` called with <input> -> <expected>
- [migration] applies on an empty DB, rolls back, applies again
- [consumer] publishing <event> causes <side effect>; a duplicate event is ignored
- [frontend] <flow/state> at <page>: <what must be visible>; compare before/after
- [flag] with `<flag>` off: <behaviour>; on: <behaviour>
```

### Open questions / assumptions
- ...
```

## Ticket content rules

- **Lint, tests and build are assumed** on every ticket: never list them. The one exception is a specific behaviour that new tests must cover, which goes in Acceptance criteria as behaviour, not as "tests pass".
- **Changes** lists what the ticket changes, concretely, so the reviewer and the validator can diff it against the PR.
- **Acceptance criteria** are observable behaviours with concrete values. Not "works", but "returns 409 when the consent already exists".
- **To verify** is what the validator exercises on the running change, one tagged line each: `[api]`, `[mcp]`, `[migration]`, `[consumer]`, `[frontend]`, `[flag]`. Each names the input and the expected result. Write it so the scenarios can be inferred from the ticket alone: no "test the endpoint" without saying what to send and expect.
- **Failure paths on every ticket**: name the concrete errors, invalid inputs, authorization cases and corner cases, not only the happy path.
- **`[flag]`**: required when the ticket adds, changes or is gated by a feature flag (off and on).
- **`[migration]`**: required when the ticket includes a DB migration.
- **`[frontend]`**: name the page, the state (empty, error, loading, permissions) and what must be visible. The validator compares before and after.
- Use "Backend" for any ticket deployed via service-charts.
- Don't invent criteria the source doesn't support; put doubts in Open questions.

## Don't

- Don't create, edit, link or transition anything in the tracker before explicit approval to create.
- Don't assign tickets to individuals; only the team (when the tracker has one).
- Don't pad with generic boilerplate in Details; if the source has no implementation detail, say "to be refined" and list what needs deciding.
