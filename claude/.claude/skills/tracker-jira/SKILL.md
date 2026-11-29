---
name: tracker-jira
description: Jira tracker for orchestrated work, via the claude.ai Atlassian connector - fetch tickets, look things up, and move a ticket to In Progress, In Review or Done (never backwards) assigning it to the user. Use only when ~/.claude/machine.json names tracker-jira, when the orchestrator needs a ticket or its engine output has a `ticket` entry.
---

# Tracker: Jira

Implements the tracker operations in `~/.claude/skills/orchestrate/trackers.md`.

**Setup.** Tools: the claude.ai Atlassian connector (`mcp__claude_ai_Atlassian_MCP__*`); load them with ToolSearch if they are deferred. `cloudId` is `tracker.site` from `~/.claude/machine.json` (a hostname such as `<company>.atlassian.net`), else the value from `getAccessibleAtlassianResources`. Only real keys (`ABC-123`), never `NOTICKET-*`/`NOJIRA-*`.

## fetch

`getJiraIssue` (`issueIdOrKey`, `cloudId`, `view: "evidence"` to get the links) per key; `searchJiraIssuesUsingJql` when the user gave JQL. Return key, summary as title, description with acceptance criteria, browse URL (`https://<site>/browse/<KEY>`), issue links (blocks / is blocked by), parent, labels and components, assignee and status (To Do → `none`, In Progress → `in_progress`, In Review or Code Review → `in_review`, Done → `done`).

## lookup

Read the ticket again with its comments, linked issues, parent epic and any Confluence page it references: `getJiraIssue`, `listJiraIssueComments`, `searchJiraIssuesUsingJql`, `searchConfluence`, `getConfluenceContent`; for anything else `discover`, then `executeRead`.

## move

Input: `{key, to, assign}`; `to` is `in_progress`, `in_review` or `done`.

1. `getJiraIssue` for the ticket: current status and assignee.
2. **Never backwards.** Status order: To Do < In Progress < In Review < Done. If the ticket is already at or past the target, skip the transition (still record it, step 5).
3. **Assign** (when `assign` is true): get the user's account id once with `atlassianUserInfo` and reuse it. If unassigned or already the user's, set `assignee` with `editJiraIssue` (`fields: {"assignee": "<accountId>"}`). If it is assigned to someone else, do not take it over: tell the user and carry on without assigning.
4. **Transition**: list what the ticket can do now with `executeRead({ name: "listJiraIssueTransitions", cloudId, inputs: { issueIdOrKey } })`. Each transition has its own name and the status it leads to; **match the status it leads to**, case-insensitive, not the transition's name:
   - `in_progress` → "In Progress"
   - `in_review` → "In Review", else "Code Review"
   - `done` → "Done"
   Then `transitionJiraIssue({ cloudId, issueIdOrKey, transitionId })`. If no transition leads there (the workflow may not offer it from the current status), do not guess a different one.
5. **Record the result** so the engine stops asking:
   - success or already there: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> <to>`
   - could not be done: `python3 ~/.claude/skills/orchestrate/scripts/orch.py set-ticket <KEY> failed:<to>` and tell the user in one line why (the available transitions are the useful detail).

A failed transition never stops the run.

## create

Not implemented for Jira: tickets are written in Jira by hand.
