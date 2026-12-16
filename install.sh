#!/usr/bin/env bash
# ==============================================================================
# Multi-Device Bluetooth Switcher — macOS Installer
# Supports Apple Silicon & Intel Macs via Homebrew, MacPorts, or Source Builds.
# Sets up config.env, LaunchAgents (launchd), ~/.sleep hook, and sleepwatcher.
# ==============================================================================

set -euo pipefail

export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:/opt/local/bin:/opt/local/sbin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

REPO_DIR="$(cd -P "$(dirname "$0")" && pwd)"
CONFIG_FILE="${REPO_DIR}/config.env"
PLIST_TEMPLATE="${REPO_DIR}/mac/com.tws.switcher.plist.template"
PLIST_DEST="${HOME}/Library/LaunchAgents/com.tws.switcher.plist"
SLEEPWATCHER_PLIST_TEMPLATE="${REPO_DIR}/mac/com.tws.sleepwatcher.plist.template"
SLEEPWATCHER_PLIST_DEST="${HOME}/Library/LaunchAgents/com.tws.sleepwatcher.plist"
LOG_DIR="${HOME}/Library/Logs"
SLEEP_DEST="${HOME}/.sleep"
USER_UID="$(id -u)"

find_blueutil() {
  command -v blueutil 2>/dev/null && return 0
  for candidate in "${HOME}/.local/bin/blueutil" /opt/homebrew/bin/blueutil /usr/local/bin/blueutil /opt/local/bin/blueutil; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

find_sleepwatcher() {
  command -v sleepwatcher 2>/dev/null && return 0
  for candidate in \
    "${HOME}/.local/bin/sleepwatcher" \
    /opt/homebrew/sbin/sleepwatcher \
    /opt/homebrew/opt/sleepwatcher/sbin/sleepwatcher \
    /usr/local/sbin/sleepwatcher \
    /usr/local/opt/sleepwatcher/sbin/sleepwatcher \
    /opt/local/sbin/sleepwatcher; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

echo "==> Multi-Device Bluetooth Switcher — macOS Setup"
echo ""

# 1. Check dependencies
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required. Install Xcode Command Line Tools: xcode-select --install"
  exit 1
fi

PYTHON_PATH="$(command -v python3)"
# Prefer system /usr/bin/python3 if available so LaunchAgent doesn't depend on a virtualenv
if [ -x "/usr/bin/python3" ]; then
  PYTHON_PATH="/usr/bin/python3"
fi

BLUEUTIL_BIN="$(find_blueutil || true)"
if [ -z "$BLUEUTIL_BIN" ]; then
  echo "WARNING: 'blueutil' was not found."
  if command -v brew >/dev/null 2>&1; then
    echo "Installing blueutil via Homebrew..."
    brew install blueutil
    BLUEUTIL_BIN="$(find_blueutil || true)"
  elif command -v port >/dev/null 2>&1; then
    echo "MacPorts detected. Please install prerequisites first:"
    echo "  sudo port install blueutil sleepwatcher"
    exit 1
  else
    echo "Install blueutil using one of these methods (see README.md for full steps):"
    echo "  - Homebrew:    brew install blueutil sleepwatcher"
    echo "  - MacPorts:    sudo port install blueutil sleepwatcher"
    echo "  - From source: https://github.com/toy/blueutil (make && sudo make install)"
    exit 1
  fi
fi

SLEEPWATCHER_BIN="$(find_sleepwatcher || true)"
if [ -z "$SLEEPWATCHER_BIN" ]; then
  echo "WARNING: 'sleepwatcher' was not found (optional if you only want manual/audio switching)."
  if command -v brew >/dev/null 2>&1; then
    echo "Installing sleepwatcher via Homebrew..."
    brew install sleepwatcher
    SLEEPWATCHER_BIN="$(find_sleepwatcher || true)"
  elif command -v port >/dev/null 2>&1; then
    echo "Tip (MacPorts): Install sleepwatcher for lid-close auto-switch:"
    echo "  sudo port install sleepwatcher"
  else
    echo "Tip: See README.md for installing sleepwatcher without Homebrew (MacPorts / Source / Hammerspoon)."
  fi
fi

# 2. Ensure scripts are executable
chmod +x "${REPO_DIR}/mac/server.py" \
         "${REPO_DIR}/mac/sleep_hook.sh" \
         "${REPO_DIR}/mac/switch_to_mac.sh" \
         "${REPO_DIR}/uninstall.sh"

# 3. Create config.env if missing
if [ ! -f "$CONFIG_FILE" ]; then
  cp "${REPO_DIR}/config.env.example" "$CONFIG_FILE"
  echo ""
  echo "Created ${CONFIG_FILE} from config.env.example."
  echo ""
  echo "Paired Bluetooth devices on this Mac:"
  "$BLUEUTIL_BIN" --paired 2>/dev/null || true
  echo ""
  echo "ACTION REQUIRED:"
  echo "  1. Open ${CONFIG_FILE} and set:"
  echo "     - TWS_MAC_ADDRESS"
  echo "     - MACRODROID_DISCONNECT_WEBHOOK_URL"
  echo "     - MACRODROID_SLEEP_WEBHOOK_URL"
  echo "  2. Re-run ./install.sh to load the background services."
  exit 0
fi

# Validate config isn't still using placeholder MAC
# shellcheck disable=SC1090
source "$CONFIG_FILE"
case "${TWS_MAC_ADDRESS:-}" in
  ""|\<*\>)
    echo "ERROR: Please edit ${CONFIG_FILE} and replace <TWS_MAC_ADDRESS> with your real TWS MAC address first."
    exit 1
    ;;
esac

# 4. Install LaunchAgent for the Python HTTP Server
mkdir -p "${HOME}/Library/LaunchAgents" "$LOG_DIR"

sed \
  -e "s|__PYTHON_PATH__|${PYTHON_PATH}|g" \
  -e "s|__INSTALL_DIR__|${REPO_DIR}|g" \
  -e "s|__CONFIG_PATH__|${CONFIG_FILE}|g" \
  -e "s|__LOG_DIR__|${LOG_DIR}|g" \
  -e "s|__HOME__|${HOME}|g" \
  "$PLIST_TEMPLATE" > "$PLIST_DEST"

plutil -lint "$PLIST_DEST" >/dev/null

# Reload LaunchAgent cleanly
launchctl bootout "gui/${USER_UID}" "$PLIST_DEST" 2>/dev/null || true
launchctl bootstrap "gui/${USER_UID}" "$PLIST_DEST"
echo "✓ Loaded LaunchAgent: ${PLIST_DEST}"

# 5. Install ~/.sleep hook (safely backing up any existing file)
if [ -L "$SLEEP_DEST" ]; then
  rm -f "$SLEEP_DEST"
elif [ -e "$SLEEP_DEST" ]; then
  BACKUP="${SLEEP_DEST}.backup.$(date +%Y%m%d%H%M%S)"
  mv "$SLEEP_DEST" "$BACKUP"
  echo "Backed up existing ~/.sleep to ${BACKUP}"
fi
ln -s "${REPO_DIR}/mac/sleep_hook.sh" "$SLEEP_DEST"
chmod +x "${REPO_DIR}/mac/sleep_hook.sh"
echo "✓ Linked ${SLEEP_DEST} -> ${REPO_DIR}/mac/sleep_hook.sh"

# 6. Start sleepwatcher (works with Homebrew, MacPorts, or source build!)
if [ -n "$SLEEPWATCHER_BIN" ]; then
  if command -v brew >/dev/null 2>&1 && brew list sleepwatcher >/dev/null 2>&1; then
    brew services restart sleepwatcher || brew services start sleepwatcher || true
    echo "✓ Started sleepwatcher via Homebrew services"
  else
    sed \
      -e "s|__SLEEPWATCHER_PATH__|${SLEEPWATCHER_BIN}|g" \
      -e "s|__SLEEP_HOOK_PATH__|${SLEEP_DEST}|g" \
      -e "s|__LOG_DIR__|${LOG_DIR}|g" \
      -e "s|__HOME__|${HOME}|g" \
      "$SLEEPWATCHER_PLIST_TEMPLATE" > "$SLEEPWATCHER_PLIST_DEST"

    plutil -lint "$SLEEPWATCHER_PLIST_DEST" >/dev/null
    launchctl bootout "gui/${USER_UID}" "$SLEEPWATCHER_PLIST_DEST" 2>/dev/null || true
    launchctl bootstrap "gui/${USER_UID}" "$SLEEPWATCHER_PLIST_DEST"
    echo "✓ Loaded sleepwatcher LaunchAgent (${SLEEPWATCHER_BIN}): ${SLEEPWATCHER_PLIST_DEST}"
  fi
else
  echo "- Skipped sleepwatcher daemon (binary not installed yet)"
fi

# 7. Print connection info for MacroDroid
LOCAL_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "<MAC_LOCAL_IP>")"
LOCAL_HOST="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
PORT="${SERVER_PORT:-8765}"

echo ""
echo "=================================================================="
echo " Setup Complete!"
echo "=================================================================="
echo " blueutil binary:    ${BLUEUTIL_BIN}"
echo " sleepwatcher bin:   ${SLEEPWATCHER_BIN:-not installed}"
echo " Mac Server Status:  curl http://127.0.0.1:${PORT}/status"
echo " Switch to MacBook:  ${REPO_DIR}/mac/switch_to_mac.sh"
echo ""
echo " Use this URL in MacroDroid (Switch to Phone -> HTTP GET):"
echo "   http://${LOCAL_IP}:${PORT}/disconnect"
echo "   (or mDNS: http://${LOCAL_HOST}.local:${PORT}/disconnect)"
echo ""
echo " Logs:"
echo "   Server: ${LOG_DIR}/tws-switcher.out.log"
echo "   Errors: ${LOG_DIR}/tws-switcher.err.log"
echo "   Sleep:  ${LOG_DIR}/tws-switcher-sleep.log"
echo "=================================================================="
