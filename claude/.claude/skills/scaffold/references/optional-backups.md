# Optional off-Fly backups

Default: none. Add only when the user says yes at scaffold time.

The working reference is the Books repo: `.github/workflows/backup.yml` (daily), `scripts/backup-db.sh` (pg_dump through `flyctl mpg proxy`, encrypted with `age` to `scripts/backup-age-recipients.txt`, uploaded to a private R2 bucket with retention), `scripts/restore-db.sh`, and `docs/backups.md`. Week has the same pattern with a `verify-restore.sql`.

When asked for backups:

1. Copy those files from the Books repo, adapting names and the app.
2. Add `docs/backups.md` (what is backed up, retention, restore runbook) and link it from `docs/README.md`.
3. Add the secrets and variables to the deploy wizard stages. Only the age **public** key is in the repo; the private key never touches GitHub or the repo.
4. Update the ADR and `docs/deploy.md`, which say backups are skipped, and run a restore drill once.

If they say no, the generated ADR and deploy doc already state that Fly's daily backups are the only copy.
