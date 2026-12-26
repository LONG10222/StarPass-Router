"""Validate a saved subscription off-line from the live entry before committing it."""
import fcntl,json,os,socket,subprocess,sys,tempfile,time,ssl
from pathlib import Path
from http.client import HTTPException
import monitor,node_route,vpn_health,net
from entry import option

ROOT=Path('/tmp/portalproxy')
STATUS=ROOT/'sync.json'
PREPARE=Path(__file__).with_name('openclash_prepare.rb')
LIVE=Path('/etc/portalproxy/openclash-manual.yaml')
GAME=Path('/etc/portalproxy/providers/subscription.yaml')
CORE='/etc/openclash/clash'


def state(phase,message,**fields):
    monitor.save(STATUS,dict(phase=phase,message=message,at=int(time.time()),**fields))


def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name,path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return str(s.getsockname()[1])


def run(args,secret=''):
    return subprocess.run(args,input=secret,text=True,check=True,capture_output=True,timeout=30).stdout


def render(source,target,test=False,policy=None):
    if policy is None:policy=option("portalproxy","main.route_policy")
    http,api,dns=[port() for _ in range(3)] if test else [
        option('openclash','config.http_port','7890'),option('openclash','config.cn_port','9090'),'18753']
    run(['ruby',str(PREPARE),str(source),str(target),http,api,option('portalproxy','main.local_dns'),
         '127.0.0.1' if test else option('portalproxy','main.listen_ip'),dns,policy],
        '' if test else option('openclash','config.dashboard_password'))
    return 'http://127.0.0.1:'+http


def healthy(proxy):
    return vpn_health.verify(proxy)==dict.fromkeys(vpn_health.TARGETS,'ok')


