#!/usr/bin/env python3
"""
Multi-Device Bluetooth Switcher — MacBook HTTP Server & Audio Watcher

A lightweight, zero-dependency Python 3 background service that bridges your
MacBook (via `blueutil` + macOS CoreAudio) and your Android phone (via
MacroDroid Webhooks) to emulate seamless two-way Bluetooth Multipoint on
standard TWS earphones.

Endpoints:
  GET /disconnect  -> Disconnects TWS from MacBook (and pauses Mac auto-switch)
  GET /connect     -> Tells Android (via Webhook) to disconnect TWS, waits,
                      then connects TWS to MacBook
  GET /status      -> Returns server health, TWS connection state, and audio watcher status
  GET /health      -> Alias for /status
"""

from __future__ import annotations

import ctypes
import hmac
import json
import logging
import os
import re
import shutil
import signal
import struct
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
from typing import Any, Callable, Dict, Optional, Tuple

# ------------------------------------------------------------------------------
# Fallback defaults (overridden by config.env and/or environment variables)
# ------------------------------------------------------------------------------
DEFAULT_TWS_MAC = "<TWS_MAC_ADDRESS>"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
DEFAULT_DISCONNECT_WEBHOOK = "<MACRODROID_DISCONNECT_WEBHOOK_URL>"
DEFAULT_SWITCH_DELAY = 2.0
DEFAULT_WEBHOOK_TIMEOUT = 5.0
DEFAULT_AUTH_TOKEN = ""
DEFAULT_AUTO_SWITCH_ON_MAC_AUDIO = True
DEFAULT_AUTO_SWITCH_DEBOUNCE = 2.0
DEFAULT_AUTO_SWITCH_COOLDOWN = 15.0
DEFAULT_CONNECT_RETRIES = 3
DEFAULT_CONNECT_ATTEMPT_TIMEOUT = 6.0
DEFAULT_CONNECT_RETRY_DELAY = 1.5

MAC_PATTERN = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("tws-switcher")


def parse_bool(value: str, default: bool = False) -> bool:
    norm = value.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    return default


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


class CoreAudioMonitor:
    """Zero-dependency macOS CoreAudio probe to check if audio output is actively playing."""

    def __init__(self) -> None:
        self._ca: Optional[ctypes.CDLL] = None
        if sys.platform == "darwin":
            try:
                self._ca = ctypes.CDLL(
                    "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"
                )
            except OSError as exc:
                logger.warning("Could not load CoreAudio.framework: %s", exc)

        class _AudioObjectPropertyAddress(ctypes.Structure):
            _fields_ = [
                ("mSelector", ctypes.c_uint32),
                ("mScope", ctypes.c_uint32),
                ("mElement", ctypes.c_uint32),
            ]

        self._Address = _AudioObjectPropertyAddress
        self._sel_default_out = struct.unpack(">I", b"dOut")[0]
        self._sel_running_somewhere = struct.unpack(">I", b"gone")[0]
        self._scope_global = struct.unpack(">I", b"glob")[0]

    @property
    def available(self) -> bool:
        return self._ca is not None

    def is_audio_playing(self) -> bool:
        """Return True if the macOS default output device is actively running audio."""
        if self._ca is None:
            return False

        addr_dev = self._Address(self._sel_default_out, self._scope_global, 0)
        dev_id = ctypes.c_uint32(0)
        size = ctypes.c_uint32(ctypes.sizeof(dev_id))
        err = self._ca.AudioObjectGetPropertyData(
            ctypes.c_uint32(1),  # kAudioObjectSystemObject
            ctypes.byref(addr_dev),
            ctypes.c_uint32(0),
            None,
            ctypes.byref(size),
            ctypes.byref(dev_id),
        )
        if err != 0 or dev_id.value == 0:
            return False

        addr_run = self._Address(self._sel_running_somewhere, self._scope_global, 0)
        running = ctypes.c_uint32(0)
        size_run = ctypes.c_uint32(ctypes.sizeof(running))
        err2 = self._ca.AudioObjectGetPropertyData(
            dev_id,
            ctypes.byref(addr_run),
            ctypes.c_uint32(0),
            None,
            ctypes.byref(size_run),
            ctypes.byref(running),
        )
        return err2 == 0 and running.value != 0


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
    auto_switch_on_mac_audio: bool = DEFAULT_AUTO_SWITCH_ON_MAC_AUDIO
    auto_switch_debounce_seconds: float = DEFAULT_AUTO_SWITCH_DEBOUNCE
    auto_switch_cooldown_seconds: float = DEFAULT_AUTO_SWITCH_COOLDOWN
    connect_retries: int = DEFAULT_CONNECT_RETRIES
    connect_attempt_timeout_seconds: float = DEFAULT_CONNECT_ATTEMPT_TIMEOUT
    connect_retry_delay_seconds: float = DEFAULT_CONNECT_RETRY_DELAY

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
            auto_switch_on_mac_audio=parse_bool(
                get(
                    "AUTO_SWITCH_ON_MAC_AUDIO",
                    "true" if DEFAULT_AUTO_SWITCH_ON_MAC_AUDIO else "false",
                ),
                default=DEFAULT_AUTO_SWITCH_ON_MAC_AUDIO,
            ),
            auto_switch_debounce_seconds=float(
                get(
                    "AUTO_SWITCH_MAC_AUDIO_DEBOUNCE_SECONDS",
                    str(DEFAULT_AUTO_SWITCH_DEBOUNCE),
                )
            ),
            auto_switch_cooldown_seconds=float(
                get(
                    "AUTO_SWITCH_COOLDOWN_SECONDS",
                    str(DEFAULT_AUTO_SWITCH_COOLDOWN),
                )
            ),
            connect_retries=max(
                1, int(get("CONNECT_RETRIES", str(DEFAULT_CONNECT_RETRIES)))
            ),
            connect_attempt_timeout_seconds=float(
                get(
                    "CONNECT_ATTEMPT_TIMEOUT_SECONDS",
                    str(DEFAULT_CONNECT_ATTEMPT_TIMEOUT),
                )
            ),
            connect_retry_delay_seconds=float(
                get(
                    "CONNECT_RETRY_DELAY_SECONDS",
                    str(DEFAULT_CONNECT_RETRY_DELAY),
                )
            ),
        )


