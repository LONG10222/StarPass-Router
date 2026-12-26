"""Bounded, router-local history. Store only fixed codes and timestamps in tmpfs."""
import fcntl
import json
import os
import time
from pathlib import Path

LOG = Path('/tmp/portalproxy/quality.json')
LIMIT = 100
STATES = {'off', 'down', 'online', 'unavailable', 'checking'}
SWITCHES = {'manual', 'auto', 'recovery', 'optimize', 'core_switch'}
FIELDS = ('route', 'dns', 'shared', 'accelerator', 'core', 'sony', 'google', 'youtube')
CODES = {'ok', 'missing', 'failed', 'stale', 'off', 'skipped', 'timeout',
         'unexpected', 'tls', 'connect', 'unknown', 'dns'}


def read():
    try:
        if LOG.stat().st_size <= 65536:
            data = json.loads(LOG.read_text())
            if isinstance(data, dict) and isinstance(data.get('events'), list):
                return data
    except (OSError, ValueError):
        pass
    return {'events': []}


def record(event, results=None):
    """Multiple writers (watchdog and LuCI). Disk errors must never block recovery."""
    if event not in STATES | SWITCHES | {'diagnosis'}:
        return
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with LOG.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = read()
            now = int(time.time())
            checks = {k: results[k] for k in FIELDS if results and results.get(k) in CODES}
            item = {'at': now, 'event': event, 'checks': checks}
            if event in STATES:
                signature = [event, checks]
                if data.get('last') == signature:
                    return
                data['last'] = signature
                if event == 'down':
                    data.setdefault('since', now)
                if event in ('off', 'online'):
                    start = data.pop('since', None)
                    if event == 'online' and isinstance(start, int) and now >= start:
                        item['seconds'] = now - start
            data['events'] = ([item] + data['events'])[:LIMIT]
            tmp = LOG.with_suffix('.tmp')
            with tmp.open('w') as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(data, stream)
            tmp.replace(LOG)
    except (OSError, ValueError, TypeError):
        pass
