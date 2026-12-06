#!/usr/bin/env bash
# One-way update: ~/dotfiles/herdr  ->  live Herdr config. The reverse of ../sync-herdr.sh.
# Run it after `git pull` on any machine (Mac or Linux). It works out what is missing or different,
# applies it, and reports. Safe to re-run: nothing changes when everything is already up to date.
#
#   ./herdr/update-herdr.sh            apply
#   ./herdr/update-herdr.sh -n         dry run: show what would change, touch nothing
#   ./herdr/update-herdr.sh --config   also overwrite config.toml, settings.json and keys (see below)
#
# What it does:
#   1. My mods, layouts and themes (everything under herdr/.config/herdr-app/{mods,layouts,themes}):
#      copied when missing or different. Anything it overwrites is first saved to
#      ~/.config/herdr-app/backup-dotfiles/<time>/. Nothing is ever deleted.
#   2. Other people's mods (herdr/external-mods.txt): fetched at the pinned commit (external-mods.sh).
#   3. config.toml, settings.json, keys.json: copied only when missing, because they hold per-machine
#      taste (zoom, font size) and Herdr rewrites them. A differing one is reported and kept, unless
#      --config is given. Keys are per OS: herdr-app/keys.json on macOS, herdr/linux/keys.json on Linux.
#   4. Runs `herdr-app check` on every mod it touched, and tells you which layout to switch to.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/.config"
DEST="${HERDR_CONFIG_HOME:-$HOME/.config}"
APP="${HERDR_APP_HOME:-$DEST/herdr-app}"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$APP/backup-dotfiles/$STAMP"

DRY=0; FORCE_CONFIG=0
for a in "$@"; do
  case "$a" in
    -n|--dry-run) DRY=1 ;;
    --config) FORCE_CONFIG=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $a (try --help)" >&2; exit 2 ;;
  esac
done

command -v rsync >/dev/null || { echo "rsync is required" >&2; exit 1; }
command -v git   >/dev/null || { echo "git is required" >&2; exit 1; }
[ -d "$SRC/herdr-app" ] || { echo "Nothing to apply: $SRC/herdr-app not found (did you git pull?)" >&2; exit 1; }

HERDR_APP_BIN="$(command -v herdr-app || true)"
[ -z "$HERDR_APP_BIN" ] && [ -x "$HOME/.local/bin/herdr-app" ] && HERDR_APP_BIN="$HOME/.local/bin/herdr-app"
[ -n "$HERDR_APP_BIN" ] || echo "NOTE: herdr-app not found. Files are copied, but mods can't be checked until Herdr is installed."

[ "$DRY" = 1 ] && echo "== DRY RUN: nothing will be changed =="
changed=0
touched_mods=()

# 1. My mods, layouts and themes ---------------------------------------------------------------
sync_dir() {  # sync_dir <kind> <subdir>
  local kind=$1 sub=$2 out
  local flags=(); [ "$DRY" = 1 ] && flags=(-n)
  [ -d "$SRC/herdr-app/$sub" ] || return 0
  mkdir -p "$APP/$sub"
  # -c: compare content, not mtimes, so a fresh checkout doesn't look like a change.
  out="$(rsync -rlpc --itemize-changes ${flags[@]+"${flags[@]}"} --backup --backup-dir="$BACKUP/$sub" \
          --exclude gpui-kit.d.ts --exclude herdr.d.ts --exclude jsconfig.json --exclude '*.error' --exclude .avatars \
          "$SRC/herdr-app/$sub/" "$APP/$sub/" | grep -E '^[<>c][fd]' || true)"
  if [ -z "$out" ]; then echo "$kind: up to date"; return 0; fi
  changed=1
  echo "$kind:"
  echo "$out" | sed 's/^[^ ]* /  /'
  if [ "$sub" = mods ]; then
    while read -r f; do touched_mods+=("${f%%/*}"); done < <(echo "$out" | sed 's/^[^ ]* //')
  fi
}
echo "== my mods, layouts, themes =="
sync_dir mods mods
sync_dir layouts layouts
sync_dir themes themes

