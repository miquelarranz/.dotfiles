---
name: tracker-linear
description: Linear tracker, via the Linear MCP server - fetch issues, look things up, move an issue to In Progress, In Review or Done (never backwards) assigning it to the user, and create an approved project plus tickets. Use only when ~/.claude/machine.json names tracker-linear: when the orchestrator needs a ticket, its engine output has a `ticket` entry, or doc-to-tickets has an approved proposal to create.
---

# Tracker: Linear

Implements the tracker operations in `~/.claude/skills/orchestrate/trackers.md`.

**Setup.** Tools: the Linear MCP server (`mcp__linear__*`, added with `claude mcp add --transport http --scope user linear https://mcp.linear.app/mcp`); load them with ToolSearch if they are deferred. If they are missing or need authentication, tell the user to run `/mcp` and log in to Linear, and stop. The default team is `tracker.team` in `~/.claude/machine.json` (a team key such as `MIQ`); if it is not set and the workspace has several teams, ask once. Keys look like `MIQ-123`; never sync `NOTICKET-*`.

Linear tools take human-readable references (an identifier like `MIQ-12`, a team key or name, `me` for the authenticated user), so there is rarely a need to look up ids first. Paginated lists return a `cursor`: pass it back while `hasNextPage` is true.

**Statuses.** Linear statuses belong to a team and have a type: `backlog`, `unstarted`, `started`, `completed`, `canceled`. List them once per team with `list_issue_statuses` (`team` is required) and map by name first, then by type:
**Tool names vary by MCP version.** The calls named below (`get_issue`, `save_issue`, `list_issue_statuses`) may be called `RetrieveEntities`, `ListIssues` (needs a `view`), `UpdateIssue` or `CreateIssue` on the connected server: look them up with ToolSearch. "In Progress" and "In Review" are both type `started`, so `state: {type: "started"}` cannot pick In Review: pass the status by name, `state: {name: "In Review"}`, with the name mapped as below. If you do not know the team's names, read them once (`RetrieveEntities` on the Team, field `issueStates`). Use `{type: "completed"}` for Done.

**Call shapes on that server** (plain strings are rejected):
- `RetrieveEntities` (`entities:[{type:"Issue", id:"MIQ-12"}]`, `selectByType` for fields such as `title`, `description`, `relations`, `status`, `statusType`, `parentIssue`; there is no `state` or `parent` field to select) takes an identifier and returns the issue's UUID.
- `UpdateIssue` needs `issue:{id:<UUID>}`; an identifier like `MIQ-12` does not work. `state` is `{name}`, `{id}` or `{type}`, `assignee` is `{id}`. Get your own id with `GetCurrentUser`.
- `CreateIssue` takes `team:{key}`, `project:{id}` and `relationships:[{isBlockedBy:<UUID>}]`.

- `none` ← any `backlog` or `unstarted` status
- `in_progress` → "In Progress", else the first `started` status that is not a review status
- `in_review` → "In Review", else "Code Review", else any `started` status with "review" in its name. **If the team has none** (Linear's default workflow has no review status), `in_review` has nowhere to go: leave the issue In Progress, record it as done (step 4 of move) and tell the user once, in one line, that adding an "In Review" status under Settings → Teams → Workflow would make it visible.
- `done` → "Done", else the first `completed` status

Order: none < in_progress < in_review < done; `canceled` and `duplicate` count as past `done` (never touch such an issue, tell the user).
## fetch

`get_issue` per key or URL, with `includeRelations: true` so the blocks / blocked-by links come back; `list_issues` when the user gave a filter (`team`, `project`, `label`, `cycle`, `assignee`, `state`, `query` for keyword search). Return identifier as key, title, description (acceptance criteria are usually a checklist in it), URL, parent (`parentId`), labels, project, assignee, status mapped as above, and the relations. `get_issue` does not include comments (see lookup).

## lookup

`get_issue` again, plus `list_comments` (`issueId`), the project (`get_project`), sibling tickets in it (`list_issues` with `project`; for an old ticket that still has a parent, also the parent and its sub-issues via `parentId`) and any Linear document it links (`get_document`). Ask the user only what these cannot answer.

## move

Input: `{key, to, assign}`; `to` is `in_progress`, `in_review` or `done`.

1. `get_issue` (`fields`: `status`, `statusType`, `assignee`, `team`): current status, assignee and team.
2. **Never backwards.** If the issue is already at or past the target (Linear's GitHub integration may have moved it when the PR opened or merged), skip the update but still record it (step 4).
3. **Update** with `save_issue` (`id`: the key, `state`: the mapped status name). When `assign` is true and the issue is unassigned, also pass `assignee: "me"`. If it is assigned to someone else, do not take it over: tell the user and carry on. Pass only the fields you change.
4. **Record the result** so the engine stops asking:
   - success or already there: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> <to>`
   - could not be done: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> failed:<to>` and tell the user in one line why (the team's statuses are the useful detail).

A failed update never stops the run.

## create (from a design doc or a plan)

Input: an approved proposal (`doc-to-tickets` shows it and waits for the user's explicit OK to create; never create before that). Nothing is created, edited, linked or moved in Linear without that approval.

`save_issue` both creates and updates: omit `id` to create. When creating, `team` is required.

1. **Team and project.** Team: `tracker.team` in `~/.claude/machine.json` (a team key such as `MIQ`), else ask (list them with `list_teams`). Project: `tracker.project` if set (see step 3). Do not assign tickets to individuals.
2. **Avoid duplicates.** Before creating, `list_issues` (`team`, `query` with the title's key words) for each planned ticket. If a matching issue exists, show it to the user instead of creating another.
3. **Project (not epic).** A group of tickets is a Linear project, never a parent issue. Create it with `save_project`: `name`, `summary`, `description`, `addTeams: [team]`, `lead: "me"`. Skip this when `tracker.project` is set or the user names an existing project (`list_projects`); use that one. Tell the user "project", never "epic".
4. **Tickets.** `save_issue` for each, with `project` set to that project and no `parentId`, in the team's default status, parents first (blockers before the tickets they block). Title as proposed; the description holds Summary, Details and the Acceptance criteria checklist exactly as approved, written for people to read (short sentences, one term per concept). Put long implementation notes, file lists and reproduction steps at the end in a collapsible section:

   ```
   >>> Agent notes

   ...

   >>>
   ```

   Add the type (Backend, Frontend, ...) with `labels` only if the team already has a matching label (`list_issue_labels`).
   **Screenshots.** For each screenshot in a ticket's Design block, upload the PNG before creating the ticket: `PrepareFileUpload` (`filename`, `contentType: image/png`, exact `size`), then `curl -X PUT --data-binary @<file>` to `uploadRequest.url` with every returned header, then put the returned `markdown` in the Design block in place of the file name. One file at a time; reuse the markdown when two tickets show the same screen. Read the PNG at the pinned commit (`git -C <design repo> show <sha>:<path> > <scratchpad file>`). If an upload fails, create the ticket with the file name and say so.
5. **Dependencies.** Pass `blockedBy` (an array of keys) when creating a ticket whose blockers already exist, or `blocks` on the blocker. Both are append-only, so a later update never drops existing relations.
6. Reply with a table of the new keys and URLs. If a field (team, project, relation) could not be set, say so; never drop it silently. The keys can go straight to `/orchestrate MIQ-1 MIQ-2 ...`.

## Gotchas

- `save_issue` with `state: "Done"` sometimes does not register. Pass the status type instead: `state: "completed"` works.
- To remove a parent from an issue, pass real JSON `null` for `parentId`, not the string `"null"`.
