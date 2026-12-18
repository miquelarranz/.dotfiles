# Architecture

One Astro SSR app (Node adapter) serves pages and API routes. Server code is layered `handlers -> services -> store`: handlers do HTTP only, services hold business rules, the store is the only code that touches Postgres (Drizzle).

- **Configuration**: environment variables only, loaded by `src/server/config.ts`. `check-env.ts` runs before `dev` and `start` and names any missing variable.
- **Migrations**: plain SQL in `drizzle/`, applied in name order by `src/server/migrate.ts` and tracked in `schema_migrations`. On Fly they run as the release command.
- **Health**: `GET /health` returns 200, used by the Fly check.
- **Deploy**: `Dockerfile` and `fly.toml` (the only Fly-specific file).
- **CI**: lint, typecheck, migrate, test and build on every PR; gitleaks scans for secrets.
