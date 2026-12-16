# Android Setup Guide (MacroDroid)

This guide configures **3 lightweight macros** in [MacroDroid](https://play.google.com/store/apps/details?id=com.arlosoft.macrodroid) so your Android phone and MacBook hand off your TWS earphones seamlessly.

> **Before starting:**
> - Pair your TWS earphones with your Android phone at least once.
> - Know your MacBook's local IP (`<MAC_LOCAL_IP>`, e.g. `192.168.1.50`) or `.local` hostname (`<MAC_HOSTNAME>.local`).
> - Grant MacroDroid **Nearby Devices / Bluetooth** permission and set its battery usage to **Unrestricted**.
> - **Android 14/15 Note (Recommended — Shizuku):** Newer Android versions restrict apps from connecting/disconnecting Bluetooth audio devices directly. When MacroDroid prompts *"Connecting audio devices"*, **Shizuku** (free on Play Store, runs via Wireless Debugging with no root) is the most reliable option—especially on **Realme UI / ColorOS / OnePlus** where the standalone Connectivity Helper app may crash. On Realme/ColorOS, also enable **Developer Options → Disable permission monitoring** before starting Shizuku, then authorize MacroDroid inside Shizuku.

---

## Macro 1: Switch to Phone

Automatically disconnects the TWS from your MacBook and connects it to your Android phone when media starts playing, a call comes in, or you tap a Quick Settings Tile.

1. Tap **Add Macro** and name it **`Switch to Phone`**.
2. **Triggers** (add all that you want):
   - **Quick Settings Tile (Recommended for switching from another room):**
     `MacroDroid Specific` → `Quick Settings Tile` → pick **Tile 1** → set Type to **Button** (or Toggle) and Label to **`TWS → Phone`**.
     *(After saving, pull down your Android Quick Settings shade, tap the pencil/Edit icon, and drag MacroDroid Tile 1 into your active tiles.)*
   - **Media / Audio Playing:**
     `Device Events` → `Music / Sound Playing` → **`Music playing - started`**.
   - **Incoming Call *(Optional)*:**
     `Call/SMS` → `Call Incoming` → **Any Number** (or **Select Contacts**).
3. **Actions** (in exact order):
   1. *(Optional — Prevent 1–2s Short Sounds from Stealing Audio from Mac)*:
      If you use the **`Music / Sound Playing`** trigger, leave **`All audio streams` UNCHECKED** so SMS/WhatsApp notification dings never fire it. To also ignore brief 1–2 second in-app sounds (e.g., muted/brief social-feed previews), either split Quick Tile and Audio into two macros or place a 2-second debounce at the top of the Audio macro:
      - `Wait Before Next Action` → **`2` seconds**
      - `Conditions/Loops` → **`If`** (`Device State → Music/Sound Playing → Not Playing`) → `MacroDroid Specific → Cancel Macro Actions (This Macro)` → `End If`
   2. **Tell MacBook to Disconnect TWS:**
      - `Web Interactions` (or `Connectivity`) → `HTTP Request`
      - **Method:** `GET`
      - **URL:** `http://<MAC_LOCAL_IP>:8765/disconnect`
        *(If you set `AUTH_TOKEN` in `config.env`, append `?token=<AUTH_TOKEN>`.)*
      - **Timeout:** `3` seconds (so if your MacBook is off or you are away from home, the macro continues quickly)
      - **Block next actions until complete:** **Checked** *(recommended so Mac finishes disconnecting first)*
   2. **Wait for Earbuds to Release Radio:**
      - `MacroDroid Specific` → `Wait Before Next Action` → **`1` to `2` seconds** (start with `1` second; increase to `2` if your TWS disconnects slowly).
   3. **Connect TWS to Phone:**
      - `Connectivity` → `Bluetooth Configure` → **`Connect Audio Device`** → select your `<YOUR_TWS_NAME>`.
4. **Constraints (Important!):**
   - `Connectivity` → `Bluetooth State` → **`Device Not Connected`** → select `<YOUR_TWS_NAME>`.
   - *(Why? Prevents the macro from firing and hitting your Mac every time you play a new track while the earphones are already connected to your phone.)*
5. Tap the **Save** icon.

---

## Macro 2: Mac Sleep Auto-Connect

Automatically connects your TWS earphones to your Android phone when your MacBook lid closes or goes to sleep.

1. Tap **Add Macro** and name it **`Mac Sleep Auto-Connect`**.
2. **Trigger:**
   - `Connectivity` → `Webhook (URL)`
   - Set identifier to: `mac_sleep_connect`
   - **Copy the generated URL**, e.g.:
     `https://trigger.macrodroid.com/<YOUR_DEVICE_ID>/mac_sleep_connect`
   - Paste this URL into `MACRODROID_SLEEP_WEBHOOK_URL` in your MacBook's `config.env`.
3. **Actions:**
   1. *(Optional)* `Connectivity` → `Bluetooth Configure` → **`Enable Bluetooth`**
   2. `MacroDroid Specific` → `Wait Before Next Action` → **`1` second**
   3. `Connectivity` → `Bluetooth Configure` → **`Connect Audio Device`** → select `<YOUR_TWS_NAME>`.
4. **Constraints:**
   - `Connectivity` → `Bluetooth State` → **`Device Not Connected`** → select `<YOUR_TWS_NAME>`.
5. Tap the **Save** icon.

---

## Macro 3: Switch to Mac

Disconnects your TWS earphones from your Android phone whenever you trigger the switch shortcut on your MacBook.

1. Tap **Add Macro** and name it **`Switch to Mac`**.
2. **Trigger:**
   - `Connectivity` → `Webhook (URL)`
   - Set identifier to: `tws_disconnect`
   - **Copy the generated URL**, e.g.:
     `https://trigger.macrodroid.com/<YOUR_DEVICE_ID>/tws_disconnect`
   - Paste this URL into `MACRODROID_DISCONNECT_WEBHOOK_URL` in your MacBook's `config.env`.
3. **Actions:**
   1. `Connectivity` → `Bluetooth Configure` → **`Disconnect Audio Device`** → select `<YOUR_TWS_NAME>`.
4. **Constraints:**
   - `Connectivity` → `Bluetooth State` → **`Device Connected`** → select `<YOUR_TWS_NAME>`.
5. Tap the **Save** icon.

---

## Android Reliability Checklist

- **Disable Battery Optimization:**
  `Settings → Apps → MacroDroid → Battery → Unrestricted` (on Xiaomi/MIUI, Samsung, OnePlus, Oppo also enable **Auto-start** / **Allow background activity** and lock MacroDroid in Recent Apps).
- **Bluetooth / Nearby Devices Permission:**
  `Settings → Apps → MacroDroid → Permissions → Nearby devices → Allow`.
- **Keep MacroDroid Running:**
  In MacroDroid settings, keep the persistent notification enabled so Android does not kill incoming webhook delivery.
- **Note on YouTube / Short-Form Video Apps:**
  On some Android phones, `Music / Sound Playing` triggers reliably for Spotify / Apple Music / podcasts, while certain video apps may not always broadcast a standard music state. In those cases, tapping your **Quick Settings Tile (`TWS → Phone`)** works instantaneously every time, or you can add an `Application Launched` trigger for specific video apps if desired.
