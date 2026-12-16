#!/usr/bin/env python3
"""Automated unit and integration tests for Multi-Device Bluetooth Switcher."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "mac"))

import server as switcher_server  # noqa: E402


MOCK_BLUEUTIL_SCRIPT = """#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

state_file = Path(os.environ["MOCK_BT_STATE_FILE"])
log_file = Path(os.environ["MOCK_BT_LOG_FILE"])

state = json.loads(state_file.read_text()) if state_file.exists() else {"connected": False}

args = sys.argv[1:]
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({"ts": time.time(), "args": args}) + "\\n")

if len(args) >= 1 and args[0] == "--power":
    if len(args) >= 2:
        state["power"] = args[1] == "1"
        state_file.write_text(json.dumps(state))
        sys.exit(0)
    print("1" if state.get("power", True) else "0")
    sys.exit(0)
elif len(args) >= 2 and args[0] == "--is-connected":
    print("1" if state.get("connected") else "0")
    sys.exit(0)
elif len(args) >= 2 and args[0] == "--disconnect":
    state["connected"] = False
    state_file.write_text(json.dumps(state))
    sys.exit(0)
elif len(args) >= 2 and args[0] == "--connect":
    fail_left = int(state.get("connect_fail_count", 0))
    hang_left = int(state.get("connect_hang_count", 0))
    if hang_left > 0:
        state["connect_hang_count"] = hang_left - 1
        state_file.write_text(json.dumps(state))
        time.sleep(5.0)
        sys.exit(1)
    if fail_left > 0:
        state["connect_fail_count"] = fail_left - 1
        state_file.write_text(json.dumps(state))
        sys.stderr.write("Failed to connect (device busy)\\n")
        sys.exit(1)
    state["connected"] = True
    state_file.write_text(json.dumps(state))
    sys.exit(0)
else:
    sys.stderr.write(f"Unknown mock blueutil args: {args}\\n")
    sys.exit(2)
