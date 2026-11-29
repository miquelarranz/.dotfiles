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
| `claude` | stow symlinks | `CLAUDE.md`, `RTK.md`, status line script, `investigate` skill |
| `git` | stow symlinks | `.gitconfig` (identity comes from an untracked `~/.gitconfig.local`), global ignore |
| `zsh` | stow symlinks | `.zshrc`, `.zprofile` (machine-specific and secret settings go in an untracked `~/.zshrc.work`) |
| `ccstatusline` | stow symlinks | settings |
| `herdr` | **copied, not linked** | config, theme, keys, layout, my mods (`my-tabs`, `spaces-edited`, `newtab-root`, `research-viewer`). Other people's mods are pinned, not copied (see below) |

Stow runs with `--no-folding` so tools that write into `~/.claude` don't pollute this repo.

Herdr rewrites its own config files, so it is not symlinked. Save live changes into the repo with `./sync-herdr.sh`, review the diff, then commit and push. The script treats any mod, layout or theme that Herdr doesn't ship (it reads `herdr-app/installed.json`) as mine, so new ones are picked up automatically. Entries deleted live are only reported, never removed from the repo. Restore with `rsync -a herdr/.config/ ~/.config/` on macOS. Keys are per OS: `herdr/.config/herdr-app/keys.json` is the macOS one (`cmd-…`); on Linux `cmd` means the Super key, which Toshy never sends (it maps Cmd shortcuts to `ctrl-shift-…` in terminal apps like Herdr), so Linux uses `herdr/linux/keys.json`. On Linux restore with `rsync -a --exclude herdr-app/keys.json herdr/.config/ ~/.config/ && cp herdr/linux/keys.json ~/.config/herdr-app/`. `sync-herdr.sh` saves the live keys to the right one.

## Claude Code settings

`docs/claude-settings.personal.json` is a snapshot of my `settings.json` with everything employer-specific removed (plugins, marketplaces, work MCP permissions, PR hooks, auto-mode environment). It is not symlinked, because `settings.json` mixes personal and work settings on my main machine. `bootstrap.sh` copies it to `~/.claude/settings.json` only if none exists. It can drift, so regenerate it after changing settings.

## Mods other people wrote

`herdr/external-mods.txt` lists them as `name  url  commit  path-in-repo`. They are not copied into this repo: `bootstrap.sh` runs `herdr/external-mods.sh install`, which fetches each one at its pinned commit into `~/.config/herdr-app/mods/`. `./herdr/external-mods.sh update` moves every pin to the remote's latest commit and installs it, so bumping a mod is a one-line diff to review. `sync-herdr.sh` skips anything listed there. Currently: `github-prs` from [jeffarese/herdr-prs](https://github.com/jeffarese/herdr-prs) (the Pull requests tab in the right panel).

## Research panel

The right panel has a "Research notes" tab (mod `research-viewer`, layout block `research`). The tab is always in the header; it opens by itself only when the focused Claude session first writes a vault note or resumes with notes. It renders the focused session's latest note, and "all notes" shows the vault's `Research/` folders as a tree. Notes are registered by Claude Code hooks in `claude/.claude/hooks/` (`PostToolUse` on Write/Edit under `~/Desktop/Vault/Research/`, plus `SessionStart`), keyed by Claude session id, in `~/.config/herdr-app/data/research-viewer/`. Those hooks are wired in `~/.claude/settings.json`, which is not tracked here, so add them by hand on a new machine. `backfill-research-sessions.py` registers notes from past session transcripts.

## Not tracked

Secrets, tokens, history, caches and generated files, plus anything employer-specific.
