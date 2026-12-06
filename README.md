# dotfiles

Personal config, managed with [GNU Stow](https://www.gnu.org/software/stow/). One folder per tool, mirroring `$HOME`.

## New machine

```sh
git clone git@github.com:miquelarranz/.dotfiles.git ~/dotfiles
~/dotfiles/bootstrap.sh
```

Works on macOS and on apt-based Linux (Ubuntu). `bootstrap.sh` installs the tools (`Brewfile` with Homebrew on macOS; `apt-packages.txt` with apt on Linux, plus the `rtk` release binary into `~/.local/bin`), links the packages, copies the Herdr config and creates empty `~/.zshrc.work` and `~/.gitconfig.local`. It never overwrites existing files: if something is in the way it stops and lists it.

## Packages

| Package | How it is installed | Contents |
|---|---|---|
| `claude` | stow symlinks | `CLAUDE.md`, `RTK.md`, status line script, skills (`investigate`, `orchestrate`, tracker skills, ...), agents, hooks |
| `git` | stow symlinks | `.gitconfig` (identity comes from an untracked `~/.gitconfig.local`), global ignore |
| `zsh` | stow symlinks | `.zshrc`, `.zprofile` (machine-specific and secret settings go in an untracked `~/.zshrc.work`) |
| `ccstatusline` | stow symlinks | settings |
| `herdr` | **copied, not linked** | config, theme, keys, layout, my mods (`my-tabs`, `spaces-edited`, `newtab-root`, `research-viewer`). Other people's mods are pinned, not copied (see below) |

Stow runs with `--no-folding` so tools that write into `~/.claude` don't pollute this repo.

Herdr rewrites its own config files, so it is not symlinked. Save live changes into the repo with `./sync-herdr.sh`, review the diff, then commit and push. The script treats any mod, layout or theme that Herdr doesn't ship (it reads `herdr-app/installed.json`) as mine, so new ones are picked up automatically. Entries deleted live are only reported, never removed from the repo. Apply the repo to a machine with `./herdr/update-herdr.sh` (see Updating another machine); a first install does the same through `bootstrap.sh`. Keys are per OS: `herdr/.config/herdr-app/keys.json` is the macOS one (`cmd-…`); on Linux `cmd` means the Super key, which Toshy never sends (it maps Cmd shortcuts to `ctrl-shift-…` in terminal apps like Herdr), so Linux uses `herdr/linux/keys.json`. On Linux restore with `rsync -a --exclude herdr-app/keys.json herdr/.config/ ~/.config/ && cp herdr/linux/keys.json ~/.config/herdr-app/`. `sync-herdr.sh` saves the live keys to the right one.

## Per-machine settings (`~/.claude/machine.json`)

Untracked, one per machine; `bootstrap.sh` creates it from `docs/machine.example.json`. The skills, hooks and the Herdr research-viewer read it instead of hard-coding anything:

Mac (work, Jira, notes in the Obsidian vault):

```json
{
  "research_dir": "~/Desktop/Vault/Research",
  "tracker": { "skill": "tracker-jira", "site": "<company>.atlassian.net", "project": "<project key>", "team": "<team name>" }
}
```

Linux PC (personal, Linear, notes in a plain folder):

```json
{
  "research_dir": "~/Desktop/notes",
  "tracker": { "skill": "tracker-linear", "team": "<team key>", "project": "<optional project>" }
}
```

No tracker (tasks from a plain list, nothing synced): `"tracker": { "skill": "tracker-none" }`.

- `research_dir`: where `/investigate` writes notes and the research panel reads them.
- `tracker`: which ticket tracker `/orchestrate` (and "turn this doc into tickets") uses. `tracker-jira` (add `"site": "<company>.atlassian.net"`; claude.ai Atlassian connector), `tracker-linear` (Linear MCP: `claude mcp add --transport http --scope user linear https://mcp.linear.app/mcp`, then `/mcp` to log in), or `tracker-none` (plain task lists, no sync). The contract every tracker skill implements, and how to add one, is in `claude/.claude/skills/orchestrate/trackers.md`.

### Examples

- `/investigate how does X work`: writes a note under `research_dir/<Area>/`.
- `/doc-to-tickets ~/Desktop/notes/Area/2026-11-30 Plan.md` (or a Notion page): proposes an epic plus tickets with dependencies, waits for an explicit OK, then creates them through the tracker skill (Linear or Jira) and returns their keys.
- `/orchestrate ENG-12 ENG-13` (or `/orchestrate fix the login bug; add dark mode` with `tracker-none`): runs them as parallel worker + validator sessions and moves the tickets In Progress → In Review → Done.

## Updating another machine

After pulling changes made on the other machine:

```sh
cd ~/dotfiles && git pull
stow -R --no-folding claude git zsh ccstatusline   # picks up new or renamed files; restow drops links to deleted ones
find -L ~/.claude ~/.config -maxdepth 4 -type l     # broken links left by renames: remove them
```

- `zsh`, `git`, `claude` and `ccstatusline` are links: a pull is all they need (plus the restow when files were added, renamed or deleted).
- Herdr is copied, so run `./herdr/update-herdr.sh` (add `-n` first to see what it would do). It compares the repo with the live config and applies only what is missing or different: my mods, layouts and themes (overwritten files are saved to `~/.config/herdr-app/backup-dotfiles/`), the pinned external mods, and `config.toml`/`settings.json`/keys only when missing (`--config` overwrites them). It checks each mod with `herdr-app check` and prints what is left by hand, such as the layout to switch to and `gh auth login`. It never deletes anything. Run `./sync-herdr.sh` first if you also changed Herdr on this machine.
- Compare `~/.claude/machine.json` with `docs/machine.example.json` for new settings.
- New tools: re-run `./bootstrap.sh` (safe, never overwrites).

**One-off updates.** When a change needs more than that, the machine that made it adds an `UPDATE-<MACHINE>.md` at the repo root with exact steps for Claude on the other machine. There, tell Claude: *"Pull ~/dotfiles and follow UPDATE-MAC.md, then delete it as it says."* The file removes itself once done.

## Claude Code settings

`docs/claude-settings.personal.json` is a snapshot of my `settings.json` with everything employer-specific removed (plugins, marketplaces, work MCP permissions, PR hooks, auto-mode environment). It is not symlinked, because `settings.json` mixes personal and work settings on my main machine. `bootstrap.sh` copies it to `~/.claude/settings.json` only if none exists. It can drift, so regenerate it after changing settings.

## Mods other people wrote

`herdr/external-mods.txt` lists them as `name  url  commit  path-in-repo`. They are not copied into this repo: `bootstrap.sh` runs `herdr/external-mods.sh install`, which fetches each one at its pinned commit into `~/.config/herdr-app/mods/`. `./herdr/external-mods.sh update` moves every pin to the remote's latest commit and installs it, so bumping a mod is a one-line diff to review. `sync-herdr.sh` skips anything listed there. Currently: `github-prs` from [jeffarese/herdr-prs](https://github.com/jeffarese/herdr-prs) (the Pull requests tab in the right panel)), and `better-sidebar`, `better-tabs`, `better-icons` from [munza/herdr-mods](https://github.com/munza/herdr-mods). The `try-better` layout uses them: one sidebar tree of spaces with their tabs and agents, and a tab bar whose toolbar buttons (Files, Changes, Pull requests, Research notes) are set in the layout's `props`. `better-sidebar` needs `gh` for PR badges. `better-icons` only matters if Better Files/Changes are installed.

## Research panel

The right panel has a "Research notes" tab (mod `research-viewer`, layout block `research`). The tab is always in the header; it opens by itself only when the focused Claude session first writes a vault note or resumes with notes. It renders the focused session's latest note, and "all notes" shows the vault's `Research/` folders as a tree. Notes are registered by Claude Code hooks in `claude/.claude/hooks/` (`PostToolUse` on Write/Edit under `research_dir`, plus `SessionStart`), keyed by Claude session id, in `~/.config/herdr-app/data/research-viewer/`. Those hooks are wired in `~/.claude/settings.json`, which is not tracked here, so add them by hand on a new machine. `backfill-research-sessions.py` registers notes from past session transcripts.

## Not tracked

Secrets, tokens, history, caches and generated files, plus anything employer-specific.
