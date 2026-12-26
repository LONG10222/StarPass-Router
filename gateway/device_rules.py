"""MAC preferences narrow the route of an already admitted explicit proxy request."""
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re

FILE = Path('/etc/portalproxy/device-rules.json')
ARP = Path('/proc/net/arp')
MODES = {'direct', 'game', 'starpass', 'socks'}
LIMIT = 64


def key(value):
    mac = str(value).replace(':', '').replace('-', '').lower()
    if (re.fullmatch('[a-f0-9]{12}', mac) and int(mac, 16)
            and not int(mac[:2], 16) & 1):
        return mac
    return ''


def neighbors():
    found = {}
    try:
        for row in ARP.read_text().splitlines()[1:]:
            cols = row.split()
            if len(cols) < 6 or cols[2] != '0x2':
                continue
            mac = key(cols[3])
            try:
                ip = ipaddress.IPv4Address(cols[0])
            except ValueError:
                continue
            if mac and ip.is_private and not ip.is_loopback:
                address = str(ip)
                if found.setdefault(address, mac) != mac:
                    found[address] = ''
    except OSError:
        pass
    return {ip: mac for ip, mac in found.items() if mac}


def load():
    try:
        if FILE.stat().st_size <= 8192:
            data = json.loads(FILE.read_text())
            if isinstance(data, dict) and len(data) <= LIMIT:
                return {k: v for k, v in data.items() if k and key(k) == k and v in MODES}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def permits(ip, route):
    if route == 'direct' or not ip or ip == '127.0.0.1':
        return True
    rules = load()
    return not rules or rules.get(neighbors().get(ip), route) == route


def save(mac, mode, known=()):
    if not mac or key(mac) != mac or mode not in MODES | {'follow'}:
        raise ValueError('Invalid preference')
    FILE.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with FILE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rules = load()
        if mac not in rules and mac not in known and mac not in neighbors().values():
            return {'ok': False, 'error': '设备已离线或 MAC 已变化，请刷新。'}
        if mode == 'follow':
            rules.pop(mac, None)
        else:
            rules[mac] = mode
        if len(rules) > LIMIT:
            return {'ok': False, 'error': '最多保存 64 条，请先恢复其他设备为跟随入口。'}
        tmp = FILE.with_suffix('.tmp')
        with tmp.open('w') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(rules, stream)
        tmp.replace(FILE)
    return {'ok': True}


def view(addresses, notes):
    rules = load()
    names = {key(k): v for k, v in notes.items() if key(k)}
    rows = {m: {'mac': m, 'mode': mode} for m, mode in rules.items()}
    for mac in names:
        rows.setdefault(mac, {'mac': mac, 'mode': 'follow'})
    for ip, mac in neighbors().items():
        if ip in addresses or mac in rules or mac in names:
            rows[mac] = {'mac': mac, 'address': ip, 'mode': rules.get(mac, 'follow')}
    for mac, row in rows.items():
        row['note'] = names.get(mac, '')
    return list(rows.values())[:128]
