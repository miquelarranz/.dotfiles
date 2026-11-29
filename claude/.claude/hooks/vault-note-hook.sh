#!/usr/bin/env bash
# PostToolUse(Write|Edit|MultiEdit) hook: when Claude writes a note under the research folder
# (research_dir in ~/.claude/machine.json, per machine), register it with the Herdr research-viewer.
# Silent otherwise; never blocks a tool call.
set -u
command -v jq >/dev/null || exit 0
input="$(cat)"
file="$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty')"
sid="$(printf '%s' "$input" | jq -r '.session_id // empty')"
dir="$(jq -r '.research_dir // empty' "$HOME/.claude/machine.json" 2>/dev/null)"
dir="${dir:-$HOME/Desktop/Vault/Research}"; dir="${dir/#\~/$HOME}"; dir="${dir%/}"
case "$file" in
  "$dir"/*.md) CLAUDE_SESSION_ID="$sid" "$(dirname "$0")/open-in-herdr.sh" "$file" ;;
esac
exit 0
