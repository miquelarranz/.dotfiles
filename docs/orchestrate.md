# orchestrate: how it works

Runs a list of tasks (Jira tickets or anything else) in parallel: one git worktree and one tab per task, a **worker** that implements, a **validator** that checks and opens the draft PR, and a thin **orchestrator** that keeps Jira in sync and talks to you. A script (`orch.py`, no LLM) does all the routing, so the LLMs only run when judgement is needed.

## Interactions

```plantuml
@startuml
skinparam shadowing false
skinparam sequenceMessageAlign center
title One task, end to end

actor User
participant "/orchestrate\n(launcher skill)" as L
participant "orchestrator\n(agent)" as O
participant "orch.py\n(engine, no LLM)" as E
participant "worker\n(agent)" as W
participant "validator\n(agent)" as V
database "Jira\n(Atlassian MCP)" as J
participant "GitHub + CI\n(gh, MCP)" as G
participant "Herdr app\n(hc)" as H

User -> L : tickets
L -> E : start
E -> H : open orchestrator tab
H -> O
O -> J : read tickets, links
O -> User : graph OK?
User -> O : yes
O -> E : init, then watch (background)

== launch ==
E -> H : tab + claude --worktree
H -> W
E -> O : jira: in_progress
O -> J : assign + transition  <<tracker skill>>

== implement ==
W -> W : code + tests  <<run-checks>>
W -> G : push branch
W -> E : signal impl_done

== validate ==
E -> H : tab + validator
H -> V
V -> V : checks + diff vs ticket  <<run-checks>>
alt fails
  V -> W : findings (hc send)
  W -> G : fix, push  <<rebase-and-push>>
  W -> E : impl_done (next round, max 3)
else passes
  V -> G : open draft PR  <<create-pr>>
  V -> E : signal pr_open
end

== review and CI (script polls every 60s) ==
loop
  E -> G : PR + CI state
  opt CI failed
    E -> W : failing log (hc send)
  end
end
User -> G : mark ready, review, merge
E -> O : jira: in_review, then done
O -> J : transition  <<tracker skill>>
E -> H : close tabs, remove worktree
E -> O : stuck / errors / finished
O -> User : escalate, final cost
@enduml
```

## Who uses what

```plantuml
@startuml
skinparam shadowing false
left to right direction

package "Agents" {
  [orchestrator] as O
  [worker] as W
  [validator] as V
}
[orch.py engine] as E

package "Skills" {
  [tracker skill] as S1
  [run-checks] as S2
  [rebase-and-push] as S3
  [create-pr] as S4
  [github-workflow] as S5
}

cloud "External" {
  [Jira] as J
  [GitHub + CI] as G
  [Herdr app (hc)] as H
}

O --> S1
W --> S2
V --> S2
W --> S3
V --> S3
V --> S4
W --> S5
V --> S5
S1 --> J
S4 --> G
S3 --> G

E --> H : launch, label, send, tabs
E --> G : PR + CI state, retarget
O --> E : init, watch, retry
W --> E : signal
V --> E : signal
@enduml
```

## Agents (`~/.claude/agents/`)

