'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../luci/static/dashboard.js'),'utf8');
function setup(mode){
 const nodes={};let now=1000;
 const root={dataset:{mode},querySelector(selector){const id=selector.match(/data-sp="([^"]+)/)[1];if(id==='subscriptions')return null;return nodes[id]||(nodes[id]={textContent:'',dataset:{}});}};
 const c={Number,Date,URLSearchParams,performance:{now:()=>now},baseclass:{extend:v=>v},document:{hidden:false},window:{addEventListener(){}},setInterval(){},clearInterval(){}};
 vm.createContext(c);vm.runInContext(source.replace('return baseclass.extend({','this.test={render:render,refreshMenu:refreshIntegratedMenu,setRoot:function(r){root=r;}};baseclass.extend({'),c);
 c.test.setRoot(root);return {nodes,root,render:c.test.render,tick:n=>now+=n,context:c,refreshMenu:c.test.refreshMenu};
}
function entry(up=0,down=0,session=1){return {fresh:true,route:'socks',traffic:{session,bytes:{external:{upload:up,download:down},local:{upload:100,download:200}}}};}
let n=0;function test(name,fn){fn();console.log('PASS '+name);n++;}
test('accelerator uses its own counters, never shared counters',()=>{const t=setup('accelerator');t.render({entries:{shared:entry(9999,9999),accelerator:entry(200,400)}});assert.equal(t.nodes['external-upload-total'].textContent,'200 B');assert.equal(t.nodes['external-download-total'].textContent,'400 B');assert.equal(t.nodes['traffic-source'].textContent,'加速器入口');assert.equal(t.nodes['traffic-route'].textContent,'当前出口：鲜牛加速');});
test('polling interval captures a burst, separates directions and LAN',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()}});t.tick(2000);const e=entry(2048,4096);e.traffic.bytes.local.download+=1024;t.render({entries:{accelerator:e}});assert.equal(t.nodes['external-upload'].textContent,'1.00 KiB/s');assert.equal(t.nodes['external-download'].textContent,'2.00 KiB/s');assert.equal(t.nodes['local-download'].textContent,'512 B/s');assert.equal(t.nodes['external-upload'].dataset.flow,'active');assert.equal(t.nodes['local-upload'].textContent,'0 B/s');});
test('idle returns zero without erasing totals',()=>{const t=setup('game');t.render({entries:{shared:entry(500,800)}});t.tick(2000);t.render({entries:{shared:entry(500,800)}});assert.equal(t.nodes['external-upload'].textContent,'0 B/s');assert.equal(t.nodes['external-download-total'].textContent,'800 B');assert.equal(t.nodes['external-upload'].dataset.flow,'idle');});
test('game and starpass use shared entry',()=>{for(const mode of ['game','starpass']){const t=setup(mode);t.render({entries:{shared:entry(10,20),accelerator:entry(999,999)}});assert.equal(t.nodes['external-download-total'].textContent,'20 B');}});
test('service restart and counter rollback never show negative rates',()=>{const t=setup('game');t.render({entries:{shared:entry(500,800)}});t.tick(2000);t.render({entries:{shared:entry(10,20,2)}});assert.equal(t.nodes['external-upload'].textContent,'采样中…');t.tick(2000);t.render({entries:{shared:entry(1,2,2)}});assert.equal(t.nodes['external-upload'].textContent,'采样中…');});
test('stale and missing data clear activity and do not imply zero traffic',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()}});t.tick(2000);t.render({entries:{accelerator:{...entry(100,200),fresh:false}}});assert.equal(t.nodes['external-upload'].textContent,'—');assert.equal(t.nodes['external-upload'].dataset.flow,'idle');t.tick(2000);t.render({entries:{accelerator:entry(200,300)}});assert.equal(t.nodes['external-upload'].textContent,'采样中…');t.render({});assert.equal(t.nodes['external-upload-total'].textContent,'—');});
test('switching entry or missing individual totals resets that sample',()=>{const t=setup('game');t.render({entries:{shared:entry(900,900)}});t.root.dataset.mode='accelerator';t.tick(2000);t.render({entries:{accelerator:entry(1000,1000)}});assert.equal(t.nodes['external-upload'].textContent,'采样中…');const e=entry();delete e.traffic.bytes.external.upload;t.tick(2000);t.render({entries:{accelerator:e}});assert.equal(t.nodes['external-upload'].textContent,'—');});
console.log(n+' dashboard traffic scenarios passed');
function native(sent=100,received=200,sample=100,session='core-1'){return {running:true,fresh:true,healthy:true,session,sample_at:sample,counters:{sent,received},game:'Fixture Game',area:'Hong Kong',device:'192.168.50.10',device_name:'Console'};}
test('a running switch and historical totals alone never claim acceleration',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()},accelerator:native()});assert.equal(t.nodes['live-card'].dataset.state,'waiting');assert.match(t.nodes['live-title'].textContent,/等待设备流量/);assert.equal(t.nodes['live-device'].textContent,'Console');assert.equal(t.nodes['live-game'].textContent,'Fixture Game · Hong Kong');});
test('only received data confirms flow; native speed uses native sample interval',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()},accelerator:native()});t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(1100,5200,105)});assert.equal(t.nodes['live-card'].dataset.state,'active');assert.equal(t.nodes['live-upload'].textContent,'200 B/s');assert.equal(t.nodes['live-download'].textContent,'1000 B/s');t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(1100,5200,105)});assert.equal(t.nodes['live-download'].textContent,'1000 B/s');});
test('idle expires active state; sent-only requests wait for a reply',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()},accelerator:native()});t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(100,400,105)});t.tick(10000);t.render({entries:{accelerator:entry()},accelerator:native(100,400,115)});assert.equal(t.nodes['live-card'].dataset.state,'waiting');assert.equal(t.nodes['live-download'].textContent,'0 B/s');t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(600,400,120)});assert.match(t.nodes['live-title'].textContent,/等待线路响应/);});
test('fresh direct mode explicitly shows accelerator off, never acceleration',()=>{const t=setup('accelerator');const e=entry();e.route='direct';t.render({entries:{accelerator:e},accelerator:{running:false,fresh:true}});assert.equal(t.nodes['live-card'].dataset.state,'off');assert.match(t.nodes['live-title'].textContent,/已关闭/);assert.equal(t.nodes['live-exit'].textContent,'默认网关直连');assert.equal(t.nodes['live-download'].textContent,'—');});
test('stale native evidence and core restart clear previously green state',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()},accelerator:native()});t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(200,400,105)});t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:{...native(),fresh:false}});assert.equal(t.nodes['live-card'].dataset.state,'unknown');t.tick(2000);t.render({entries:{accelerator:entry()},accelerator:native(5000,9000,110,'core-2')});assert.equal(t.nodes['live-card'].dataset.state,'waiting');assert.equal(t.nodes['live-download'].textContent,'采样中…');});
test('service health failure and mode transition do not claim successful flow',()=>{const t=setup('accelerator');t.render({entries:{accelerator:entry()},accelerator:{...native(),healthy:false}});assert.match(t.nodes['live-title'].textContent,/待确认/);const e=entry();e.route='direct';t.render({entries:{accelerator:e},accelerator:native()});assert.match(t.nodes['live-title'].textContent,/切换/);});
test('service summary refreshes immediately when switches change',()=>{const t=setup('accelerator');const e=entry();e.route='direct';t.render({entries:{accelerator:entry(),shared:e},accelerator:native()});assert.match(t.nodes['feature-status'].textContent,/鲜牛：运行中/);t.tick(2000);t.render({entries:{accelerator:e,shared:e},accelerator:{running:false,fresh:true}});assert.match(t.nodes['feature-status'].textContent,/鲜牛：未运行/);});
console.log(n+' total dashboard scenarios passed');

