# README and docs standard

Week is the model. Keep every repo consistent.

## README.md (short, for a first-time reader)

In this order:
1. `# Name`, then 1–2 sentences: what it is, who for, what is different.
2. **Screenshots**: a two-column table for phone, then desktop images. Generated from demo data (a mock mode or seed), stored in `docs/screenshots/`, with one line saying how they were made. Skip until the UI exists; keep the commented stub from the template.
3. `## Features`: what the user can do, one line each.
4. `## Quick start`: prerequisites, the commands to run it, the check commands.
5. `## Layout`: one paragraph naming the top-level folders.
6. `## Documentation`: link to `docs/README.md`.
7. `## Decisions`: link to `docs/decisions` and name the main ADRs inline.

No design essays, no per-feature detail: that goes in `docs/`.

## docs/

- `docs/README.md` is an index grouped by headings (Concepts, Using it, Running it). Every page is linked from it.
- One topic per page, short. Required: `architecture.md`, `local-development.md`, `deploy.md`. Add pages as features appear (authentication, backups, public site).
- `docs/screenshots/` holds the images the README and docs use.

## docs/decisions

- One ADR per technical choice, `NNNN-kebab-title.md`, numbered in order and never renumbered. Unique numbers (audit checks).
- Shape: `# NNNN: Title`, `Status: accepted (date)`, what was decided, `Considered:` alternatives, `Consequence:`.
- A change of mind is a new ADR; mark the old one superseded.
- `decisions/README.md` lists them.

## CLAUDE.md

Sections in this order: Layout, Commands, Layering, Conventions, Definition of done, Do not. Facts an agent needs to work in the repo; no marketing. Keep it in step with README when either changes.
