# Verifying changes

How to run this app for real, so a change can be proved to work. Written for an agent or a person on a machine with only Docker and Node (adapt the tools to the stack). Keep it short and exact; test every command once.

## Services

<Backing services and how to start each on a private port and container name, for example Postgres:>

```sh
docker run -d --rm --name <app>-verify-<KEY> -e POSTGRES_USER=... -e POSTGRES_PASSWORD=... -e POSTGRES_DB=... -p <PORT>:5432 postgres:16
```

## Environment

<Env vars to export in the shell (never a committed .env). Say which can be dummy values and which need real secrets.>

## Run

1. Install: `<command>`
2. Migrate (apply on an empty database; say how to roll back one step, or that there is no down migration): `<command>`
3. Start in the background: `<command>`
4. Health check: `<command>` (expected: `<response>`)

## Authenticate in a test

<How to get a valid credential without a real login, for example a token created by a script. How to get a second user for "another account's data" checks.>

## Run the UI

<Dev server command and ports; what it proxies to; the "before" state: second worktree on the base branch, another port.>

## Cannot be verified here

<Flows that need real credentials or services (for example a third-party sign-in). Say what to report: "not verified: needs X".>

## Stop and clean up

<Stop only what you started, by pid or container name: `docker stop <app>-verify-<KEY>`, kill the pid found with `ss -ltnp | grep :<PORT>`. No `pkill`.>
