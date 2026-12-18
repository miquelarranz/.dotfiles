# 0001: Single app, Postgres on Fly

Status: accepted ({{date}})

{{Name}} is one Astro SSR app with one Postgres database, both on Fly. Pages, API routes and admin live in the same process; there is no separate backend or queue.

Considered: a split frontend and API (more moving parts), and a managed database outside Fly (extra vendor, extra latency).

Consequence: one `Dockerfile`, one deploy, migrations as the release command. Off-Fly backups are deliberately skipped.
