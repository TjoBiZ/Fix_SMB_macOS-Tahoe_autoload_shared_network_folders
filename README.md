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

    /Users/user/bin/mount_smb.py

**Make it executable:**

    chmod +x /Users/user/bin/mount_smb.py

> Use the script from your repo/article. Keep a single copy so future updates are easy.

---

## 3) Configure (optional)

Open `/Users/user/bin/mount_smb.py` and review the **CONFIG** at the top:

- `SERVER_IP` — NAS IPv4 (default `192.168.0.1`)
- `SERVER_MAC` — NAS MAC in any readable format (colons/dashes/spaces/mixed case), e.g. `00:11:22:33:44:55`
- `USERNAME` — local macOS account that owns the mounts (usually your login, here `user`)
- `SHARES` — list of shares to mount (e.g. `['share','scan']`)
- `WIFI_SUBNET` — trusted Wi-Fi CIDR (default `192.168.0.0/24`)
- `NETWORK_DIR` — stable links dir (default `~/Network`)
- `LOG_PATH` — per-user log (default `~/Library/Logs/mount_smb_python.log`)
- `ARP_RETRIES` — how many times to look for the NAS in ARP
- `MOUNT_TRIES` — Finder mount attempts before falling back to `mount_smbfs`

If your environment matches the defaults above, you can skip edits.

---

## 4) Create the LaunchAgent

**Pick the correct Python path for your system:**
- Apple Silicon (Homebrew): `/opt/homebrew/bin/python3`
- Intel (Homebrew): `/usr/local/bin/python3`
- Apple’s system Python 3: use the full path reported by `which python3`

**Create the plist:**

    cat > /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist <<'PLIST'
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
    <plist version="1.0"><dict>
      <key>Label</key><string>com.user.mountsmb.py</string>

      <key>ProgramArguments</key>
      <array>
        <string>/opt/homebrew/bin/python3</string>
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

    chmod 644 /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist

> If you’re on Intel with Homebrew in `/usr/local`, change the first ProgramArguments entry to `/usr/local/bin/python3`.

---

## 5) Load the agent (no reboot required)

    launchctl bootout gui/$(id -u)/com.user.mountsmb.py 2>/dev/null || true
    launchctl bootstrap gui/$(id -u) /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
    launchctl kickstart -k gui/$(id -u)/com.user.mountsmb.py

---

## 6) Test manually (optional)

Run the script once and verify mounts:

    /Users/user/bin/mount_smb.py

Confirm mounts (remote side + local mountpoint):

    mount | egrep '@192\.168\.0\.1/(share|scan) on /Volumes/'

Stable paths in Finder-friendly location:

    ls -la /Users/user/Network
    ls /Users/user/Network/share 2>/dev/null | head
    ls /Users/user/Network/scan  2>/dev/null | head

Check logs:

    tail -n 120 /Users/user/Library/Logs/mount_smb_python.log

You should see lines like:

    smb://user@192.168.0.1/share on /Volumes/share-1 (smbfs, nodev, nosuid, mounted by user)
    smb://user@192.168.0.1/scan  on /Volumes/scan-1  (smbfs, nodev, nosuid, mounted by user)

and the symlinks:

    /Users/user/Network/share -> /Volumes/share-1
    /Users/user/Network/scan  -> /Volumes/scan-1

---

## 7) Keychain notes

- Mount `smb://user@192.168.0.1/share` once in Finder and check **“Remember password in my keychain.”**
- The script uses Finder first (which consults Keychain). If Finder fails or is unavailable, it falls back to `mount_smbfs` (which can still use Keychain-stored creds).

---

## 8) Troubleshooting

**`env: python: No such file or directory`**  
Use the full path to `python3` in the plist (`/opt/homebrew/bin/python3` on Apple Silicon).

**Mounted but directories look empty or “Permission denied.”**  
Confirm NAS ACLs for the `user` account. Try listing via:

    smbutil view //user@192.168.0.1

**“File exists” when mounting.**  
The script checks existing mounts. If you’ve got stale symlinks, remove and let the script recreate:

    rm -f /Users/user/Network/share /Users/user/Network/scan

**Wrong Wi-Fi / captive portal.**  
The script only runs when the connected interface is within `192.168.0.0/24` **and** the NAS MAC in ARP matches `00:11:22:33:44:55`.

**Change shares or server.**  
Edit the CONFIG at the top of `/Users/user/bin/mount_smb.py`, then:

    launchctl kickstart -k gui/$(id -u)/com.user.mountsmb.py

---

## 9) Uninstall / revert

    # stop the agent
    launchctl bootout gui/$(id -u)/com.user.mountsmb.py 2>/dev/null || true

    # remove files
    rm -f /Users/user/Library/LaunchAgents/com.user.mountsmb.py.plist
    rm -f /Users/user/bin/mount_smb.py
    rm -f /Users/user/Library/Logs/mount_smb_python.log

    # optional: clean symlinks
    rm -f /Users/user/Network/share /Users/user/Network/scan

---

## 10) Security & best practices

- No passwords are stored in the script or plist — Keychain handles credentials.
- The script validates **subnet** and **NAS MAC** before any mount attempt.
- Paths under `~/Network` are stable symlinks to real `/Volumes/…` mountpoints, so app paths don’t break if the system decides to add `-1`, `-2`, etc.

---

## License

MIT License — see the project’s `LICENSE` file.


