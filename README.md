# Fix SMB Auto-Mounts on macOS “Tahoe” After Updates (LaunchAgent + Python)

> Goal: make SMB shares auto-mount reliably after reboot/login and when Wi-Fi comes up — with no prompts — using existing Keychain credentials.

This README is a practical, copy-paste guide for sysadmins and Python-savvy power users.

**Assumptions (edit to your needs):**
- Local macOS account: **`user`**
- NAS IPv4: **`192.168.0.1`**
- NAS MAC: **`00:11:22:33:44:55`** (format-insensitive: colons/dashes/spaces/mixed case allowed)
- Trusted Wi-Fi subnet: **`192.168.0.0/24`**
- Shares to mount: **`share`**, **`scan`**
- Stable paths (Finder-friendly): **`/Users/user/Network/{share,scan}`**
- Your NAS credentials for `smb://user@192.168.0.1/...` already exist in **Keychain** (saved once via Finder)

---

## Why this is needed

After system updates or fast user switching, Finder mounts often fail because Wi-Fi connects _after_ login or DHCP/ARP is late. This solution:

- Waits for Wi-Fi **AND** ensures you’re on the **trusted CIDR**
- Verifies the NAS via **ARP MAC match**
- Mounts with **Finder** first (leverages Keychain), then **fallbacks to `mount_smbfs`**
- Creates stable **symlinks** in `~/Network` so app paths never change
- Runs on login and **on network changes** via a **LaunchAgent**
- Logs to `~/Library/Logs/mount_smb_python.log`

---

## 1) One-time prep (run as your user)

```bash
# Create helper dirs
mkdir -p /Users/user/bin /Users/user/Network

# Optional cleanup if you tried other approaches before:
sudo launchctl bootout system/com.smb.mountroot 2>/dev/null || true
sudo rm -f /Library/LaunchDaemons/com.smb.mountroot.plist /usr/local/bin/mount_smb_root.sh /var/log/mount_smb_root.log
sudo umount /Volumes/share 2>/dev/null || true
sudo umount /Volumes/scan  2>/dev/null || true
sudo rm -rf /Volumes/share /Volumes/scan

## 2) Put the Python script in place

**File path:**

```text
/Users/user/bin/mount_smb.py
```

**Make it executable:**

```bash
chmod +x /Users/user/bin/mount_smb.py
```

> Use the script from your repo/article. Keep a single copy so future updates are easy.

---

## 3) Configure (optional)

Open `/Users/user/bin/mount_smb.py` and review the **CONFIG** at the top:

- `SERVER_IP` — NAS IPv4 (default `192.168.0.1`)
- `SERVER_MAC` — NAS MAC in any readable format (colons/dashes/spaces/mixed case), e.g. `00:11:22:33:44:55`
- `USERNAME` — macOS account that owns the mounts (here `user`)
- `SHARES` — list of SMB shares to mount, e.g. `['share','scan']`
- `WIFI_SUBNET` — CIDR of the Wi-Fi you trust for auto-mounts, e.g. `192.168.0.0/24`
- `NETWORK_DIR` — where stable links will live, default `~/Network`
- `LOG_PATH` — per-user log, default `~/Library/Logs/mount_smb_python.log`
- `ARP_RETRIES` — attempts to observe NAS in ARP
- `MOUNT_TRIES` — Finder mount attempts before falling back to `mount_smbfs`

If your environment matches the defaults, you can skip edits.

---

## 4) Create LaunchAgent

Use the **correct Python path** for your system:

- Apple Silicon (Homebrew): `/opt/homebrew/bin/python3`
- Intel (Homebrew): `/usr/local/bin/python3`
- Apple system Python 3: use its full path (check `which python3`)

**Create the plist:**

~~~bash
PY=/opt/homebrew/bin/python3   # change to /usr/local/bin/python3 on Intel

cat > /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.user.mountsmb.py</string>

  <key>ProgramArguments</key>
  <array>
    <string>__PYTHON_PATH__</string>
    <string>/Users/user/bin/mount_smb.py</string>
  </array>

  <!-- Run at login -->
  <key>RunAtLoad</key><true/>

  <!-- Re-run on network changes -->
  <key>KeepAlive</key>
  <dict><key>NetworkState</key><true/></dict>

  <!-- Nudge periodically (Wi-Fi may be late) -->
  <key>StartInterval</key><integer>30</integer>

  <key>LimitLoadToSessionType</key><string>Aqua</string>

  <key>StandardOutPath</key><string>/Users/user/Library/Logs/mount_smb_python.log</string>
  <key>StandardErrorPath</key><string>/Users/user/Library/Logs/mount_smb_python.log</string>
</dict></plist>
PLIST

# inject the python path, fix perms
sed -i '' "s#__PYTHON_PATH__#${PY}#g" /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
chmod 644 /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
plutil -lint /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
~~~

**Load / reload the agent:**

```bash
launchctl bootout  gui/$(id -u)/com.user.mountsmb.py 2>/dev/null || true
launchctl bootstrap gui/$(id -u) /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
launchctl kickstart -k      gui/$(id -u)/com.user.mountsmb.py
```

**Check logs:**

```bash
tail -n 80 /Users/user/Library/Logs/mount_smb_python.log
```

---

## 5) Manual test

```bash
/Users/user/bin/mount_smb.py
mount | egrep '@192\.168\.0\.1/(share|scan) on /Volumes/'
ls -la /Users/user/Network
```

If mounts are missing, try:

```bash
sudo umount /Volumes/share 2>/dev/null || true
sudo umount /Volumes/scan  2>/dev/null || true
sudo rm -rf /Volumes/share /Volumes/scan
/Users/user/bin/mount_smb.py
```

---

## 6) Uninstall

```bash
launchctl bootout gui/$(id -u)/com.user.mountsmb.py 2>/dev/null || true
rm -f  /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
rm -f  /Users/user/bin/mount_smb.py
rm -rf /Users/user/Network
```

