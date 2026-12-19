---
name: scaffold
description: Scaffold a new personal project to the house standard with the Copier template (web-app or monorepo), then the deploy wizard, or audit an existing repo against the template. Runs only when the user types /scaffold.
disable-model-invocation: true
---

# Scaffold

Creates a new repo that already follows the decisions in `decisions.md`, so none of them is made twice. The files live in the Copier template `gh:miquelarranz/project-template`; this skill only holds the decisions, the questions and the deploy wizard.

## Invocation

- `/scaffold <name>`: new project.
- `/scaffold audit [path]`: report how a repo differs from the template, change nothing.

## Copier must be installed

Run `command -v copier`. If missing, say how to install it and stop (do not install it yourself):

- `pipx install copier`, or
- `uvx copier ...` (no install; use `uvx copier` wherever this skill says `copier`).

Needs Copier 9.4 or newer.

## New project: steps

1. **Ask only what the defaults cannot answer** (one message, short): type (`web-app` default, or `monorepo`; for `monorepo` also whether it needs the `mcp` package); what it is in a sentence (`description`); Fly app name (default: the name) and domain (default `<app>.fly.dev`; read `~/.claude/machine.json` for a DNS provider and parent domain if it names them, never hard-code either); low traffic, so `cheap_fly`? (default no); for `web-app`, `i18n` and its languages (default no). Off-Fly backups: default **no**; only if yes, follow `references/optional-backups.md`.
2. **Copy**, from where the repo should live, with the answers passed as data so Copier does not prompt:
   `copier copy gh:miquelarranz/project-template <name> --data type=... --data name=<name> --data description="..." --data app=... --data domain=... --data cheap_fly=true|false [--data mcp=true] [--data i18n=true --data languages=en,es]`
   Copier refuses invalid names. Run `git init -b main` in the new directory if needed (`copier update` later needs a git repo with a clean tree); commit only when the user asks.
3. **Fill the prose placeholders** left in README.md, CLAUDE.md and `docs/deploy.md` (once-only files; Copier never overwrites them). Write real text; leave no `{{...}}` behind.
4. **Verify**: `pnpm install` (the user commits the generated `pnpm-lock.yaml`), then `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`. All green before going on.
5. **Deploy wizard**: run the `wizard` skill to write `scripts/deploy-wizard.sh` in the new repo, with the stages in `references/deploy-wizard-stages.md` (the set for the chosen type).
6. **Report**: what was created, what is still manual, and that nothing is committed or pushed.

Never create the GitHub repo, the Fly app or any secret yourself. That is the wizard's job, run by the user.

## Audit

`cd <path> && copier update --pretend --skip-answered` (needs `.copier-answers.yml`; if absent, the repo was not made from the template: say so and stop). Show the diff, grouped by area. Say which items are mechanical (Node pin, action pins) and which need a decision (README rewrite, ADR renumbering). Change nothing: `--pretend` writes no files. Apply only if the user asks, with a plain `copier update`.

## Keeping this skill true

A project that improves on the standard sends the improvement to the `project-template` repo, and the matching decision to `decisions.md` or `references/` here, in the same session.

## Layout

- `decisions.md`: the settled defaults and why.
- `references/`: `docs-and-readme.md`, `fly-and-domain.md`, `deploy-wizard-stages.md`, `optional-backups.md`.