test('old LuCI menu is refreshed once without clearing login credentials',()=>{const t=setup('accelerator');const data={menu:{children:{admin:{children:{services:{children:{xianniu_router:{satisfied:true}}}}}}},auth:'keep-session'};let reloads=0,flushes=0;t.context.session={getLocalData:k=>data[k],setLocalData:(k,v)=>{data[k]=v;return true;}};t.context.ui={menu:{flushCache(){flushes++;delete data.menu;}}};t.context.window.location={reload(){reloads++;}};assert.equal(t.refreshMenu(),true);assert.equal(t.refreshMenu(),false);assert.equal(reloads,1);assert.equal(flushes,1);assert.equal(data.auth,'keep-session');});
test('already integrated menu and unavailable session storage never reload-loop',()=>{const t=setup('accelerator');const cached={children:{admin:{children:{services:{children:{xianniu_router:{satisfied:false}}}}}}};t.context.session={getLocalData:k=>k==='menu'?cached:null,setLocalData:()=>false};t.context.ui={menu:{flushCache(){}}};t.context.window.location={reload(){throw Error('unexpected reload');}};assert.equal(t.refreshMenu(),false);cached.children.admin.children.services.children.xianniu_router.satisfied=true;assert.equal(t.refreshMenu(),false);});
console.log(n+' total dashboard scenarios passed');

