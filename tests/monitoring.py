"""Real proxy byte accounting and bounded, configuration-preserving updates."""
import asyncio,hashlib,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'gateway'),str(ROOT/'integrations/xianniu-router/src')]
import recovery,sync_nodes,entry,monitor,updater,metrics,vpn_health,node_route
from starpass_http.policy import Route

class Traffic(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_lan_and_public_counts_are_separate(self):
        payload=b'x'*8192
        async def echo(reader,writer):
            await reader.readuntil(b'\r\n\r\n')
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 8192\r\n\r\n'+payload);await writer.drain();writer.close()
        backend=await asyncio.start_server(echo,'127.0.0.1',0)
        address=backend.sockets[0].getsockname()
        class Core:
            async def acquire_for_request(self,*args):return address
            async def release(self):pass
            async def open_connection(self,*args):return await asyncio.open_connection(*address)
        async def resolve(host,port):
            kind='local' if host=='192.168.50.1' else 'external'
            proxy.set_destination(kind)
            return Route(kind,'127.0.0.1' if kind=='local' else None)
        proxy=metrics.MeteredProxy({'listen_host':'127.0.0.1','listen_port':0,'allowed_clients':['127.0.0.1'],'destination_resolver':resolve},Core())
        await proxy.start()
        async def client(host):
            r,w=await asyncio.open_connection(*proxy.bound_addresses[0][:2])
            req=('GET http://'+host+':'+str(address[1])+'/ HTTP/1.1\r\nHost: '+host+':'+str(address[1])+'\r\n\r\n').encode()
            w.write(req);await w.drain();response=await r.read();w.close();await w.wait_closed()
            self.assertTrue(response.endswith(payload),response[:300]);return len(req),len(response)
        try:
            results=await asyncio.gather(client('192.168.50.1'),client('example.com'))
            for kind,counts in zip(('local','external'),results):self.assertEqual(proxy.meter.bytes[kind],dict(zip(('upload','download'),counts)))
            snapshot=proxy.meter.sample();self.assertGreater(snapshot['uptime'],0)
            self.assertNotIn('example.com',json.dumps(snapshot))
        finally:await proxy.close();backend.close();await backend.wait_closed()
    def test_idle_rates_return_to_zero_and_counters_do_not_reset(self):
        with patch('metrics.time.monotonic',side_effect=[0,1,2]):
            m=metrics.Meter();m.add('external','download',100)
            self.assertEqual(m.sample()['speed']['external']['download'],100)
            self.assertEqual(m.sample()['speed']['external']['download'],0)
            self.assertEqual(m.bytes['external']['download'],100)

class Subscription(unittest.TestCase):
    def test_partial_unknown_and_zero_fields(self):
        self.assertEqual(monitor.userinfo('upload=10; download=20; total=0; expire=0'),{'upload':10,'download':20,'total':0,'expire':0})
        self.assertEqual(monitor.userinfo('upload=-1;total=NaN;expire=9007199254740992;garbage=x'),{})
        self.assertEqual(monitor.userinfo(None),{})
    def test_snapshot_never_returns_subscription_url(self):
        row={'id':'fingerprint','title':'Provider','game':True,'starpass':True,'url':'https://secret.example/token','agent':'a'}
        with patch('monitor.sources',return_value=[row]),patch('monitor.read_json',return_value={}),patch('updater.status',return_value={}):
            value=monitor.snapshot()
        self.assertNotIn('secret.example',json.dumps(value));self.assertNotIn('fingerprint',json.dumps(value))
    def test_listener_ports_are_validated_and_only_visible_while_fresh(self):
        import time
        for port,age,expected in [(10081,0,10081),(10082,60,None),(True,0,None),('10081',0,None),(65536,0,None)]:
            def fixture(path,*_):
                return {'updated_at':time.time()-age,'port':port} if 'entry-' in str(path) else {}
            with patch('monitor.sources',return_value=[]),patch('monitor.option',return_value='0'),patch('monitor.accelerator_snapshot',return_value={}),patch('monitor.read_json',side_effect=fixture),patch('updater.status',return_value={}):
                for item in monitor.snapshot()['entries'].values():
                    self.assertEqual(item.get('port'),expected)
    def test_failed_refresh_retains_last_good_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'cache.json';path.write_text(json.dumps({'id':{'info':{'total':100},'updated_at':123}}))
            with patch('monitor.CACHE',path),patch('monitor.sources',return_value=[{'id':'id','url':'https://provider.example/s','agent':'a'}]),patch('monitor.request',side_effect=OSError()):
                monitor.refresh();cached=json.loads(path.read_text())['id']
            self.assertEqual(cached['info']['total'],100);self.assertEqual(cached['state'],'error');self.assertEqual(cached['updated_at'],123)

class Updates(unittest.TestCase):
    def release(self,v='0.4.0'):
        tag='starpass-router-v'+v
        return {'tag_name':tag,'assets':[{'name':p+'_'+n+'_all.ipk','state':'uploaded','size':100,'digest':'sha256:'+'a'*64,'browser_download_url':'https://github.com/'+updater.REPO+'/releases/download/'+tag+'/'+p+'_'+n+'_all.ipk'} for p,n in [('xianniu-router','0.5.1'),('luci-app-starpass',v)]]}
    def test_selects_matching_router_only_not_previews_or_desktop(self):
        a=self.release();b=self.release('9.0.0');b['prerelease']=True
        value=updater.choose([{'tag_name':'desktop-v99.0.0'},a,b], '0.3.9')
        self.assertEqual(value['target'],'0.4.0');self.assertIsNone(updater.choose([a],'0.4.0'))
    def test_missing_or_untrusted_digest_origin_or_pair_is_not_installable(self):
        for key,value in [('digest',''),('browser_download_url','https://evil.example/p.ipk'),('state','new'),('size',999999999)]:
            r=self.release();r['assets'][0][key]=value;self.assertIsNone(updater.choose([r],'0.3.9'))
        r=self.release();r['assets'].pop();self.assertIsNone(updater.choose([r],'0.3.9'))
    def test_official_asset_api_download_falls_back_without_using_a_mirror(self):
        asset={'api_url':'https://api.github.com/repos/'+updater.REPO+'/releases/assets/123','url':'https://github.com/'+updater.REPO+'/releases/download/tag/package.ipk','size':2,'sha256':hashlib.sha256(b'OK').hexdigest()}
        with patch('updater.request',return_value=({},b'OK')) as request:
            self.assertEqual(updater.download_asset(asset),b'OK')
            self.assertEqual(request.call_args.args[0],asset['api_url']);self.assertEqual(request.call_args.kwargs['headers'],{'Accept':'application/octet-stream'})
        with patch('updater.request',side_effect=[TimeoutError(),({},b'OK')]) as request:
            self.assertEqual(updater.download_asset(asset),b'OK')
            self.assertEqual(request.call_args.args[0],asset['url'])
    def test_package_identity_and_unsafe_paths_are_rejected(self):
        sys.path.insert(0,str(ROOT/'scripts'))
        import importlib.util
        spec=importlib.util.spec_from_file_location('builder',ROOT/'scripts/build-router-ipk.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/'root.ipk';builder.build(dest,'0.4.0');data=dest.read_bytes()
        files=updater.validate_package(data,'luci-app-starpass','0.4.0');self.assertIn('usr/libexec/portalproxy/gateway/updater.py',files)
        for package,version in [('other','0.4.0'),('luci-app-starpass','0.1.0')]:
            with self.assertRaises(ValueError):updater.validate_package(data,package,version)
        with self.assertRaises(ValueError):updater.contents(builder.tar_gz({'../escape':(b'x',0o600)}),10)
    def test_corrupt_download_does_not_pause_or_install(self):
        candidate=updater.choose([self.release()],'0.3.9');candidate['available']=True
        with tempfile.TemporaryDirectory() as d,patch('updater.ROOT',Path(d)),patch('updater.read',return_value={'available':True,'checked_at':updater.time.time()}),patch('updater.check',return_value=candidate),patch('updater.installed',return_value='0.3.9'),patch('updater.request',return_value=({},b'CORRUPT')),patch('updater.write'),patch('updater.subprocess.run') as run:
            with self.assertRaises((ValueError,RuntimeError)):updater.install()
            run.assert_not_called()
    def test_idle_accelerator_does_not_require_account_refresh(self):
        with patch('xianniu_router.manager.Manager') as manager:
            manager.return_value.finish.return_value={'stopped':True,'billing':'paid','time_paused':False}
            self.assertTrue(updater.quiesce_accelerator()['stopped'])
            manager.return_value.member.assert_not_called();manager.return_value.member_pause.assert_not_called()
            manager.return_value.finish.assert_called_once()
    def test_install_runs_verified_paired_packages_preserves_configs(self):
        candidate=updater.choose([self.release()],'0.3.9');candidate['available']=True
        for asset in candidate['packages'].values():asset['size']=2;asset['sha256']=hashlib.sha256(b'OK').hexdigest()
        versions={'xianniu-router':'0.5.1','luci-app-starpass':'0.3.9'};events=[]
        def run(args,**kw):
            events.append(args)
            if args[:2]==['opkg','install']:versions['luci-app-starpass']='0.4.0'
            return Mock(returncode=0)
        with patch('recovery.snapshot',return_value='local.ipk'),patch('recovery.expected_mode',return_value=None),tempfile.TemporaryDirectory() as d,patch('updater.ROOT',Path(d)),patch('updater.read',return_value={'available':True,'checked_at':updater.time.time()}),patch('updater.check',return_value=candidate),patch('updater.installed',side_effect=lambda p:versions[p]),patch('updater.request',return_value=({},b'OK')),patch('updater.validate_package'),patch('updater.write') as write,patch('updater.backup',return_value='/private/backup'),patch('updater.shutil.disk_usage',return_value=Mock(free=100000000)),patch('updater.quiesce_accelerator') as pause,patch('updater.subprocess.run',side_effect=run):
            updater.install();pause.assert_called_once();self.assertEqual(write.call_args.kwargs['phase'],'done')
            self.assertEqual(events[0][:3],['opkg','--noaction','install']);self.assertEqual(events[1][:2],['opkg','install'])
            self.assertEqual(len(events[1]),4)

class DefaultRoute(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher=patch.multiple(node_route,STATE=Path(tmp.name)/'state',REQUEST=Path(tmp.name)/'pending')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.name='Other'
        self.fixed=''
        self.ops=[]
        self.available=True
        self.names=['Other','Japan','Hong Kong','DIRECT']
        self.t=node_route.Tracker()
        self.t.pid=17
        self.t.route=node_route.Route(self.api)
        self.t.save()
        self.bad={'google':'ok','youtube':'timeout'}
        self.good={'google':'ok','youtube':'ok'}
        self.verify=Mock(return_value=self.good)
    def api(self,path,method='GET',body=None):
        if path=='/configs':return {'mode':'rule'}
        if path=='/rules':return {'rules':[{'type':'Match','proxy':'Group'}]}
        if path=='/proxies':
            return {'proxies':{name:{'type':'Direct' if name=='DIRECT' else 'Trojan',
                    'history':[{'delay':92}],'server':'private-address'} for name in self.names}}
        if '/delay?' in path:
            return {'delay':85 if self.available and 'Hong' in path else 0}
        self.assertEqual(path,'/proxies/Group')
        if method=='GET':return dict(type='Fallback',now=self.name,fixed=self.fixed,all=self.names)
        self.ops.append(method)
        self.fixed=body['name'] if method=='PUT' else ''
        self.name=self.fixed or 'Other'
    def adjust(self,action=None,valid=True):
        return self.t.adjust(self.bad,action,list(vpn_health.TARGETS.values()),self.verify,lambda:valid)
    def test_two_failures_then_postcheck_and_hold(self):
        self.assertEqual(self.adjust(),self.bad)
        self.assertEqual(self.ops,[])
        self.assertEqual(self.adjust(),self.good)
        self.assertEqual(self.name,'Hong Kong')
        self.assertEqual(self.ops,['PUT'])
        self.assertGreater(self.t.hold_until,0)
        self.assertNotIn('DIRECT',self.t.route.nodes)
        self.assertNotIn('private-address',node_route.STATE.read_text())
        self.assertNotIn('Hong Kong',node_route.STATE.read_text())
        self.assertIn('外网恢复',node_route.STATE.read_text())
    def test_expired_override_restores_last_working_route(self):
        self.adjust()
        self.adjust()
        self.t.hold_until=1
        self.verify.side_effect=[self.bad,self.good]
        result=self.t.adjust(self.good,None,list(vpn_health.TARGETS.values()),self.verify,lambda:True)
        self.assertEqual(result,self.good)
        self.assertEqual(self.ops,['PUT','DELETE','PUT'])
        self.assertEqual(self.fixed,'Hong Kong')
        self.assertGreater(self.t.hold_until,node_route.time.time())

    def test_expired_override_respects_manual_intervention(self):
        self.adjust()
        self.adjust()
        self.t.hold_until=1
        def changed():
            self.fixed=self.name='Japan'
            return self.bad
        self.t.adjust(self.good,None,list(vpn_health.TARGETS.values()),changed,lambda:True)
        self.assertEqual(self.fixed,'Japan')
        self.assertEqual(self.ops,['PUT','DELETE'])

    def test_protocol_is_secondary_to_region_and_failed_nodes_cool_down(self):
        self.t.route.nodes['HK2']={'protocol':'Hysteria2','delay':100}
        self.t.route.nodes['Japan']['protocol']='Hysteria2'
        self.assertEqual(sorted(self.t.route.nodes,key=self.t.rank)[:3],['HK2','Hong Kong','Japan'])
        self.t.record('HK2',False)
        self.assertGreater(self.t.penalty['HK2'],node_route.time.time())
        self.t.record('HK2',True)
        self.assertNotIn('HK2',self.t.penalty)

    def test_campus_distinguishes_untested_and_multiple_targets(self):
        def sample(seq):
            return node_route.measurements({'history':[{'delay':0}],
                    'extra':{'target':{'history':[{'delay':v} for v in seq]}}},'target')
        self.assertEqual(sample([]),('unknown',None))
        self.assertEqual(sample([0,0]),('unstable',None))
        self.assertEqual(sample([0,0,0]),('failed',None))
        self.assertEqual(sample([120,800,0,130,0]),('unstable',130))
        self.assertEqual(sample([120,800,0,130,100]),('ok',125))
        self.assertEqual(node_route.measurements({'history':[{'delay':80,'time':'2020-01-01T00:00:00Z'}]},''),('unknown',None))

    def test_ingress_by_subnet(self):
        def state(*addresses):
            return entry.ingress_state([entry.ipaddress.ip_network('192.168.50.0/24')],
                [dict(address=a,mask=24) for a in addresses])
        self.assertEqual(state('192.168.50.1'),'allowed')
        self.assertEqual(state('192.168.60.1'),'excluded')
        self.assertEqual(state('192.168.50.1','192.168.60.1'),'mixed')
        self.assertEqual(state(),'unknown')
        self.assertEqual(state('invalid'),'unknown')

    def test_live_listener_uses_overlap_and_excludes_unrelated_interfaces(self):
        allowed=[entry.ipaddress.ip_network('192.168.50.0/25')]
        info={'interface':[{'interface':k,'up':k!='wifi','ipv4-address':[{'address':'192.168.50.2','mask':24}]}
                           for k in ('lan','wifi','wan')]}
        with patch('entry.subprocess.run',return_value=Mock(stdout=json.dumps(info))):
            self.assertEqual(entry.ingress_snapshot(allowed),dict(lan='mixed',wifi='down'))
        with patch('entry.subprocess.run',side_effect=OSError):
            self.assertEqual(entry.ingress_snapshot(allowed),dict(lan='unknown',wifi='unknown'))

    def test_recent_clients_do_not_include_router_other_routes_or_stale_samples(self):
        rows=[dict(address=str(i),at=t,route=k) for i,t,k in
              [(1,91,'router'),(2,91,'starpass'),(2,92,'starpass'),(3,88,'direct'),(4,20,'starpass')]]
        data=dict(traffic=dict(devices=rows),route='starpass',ingress=dict(at=90,paths=dict(lan='allowed',wifi='excluded')))
        self.assertEqual(monitor.access_summary(data,100),dict(recent=1,paths=dict(lan='allowed',wifi='excluded')))
        self.assertEqual(monitor.access_summary(data,160),dict(recent=0,paths={}))

    def test_privacy_never_claims_undetectability(self):
        for encrypted,direct,expected in [(False,2,10),(True,1,20),(False,0,20),(True,0,30)]:
            with patch('node_route.LIVE',node_route.STATE),patch('node_route.profile_privacy',return_value=(encrypted,direct)):
                view=node_route.exposure()
                self.assertEqual(view['website'],expected)
                self.assertEqual(view['identification'],'unknown')
                self.assertNotIn('paths',view)
                self.assertEqual(node_route.points('HK',dict(website=expected,pinned=True,delay=100)),
                                 node_route.points('HK',dict(website=expected,pinned=False,delay=100)))

    def test_unreadable_profile_does_not_inflate_score(self):
        with patch('node_route.LIVE',node_route.STATE),patch('node_route.option',return_value=''), \
                patch('node_route.profile_privacy',side_effect=OSError):
            self.assertIsNone(node_route.exposure()['website'])

    def test_campus_weights_and_verified_switch(self):
        self.assertEqual(node_route.points('Japan',dict(website=10,pinned=True,delay=400)),(10,15,10))
        self.assertEqual(node_route.points('HK1',dict(website=10,pinned=False,delay=800)),(10,0,15))
        cfg=patch('node_route.LIVE',node_route.STATE)
        cfg.start();self.addCleanup(cfg.stop)
        pins=patch('node_route.exposure',return_value=dict(website=10))
        pins.start();self.addCleanup(pins.stop)
        self.t.route.campus=True
        self.t.route.refresh()
        self.assertEqual(sorted(self.t.route.nodes,key=self.t.rank)[0],'Hong Kong')
        self.t.adjust(self.good,None,list(vpn_health.TARGETS.values()),self.verify,lambda:True)
        self.assertEqual(self.ops,['PUT'])
        self.assertEqual(self.t.managed,'Hong Kong')
        self.assertTrue(json.loads(node_route.STATE.read_text())['managed'])
        self.assertNotIn('Hong Kong',node_route.STATE.read_text())

    def test_campus_respects_a_manual_selection(self):
        cfg=patch('node_route.LIVE',node_route.STATE)
        cfg.start();self.addCleanup(cfg.stop)
        pins=patch('node_route.exposure',return_value=dict(website=10))
        pins.start();self.addCleanup(pins.stop)
        self.t.route.campus=True
        self.fixed='Other'
        self.t.route.refresh()
        self.t.adjust(self.good,None,list(vpn_health.TARGETS.values()),self.verify,lambda:True)
        self.assertFalse(self.ops)

    def test_no_working_candidates_no_switch(self):
        self.available=False
        self.assertEqual(self.adjust('switch-node'),self.bad)
        self.assertEqual(self.ops,[])
    def test_rollback_on_entry_failure(self):
        self.verify.side_effect=[self.bad,self.good]
        self.assertEqual(self.adjust('switch-node'),self.good)
        self.assertEqual(self.ops,['PUT','DELETE'])
        self.assertFalse(self.fixed)
    def test_reject_stale_instance_before_mutation(self):
        self.adjust('switch-node',False)
        self.assertEqual(self.ops,[])
    def test_manual_then_release(self):
        self.adjust('switch-node')
        self.assertEqual(self.name,'Hong Kong')
        self.adjust('auto-node')
        self.assertEqual(self.ops,['PUT','DELETE'])
        self.assertFalse(self.fixed)
    def test_new_selection_not_overwritten(self):
        self.name='Japan'
        self.adjust('switch-node')
        self.assertEqual(self.ops,[])
    def test_not_a_manual_core(self):
        with patch('node_route.manual_pid',return_value=None),patch('node_route.local_api') as api:
            self.t.poll(123)
            api.assert_not_called()
            self.assertFalse(self.t.route)
    def test_queue_is_single_use_and_bound_to_pid(self):
        with patch('node_route.manual_pid',return_value=17):
            self.assertTrue(node_route.enqueue('probe-now')['ok'])
            self.assertFalse(node_route.enqueue('auto-node')['ok'])
            self.assertIsNone(node_route.pending(18))
            self.assertTrue(node_route.enqueue('switch-node')['ok'])
            self.assertEqual(node_route.pending(17),'switch-node')
            self.assertIsNone(node_route.pending(17))
            with self.assertRaises(ValueError):node_route.enqueue('another-command')

class Schedule(unittest.TestCase):
    def test_due_windows(self):
        for phase,auto,delay in [('ok',True,86400),('error',True,86400),('error',False,30),('running',True,240)]:
            old=dict(phase=phase,at=100)
            self.assertFalse(sync_nodes.due(old,auto,99+delay))
            self.assertTrue(sync_nodes.due(old,auto,100+delay))

    def test_only_temporary_download_failures_schedule_early_retries(self):
        for count,delay in enumerate((900,1800,3600,None)):
            with patch('sync_nodes.update',side_effect=sync_nodes.TemporaryDownloadError),patch('sync_nodes.state') as state,patch('sync_nodes.time.time',return_value=100):
                sync_nodes.worker(count)
                opts=state.call_args.kwargs
                if delay is None:self.assertNotIn('retry_at',opts)
                else:
                    self.assertEqual(opts,dict(retries=count+1,retry_at=100+delay))
                    self.assertTrue(sync_nodes.due(dict(at=100,phase='error',**opts),True,100+delay))
                    self.assertFalse(sync_nodes.due(dict(at=100,phase='error',**opts),True,99+delay))
        for error in [PermissionError,sync_nodes.ssl.SSLError,ValueError]:
            with patch('sync_nodes.update',side_effect=error),patch('sync_nodes.state') as state:
                sync_nodes.worker()
                self.assertNotIn('retry_at',state.call_args.kwargs)

    def test_http_error_classes_and_truncated_body(self):
        for status,body,error in [(403,b'',PermissionError),(503,b'',sync_nodes.TemporaryDownloadError),
                                  (200,b'x',sync_nodes.TemporaryDownloadError),(404,b'',ValueError)]:
            with patch('net.PinnedHTTPS') as conn:
                reply=conn.return_value.getresponse.return_value
                reply.status=status
                reply.getheader.return_value='8'
                reply.getheaders.return_value=[]
                reply.read.return_value=body
                with self.assertRaises(error):
                    sync_nodes.download(dict(url='https://example.org/list',agent='test'))

    def test_automatic_updates_respect_off_and_busy(self):
        with patch('sync_nodes.option',return_value='1'),patch('sync_nodes.node_route.manual_pid',return_value=None),patch('sync_nodes.subprocess.Popen') as popen:
            self.assertFalse(sync_nodes.start(True)['ok'])
            popen.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp,patch('sync_nodes.ROOT',Path(tmp)),patch('sync_nodes.option',return_value='1'),patch('sync_nodes.node_route.manual_pid',return_value=33),patch('sync_nodes.subprocess.Popen') as popen:
            with (Path(tmp)/'maintenance.lock').open('a') as f:
                sync_nodes.fcntl.flock(f,sync_nodes.fcntl.LOCK_EX)
                self.assertFalse(sync_nodes.start()['ok'])
                popen.assert_not_called()

class Maintenance(unittest.TestCase):
    def test_local_ipk_recovery_after_failed_entry(self):
        versions=Mock(side_effect=['0.4.4','0.5.0','0.4.4'])
        with patch('recovery.snapshot',return_value='old.ipk'),patch('recovery.expected_mode',return_value='starpass'),patch('recovery.subprocess.run') as run,patch('recovery.check_ready',side_effect=[RuntimeError(),None]):
            self.assertFalse(recovery.replace(['new.ipk'],{'luci-app-starpass':'0.5.0'},'/private',versions,Mock()))
            self.assertEqual(run.call_args.args[0],['opkg','--force-downgrade','--force-reinstall','install','old.ipk'])

    def test_live_subscription_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            live,game=Path(folder)/'live',Path(folder)/'game'
            live.write_bytes(b'good')
            api=Mock()
            with patch.object(sync_nodes,'LIVE',live),patch('sync_nodes.healthy',return_value=False):
                with self.assertRaises(ValueError):
                    sync_nodes.commit({live:b'bad',game:b'bad'},api,'proxy',lambda:True)
            self.assertEqual(live.read_bytes(),b'good')
            self.assertFalse(game.exists())
            self.assertEqual(api.call_count,2)

    def test_replacement_pid_does_not_receive_subscription(self):
        with tempfile.TemporaryDirectory() as folder:
            live=Path(folder)/'live'
            api=Mock()
            with self.assertRaises(ValueError):
                sync_nodes.commit({live:b'new'},api,'proxy',lambda:False)
            self.assertFalse(live.exists())
            api.assert_not_called()

    def test_mac_reassignment(self):
        with patch.object(Path,'read_text',return_value='Header\n192.168.50.3 0x1 0x2 02:00:00:00:00:03 * br-lan'):
            self.assertTrue(entry.device_matches('192.168.50.3','02-00-00-00-00-03'))
            self.assertFalse(entry.device_matches('192.168.50.3','02-00-00-00-00-04'))

    def test_device_totals_split_routes(self):
        m=metrics.Meter()
        m.device('192.168.50.30','direct','download',100)
        m.device('192.168.50.30','socks','download',200)
        m.previous-=1
        m.sample()
        self.assertEqual(sorted(r['download'] for r in m.sample()['devices']),[100,200])

class VpnHealth(unittest.TestCase):
    def test_closed_proxy_does_not_run_internet_checks(self):
        with patch('vpn_health.configured',return_value=False), \
             patch('vpn_health.verify') as verify, patch('vpn_health.recover') as recover, \
             patch('vpn_health.publish') as publish, patch('vpn_health.time.sleep',side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                vpn_health.run()
            self.assertEqual(publish.call_args.args,('off',))
            verify.assert_not_called()
            recover.assert_not_called()

    def test_startup_failure_retries_and_only_reports_online_after_both_targets_pass(self):
        failed={'google':'ok','youtube':'tls'}
        healthy={'google':'ok','youtube':'ok'}
        with patch('node_route.manual_pid',return_value=None),patch('vpn_health.configured',return_value=True),patch('vpn_health.core_pid',return_value=42), \
             patch('vpn_health.proxy_address',return_value='http://192.168.50.1:12345'), \
             patch('vpn_health.verify',side_effect=[failed,healthy]),patch('vpn_health.recover') as recover, \
             patch('vpn_health.publish') as publish,patch('vpn_health.time.monotonic',side_effect=[0,1,2,20,21]), \
             patch('vpn_health.time.sleep',side_effect=[None,StopIteration]):
            with self.assertRaises(StopIteration):
                vpn_health.run()
            self.assertEqual([c.args for c in publish.call_args_list],[('checking',),('down',failed),('online',healthy)])
            recover.assert_called_once()

    def test_incomplete_startup_results_are_not_online(self):
        with patch('node_route.manual_pid',return_value=None),patch('vpn_health.configured',return_value=True), \
             patch('vpn_health.core_pid',return_value=42),patch('vpn_health.proxy_address',return_value='http://192.168.50.2:10081'), \
             patch('vpn_health.verify',return_value={'google':'ok'}),patch('vpn_health.recover'), \
             patch('vpn_health.publish') as publish,patch('vpn_health.time.sleep',side_effect=StopIteration):
            with self.assertRaises(StopIteration):vpn_health.run()
            self.assertEqual(publish.call_args.args[0],'down')

    def test_proxy_connect_success_without_target_response_is_failure(self):
        with patch('vpn_health.subprocess.run',return_value=Mock(stdout='000',returncode=35)) as run:
            self.assertEqual(vpn_health.probe('http://192.168.50.1:12345',vpn_health.TARGETS['google']),'tls')
            self.assertIn('--proxy',run.call_args.args[0])
            self.assertNotIn('--insecure',run.call_args.args[0])

if __name__=='__main__':unittest.main()
