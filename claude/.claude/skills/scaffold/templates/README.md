# {{Name}}

{{One or two sentences: what it is, who it is for, what makes it different.}}

<!-- Screenshots go here once the UI exists: a small table for phone, then desktop images.
     Take them from demo data, store them in docs/screenshots, and say in one line how they were made.

| Phone | Phone |
|---|---|
| ![Home on a phone](docs/screenshots/phone-home.png) | ![Detail on a phone](docs/screenshots/phone-detail.png) |

![Home on desktop](docs/screenshots/desktop-home.png)
-->

## Features

- {{Feature, written as what the user can do.}}

## Quick start

Needs Node 26, pnpm 9 and Docker (for Postgres).

```sh
pnpm install
cp .env.example .env
docker compose up -d postgres
pnpm db:migrate
pnpm dev                 # http://localhost:4321, health at /health
```

Checks: `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`.

## Layout

`src/pages` (routes), `src/server` (handlers, services, store), `drizzle` (SQL migrations), `docs` (documentation).

## Documentation

See the [docs index](docs/README.md): architecture, local development, deploy and more.

## Decisions

Technical choices are recorded in [`docs/decisions`](docs/decisions): [single app on Postgres, deployed on Fly](docs/decisions/0001-single-app-postgres-on-fly.md).
