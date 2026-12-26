"""Explicit admin diagnostics. No caller-supplied hosts, config writes or line changes."""
import fcntl
import ipaddress
import json
from pathlib import Path
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from entry import option,service_running
from xianniu_router.dns import resolve_real
import vpn_health

ROOT=Path('/tmp/portalproxy')
SONY='https://www.playstation.com/zh-hans-hk/'


def dns_test():
    try:
        resolve_real('www.playstation.com',option('portalproxy','main.local_dns'),timeout=3)
        return 'ok'
    except (ValueError,OSError,IndexError):return 'failed'


def route_test():
    try:
        p=subprocess.run(['ip','-4','route','show','default'],capture_output=True,text=True,timeout=3,check=True)
        return 'ok' if any(line.startswith('default ') for line in p.stdout.splitlines()) else 'missing'
    except (OSError,subprocess.SubprocessError):return 'unknown'


def listener(kind,host):
    try:
        row=json.loads((ROOT/('entry-'+kind+'.json')).read_text())
        if abs(time.time()-row['updated_at'])>5 or not row.get('running'):return 'stale'
        port=row['port']
        if type(port) is not int or not 0<port<=65535:return 'failed'
        with socket.create_connection((host,port),timeout=2):pass
        return 'ok'
    except (OSError,ValueError,KeyError,TypeError):return 'failed'


def sony(proxy):
    args=['/usr/bin/curl','-q','--silent','--head','--output','/dev/null','--write-out','%{http_code}',
          '--connect-timeout','4','--max-time','7','--noproxy','' if proxy else '*']
    if proxy:args+=['--proxy',proxy]
    try:
        result=subprocess.run(args+[SONY],capture_output=True,text=True,timeout=8)
        if result.returncode==0:return 'ok' if 200<=int(result.stdout)<400 else 'unexpected'
        return {6:'dns',28:'timeout',35:'tls',60:'tls'}.get(result.returncode,'connect')
    except (OSError,ValueError,subprocess.SubprocessError):return 'unknown'


def run():
    with (ROOT/'diagnosis.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'ok':False,'error':'已有诊断正在运行。'}
        host=ipaddress.IPv4Address(option('portalproxy','main.listen_ip'))
        if not host.is_private or host.is_loopback or host.is_unspecified:raise ValueError()
        enabled=vpn_health.configured()
        try:proxy=vpn_health.proxy_address() if enabled else None
        except (OSError,ValueError,TypeError,KeyError):proxy=None
        values={'core':'off','google':'skipped','youtube':'skipped','sony':'skipped'}
        if enabled:
            running=service_running('openclash')
            values['core']='ok' if running else 'unknown' if running is None else 'failed'
        with ThreadPoolExecutor(max_workers=6) as pool:
            checks={'route':pool.submit(route_test),'dns':pool.submit(dns_test)}
            for kind in ('shared','accelerator'):
                checks[kind]=pool.submit(listener,kind,str(host))
            if proxy or not enabled:checks['sony']=pool.submit(sony,proxy)
            if proxy:
                for name,url in vpn_health.TARGETS.items():
                    checks[name]=pool.submit(vpn_health.probe,proxy,url)
            for key,future in checks.items():
                try:values[key]=future.result()
                except (OSError,ValueError,subprocess.SubprocessError):values[key]='unknown'
        if enabled!=vpn_health.configured():return {'ok':False,'error':'诊断期间出口已变化，请重试。'}
        return {'ok':True,'checks':values,'at':int(time.time()),'via_proxy':bool(proxy)}
