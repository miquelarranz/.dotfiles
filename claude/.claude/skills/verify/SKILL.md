---
name: verify
description: Prove that a change works by exercising it for real, the way the ticket's "To verify" list says, and produce one evidence block for the PR. Picks a strategy per kind of check (api, mcp, migration, consumer, frontend, flag), runs it on the backend this machine has (ephemeral env or local), and reports what was NOT verified instead of skipping silently. Use from the validator, or when the user asks to verify, test or prove a branch or PR.
---

# Verify

Input: the branch (and PR if it exists) plus the ticket's **To verify** lines. Output: one **Validation** block (format below) and a verdict for the caller: `pass`, `fail` (with findings) or `not verified` (with reasons and who must act).

Linter, unit tests, build and diff review are not this skill's job (`run-checks`, `engineering:self-review`). This skill only covers what has to run for real.

## 1. What to verify

Take the ticket's `**To verify**` lines. Each is tagged `[api]`, `[mcp]`, `[migration]`, `[consumer]`, `[frontend]` or `[flag]`.

- **No To verify section** (older tickets): derive the lines from the Acceptance criteria and the diff, say that you derived them, and keep to the same tags. For an HTTP endpoint that means happy path, each documented error, authorization, and one regression case; for anything else, the observable behaviour the ticket names.
- **A line is too vague to run** ("test the endpoint"): do not invent input. Ask (step 4).
- Keep it small: about 15 checks per change. Prefer the ones the ticket calls out.

## 2. Which backend can run it here

Read `verify` in `~/.claude/machine.json` (no file or key: only `local`):

```json
"verify": {
  "backends": ["ephemeral", "local"],
  "notes": "~/.claude/verify-notes.md"
}
```

`notes` is an optional per-machine markdown file with quirks (how to start dependencies, VPN, which browser profile is logged in). Read it if it exists.

| Tag | Backend | How |
|---|---|---|
| `[api]` `[mcp]` | `ephemeral` if available and the repo has a service chart, else `local` | `backend.md` |
| `[consumer]` | `local` | `backend.md` |
| `[migration]` | `local` only, never on an ephemeral env (it runs on shared staging databases) | `backend.md` |
| `[flag]` | same backend as the check it modifies, run once off and once on | `backend.md` |
| `[frontend]` | `ephemeral` (the PR's preview build) | `frontend.md` |

A check whose backend this machine lacks is **not verified**, never skipped quietly. Library and infra changes have no strategy here: say "manual" for them.

## 3. Run, collect evidence

Follow `backend.md` or `frontend.md` for each tag. Always record: what was run, against which environment (kind only, not the name: ephemeral envs are deleted after the merge), the result, and the evidence (request and response, log lines, screenshots).

Never print, store or commit credentials. Use `creds run` where it exists, otherwise ask the user to export them.

## 4. Not verified and questions

Three outcomes besides pass/fail:

- **Not verified**: something outside the code stops you (no VPN, no env, no Docker, no credentials, preview not built). Record what and why. Do not fail the task.
- **Needs the user**: the expected result is not defined, you cannot work out how to test it, or running it would touch shared data. Ask once, short, with what you already tried. Under the orchestrator, the validator uses `orch.py signal needs_user --note "..."` and waits; in a plain session, ask the user directly.
- **Manual**: the user says they will test it themselves. Record it as "manual test needed".

## 5. Evidence block

```
## Validation
<one line: N checked, N passed, N not verified. Environment kind(s).>

| # | Check (from the ticket) | Kind | Result |
|---|---|---|---|
| 1 | POST /consents valid body -> 201 | api | pass |
| 2 | Automation list, empty state | frontend | pass (before/after) |

**Not verified:** <check>: <why>. (omit when empty)

<details><summary>Requests, responses and logs</summary> ... </details>
```

Rules: only things run on the deployed or local service go in it. No lint or unit test results. Failures show the request or step, the expected result and what actually happened. For `[frontend]` rows add the screenshots (see `frontend.md` for where they go). Under the orchestrator put the block in the PR description with `python3 ~/.claude/skills/api-scenarios/scripts/set_pr_section.py <pr> <report.md>` (it replaces the previous round's section); otherwise print it and offer to do that.
