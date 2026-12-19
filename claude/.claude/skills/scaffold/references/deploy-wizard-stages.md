# Deploy wizard stages

Generate `scripts/deploy-wizard.sh` with the `wizard` skill. It is a human-driven bash wizard: clear screen per stage, progress counter, answers remembered in `.env`, safe to stop and re-run. Stages for `web-app`, in order (Brew's wizard is the reference):

1. **Check your tools**: `fly`, `gh`, `openssl`, `pnpm`, `curl` present; log in to Fly and GitHub if needed.
2. **Room on the Postgres cluster**: `fly mpg list`; open the cluster and check storage and connection limits.
3. **Database and role**: create the role and database (owner is the role); capture the connection host.
4. **Fly app**: confirm, then `fly apps create <app> --org <org>`.
5. **Secrets**: `DATABASE_URL` and any app secrets (`openssl rand -hex 32` for random ones), set with `fly secrets import`, never echoed or written to the repo.
6. **First deploy**: `fly deploy`; on failure point at `fly logs` (a missing variable is named there). Show `fly ips list`.
7. **Domain and certificate**: the procedure in `fly-and-domain.md`, including DNS creation and verification.
8. **CI token**: `fly tokens create deploy`, set as GitHub secret `FLY_API_TOKEN` through `gh secret set`.
9. **Acceptance**: `curl` the `/health` over https and check http redirects.

Org, cluster name and parent domain are asked once or read from `~/.claude/machine.json`, never baked in. The wizard keeps a list of anything it skipped (for example `gh` not logged in) and prints it at the end.

## Monorepo stages

For `type: monorepo` use the same stages with these differences:

- **Migrations**: no separate step. They run as the Fly `release_command` in `fly.toml` on every deploy; a failing one aborts the deploy and the old version keeps serving. Stage 6 points at `fly logs` for the release command output first.
- **Web build**: the Docker image builds `apps/web` and the API serves it, so there is one Fly app and one domain.
- **Secrets** (stage 5): `DATABASE_URL`, plus any secret the `mcp` package needs when chosen (it ships without auth; do not expose `/mcp` publicly until auth is added, see `docs/architecture.md`).
- **Acceptance** (stage 9): also `curl` `/health` and one API route (`/notes`) over https.
- **Lockfile**: remind the user to commit `pnpm-lock.yaml` before the first deploy (the Dockerfile and CI install with `--frozen-lockfile`).
