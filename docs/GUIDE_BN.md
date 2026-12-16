# MacBook ও Android-এর মধ্যে TWS Bluetooth ইয়ারফোন অটো-সুইচার গাইড (বাংলা)

হার্ডওয়্যার Multipoint ছাড়াই একটি সাধারণ Bluetooth TWS ইয়ারফোনকে **MacBook** এবং **Android** ফোনের মধ্যে সিমলেসলি অটো-সুইচ করার সম্পূর্ণ স্টেপ-বাই-স্টেপ গাইড।

> **রিপোজিটরি:** [MuntasirMalek/multi-device-bluetooth-switcher](https://github.com/MuntasirMalek/multi-device-bluetooth-switcher)  
> **শুরু করার আগে নিশ্চিত হোন:** আপনার TWS ইয়ারফোনটি একবার করে MacBook এবং Android—দুটি ডিভাইসের সাথেই Bluetooth-এ Pair করা আছে এবং দুটি ডিভাইস একই Wi-Fi নেটওয়ার্কে আছে।

---

## ধাপ ১: MacBook প্রি-রিকুইজিট ও ডিভাইস তথ্য সংগ্রহ

### ১.১ `blueutil` এবং `sleepwatcher` ইনস্টল করুন

MacBook-এর **Terminal** খুলে নিচের কমান্ডটি চালান (Homebrew ইনস্টল না থাকলে আগে [brew.sh](https://brew.sh) থেকে ইনস্টল করে নিন):

```bash
brew install blueutil sleepwatcher
```

### ১.২ আপনার TWS ইয়ারফোনের Bluetooth MAC Address বের করুন

```bash
blueutil --paired
```

আউটপুট এরকম দেখাবে:

```text
address: aa-bb-cc-dd-ee-ff, connected (master, -45 dBm), not favourite, paired, name: "My TWS Earbuds", recent access date: ...
```

এখান থেকে আপনার TWS-এর `address` (যেমন: `aa-bb-cc-dd-ee-ff`) কপি করে রাখুন। এটিই হবে আপনার `<TWS_MAC_ADDRESS>`।

### ১.৩ MacBook-এর Local IP এবং `.local` Hostname বের করুন

**Local IP বের করতে (Wi-Fi সাধারণত `en0` হয়):**

```bash
ipconfig getifaddr en0
```

*(যদি কিছু না দেখায়, তবে `ipconfig getifaddr en1` চালান।)*  
এখানে পাওয়া আইপি (যেমন: `192.168.1.50`) হবে আপনার `<MAC_LOCAL_IP>`।

**`.local` Hostname বের করতে:**

```bash
echo "$(scutil --get LocalHostName).local"
```

> **টিপস (খুবই জরুরি):** রাউটার রিস্টার্ট করলে Local IP বদলে যেতে পারে। সবচেয়ে নির্ভরযোগ্য পারফরম্যান্সের জন্য আপনার Wi-Fi রাউটারের অ্যাডমিন প্যানেলে গিয়ে **DHCP Reservation / Static IP** সেট করে MacBook-এর জন্য `<MAC_LOCAL_IP>` ফিক্সড করে দিন। (Android 12+ এ `.local` হোস্টনেমও কাজ করে, তবে Static IP সবচেয়ে দ্রুত ও নির্ভরযোগ্য।)

---

## ধাপ ২: MacBook-এর জন্য Python HTTP সার্ভার, Sleep Hook এবং Shortcut

আপনি সরাসরি এই রিপোজিটরি ক্লোন করে `./install.sh` চালাতে পারেন, অথবা নিচের ফাইলগুলো সরাসরি কপি-পেস্ট করে সেটআপ করতে পারেন।

### পদ্ধতি ক (সহজ উপায় — রিপোজিটরি ক্লোন করে অটো সেটআপ)

```bash
git clone https://github.com/MuntasirMalek/multi-device-bluetooth-switcher.git ~/tws-switcher
cd ~/tws-switcher
cp config.env.example config.env
nano config.env
```

`config.env` ফাইলে আপনার `<TWS_MAC_ADDRESS>`, `<MACRODROID_DISCONNECT_WEBHOOK_URL>` এবং `<MACRODROID_SLEEP_WEBHOOK_URL>` বসিয়ে সেভ করুন, তারপর চালান:

```bash
chmod +x install.sh
./install.sh
```

---

### পদ্ধতি খ (ম্যানুয়াল কপি-পেস্ট সেটআপ)

ফোল্ডার তৈরি করুন:

```bash
mkdir -p ~/tws-switcher
```

#### ২.১ Python HTTP সার্ভার স্ক্রিপ্ট (`~/tws-switcher/server.py`)

কোনো এক্সটার্নাল লাইব্রেরি ছাড়াই (শুধু Python 3 standard library) নিচের ফাইলটি তৈরি করুন (`nano ~/tws-switcher/server.py`):

```python
#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ================= আপনার তথ্য এখানে বসান =================
TWS_MAC_ADDRESS = "<TWS_MAC_ADDRESS>"  # যেমন: "aa-bb-cc-dd-ee-ff"
MACRODROID_DISCONNECT_WEBHOOK_URL = "<MACRODROID_DISCONNECT_WEBHOOK_URL>"
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8765
SWITCH_DELAY_SECONDS = 1.0  # Android ডিসকানেক্ট হওয়ার পর অপেক্ষার সময়
# ==========================================================

LOCK = threading.Lock()


def find_blueutil():
    found = shutil.which("blueutil")
    if found:
        return found
    for path in ("/opt/homebrew/bin/blueutil", "/usr/local/bin/blueutil", "/opt/local/bin/blueutil"):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise RuntimeError("blueutil পাওয়া যায়নি! brew install blueutil চালান।")


def run_blueutil(*args):
    cmd = [find_blueutil(), *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)


class SwitcherHandler(BaseHTTPRequestHandler):
    def _send_json(self, code, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"

        if path in ("/", "/status", "/health"):
            res = run_blueutil("--is-connected", TWS_MAC_ADDRESS)
            self._send_json(200, {"ok": True, "connected": res.stdout.strip() == "1"})
            return

        if path == "/disconnect":
            with LOCK:
                res = run_blueutil("--disconnect", TWS_MAC_ADDRESS)
            if res.returncode == 0:
                self._send_json(200, {"ok": True, "action": "disconnect"})
            else:
                self._send_json(500, {"ok": False, "error": res.stderr.strip()})
            return

        if path == "/connect":
            with LOCK:
                # ১. আগে Android-এর MacroDroid Webhook-এ ডিসকানেক্ট সিগন্যাল পাঠানো
                webhook_ok = False
                try:
                    req = urllib.request.Request(MACRODROID_DISCONNECT_WEBHOOK_URL, method="GET")
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        webhook_ok = 200 <= resp.getcode() < 300
                except (urllib.error.URLError, TimeoutError, OSError):
                    webhook_ok = False

                # ২. ১ সেকেন্ড অপেক্ষা করা যাতে TWS ফোন থেকে ফ্রি হয়
                time.sleep(SWITCH_DELAY_SECONDS)

                # ৩. MacBook-এ কানেক্ট করা
                res = run_blueutil("--connect", TWS_MAC_ADDRESS)

            if res.returncode == 0:
                self._send_json(200, {"ok": True, "action": "connect", "webhook_ok": webhook_ok})
            else:
                self._send_json(500, {"ok": False, "error": res.stderr.strip(), "webhook_ok": webhook_ok})
            return

        self._send_json(404, {"ok": False, "error": "Not found"})


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    server = ReusableThreadingHTTPServer((SERVER_HOST, SERVER_PORT), SwitcherHandler)
    print(f"TWS Switcher Server চলছে http://{SERVER_HOST}:{SERVER_PORT} পোর্টে...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
```

ফাইলটি এক্সিকিউটেবল করুন:

```bash
chmod +x ~/tws-switcher/server.py
```

#### ২.২ MacBook স্লিপ / লিড-ক্লোজ হুক (`~/.sleep`)

MacBook লিড ক্লোজ বা স্লিপে গেলে `sleepwatcher` অটোমেটিক `~/.sleep` স্ক্রিপ্ট চালায়। ফাইলটি তৈরি করুন (`nano ~/.sleep`):

```bash
#!/usr/bin/env bash
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

TWS_MAC_ADDRESS="<TWS_MAC_ADDRESS>"
MACRODROID_SLEEP_WEBHOOK_URL="<MACRODROID_SLEEP_WEBHOOK_URL>"

BLUEUTIL="$(command -v blueutil)"
[ -z "$BLUEUTIL" ] && exit 1

# শুধু তখনই Android-এ সুইচ করবে যখন ইয়ারফোনটি আসলেই MacBook-এ কানেক্টেড আছে
# (সবসময় ট্রিগার করতে চাইলে এই if লাইনটি বাদ দিতে পারেন)
if [ "$("$BLUEUTIL" --is-connected "$TWS_MAC_ADDRESS")" = "1" ]; then
  "$BLUEUTIL" --disconnect "$TWS_MAC_ADDRESS"
  sleep 0.5
  curl -fsSL --max-time 5 "$MACRODROID_SLEEP_WEBHOOK_URL" >/dev/null 2>&1 || true
fi
```

এক্সিকিউটেবল করে `sleepwatcher` ব্যাকগ্রাউন্ড সার্ভিস চালু করুন:

```bash
chmod +x ~/.sleep
brew services start sleepwatcher
```

#### ২.৩ MacBook-এ এক ক্লিকে / শর্টকাটে ইয়ারফোন ফিরিয়ে আনার স্ক্রিপ্ট

`nano ~/tws-switcher/switch_to_mac.sh` তৈরি করুন:

```bash
#!/usr/bin/env bash
curl -fsSL --max-time 10 "http://127.0.0.1:8765/connect" >/dev/null && \
  osascript -e 'display notification "TWS MacBook-এ কানেক্ট হয়েছে" with title "TWS Switcher"'
```

এক্সিকিউটেবল করুন:

```bash
chmod +x ~/tws-switcher/switch_to_mac.sh
```

**কিবোর্ড শর্টকাট / মেনু বার শর্টকাট বানানোর উপায়:**
1. macOS-এর **Shortcuts** অ্যাপ খুলুন → **`+`** ক্লিক করে নতুন Shortcut বানান (নাম দিন: `Switch TWS to Mac`)।
2. ডানপাশ থেকে **Run Shell Script** অ্যাকশন যোগ করুন এবং ভেতরে লিখুন:
   ```bash
   /Users/<YOUR_MAC_USERNAME>/tws-switcher/switch_to_mac.sh
   ```
3. Shortcut-এর ডানপাশের **Details (ⓘ)** আইকনে ক্লিক করে **Pin in Menu Bar** চালু করুন এবং **Add Keyboard Shortcut**-এ আপনার পছন্দের হটকি (যেমন: `⌃⌥⌘B`) সেট করুন!

---

## ধাপ ৩: MacBook-এ অটো-স্টার্ট (`launchd`) সেটআপ

MacBook রিস্টার্ট করলেও যেন Python HTTP সার্ভারটি ব্যাকগ্রাউন্ডে নিজে থেকেই চালু থাকে, তার জন্য `launchd` LaunchAgent তৈরি করুন।

> **সতর্কতা:** `.plist` ফাইলে `~` কাজ করে না—অবশ্যই পূর্ণ পাথ (`/Users/<YOUR_MAC_USERNAME>/...`) লিখতে হবে। আপনার ইউজারনেম জানতে Terminal-এ `whoami` চালান।

`nano ~/Library/LaunchAgents/com.tws.switcher.plist` তৈরি করে নিচের কোড পেস্ট করুন:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.tws.switcher</string>

    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>/Users/<YOUR_MAC_USERNAME>/tws-switcher/server.py</string>
    </array>

    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
    </dict>

    <key>RunAtLoad</key>
    <true/>

    <key>KeepAlive</key>
    <true/>

    <key>StandardOutPath</key>
    <string>/Users/<YOUR_MAC_USERNAME>/Library/Logs/tws-switcher.out.log</string>

    <key>StandardErrorPath</key>
    <string>/Users/<YOUR_MAC_USERNAME>/Library/Logs/tws-switcher.err.log</string>
</dict>
</plist>
```

### `.plist` ভ্যালিডেট ও লোড করার কমান্ড

```bash
# XML ফরম্যাট ঠিক আছে কি না চেক করুন
plutil -lint ~/Library/LaunchAgents/com.tws.switcher.plist

# LaunchAgent লোড করুন (আধুনিক macOS কমান্ড)
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.tws.switcher.plist 2>/dev/null || true
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tws.switcher.plist

# চলছে কি না ভেরিফাই করুন
launchctl list | grep com.tws.switcher
curl http://127.0.0.1:8765/status
```

---

## ধাপ ৪: Android-এ MacroDroid সেটআপ গাইড

Play Store থেকে **MacroDroid** ইনস্টল করুন এবং নিচের **৩টি ম্যাক্রো** তৈরি করুন।

> **আগে Webhook তৈরি করে নিন:** ম্যাক্রো ২ ও ম্যাক্রো ৩-এ MacroDroid আপনাকে দুটি **Webhook URL** দেবে—সেগুলো MacBook-এর `<MACRODROID_SLEEP_WEBHOOK_URL>` ও `<MACRODROID_DISCONNECT_WEBHOOK_URL>` জায়গায় বসিয়ে দিতে হবে।

### ম্যাক্রো ১: `Switch to Phone` (অডিও/কল বা Quick Tile-এ ফোনে সুইচ)

- **Triggers (যেগুলো চান সব যোগ করুন):**
  1. **Quick Settings Tile (রুমের বাইরে থেকে ১ ট্যাপে সুইচ):**  
     `MacroDroid Specific` → `Quick Settings Tile` → **Tile 1** সিলেক্ট করুন → Type: **Button**, Label: `TWS → Phone`।  
     *(সেভ করার পর ফোনের Notification Panel নিচে নামিয়ে Edit/পেন্সিল আইকন চেপে `TWS → Phone` টাইলটি ওপরে অ্যাড করে নিন।)*
  2. **মিডিয়া / অডিও প্লে হলে:**  
     `Device Events` → `Music / Sound Playing` → **`Music playing - started`**।
  3. **ফোনে কল এলে (অপশনাল কিন্তু কাজের):**  
     `Call/SMS` → `Call Incoming` → **Any Number**।
- **Actions (ঠিক এই ক্রমে দিন):**
  1. `Web Interactions` (বা `Connectivity`) → **`HTTP Request`**
     - **Method:** `GET`
     - **URL:** `http://<MAC_LOCAL_IP>:8765/disconnect`
     - **Timeout:** `3` seconds *(যাতে MacBook বন্ধ থাকলেও ৩ সেকেন্ড পর ফোনে কানেক্ট হয়ে যায়)*
     - **Block next actions until complete:** **টিক (Checked)** দিন
  2. `MacroDroid Specific` → **`Wait Before Next Action`** → **`1` থেকে `2` seconds** (প্রথমে `1` সেকেন্ড দিন)
  3. `Connectivity` → `Bluetooth Configure` → **`Connect Audio Device`** → আপনার `<YOUR_TWS_NAME>` সিলেক্ট করুন।
- **Constraints (খুবই গুরুত্বপূর্ণ!):**
  - `Connectivity` → `Bluetooth State` → **`Device Not Connected`** → `<YOUR_TWS_NAME>` সিলেক্ট করুন।  
  *(এটি না দিলে TWS ফোনে কানেক্ট থাকা অবস্থাতেও প্রতিবার গান প্লে করলে ম্যাক্রোটি অযথা Mac-এ রিকোয়েস্ট পাঠাবে।)*

---

### ম্যাক্রো ২: `Mac Sleep Auto-Connect` (Mac স্লিপে গেলে অটো ফোনে কানেক্ট)

- **Trigger:**
  - `Connectivity` → **`Webhook (URL)`**
  - Identifier দিন: `mac_sleep_connect`
  - MacroDroid-এর দেওয়া URL-টি কপি করুন (যেমন: `https://trigger.macrodroid.com/<DEVICE_ID>/mac_sleep_connect`) — এটিই আপনার `<MACRODROID_SLEEP_WEBHOOK_URL>`।
- **Actions:**
  1. *(অপশনাল)* `Connectivity` → `Bluetooth Configure` → **`Enable Bluetooth`**
  2. `MacroDroid Specific` → **`Wait Before Next Action`** → **`1` second**
  3. `Connectivity` → `Bluetooth Configure` → **`Connect Audio Device`** → `<YOUR_TWS_NAME>` সিলেক্ট করুন।
- **Constraints:**
  - `Connectivity` → `Bluetooth State` → **`Device Not Connected`** → `<YOUR_TWS_NAME>` সিলেক্ট করুন।

---

### ম্যাক্রো ৩: `Switch to Mac` (Mac থেকে সিগন্যাল পেলে ফোন থেকে ডিসকানেক্ট)

- **Trigger:**
  - `Connectivity` → **`Webhook (URL)`**
  - Identifier দিন: `tws_disconnect`
  - MacroDroid-এর দেওয়া URL-টি কপি করুন (যেমন: `https://trigger.macrodroid.com/<DEVICE_ID>/tws_disconnect`) — এটিই আপনার `<MACRODROID_DISCONNECT_WEBHOOK_URL>`।
- **Actions:**
  1. `Connectivity` → `Bluetooth Configure` → **`Disconnect Audio Device`** → `<YOUR_TWS_NAME>` সিলেক্ট করুন।
- **Constraints:**
  - `Connectivity` → `Bluetooth State` → **`Device Connected`** → `<YOUR_TWS_NAME>` সিলেক্ট করুন।

---

## ধাপ ৫: টেস্টিং ও ট্রাবলশুটিং চেকলিস্ট

### ৫.১ ধাপে ধাপে টেস্টিং

1. **Mac সার্ভার চলছে কি না চেক করুন:**
   ```bash
   curl http://127.0.0.1:8765/status
   ```
   `{"ok": true, "connected": true/false}` দেখতে পাবেন।
2. **Android ফোন থেকে Mac সার্ভার পাওয়া যাচ্ছে কি না চেক করুন:**
   ফোনের Chrome ব্রাউজারে ওপেন করুন: `http://<MAC_LOCAL_IP>:8765/status`। একই JSON দেখালে Wi-Fi কানেকশন একদম ঠিক আছে!
3. **Android → Mac টেস্ট:** ইয়ারফোন ফোনে কানেক্ট রেখে Mac-এ `~/tws-switcher/switch_to_mac.sh` চালান। ফোন থেকে ডিসকানেক্ট হয়ে Mac-এ কানেক্ট হবে।
4. **Mac → Android টেস্ট:** ইয়ারফোন Mac-এ কানেক্ট রেখে ফোনের Quick Settings Tile (`TWS → Phone`) ট্যাপ করুন।
5. **Sleep টেস্ট:** ইয়ারফোন Mac-এ কানেক্ট রেখে MacBook-এর লিড ক্লোজ করুন; ২–৩ সেকেন্ডের মধ্যে ফোনে কানেক্ট হয়ে যাবে।

### ৫.২ কমন সমস্যা ও সমাধান (Troubleshooting)

- **macOS Bluetooth পারমিশন সমস্যা (`launchd` থেকে `blueutil` কাজ না করলে):**  
  **System Settings → Privacy & Security → Bluetooth**-এ গিয়ে `python3` (এবং আপনার Terminal অ্যাপ) কে Bluetooth অ্যাক্সেস অ্যালাউ করুন।
- **macOS Firewall ব্লক করলে (ফোন থেকে Mac IP-তে কানেক্ট না হলে):**  
  **System Settings → Network → Firewall → Options...**-এ গিয়ে `python3`-এর জন্য **Allow incoming connections** চালু করুন। একই সাথে রাউটারে **AP Isolation / Client Isolation** বন্ধ আছে কি না নিশ্চিত হোন।
- **Android-এ MacroDroid ব্যাকগ্রাউন্ডে বন্ধ হয়ে গেলে:**
  - `Settings → Apps → MacroDroid → Battery → Unrestricted` সেট করুন।
  - Xiaomi/Samsung/OnePlus/Oppo ফোনে **Auto-start / Background activity** চালু করুন এবং Recent Apps-এ MacroDroid লক করে রাখুন।
  - `Settings → Apps → MacroDroid → Permissions → Nearby devices` অবশ্যই **Allow** রাখুন।
- **ইয়ারফোন সুইচ হতে ফেল করলে (Connection Delay Tuning):**  
  অনেক বাজেট TWS পুরোনো ডিভাইস থেকে পুরোপুরি ডিসকানেক্ট হতে ১.৫–২ সেকেন্ড সময় নেয়। সেক্ষেত্রে:
  - MacBook-এ `SWITCH_DELAY_SECONDS` বাড়িয়ে `1.5` বা `2.0` করুন।
  - MacroDroid-এর `Switch to Phone` ম্যাক্রোতে `Wait Before Next Action` বাড়িয়ে `2` সেকেন্ড করুন।
- **লগ দেখে সমস্যা ধরুন:**
  ```bash
  tail -f ~/Library/Logs/tws-switcher.out.log ~/Library/Logs/tws-switcher.err.log ~/Library/Logs/tws-switcher-sleep.log
  ```
