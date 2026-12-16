#!/usr/bin/env bash
# ==============================================================================
# Multi-Device Bluetooth Switcher — macOS Uninstaller
# Cleanly unloads LaunchAgents and removes the ~/.sleep symlink.
# ==============================================================================

set -euo pipefail

REPO_DIR="$(cd -P "$(dirname "$0")" && pwd)"
PLIST_DEST="${HOME}/Library/LaunchAgents/com.tws.switcher.plist"
SLEEPWATCHER_PLIST_DEST="${HOME}/Library/LaunchAgents/com.tws.sleepwatcher.plist"
SLEEP_DEST="${HOME}/.sleep"
USER_UID="$(id -u)"

echo "==> Uninstalling Multi-Device Bluetooth Switcher..."

if [ -f "$PLIST_DEST" ]; then
  launchctl bootout "gui/${USER_UID}" "$PLIST_DEST" 2>/dev/null || true
  rm -f "$PLIST_DEST"
  echo "✓ Unloaded and removed ${PLIST_DEST}"
else
  echo "- Switcher LaunchAgent plist not found (already removed)"
fi

if [ -f "$SLEEPWATCHER_PLIST_DEST" ]; then
  launchctl bootout "gui/${USER_UID}" "$SLEEPWATCHER_PLIST_DEST" 2>/dev/null || true
  rm -f "$SLEEPWATCHER_PLIST_DEST"
  echo "✓ Unloaded and removed ${SLEEPWATCHER_PLIST_DEST}"
fi

if [ -L "$SLEEP_DEST" ]; then
  TARGET="$(readlink "$SLEEP_DEST")"
  if [ "$TARGET" = "${REPO_DIR}/mac/sleep_hook.sh" ]; then
    rm -f "$SLEEP_DEST"
    echo "✓ Removed symlink ${SLEEP_DEST}"
  else
    echo "- Leaving ${SLEEP_DEST} intact (points to ${TARGET})"
  fi
fi

if command -v brew >/dev/null 2>&1 && brew list sleepwatcher >/dev/null 2>&1; then
  echo "Note: To stop Homebrew sleepwatcher as well, run: brew services stop sleepwatcher"
fi

echo "Done! Your config.env was preserved in ${REPO_DIR}/config.env."
