#!/usr/bin/env python3
"""
Multi-Device Bluetooth Switcher — MacBook HTTP Server

A lightweight, zero-dependency Python 3 HTTP server that bridges your MacBook
(via `blueutil`) and your Android phone (via MacroDroid Webhooks) to emulate
Bluetooth Multipoint on standard TWS earphones.

Endpoints:
  GET /disconnect  -> Disconnects TWS from MacBook
  GET /connect     -> Tells Android (via Webhook) to disconnect TWS, waits,
                      then connects TWS to MacBook
  GET /status      -> Returns server health and current TWS connection state
  GET /health      -> Alias for /status
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

# ------------------------------------------------------------------------------
# Fallback defaults (overridden by config.env and/or environment variables)
# ------------------------------------------------------------------------------
DEFAULT_TWS_MAC = "<TWS_MAC_ADDRESS>"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
DEFAULT_DISCONNECT_WEBHOOK = "<MACRODROID_DISCONNECT_WEBHOOK_URL>"
DEFAULT_SWITCH_DELAY = 1.0
DEFAULT_WEBHOOK_TIMEOUT = 5.0
DEFAULT_AUTH_TOKEN = ""

MAC_PATTERN = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("tws-switcher")


def parse_env_file(path: Path) -> Dict[str, str]:
    """Parse a simple KEY=VALUE config file without external dependencies."""
    values: Dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        values[key] = val
    return values


def find_config_file() -> Optional[Path]:
    """Locate config.env from explicit env var, repo root, script dir, or ~/.config."""
    candidates = []
    env_path = os.environ.get("TWS_SWITCHER_CONFIG", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())

    script_dir = Path(__file__).resolve().parent
    candidates.extend([
        script_dir.parent / "config.env",
        script_dir / "config.env",
        Path.home() / ".config" / "tws-switcher" / "config.env",
    ])

    for path in candidates:
        if path.is_file():
            return path
    return None


def find_blueutil(explicit_path: str = "") -> Optional[str]:
    """Locate the `blueutil` executable even under launchd's minimal PATH."""
    if explicit_path:
        expanded = os.path.expanduser(explicit_path)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded

    found = shutil.which("blueutil")
    if found:
        return found

    for candidate in (
        str(Path.home() / ".local" / "bin" / "blueutil"),
        "/opt/homebrew/bin/blueutil",
        "/usr/local/bin/blueutil",
        "/opt/local/bin/blueutil",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def is_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or (stripped.startswith("<") and stripped.endswith(">"))


@dataclass
class SwitcherConfig:
    tws_mac: str
    host: str
    port: int
    macrodroid_disconnect_webhook: str
    switch_delay_seconds: float
    webhook_timeout_seconds: float
    auth_token: str
    blueutil_path: str

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "SwitcherConfig":
        file_values: Dict[str, str] = {}
        resolved_path = config_path or find_config_file()
        if resolved_path:
            logger.info("Loading configuration from %s", resolved_path)
            file_values = parse_env_file(resolved_path)

        def get(key: str, default: str) -> str:
            # Explicit process environment variables take precedence over config.env
            if key in os.environ and os.environ[key] != "":
                return os.environ[key]
            return file_values.get(key, default)

        return cls(
            tws_mac=get("TWS_MAC_ADDRESS", DEFAULT_TWS_MAC).strip(),
            host=get("SERVER_HOST", DEFAULT_HOST).strip(),
            port=int(get("SERVER_PORT", str(DEFAULT_PORT))),
            macrodroid_disconnect_webhook=get(
                "MACRODROID_DISCONNECT_WEBHOOK_URL", DEFAULT_DISCONNECT_WEBHOOK
            ).strip(),
            switch_delay_seconds=float(
                get("SWITCH_DELAY_SECONDS", str(DEFAULT_SWITCH_DELAY))
            ),
            webhook_timeout_seconds=float(
                get("WEBHOOK_TIMEOUT_SECONDS", str(DEFAULT_WEBHOOK_TIMEOUT))
            ),
            auth_token=get("AUTH_TOKEN", DEFAULT_AUTH_TOKEN).strip(),
            blueutil_path=get("BLUEUTIL_PATH", "").strip(),
        )


class BluetoothController:
    """Thread-safe wrapper around `blueutil` and MacroDroid Webhook calls."""

    def __init__(self, config: SwitcherConfig) -> None:
        self.config = config
        self._lock = threading.Lock()

    def _require_ready(self) -> Tuple[str, str]:
        if is_placeholder(self.config.tws_mac) or not MAC_PATTERN.match(
            self.config.tws_mac
        ):
            raise RuntimeError(
                f"Invalid or unconfigured TWS_MAC_ADDRESS: {self.config.tws_mac!r}. "
                "Set it in config.env (run `blueutil --paired` to find it)."
            )

        blueutil = find_blueutil(self.config.blueutil_path)
        if not blueutil:
            raise RuntimeError(
                "`blueutil` binary not found. Install it via `brew install blueutil` "
                "or set BLUEUTIL_PATH in config.env."
            )
        return blueutil, self.config.tws_mac

    def _run_blueutil(self, *args: str) -> subprocess.CompletedProcess:
        blueutil, _ = self._require_ready()
        cmd = [blueutil, *args]
        logger.debug("Running command: %s", " ".join(cmd))
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def is_connected(self) -> bool:
        _, mac = self._require_ready()
        result = self._run_blueutil("--is-connected", mac)
        if result.returncode != 0:
            raise RuntimeError(
                f"blueutil --is-connected failed (exit {result.returncode}): "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
        return result.stdout.strip() == "1"

    def trigger_android_disconnect(self) -> Dict[str, Any]:
        url = self.config.macrodroid_disconnect_webhook
        if is_placeholder(url):
            logger.warning(
                "MACRODROID_DISCONNECT_WEBHOOK_URL is not configured; skipping webhook."
            )
            return {"sent": False, "reason": "webhook_not_configured"}

        req = urllib.request.Request(
            url,
            method="GET",
            headers={"User-Agent": "multi-device-bluetooth-switcher/1.0"},
        )
        try:
            with urllib.request.urlopen(
                req, timeout=self.config.webhook_timeout_seconds
            ) as resp:
                status_code = resp.getcode()
                logger.info(
                    "Sent disconnect webhook to Android (HTTP %s)", status_code
                )
                return {"sent": True, "http_status": status_code}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("Failed to reach MacroDroid webhook: %s", exc)
            return {"sent": False, "error": str(exc)}

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            _, mac = self._require_ready()
            was_connected = self.is_connected()
            logger.info("Disconnecting TWS (%s) from MacBook...", mac)
            result = self._run_blueutil("--disconnect", mac)
            if result.returncode != 0:
                raise RuntimeError(
                    f"blueutil --disconnect failed (exit {result.returncode}): "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )
            connected_now = self.is_connected()
            return {
                "ok": True,
                "action": "disconnect",
                "mac": mac,
                "was_connected": was_connected,
                "connected": connected_now,
            }

    def connect(self) -> Dict[str, Any]:
        with self._lock:
            _, mac = self._require_ready()
            logger.info(
                "Switching TWS (%s) to MacBook: notifying Android first...", mac
            )
            webhook_result = self.trigger_android_disconnect()

            delay = max(0.0, self.config.switch_delay_seconds)
            if delay > 0:
                logger.info("Waiting %.2fs for Android to release TWS...", delay)
                time.sleep(delay)

            logger.info("Connecting TWS (%s) to MacBook...", mac)
            result = self._run_blueutil("--connect", mac)
            if result.returncode != 0:
                raise RuntimeError(
                    f"blueutil --connect failed (exit {result.returncode}): "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )
            connected_now = self.is_connected()
            return {
                "ok": True,
                "action": "connect",
                "mac": mac,
                "webhook": webhook_result,
                "delay_seconds": delay,
                "connected": connected_now,
            }

    def status(self) -> Dict[str, Any]:
        blueutil = find_blueutil(self.config.blueutil_path)
        mac_valid = not is_placeholder(self.config.tws_mac) and bool(
            MAC_PATTERN.match(self.config.tws_mac)
        )
        connected: Optional[bool] = None
        error: Optional[str] = None
        if blueutil and mac_valid:
            try:
                connected = self.is_connected()
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
        return {
            "ok": error is None and blueutil is not None and mac_valid,
            "mac": self.config.tws_mac,
            "mac_configured": mac_valid,
            "blueutil_found": blueutil is not None,
            "connected": connected,
            "error": error,
        }


class SwitcherHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        controller: BluetoothController,
    ) -> None:
        self.controller = controller
        super().__init__(server_address, SwitcherRequestHandler)


class SwitcherRequestHandler(BaseHTTPRequestHandler):
    server: SwitcherHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.info("%s - %s", self.client_address[0], format % args)

    def _send_json(self, status: HTTPStatus, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_authorized(self, parsed_url: urllib.parse.ParseResult) -> bool:
        expected = self.server.controller.config.auth_token
        if not expected:
            return True
        header_token = self.headers.get("X-Auth-Token", "")
        if header_token and hmac.compare_digest(header_token, expected):
            return True
        query = urllib.parse.parse_qs(parsed_url.query)
        query_tokens = query.get("token", [])
        return bool(
            query_tokens and hmac.compare_digest(query_tokens[0], expected)
        )

    def _handle_request(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"

        if route in ("/", "/health", "/status"):
            self._send_json(HTTPStatus.OK, self.server.controller.status())
            return

        if route not in ("/disconnect", "/connect"):
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "ok": False,
                    "error": f"Unknown endpoint: {route}",
                    "endpoints": ["/disconnect", "/connect", "/status"],
                },
            )
            return

        if not self._is_authorized(parsed):
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"ok": False, "error": "Unauthorized: invalid or missing token"},
            )
            return

        try:
            if route == "/disconnect":
                result = self.server.controller.disconnect()
            else:
                result = self.server.controller.connect()
            self._send_json(HTTPStatus.OK, result)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error handling %s", route)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"ok": False, "action": route.lstrip("/"), "error": str(exc)},
            )

    def do_GET(self) -> None:  # noqa: N802
        self._handle_request()

    def do_POST(self) -> None:  # noqa: N802
        self._handle_request()


def create_server(config: Optional[SwitcherConfig] = None) -> SwitcherHTTPServer:
    cfg = config or SwitcherConfig.load()
    controller = BluetoothController(cfg)
    return SwitcherHTTPServer((cfg.host, cfg.port), controller)


def main() -> int:
    config = SwitcherConfig.load()
    server = create_server(config)

    def shutdown_handler(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down server...", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    logger.info(
        "TWS Switcher Server listening on http://%s:%d (TWS MAC: %s)",
        config.host,
        config.port,
        config.tws_mac,
    )
    if is_placeholder(config.tws_mac):
        logger.warning(
            "TWS_MAC_ADDRESS is still a placeholder! Update config.env before switching."
        )

    try:
        server.serve_forever()
    finally:
        server.server_close()
        logger.info("Server stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