function snapshot(state,google,youtube,route='starpass',age=1) {
 return {now:200,vpn_health:{state,results:{google,youtube},checked_at:200-age},entries:{shared:{...entry(),route}}};
}
test('direct mode still shows entry permissions and expires stale results',()=>{
 const t=setup('starpass'),data=snapshot('off',undefined,undefined,'direct');
 data.entries.shared.access={paths:{lan:'allowed',wifi:'excluded'},recent:2};
 t.render(data);
 assert.match(t.nodes['access-lan'].textContent,/默认网关直连/);
 assert.match(t.nodes['access-wifi'].textContent,/未放行/);
 assert.match(t.nodes['access-count'].textContent,/2 个来源/);
 data.entries.shared.fresh=false;t.render(data);
 assert.doesNotMatch(t.nodes['access-lan'].textContent,/直连/);
 assert.doesNotMatch(t.nodes['access-count'].textContent,/2 个来源/);
});
test('subscription retry waits for a running dedicated core',()=>{
 const t=setup('starpass'), data=snapshot('online','ok','ok');
 data.sync={daily:true,active:false,phase:'error',retry_at:900};
 t.render(data);assert.equal(t.nodes['sync-nodes'].disabled,true);
 assert.match(t.nodes['sync-status'].textContent,/专用核心/);
 data.sync.active=true;t.render(data);
 assert.match(t.nodes['sync-status'].textContent,/计划重试/);
});
test('separate partial service failure from both probes down',()=>{
 const t=setup('starpass');
 t.render(snapshot('down','ok','timeout'));
 assert.equal(t.nodes['vpn-health'].dataset.state,'partial');
 assert.equal(t.nodes['probe-youtube'].textContent,'YouTube 超时');
 assert.equal(t.nodes['probe-google'].dataset.tone,'ok');
 t.render(snapshot('down','connect','tls'));
 assert.equal(t.nodes['vpn-health'].dataset.state,'down');
});
test('expired, incomplete or misrouted results cannot remain green',()=>{
 const t=setup('starpass');
 t.render(snapshot('online','ok','ok'));
 assert.equal(t.nodes['vpn-health'].dataset.state,'online');
 for (const x of [snapshot('online','ok','ok','starpass',96),snapshot('online','ok',undefined),snapshot('online','ok','ok','direct')]){
  t.render(x);assert.equal(t.nodes['vpn-health'].dataset.state,'unavailable');assert.equal(t.nodes['probe-google'].hidden,true);
 }
});
test('no unrelated health warning in game mode when StarPass is off',()=>{
 const t=setup('game');t.render(snapshot('off',undefined,undefined,'game'));assert.equal(t.nodes['vpn-health'].hidden,true);
 t.render(snapshot('online','ok','ok'));assert.equal(t.nodes['vpn-health'].hidden,false);assert.equal(t.nodes['switch-warning'].hidden,false);
});
test('route change and long polling gap reset rates and trend lines',()=>{
 const t=setup('starpass'), data=snapshot('online','ok','ok');
 t.render(data);const line=t.nodes['external-download-chart'];line.setAttribute=(k,v)=>line[k]=v;
 t.tick(2000);t.render(data);t.tick(2000);t.render(data);assert.equal(line.points.split(' ').length,2);
 data.entries.shared.route='direct';t.tick(2000);t.render(data);assert.equal(line.points,'');
 t.tick(10000);t.render(data);assert.equal(t.nodes['external-download'].textContent,'采样中…');
});
test('node controls follow the shared route and never show stale private information',()=>{
 const t=setup('starpass'),data=snapshot('online','ok','ok');
 t.context.document.createElement=()=>({});
 const list={replaceChildren(){},append(){}};
 t.nodes['node-history']=list;
 data.node_route={node:{label:'香港 · #01',protocol:'Hysteria2',delay:83},fixed:true,events:[]};
 t.render(data);
 assert.match(t.nodes['node-current'].textContent,/Hysteria2 · 83 ms/);
 assert.equal(t.nodes['auto-node'].hidden,false);
 data.node_route.campus=true;data.node_route.managed=true;
 data.node_route.counts={ok:6,unstable:2,failed:1,unknown:2};
 data.node_route.privacy={website:10,identification:'unknown',dns_encrypted:false,direct_rules:5,paths:{lan:'allowed',wifi:'excluded'}};
 data.node_route.top=[{label:'Japan',protocol:'Trojan',delay:90,points:[10,26.6,10],score:46.6}];
 t.render(data);
 assert.match(t.nodes['node-counts'].textContent,/本组 11 条.*波动 2.*待测 2/);
 assert.match(t.nodes['campus-list'].textContent,/46.6\/75/);
 assert.match(t.nodes['privacy-score'].textContent,/10\/30/);

 assert.match(t.nodes['privacy-dns'].textContent,/5 条/);
 data.node_route.privacy={};
 t.render(data);assert.match(t.nodes['campus-list'].textContent,/隐私未知/);

 assert.equal(t.nodes['campus-on'].hidden,true);assert.equal(t.nodes['campus-off'].hidden,false);
 assert.equal(t.nodes['auto-node'].hidden,true);
 data.node_route.busy=true;t.render(data);assert.equal(t.nodes['switch-node'].disabled,true);
 data.entries.shared.route='direct';t.render(data);assert.equal(t.nodes['node-panel'].hidden,true);
});
function flowFixture(){
 const t=setup('accelerator'),a=entry(),data={entries:{accelerator:a},accelerator:native()};
 t.root.dataset.host='192.0.2.2';a.port=10082;
 const row={route:'socks',address:data.accelerator.device,upload:4000,download:2000};
 a.traffic.devices=[row,{...row,address:'192.0.2.19'},{...row,route:'router'},{...row,route:'local'}];
 function step(){t.tick(2000);t.render(data);}
 t.render(data);t.context.startFlow();step();
 return {t,a,data,row,step,finish(){for(let i=0;i<15;i++)step();}};
}
test('flow test ignores previous totals, other devices, LAN and router traffic',()=>{
 const {t,a,finish}=flowFixture();
 for(const row of a.traffic.devices.slice(1))row.download+=10000;
 finish();assert.match(t.nodes['flow-result'].textContent,/未看到此设备/);
 assert.match(t.nodes['flow-counts'].textContent,/鲜牛入口 ↑ 0 B ↓ 0 B/);
 assert.equal(t.nodes.endpoint.textContent,'192.0.2.2:10082');
});
test('selected device deltas and channel replies remain separate',()=>{
 const {t,row,data,finish}=flowFixture();
 row.upload+=1024;row.download+=2048;data.accelerator.counters.received+=512;
 finish();assert.match(t.nodes['flow-result'].textContent,/加速入口，同时鲜牛通道有回包/);
 assert.match(t.nodes['flow-counts'].textContent,/1.00 KiB ↓ 2.00 KiB[\s\S]+鲜牛回包 512 B/);
 const result=t.nodes['flow-counts'].textContent;
 row.download+=256;t.render(data);assert.equal(t.nodes['flow-counts'].textContent,result);
});
test('handshake alone and unrelated replies do not imply acceleration',()=>{
 let f=flowFixture();f.row.download+=100;f.finish();assert.match(f.t.nodes['flow-result'].textContent,/未检测到鲜牛回包/);
 f=flowFixture();f.data.accelerator.counters.received+=10;f.finish();assert.match(f.t.nodes['flow-result'].textContent,/尚未看到此设备/);
});
test('interruption, truncation, device change and counter rollback invalidate the test',()=>{
 for(const mutate of [f=>f.t.tick(9000),f=>f.a.fresh=false,f=>f.row.download--,f=>f.a.traffic.session++,
    f=>f.data.accelerator.device='192.0.2.9',f=>f.data.accelerator.session='new',f=>f.a.route='direct',
    f=>f.a.traffic.devices=Array(32).fill(f.row),f=>f.data.accelerator.healthy=false]){
  const f=flowFixture();mutate(f);f.step();
  assert.equal(f.t.nodes['flow-progress'].hidden,true);assert.match(f.t.nodes['flow-result'].textContent,/重新验流/);
  assert.equal(f.t.nodes['flow-counts'].textContent,'');
 }
});
test('starpass checks the chosen source, game checks the configured IP, direct stays direct',()=>{
 for(const mode of ['starpass','game']){
  const t=setup(mode),s=snapshot('off',null,null,'direct'),e=s.entries.shared;
  t.root.dataset.client='192.0.2.17';t.nodes['flow-choice']={value:'192.0.2.18'};
  e.traffic.devices=[];t.render(s);t.context.startFlow();t.render(s);
  e.traffic.devices=[{address:'192.0.2.17',route:'direct',upload:50,download:10},{address:'192.0.2.18',route:'direct',upload:60,download:20}];
  for(let i=0;i<15;i++){t.tick(2000);t.render(s);}
  assert.match(t.nodes['flow-result'].textContent,/默认网关直连/);
  assert.ok(t.nodes['flow-counts'].textContent.includes(mode==='game'?'直连 ↑ 50 B':'直连 ↑ 60 B'));
 }
});
test('copy control is disabled for stale listeners and manual cancel discards results',()=>{
 const f=flowFixture();f.t.context.startFlow();assert.match(f.t.nodes['flow-result'].textContent,/已取消/);
 f.a.fresh=false;f.step();assert.equal(f.t.nodes['copy-endpoint'].disabled,true);
 assert.doesNotMatch(f.t.nodes.endpoint.textContent,/10082/);
});

