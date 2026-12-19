# Settled decisions

Defaults for every new project. Do not re-ask them. To change one, change it here and in the `project-template` repo.

| Area | Decision | Why |
|---|---|---|
| Runtime | Node 26 (latest), pnpm 9 via `packageManager`; Docker installs it with `npm install -g` (Node 25+ has no corepack) | Newest by default; audit flags older repos |
| Language | TypeScript strict with `noUncheckedIndexedAccess` | Catches index bugs cheaply |
| Lint and format | Biome only, kebab-case file names enforced | One tool, no config sprawl |
| Pre-commit | `simple-git-hooks` running `pnpm lint && pnpm typecheck` | Fast, no husky |
| Tests | Vitest, written first, failure paths included; Postgres tests on real Postgres in CI | Mocks hid migration bugs |
| App | Astro SSR (Node adapter) on Postgres, Drizzle with plain-SQL migrations | Same stack in Brew, Books |
| Layering | `handlers -> services -> store`; store interface with memory and pg implementations | Testable services, no SQL outside the store |
| Config | Environment variables only, `.env.example` lists them, `check-env.ts` fails fast naming the variable | Clear startup errors |
| Deploy | Fly.io, one `Dockerfile`, `fly.toml` is the only Fly-specific file, migrations as `release_command`, `/health` check | Failed migration keeps the old version serving |
| Fly sizing | `min_machines_running = 1`, 512mb. `--cheap` gives `stop` and 0 for low-traffic apps | No cold start by default |
| CI | `check` job (lint, typecheck, migrate, test, build), then `deploy` job on push to main only, `concurrency: deploy` | Never deploy a red build |
| Secrets | gitleaks on PRs, pushes and weekly (`secret-scan.yml`, `.gitleaks.toml` with Fly and Netlify token rules); never `pull_request_target` | Scan history too |
| Commits | Conventional commits, lowercase description | |
| Docs | README with images, `docs/` index, one topic per page, ADRs in `docs/decisions` | See `references/docs-and-readme.md` |
| Backups | None off-Fly by default; optional on request | Personal apps; Fly's daily backup is enough to start |
| Domain | DNS records are created and verified as part of the wizard, not left manual | A pending cert with no DNS record is silent |
