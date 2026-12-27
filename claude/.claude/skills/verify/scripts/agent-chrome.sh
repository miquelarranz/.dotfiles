#!/usr/bin/env bash
# Start the agent's dedicated Chrome (own profile, fixed debug port), if it is not already running.
# The chrome-devtools MCP attaches to it (--browser-url=http://127.0.0.1:$PORT). Safe to run repeatedly.
# Headless by default; if headless does not start, it opens a visible window instead.
#   agent-chrome.sh           start headless (or keep whatever is already running)
#   agent-chrome.sh --show    start with a visible window (to log in, install an extension or watch)
#   agent-chrome.sh --stop    close it; do not run this while agents are using the browser
# Env: AGENT_CHROME_PORT (default 9222), AGENT_CHROME_PROFILE (default ~/.cache/agent-chrome),
#      AGENT_CHROME_HEADLESS=0 (always visible), AGENT_CHROME_BIN (Chrome executable to use).
set -euo pipefail
PORT="${AGENT_CHROME_PORT:-9222}"
PROFILE="${AGENT_CHROME_PROFILE:-$HOME/.cache/agent-chrome}"
MODE=headless
[ "${AGENT_CHROME_HEADLESS:-1}" = 0 ] && MODE=visible
case "${1:-}" in
  "") ;;
  --show) MODE=show ;;
  --stop) MODE=stop ;;
  *) echo "usage: agent-chrome.sh [--show|--stop]" >&2; exit 2 ;;
esac

up() { curl -fs -m 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; }
headless_running() { curl -fs -m 2 "http://127.0.0.1:$PORT/json/version" 2>/dev/null | grep -q Headless; }
# Only the browser started on this port with this profile, never any other Chrome.
pids() { pgrep -f -- "--remote-debugging-port=$PORT --user-data-dir=$PROFILE " || true; }
wait_up() { # $1: number of half seconds, $2: pid to give up early on
  for _ in $(seq 1 "$1"); do
    if up; then return 0; fi
    if [ -n "${2:-}" ] && ! kill -0 "$2" 2>/dev/null; then return 1; fi
    sleep 0.5
  done
  return 1
}

if [ "$MODE" = stop ]; then
  found="$(pids)"
  if [ -z "$found" ]; then
    if up; then echo "port $PORT is in use by a browser this script did not start; close it by hand" >&2; exit 1; fi
    echo "agent chrome is not running"; exit 0
  fi
  kill $found
  for _ in $(seq 1 20); do
    if ! up && [ -z "$(pids)" ]; then echo "agent chrome stopped"; exit 0; fi
    sleep 0.5
  done
  echo "agent chrome did not stop" >&2
  exit 1
fi

if up; then
  if [ "$MODE" = show ] && headless_running; then
    echo "agent chrome is running headless: run agent-chrome.sh --stop first, then --show" >&2
    exit 1
  fi
  echo "agent chrome already running on port $PORT"
  exit 0
fi

mkdir -p "$PROFILE"
ARGS=(--remote-debugging-port="$PORT" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check about:blank)
MAC_APP="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME="${AGENT_CHROME_BIN:-}"
if [ -z "$CHROME" ]; then
  if [ "$(uname)" = "Darwin" ]; then
    [ -x "$MAC_APP" ] && CHROME="$MAC_APP"
  else
    CHROME="$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || command -v chromium-browser || true)"
    [ -n "$CHROME" ] || { echo "no Chrome or Chromium found" >&2; exit 1; }
  fi
fi

if [ "$MODE" = headless ] && [ -n "$CHROME" ]; then
  nohup "$CHROME" --headless=new "${ARGS[@]}" >/dev/null 2>&1 &
  pid=$!
  # The last check covers another session that started it at the same moment.
  if wait_up 40 "$pid" || { kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; wait_up 6; }; then
    echo "agent chrome started headless on port $PORT (profile $PROFILE)"
    exit 0
  fi
  echo "headless chrome did not start; opening a visible window instead" >&2
fi

if [ "$(uname)" = "Darwin" ] && [ -z "${AGENT_CHROME_BIN:-}" ]; then
  open -na "Google Chrome" --args "${ARGS[@]}"
else
  nohup "$CHROME" "${ARGS[@]}" >/dev/null 2>&1 &
fi
if wait_up 40; then echo "agent chrome started with a window on port $PORT (profile $PROFILE)"; exit 0; fi
echo "agent chrome did not start on port $PORT" >&2
exit 1
