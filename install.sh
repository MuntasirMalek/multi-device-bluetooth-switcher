#!/usr/bin/env bash
# ==============================================================================
# Multi-Device Bluetooth Switcher — macOS Installer
# Sets up config.env, LaunchAgent (launchd), ~/.sleep hook, and sleepwatcher.
# ==============================================================================

set -euo pipefail

REPO_DIR="$(cd -P "$(dirname "$0")" && pwd)"
CONFIG_FILE="${REPO_DIR}/config.env"
PLIST_TEMPLATE="${REPO_DIR}/mac/com.tws.switcher.plist.template"
PLIST_DEST="${HOME}/Library/LaunchAgents/com.tws.switcher.plist"
LOG_DIR="${HOME}/Library/Logs"
SLEEP_DEST="${HOME}/.sleep"
USER_UID="$(id -u)"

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

if ! command -v blueutil >/dev/null 2>&1 && \
   [ ! -x "/opt/homebrew/bin/blueutil" ] && \
   [ ! -x "/usr/local/bin/blueutil" ] && \
   [ ! -x "/opt/local/bin/blueutil" ]; then
  echo "WARNING: 'blueutil' was not found."
  if command -v brew >/dev/null 2>&1; then
    echo "Installing blueutil via Homebrew..."
    brew install blueutil
  else
    echo "Please install Homebrew (https://brew.sh) and run: brew install blueutil sleepwatcher"
    exit 1
  fi
fi

if ! command -v sleepwatcher >/dev/null 2>&1 && \
   [ ! -x "/opt/homebrew/sbin/sleepwatcher" ] && \
   [ ! -x "/opt/homebrew/opt/sleepwatcher/sbin/sleepwatcher" ] && \
   [ ! -x "/usr/local/sbin/sleepwatcher" ] && \
   [ ! -x "/usr/local/opt/sleepwatcher/sbin/sleepwatcher" ] && \
   [ ! -x "/opt/local/sbin/sleepwatcher" ]; then
  echo "WARNING: 'sleepwatcher' was not found."
  if command -v brew >/dev/null 2>&1; then
    echo "Installing sleepwatcher via Homebrew..."
    brew install sleepwatcher
  else
    echo "Please install sleepwatcher: brew install sleepwatcher"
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
  blueutil --paired 2>/dev/null || true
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

# 6. Start sleepwatcher service via Homebrew if available
if command -v brew >/dev/null 2>&1; then
  brew services restart sleepwatcher || brew services start sleepwatcher || true
  echo "✓ Started sleepwatcher via Homebrew services"
else
  echo "NOTE: Start sleepwatcher manually via launchd if not using Homebrew."
fi

# 7. Print connection info for MacroDroid
LOCAL_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "<MAC_LOCAL_IP>")"
LOCAL_HOST="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
PORT="${SERVER_PORT:-8765}"

echo ""
echo "=================================================================="
echo " Setup Complete!"
echo "=================================================================="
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