test('per-device rates keep routes separate and reset after rollback',()=>{
 const t=setup('starpass'), row={address:'192.0.2.10',route:'starpass',upload:100,download:200};
 const traffic={devices:[row,{...row,route:'direct'}]};
 const r=t.context.deviceRates(traffic,{devices:[{...row,upload:80,download:100},{...row,route:'direct',download:300}]},2);
 assert.equal(r.size,1);assert.equal(r.get(row.address+'|starpass'),'↑ 10 B/s　↓ 50 B/s');
 assert.equal(t.context.deviceRates(traffic,null,2).size,0);
});
test('home cards separate the three clients and ignore router probes and old activity',()=>{
 const t=setup('starpass'),d=snapshot('online','ok','ok');
 t.root.dataset.client='192.0.2.5';t.root.dataset.peer='192.0.2.6';
 d.accelerator=native();d.entries.accelerator=entry();
 d.entries.accelerator.traffic.devices=[{address:d.accelerator.device,route:'socks',at:199}];
 d.entries.shared.traffic.devices=[{address:t.root.dataset.client,route:'game',at:100},
 {address:t.root.dataset.client,route:'router',at:199},{address:t.root.dataset.peer,route:'starpass',at:190}];
 t.render(d);assert.match(t.nodes['recent-console'].textContent,/鲜牛/);
 assert.match(t.nodes['recent-browser'].textContent,/星渡/);assert.match(t.nodes['recent-game'].textContent,/未见流量/);
 d.entries.accelerator.fresh=false;t.render(d);assert.match(t.nodes['recent-console'].textContent,/等待读取/);
});
test('dashboard only reports online with two fresh successes and the matching proxy route',()=>{
 const t=setup('starpass');
 t.render(snapshot('online','ok','ok'));assert.equal(t.nodes['quick-health'].dataset.tone,'ok');
 for(const d of [snapshot('online','ok','ok','starpass',61),snapshot('down','ok','tls'),snapshot('online','ok','ok','direct')]){
  d.requested=true;t.render(d);assert.notEqual(t.nodes['quick-health'].dataset.tone,'ok');
 }
});
test('Wi-Fi access checks both listeners and allows removal even if the subnet disappeared',()=>{
 const t=setup('game'),d=snapshot('off',undefined,undefined,'direct');
 d.entries.shared.wifi={pinned:true};d.entries.shared.access={paths:{wifi:'allowed'}};
 d.entries.accelerator={...entry(),access:{paths:{wifi:'excluded'}}};
 t.render(d);assert.doesNotMatch(t.nodes['wifi-summary'].textContent,/已放行/);
 assert.equal(t.nodes['wifi-toggle'].disabled,false);
 d.entries.accelerator.access.paths.wifi='allowed';t.render(d);assert.match(t.nodes['wifi-summary'].textContent,/已放行/);
});