| Agent | Responsible for | Never |
|---|---|---|
| **orchestrator** | Turns the request into a dependency graph, asks you to confirm it, starts the engine, does the Jira calls the engine asks for, escalates stuck or broken tasks to you, reports the final cost. When a ticket or dependency is ambiguous it checks the Atlassian connector (ticket, comments, linked issues, epic, Confluence) before asking you. | Implement, test, review, merge, force-push. |
| **worker** | Implements one ticket in its own worktree, test-first; runs the checks; commits and pushes; signals `impl_done`; fixes findings and CI failures when woken. | Open PRs, plain `--force`, ask the human. |
| **validator** | Fresh eyes on the same worktree: clean and pushed, up to date with the base, conventions, project checks, diff against the ticket. Opens the **draft PR** on a pass, or sends findings to the worker. | Edit files, merge, mark ready. It always also runs new migrations locally and tests API changes on an ephemeral env (dev mode first, falling back to the PR's `dev-<hash>` image), writing a `## Validation` section (scenarios, requests, responses) into the PR description. |

## Engine (`orch.py`, no LLM)

Launches sessions, reads their labels, polls PRs and CI every 60s, wakes workers with failing logs, runs the 3-round budget (then `stuck`), retargets and rebases stacked children after a parent merges, rebases any idle open PR that fell behind its base (clean rebases only, checked every 5 min), cleans up completed tasks, sums token cost. It only returns to the orchestrator for Jira changes and escalations.

## Skills

| Skill | What it does |
|---|---|
| `orchestrate` | Launcher you type. Opens the orchestrator agent in its own tab. |
| `run-checks` | Detects Go or TypeScript and runs lint, typecheck, tests and build (prefers `make test-unit`, uses the lockfile's package manager); prints only what failed. |
| `rebase-and-push` | The safe way to rebase a task branch onto its base or after its parent merged, and push with `--force-with-lease` pinned to what was fetched. |
| `api-scenarios` | Runs a list of HTTP scenarios against a service and writes the proof report (summary table, then each request and response, secrets redacted). |
| `review-comments` | How a worker handles Claude's CI review comments: fix what is right, answer each inline comment once on the user's behalf (marked as automated, refuses people's comments), then signal. |
| `tracker-jira`, `tracker-linear`, `tracker-none` | The tracker skill named in `~/.claude/machine.json`: fetches tickets, assigns the ticket to you and moves it to In Progress, In Review or Done, never backwards. |
| `create-pr` | Existing. Opens the draft PR with the ticket link. |
| `engineering:github-workflow` | Existing. Branch, commit and PR naming. |

## Repos

Start `/orchestrate` from the folder that holds your repos (for example `~/code`). The orchestrator infers each ticket's repos from its title prefix, labels, description and links (and asks only if it cannot tell). A ticket that touches several repos becomes one task per repo, each with its own worktree, tab and PR; the Jira ticket moves to In Review or Done only when all of them do.

The worker and the validator both stay open until the task is completed: the validator is woken for each re-validation round (it re-runs everything and confirms its earlier findings are fixed), and cleanup closes both.

## Claude's CI review

On a ready PR the engine polls for comments from the review bot and wakes the worker with them: it fixes what is right and answers each comment once on the user's behalf, at most 2 rounds per PR. People's comments are never acted on, only reported to the user, and so are new comments after the 2 rounds.

## Task life

`pending` → `implementing` → `validating` → `pr_open` (draft) → `in_review` (you mark it ready) → `merged` → `completed` (Jira Done, worktree and tabs removed). Rejections and CI failures loop back to `implementing`; after 3 rounds the task is `stuck` and the orchestrator asks you.

## Friction log

Each run keeps `events.jsonl` next to its `state.json`. It is only ever appended to, so a retry (which resets the round count and the sent notices) does not erase the past. One JSON object per line:

```json
{"at": "2026-01-05T10:20:00Z", "task": "AB-1", "type": "retry", "code": "rejected", "reason": "...", "status": "implementing", "round": 1}
```

| `type` | When | `code` |
|---|---|---|
| `needs_user` | a question, missing credentials, a blocked or stuck task, someone's review comments, a closed PR, anything only you can clean up, and whatever the orchestrator logs with `orch.py asked` | the notice code (`needs-user-*`, `stuck-*`...), or `orchestrator` |
| `stall` | a task stopped making progress (once per stall, not per repeated notice), a lost brief or a session that is gone | `stalled`, `brief-lost`, `worker-gone`... |
| `retry` | a validator rejection, failed CI, `orch.py retry` or `revalidate` | `rejected`, `ci`, `command`, `revalidate` |
| `problem` | every other notice (conflicts, failed pushes, engine errors) | the notice code |

Count with, for example, `jq -r .type events.jsonl | sort | uniq -c`. A run started before the log existed gets it from its next event on.

## Run history

`~/.local/state/orchestrate/history.jsonl` holds one row per run, to see how the setup changes over time. It stays on this machine: it names your runs and holds your notes, so it never goes into a repo.

The engine adds the row when a run finishes. `orch.py history` prints the table, `orch.py history backfill` adds the runs that are not in it yet (unfinished ones are marked so; a run being watched is skipped), and `orch.py note <run-id> "what annoyed me"` adds your one-line note (an empty text clears it). Past run state is only read.

| Column | From |
|---|---|
| cost: total, worker, validator, orchestrator | session transcripts, by the agent each session ran as, subagents included. Tokens per model are stored; dollars need `prices.json` |
| validation rounds | the verdicts in the validators' transcripts (the state's `round` is reset by a retry) |
| friction: needs_user, stall, retry, problem | the friction log |
| fixes after the PR opened | GitHub: commits of the PR written after it was opened, merges not counted |

`/scorecard` (`orch.py scorecard`) shows it at a glance and changes nothing: the runs in progress with their `status` table, whether cost and friction per task are going up or down, and the last 10 runs. The trend compares the last 5 finished runs with the 5 before (fewer when there are fewer); a change within 10% is `steady`, and unknown values are left out. A run is in progress when it is unfinished and either watched or changed in the last 24 hours.

A value that cannot be recovered is `unknown`, never 0: transcripts Claude Code has already deleted (after 30 days by default), runs older than the friction log, a repo or PR that cannot be read. `backfill --refresh` rebuilds every row and keeps your notes and whatever was known before. Commits amended after the PR opened keep their first date and are not counted.

## Files

- Agents: `~/dotfiles/claude/.claude/agents/`
- Skills: `~/dotfiles/claude/.claude/skills/{orchestrate,run-checks,rebase-and-push,tracker-*}/`
- Engine: `.../orchestrate/scripts/orch.py` (state in the repo's `.git/orchestrate2/`)
- Cost: `orch.py cost`; dollars appear once `orchestrate/prices.json` has your rates.
