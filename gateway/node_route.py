"""Manage only the default fallback of the StarPass-owned manual core."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import quote, urlencode
import ipaddress
import json
import os
import re
import subprocess
import time

from entry import option

ROOT = Path('/tmp/portalproxy')
STATE = ROOT / 'node-route.json'
REQUEST = ROOT / 'node-request'
ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
          HTTPException, subprocess.SubprocessError)


def manual_pid():
    reply = subprocess.run(['ubus','-t','2','call','service','list','{"name":"openclash"}'],
                           check=True, capture_output=True, text=True, timeout=3)
    services = json.loads(reply.stdout).get('openclash', {}).get('instances', {})
    entry = services.get('starpass_manual', {})
    return entry.get('pid') if entry.get('running') else None


def local_api():
    secret = option('openclash','config.dashboard_password')
    ip = ipaddress.IPv4Address(option('portalproxy','main.listen_ip') if secret else '127.0.0.1')
    port = int(option('openclash','config.cn_port','9090'))
    if not ip.is_private or ip.is_unspecified or not 1 <= port <= 65535:
        raise ValueError('Invalid local controller')
    def request(path, method='GET', data=None):
        host = str(ip)
        # Bind to the same local address. No proxy environment or redirects.
        conn = HTTPConnection(host, port, timeout=30 if path.startswith("/configs?") else 5, source_address=(host,0))
        try:
            headers = {'Content-Type':'application/json'}
            if secret:
                headers['Authorization'] = 'Bearer ' + secret
            conn.request(method,path,json.dumps(data) if data else None,headers)
            response = conn.getresponse()
            if method != 'GET' and response.status == 204:
                return
            if response.status != 200:
                raise OSError('Controller unavailable')
            return json.loads(response.read(4194305))
        finally:
            conn.close()
    return request


def region(name):
    if re.search(r'香港|🇭🇰|\bHK\d*\b|Hong[ -]?Kong',name,re.I):
        return '香港'
    if re.search(r'日本|东京|大阪|🇯🇵|\bJP\d*\b|Japan',name,re.I):
        return '日本'
    return '其他地区'


def proxy_path(name):
    if name in ('','.','..'):
        raise ValueError('Invalid group')
    return '/proxies/' + quote(name,safe='')


class Route:
    def __init__(self, api):
        self.api = api
        if str(api('/configs').get('mode')).lower() != 'rule':
            raise ValueError('Not in rule mode')
        rules = api('/rules')['rules']
        group = next((r['proxy'] for r in reversed(rules) if r.get('type','').lower()=='match'), '')
        self.path = proxy_path(group)
        self.refresh()

    def refresh(self):
        proxies = self.api('/proxies')['proxies']
        group = self.api(self.path)
        if group.get('type') != 'Fallback':
            raise ValueError('Not a fallback')
        self.current = group['now']
        self.fixed = group.get('fixed') or ''
        self.nodes = {}
        for index,name in enumerate(group['all'],1):
            item = proxies.get(name,{})
            protocol = item.get('type','')
            if (not re.fullmatch('[A-Za-z0-9_-]{1,24}',protocol) or 'all' in item
                    or protocol.lower() in ('direct','reject','rejectdrop','pass','compatible','dns')):
                continue
            history = item.get('history') or [{}]
            delay = history[-1].get('delay')
            self.nodes[name] = dict(label=f'{region(name)} · #{index:02}', protocol=protocol,
                                    delay=delay if type(delay) is int and 0 < delay < 60000 else None)
        if self.current not in self.nodes or len(self.nodes)<2:
            raise ValueError('No controllable default route')

    def test(self,name,urls):
        def measure(url):
            query=urlencode({'url':url,'timeout':3500,'expected':'204'})
            try:
                value=self.api(proxy_path(name)+'/delay?'+query).get('delay')
                return type(value) is int and 0 < value <= 3500
            except ERRORS:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            return all(pool.map(measure, urls))

    def choose(self, name):
        if name and name not in self.nodes:
            raise ValueError('Not a group member')
        if name:
            self.api(self.path,'PUT',{'name':name})
        else:
            self.api(self.path,'DELETE')


def enqueue(action):
    if action not in ('switch-node','auto-node','probe-now'):
        raise ValueError('Invalid operation')
    state = json.loads(STATE.read_text())
    pid = manual_pid()
    if not pid or state.get('pid')!=pid or abs(time.time()-state['at'])>35 or state.get('busy'):
        return {'ok':False,'error':'星渡专用核心尚未就绪或正在检测。'}
    queued=int(time.time())
    try:
        fd=os.open(REQUEST,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        return {'ok':False,'error':'已有待处理的操作。'}
    with os.fdopen(fd,'w') as f:
        json.dump({'pid':pid,'action':action,'at':time.time()},f)
    return {'ok':True,'queued_at':queued}


def pending(pid):
    if not REQUEST.exists():
        return None
    try:
        obj=json.loads(REQUEST.read_text())
        if pid and obj['pid']==pid and abs(time.time()-obj['at'])<30:
            return obj['action']
    except ERRORS:
        pass
    finally:
        REQUEST.unlink(missing_ok=True)


class Tracker:
    def __init__(self):
        self.pid=None
        self.events=[]
        self.route=None
        self.penalty={}
        self.samples={}
        self.last_failure=''
        self.failure_time=0
        self.retry_after=0
        self.last_poll=0
        self.message=''
        self.hold_until=0
        self.changed=False

    def record(self,name,ok):
        # Ten recent observations per node, never persisted with provider names.
        self.samples[name]=(self.samples.get(name,[])+[bool(ok)])[-10:]
        if ok:
            self.penalty.pop(name,None)
        else:
            self.penalty[name]=time.time()+120

    def rank(self,name):
        item=self.route.nodes[name]
        recent=self.samples.get(name,[])
        return (('香港','日本','其他地区').index(region(name)),
                item['protocol'].lower() not in ('hysteria2','hy2'),
                -(sum(recent)+1)/(len(recent)+2),item['delay'] or 60001)

    def note(self,message):
        self.message=message
        self.events=([{'at':int(time.time()),'message':message}]+self.events)[:8]

    def save(self,busy=False):
        data={'at':int(time.time()),'pid':self.pid,'events':self.events,
              'busy':busy,'message':self.message}
        if self.route:
            recent=self.samples.get(self.route.current,[])
            data.update(node=self.route.nodes[self.route.current],fixed=bool(self.route.fixed),
                        successes=sum(recent),checks=len(recent),
                        cooling=sum(until>time.time() for until in self.penalty.values()))
        tmp=STATE.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False))
        tmp.chmod(0o600)
        tmp.replace(STATE)

    def poll(self,pid,force=False):
        self.changed=False
        if pid!=self.pid:
            self.__init__()
            self.pid=pid
            STATE.unlink(missing_ok=True)
        if not pid or (not force and time.time()-self.last_poll<10):
            return
        self.last_poll=time.time()
        try:
            if manual_pid()!=pid:
                self.route=None
            else:
                before=self.route.current if self.route else None
                self.route=Route(local_api())
                for mapping in (self.samples,self.penalty):
                    for name in list(mapping):
                        if name not in self.route.nodes:del mapping[name]
                if before and before!=self.route.current:
                    self.changed=True
                    self.hold_until=0
                    self.last_failure=''
                    self.note('核心更换默认线路 · '+self.route.nodes[self.route.current]['label'])
        except ERRORS:
            self.route=None
        if self.route or STATE.exists():
            self.save()

    def adjust(self,results,action,urls,verify,valid):
        """A failed probe alone never switches a healthy, newly selected exit."""
        route=self.route
        if not route:
            return results
        now=time.time()
        bad=[k for k,v in results.items() if v!='ok']
        # A single failed sample must not trigger a switch.
        self.record(route.current,not bad)
        if not bad and self.failure_time:
            self.note('外网恢复 · 用时 %d 秒'%max(0,now-self.failure_time))
            self.failure_time=0
        if bad and not self.failure_time:
            self.failure_time=now
            self.note('检测失败 · '+' / '.join(bad))
        repeated=bool(bad and self.last_failure==route.current)
        self.last_failure=route.current if bad else ''
        if action=='probe-now':
            self.note('手动检测 · '+(' / '.join(bad)+' 异常' if bad else '两项通过'))
        expiring=bool(not action and not bad and self.hold_until and now>=self.hold_until and route.fixed)
        if expiring:
            action='auto-node'
        if not action and (not repeated or now<self.retry_after):
            self.save()
            return results
        if action=='probe-now':
            self.save()
            return results
        self.retry_after=now+15
        self.save(True)
        old,old_pin=route.current,route.fixed
        target=None
        applied=False
        try:
            if action=='auto-node':
                target=''
            else:
                choices=sorted((k for k in route.nodes if k!=old),key=self.rank)
                ready=[n for n in choices if self.penalty.get(n,0)<=now]
                # If all exits have failed, retry the least recently failed ones.
                batch=(ready or sorted(choices,key=lambda n:self.penalty[n]))[:4]
                with ThreadPoolExecutor(max_workers=4) as pool:
                    passed=list(pool.map(lambda k:route.test(k,urls),batch))
                for name,ok in zip(batch,passed):
                    self.record(name,ok)
                target=next((n for n,ok in zip(batch,passed) if ok),None)
                if target is None:
                    self.note('本轮候选未通过双站检测，保留原线路，稍后重试')
                    return results
            if not valid():
                return results
            route.refresh()
            if (route.current,route.fixed)!=(old,old_pin):
                self.note('核心已换线，取消本次操作')
                return verify()
            route.choose(target)
            applied=True
            route.refresh()
            after=verify()
            if not valid():
                return results
            failed=set(after)!=set(results) or any(v!='ok' for v in after.values())
            if not target and failed and old_pin and not bad:
                # Automatic release or explicit release returned to a broken path.
                # Never overwrite a concurrent user choice or a replacement core.
                route.refresh()
                if not route.fixed and old_pin in route.nodes and valid():
                    self.record(route.current,False)
                    route.choose(old_pin)
                    route.refresh()
                    self.hold_until=time.time()+600 if expiring else 0
                    self.note('自动线路复测失败，已恢复先前选择')
                    return verify()
                return after
            if target and (route.current!=target or failed):
                self.record(target,False)
                route.refresh()
                if route.fixed==target and valid():
                    route.choose(old_pin)
                    route.refresh()
                self.note('新线路入口复测未通过，已退出本次选择')
                return verify()
            route.refresh()
            if (target and route.current!=target) or (not target and route.fixed):
                self.note('选中线路已变化，等待重新检测')
                return verify()
            label=route.nodes[route.current]['label']
            reason='恢复自动选择' if not target else '手动换线' if action else '连续检测失败，自动换线'
            self.note(reason+' · '+route.nodes[old]['label']+' → '+label)
            self.hold_until=(time.time()+600 if target and not action else 0)
            self.record(route.current,not failed)
            self.last_failure=''
            if self.failure_time and all(v=='ok' for v in after.values()):
                self.note('外网恢复 · 用时 %d 秒'%max(0,time.time()-self.failure_time))
                self.failure_time=0
            return after
        except ERRORS:
            if applied and (target or (old_pin and not bad)):
                try:
                    if valid() and (route.api(route.path).get('fixed') or '')==target:
                        route.choose(old_pin)
                        route.refresh()
                        if expiring:self.hold_until=time.time()+600
                except ERRORS:
                    pass
            self.note('控制器未确认操作，等待重新检测')
            return {k:'connect' for k in results}
        finally:
            self.save()