"""


class MockWebhookRecorder:
    """Tiny local HTTP server simulating MacroDroid Cloud Webhooks."""

    def __init__(self) -> None:
        self.hits = []
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass

            def do_GET(self):  # noqa: N802
                recorder.hits.append({"path": self.path, "ts": time.time()})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class SwitcherTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)

        self.state_file = self.tmp / "bt_state.json"
        self.log_file = self.tmp / "bt_log.jsonl"
        self.state_file.write_text(json.dumps({"connected": True}))

        self.mock_blueutil = self.tmp / "blueutil"
        self.mock_blueutil.write_text(MOCK_BLUEUTIL_SCRIPT)
        self.mock_blueutil.chmod(
            self.mock_blueutil.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        )

        self._old_env = {
            "MOCK_BT_STATE_FILE": os.environ.get("MOCK_BT_STATE_FILE"),
            "MOCK_BT_LOG_FILE": os.environ.get("MOCK_BT_LOG_FILE"),
        }
        os.environ["MOCK_BT_STATE_FILE"] = str(self.state_file)
        os.environ["MOCK_BT_LOG_FILE"] = str(self.log_file)

        self.webhook = MockWebhookRecorder()

    def tearDown(self) -> None:
        self.webhook.close()
        for key, old_val in self._old_env.items():
            if old_val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_val
        self.tmpdir.cleanup()

    def _start_server(self, auth_token: str = "", webhook_url: str = "", delay: float = 0.15):
        cfg = switcher_server.SwitcherConfig(
            tws_mac="aa-bb-cc-dd-ee-ff",
            host="127.0.0.1",
            port=0,
            macrodroid_disconnect_webhook=webhook_url or self.webhook.url("/tws_disconnect"),
            switch_delay_seconds=delay,
            webhook_timeout_seconds=2.0,
            auth_token=auth_token,
            blueutil_path=str(self.mock_blueutil),
        )
        srv = switcher_server.create_server(cfg)
        port = srv.server_address[1]
        thread = threading.Thread(
            target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return port

    def _http_json(self, url: str, headers=None):
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.getcode(), json.loads(resp.read().decode("utf-8"))

    def test_status_disconnect_and_connect_order(self) -> None:
        port = self._start_server(delay=0.2)

        code, status = self._http_json(f"http://127.0.0.1:{port}/status")
        self.assertEqual(code, 200)
        self.assertTrue(status["ok"])
        self.assertTrue(status["connected"])

        code, res = self._http_json(f"http://127.0.0.1:{port}/disconnect")
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertTrue(res["was_connected"])
        self.assertFalse(res["connected"])

        # Connect: must call Android disconnect webhook FIRST, wait ~0.2s, then run blueutil --connect
        code, res = self._http_json(f"http://127.0.0.1:{port}/connect")
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertTrue(res["connected"])
        self.assertTrue(res["webhook"]["sent"])
        self.assertEqual(len(self.webhook.hits), 1)
        self.assertEqual(self.webhook.hits[0]["path"], "/tws_disconnect")

        bt_events = [
            json.loads(line)
            for line in self.log_file.read_text().splitlines()
            if line.strip()
        ]
        connect_events = [e for e in bt_events if e["args"][0] == "--connect"]
        self.assertEqual(len(connect_events), 1)
        elapsed = connect_events[0]["ts"] - self.webhook.hits[0]["ts"]
        self.assertGreaterEqual(elapsed, 0.15)

    def test_connect_proceeds_even_if_webhook_unreachable(self) -> None:
        self.state_file.write_text(json.dumps({"connected": False}))
        port = self._start_server(webhook_url="http://127.0.0.1:1/unreachable", delay=0.05)

        code, res = self._http_json(f"http://127.0.0.1:{port}/connect")
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertFalse(res["webhook"]["sent"])
        self.assertTrue(res["connected"])

    def test_auth_token_enforcement(self) -> None:
        port = self._start_server(auth_token="super-secret-123", delay=0.05)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/disconnect", timeout=5)
        self.assertEqual(ctx.exception.code, 401)

        # Query token works
        code, res = self._http_json(
            f"http://127.0.0.1:{port}/disconnect?token=super-secret-123"
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])

        # Header token works
        code, res = self._http_json(
            f"http://127.0.0.1:{port}/connect",
            headers={"X-Auth-Token": "super-secret-123"},
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])

    def test_sleep_hook_respects_connected_state(self) -> None:
        cfg_file = self.tmp / "config.env"
        cfg_file.write_text(
            f'TWS_MAC_ADDRESS="aa-bb-cc-dd-ee-ff"\n'
            f'MACRODROID_SLEEP_WEBHOOK_URL="{self.webhook.url("/mac_sleep_connect")}"\n'
            f'SLEEP_ONLY_IF_CONNECTED="true"\n'
            f'BLUEUTIL_PATH="{self.mock_blueutil}"\n'
        )
        env = os.environ.copy()
        env["TWS_SWITCHER_CONFIG"] = str(cfg_file)
        env["HOME"] = str(self.tmp)

        # Case 1: disconnected -> should NOT trigger sleep webhook
        self.state_file.write_text(json.dumps({"connected": False}))
        res = subprocess.run(
            ["bash", str(REPO_ROOT / "mac" / "sleep_hook.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.webhook.hits), 0)

        # Case 2: connected -> must disconnect AND trigger sleep webhook
        self.state_file.write_text(json.dumps({"connected": True}))
        res = subprocess.run(
            ["bash", str(REPO_ROOT / "mac" / "sleep_hook.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.webhook.hits), 1)
        self.assertEqual(self.webhook.hits[0]["path"], "/mac_sleep_connect")
        self.assertFalse(json.loads(self.state_file.read_text())["connected"])

    def test_switch_to_mac_script_against_server(self) -> None:
        self.state_file.write_text(json.dumps({"connected": False}))
        port = self._start_server(auth_token="tok42", delay=0.05)

        cfg_file = self.tmp / "config.env"
        cfg_file.write_text(
            f'TWS_MAC_ADDRESS="aa-bb-cc-dd-ee-ff"\n'
            f'SERVER_PORT="{port}"\n'
            f'AUTH_TOKEN="tok42"\n'
            f'NOTIFY_ON_SWITCH="false"\n'
            f'BLUEUTIL_PATH="{self.mock_blueutil}"\n'
        )
        env = os.environ.copy()
        env["TWS_SWITCHER_CONFIG"] = str(cfg_file)

        res = subprocess.run(
            ["bash", str(REPO_ROOT / "mac" / "switch_to_mac.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["connected"])

    def test_switch_to_mac_fallback_when_server_stopped(self) -> None:
        self.state_file.write_text(json.dumps({"connected": False}))
        cfg_file = self.tmp / "config.env"
        cfg_file.write_text(
            f'TWS_MAC_ADDRESS="aa-bb-cc-dd-ee-ff"\n'
            f'SERVER_PORT="1"\n'
            f'MACRODROID_DISCONNECT_WEBHOOK_URL="{self.webhook.url("/tws_disconnect")}"\n'
            f'SWITCH_DELAY_SECONDS="0.05"\n'
            f'NOTIFY_ON_SWITCH="false"\n'
            f'BLUEUTIL_PATH="{self.mock_blueutil}"\n'
        )
        env = os.environ.copy()
        env["TWS_SWITCHER_CONFIG"] = str(cfg_file)

        res = subprocess.run(
            ["bash", str(REPO_ROOT / "mac" / "switch_to_mac.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.webhook.hits), 1)
        self.assertEqual(self.webhook.hits[0]["path"], "/tws_disconnect")
        self.assertTrue(json.loads(self.state_file.read_text())["connected"])

    def test_mac_audio_watcher_debounce_and_cooldown(self) -> None:
        self.state_file.write_text(json.dumps({"connected": False, "power": True}))
        cfg = switcher_server.SwitcherConfig(
            tws_mac="aa-bb-cc-dd-ee-ff",
            host="127.0.0.1",
            port=0,
            macrodroid_disconnect_webhook=self.webhook.url("/tws_disconnect"),
            switch_delay_seconds=0.01,
            webhook_timeout_seconds=2.0,
            auth_token="",
            blueutil_path=str(self.mock_blueutil),
            auto_switch_on_mac_audio=True,
            auto_switch_debounce_seconds=2.0,
            auto_switch_cooldown_seconds=15.0,
        )
        controller = switcher_server.BluetoothController(cfg)

        now = [100.0]
        playing = [False]
        watcher = switcher_server.MacAudioWatcher(
            controller,
            is_audio_playing_fn=lambda: playing[0],
            rearm_silence_seconds=1.5,
            time_fn=lambda: now[0],
        )

        # 1. Short 1.0s notification sound must NOT trigger switch
        playing[0] = True
        self.assertFalse(watcher.step())
        now[0] += 1.0
        self.assertFalse(watcher.step())
        playing[0] = False
        now[0] += 0.5
        self.assertFalse(watcher.step())
        self.assertEqual(len(self.webhook.hits), 0)
        self.assertFalse(json.loads(self.state_file.read_text())["connected"])

        # 2. Sustained >= 2.0s audio triggers ONCE and connects to MacBook
        playing[0] = True
        now[0] += 1.0
        self.assertFalse(watcher.step())
        now[0] += 2.1
        self.assertTrue(watcher.step())
        self.assertEqual(len(self.webhook.hits), 1)
        self.assertTrue(json.loads(self.state_file.read_text())["connected"])

        # 3. Continuing to play does NOT re-trigger
        now[0] += 5.0
        self.assertFalse(watcher.step())
        self.assertEqual(len(self.webhook.hits), 1)

        # 4. Phone calls /disconnect while Mac is playing -> Mac must NOT steal back during cooldown
        controller.disconnect()
        self.assertFalse(json.loads(self.state_file.read_text())["connected"])
        now[0] += 3.0
        self.assertFalse(watcher.step())
        # Even after silence inside 15s cooldown, must NOT trigger until cooldown expires
        playing[0] = False
        self.assertFalse(watcher.step())  # silence begins
        now[0] += 2.0
        self.assertFalse(watcher.step())  # silence >= 1.5s -> watcher re-arms
        playing[0] = True
        self.assertFalse(watcher.step())  # playback starts
        now[0] += 3.0
        self.assertFalse(watcher.step())  # still inside 15s cooldown (8s < 15s)
        self.assertEqual(len(self.webhook.hits), 1)

        # 5. Once cooldown expires and sustained audio plays again, it switches
        now[0] += 12.0
        self.assertTrue(watcher.step())
        self.assertEqual(len(self.webhook.hits), 2)
        self.assertTrue(json.loads(self.state_file.read_text())["connected"])

    def test_mac_audio_watcher_skips_when_bluetooth_off(self) -> None:
        self.state_file.write_text(json.dumps({"connected": False, "power": False}))
        cfg = switcher_server.SwitcherConfig(
            tws_mac="aa-bb-cc-dd-ee-ff",
            host="127.0.0.1",
            port=0,
            macrodroid_disconnect_webhook=self.webhook.url("/tws_disconnect"),
            switch_delay_seconds=0.01,
            webhook_timeout_seconds=2.0,
            auth_token="",
            blueutil_path=str(self.mock_blueutil),
            auto_switch_on_mac_audio=True,
            auto_switch_debounce_seconds=1.0,
            auto_switch_cooldown_seconds=5.0,
        )
        controller = switcher_server.BluetoothController(cfg)
        now = [10.0]
        watcher = switcher_server.MacAudioWatcher(
            controller,
            is_audio_playing_fn=lambda: True,
            time_fn=lambda: now[0],
        )
        self.assertFalse(watcher.step())
        now[0] += 1.5
        self.assertFalse(watcher.step())
        self.assertEqual(len(self.webhook.hits), 0)

    def test_connect_retries_after_timeout_and_busy_failure(self) -> None:
        # Attempt 1 hangs (times out), attempt 2 returns busy error, attempt 3 connects
        self.state_file.write_text(
            json.dumps(
                {
                    "connected": False,
                    "power": True,
                    "connect_hang_count": 1,
                    "connect_fail_count": 1,
                }
            )
        )
        cfg = switcher_server.SwitcherConfig(
            tws_mac="aa-bb-cc-dd-ee-ff",
            host="127.0.0.1",
            port=0,
            macrodroid_disconnect_webhook=self.webhook.url("/tws_disconnect"),
            switch_delay_seconds=0.01,
            webhook_timeout_seconds=2.0,
            auth_token="",
            blueutil_path=str(self.mock_blueutil),
            connect_retries=3,
            connect_attempt_timeout_seconds=1.0,
            connect_retry_delay_seconds=0.05,
        )
        controller = switcher_server.BluetoothController(cfg)
        result = controller.connect()
        self.assertTrue(result["ok"])
        self.assertTrue(result["connected"])
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(len(self.webhook.hits), 1)


if __name__ == "__main__":
    unittest.main()
