# Multi-Device Bluetooth Switcher

> **Software-based Bluetooth Multipoint** to seamlessly auto-switch standard (non-multipoint) TWS earphones between **macOS (MacBook)** and **Android**.

---

## Why This Project?

Many everyday Bluetooth TWS earphones do not support hardware Multipoint. Constantly opening Bluetooth settings to manually disconnect from your MacBook before connecting to your Android phone (and vice versa) breaks your flow.

This project solves that using a **lightweight hybrid setup**—no custom Android app and **zero external Python libraries**:

- **Audio / Video on MacBook → Auto-switch to MacBook:** Start playing sustained audio (>2s) on your MacBook and the built-in zero-dependency macOS CoreAudio watcher automatically releases the earbuds from Android and connects them to your MacBook (ignores brief notification dings and includes an anti-ping-pong cooldown).
- **Audio / Call on Android → Auto-switch to Phone:** Play sustained audio/video or receive a call on your Android phone, and MacroDroid tells your MacBook to release the earbuds before connecting to your phone.
- **Quick Settings Tile (2–3 rooms away):** Tap a single tile in your Android notification shade to pull the earbuds from your MacBook to your phone immediately.
- **MacBook Lid Close / Sleep → Auto-switch to Phone:** Close your MacBook lid and `sleepwatcher` automatically disconnects the earbuds and signals Android to pick them up.
- **One-Click / Shortcut Back to MacBook:** Trigger a macOS Shortcut, Spotlight app, Raycast script, or terminal command anytime to switch immediately on demand.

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
│   ├── server.py                            # Zero-dependency Python 3 HTTP server
│   ├── sleep_hook.sh                        # SleepWatcher ~/.sleep hook
│   ├── switch_to_mac.sh                     # One-click / shortcut script to switch to Mac
│   ├── com.tws.switcher.plist.template      # launchd LaunchAgent template (HTTP server)
│   └── com.tws.sleepwatcher.plist.template  # launchd LaunchAgent template (non-Homebrew sleepwatcher)
├── android/
│   └── MACRODROID_SETUP.md                  # Visual step-by-step Android MacroDroid + Shizuku guide
├── docs/
│   └── images/                              # Redacted step-by-step Android setup screenshots
└── tests/
    └── test_server.py                       # Automated unit & integration tests