def trial(folder,source):
    test=folder/'trial.yaml'
    proxy=render(source,test,True)
    for name in ['Country.mmdb','GeoSite.dat','GeoIP.dat','ASN.mmdb']:
        file=Path('/etc/openclash')/name
        if file.is_file():(folder/name).symlink_to(file)
    args=[CORE,'-d',str(folder),'-f',str(test)]
    env=dict(os.environ,SAFE_PATHS=str(folder)+':/etc/openclash')
    subprocess.run(args+['-t'],env=env,capture_output=True,timeout=30,check=True)
    proc=subprocess.Popen(args,env=env,group=65534,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            if proc.poll() is not None:raise ValueError('Trial startup')
            time.sleep(.5)
            try:
                with socket.create_connection(('127.0.0.1',int(proxy.rsplit(':',1)[1])),.3):break
            except OSError:continue
        else:raise ValueError('Trial listen')
        for _ in range(3):
            if healthy(proxy) and proc.poll() is None:return
            time.sleep(1)
        raise ValueError('Trial failed')
    finally:
        proc.terminate()
        try:proc.wait(5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()


def commit(files,api,proxy,valid,finalize=None):
    saved={path:path.read_bytes() if path.exists() else None for path in files}
    def reload():
        api('/configs?force=true','PUT',{'path':str(LIVE)})
    if not proxy or not valid():raise ValueError('Changed profile')
    changed=[]
    try:
        for path,data in files.items():
            atomic(path,data)
            changed.append(path)
        reload()
        if not healthy(proxy) and not healthy(proxy):raise ValueError('Verification failed')
        if finalize:finalize()
    except Exception:
        for path in reversed(changed):
            if saved[path] is None:path.unlink(missing_ok=True)
            else:atomic(path,saved[path])
        if LIVE in changed and valid():
            reload()
        raise


def change_policy(policy,pid):
    if policy not in ('campus','classic'):raise ValueError('Unknown policy')
    from control import set_options
    with open(ROOT/'maintenance.lock','a') as task, open('/tmp/portalproxy-features.lock','a') as features:
        for f in (task,features):fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=Path(option('openclash','config.config_path'))
        if path.resolve().parent!=Path('/etc/openclash/config') or path.is_symlink():
            raise ValueError('Unexpected source')
        before=path.read_bytes()
        def valid():
            return (pid and pid==node_route.manual_pid() and option('portalproxy','main.starpass_enabled')=='1'
                    and str(path)==option('openclash','config.config_path') and path.read_bytes()==before
                    and not run(['uci','changes','portalproxy']).strip())
        if not valid():raise ValueError('Cannot switch')
        with tempfile.TemporaryDirectory(dir='/tmp',prefix='starpass-policy-') as tmp:
            candidate=Path(tmp)/'policy.yaml'
            render(path,candidate,policy=policy)
            run([CORE,'-t','-d','/etc/openclash','-f',str(candidate)])
            api=node_route.local_api()
            def finish():
                if not valid() or node_route.Route(api).campus!=(policy=='campus'):
                    raise ValueError('Policy mismatch')
                set_options(route_policy=policy)
            commit({LIVE:candidate.read_bytes()},api,vpn_health.proxy_address(),valid,finish)


def source():
    rows=[row for row in monitor.sources() if row['starpass']]
    if len(rows)!=1:raise ValueError('Ambiguous source')
    return rows[0]


class TemporaryDownloadError(Exception):
    pass


def download(row):
    try:
        return net.request(row['url'],headers={'User-Agent':row['agent']},limit=5*1024*1024)[1]
    except (PermissionError,ssl.SSLError):
        raise
    except (OSError,HTTPException) as exc:
        raise TemporaryDownloadError from exc


def update(dry=False):
    pid=node_route.manual_pid()
    if not pid or option('portalproxy','main.starpass_enabled')!='1':
        return state('error','请先开启星渡专用核心')
    row=source()
    path=Path(option('openclash','config.config_path'))
    if path.resolve().parent!=Path('/etc/openclash/config') or path.is_symlink():
        raise ValueError('Unexpected source')
    before=path.read_bytes()
    state('running','正在下载订阅并检查节点')
    body=download(row)
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='starpass-sync-') as tmp:
        folder=Path(tmp)
        raw=folder/'raw.yaml'
        raw.write_bytes(body)
        candidate=folder/'candidate.yaml'
        info=json.loads(run(['ruby',str(PREPARE.with_name('merge_nodes.rb')),str(path),str(raw),str(candidate)]))
        if not dry and not info['changed'] and (not row['game'] or (GAME.exists() and GAME.read_bytes()==before)):
            return state('ok','节点没有变化',count=info['count'])
        state('running','正在独立验证 Google 和 YouTube')
        trial(folder,candidate)
        if dry:return state('ok','候选节点验证通过，未替换配置',count=info['count'])
        with open('/tmp/portalproxy-features.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            def valid():
                return (node_route.manual_pid()==pid and option('portalproxy','main.starpass_enabled')=='1'
                        and option('openclash','config.config_path')==str(path) and source()==row)
            if not valid() or path.read_bytes()!=before:raise ValueError('Configuration changed')
            manual=folder/'live.yaml'
            render(candidate,manual)
            files={path:candidate.read_bytes(),LIVE:manual.read_bytes()}
            if row['game']:files[GAME]=files[path]
            proxy=vpn_health.proxy_address()
            state('running','正在应用并复测实际入口')
            commit(files,node_route.local_api(),proxy,valid)
            state('ok','节点已更新，实际入口双站复测通过',count=info['count'])


RETRIES=(900,1800,3600)


def due(old,auto,now):
    stamp=old.get('at')
    if type(stamp) not in (float,int) or stamp>now+30:return True
    if old.get('phase')=='running':return now-stamp>=240
    if not auto:return now-stamp>=30
    retry=old.get('retry_at')
    if old.get('phase')=='error' and type(retry) is int and stamp<retry<=stamp+3600:
        return now>=retry
    return now-stamp>=86400


def start(auto=False):
    if auto and option('portalproxy','main.sync_daily')!='1':return
    if not node_route.manual_pid() or option('portalproxy','main.starpass_enabled')!='1':
        return {'ok':False,'error':'请先开启星渡专用核心'}
    ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
    with open(ROOT/'maintenance.lock','a') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'ok':False,'error':'正在更新或切换策略，请稍后重试'}
        old=monitor.read_json(STATUS)
        if not due(old,auto,time.time()):
            return {'ok':False,'error':'更新正在进行或间隔不足 30 秒'}
        retries=old.get('retries',0) if auto and old.get('retry_at') else 0
        if type(retries) is not int or not 0<=retries<=len(RETRIES):retries=0
        # Inherit the open file description so the lock covers scheduling and execution.
        try:
            subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'worker',str(f.fileno()),str(retries)],
                             pass_fds=(f.fileno(),),start_new_session=True,stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError:return {'ok':False,'error':'无法启动更新进程'}
    return {'ok':True}


def worker(retries=0,dry=False):
    try:update(dry)
    except TemporaryDownloadError:
        fields={}
        if retries<len(RETRIES):
            fields=dict(retry_at=int(time.time())+RETRIES[retries],retries=retries+1)
        state('error','下载订阅时网络中断，当前配置未变',**fields)
    except PermissionError:state('error','订阅授权失败，请检查或替换链接')
    except ssl.SSLError:state('error','订阅 HTTPS 证书或握手失败')
    except TimeoutError:state('error','订阅请求超时，请检查网络')
    except OSError:state('error','下载或切换失败，请检查 DNS、网络和服务状态')
    except Exception:state('error','节点格式、核心或双站验证未通过，请检查原线路')


if __name__=='__main__':
    os.umask(0o077)
    ROOT.mkdir(exist_ok=True,mode=0o700,parents=True)
    inherited=len(sys.argv)==4 and sys.argv[1]=='worker'
    with (os.fdopen(int(sys.argv[2]),'a') if inherited else open(ROOT/'maintenance.lock','a')) as f:
        if not os.path.samestat(os.fstat(f.fileno()),(ROOT/'maintenance.lock').stat()):sys.exit(1)
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:sys.exit(1)
        worker(int(sys.argv[3]) if inherited else 0,'--test' in sys.argv)
