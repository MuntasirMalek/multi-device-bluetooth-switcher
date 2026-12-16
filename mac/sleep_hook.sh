#!/usr/bin/env bash
# ==============================================================================
# SleepWatcher Hook (~/.sleep)
# Triggered automatically when your MacBook lid closes or enters sleep mode.
# 1. Disconnects TWS earphones from MacBook via `blueutil`
# 2. Calls your Android MacroDroid Sleep Webhook so your phone auto-connects
# ==============================================================================

set -u

export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

LOG_FILE="${HOME}/Library/Logs/tws-switcher-sleep.log"
mkdir -p "$(dirname "$LOG_FILE")" 2>/dev/null || LOG_FILE="/tmp/tws-switcher-sleep.log"

log() {
  printf '%s [sleep_hook] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG_FILE"
}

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

# Load configuration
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

TWS_MAC_ADDRESS="${TWS_MAC_ADDRESS:-<TWS_MAC_ADDRESS>}"
MACRODROID_SLEEP_WEBHOOK_URL="${MACRODROID_SLEEP_WEBHOOK_URL:-<MACRODROID_SLEEP_WEBHOOK_URL>}"
WEBHOOK_TIMEOUT_SECONDS="${WEBHOOK_TIMEOUT_SECONDS:-5}"
SLEEP_ONLY_IF_CONNECTED="${SLEEP_ONLY_IF_CONNECTED:-true}"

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

if is_placeholder "$TWS_MAC_ADDRESS"; then
  log "ERROR: TWS_MAC_ADDRESS is not configured. Check config.env."
  exit 1
fi

BLUEUTIL="$(find_blueutil || true)"
if [ -z "$BLUEUTIL" ]; then
  log "ERROR: blueutil not found in PATH or standard Homebrew/MacPorts locations."
  exit 1
fi

IS_CONNECTED="$("$BLUEUTIL" --is-connected "$TWS_MAC_ADDRESS" 2>/dev/null || echo "0")"

if [ "$SLEEP_ONLY_IF_CONNECTED" = "true" ] && [ "$IS_CONNECTED" != "1" ]; then
  log "TWS ($TWS_MAC_ADDRESS) is not connected to MacBook; skipping sleep handoff."
  exit 0
fi

log "MacBook going to sleep. Disconnecting TWS ($TWS_MAC_ADDRESS)..."
if "$BLUEUTIL" --disconnect "$TWS_MAC_ADDRESS" >> "$LOG_FILE" 2>&1; then
  log "Disconnected TWS ($TWS_MAC_ADDRESS) successfully."
else
  log "WARNING: blueutil --disconnect returned non-zero exit code."
fi

# Give the Bluetooth radio a brief moment to release the device
sleep 0.5

if is_placeholder "$MACRODROID_SLEEP_WEBHOOK_URL"; then
  log "WARNING: MACRODROID_SLEEP_WEBHOOK_URL is not configured; skipping Android notification."
  exit 0
fi

log "Notifying Android MacroDroid sleep webhook..."
if curl -fsSL --max-time "$WEBHOOK_TIMEOUT_SECONDS" "$MACRODROID_SLEEP_WEBHOOK_URL" >/dev/null 2>&1; then
  log "Android sleep webhook triggered successfully."
else
  log "WARNING: Failed to reach Android sleep webhook (phone offline or network already suspending)."
fi

exit 0
