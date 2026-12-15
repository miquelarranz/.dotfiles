# Backend verification

Covers the kinds `api`, `mcp`, `consumer`, `migration` and `flag`.

## api: HTTP endpoints

1. Get the service running (below). Work out the base URL (ephemeral: see `engineering:ephemeral-envs`; local: the repo's CLAUDE.md or Makefile).
2. Write a scenario file for the `api-scenarios` skill from the checks you derived for the `api` kind: happy path, each error, authorization (no token rejected; another account's data unreachable), each rule in the ticket, one regression case. Run it with the runner as that skill describes (through `creds run` when that exists).
3. The report is the evidence.

## mcp: MCP tools

An MCP tool is an API call with a different transport. Use the same runner: `POST <base>/mcp`, headers `Accept: application/json, text/event-stream` and the auth header, body a JSON-RPC request:

```json
{"name": "list contacts", "method": "POST", "path": "/mcp",
 "body": {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
          "params": {"name": "contacts-list_contacts", "arguments": {}}},
 "expect": {"status": 200, "json": {"result.structuredContent": "*"}}}
```

The runner reads the last `data:` line of the streamed reply. Tool names carry a service prefix: confirm with a `tools/list` call first. The stateless endpoint, headers and tool-name prefix are in `test-mcp` step 3. Under the orchestrator take the token from `creds run` and `auth_exchange` and skip `test-mcp` step 2, which asks the user; in a plain session follow step 2. Failure paths: unknown tool, invalid arguments, no token, another account.

## flag

Run the checks it modifies twice: flag off first, then on. **Local:** set the flag as the repo documents. **Ephemeral, client-side flag** (read only by frontend code): override it in Typortal, see `frontend.md` section 5. **Ephemeral, server-side flag** (a backend service evaluates it, or you cannot tell): Typortal cannot change it, so ask the user (needs_user) to set it for the test account, say which flag and value, and continue when they confirm; repeat for the other value. Report both results side by side.

## consumer: events, jobs, queues (local)

Start the service and its dependencies as the repo's CLAUDE.md says (for example `make up-deps` then the service's run target). Trigger the behaviour as the acceptance criteria describe it (publish the event, call the job), then check the side effects: database rows, outgoing calls, log lines. Always include: a duplicate or replayed event, and a malformed one. Stop everything you started.

## migration (local only)

Follow the repo's CLAUDE.md. Apply on an empty database, roll back one step, apply again, and say if the repo has no down migration. Never run a migration on an ephemeral env.

## Getting the service running

- **Ephemeral** (backend with a chart): use `engineering:ephemeral-envs` for the commands; always pass the env explicitly. Dev mode first (`tf env dev`, at most 5 minutes), then the PR's `dev-<hash>` image. Under the orchestrator the validator already owns this flow: follow its "Runtime validation" section for creating, reusing and never deleting envs.
- **Local**: find out how to run the app in this order, and stop at the first source that answers:
  1. **`docs/verify.md` in the repo** (the repo's own verification instructions: services, env vars, migrate/start/health/stop commands, how to authenticate in a test, what cannot be checked). Follow it.
  2. The repo's `CLAUDE.md`, then its README and `docs/` (for example a local-development page), and the Makefile or package scripts.
  3. The machine's `verify.notes` file (quirks of this machine: VPN, ports to avoid, which Chrome profile is logged in). It adds to 1 and 2, it does not replace them.

  Use private resources so parallel validators never collide: your own containers (unique name, free port) and env vars exported in the shell, never a committed or shared `.env`. If the app needs secrets or services the machine does not have, that check is **not verified**, with the reason.
  If the repo has no `docs/verify.md` and you worked out how to run it, put a draft of one in your findings (use `~/dotfiles/docs/verify.template.md`, or `~/.claude/verify.template.md` if present) so the user can add it to the repo. Do not commit it yourself.