# 2. Other people's mods, pinned ---------------------------------------------------------------
echo "== other people's mods (external-mods.txt) =="
if [ -f "$HERE/external-mods.txt" ]; then
  grep -vE '^[[:space:]]*(#|$)' "$HERE/external-mods.txt" | while read -r name url sha sub; do
    if [ -d "$APP/mods/$name" ]; then echo "  $name: present, will be re-fetched at ${sha:0:7}"; else echo "  $name: MISSING, will be fetched at ${sha:0:7}"; fi
  done
  if [ "$DRY" = 0 ]; then
    HERDR_APP_HOME="$APP" "$HERE/external-mods.sh" install
    while read -r name _; do touched_mods+=("$name"); done < <(grep -vE '^[[:space:]]*(#|$)' "$HERE/external-mods.txt")
  fi
fi

# 3. Per-machine files: only when missing, unless --config ---------------------------------------
echo "== config, settings, keys =="
if [ "$(uname -s)" = Darwin ]; then KEYS_SRC="$SRC/herdr-app/keys.json"; else KEYS_SRC="$HERE/linux/keys.json"; fi
put_file() {  # put_file <repo file> <live file>
  local from=$1 to=$2 label=${2#"$DEST"/}
  [ -f "$from" ] || return 0
  if [ ! -e "$to" ]; then
    echo "  $label: missing, copying"; changed=1
    [ "$DRY" = 1 ] || { mkdir -p "$(dirname "$to")"; cp -p "$from" "$to"; }
  elif cmp -s "$from" "$to"; then
    echo "  $label: up to date"
  elif [ "$FORCE_CONFIG" = 1 ]; then
    echo "  $label: differs, overwriting (backup kept)"; changed=1
    [ "$DRY" = 1 ] || { mkdir -p "$BACKUP/config"; cp -p "$to" "$BACKUP/config/$(basename "$to")"; cp -p "$from" "$to"; }
  else
    echo "  $label: differs, KEPT (this machine's own; run with --config to overwrite)"
  fi
}
put_file "$SRC/herdr/config.toml"        "$DEST/herdr/config.toml"
put_file "$SRC/herdr-app/settings.json"  "$APP/settings.json"
put_file "$KEYS_SRC"                     "$APP/keys.json"

# 4. Check what changed, then say what is left to do ---------------------------------------------
if [ "$DRY" = 0 ] && [ -n "$HERDR_APP_BIN" ] && [ ${#touched_mods[@]} -gt 0 ]; then
  echo "== herdr-app check =="
  printf '%s\n' "${touched_mods[@]}" | sort -u | while read -r m; do
    [ -d "$APP/mods/$m" ] && { echo -n "  $m: "; "$HERDR_APP_BIN" check "$APP/mods/$m" 2>&1 | tail -1; }
  done
fi

echo "== to do by hand =="
command -v gh >/dev/null && gh auth status >/dev/null 2>&1 \
  || echo "  - better-sidebar shows PR badges through gh: install it and run 'gh auth login' (navigation works without it)"
active="$(grep -o '"layout": *"[^"]*"' "$APP/shared.json" 2>/dev/null | sed 's/.*"\([^"]*\)"$/\1/' || true)"
if [ -f "$APP/layouts/try-better.json" ] && [ "$active" != "try-better" ]; then
  echo "  - the shown layout is '${active:-unknown}'. The active layout is not synced; to use the new one:"
  echo "      herdr-app do layout.switch '{\"name\":\"try-better\"}'"
else
  echo "  - none"
fi
[ -d "$BACKUP" ] && echo "Overwritten files were saved in $BACKUP"
[ "$changed" = 0 ] && [ "$DRY" = 0 ] && echo "Already up to date."
exit 0