(async()=>{
 const t=setup('starpass'),c=t.context;
 c.AbortController=AbortController;c.clearTimeout=()=>{};
 c.setTimeout=(fn,ms)=>{assert.equal(ms,8000);queueMicrotask(fn);return 3;};
 c.fetch=(url,options)=>new Promise((_,fail)=>options.signal.addEventListener('abort',()=>fail(options.signal.reason)));
 t.render(snapshot('online','ok','ok'));await c.refresh();
 assert.equal(t.nodes['api-error'].hidden,false);assert.match(t.nodes['api-error'].textContent,/超时/);
 assert.equal(t.nodes['external-download-total'].textContent,'—');assert.equal(t.nodes['vpn-health'].dataset.state,'unavailable');
 c.fetch=async()=>({ok:true,headers:{get:()=>'application/json'},json:async()=>snapshot('online','ok','ok')});
 await c.refresh();assert.equal(t.nodes['api-error'].hidden,true);assert.equal(t.nodes['vpn-health'].dataset.state,'online');
 console.log('PASS hung status request times out and a new read recovers');n++;
 c.fetch=async()=>({status:403});await c.refresh();
 assert.equal(t.nodes.retry.hidden,false);assert.equal(t.nodes.retry.textContent,'刷新登录');
 assert.equal(t.nodes['sync-nodes'].disabled,true);assert.equal(t.nodes['copy-endpoint'].disabled,true);
 c.fetch=async()=>({ok:true,headers:{get:()=>'application/json'},json:async()=>snapshot('online','ok','ok')});
 await c.refresh();assert.equal(t.nodes.retry.hidden,true);
 n++;console.log('PASS login expiry clears stale actions and offers page reload');
 let posts=0;
 c.setTimeout=(fn,ms)=>{assert.equal(ms,30000);queueMicrotask(fn);return 4;};
 c.fetch=(url,options)=>new Promise((_,fail)=>{assert.equal(options.method,'POST');posts++;options.signal.addEventListener('abort',()=>fail(options.signal.reason));});
 await assert.rejects(c.call('switch-node'),/结果未知/);assert.equal(posts,1);
 c.operationError('sync-status',new Error('操作失败'));t.render(snapshot('online','ok','ok'));
 assert.equal(t.nodes['sync-status'].textContent,'操作失败');
 console.log('PASS action timeout never replays a POST and a refresh preserves feedback');n++;
 c.fetch=async()=>({ok:true,headers:{get:()=>'application/json'},json:async()=>snapshot('online','ok','ok')});
 c.setTimeout=()=>4;
 const events={};let intervals=0;
 c.document.addEventListener=c.window.addEventListener=(name,fn)=>events[name]=fn;
 c.setInterval=()=>++intervals;c.session={getLocalData:()=>null};c.ui={};
 const mod=vm.runInContext(source.replace('return baseclass.extend({','baseclass.extend({'),c);
 mod.mount({dataset:{mode:'game'},querySelector:()=>null},'','');
 assert.equal(intervals,1);events.pagehide();events.pageshow({persisted:true});events.visibilitychange();
 assert.equal(intervals,2);console.log('PASS back-forward cache resumes exactly one polling timer');n++;
 console.log(n+' total dashboard scenarios passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
test('failed paths, subscription warnings and recovery clear on fresh evidence',()=>{
 const t=setup('starpass'),d=snapshot('down','ok','timeout');
 d.node_route={counts:{failed:2},cooling:2};d.quality={since:159,events:[{event:'down',at:159}]};
 t.render(d);
 assert.match(t.nodes.alert.textContent,/YouTube/);
 assert.match(t.nodes.alert.textContent,/全部候选/);
 assert.match(t.nodes['quality-summary'].textContent,/41 秒/);
 t.render(snapshot('online','ok','ok'));
 assert.equal(t.nodes.alert.hidden,true);
 const off=snapshot('off',undefined,undefined,'direct');
 off.subscriptions=[{title:'Demo',starpass:true,info:{expire:120,total:200,upload:50,download:151}}];
 t.render(off);
 assert.match(t.nodes.alert.textContent,/已过期/);assert.match(t.nodes.alert.textContent,/流量已用完/);
});
test('device errors and upload-only traffic cannot confirm a reply',()=>{
 const f=flowFixture();f.row.upload+=100;f.row.errors=1;f.data.accelerator.counters.received+=100;
 f.finish();assert.match(f.t.nodes['flow-result'].textContent,/入口转发失败/);
 const u=flowFixture();u.row.upload+=100;u.data.accelerator.counters.received+=100;u.finish();
 assert.match(u.t.nodes['flow-result'].textContent,/尚未看到上游/);
 const t=setup('starpass'),d=snapshot('online','ok','ok');
 t.root.dataset.client='192.0.2.5';
 const row={address:t.root.dataset.client,route:'starpass',at:199};
 d.entries.shared.traffic.devices=[row];
 t.render(d);assert.equal(t.nodes['recent-game'].dataset.tone,'neutral');
 row.last_error=199;t.render(d);assert.equal(t.nodes['recent-game'].dataset.tone,'bad');
 row.last_reply=200;row.at=200;t.render(d);assert.equal(t.nodes['recent-game'].dataset.tone,'ok');
});
