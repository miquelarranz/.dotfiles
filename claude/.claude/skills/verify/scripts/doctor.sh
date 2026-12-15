#!/usr/bin/env bash
# Check what the verify skill (and the orchestrator's frontend validation) needs on this machine.
# Prints one line per item and how to fix it. Exit 1 if a required item is missing. Never prints secrets.
#   bash ~/.claude/skills/verify/scripts/doctor.sh
FAIL=0
ok()   { printf '  ok   %s\n' "$1"; }
bad()  { printf '  MISS %s\n         fix: %s\n' "$1" "$2"; FAIL=1; }
warn() { printf '  warn %s\n         %s\n' "$1" "$2"; }
MACHINE="$HOME/.claude/machine.json"
cfg() { python3 - "$1" <<'PY' 2>/dev/null
import json, os, sys
try:
    d = json.load(open(os.path.expanduser("~/.claude/machine.json")))
except Exception:
    sys.exit(0)
for k in sys.argv[1].split("."):
    d = d.get(k) if isinstance(d, dict) else None
print("" if d is None else d)
PY
}
PORT="${AGENT_CHROME_PORT:-9222}"

echo "Tools"
major=$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null)
if [ "${major:-0}" -ge 22 ]; then ok "node $(node -v) (login.mjs needs 22+)"; else bad "node 22+ not found" "install Node 22 or newer (fnm, nvm or brew install node)"; fi
if command -v gh >/dev/null && gh pr edit --help 2>&1 | grep -q -- '--attach'; then ok "gh $(gh --version | head -1 | cut -d' ' -f3) supports --attach (screenshots in PRs)"; else bad "gh missing or too old for 'gh pr edit --attach'" "brew upgrade gh (or apt/gh release)"; fi
if command -v jq >/dev/null; then ok "jq"; else warn "jq missing" "brew install jq / apt install jq"; fi
if command -v ffmpeg >/dev/null; then ok "ffmpeg (video evidence)"; else warn "ffmpeg missing: the validator falls back to screenshots" "brew install ffmpeg / apt install ffmpeg"; fi
if [ "$(uname)" = Darwin ]; then
  [ -d "/Applications/Google Chrome.app" ] && ok "Google Chrome" || bad "Google Chrome not found" "install Chrome (the browser tools drive it)"
else
  command -v google-chrome >/dev/null || command -v google-chrome-stable >/dev/null || command -v chromium >/dev/null && ok "Chrome/Chromium" || bad "Chrome or Chromium not found" "install one of them"
fi

echo "Claude setup"
mcp=$(claude mcp get chrome-devtools 2>/dev/null)
if echo "$mcp" | grep -q -- "--browser-url=http://127.0.0.1:$PORT"; then ok "chrome-devtools MCP attaches to the agent Chrome (port $PORT)"
elif [ -n "$mcp" ]; then bad "chrome-devtools MCP is registered without --browser-url" "claude mcp remove chrome-devtools -s user && claude mcp add chrome-devtools -s user -- npx chrome-devtools-mcp@latest --browser-url=http://127.0.0.1:$PORT --categoryExtensions   (then /mcp to reconnect)"
else bad "chrome-devtools MCP not registered" "claude mcp add chrome-devtools -s user -- npx chrome-devtools-mcp@latest --browser-url=http://127.0.0.1:$PORT --categoryExtensions"; fi
if [ -f "$MACHINE" ]; then ok "~/.claude/machine.json"; else bad "~/.claude/machine.json missing" "cp ~/dotfiles/docs/machine.example.json ~/.claude/machine.json and edit it"; fi
backends=$(cfg verify.backends); [ -n "$backends" ] && ok "verify.backends = $backends" || warn "verify.backends not set: only local verification" "add \"verify\": {\"backends\": [\"ephemeral\", \"local\"]} to machine.json"
login=$(cfg verify.frontend.login); login="${login:-none}"; ok "verify.frontend.login = $login"
envfile=$(cfg orchestrate.env_file); envfile="${envfile/#\~/$HOME}"
if [ -n "$envfile" ]; then [ -f "$envfile" ] && ok "orchestrate.env_file = $envfile (sourced by worker and validator sessions)" || bad "orchestrate.env_file points to a missing file: $envfile" "create it or fix the path"; else warn "orchestrate.env_file not set" "sessions started by the orchestrator will not see tokens exported in your shell rc (needed for private npm packages)"; fi
if grep -q 'GITHUB_TOKEN' "$HOME/.npmrc" 2>/dev/null; then
  code=$( ( [ -n "$envfile" ] && [ -f "$envfile" ] && . "$envfile" >/dev/null 2>&1; curl -s -m 10 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${GITHUB_TOKEN:-}" "https://npm.pkg.github.com/@typeform%2fecho-ui" ) )
  [ "$code" = 200 ] && ok "GITHUB_TOKEN can read the private @typeform packages" || bad "GITHUB_TOKEN cannot read private packages (HTTP $code)" "export a token with read:packages in ${envfile:-your shell rc / ~/.zshrc.work}"
fi
if [ "$login" = script ]; then
  python3 "$HOME/.claude/skills/orchestrate/scripts/orch.py" creds check TEST_ACCOUNT_EMAIL TEST_ACCOUNT_PASSWORD >/dev/null 2>&1 \
    && ok "test account credentials stored (TEST_ACCOUNT_EMAIL, TEST_ACCOUNT_PASSWORD)" \
    || bad "test account credentials missing" "add TEST_ACCOUNT_EMAIL and TEST_ACCOUNT_PASSWORD to ~/.local/state/orchestrate/credentials.json by hand (mode 600)"
fi

echo "Browser"
if curl -fs -m 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
  ok "agent Chrome running on port $PORT"
  if curl -fs -m 2 "http://127.0.0.1:$PORT/json/list" | grep -q 'chrome-extension://'; then ok "an extension is loaded (Typortal?)"; else warn "no extension loaded in the agent Chrome" "load Typortal once: see the README, 'Verifying changes'"; fi
else
  warn "agent Chrome not running" "bash ~/.claude/skills/verify/scripts/agent-chrome.sh"
fi
echo
[ "$FAIL" = 0 ] && echo "Ready." || echo "Fix the MISS items above."
exit "$FAIL"
