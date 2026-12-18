# Local development

Needs Node 26 (`.nvmrc`), pnpm 9 and Docker.

```sh
pnpm install                  # also installs the pre-commit hook
cp .env.example .env
docker compose up -d postgres
pnpm db:migrate
pnpm dev                      # http://localhost:4321
```

Starting without a required variable stops with a message naming it. `.env.example` lists every variable.

Checks, the same as CI: `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`.
