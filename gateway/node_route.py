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
from datetime import datetime
from functools import lru_cache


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
        conn = HTTPConnection(host, port, timeout=30 if path.startswith("/configs?") else (10 if "/delay?" in path else 5), source_address=(host,0))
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


LIVE = Path('/etc/portalproxy/openclash-manual.yaml')

@lru_cache(maxsize=1)
def profile_privacy(revision):
    result=subprocess.run(['ruby',str(Path(__file__).with_name('openclash_prepare.rb')),
                           str(LIVE),'','','','','','','privacy'],
                          capture_output=True,text=True,check=True,timeout=4)
    encrypted,direct=map(int,result.stdout.split())
    if encrypted not in (0,1) or direct<0:raise ValueError('Bad profile summary')
    return bool(encrypted),direct


def exposure():
    encrypted=direct=None
    try:
        st=LIVE.stat()
        encrypted,direct=profile_privacy((st.st_ino,st.st_mtime_ns))
    except ERRORS:pass
    # 25 points for identification are never assumed from a protocol, node or pin.
    # 30 assess the scope of configured website protection for admitted requests.
    website=10+10*int(encrypted is True)+10*int(direct==0) if direct is not None else None
    return dict(identification='unknown',website=website,dns_encrypted=encrypted,
                direct_rules=direct)


def median(values):
    # Minimal OpenWrt Python builds omit decimal, required by statistics.
    values=sorted(values)
    i=len(values)//2
    return (values[i]+values[~i])//2


def measurements(item,url):
    extra=item.get('extra') or {}
    if not isinstance(extra,dict):return 'unknown',None
    data=extra.get(url,{}) if url and extra else item
    if not isinstance(data,dict):return 'unknown',None
    history=data.get('history')
    if not isinstance(history,list) or not history:return 'unknown',None
    now=time.time()
    values=[]
    for row in history[-5:]:
        delay=row.get('delay') if isinstance(row,dict) else None
        if type(delay) is not int or not 0<=delay<60000:continue
        stamp=row.get('time')
        if stamp is not None:
            try:
                # Go's RFC3339 timestamps may have nanosecond precision.
                iso=re.sub(r'\.\d+(?=Z|[+-])','',stamp).replace('Z','+00:00')
                if not -30<=now-datetime.fromisoformat(iso).timestamp()<=360:continue
            except (TypeError,ValueError,OverflowError,OSError):continue
        values.append(delay)
    if not values:return 'unknown',None
    valid=[x for x in values if x>0]
    if values[-1]>0:
        return 'ok',int(median(valid))
    if len(values)>=3 and not valid:return 'failed',None
    return 'unstable',int(median(valid)) if valid else None


def points(name,item):
    ms=item.get('delay')
    return (item.get('website') or 0,
            round(30*max(0,1-ms/800),1) if ms else 0,
            {'香港':15,'日本':10,'其他地区':0}[region(name)])


