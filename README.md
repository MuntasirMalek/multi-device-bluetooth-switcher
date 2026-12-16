# Multi-Device Bluetooth Switcher

> **Software-based Bluetooth Multipoint** to seamlessly auto-switch standard (non-multipoint) TWS earphones between **macOS (MacBook)** and **Android**.

🌐 **Language Guides:** English (this page + [MacroDroid Setup](android/MACRODROID_SETUP.md)) | **[বাংলা সম্পূর্ণ গাইড (Bengali Step-by-Step Guide)](docs/GUIDE_BN.md)**

---

## Why This Project?

Many everyday Bluetooth TWS earphones do not support hardware Multipoint. Constantly opening Bluetooth settings to manually disconnect from your MacBook before connecting to your Android phone (and vice versa) breaks your flow.

This project solves that using a **lightweight hybrid setup**—no custom Android app and **zero external Python libraries**:

- **Audio / Call on Android → Auto-switch to Phone:** Play audio/video or receive a call on your Android phone, and MacroDroid tells your MacBook to release the earbuds before connecting to your phone.
- **Quick Settings Tile (2–3 rooms away):** Tap a single tile in your Android notification shade to pull the earbuds from your MacBook to your phone immediately.
- **MacBook Lid Close / Sleep → Auto-switch to Phone:** Close your MacBook lid and `sleepwatcher` automatically disconnects the earbuds and signals Android to pick them up.
- **One-Click / Shortcut Back to MacBook:** Trigger a macOS Shortcut, Raycast script, or terminal command to disconnect the earbuds from Android and reconnect them to your MacBook.

---

## Architecture

```mermaid
flowchart LR
    subgraph Mac["MacBook (macOS)"]
        PY["Python 3 HTTP Server<br/>(launchd, port 8765)"]
        SW["sleepwatcher<br/>(~/.sleep hook)"]
        SC["switch_to_mac.sh<br/>(Shortcut / Hotkey)"]
        BU["blueutil<br/>(Bluetooth CLI)"]
        PY --> BU
        SW --> BU
        SC -->|"GET /connect"| PY
    end

    subgraph Android["Android Phone (MacroDroid)"]
        M1["Macro 1: Switch to Phone<br/>(Media / Call / Quick Tile)"]
        M2["Macro 2: Mac Sleep Auto-Connect<br/>(Webhook Trigger)"]
        M3["Macro 3: Switch to Mac<br/>(Webhook Trigger)"]
    end

    TWS(("TWS Earphones<br/>(Single-Point BT)"))

    M1 -->|"1. HTTP GET /disconnect (LAN)"| PY
    PY -->|"2. Disconnect BT"| TWS
    M1 -->|"3. Connect BT"| TWS

    SW -->|"Webhook: mac_sleep_connect"| M2
    M2 -->|"Connect BT"| TWS

    PY -->|"Webhook: tws_disconnect"| M3
    M3 -->|"Disconnect BT"| TWS
    BU -->|"Connect BT"| TWS
```

---

## Repository Structure

```text
multi-device-bluetooth-switcher/
├── config.env.example                  # Template configuration file
├── install.sh                          # macOS installer (launchd + ~/.sleep + sleepwatcher)
├── uninstall.sh                        # Clean uninstaller
├── mac/
│   ├── server.py                       # Zero-dependency Python 3 HTTP server
│   ├── sleep_hook.sh                   # SleepWatcher ~/.sleep hook
│   ├── switch_to_mac.sh                # One-click / shortcut script to switch to Mac
│   └── com.tws.switcher.plist.template # macOS launchd LaunchAgent template
├── android/
│   └── MACRODROID_SETUP.md             # Step-by-step Android MacroDroid setup
├── docs/
│   └── GUIDE_BN.md                     # Complete step-by-step Bengali guide (বাংলা গাইড)
└── tests/
    └── test_server.py                  # Automated unit & integration tests
```

---

## Quick Start (macOS)

### 1. Install Prerequisites

```bash
brew install blueutil sleepwatcher
```

*(Ensure your TWS earphones are paired with both your MacBook and your Android phone first.)*

### 2. Clone & Find Your TWS Bluetooth MAC Address

```bash
git clone https://github.com/MuntasirMalek/multi-device-bluetooth-switcher.git
cd multi-device-bluetooth-switcher

blueutil --paired
```

