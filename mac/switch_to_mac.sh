#!/usr/bin/env bash
# ==============================================================================
# One-Click Switch to MacBook
# Bind this script to a macOS Shortcut, Raycast Script, or Keyboard Shortcut
# to disconnect TWS from your Android phone and connect it to your MacBook.
# ==============================================================================

set -u

export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

resolve_script_dir() {
  local src="$1"
  while [ -L "$src" ]; do
    local dir
    dir="$(cd -P "$(dirname "$src")" && pwd)"
    src="$(readlink "$src")"
    case "$src" in
      /*) ;;
      *) src="$dir/$src" ;;
    esac
  done
  cd -P "$(dirname "$src")" && pwd
}

SCRIPT_DIR="$(resolve_script_dir "$0")"

CONFIG_FILE=""
if [ -n "${TWS_SWITCHER_CONFIG:-}" ] && [ -f "$TWS_SWITCHER_CONFIG" ]; then
  CONFIG_FILE="$TWS_SWITCHER_CONFIG"
elif [ -f "${SCRIPT_DIR}/../config.env" ]; then
  CONFIG_FILE="${SCRIPT_DIR}/../config.env"
elif [ -f "${HOME}/.config/tws-switcher/config.env" ]; then
  CONFIG_FILE="${HOME}/.config/tws-switcher/config.env"
fi

if [ -n "$CONFIG_FILE" ]; then
  # shellcheck disable=SC1090
  source "$CONFIG_FILE"
fi

SERVER_PORT="${SERVER_PORT:-8765}"
AUTH_TOKEN="${AUTH_TOKEN:-}"
TWS_MAC_ADDRESS="${TWS_MAC_ADDRESS:-<TWS_MAC_ADDRESS>}"
MACRODROID_DISCONNECT_WEBHOOK_URL="${MACRODROID_DISCONNECT_WEBHOOK_URL:-<MACRODROID_DISCONNECT_WEBHOOK_URL>}"
SWITCH_DELAY_SECONDS="${SWITCH_DELAY_SECONDS:-1}"
WEBHOOK_TIMEOUT_SECONDS="${WEBHOOK_TIMEOUT_SECONDS:-5}"
NOTIFY_ON_SWITCH="${NOTIFY_ON_SWITCH:-true}"

notify() {
  local title="$1"
  local msg="$2"
  if [ "$NOTIFY_ON_SWITCH" = "true" ] && command -v osascript >/dev/null 2>&1; then
    osascript -e "display notification \"$msg\" with title \"$title\"" >/dev/null 2>&1 || true
  fi
}

is_placeholder() {
  case "$1" in
    ""|\<*\>) return 0 ;;
    *) return 1 ;;
  esac
}

find_blueutil() {
  if [ -n "${BLUEUTIL_PATH:-}" ] && [ -x "$BLUEUTIL_PATH" ]; then
    printf '%s\n' "$BLUEUTIL_PATH"
    return 0
  fi
  command -v blueutil 2>/dev/null && return 0
  for candidate in "${HOME}/.local/bin/blueutil" /opt/homebrew/bin/blueutil /usr/local/bin/blueutil /opt/local/bin/blueutil; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

# Primary path: call the local background HTTP server (uses locking & logging)
CURL_ARGS=(-sSL --max-time 25 -w "\n%{http_code}")
if [ -n "$AUTH_TOKEN" ]; then
  CURL_ARGS+=(-H "X-Auth-Token: ${AUTH_TOKEN}")
fi

if RAW_OUT="$(curl "${CURL_ARGS[@]}" "http://127.0.0.1:${SERVER_PORT}/connect" 2>/dev/null)"; then
  HTTP_CODE="$(printf '%s\n' "$RAW_OUT" | tail -n 1)"
  BODY="$(printf '%s\n' "$RAW_OUT" | sed '$d')"
  echo "$BODY"
  if [ "$HTTP_CODE" = "200" ]; then
    notify "TWS Switcher" "Switched earphones to MacBook"
    exit 0
  else
    echo "ERROR: Local server returned HTTP ${HTTP_CODE}." >&2
    notify "TWS Switcher" "Failed to connect earphones to MacBook"
    exit 1
  fi
fi

# Fallback path: run directly if the background HTTP server isn't running
echo "Local TWS Switcher server not reachable on port ${SERVER_PORT}; running direct fallback..." >&2

if is_placeholder "$TWS_MAC_ADDRESS"; then
  echo "ERROR: TWS_MAC_ADDRESS is not configured in config.env." >&2
  exit 1
fi

BLUEUTIL="$(find_blueutil || true)"
if [ -z "$BLUEUTIL" ]; then
  echo "ERROR: blueutil not found. Install via: brew install blueutil" >&2
  exit 1
fi

if ! is_placeholder "$MACRODROID_DISCONNECT_WEBHOOK_URL"; then
  curl -fsSL --max-time "$WEBHOOK_TIMEOUT_SECONDS" "$MACRODROID_DISCONNECT_WEBHOOK_URL" >/dev/null 2>&1 || \
    echo "WARNING: Failed to notify Android disconnect webhook; trying Mac connect anyway." >&2
  sleep "$SWITCH_DELAY_SECONDS"
fi

if "$BLUEUTIL" --connect "$TWS_MAC_ADDRESS"; then
  echo "Connected TWS ($TWS_MAC_ADDRESS) to MacBook."
  notify "TWS Switcher" "Switched earphones to MacBook"
  exit 0
else
  echo "ERROR: Failed to connect TWS ($TWS_MAC_ADDRESS)." >&2
  notify "TWS Switcher" "Failed to connect earphones to MacBook"
  exit 1
fi
