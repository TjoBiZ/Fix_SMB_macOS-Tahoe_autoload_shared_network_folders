#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import print_function

import os, sys, time, subprocess, shlex, re, errno, datetime, socket, struct

# ------------------ CONFIG ------------------
CONFIG = {
    # SMB server and shares
    'SERVER_IP'   : '192.168.0.1',
    'SERVER_MAC'  : '00:11:22:33:44:55',   # any case / separators accepted
    'USERNAME'    : 'user',
    'SHARES'      : ['share', 'scan'],

    # Only act when the primary IPv4 is in this subnet
    'WIFI_SUBNET' : '192.168.0.0/24',

    # Paths
    'NETWORK_DIR' : os.path.expanduser('~/Network'),
    'LOG_PATH'    : os.path.expanduser('~/Library/Logs/mount_smb_python.log'),

    # Timing
    'ARP_RETRIES' : 10,   # ARP retries (1s apart)
    'MOUNT_TRIES' : 60,   # osascript attempts (1s apart)
}
# --------------------------------------------

def now(): return datetime.datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")

def log(msg):
    line = u"{} {}".format(now(), msg)
    try:
        sys.stdout.write(line + "\n"); sys.stdout.flush()
    except: pass
    try:
        with open(CONFIG['LOG_PATH'], 'a') as f: f.write(line + "\n")
    except: pass

def run(cmd, shell=False):
    try:
        args = cmd if (shell or not isinstance(cmd, str)) else shlex.split(cmd)
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=shell)
        out, err = p.communicate(); rc = p.returncode
        if not isinstance(out, str): out = out.decode('utf-8', 'ignore')
        if not isinstance(err, str): err = err.decode('utf-8', 'ignore')
        return rc, out, err
    except OSError as e:
        return 127, "", str(e)

def ip_to_int(ip): return struct.unpack("!I", socket.inet_aton(ip))[0]
def cidr_match(ip, cidr):
    try:
        net, pfx = cidr.split('/'); pfx = int(pfx)
        mask = (0xffffffff << (32 - pfx)) & 0xffffffff
        return (ip_to_int(ip) & mask) == (ip_to_int(net) & mask)
    except: return False

def default_interface():
    rc, out, _ = run(['/sbin/route', '-n', 'get', 'default'])
    if rc != 0: return None
    m = re.search(r'interface:\s+([^\s]+)', out)
    return m.group(1) if m else None

def ipv4_for_iface(iface):
    if not iface: return None
    rc, out, _ = run(['/usr/sbin/ipconfig', 'getifaddr', iface])
    ip = out.strip()
    return ip if rc == 0 and re.match(r'^\d+\.\d+\.\d+\.\d+$', ip) else None

def normalize_mac(s):
    if not s: return ""
    s = re.sub(r'[^0-9a-f]', '', s.strip().lower())
    return ':'.join( for i in range(0, len(s), 2)])

def arp_mac_for_ip(ip):
    rc, out, _ = run(['/usr/sbin/arp', '-n', ip])
    if rc != 0: return ""
    m = re.search(r'\bat\s+([0-9a-fA-F:\- ]+)\s+on\s', out)
    return normalize_mac(m.group(1)) if m else ""

def ensure_dir(path):
    try: os.makedirs(path)
    except OSError as e:
        if e.errno != errno.EEXIST: raise

def mounted_path_for_share(server_ip, share_name):
    rc, out, _ = run(['/sbin/mount'])
    if rc != 0: return None
    pattern = re.compile(r'@{}/{}\s+on\s+(\S+)'.format(re.escape(server_ip), re.escape(share_name)))
    for line in out.splitlines():
        if '@{}/{}'.format(server_ip, share_name) in line:
            m = pattern.search(line)
            if m: return m.group(1)
    return None

def mount_via_osascript(server_ip, share_name, username):
    script = u'''try
mount volume "smb://{}/{}" as user name "{}"
end try'''.format(server_ip, share_name, username)
    rc, _, _ = run(['/usr/bin/osascript', '-e', script])
    return rc == 0

def mount_via_mount_smbfs(server_ip, share_name, username, dest):
    ensure_dir(dest)
    rc, _, err = run(['/sbin/mount_smbfs', '-f', '0644', '-d', '0755',
                      '//{}@{}/{}'.format(username, server_ip, share_name), dest])
    if rc != 0: log("mount_smbfs error for {}: rc={} err={}".format(share_name, rc, err.strip()))
    return rc == 0

def stable_link(link_path, target_path):
    try:
        if os.path.islink(link_path) or os.path.exists(link_path):
            cur = os.path.realpath(link_path)
            if cur == os.path.realpath(target_path): return
            try: os.remove(link_path)
            except: pass
        os.symlink(target_path, link_path)
    except Exception as e:
        log("symlink error: {} -> {} ({})".format(link_path, target_path, e))

def main():
    cfg = CONFIG
    ensure_dir(os.path.dirname(cfg['LOG_PATH']))
    ensure_dir(cfg['NETWORK_DIR']); ensure_dir(os.path.join(cfg['NETWORK_DIR'], '.mnt'))

    iface = default_interface()
    ip = ipv4_for_iface(iface)
    if not ip:
        log("No IPv4 yet (iface={}), exiting.".format(iface)); return 0
    if not cidr_match(ip, cfg['WIFI_SUBNET']):
        log("IPv4 {} not in {}, exiting.".format(ip, cfg['WIFI_SUBNET'])); return 0
    log("Default iface={} IPv4={} matches {} — proceeding.".format(iface, ip, cfg['WIFI_SUBNET']))

    want = normalize_mac(cfg['SERVER_MAC']); mac = ""
    for _ in range(cfg['ARP_RETRIES']):
        mac = arp_mac_for_ip(cfg['SERVER_IP'])
        if mac: break
        time.sleep(1)
    if want and mac and mac != want:
        log("ARP MAC mismatch for {}: saw {}, expected {} — exiting.".format(cfg['SERVER_IP'], mac, want)); return 0
    log("ARP {}: {}".format(cfg['SERVER_IP'], mac or "unresolved"))

    for share in cfg['SHARES']:
        mp = mounted_path_for_share(cfg['SERVER_IP'], share)
        if mp:
            log("{} already mounted at {}".format(share, mp))
            stable_link(os.path.join(cfg['NETWORK_DIR'], share), mp)
            continue

        log("Trying to mount {} via Finder (osascript)...".format(share))
        ok = False
        for attempt in range(cfg['MOUNT_TRIES']):
            mount_via_osascript(cfg['SERVER_IP'], share, cfg['USERNAME'])
            time.sleep(1)
            mp = mounted_path_for_share(cfg['SERVER_IP'], share)
            if mp: ok = True; break
            if (attempt + 1) % 10 == 0: log("Retry {} for {}...".format(attempt + 1, share))

        if not ok:
            log("Finder path did not attach; falling back to mount_smbfs for {}.".format(share))
            dest = os.path.join(cfg['NETWORK_DIR'], '.mnt', share)
            ok = mount_via_mount_smbfs(cfg['SERVER_IP'], share, cfg['USERNAME'], dest)
            mp = dest if ok else None

        if ok and mp:
            log("Mounted {} at {}".format(share, mp))
            stable_link(os.path.join(cfg['NETWORK_DIR'], share), mp)
        else:
            log("Failed to mount {}".format(share))
    return 0

if __name__ == '__main__':
    try: sys.exit(main())
    except KeyboardInterrupt: pass