Copy the `address` of your TWS earphones (e.g., `aa-bb-cc-dd-ee-ff`).

### 3. Configure `config.env`

```bash
cp config.env.example config.env
```

Edit `config.env` and set:
- `TWS_MAC_ADDRESS`: Your TWS Bluetooth MAC address
- `MACRODROID_DISCONNECT_WEBHOOK_URL`: Webhook URL from Android Macro 3 (*Switch to Mac*)
- `MACRODROID_SLEEP_WEBHOOK_URL`: Webhook URL from Android Macro 2 (*Mac Sleep Auto-Connect*)
- *(Optional)* `AUTH_TOKEN`: Shared secret if you are on a shared Wi-Fi network

### 4. Run the Installer

```bash
chmod +x install.sh
./install.sh
```

This will:
1. Generate and load `~/Library/LaunchAgents/com.tws.switcher.plist` via `launchd` (starts automatically on login).
2. Symlink `~/.sleep` to `mac/sleep_hook.sh` (safely backing up any existing `~/.sleep`).
3. Start `sleepwatcher` via Homebrew services.
4. Print the exact local IP / `.local` URL to paste into MacroDroid.

### 5. Set Up Android (MacroDroid)

Follow the step-by-step MacroDroid instructions in:
- **English:** [`android/MACRODROID_SETUP.md`](android/MACRODROID_SETUP.md)
- **বাংলা (Bengali):** [`docs/GUIDE_BN.md`](docs/GUIDE_BN.md)

### 6. Bind One-Click Switch Back to MacBook

Create a **macOS Shortcut** (Shortcuts app → **Run Shell Script**):

```bash
/path/to/multi-device-bluetooth-switcher/mac/switch_to_mac.sh
```

Pin it to the **Menu Bar** or assign a global **Keyboard Shortcut** (e.g., `⌃⌥⌘B`), or invoke it via Spotlight / Raycast!

---

## HTTP API Reference

The local Python server listens on port `8765` (configurable via `SERVER_PORT`):

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/status` (or `/health`) | `GET` | Returns JSON status and whether the TWS is currently connected to the MacBook. |
| `/disconnect` | `GET` / `POST` | Runs `blueutil --disconnect <TWS_MAC_ADDRESS>`. |
| `/connect` | `GET` / `POST` | Calls Android's disconnect webhook, waits `SWITCH_DELAY_SECONDS` (default `1.0s`), then runs `blueutil --connect <TWS_MAC_ADDRESS>`. |

If `AUTH_TOKEN` is set in `config.env`, pass it as `?token=<AUTH_TOKEN>` or header `X-Auth-Token: <AUTH_TOKEN>`.

---

## Verification & Testing

Test the server locally:

```bash
# Check status
curl http://127.0.0.1:8765/status

# Test disconnecting from Mac
curl http://127.0.0.1:8765/disconnect

# Test pulling earbuds from Android back to Mac
curl http://127.0.0.1:8765/connect
```

Run the automated test suite (uses mocked `blueutil` and mock webhook server):

```bash
python3 -m unittest discover -s tests -v
```

---

## Troubleshooting

- **macOS Bluetooth Permission Denied (especially via `launchd`):**
  Open **System Settings → Privacy & Security → Bluetooth** and allow `/usr/bin/python3` (or your terminal / `blueutil`).
- **Android Cannot Reach MacBook Over Wi-Fi:**
  - Confirm both devices are on the same Wi-Fi network (and router *AP Isolation* is disabled).
  - Check **System Settings → Network → Firewall** and allow incoming connections for Python.
  - Prefer a **DHCP Static IP Reservation** in your router over `.local` mDNS if your phone struggles with `.local` resolution.
- **Earbuds Fail to Connect During Handoff:**
  Some TWS models take longer to drop a connection before accepting a new one. Increase `SWITCH_DELAY_SECONDS` in `config.env` (e.g., `1.5` or `2.0`) and increase MacroDroid's **Wait Before Next Action** to `2` seconds.
- **MacroDroid Stops Working in the Background:**
  Disable Battery Optimization for MacroDroid (**Unrestricted** battery usage) and enable its persistent notification.

---

## Uninstall

```bash
./uninstall.sh
```

---

## License

MIT License — see [LICENSE](LICENSE).
