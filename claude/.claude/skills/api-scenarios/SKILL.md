---
name: api-scenarios
description: Run a list of HTTP scenarios against a service (for example one on an ephemeral env) and produce a proof report with a summary table and each request and response. Use to attach API test evidence to a PR.
---

# API scenarios

A script runs the scenarios and writes the report; you only write the scenario file.

The runner is plain HTTP and works against any service. Credentials (`creds run`), `auth_exchange` and the ephemeral-env URL are optional and only used where the machine has them set up (runtime validation with the `ephemeral` backend); without them, put the base URL and headers straight in the scenario file and run the script directly.

```bash
python3 ~/.claude/skills/orchestrate/scripts/orch.py creds run -- \
  python3 ~/.claude/skills/api-scenarios/scripts/run_scenarios.py scenarios.json --out evidence.md \
  --service <service> --commit "$(git rev-parse HEAD)"
```

Exit 0 means every scenario passed, 1 means at least one failed (the report says which). The report's heading is `Validation` (change it with `--title` only if you must). `--env` and `--mode` are accepted but not written into the report, because the env is deleted after the merge. `creds run` injects the stored test credentials as environment variables, so they are never shown to you; the report redacts any secret.

## Scenario file

```json
{
  "base_url": "https://<service>.<env>.internal.<root-domain>",
  "headers": {"Authorization": "Bearer {{env.JWT}}"},
  "auth_exchange": {"url": "https://authapi.<env>.internal.<root-domain>/internal/jwt", "from_env": "API_KEY", "to_env": "JWT"},
  "scenarios": [
    {"name": "append consent, happy path", "method": "POST", "path": "/accounts/{{env.ACCOUNT_ID}}/consents",
     "body": {"channel": "email"},
     "expect": {"status": 201, "json": {"status": "subscribed", "id": "*"}}, "save": {"cid": "id"}},
    {"name": "read it back", "method": "GET", "path": "/accounts/{{env.ACCOUNT_ID}}/consents/{{vars.cid}}",
     "expect": {"status": 200, "json": {"id": "{{vars.cid}}"}}},
    {"name": "no token is rejected", "method": "GET", "path": "/accounts/{{env.ACCOUNT_ID}}/consents", "no_auth": true,
     "expect": {"status": [401, 403]}}
  ]
}
```

- `{{env.NAME}}` reads an environment variable (credentials never go in the file); `{{vars.x}}` is a value saved by an earlier scenario with `save` (`name: dot.path.into.the.json.response`).
- `expect.status` is a number or a list; `expect.json` maps dot paths (`a.b.0.c`) to a value or `"*"` (exists); `expect.contains` is a substring of the body.
- `auth_exchange` swaps the stored long-lived API key for a short-lived JWT inside the script before the first request. If it fails, the run stops with `AUTH EXCHANGE FAILED`.
- `no_auth: true` sends the scenario without the shared headers (to test that a route is protected).

## What to cover

For each added or changed operation: the happy path, each documented error response, authorization (no token; another account's data), and every rule in the ticket's acceptance criteria. Keep the order meaningful (create, then read back), and keep it to about 15 scenarios. Build the base URL as the `engineering:ephemeral-envs` skill describes (internal service URL: needs VPN).

## Attaching the proof

The report is a `## Validation` section for the PR **description**: a one-line summary, a table of the scenarios, and the requests and responses folded under "Requests and responses". Write it in with:

```bash
python3 ~/.claude/skills/api-scenarios/scripts/set_pr_section.py <pr-number> evidence.md
```

- It **replaces** the section if an earlier round already added one, and leaves the rest of the description (the template, the ticket link) untouched, so the PR does not grow with every round.
- It also **deletes validation comments** your account posted earlier (anything carrying the validation marker), so old comments do not pile up. `--keep-comments` leaves them.
- `--comment` is the alternative: keep exactly one validation comment, edited in place on every round, and leave the description alone. Use it only if the user asks for comments instead of the description.

Keep `evidence.md` outside the repo. Only scenarios run on the deployed service belong in it: no linter, unit tests or build results.
