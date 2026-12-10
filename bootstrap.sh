#!/usr/bin/env bash
# Set up a new machine from this repo (macOS or Ubuntu/Debian). Safe to re-run; never overwrites existing files.
#   git clone git@github.com:miquelarranz/.dotfiles.git ~/dotfiles && ~/dotfiles/bootstrap.sh
set -euo pipefail

REPO="${DOTFILES_DIR:-$HOME/dotfiles}"
cd "$REPO"
OS="$(uname -s)"

# 1. Tools
case "$OS" in
  Darwin)
    if command -v brew >/dev/null 2>&1; then
      brew bundle --file "$REPO/Brewfile"
    else
      echo "Homebrew not found. Install it from https://brew.sh, then re-run." >&2
      exit 1
    fi ;;
  Linux)
    command -v apt-get >/dev/null 2>&1 || { echo "Only apt-based Linux is supported. Install the tools in apt-packages.txt by hand." >&2; exit 1; }
    mapfile -t APT_PKGS < <(grep -vE '^[[:space:]]*(#|$)' "$REPO/apt-packages.txt" | awk '{print $1}')
    missing=()
    for p in "${APT_PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
    if [ ${#missing[@]} -gt 0 ]; then
      echo "Installing with apt (needs sudo): ${missing[*]}"
      sudo apt-get update -qq
      sudo apt-get install -y "${missing[@]}"
    fi
    # rtk is not packaged for apt: install the release binary into ~/.local/bin
    if ! command -v rtk >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/rtk" ]; then
      url="https://github.com/rtk-ai/rtk/releases/latest/download/rtk-$(uname -m)-unknown-linux-musl.tar.gz"
      tmp="$(mktemp -d)"
      curl -fsSL "$url" | tar -xz -C "$tmp"
      mkdir -p "$HOME/.local/bin"
      install -m 755 "$(find "$tmp" -type f -name rtk | head -1)" "$HOME/.local/bin/rtk"
      rm -rf "$tmp"
      echo "Installed rtk to ~/.local/bin"
    fi
    command -v herdr-app >/dev/null 2>&1 || [ -x "$HOME/.local/bin/herdr-app" ] \
      || echo "NOTE: herdr-app not found. Install Herdr for Linux; its config is copied anyway." ;;
  *) echo "Unsupported OS: $OS" >&2; exit 1 ;;
esac

# 1b. oh-my-zsh (.zshrc sources it). Plain clone: no installer script is run and ~/.zshrc is not touched.
if [ ! -d "$HOME/.oh-my-zsh" ]; then
  git clone --depth=1 https://github.com/ohmyzsh/ohmyzsh.git "$HOME/.oh-my-zsh"
  echo "Installed oh-my-zsh"
fi

# 2. Symlinked packages. Dry-run first: if any real file is in the way, stop and say which.
PKGS=(claude git zsh ccstatusline)
if ! out=$(stow -n --no-folding "${PKGS[@]}" 2>&1); then
  echo "Existing files are in the way. Move or back them up, then re-run:" >&2
  echo "$out" | grep -E 'existing target|cannot stow' >&2 || echo "$out" >&2
  exit 1
fi
stow --no-folding "${PKGS[@]}"
echo "Linked: ${PKGS[*]}"

# 3. Herdr is copied, not linked (the app rewrites its own config). Existing files are kept, so on a
#    machine where Herdr already ran its default settings.json and keys.json win. To apply mine there,
#    back those up and run:  rsync -a ~/dotfiles/herdr/.config/ ~/.config/
#    Keys are per OS: herdr-app/keys.json binds cmd-… (macOS). On Linux cmd means Super, which Toshy
#    never sends, so Linux gets herdr/linux/keys.json instead.
mkdir -p "$HOME/.config"
if [ "$OS" = "Darwin" ]; then
  rsync -a --ignore-existing "$REPO/herdr/.config/" "$HOME/.config/"
else
  rsync -a --ignore-existing --exclude herdr-app/keys.json "$REPO/herdr/.config/" "$HOME/.config/"
  mkdir -p "$HOME/.config/herdr-app"
  [ -e "$HOME/.config/herdr-app/keys.json" ] || cp "$REPO/herdr/linux/keys.json" "$HOME/.config/herdr-app/keys.json"
fi
echo "Copied herdr config (existing files kept)"

# 3b. Mods other people wrote: fetched at the commit pinned in herdr/external-mods.txt
"$REPO/herdr/external-mods.sh" install

# 4. Untracked, per-machine files that .zshrc and .gitconfig expect
[ -e "$HOME/.zshrc.work" ] || { printf '# Machine- or employer-specific shell config and secrets. Not in the repo.\n' > "$HOME/.zshrc.work"; chmod 600 "$HOME/.zshrc.work"; }
if [ ! -e "$HOME/.gitconfig.local" ]; then
  printf '[user]\n\tname = YOUR NAME\n\temail = you@example.com\n' > "$HOME/.gitconfig.local"
  chmod 600 "$HOME/.gitconfig.local"
  echo "NOTE: edit ~/.gitconfig.local and set your git name and email."
fi

# 5. Claude Code settings: only seed them on a machine that has none (never overwrite)
if [ ! -e "$HOME/.claude/settings.json" ]; then
  mkdir -p "$HOME/.claude"
  cp "$REPO/docs/claude-settings.personal.json" "$HOME/.claude/settings.json"
  chmod 600 "$HOME/.claude/settings.json"
  echo "Seeded ~/.claude/settings.json from docs/claude-settings.personal.json"
fi

# 5b. Per-machine settings the skills read (research folder, ticket tracker). Never overwritten.
if [ ! -e "$HOME/.claude/machine.json" ]; then
  mkdir -p "$HOME/.claude"
  cp "$REPO/docs/machine.example.json" "$HOME/.claude/machine.json"
  echo "NOTE: edit ~/.claude/machine.json: research_dir and tracker (see claude/.claude/skills/orchestrate/trackers.md)."
fi

# 5c. Browser tools for the verify skill: the chrome-devtools MCP attaches to the agent's own Chrome (port 9222).
#     Only registered when missing; an existing registration is never changed (the doctor says if it is wrong).
if command -v claude >/dev/null 2>&1 && ! claude mcp get chrome-devtools >/dev/null 2>&1; then
  claude mcp add chrome-devtools -s user -- npx chrome-devtools-mcp@latest --browser-url=http://127.0.0.1:9222 --categoryExtensions >/dev/null \
    && echo "Registered the chrome-devtools MCP (it attaches to the agent Chrome on port 9222)."
fi
echo "NOTE: run ~/.claude/skills/verify/scripts/doctor.sh to see what the verify skill still needs here (README, 'Verifying changes')."

# 6. Login shell
if [ "$(basename "${SHELL:-}")" != "zsh" ]; then
  echo "NOTE: your login shell is ${SHELL:-unknown}. Switch with:  chsh -s \"$(command -v zsh)\"  then log out and back in."
fi

echo "Done. Open a new shell. Later, after a git pull, run ./herdr/update-herdr.sh to bring Herdr up to date."
echo "Select the Herdr layout once with:"
echo "  herdr-app do layout.switch '{\"name\":\"me\"}'"
