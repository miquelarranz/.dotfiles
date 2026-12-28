# dotfiles

Personal config, managed with [GNU Stow](https://www.gnu.org/software/stow/). One folder per tool, mirroring `$HOME`.

## New machine

```sh
git clone git@github.com:miquelarranz/.dotfiles.git ~/dotfiles
~/dotfiles/bootstrap.sh
```

Works on macOS and on apt-based Linux (Ubuntu). `bootstrap.sh` installs the tools (`Brewfile` with Homebrew on macOS; `apt-packages.txt` with apt on Linux), links the packages, copies the Herdr config and creates empty `~/.zshrc.work` and `~/.gitconfig.local`. It never overwrites existing files: if something is in the way it stops and lists it.

## Packages

| Package | How it is installed | Contents |
|---|---|---|
| `claude` | stow symlinks | `CLAUDE.md`, status line script, skills (`investigate`, `orchestrate`, `scorecard`, tracker skills, ...), agents, hooks |
| `git` | stow symlinks | `.gitconfig` (identity comes from an untracked `~/.gitconfig.local`), global ignore |
| `zsh` | stow symlinks | `.zshrc`, `.zprofile` (machine-specific and secret settings go in an untracked `~/.zshrc.work`) |
| `ccstatusline` | stow symlinks | settings |
| `herdr` | **copied, not linked** | config, theme, keys, layout, my mods (`newtab-root`, `research-viewer`). Other people's mods are pinned, not copied (see below) |

Stow runs with `--no-folding` so tools that write into `~/.claude` don't pollute this repo.

Herdr rewrites its own config files, so it is not symlinked. Save live changes into the repo with `./sync-herdr.sh`, review the diff, then commit and push. The script treats any mod, layout or theme that Herdr doesn't ship (it reads `herdr-app/installed.json`) as mine, so new ones are picked up automatically. Entries deleted live are only reported, never removed from the repo. Apply the repo to a machine with `./herdr/update-herdr.sh` (see Updating another machine); a first install does the same through `bootstrap.sh`. Keys are per OS: `herdr/.config/herdr-app/keys.json` is the macOS one (`cmd-…`); on Linux `cmd` means the Super key, which Toshy never sends (it maps Cmd shortcuts to `ctrl-shift-…` in terminal apps like Herdr), so Linux uses `herdr/linux/keys.json`. On Linux restore with `rsync -a --exclude herdr-app/keys.json herdr/.config/ ~/.config/ && cp herdr/linux/keys.json ~/.config/herdr-app/`. `sync-herdr.sh` saves the live keys to the right one.

## Verifying changes (the `verify` skill)

The orchestrator's validator proves a change works by running it: API and MCP calls, migrations and consumers locally or on an ephemeral env, and frontends in a real browser with before/after screenshots or a short video, written into the PR's `## Validation` section. Tickets only carry plain acceptance criteria; the validator turns them into checks. Check what a machine still needs with:

```sh
bash ~/.claude/skills/verify/scripts/doctor.sh
```

**Needs on the machine** (the doctor checks each one and says how to fix it)

| What | Why | Installed by |
|---|---|---|
| Node 22+ | `login.mjs` (built-in WebSocket) and `npx chrome-devtools-mcp` | not managed here (fnm, nvm or brew) |
| Google Chrome (or Chromium) | the browser tools drive a dedicated copy of it | not managed here |
| `gh` recent enough for `gh pr edit --attach` | uploads screenshots and videos into the PR | `Brewfile` / `apt-packages.txt` |
| `ffmpeg` | converts browser recordings to H.264 for the PR (optional: without it the validator uses screenshots) | `Brewfile` / `apt-packages.txt` |
| `chrome-devtools` MCP registered with `--browser-url=http://127.0.0.1:9222` | the browser tools attach to the agent's own Chrome, never the everyday profile | `bootstrap.sh` (step 5c), only when missing |
| `~/.claude/machine.json` with `verify` and `orchestrate` | what this machine can do (see below) | `bootstrap.sh` seeds it from `docs/machine.example.json` |
| A token that can read private `@typeform` packages, exported as `GITHUB_TOKEN` in `~/.zshrc.work` | `pnpm install` in worktrees | by hand (untracked) |

**One-time setup per machine** (Typeform admin frontends on an ephemeral env)

1. `bash ~/.claude/skills/verify/scripts/agent-chrome.sh --show` opens the agent's Chrome with a window: its own profile (`~/.cache/agent-chrome`) and debug port 9222. Without `--show` it runs headless (a window only if headless fails), and `--stop` closes it. `AGENT_CHROME_HEADLESS=0` keeps it always visible. The profile persists (login session, extensions); it is not in this repo because it holds cookies, and it cannot move between machines.
2. Typortal, once, in that Chrome: `gh release download -R Typeform/typortal-chrome-extension --pattern typortal.zip`, unzip it into a permanent folder (for example `~/.cache/agent-chrome-extensions/ext`), then `chrome://extensions` > Developer mode > Load unpacked. Chrome cannot load it from a script.
3. The test account's login: add `TEST_ACCOUNT_EMAIL` and `TEST_ACCOUNT_PASSWORD` to `~/.local/state/orchestrate/credentials.json` by hand (a JSON object, mode 600). Also `ACCOUNT_ID` and `API_KEY` for backend checks. They are injected with `orch.py creds run`, so the model never sees them; do not paste them into a chat.
4. `~/.claude/machine.json`: `verify`, and `orchestrate.env_file` pointing at the file that exports `GITHUB_TOKEN` (see the keys below). Re-run the doctor.

On a machine with no ephemeral envs (the personal PC): `"verify": {"backends": ["local"], "frontend": {"login": "none"}}`. Local apps are run from the branch and compared with the base branch, with no hash.

**If something fails**

- `pnpm install` 403 in a session: the session has no `GITHUB_TOKEN`. Set `orchestrate.env_file`.
- `gh pr edit` complains about `read:org`: a `GH_TOKEN` from a shell rc overrides gh's own login. The orchestrator's wrapper and `set_pr_section.py` already handle it; in your own shell use `env -u GH_TOKEN -u GITHUB_TOKEN gh ...`.
- The browser shows "Sorry, something went wrong" with 503 or "Failed to fetch": the env's backend is not answering; check the VPN, then retry.
- Login script says `LOGIN FAILED`: the stored credentials were rejected (expired?). Update them in `credentials.json`.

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
- `design` (optional): where this machine's designs live, so `doc-to-tickets` can add them to tickets. `{ "source": "repo", "path": "~/code/design-explorations" }` is the only source so far; without it, tickets have no design.
- `verify`: how this machine proves a change works (the `verify` skill, used by the orchestrator's validator). `backends`: `["ephemeral", "local"]` on the work Mac, `["local"]` where there are no ephemeral envs. `frontend.mode`: `param` (select the PR build with `?<app>Version=<sha>`) or `typortal` (the Typortal extension in the agent Chrome selects it). `frontend.login`: `script` (log the test account in with `scripts/login.mjs`), `manual` (ask me) or `none` (no login needed, e.g. local apps). `notes`: optional path to a markdown file with this machine's quirks only (VPN, ports, browser profile). How to run an app belongs in the app's own `docs/verify.md` (start from `docs/verify.template.md`); the skill reads that first, then CLAUDE.md and the README, then the notes.
- `verify.self_review`: `false` skips the validator's self-review step (the `engineering:self-review` skill, which only exists on the work Mac). Default on; it is also skipped by itself when the skill is missing.
- `brag.data_source` (optional): the Notion data source (`collection://…`) where `/brag` saves interview stories. Create the database once with properties `Title`, `Categories` (multi-select), `Strength` (`strong`, `usable`, `weak`) and `Added` (created time); needs the claude.ai Notion connector. Its ID stays in this untracked file.
- `backlog.data_source` (optional): the Notion data source (`collection://…`) of the builder backlog where `/idea` saves ideas, with properties `Idea` (title), `Notes`, `Type`, `Area`, `Status` and `Source`; needs the claude.ai Notion connector. Its ID stays in this untracked file.
- `orchestrate.env_file`: a file of `export` lines (for example `~/.zshrc.work`) that worker and validator sessions source first. Needed because sessions started by the orchestrator do not read shell rc files, so a `GITHUB_TOKEN` exported there (which `~/.npmrc` uses for private `@typeform` packages) would be missing and installs would fail with a 403. `gh` keeps using its own login.

### Examples

- `/brag`: interviews me about one achievement, says how strong it is, makes company details generic and, after I approve the text, saves it as one Notion entry. It also shows which categories have no story yet.
- `/idea <text>` (or "add this to my builder backlog"): saves one entry to the builder backlog in Notion, in the same shape as the others.
- `/investigate how does X work`: writes a note under `research_dir/<Area>/`.
- "save these designs" (or `/save-designs`): exports the designs you chose into the designs repo (`design.path`) as HTML and PNG and opens a PR; merge it, then ask for the tickets.
- `/doc-to-tickets ~/Desktop/notes/Area/2026-11-30 Plan.md` (or a Notion page): proposes a project (an epic in Jira) plus tickets with dependencies, waits for an explicit OK, then creates them through the tracker skill (Linear or Jira) and returns their keys.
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

`herdr/external-mods.txt` lists them as `name  url  commit  path-in-repo`. They are not copied into this repo: `bootstrap.sh` runs `herdr/external-mods.sh install`, which fetches each one at its pinned commit into `~/.config/herdr-app/mods/`. `./herdr/external-mods.sh update` moves every pin to the remote's latest commit and installs it, so bumping a mod is a one-line diff to review. `sync-herdr.sh` skips anything listed there. Currently: `github-prs` from [jeffarese/herdr-prs](https://github.com/jeffarese/herdr-prs) (the Pull requests tab in the right panel)), and `better-sidebar`, `better-tabs` from [munza/herdr-mods](https://github.com/munza/herdr-mods). The `me` layout uses them: one sidebar tree of spaces with their tabs and agents, and a tab bar whose toolbar buttons (Pull requests, Notes) are set in the layout's `props`. `better-sidebar` needs `gh` for PR badges.

## Research panel

The right panel has a "Notes" tab (mod `research-viewer`, layout block `research`). The tab is always in the header; it opens by itself only when the focused Claude session first writes a vault note or resumes with notes. It renders the focused session's latest note, and "all notes" shows the vault's `Research/` folders as a tree. Notes are registered by Claude Code hooks in `claude/.claude/hooks/` (`PostToolUse` on Write/Edit under `research_dir`, plus `SessionStart`), keyed by Claude session id, in `~/.config/herdr-app/data/research-viewer/`. Those hooks are wired in `~/.claude/settings.json`, which is not tracked here, so add them by hand on a new machine. `backfill-research-sessions.py` registers notes from past session transcripts.

## Not tracked

Secrets, tokens, history, caches and generated files, plus anything employer-specific.