```

---

## Quick Start (macOS — Apple Silicon & Intel)

Works on both **Apple Silicon (`arm64`)** and **Intel (`x86_64`)** Macs—**with or without Homebrew**.

### 1. Install Prerequisites (`blueutil` & `sleepwatcher`)

Choose **any one** of the 3 options below depending on your Mac:

#### Option A: Using Homebrew *(Apple Silicon & supported Intel Macs)*

```bash
brew install blueutil sleepwatcher
```

#### Option B: Using MacPorts *(Great for Intel Macs, older macOS versions, or Macs without Homebrew)*

If you cannot install Homebrew (or prefer [MacPorts](https://www.macports.org/install.php)), both packages are officially available as universal binaries:

```bash
sudo port install blueutil sleepwatcher
```

*(MacPorts installs binaries to `/opt/local/bin/blueutil` and `/opt/local/sbin/sleepwatcher` — our server, sleep hook, and `./install.sh` auto-detect these paths automatically.)*

#### Option C: Build from Source *(Zero Package Manager — works on ANY Intel or Apple Silicon Mac)*

Only requires Apple's Command Line Tools (`xcode-select --install`):

1. **Build and install `blueutil`** (installs to `~/.local/bin/blueutil`, no `sudo` required):
   ```bash
   mkdir -p ~/.local/bin
   git clone --depth 1 https://github.com/toy/blueutil.git /tmp/blueutil-src
   make -C /tmp/blueutil-src
   cp /tmp/blueutil-src/blueutil ~/.local/bin/blueutil
   ```

2. **Build and install `sleepwatcher`** (installs to `~/.local/bin/sleepwatcher`, no `sudo` required):
   ```bash
   curl -fsSL -o /tmp/sleepwatcher.tgz https://www.bernhard-baehr.de/sleepwatcher_2.2.1.tgz
   tar -xzf /tmp/sleepwatcher.tgz -C /tmp
   # Compile natively for your Mac's architecture (avoids the legacy 32-bit i386 flag in the original Makefile)
   clang -O2 -o ~/.local/bin/sleepwatcher /tmp/sleepwatcher_2.2.1/sources/sleepwatcher.c -framework IOKit -framework CoreFoundation
   ```

> **Alternative to `sleepwatcher`:** If you already use [Hammerspoon](https://www.hammerspoon.org/), you can skip installing `sleepwatcher` completely and trigger `~/.sleep` via `hs.caffeinate.watcher.systemWillSleep` in `~/.hammerspoon/init.lua`:
> ```lua
> sleepWatcher = hs.caffeinate.watcher.new(function(event)
>   if event == hs.caffeinate.watcher.systemWillSleep then
>     os.execute(os.getenv("HOME") .. "/.sleep")
>   end
> end):start()
> ```

*(Ensure your TWS earphones are paired with both your MacBook and your Android phone before continuing.)*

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
1. Auto-detect `blueutil` and `sleepwatcher` across `~/.local/bin`, Homebrew (`/opt/homebrew`, `/usr/local`), MacPorts (`/opt/local`), and manual `/usr/local` installs.
2. Generate and load `~/Library/LaunchAgents/com.tws.switcher.plist` via `launchd` (starts automatically on login).
3. Symlink `~/.sleep` to `mac/sleep_hook.sh` (safely backing up any existing `~/.sleep`).
4. Start `sleepwatcher` automatically (via `brew services` if installed with Homebrew, or via a dedicated `~/Library/LaunchAgents/com.tws.sleepwatcher.plist` LaunchAgent for MacPorts / source installs).
5. Print the exact local IP / `.local` URL to paste into MacroDroid.

### 5. Set Up Android (MacroDroid + Shizuku)

Install these two free apps on your Android phone:
- **MacroDroid:** [Google Play Store](https://play.google.com/store/apps/details?id=com.arlosoft.macrodroid)
- **Shizuku:** [Google Play Store](https://play.google.com/store/apps/details?id=moe.shizuku.privileged.api) | [Official GitHub Releases](https://github.com/RikkaApps/Shizuku/releases)

Then follow the complete visual walkthrough (with screenshots for every step, including Android 14/15 Shizuku setup and 2-second notification debounce) in **[`android/MACRODROID_SETUP.md`](android/MACRODROID_SETUP.md)**.

<p align="center">
  <img src="docs/images/10-macro-switch-to-phone.jpg" width="220" alt="Switch to Phone macro" />
  <img src="docs/images/11-macro-sleep-autoconnect.jpg" width="220" alt="Mac Sleep Auto-Connect macro" />
  <img src="docs/images/12-macro-switch-to-mac.jpg" width="220" alt="Switch to Mac macro" />
</p>

### 6. Automatic & One-Click Switching Back to MacBook

- **Automatic (Enabled by Default):** Simply start playing any video, music, or meeting on your MacBook for more than **2 seconds**—the built-in macOS CoreAudio watcher automatically releases the earbuds from Android and connects them to your MacBook (ignoring brief notification dings and respecting a 15-second post-disconnect cooldown).
- **On-Demand Spotlight App (Optional):** Create a native macOS app launcher so you can also switch anytime via Spotlight (`⌘ + Space` → `Switch TWS to Mac`) or the Dock:
  ```bash
  mkdir -p ~/Applications
  osacompile -o ~/Applications/"Switch TWS to Mac.app" \
    -e "do shell script \"$(pwd)/mac/switch_to_mac.sh\""
  ```
- **Global Keyboard Shortcut (Optional):** In the macOS **Shortcuts** app, create a shortcut with **Run Shell Script** pointing to `/path/to/multi-device-bluetooth-switcher/mac/switch_to_mac.sh`, then assign a hotkey (e.g., `⌃⌥⌘B`) or pin it to the Menu Bar.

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
