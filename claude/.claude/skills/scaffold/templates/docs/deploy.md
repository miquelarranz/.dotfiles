# Deploy

{{Name}} runs on Fly.io as one app (`{{app}}`, region `ams`) at `https://{{domain}}`. `fly.toml` is the only Fly-specific file. The database is {{database sentence}}.

## How a deploy happens

A merge to `main` runs the `deploy` job in `.github/workflows/ci.yml`. It has `needs: check`, so it runs only after every check passes, and never on pull requests. It runs `flyctl deploy --remote-only`.

`fly.toml` sets a release command (`src/server/migrate.ts`). It runs in a temporary Machine before the new version replaces the old one. If the migration fails, the deploy aborts and the old version keeps serving. The new Machine must also pass `GET /health` before it takes traffic.

## One-time setup

Run `scripts/deploy-wizard.sh`. It walks through, in order:

1. Check the tools and log in (`fly`, `gh`).
2. Create the database and role.
3. Create the app (`fly apps create {{app}}`).
4. Set the secrets. Never put them in the repo or `fly.toml`.
5. First deploy (`fly deploy`).
6. Domain: `fly certs add {{domain}} -a {{app}}`, create the DNS records it prints at the DNS provider, and wait for the certificate. The domain is live only when `fly certs check {{domain}} -a {{app}}` says the certificate is issued.
7. CI token: `fly tokens create deploy -a {{app}}`, saved as the GitHub secret `FLY_API_TOKEN`.

## Acceptance checks

- `curl -i https://{{domain}}/health` returns 200.
- `curl -i http://{{domain}}/health` redirects to `https://`.
- `git grep` finds no secret in the repo, and `fly.toml` holds only non-secret values.

## Rollback

A failed migration or health check leaves the running version up. After a bad release: `fly releases -a {{app}} --image`, then `fly deploy --image <last good image>`. Migrations are not rolled back; write a forward migration if the schema must change.

## Backups

See [backups.md](backups.md) if it exists. Otherwise Fly's daily backups are the only copy.