class Route:
    def __init__(self, api):
        self.api = api
        if str(api('/configs').get('mode')).lower() != 'rule':
            raise ValueError('Not in rule mode')
        rules = api('/rules')['rules']
        group = next((r['proxy'] for r in reversed(rules) if r.get('type','').lower()=='match'), '')
        self.path = proxy_path(group)
        self.campus = group=='StarPass Campus'
        self.refresh()

    def refresh(self):
        proxies = self.api('/proxies')['proxies']
        group = self.api(self.path)
        if group.get('type') != 'Fallback':
            raise ValueError('Not a fallback')
        self.current = group['now']
        self.fixed = group.get('fixed') or ''
        self.nodes = {}
        self.privacy=exposure() if self.campus else None
        self.counts=dict(ok=0,unstable=0,failed=0,unknown=0)
        for index,name in enumerate(group['all'],1):
            item = proxies.get(name,{})
            protocol = item.get('type','')
            if (not re.fullmatch('[A-Za-z0-9_-]{1,24}',protocol) or 'all' in item
                    or protocol.lower() in ('direct','reject','rejectdrop','pass','compatible','dns')):
                continue
            state,delay=measurements(item,group.get('testUrl'))
            self.counts[state]+=1
            row=dict(label=f'{region(name)} · #{index:02}', protocol=protocol,
                     delay=delay,state=state)
            if self.campus:
                row['website']=self.privacy['website']
                row['points']=points(name,row)
                row['score']=round(sum(row['points']),1)
            self.nodes[name]=row
        if self.current not in self.nodes or len(self.nodes)<2:
            raise ValueError('No controllable default route')

    def test(self,name,urls):
        def measure(url):
            limit=8000 if self.campus else 3500
            query=urlencode({'url':url,'timeout':limit,'expected':'204'})
            try:
                value=self.api(proxy_path(name)+'/delay?'+query).get('delay')
                return type(value) is int and 0 < value <= limit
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
    if action not in ('switch-node','auto-node','probe-now','campus-on','campus-off'):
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
        self.tried=set()
        self.samples={}
        self.last_good=None
        self.last_failure=''
        self.failure_time=0
        self.retry_after=0
        self.last_poll=0
        self.message=''
        self.hold_until=0
        self.changed=False
        self.managed=''
        self.rerank_at=0

    def record(self,name,ok):
        # Ten recent observations per node, never persisted with provider names.
        self.samples[name]=(self.samples.get(name,[])+[bool(ok)])[-10:]
        if ok:
            self.penalty.pop(name,None)
        else:
            self.penalty[name]=time.time()+120

    def recovery_batch(self,choices,limit,now):
        # Walk the eligible pool once per outage before retrying high-ranked
        # failures whose cooldown expired during a long search.
        self.tried.intersection_update(choices)
        ready=[n for n in choices if self.penalty.get(n,0)<=now]
        if not ready:
            ready=sorted(choices,key=lambda n:self.penalty[n])
        fresh=[n for n in ready if n not in self.tried]
        if not fresh:
            self.tried.clear()
            fresh=ready
        batch=fresh[:limit]
        self.tried.update(batch)
        return batch

    def rank(self,name):
        item=self.route.nodes[name]
        if self.route.campus:
            return (dict(ok=0,unstable=1,unknown=2,failed=3)[item['state']],
                    -item['score'],item['protocol'].lower() not in ('hysteria2','hy2'))
        recent=self.samples.get(name,[])
        return (('香港','日本','其他地区').index(region(name)),
                item['protocol'].lower() not in ('hysteria2','hy2'),
                -(sum(recent)+1)/(len(recent)+2),item['delay'] or 60001)

    def recovery_rank(self,name):
        # Recovery favors recently working exits. Healthy campus optimization
        # still uses its original scores and hold time.
        recent=self.samples.get(name,[])
        reliable=(sum(recent)+1)/(len(recent)+2)
        proven=self.last_good and self.last_good[0]==name and 0<=time.monotonic()-self.last_good[1]<=1800
        return (not proven, -reliable, self.rank(name))

    def note(self,message):
        self.message=message
        self.events=([{'at':int(time.time()),'message':message}]+self.events)[:8]

    def save(self,busy=False):
        data={'at':int(time.time()),'pid':self.pid,'events':self.events,
              'busy':busy,'message':self.message}
        if self.route:
            recent=self.samples.get(self.route.current,[])
            data.update(campus=self.route.campus,counts=self.route.counts,
                        managed=bool(self.managed and self.managed==self.route.fixed))
            if self.route.campus:
                data['privacy']=self.route.privacy
                data['top']=[self.route.nodes[k] for k in sorted(self.route.nodes,key=self.rank)
                             if self.route.nodes[k]['state']=='ok'][:5]
            data.update(node=self.route.nodes[self.route.current],fixed=bool(self.route.fixed),
                        successes=sum(recent),checks=len(recent),
                        cooling=sum(until>time.time() for until in self.penalty.values()))
        tmp=STATE.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False))
        tmp.chmod(0o600)
        tmp.replace(STATE)

    def poll(self,pid,force=False):
        self.changed=False
        resume={}
        if pid!=self.pid:
            # A health-worker restart need not convert an automatic choice to a manual pin.
            if pid and self.pid is None:
                try:
                    prev=json.loads(STATE.read_text())
                    if (prev.get('pid')==pid and prev.get('managed') is True and not prev.get('busy')
                            and 0<=time.time()-prev['at']<35):
                        resume=prev.get('node') or {}
                except ERRORS:pass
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
                if (resume and self.route.campus and self.route.fixed==self.route.current
                        and all(resume.get(k)==self.route.nodes[self.route.fixed][k] for k in ('label','protocol'))):
                    self.managed=self.route.fixed
                    self.rerank_at=time.time()+180
                if self.managed!=self.route.fixed:
                    self.managed=''
                if before and before!=self.route.current:
                    self.changed=True
                    self.hold_until=0
                    self.last_failure=''
                    self.note('核心更换默认线路 · '+self.route.nodes[self.route.current]['label'])
                    import quality
                    quality.record('core_switch')
        except ERRORS:
            self.route=None
        if self.route or STATE.exists():
            self.save()

    def adjust(self,results,action,urls,verify,valid):
        """A failed probe alone never switches a healthy, newly selected exit."""
        route=self.route
        if not route:
            return results
        if action in ('campus-on','campus-off'):
            self.save(True)
            try:
                from sync_nodes import change_policy
                change_policy('campus' if action=='campus-on' else 'classic',self.pid)
                self.route=Route(local_api())
                self.managed=self.last_failure=''
                self.rerank_at=self.retry_after=self.hold_until=0
                self.last_good=None
                self.penalty.clear()
                self.tried.clear()
                self.note('已启用校园网策略' if self.route.campus else '已恢复地区优先策略')
                return verify()
            except ERRORS:
                self.note('策略切换未确认，请检查线路和订阅，刷新后重试')
                return verify()
            finally:self.save()
        now=time.time()
        bad=[k for k in ('google','youtube') if results.get(k)!='ok']
        # A single failed sample must not trigger a switch.
        self.record(route.current,not bad)
        if not bad:
            self.tried.clear()
            self.last_good=(route.current,time.monotonic())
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
        optimizing=False
        if (route.campus and not action and not bad and now>=self.rerank_at
                and (not route.fixed or route.fixed==self.managed)):
            candidates=[k for k,v in route.nodes.items() if v['state']=='ok' and self.penalty.get(k,0)<=now]
            best=min(candidates,key=self.rank,default=route.current)
            gain=route.nodes[best]['score']-route.nodes[route.current]['score']
            optimizing=best!=route.current and gain>=(4 if self.managed else 0.1)
            self.rerank_at=now+(180 if optimizing else 60)
        expiring=bool(not action and not bad and self.hold_until and now>=self.hold_until and route.fixed)
        if expiring:
            action='auto-node'
        if not action and not optimizing and (not repeated or now<self.retry_after):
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
                choices=sorted((k for k in route.nodes if k!=old),
                               key=self.recovery_rank if bad and not action else self.rank)
                if optimizing:choices=[best]
                limit=2 if route.campus else 4
                if bad and not action:
                    batch=self.recovery_batch(choices,limit,now)
                else:
                    ready=[n for n in choices if self.penalty.get(n,0)<=now]
                    batch=(ready or sorted(choices,key=lambda n:self.penalty[n]))[:limit]
                with ThreadPoolExecutor(max_workers=2 if route.campus else 4) as pool:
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
            failed=after!={'google':'ok','youtube':'ok'}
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
            if optimizing:reason='校园网评分择优'
            self.managed=target if target and not action and route.campus else ''
            import quality
            quality.record('optimize' if optimizing else 'auto' if not target else 'manual' if action else 'recovery')
            self.note(reason+' · '+route.nodes[old]['label']+' → '+label)
            self.hold_until=(time.time()+600 if target and not action and not route.campus else 0)
            self.record(route.current,not failed)
            if not failed:
                self.tried.clear()
                self.last_good=(route.current,time.monotonic())
            self.last_failure=''
            if self.failure_time and not failed:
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
