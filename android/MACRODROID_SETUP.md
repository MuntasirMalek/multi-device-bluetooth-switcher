# Android Setup Guide (MacroDroid + Shizuku) — Visual Walkthrough

Follow this step-by-step visual guide to configure **any Android phone** to seamlessly auto-switch your TWS earphones with your MacBook.

> **Before starting:**
> 1. Pair your TWS earphones with **both** your MacBook and your Android phone.
> 2. Complete the [MacBook Quick Start](../README.md#quick-start-macos--apple-silicon--intel) so your Mac's local server is running.
> 3. Confirm your Android phone and MacBook are on the **same Wi-Fi network**.

---

## Step 1: Verify Your Phone Can Reach Your MacBook

Open any browser on your Android phone (Chrome, Brave, etc.) and visit:

```text
http://<MAC_LOCAL_IP>:8765/status
```

*(Replace `<MAC_LOCAL_IP>` with the IP printed by `./install.sh`, e.g., `192.168.0.114`.)*

If you see JSON containing `"ok": true`, your phone and MacBook can talk cleanly over Wi-Fi!

<p align="center">
  <img src="../docs/images/01-verify-mac-status.png" width="260" alt="Verifying Mac status JSON from Android phone browser" />
</p>

---

## Step 2: Set Up Shizuku (Required on Android 14 / 15)

Modern Android (14/15+) blocks regular apps from directly connecting or disconnecting Bluetooth audio devices. While MacroDroid offers a standalone *Connectivity Helper* app, it frequently crashes or silently fails on Android 14/15 (especially on **Realme UI, ColorOS, Oppo, and OnePlus**).

**Shizuku** solves this cleanly with **no root** and works silently in the background even when your screen is off.

1. Install both free apps on your Android phone:
   - **MacroDroid:** [Google Play Store](https://play.google.com/store/apps/details?id=com.arlosoft.macrodroid)
   - **Shizuku:** [Google Play Store](https://play.google.com/store/apps/details?id=moe.shizuku.privileged.api) *(or [Official GitHub Releases](https://github.com/RikkaApps/Shizuku/releases))*
2. Enable **Developer Options** on your phone:
   - Go to **Settings → About device → Version** and tap **Build number / Version number** **7 times**.
3. Open **Settings → Additional settings (or System) → Developer options**:
   - **Realme / Oppo / OnePlus / ColorOS users (Important!):** Scroll down and turn **ON** **`Disable permission monitoring`**.
4. Open **Shizuku**:
   - Under **Start via Wireless debugging**, tap **`Pairing`** (allow Notifications when prompted so you can enter the pairing code).
   - Tap **`Developer options`** → enable **`Wireless debugging`** → tap **`Wireless debugging`** → tap **`Pair device with pairing code`**.
   - Pull down your notification shade, tap Shizuku's notification, enter the 6-digit pairing code, and submit.
   - Return to Shizuku and tap **`Start`** until it says **`Shizuku is running`**.
5. Tap **`Authorized 0 applications`** inside Shizuku and toggle **`MacroDroid`** **ON**.

<p align="center">
  <img src="../docs/images/06-bluetooth-shizuku-prompt.jpg" width="240" alt="MacroDroid Bluetooth prompt showing Shizuku option" />
  <img src="../docs/images/07-shizuku-pairing.jpg" width="240" alt="Shizuku Wireless Debugging Pairing screen" />
  <img src="../docs/images/08-shizuku-running.jpg" width="240" alt="Shizuku running and Authorize applications screen" />
</p>

> **Tip:** If you ever reboot your phone, open Shizuku and tap **Start** once (takes ~5 seconds via Wireless Debugging).

---

## Step 3: Create the MacroDroid Macros

> **Navigation Tip:** Whenever you tap **`+`** in **Triggers**, **Actions**, or **Constraints**, tap the **`🔍` Search icon** at the top right and type the name directly instead of browsing menus. When prompted for *"Connecting audio devices"*, always choose **`Use Shizuku`**.

---

### Macro 1: `Switch to Phone` (Instant Quick Settings Tile + Optional Calls)

Pulls your TWS earphones from your MacBook to your phone with a single tap from your Android Quick Settings shade (perfect when walking 2–3 rooms away).

1. Tap **Add Macro** and set the name to **`Switch to Phone`**.
2. **Red `Triggers` (`+`):**
   - Search **`Quick Settings Tile`** → select **`MacroDroid tile 1`** → **`Toggle On/Button Press`** → **`OK`**.
   - Tap **`Configure quick settings tiles`** (or open **Quick Settings Tiles** from MacroDroid settings):
     - Turn **`MacroDroid tile 1`** **ON**
     - Set **Title** to `TWS Phone`
     - Select **`Button`**
     - Check **`Collapse on press`**
   - *(Optional — auto-switch on phone calls)* Tap **`+`** → **`Call/SMS`** → **`Call Incoming`** → **`Any Number`** → **`OK`**.
   - *(After saving, pull down your Android notification shade, tap the Edit/pencil icon, and drag **`TWS Phone`** into your active tiles.)*
3. **Blue `Actions` (`+`) — in this exact order:**
   1. Search **`HTTP Request`**:
      - **Request method:** `GET`
      - **Enter url:** `http://<MAC_LOCAL_IP>:8765/disconnect`
        *(If you enabled `AUTH_TOKEN` in `config.env`, append `?token=<AUTH_TOKEN>`.)*
      - Check **`Block next actions until complete`**
      - **Timeout (s):** `3`
      - **Max total duration (s):** `4`
      - Tap **`✓`** to save.
   2. Search **`Wait Before Next Action`** → **`Seconds: 1`** → **`OK`**.
   3. Search **`Bluetooth Configure`** → **`Connect Audio Device`** → select your TWS earphones → choose **`Use Shizuku`** → **`OK`**.
4. **Green `Constraints` (`+`):**
   - Search **`Bluetooth State`** → **`Device Not Connected`** → **`Specific Device`** → select your TWS earphones → **`OK`**.
   - *(Why? Prevents firing HTTP requests when the earbuds are already connected to your phone.)*
5. Tap the bottom-right **`≡+`** button to **Save**.

<p align="center">
  <img src="../docs/images/02-quick-settings-tile.jpg" width="220" alt="Quick Settings Tile setup" />
  <img src="../docs/images/04-http-request-action.jpg" width="220" alt="HTTP Request GET disconnect setup" />
  <img src="../docs/images/05-wait-delay-action.jpg" width="220" alt="Wait 1 second delay setup" />
  <img src="../docs/images/10-macro-switch-to-phone.jpg" width="220" alt="Completed Switch to Phone macro" />
</p>

---

### Macro 1B: `Switch to Phone Audio` (Auto-Switch on Media Play — Ignores 1–2s Sounds!)

Separating media auto-switch from the Quick Settings Tile gives you **both**:
- Instant 0-delay switching when tapping the **`TWS Phone`** tile, **and**
- A **2-second confirmation check** on media playback so brief 1–2 second sounds (notifications, social feed auto-play previews, UI sounds) never accidentally steal your earbuds from your MacBook.

1. Open **`Switch to Phone`** → tap the top-right **`⋮`** menu → **`Clone macro`** → name it **`Switch to Phone Audio`**.
2. **Red `Triggers`:**
   - Delete `Quick Tile On/Press`.
   - Tap **`+`** → search **`Music/Sound Playing`**:
     - Select **`Started`**
     - Leave **`All audio streams` UNCHECKED** *(crucial so SMS/WhatsApp notification dings never trigger it!)*
     - Select **`Any app`** → **`OK`**.
3. **Blue `Actions`:** Add these two debounce actions and use the **`↑↓` reorder button** to place them **at the very top** (above `HTTP Request`):
   1. **`Wait Before Next Action`** → **`2` seconds**
   2. **`Conditions/Loops → If`** (`Device State → Music/Sound Playing → Not Playing`):
      - Inside the `If` block, add **`MacroDroid Specific → Cancel Macro Actions`** → **`[This Macro]`**
   3. *(Followed by your cloned `HTTP Request`, `Wait 1 second`, and `Connect Audio Device` actions.)*
4. Keep the green constraint **`Device Not Connected (<YOUR_TWS>)`** and **Save**.

<p align="center">
  <img src="../docs/images/03-music-playing-trigger.jpg" width="260" alt="Music/Sound Playing trigger with All audio streams unchecked" />
</p>

---

### Macro 2: `Mac Sleep Auto-Connect` (Auto-Connect When MacBook Lid Closes)

1. Tap **Add Macro** and name it **`Mac Sleep Auto-Connect`**.
2. **Red `Triggers` (`+`):**
   - Search **`Webhook`** → **`Webhook (URL)`**
   - Set **Identifier** to: `mac_sleep_connect`
   - Tap the **Copy** icon to save your unique URL (`https://trigger.macrodroid.com/<YOUR-DEVICE-ID>/mac_sleep_connect`), then tap **`OK`**.
   - Paste this URL into **`MACRODROID_SLEEP_WEBHOOK_URL`** in your MacBook's `config.env`.
3. **Blue `Actions` (`+`):**
   1. **`Wait Before Next Action`** → **`1` second** → **`OK`**.
   2. **`Bluetooth Configure`** → **`Connect Audio Device`** → select your TWS earphones → **`Use Shizuku`** → **`OK`**.
4. **Green `Constraints` (`+`):**
   - **`Bluetooth State`** → **`Device Not Connected`** → **`Specific Device`** → select your TWS earphones → **`OK`**.
5. Tap **`≡+`** to **Save**.

<p align="center">
  <img src="../docs/images/09-webhook-url-setup.jpg" width="250" alt="MacroDroid Webhook URL setup" />
  <img src="../docs/images/11-macro-sleep-autoconnect.jpg" width="250" alt="Completed Mac Sleep Auto-Connect macro" />
</p>

---

### Macro 3: `Switch to Mac` (Disconnects Phone When Mac Requests Earbuds)

1. Tap **Add Macro** and name it **`Switch to Mac`**.
2. **Red `Triggers` (`+`):**
   - Search **`Webhook`** → **`Webhook (URL)`**
   - Set **Identifier** to: `tws_disconnect`
   - Copy the URL (`https://trigger.macrodroid.com/<YOUR-DEVICE-ID>/tws_disconnect`) and tap **`OK`**.
   - Paste this URL into **`MACRODROID_DISCONNECT_WEBHOOK_URL`** in your MacBook's `config.env`.
3. **Blue `Actions` (`+`):**
   - **`Bluetooth Configure`** → **`Disconnect Audio Device`** → select your TWS earphones → **`Use Shizuku`** → **`OK`**.
4. **Green `Constraints` (`+`):**
   - **`Bluetooth State`** → **`Device Connected`** → **`Specific Device`** → select your TWS earphones → **`OK`**.
5. Tap **`≡+`** to **Save**.

<p align="center">
  <img src="../docs/images/12-macro-switch-to-mac.jpg" width="260" alt="Completed Switch to Mac macro" />
</p>

---

## Step 4: Finish MacBook Link & Android Background Settings

1. On your **MacBook**, paste the two Webhook URLs from Macro 2 and Macro 3 into `config.env`, then reload the MacBook service:
   ```bash
   launchctl kickstart -k gui/$(id -u)/com.tws.switcher
   ```
   *(Or simply re-run `./install.sh`.)*
2. On your **Android phone**, prevent battery killers from stopping incoming webhooks:
   - **Settings → Apps → MacroDroid → Battery:** set to **Unrestricted** / **Allow background activity** (and **Allow auto-launch** on Realme/Xiaomi/Oppo).
   - **Settings → Apps → MacroDroid → Permissions → Nearby devices:** **Allow**.
   - Repeat **Unrestricted / Allow background activity** for **Shizuku**.
   - Lock **MacroDroid** in Recent Apps if your phone aggressively clears background apps.

---

## Step 5: End-to-End Test Checklist

1. **Test Shizuku Action Locally:** With TWS connected to your phone, open **`Switch to Mac`** → tap `Disconnect Audio Device` → **`Test action`**. Your earbuds should disconnect immediately.
2. **Phone → MacBook (Auto-Switch on Mac Audio):** With TWS connected to your phone, play a YouTube video on your MacBook for >2 seconds. MacBook automatically notifies Android to disconnect and connects TWS to your MacBook!
3. **MacBook → Phone (Quick Tile & Audio):** With TWS connected to your MacBook, tap **`TWS Phone`** in Quick Settings (instant) or play a video on your phone for >2 seconds (auto-switches).
4. **MacBook Sleep → Phone:** With TWS connected to your MacBook, close the MacBook lid. Within ~3 seconds, your earbuds automatically connect to your Android phone!