class BluetoothController:
    """Thread-safe wrapper around `blueutil` and MacroDroid Webhook calls."""

    def __init__(self, config: SwitcherConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._on_disconnect_callbacks: list[Callable[[], None]] = []

    def register_disconnect_listener(self, callback: Callable[[], None]) -> None:
        self._on_disconnect_callbacks.append(callback)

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
                "`blueutil` binary not found. Install it via `brew install blueutil`, "
                "`sudo port install blueutil`, or build from source into ~/.local/bin."
            )
        return blueutil, self.config.tws_mac

    def _run_blueutil(
        self, *args: str, timeout: float = 15.0
    ) -> subprocess.CompletedProcess:
        blueutil, _ = self._require_ready()
        cmd = [blueutil, *args]
        logger.debug("Running command: %s", " ".join(cmd))
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def is_power_on(self) -> bool:
        result = self._run_blueutil("--power")
        if result.returncode != 0:
            # Older/mocked blueutil without --power: assume power is on
            return True
        return result.stdout.strip() == "1"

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
            headers={"User-Agent": "multi-device-bluetooth-switcher/1.1"},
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
            for cb in self._on_disconnect_callbacks:
                try:
                    cb()
                except Exception:  # noqa: BLE001
                    pass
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

    def connect(self, auto_power_on: bool = True) -> Dict[str, Any]:
        with self._lock:
            _, mac = self._require_ready()

            if not self.is_power_on():
                if not auto_power_on:
                    logger.info(
                        "MacBook Bluetooth is OFF; skipping auto-connect."
                    )
                    return {
                        "ok": False,
                        "action": "connect",
                        "mac": mac,
                        "reason": "bluetooth_power_off",
                        "connected": False,
                    }
                logger.info("MacBook Bluetooth is OFF; turning Bluetooth ON...")
                self._run_blueutil("--power", "1")
                time.sleep(0.5)

            logger.info(
                "Switching TWS (%s) to MacBook: notifying Android first...", mac
            )
            webhook_result = self.trigger_android_disconnect()

            delay = max(0.0, self.config.switch_delay_seconds)
            if delay > 0:
                logger.info("Waiting %.2fs for Android to release TWS...", delay)
                time.sleep(delay)

            max_attempts = max(1, self.config.connect_retries)
            attempt_timeout = max(1.0, self.config.connect_attempt_timeout_seconds)
            retry_delay = max(0.0, self.config.connect_retry_delay_seconds)
            last_error = ""
            attempts_used = 0

            for attempt in range(1, max_attempts + 1):
                attempts_used = attempt
                logger.info(
                    "Connecting TWS (%s) to MacBook (attempt %d/%d)...",
                    mac,
                    attempt,
                    max_attempts,
                )
                try:
                    result = self._run_blueutil(
                        "--connect", mac, timeout=attempt_timeout
                    )
                    if result.returncode == 0 and self.is_connected():
                        return {
                            "ok": True,
                            "action": "connect",
                            "mac": mac,
                            "webhook": webhook_result,
                            "delay_seconds": delay,
                            "attempts": attempts_used,
                            "connected": True,
                        }
                    last_error = (
                        f"exit {result.returncode}: "
                        f"{result.stderr.strip() or result.stdout.strip() or 'not connected'}"
                    )
                except subprocess.TimeoutExpired:
                    last_error = f"timed out after {attempt_timeout:.1f}s"
                    # Occasionally macOS finishes connecting right as blueutil times out
                    try:
                        if self.is_connected():
                            logger.info(
                                "TWS (%s) connected right as attempt %d timed out.",
                                mac,
                                attempt,
                            )
                            return {
                                "ok": True,
                                "action": "connect",
                                "mac": mac,
                                "webhook": webhook_result,
                                "delay_seconds": delay,
                                "attempts": attempts_used,
                                "connected": True,
                            }
                    except Exception:  # noqa: BLE001
                        pass

                logger.warning(
                    "Connect attempt %d/%d failed (%s).",
                    attempt,
                    max_attempts,
                    last_error,
                )
                if attempt < max_attempts and retry_delay > 0:
                    logger.info("Retrying connect in %.1fs...", retry_delay)
                    time.sleep(retry_delay)

            raise RuntimeError(
                f"blueutil --connect failed after {attempts_used} attempts "
                f"(last error: {last_error})"
            )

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
            "auto_switch_on_mac_audio": self.config.auto_switch_on_mac_audio,
            "error": error,
        }


