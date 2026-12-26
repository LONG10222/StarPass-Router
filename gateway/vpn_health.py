#!/usr/bin/python3
"""Verify the configured StarPass LAN entry from the router itself."""

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
from pathlib import Path
import subprocess
import time

from entry import option
import node_route
import quality

STATUS = Path('/tmp/portalproxy/vpn-health.json')
ENTRY = STATUS.with_name('entry-shared.json')
SELECTOR = Path('/etc/openclash/custom/oc-auto-select.rb')
TARGETS = {
    'google': 'https://www.google.com/generate_204',
    'youtube': 'https://www.youtube.com/generate_204',
}


def configured():
    return (option('portalproxy', 'main.starpass_enabled') == '1'
            or option('openclash', 'config.enable') == '1')


def core_pid():
    result = subprocess.run(
        ['ubus', '-t', '2', 'call', 'service', 'list', '{"name":"openclash"}'],
        capture_output=True, text=True, timeout=3, check=True)
    instances = json.loads(result.stdout).get('openclash', {}).get('instances', {})
    for name in ('starpass_manual', 'openclash'):
        instance = instances.get(name, {})
        if instance.get('running'):
            return instance.get('pid')
    return None


def proxy_address():
    data = json.loads(ENTRY.read_text())
    if data.get('route') != 'starpass' or abs(time.time() - ENTRY.stat().st_mtime) > 5:
        return None
    address = ipaddress.IPv4Address(option('portalproxy', 'main.listen_ip'))
    port = int(data['port'])
    if not address.is_private or address.is_loopback or not 1 <= port <= 65535:
        raise ValueError('Invalid StarPass endpoint')
    return f'http://{address}:{port}'


def probe(proxy, url):
    try:
        result = subprocess.run(
            ['/usr/bin/curl', '-q', '--noproxy', '', '--proxy', proxy,
             '--connect-timeout', '5', '--max-time', '8', '--silent',
             '--output', '/dev/null', '--write-out', '%{http_code}', url],
            capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return 'timeout'
    if result.returncode == 0:
        return 'ok' if result.stdout == '204' else 'unexpected'
    if result.returncode == 28:
        return 'timeout'
    if result.returncode in (35, 51, 60):
        return 'tls'
    return 'connect'


def verify(proxy):
    with ThreadPoolExecutor(max_workers=len(TARGETS)) as pool:
        return dict(zip(TARGETS, pool.map(lambda url: probe(proxy, url), TARGETS.values())))


def recover():
    # The legacy OpenClash GLOBAL selector uses its own lock, shared with cron.
    # Rule-mode StarPass falls back through the configured core group itself.
    if SELECTOR.is_file() and option('openclash', 'config.proxy_mode') == 'global':
        subprocess.Popen(['/usr/bin/ruby', str(SELECTOR)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def publish(state, results=None):
    STATUS.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    previous = {}
    try:
        previous = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        pass
    now = int(time.time())
    temp = STATUS.with_suffix('.tmp')
    temp.write_text(json.dumps({'state': state, 'checked_at': now, 'results': results or {}}))
    temp.chmod(0o600)
    temp.replace(STATUS)
    evidence = results
    if state == 'down' and previous.get('state') != 'down':
        from diagnostics import route_test
        evidence = dict(results or {}, route=route_test())
    if state != previous.get('state') or (results or {}) != previous.get('results'):
        quality.record(state, evidence)
    if state != previous.get('state') and state in ('online', 'down'):
        message = ('Google and YouTube reachable through StarPass' if state == 'online'
                   else 'StarPass cannot reach all Internet check targets; retrying')
        subprocess.run(['logger', '-t', 'starpass-vpn', message], check=False, timeout=2)


def run():
    tracker = node_route.Tracker()
    previous = None
    failures = 0
    next_check = recovery_at = 0
    starting_at = time.monotonic()
    while True:
        try:
            wanted = configured()
            pid = core_pid() if wanted else None
            identity = (wanted, pid)
            now = time.monotonic()
            if identity != previous:
                failures = 0
                starting_at = now
                recovery_at = next_check = 0
                publish('checking' if wanted else 'off')
                previous = identity
            action = node_route.pending(pid)
            tracker.poll(pid, force=bool(action))
            if wanted and (action or tracker.changed or now >= next_check):
                try:
                    proxy = proxy_address() if pid else None
                except FileNotFoundError:
                    proxy = None
                if proxy:
                    results = verify(proxy)
                    if not configured() or core_pid() != pid:
                        previous = None
                        continue
                    if tracker.route:
                        def valid():
                            return (node_route.manual_pid() == pid and configured()
                                    and proxy_address() == proxy)
                        if action or any(v != 'ok' for v in results.values()):
                            publish('checking' if action else 'down', results)
                        results = tracker.adjust(results, action, list(TARGETS.values()),
                                                 lambda: verify(proxy), valid)
                        if not valid():
                            previous = None
                            continue
                    if not configured() or core_pid()!=pid or proxy_address()!=proxy:
                        previous=None
                        continue
                    healthy = results==dict.fromkeys(TARGETS,'ok')
                    failures = 0 if healthy else failures+1
                    publish('online' if healthy else 'down', results)
                    if tracker.route and not action and not tracker.changed:
                        import sync_nodes
                        sync_nodes.start(auto=True)
                    next_check = time.monotonic() + (30 if healthy else 5 if failures==1 else 15)
                    if not healthy and not tracker.route and now >= recovery_at:
                        recover()
                        recovery_at = now + 60
                else:
                    publish('down' if now - starting_at >= 15 else 'checking')
                    next_check = now + 3
            elif not wanted and now >= next_check:
                publish('off')
                next_check = now + 60
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            publish('unavailable')
            previous = None
        time.sleep(3)


if __name__ == '__main__':
    run()
