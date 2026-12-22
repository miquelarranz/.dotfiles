---
name: verify
description: Prove that a change works by exercising it for real, against the ticket's acceptance criteria, and produce one evidence block for the PR. Picks a strategy per kind of check (api, mcp, migration, consumer, frontend, flag), runs it on the backend this machine has (ephemeral env or local), and reports what was NOT verified instead of skipping silently. Use from the validator, or when the user asks to verify, test or prove a branch or PR.
---

# Verify

Input: the branch (and PR if it exists) plus the ticket's **Acceptance criteria** (and Changes, if present). Output: one **Validation** block (format below) and a verdict for the caller: `pass`, `fail` (with findings) or `not verified` (with reasons and who must act).

Linter, unit tests, build and diff review are not this skill's job (`run-checks`, `engineering:self-review`). This skill only covers what has to run for real.

## 1. What to verify

The ticket's acceptance criteria are written as plain behaviours, with no test instructions: **you** translate them into checks. Read the criteria, the Changes list if there is one, and the diff, and write down a short list of checks, each with a kind:

- `api`: an HTTP endpoint's behaviour. Happy path, each documented error, authorization (no token rejected, another account's data unreachable), each rule in the criteria, one regression case.
- `mcp`: an MCP tool, same as `api` over a different transport.
- `migration`: the diff adds a migration.
- `consumer`: events, jobs, queues, anything without a route.
- `frontend`: something a user sees or does.
- `flag`: the ticket is gated by a feature flag (run its checks off and on).

Choose the kind from what the criterion and the diff actually touch, not from labels in the ticket. Show the list in your report (criterion -> check -> kind) so the reviewer sees how the ticket was read. Keep it to about 15 checks.

A criterion you cannot turn into a check with concrete input and expected result (it is vague, or the ticket does not say what correct looks like) is not tested by guessing: ask (step 4). If a criterion needs no runtime proof (a pure refactor, a docs change), say so.

## 2. Which backend can run it here

Read `verify` in `~/.claude/machine.json` (no file or key: only `local`):

```json
"verify": {
  "backends": ["ephemeral", "local"],
  "frontend": {"mode": "param", "login": "script"},
  "notes": "~/.claude/verify-notes.md"
}
```

`frontend.mode` is `param` (query-string version, default) or `typortal` (the Typortal Chrome extension selects the build). `frontend.login` is `script` (log in the test account with `scripts/login.mjs`), `manual` (ask the user) or `none` (no login needed). `notes` is an optional per-machine markdown file with quirks (how to start dependencies, VPN, which browser profile is logged in). Read it if it exists.

| Kind | Backend | How |
|---|---|---|
| `api` `mcp` | `ephemeral` if available and the repo has a service chart, else `local` | `backend.md` |
| `consumer` | `local` | `backend.md` |
| `migration` | `local` only, never on an ephemeral env (it runs on shared staging databases) | `backend.md` |
| `flag` | same backend as the check it modifies, run once off and once on. client-side flags via Typortal, server-side ones the user sets (see `frontend.md` §5 and `backend.md`) | `backend.md` |
| `frontend` | `ephemeral` (Typeform admin apps: the PR's preview build on the env's admin URL) or `local` (anything else: run from the branch, no hash) | `frontend.md` |

A check whose backend this machine lacks is **not verified**, never skipped quietly. Library and infra changes have no strategy here: say "manual" for them.

## 3. Run, collect evidence

Follow `backend.md` or `frontend.md` for each kind. Always record: what was run, against which environment (kind only, not the name: ephemeral envs are deleted after the merge), the result, and the evidence (request and response, log lines, screenshots).

Never print, store or commit credentials. Use `creds run` where it exists, otherwise ask the user to export them.

## 4. Not verified and questions

Four outcomes besides pass/fail:

- **Ask first, for the VPN**: if an env URL does not respond, ask the user whether the VPN is up before giving up.
- **Not verified**: something outside the code stops you (no env, no Docker, no credentials, or the user cannot fix the VPN). Record what and why. Do not fail the task.
- **Needs the user**: the expected result is not defined, you cannot work out how to test it, the preview build never appears, or running it would touch shared data. Ask once, short, with what you already tried. Under the orchestrator, the validator uses `orch.py signal needs_user --note "..."` and waits; in a plain session, ask the user directly.
- **Manual**: the user says they will test it themselves. Record it as "manual test needed".

## 5. Evidence block

```
<!-- validation:start -->
## Validation
<one line: N checked, N passed, N not verified. Environment kind(s).>

| # | Check (criterion it proves) | Kind | Result |
|---|---|---|---|
| 1 | Consent is created for a valid request (criterion 1) | api | pass |
| 2 | Empty list shows the empty state (criterion 3) | frontend | pass (before/after) |

**Not verified:** <check>: <why>. (omit when empty)

<details><summary>Requests, responses and logs</summary> ... </details>
<!-- validation:end -->
```

Keep the two `<!-- validation:... -->` markers: `set_pr_section.py` refuses a report without them, and uses them to replace the previous round's section. The `**Not verified:**` line is part of the block and goes into the PR with it.

Rules: `frontend` before/after screenshots sit in a visible table in the section, never inside `<details>` (only requests, responses and logs are collapsed); only things run on the deployed or local service go in it (plus the Not verified line). No lint or unit test results. Failures show the request or step, the expected result and what actually happened. For `frontend` rows add before/after screenshots as `![...](/abs/path.png)`: `set_pr_section.py` uploads them with `gh pr edit --attach`. Under the orchestrator put the block in the PR description with `python3 ~/.claude/skills/api-scenarios/scripts/set_pr_section.py <pr> <report.md>` (it replaces the previous round's section); otherwise print it and offer to do that.