class MacAudioWatcher:
    """
    Watches macOS audio output and automatically switches TWS to MacBook when
    sustained audio playback begins (ignoring brief notification dings and
    respecting a cooldown after /disconnect to avoid ping-pong).
    """

    def __init__(
        self,
        controller: BluetoothController,
        is_audio_playing_fn: Optional[Callable[[], bool]] = None,
        poll_interval: float = 0.4,
        rearm_silence_seconds: float = 1.5,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.controller = controller
        self._monitor = CoreAudioMonitor() if is_audio_playing_fn is None else None
        self._is_audio_playing = (
            is_audio_playing_fn
            if is_audio_playing_fn is not None
            else self._monitor.is_audio_playing
        )
        self.poll_interval = poll_interval
        self.rearm_silence_seconds = rearm_silence_seconds
        self._time = time_fn

        self._state_lock = threading.Lock()
        self._armed = True
        self._playing_since: Optional[float] = None
        self._silent_since: Optional[float] = self._time()
        self._last_disconnect_ts: float = -1e9
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.controller.register_disconnect_listener(self.notify_disconnect)

    def notify_disconnect(self) -> None:
        """Disarm current playback session & start cooldown after /disconnect."""
        with self._state_lock:
            self._last_disconnect_ts = self._time()
            self._armed = False
            self._playing_since = None
            self._silent_since = None

    def step(self) -> bool:
        """
        Evaluate one polling tick. Returns True if an auto-switch was attempted.
        Exposed cleanly for deterministic unit testing.
        """
        now = self._time()
        playing = self._is_audio_playing()
        debounce = max(0.0, self.controller.config.auto_switch_debounce_seconds)
        cooldown = max(0.0, self.controller.config.auto_switch_cooldown_seconds)

        should_trigger = False
        with self._state_lock:
            if playing:
                self._silent_since = None
                if self._playing_since is None:
                    self._playing_since = now

                in_cooldown = (now - self._last_disconnect_ts) < cooldown
                sustained = (now - self._playing_since) >= debounce
                if self._armed and sustained and not in_cooldown:
                    # Disarm immediately so we only trigger once per playback session
                    self._armed = False
                    should_trigger = True
            else:
                self._playing_since = None
                if self._silent_since is None:
                    self._silent_since = now
                if not self._armed and (now - self._silent_since) >= self.rearm_silence_seconds:
                    self._armed = True

        if not should_trigger:
            return False

        try:
            if not self.controller.is_power_on():
                logger.info("Mac audio started, but Bluetooth is OFF; skipping auto-switch.")
                return False
            if self.controller.is_connected():
                return False

            logger.info(
                "Sustained Mac audio detected (>= %.1fs); auto-switching TWS to MacBook...",
                debounce,
            )
            self.controller.connect(auto_power_on=False)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Auto-switch on Mac audio failed: %s", exc)
            return True

    def _run_loop(self) -> None:
        logger.info(
            "Mac audio auto-switch watcher enabled (debounce=%.1fs, cooldown=%.1fs)",
            self.controller.config.auto_switch_debounce_seconds,
            self.controller.config.auto_switch_cooldown_seconds,
        )
        while not self._stop_event.is_set():
            try:
                self.step()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Audio watcher tick error: %s", exc)
            self._stop_event.wait(self.poll_interval)

    def start(self) -> None:
        if not self.controller.config.auto_switch_on_mac_audio:
            logger.info("Mac audio auto-switch watcher is disabled in config.")
            return
        if self._monitor is not None and not self._monitor.available:
            logger.warning("CoreAudio unavailable; Mac audio auto-switch disabled.")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="mac-audio-watcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)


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
        try:
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            logger.debug("Client closed connection before receiving response.")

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
    audio_watcher = MacAudioWatcher(server.controller)

    def shutdown_handler(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down server...", signum)
        audio_watcher.stop()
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

    audio_watcher.start()
    try:
        server.serve_forever()
    finally:
        audio_watcher.stop()
        server.server_close()
        logger.info("Server stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
