# Fly and domain

## fly.toml

The only Fly-specific file. Includes `release_command` (migrations), `strategy = "rolling"`, `force_https`, a `/health` check, and `BASE_URL` in `[env]`. Secrets are never in it. Sizing comes from the scaffold flags (see `decisions.md`).

## Database

New projects use a database and a role on an existing Fly Managed Postgres cluster when there is room, with the role owning only its own database. Check room first (`fly mpg list`, the plan limits). Which cluster and org are per-user facts: ask or read `~/.claude/machine.json`; never write them into this skill.

## Domain (the step that gets forgotten)

`fly certs add <domain> -a <app>` only starts issuance. The domain works when DNS points at Fly and the certificate is issued. The wizard must:

1. Run `fly certs add`, then `fly certs show` and `fly ips list` to read the exact records Fly wants (CNAME to `<app>.fly.dev`, or A and AAAA; the `_acme-challenge` CNAME when issuing before moving traffic).
2. Open the DNS provider's page and list each record to create (type, name, value).
3. After the user confirms, loop on `dig +short` for each record, then on `fly certs check`, until issued. On timeout, say which record is missing.
4. Be re-runnable: if the cert exists and DNS is unverified, start there.

Default is manual record creation. If the provider CLI is logged in (e.g. Netlify), offer to create the records through its API, but only after showing them and getting a yes: a wrong record on a domain that also hosts another site is the expensive mistake.

## CI token

`fly tokens create deploy -a <app>`, stored as the GitHub secret `FLY_API_TOKEN`.

## Rollback

`fly releases -a <app> --image`, then `fly deploy --image <last good image>`. Migrations are forward-only.
