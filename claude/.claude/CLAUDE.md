@RTK.md

The `investigate` skill runs only when I type `/investigate <topic>`. Do not start vault notes on your own. Once it has created a note in this conversation, that note is the deliverable: write every later change back into it in the same turn, before the terminal summary. The skill has the details.

When I say "sync dotfiles" or "sync herdr", run `~/dotfiles/sync-herdr.sh` (live Herdr config → repo, one way), show me the `git diff`, and stop. Herdr's config is deliberately not symlinked because the app rewrites it. Never commit or push `~/dotfiles` unless I explicitly say so. The other packages (zsh, git, claude, ccstatusline) are stow symlinks and need no sync; if I add a new file to one of them, tell me it still has to be committed.

This machine's own settings are in `~/.claude/machine.json` (untracked, differs between my Mac and my Linux PC): `research_dir` (where `/investigate` notes go) and `tracker.skill` (which ticket tracker to use: `tracker-linear`, `tracker-jira` or `tracker-none`). Read it whenever a task needs either; never hard-code a path or a tracker. When I ask to turn a document into tickets, use `doc-to-tickets` (it proposes, waits for my OK, then creates them through the tracker skill).
