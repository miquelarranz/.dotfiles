---
name: scaffold
description: Scaffold a new personal project to the house standard (tooling, README and docs layout, CI, Fly deploy, deploy wizard), or audit an existing repo against it. Runs only when the user types /scaffold.
disable-model-invocation: true
---

# Scaffold

Creates a new repo that already follows the decisions in `decisions.md`, so none of them is made twice. Also audits existing repos for drift.

Only the `web-fly-postgres` type exists today (Astro SSR + Postgres + Fly). For another type, say so and stop; do not improvise a structure.

## Invocation

- `/scaffold <name>`: new project.
- `/scaffold audit [path]`: compare a repo with the standard, report drift, change nothing.

## New project: steps

1. **Ask only what the defaults cannot answer** (one message, short):
   - What is it, in a sentence or two (goes in README and CLAUDE.md)?
   - Fly app name (default: the name) and domain (default: `<app>.fly.dev`). Read `~/.claude/machine.json` for the DNS provider and parent domain if it names them; never hard-code either.
   - Does it need off-Fly backups? Default **no**. Only if yes, follow `references/optional-backups.md`.
   - Low traffic, so cheap Fly settings (`--cheap`: stop when idle, zero machines minimum)? Default no.
2. **Run the script** from where the repo should live:
   `bash ~/.claude/skills/scaffold/scripts/scaffold.sh <name> [--app A] [--domain D] [--cheap]`
   It copies `templates/`, fills `{{name}}`, `{{app}}`, `{{domain}}` and the Fly sizing, and runs `git init`. It refuses to touch an existing directory.
3. **Fill the prose placeholders** it lists (README intro and features, CLAUDE.md summary, the database sentence in `docs/deploy.md`). Write real text; leave no `{{...}}` behind.
4. **Verify**: `pnpm install`, then `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`. Everything must be green before going on.
5. **Generate the deploy wizard** with the `wizard` skill, as `scripts/deploy-wizard.sh` in the new repo, using the stages in `references/deploy-wizard-stages.md`.
6. **Report**: what was created, what is still manual, and that nothing is committed or pushed.

Never create the GitHub repo, the Fly app or any secret yourself. That is the wizard's job, run by the user.

## Audit

Run `bash ~/.claude/skills/scaffold/scripts/audit.sh <path>` and show its output. Group the drift by area and say which items are mechanical (Node pin, action pins) and which need a decision (README rewrite, ADR renumbering). Fix nothing unless asked.

## Keeping this skill true

When a project improves on the standard, the improvement goes back into `templates/`, `references/` or `decisions.md` in the same session, and the audit script gets the matching check. A standard that only lives in the first project rots.

## Layout

- `decisions.md`: the settled defaults and why.
- `references/`: `docs-and-readme.md`, `fly-and-domain.md`, `deploy-wizard-stages.md`, `optional-backups.md`.
- `templates/`: the real files copied into a new project (a minimal working app with `/health`, config loading, migrations, tests).
- `scripts/`: `scaffold.sh`, `audit.sh`.
