#!/usr/bin/env bash
# Start the agent's dedicated Chrome (own profile, fixed debug port), if it is not already running.
# The chrome-devtools MCP attaches to it (--browser-url=http://127.0.0.1:$PORT). Safe to run repeatedly.
# Env: AGENT_CHROME_PORT (default 9222), AGENT_CHROME_PROFILE (default ~/.cache/agent-chrome).
set -euo pipefail
PORT="${AGENT_CHROME_PORT:-9222}"
PROFILE="${AGENT_CHROME_PROFILE:-$HOME/.cache/agent-chrome}"
up() { curl -fs -m 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; }
if up; then echo "agent chrome already running on port $PORT"; exit 0; fi
mkdir -p "$PROFILE"
ARGS=(--remote-debugging-port="$PORT" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check about:blank)
if [ "$(uname)" = "Darwin" ]; then
  open -na "Google Chrome" --args "${ARGS[@]}"
else
  CHROME="$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || command -v chromium-browser || true)"
  [ -n "$CHROME" ] || { echo "no Chrome or Chromium found" >&2; exit 1; }
  nohup "$CHROME" "${ARGS[@]}" >/dev/null 2>&1 &
fi
for _ in $(seq 1 40); do
  if up; then echo "agent chrome started on port $PORT (profile $PROFILE)"; exit 0; fi
  sleep 0.5
done
echo "agent chrome did not start on port $PORT" >&2
exit 1
