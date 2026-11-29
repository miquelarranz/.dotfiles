---
name: tracker-linear
description: Linear tracker, via the Linear MCP server - fetch issues, look things up, move an issue to In Progress, In Review or Done (never backwards) assigning it to the user, and create issues from a design doc or plan. Use only when ~/.claude/machine.json names tracker-linear, when the orchestrator needs a ticket or its engine output has a `ticket` entry, or when the user asks to turn a document into Linear tickets.
---

# Tracker: Linear

Implements the tracker operations in `~/.claude/skills/orchestrate/trackers.md`.

**Setup.** Tools: the Linear MCP server (`mcp__linear__*`, added with `claude mcp add --transport http --scope user linear https://mcp.linear.app/mcp`); load them with ToolSearch if they are deferred. If they are missing or need authentication, tell the user to run `/mcp` and log in to Linear, and stop. The default team is `tracker.team` in `~/.claude/machine.json` (a team key such as `ENG`); if it is not set and the workspace has several teams, ask once. Keys look like `ENG-123`; never sync `NOTICKET-*`.

**Statuses.** Linear statuses belong to a team and have a type: `backlog`, `unstarted`, `started`, `completed`, `canceled`. List them once per team with `list_issue_statuses` and map by name first, then by type:
- `none` ← any `backlog` or `unstarted` status
- `in_progress` → "In Progress", else the first `started` status that is not a review status
- `in_review` → "In Review", else "Code Review", else any `started` status with "review" in its name
- `done` → "Done", else the first `completed` status

Order: none < in_progress < in_review < done; `canceled` counts as past `done` (never touch a canceled issue, tell the user).

## fetch

`get_issue` per key or URL; `list_issues` when the user gave a filter (project, label, cycle, assignee). Return identifier as key, title, description (acceptance criteria are usually a checklist in it), URL, parent, labels, project, assignee, status mapped as above, and relations (blocks / blocked by) when the tool returns them; otherwise read "Blocked by ENG-12" style lines in the description.

## lookup

`get_issue` again with `list_comments`, the parent issue, sibling sub-issues (`list_issues` by parent), the project (`get_project`) and any Linear document it links (`get_document`). Ask the user only what these cannot answer.

## move

Input: `{key, to, assign}`; `to` is `in_progress`, `in_review` or `done`.

1. `get_issue`: current status, assignee and team.
2. **Never backwards.** If the issue is already at or past the target (Linear's GitHub integration may have moved it when the PR opened or merged), skip the update but still record it (step 4).
3. **Update** with `update_issue`: set the status to the mapped one. When `assign` is true and the issue is unassigned, also set the assignee to the user (`me`; if the tool does not accept that, find the user once with `get_user`/`list_users` and reuse the id). If it is assigned to someone else, do not take it over: tell the user and carry on.
4. **Record the result** so the engine stops asking:
   - success or already there: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> <to>`
   - could not be done: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> failed:<to>` and tell the user in one line why (the team's statuses are the useful detail).

A failed update never stops the run.

## create (from a design doc or a plan)

1. Read the document. Split it into tickets that each fit one PR (or one PR per repo), with: title (`[repo] short imperative`, the repo prefix when it is clear), description (context, what to change, acceptance criteria as a checklist, out of scope), parent (an epic-like parent issue or a project when the doc is large), and dependencies.
2. **Show the list and wait for the user's OK** before creating anything: `# | title | repo | depends on | parent`.
3. Create them with `create_issue` in the team (parents first, so children can reference them), in the default backlog status. Set relations if the tool supports it; otherwise add "Blocked by ENG-12" lines to the description.
4. Reply with a table of the new keys and URLs. They can go straight to `/orchestrate ENG-1 ENG-2 ...`.
