# One-off: update the Mac to the generic-trackers setup

**For Claude on the Mac.** The user asked you to follow this file. Do the steps in order, stop and ask if a step
does not go as described, and delete this file at the end (step 8). Show the user a short summary at the end.

What changed (see README "Per-machine settings"): skills no longer hard-code Jira or the vault path. Each machine
has an untracked `~/.claude/machine.json` with `research_dir` and `tracker`; `jira-sync` became `tracker-jira`;
`orch.py` and the agents go through the tracker skill named there.

## 1. Pull

```sh
cd ~/dotfiles && git status --short   # must be empty; if not, stop and show the user
git checkout main && git pull
```

## 2. Re-link the Claude package

`jira-sync` was renamed, so its old link is now dangling. Restow, then remove what is left of it:

```sh
cd ~/dotfiles && stow -n -R --no-folding claude && stow -R --no-folding claude
[ -L ~/.claude/skills/jira-sync/SKILL.md ] && [ ! -e ~/.claude/skills/jira-sync/SKILL.md ] && rm ~/.claude/skills/jira-sync/SKILL.md
rmdir ~/.claude/skills/jira-sync 2>/dev/null || true
find -L ~/.claude/skills ~/.claude/agents ~/.claude/hooks -type l   # must print nothing (no broken links)
```

If the dry run (`stow -n`) reports conflicts, stop and show the user.

## 3. Create `~/.claude/machine.json`

Only if it does not exist yet. On the Mac the tracker is Jira and the notes stay in the Obsidian vault. The Jira
site used to be hard-coded in the orchestrator; read it from history (it is the hostname after "cloudId is"):

```sh
git -C ~/dotfiles show 742f48e:claude/.claude/agents/orchestrator.md | grep -o 'cloudId` is `[^`]*`'
```

Then write the file (replace `<site>` with that hostname) and confirm `research_dir` exists:

```json
{
  "research_dir": "~/Desktop/Vault/Research",
  "tracker": { "skill": "tracker-jira", "site": "<site>" }
}
```

```sh
chmod 600 ~/.claude/machine.json && ls -d ~/Desktop/Vault/Research
```

## 4. Update the Herdr research-viewer mod

Herdr's config is copied, not linked, so the new mod (reads `research_dir`, Linux clipboard support) must be copied
by hand. First make sure the live copy has no unsynced edits: it must match the repo's version before this update.

```sh
cd ~/dotfiles
git show 742f48e:herdr/.config/herdr-app/mods/research-viewer/main.js | diff -q - ~/.config/herdr-app/mods/research-viewer/main.js
```

- No difference: `cp herdr/.config/herdr-app/mods/research-viewer/main.js ~/.config/herdr-app/mods/research-viewer/main.js`
- Different: the user changed the mod live. Do not overwrite; show the diff and ask.

Then `herdr-app check ~/.config/herdr-app/mods/research-viewer` must say `check passed`.

Nothing else in Herdr changes on the Mac (the Mac keeps `herdr/.config/herdr-app/keys.json`; Linux keys live in
`herdr/linux/keys.json`).

## 5. Check the orchestrator picks up Jira

```sh
python3 - <<'EOF'
import importlib.util, os, sys
sys.argv = ["orch"]
p = os.path.expanduser("~/.claude/skills/orchestrate/scripts/orch.py")
s = importlib.util.spec_from_file_location("orch", p); o = importlib.util.module_from_spec(s); s.loader.exec_module(o)
print(o.TRACKER["skill"], o.TRACKER.get("site"), "Atlassian tools allowed:", "Atlassian" in o.ORCH_ALLOW)
EOF
```

Expected: `tracker-jira <site> Atlassian tools allowed: True`. Also `ls ~/.claude/skills` shows `tracker-jira`,
`tracker-linear`, `tracker-none` and no `jira-sync`.

## 6. Running orchestrate runs

If an orchestrator is running right now, it still has the old instructions. Tell the user: runs keep working after a
restart of the orchestrator (`/orchestrate continue`), since `orch.py` migrates old `jira` fields on load.

## 7. Nothing else

zsh, git and ccstatusline are stow links and already updated by the pull. No new tools are needed on the Mac.

## 8. Delete this file

```sh
cd ~/dotfiles && git rm -q UPDATE-MAC.md && git commit -m "Remove one-off Mac update instructions"
```

The user's settings deny pushing to `main` from Claude, so ask the user to push it themselves:
`! git -C ~/dotfiles push origin main`.
