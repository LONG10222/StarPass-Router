'use strict';
'require baseclass';
'require ui';
'require session';
var root,api,token,timer,busy=false,lastUpdate='',active=false,previousTraffic=null,previousNative=null,lastNativeReply=null;
function refreshIntegratedMenu() {
 var cached=session.getLocalData('menu');
 var services=cached&&cached.children&&cached.children.admin&&cached.children.admin.children&&cached.children.admin.children.services;
 var old=services&&services.children&&services.children.xianniu_router;
 // LuCI caches menus separately from login cookies. Refresh that cache once.
 if(old&&old.satisfied&&!session.getLocalData('starpass-unified-menu-refreshed')) {
  ui.menu.flushCache();
  if(session.setLocalData('starpass-unified-menu-refreshed',true)) {window.location.reload();return true;}
 }
 return false;
}
var feedback={};
function operationError(id,error){
 // The two-second status refresh must not erase a failed action before it can be read.
 if(loginExpired)showReadError(error);
 feedback[id]=Date.now()+12000;
 var field=fieldNode(id);
 if(field)field.textContent=error.message||'提交失败，请先核对当前状态。';
}
function text(id,value) { if(feedback[id]>Date.now())return; var node=root.querySelector('[data-sp="'+id+'"]');if(node)node.textContent=value; }
function bytes(n) {
 if(!Number.isFinite(n)||n<0)return '未提供';
 var units=['B','KiB','MiB','GiB','TiB'],i=0;while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(i?2:0)+' '+units[i];
}
function date(n) {return n===0?'长期有效':Number.isFinite(n)&&n>0?new Date(n*1000).toLocaleString():'未提供';}
async function call(operation,fields) {
 var options={credentials:'same-origin',cache:'no-store',redirect:'manual'};
 if(operation){options.method='POST';options.headers={'Content-Type':'application/x-www-form-urlencoded'};options.body=new URLSearchParams(Object.assign({token:token,operation:operation},fields)).toString();}
 // Bound status reads, including the body. Never automatically repeat a POST.
 var controller=new AbortController();
 var deadline=setTimeout(function(){controller.abort();},operation?30000:8000);
 options.signal=controller.signal;
 try {
  var response=await fetch(api,options);
  if(response.status===403||response.status===401||response.redirected||response.type==='opaqueredirect'){
   loginExpired=true;
   throw Error('登录可能已过期，请刷新页面重新登录。');
  }
  if(!response.ok)throw Error('管理接口返回 '+response.status+(operation?'，请确认状态后再试。':'，正在重试。'));
  if(!(response.headers.get('Content-Type')||'').includes('application/json')){
   loginExpired=true;
   throw Error('管理接口未返回状态，请刷新登录。');
  }
  var result=await response.json();
  if(!result||result.ok===false)throw Error(result&&result.error||'暂时无法读取状态。');
  if(!operation&&(!result.entries||!Number.isFinite(result.now)))throw Error('状态数据不完整，正在重试。');
  return result;
 } catch(error) {
  if(error.name==='AbortError')throw Error(operation?'提交超时，结果未知。请先查看当前状态，避免重复操作。':'读取状态超时，正在重试。');
  throw error;
 } finally { clearTimeout(deadline); }
}
var lastRows='';
function renderSubscriptions(rows) {
 var panel=root.querySelector('[data-sp="subscriptions"]');if(!panel)return;
 var mode=root.dataset.mode;
 var key=mode+JSON.stringify(rows);
 if(key===lastRows)return;
 var selected=rows.filter(function(r){return mode==='game'?r.game:r.starpass;});
 if(!selected.length&&mode==='starpass')selected=rows.filter(function(r){return r.title!=='独立订阅';});
 panel.replaceChildren();
 if(!selected.length){panel.textContent='没有可读取的订阅。请在高级设置或 OpenClash 中配置。';lastRows=key;return;}
 selected.forEach(function(row){
  var box=document.createElement('div');box.className='sp-subscription';
  var title=document.createElement('strong');title.textContent=row.title;box.append(title);
  var info=row.info||{},used=Number.isFinite(info.upload)&&Number.isFinite(info.download)?info.upload+info.download:NaN;
  if(info.total>0&&Number.isFinite(used)){
   var bar=document.createElement('progress');bar.className='sp-quota';bar.max=info.total;bar.value=Math.min(info.total,used);
   bar.setAttribute('aria-label','订阅已用流量');box.append(bar);
  }
  var values=[['已用 / 总量',bytes(used)+' / '+(info.total===0?'不限量':bytes(info.total))],
   ['剩余',info.total===0?'不限量':Number.isFinite(used)&&Number.isFinite(info.total)?bytes(Math.max(0,info.total-used)):'未提供'],
   ['到期时间',date(info.expire)+(info.expire>0?'（剩余 '+Math.max(0,Math.ceil((info.expire-Date.now()/1000)/86400))+' 天）':'')],['订阅上传 / 下载',bytes(info.upload)+' / '+bytes(info.download)]];
  var list=document.createElement('div');list.className='sp-sub-grid';
  values.forEach(function(pair){var cell=document.createElement('p');var label=document.createElement('span');label.textContent=pair[0]+'：';cell.append(label,document.createTextNode(pair[1]));list.append(cell);});box.append(list);
  var status=document.createElement('small');status.textContent=(row.state==='error'?'刷新失败，保留上次数据。':row.state==='unavailable'?'服务商未返回用量或日期。':!row.state?'点击刷新读取服务商信息。':'')+(row.updated_at?' 更新于 '+date(row.updated_at):'');box.append(status);panel.append(box);
 });
 lastRows=key;
}
// A short observation window over the dashboard's existing GET snapshots.
// Device downloads count forwarded upstream bytes. Channel bytes remain separate.
var observation=null,latestFlow=null,choiceKey='';
function flowSample(data,entry,now,address){
 var traffic=entry.traffic||{},native=data.accelerator||{},mode=root.dataset.mode;
 if(!entry.fresh||!address||traffic.session==null||!Array.isArray(traffic.devices))return null;
 var channel=mode==='accelerator'&&entry.route==='socks';
 var target=entry.route;
 if(['direct','game','starpass','socks'].indexOf(entry.route)<0)return null;
 var counters=native.counters||{};
 var rows=traffic.devices,values={up:0,down:0,directUp:0,directDown:0,received:0,errors:0};
 // A truncated list could bring back an old total as an apparent burst.
 if(rows.length>=32)return null;
 if(channel){
  if(!native.running||!native.healthy||!native.fresh||!native.session||native.device!==address)return null;
  values.received=counters.received;
 }
 for(var row of rows){
  if(row.address!==address)continue;
  if(row.route===target||row.route==='direct'||row.route==='unknown')values.errors+=row.errors||0;
  if(row.route!=='direct'&&row.route===target){values.up=row.upload;values.down=row.download;}
  if(row.route==='direct'){values.directUp=row.upload;values.directDown=row.download;}
 }
 if(!Object.values(values).every(function(n){return Number.isSafeInteger(n)&&n>=0;}))return null;
 return {at:now,key:JSON.stringify([mode,address,entry.route,traffic.session,channel?native.session:null]),
  channel:channel,route:entry.route,values:values};
}
function flowDelta(start,end){
 if(!start||!end||start.key!==end.key||end.at<start.at)return null;
 var diff={};
 for(var key in start.values){
  diff[key]=end.values[key]-start.values[key];
  if(diff[key]<0)return null;
 }
 return diff;
}
function flowVerdict(diff,channel,route){
 if(!diff.down&&!diff.directDown){
  if(diff.errors)return '入口转发失败 '+diff.errors+' 次，未收到上游数据。请运行一键诊断';
  if(diff.up||diff.directUp)return '收到设备请求，尚未看到上游返回数据';
 }
 if(route==='direct'&&diff.directDown>0)return '已看到设备通过默认网关直连';
 var direct=diff.directUp+diff.directDown>0;
 if(diff.up+diff.down===0){
  if(direct)return '仅直连收到上游数据，请核对设备和代理端口';
  if(channel&&diff.received)return '通道有回包，尚未看到此设备的加速入口流量';
  return '未看到此设备的外网流量，请检查 HTTP 代理设置';
 }
 if(!diff.down&&diff.directDown)return '仅直连收到上游数据，代理请求仍未收到回应';
 if(channel&&!diff.received)return '已进入加速端口，未检测到鲜牛回包';
 if(direct)return diff.directDown?'代理和直连均收到上游数据，请查看分项统计':'代理收到上游数据，直连仍在等待回包';
 if(channel)return '已看到设备通过加速入口，同时鲜牛通道有回包';
 return '当前代理入口已收到此设备的上游回包';
}
function resetFlow(reason){
 observation=null;
 var choice=fieldNode('flow-choice');if(choice)choice.disabled=false;
 text('flow-result',reason||'');
 var bar=fieldNode('flow-progress');if(bar)bar.hidden=true;
 text('flow-start','30 秒验流');
 text('flow-counts','');
}
function startFlow(){
 if(observation&&!observation.done){resetFlow('已取消，本次记录已清除。');return;}
 if(!latestFlow)return;
 resetFlow('正在读取起始值…');
 var choice=fieldNode('flow-choice');if(choice)choice.disabled=true;
 observation={key:latestFlow.key};
 text('flow-start','取消验流');
}
function updateFlow(sample){
 latestFlow=sample;
 var button=fieldNode('flow-start'),bar=fieldNode('flow-progress');
 if(button)button.disabled=!sample;
 var run=observation;
 if(!run)return;
 if(!sample||sample.key!==run.key){resetFlow('设备、出口或状态已变化，请重新验流。');return;}
 if(run.done)return;
 if(!run.start)run.start=run.last=sample;
 var elapsed=(sample.at-run.start.at)/1000;
 var delta=flowDelta(run.start,sample);
 if(!delta||sample.at-run.last.at>8000||!flowDelta(run.last,sample)){
  resetFlow('采样中断或计数重置，请重新验流。');return;
 }
 run.last=sample;
 if(bar){bar.hidden=false;bar.value=Math.min(elapsed,30);}
 var lines=[],labels={starpass:'星渡',socks:'鲜牛入口',game:'游戏共享'};
 if(sample.route!=='direct')lines.push(labels[sample.route]+' ↑ '+bytes(delta.up)+' ↓ '+bytes(delta.down));
 lines.push('直连 ↑ '+bytes(delta.directUp)+' ↓ '+bytes(delta.directDown));
 if(sample.channel)lines.push('鲜牛回包 '+bytes(delta.received));
 if(delta.errors)lines.push('入口转发失败 '+delta.errors+' 次');
 text('flow-counts',lines.join('\n'));
 if(elapsed<30){
  text('flow-result','剩余 '+Math.ceil(30-elapsed)+' 秒，请在设备上浏览商店或打开网页。');
  return;
 }
 run.done=true;
 text('flow-result','本次验流 · '+flowVerdict(delta,sample.channel,sample.route));
 text('flow-start','重新验流');
}
function renderFlow(data,entry,now){
 var select=fieldNode('flow-choice'),mode=root.dataset.mode,native=data.accelerator||{};
 var address=mode==='accelerator'?native.device:root.dataset.client;
 if(mode==='starpass'&&select&&select.replaceChildren&&(!observation||observation.done)){
  var choices=new Map();
  ((entry.traffic||{}).devices||[]).forEach(function(row){
   if(row.route!=='router'&&row.address)choices.set(row.address,(row.note?row.note+' · ':'')+row.address);
  });
  var options=Array.from(choices).sort(),key=JSON.stringify(options);
  if(choiceKey!==key&&document.activeElement!==select){
   var selected=select.value;
   select.replaceChildren(new Option('选择最近接入的设备',''));
   options.forEach(function(pair){select.add(new Option(pair[1],pair[0]));});
   if(choices.has(selected))select.value=selected;
   choiceKey=key;
  }
 }
 if(mode==='starpass')address=select&&select.value;
 if(mode!=='starpass')text('flow-device',address?((mode==='accelerator'&&native.device_name?native.device_name+' · ':'')+address):'尚未指定设备');
 var sample=flowSample(data,entry,now,address);
 updateFlow(sample);
 if(select)select.disabled=!!(observation&&!observation.done);
 var blocked=(entry.traffic||{}).devices;
 text('flow-hint',!entry.fresh?'等待入口恢复':!address?(mode==='starpass'?'先用此代理打开网页，再选择设备。':'请先选择设备。'):
  blocked&&blocked.length>=32?'设备记录已达上限，无法准确验流。':!sample?'等待通道和设备数据就绪。':
  '下载仅统计上游返回的数据，已排除本地代理握手和错误页。');
}
function renderEndpoint(entry){
 var host=root.dataset.host,port=entry.port,button=fieldNode('copy-endpoint');
 var ready=entry.fresh&&host&&Number.isInteger(port)&&port>0&&port<=65535;
 var value=ready?host+':'+port:'等待入口就绪';
 var el=fieldNode('endpoint');
 if(el&&el.textContent!==value){el.textContent=value;text('copy-status','');}
 if(button)button.disabled=!ready;
}
async function copyEndpoint(){
 var el=fieldNode('endpoint'),button=fieldNode('copy-endpoint');
 if(!el||!button||button.disabled)return;
 var value=el.textContent;
 try{
  if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(value);
  else{
   var selection=window.getSelection(),range=document.createRange();
   range.selectNodeContents(el);selection.removeAllRanges();selection.addRange(range);
   if(!document.execCommand('copy'))throw Error();
   selection.removeAllRanges();
  }
  if(el.textContent===value)text('copy-status','已复制');
 }catch(e){text('copy-status','请长按地址复制');}
}

function nativeEvidence(data,entry,now) {
 var native=data.accelerator||{},c=native.counters||{},p=previousNative;
 var valid=entry.fresh&&entry.route==='socks'&&native.fresh&&native.running&&native.healthy&&native.session&&Number.isFinite(native.sample_at)&&Number.isFinite(c.sent)&&Number.isFinite(c.received);
 var same=valid&&p&&p.session===native.session&&p.device===native.device&&p.listener===(entry.traffic||{}).session&&(now-p.at<=8000||(c.sent===p.sent&&c.received===p.received))&&native.sample_at>=p.sampleAt&&c.sent>=p.sent&&c.received>=p.received;
 if(!same||now-p.at>8000)lastNativeReply=null;
 var newer=same&&native.sample_at>p.sampleAt,elapsed=newer?native.sample_at-p.sampleAt:0;
 var upload=newer?(c.sent-p.sent)/elapsed:same?p.upload:NaN;
 var download=newer?(c.received-p.received)/elapsed:same?p.download:NaN;
 if(newer&&c.received>p.received)lastNativeReply=now;
 previousNative=valid?{session:native.session,device:native.device,listener:(entry.traffic||{}).session,at:now,sampleAt:native.sample_at,sent:c.sent,received:c.received,upload:upload,download:download}:null;
 var state='unknown',title='正在确认加速状态',detail='正在读取本机通道数据…';
 if(entry.fresh&&native.fresh) {
  if(entry.route==='direct'&&!native.running) {state='off';title='加速已关闭 · 当前直连';detail='原代理地址仍可使用，流量经默认网关直接联网。';}
  else if(entry.route==='socks'&&native.running) {
   if(!native.healthy) {state='waiting';title='线路状态待确认';detail='服务已启动，正在确认鲜牛线路状态。';}
   else if(lastNativeReply!==null&&now-lastNativeReply<=8000) {state='active';title='鲜牛通道有回包';detail='点下方验流可核对所选设备的请求。';}
   else if(upload>0) {state='waiting';title='正在发送 · 等待线路响应';detail='已发送数据，收到线路返回后会自动亮绿。';}
   else {state='waiting';title='加速已开启 · 等待设备流量';detail='暂时没有新的数据传输；打开商店、下载或联网后会自动确认。';}
  } else {state='waiting';title='正在切换通道';detail='等待服务与代理入口状态同步。';}
 } else if(entry.fresh) {title='加速状态暂不可用';detail='本机状态读取暂时中断，正在重试。';}
 var card=root.querySelector('[data-sp="live-card"]');if(card)card.dataset.state=state;
 text('live-title',title);text('live-detail',detail);
 text('live-device',native.device_name||native.device||'未选择设备');
 text('live-device-ip',native.device_name?native.device:'');
 text('live-game',[native.game,native.area].filter(Boolean).join(' · ')||'未选择游戏');
 text('live-exit',state==='off'?'默认网关直连':entry.fresh&&entry.route==='socks'?'鲜牛加速线路':'出口待确认');
 text('live-upload',valid?(Number.isFinite(upload)?bytes(upload)+'/s':'采样中…'):'—');
 text('live-download',valid?(Number.isFinite(download)?bytes(download)+'/s':'采样中…'):'—');
 text('live-proof',valid?'本次鲜牛通道已上传 '+bytes(c.sent)+' · 已下载 '+bytes(c.received):state==='off'?'当前直连流量见下方实时流量':'等待鲜牛通道数据');
 text('live-scope','通道回包不代表所有游戏连接都经过加速。');
}
function fieldNode(id){return root.querySelector('[data-sp="'+id+'"]');}
function serviceSummary(shared,accel) {
 var selected=shared.fresh?shared.route:null;
 var names={game:'游戏共享',direct:'默认网关直连',starpass:'星渡代理'};
 function show(id,label,on){
  var node=fieldNode(id);if(!node)return;
  node.dataset.tone=on?'ok':'neutral';text(id,label);
 }
 show('shared-state','共享入口 · '+(names[selected]||'状态未知'),selected==='game'||selected==='starpass');
 show('accel-state','加速入口 · '+(!accel.fresh?'状态未知':accel.route==='socks'?'鲜牛':accel.route==='direct'?'默认网关直连':'状态未知'),accel.fresh&&accel.route==='socks');
 var warning=fieldNode('switch-warning');
 if(warning){
  var conflict=root.dataset.mode==='game'&&selected==='starpass';
  warning.hidden=!conflict;
  text('switch-warning',conflict?'开启游戏共享将关闭星渡外网代理。':'');
 }
}
function renderAccess(shared) {
 var view=shared.fresh&&shared.access||{}, paths=view.paths||{};
 var route=shared.fresh&&shared.route;
 var detail={direct:'按默认网关直连',starpass:'使用星渡规则分流',game:'仅游戏设备走代理'};
 var statuses={excluded:'入口未放行',mixed:'仅部分网段放行',down:'接口已关闭'};
 ['lan','wifi'].forEach(function(key){
  var id='access-'+key, el=fieldNode(id);
  if(!el)return;
  var state=paths[key];
  el.dataset.tone=state==='excluded'||state==='mixed'?'warn':state==='allowed'?'ok':'unknown';
  text(id,state==='allowed'?'已放行 · '+(detail[route]||'出口待确认'):statuses[state]||'等待读取');
 });
 text('access-count',Number.isFinite(view.recent)?'近 60 秒 · '+view.recent+' 个来源 IP':'等待读取入口记录');
 text('access-hint',!shared.fresh?'入口状态已过期，正在重试。':
  '按共享入口实际放行的网段判断。仅统计当前出口最近有流量的来源，排除路由器自检。');
}
function renderVpnHealth(health,now,shared) {
 var panel=fieldNode('vpn-health');if(!panel)return;
 var labels={ok:'正常',timeout:'超时',tls:'HTTPS 异常',connect:'连接失败',unexpected:'响应异常'};
 var titles={online:'星渡外网已连通',checking:'正在验证星渡连接',down:'星渡连接失败',partial:'部分服务不可用',off:'星渡代理已关闭',unavailable:'星渡自检暂无数据'};
 var age=now-health.checked_at;
 var fresh=Number.isFinite(age)&&age>=-5&&age<=60;
 var state=fresh&&Object.prototype.hasOwnProperty.call(titles,health.state)?health.state:'unavailable';
 var results=health.results||{},good=Number(results.google==='ok')+Number(results.youtube==='ok');
 if((state==='online'||state==='down')&&(!shared.fresh||shared.route!=='starpass')){
  state=shared.fresh&&state==='down'&&!results.google&&!results.youtube?'down':'unavailable';
 }else if(state==='off'&&shared.fresh&&shared.route==='starpass')state='checking';
 else if(state==='online'&&good!==2)state='unavailable';
 else if(state==='down'&&good===1)state='partial';
 panel.hidden=state==='off'&&root.dataset.mode!=='starpass';
 panel.dataset.state=state;
 text('vpn-title',titles[state]);
 var checked=state==='online'||state==='partial'||state==='down';
 var details=checked?'检测于 '+new Date(health.checked_at*1000).toLocaleTimeString():'';
 if(state==='partial'||state==='down')details+=' · '+(!results.google&&!results.youtube?'入口或核心未就绪，':'')+'自动重试中';
 if(state==='off')details='未执行外网检测';
 if(state==='unavailable')details='等待新的检测结果';
 var hint=state==='partial'&&good===1?(results.google==='ok'?'Google 正常，YouTube 检测未通过。':'YouTube 正常，Google 检测未通过。')+
  '请在星渡模式检测线路，并核对设备的代理地址。':
  state==='down'?(shared.fresh&&shared.route==='starpass'?'先检测线路，连续失败时可手动换线。':'请先检查共享入口和 OpenClash 的运行状态。'):'';
 text('vpn-hint',hint);
 var suggestion=fieldNode('vpn-hint');if(suggestion)suggestion.hidden=!hint;
 text('vpn-details',details);
 ['google','youtube'].forEach(function(k){
  var el=fieldNode('probe-'+k);if(!el)return;
  el.hidden=!checked||!results[k];
  el.dataset.tone=el.hidden?'neutral':results[k]==='ok'?'ok':'bad';
  el.textContent=el.hidden?'':(k==='google'?'Google':'YouTube')+' '+(labels[results[k]]||'未知');
 });
}
var historyRates=[];
function plot(rates,now) {
 historyRates=historyRates.filter(function(x){return now-x.at<=60000;});
 if(rates)historyRates.push({at:now,rates:rates});
 ['local','external'].forEach(function(k){
  var peak=1;
  historyRates.forEach(function(item){['upload','download'].forEach(function(d){
   peak=Math.max(peak,item.rates[k+'-'+d]||0);
  });});
  ['upload','download'].forEach(function(d){
   var line=fieldNode(k+'-'+d+'-chart');if(!line||!line.setAttribute)return;
   var points=[];
   historyRates.forEach(function(item){
    var rate=item.rates[k+'-'+d];
    if(!Number.isFinite(rate)){points=[];return;}
    points.push((300-(now-item.at)/200).toFixed(1)+','+(42-rate/peak*40).toFixed(1));
   });
   line.setAttribute('points',points.join(' '));
  });
 });
}
var waitingUntil=0,requestAt=0,lastHistory='';
function renderRoute(route,shared) {
 var panel=fieldNode('node-panel');
 if(!panel)return;
 var node=route.node;
 panel.hidden=!shared.fresh||shared.route!=='starpass'||!node;
 if(panel.hidden){waitingUntil=0;return;}
 text('node-current','默认线路 · '+node.label+' · '+node.protocol+(node.delay?' · '+node.delay+' ms 中位数':''));
 var campus=!!route.campus, counts=route.counts;
 var notice=fieldNode('campus-privacy');if(notice)notice.hidden=!campus;
 var section=fieldNode('campus-details');
 if(section)section.hidden=!campus;
 text('node-counts',counts?'本组 '+(counts.ok+counts.unstable+counts.failed+counts.unknown)+' 条 · 最近通过 '+counts.ok+' · 波动 '+counts.unstable+' · 连续未通过 '+counts.failed+' · 待测 '+counts.unknown:'');
 var privacy=route.privacy||{};
 var known=Number.isFinite(privacy.website);
 text('privacy-score',known?'网站保护 '+privacy.website+'/30 · 仅限使用星渡入口的请求':'网站保护 · 配置待核实');
 text('privacy-dns',!known?'配置读取失败，无法评估网站保护':(privacy.dns_encrypted?'核心网站解析配置均为加密上游':'核心存在非加密或无法确认的 DNS 上游')+' · '+privacy.direct_rules+' 条显式直连规则');
 text('campus-list',(route.top||[]).map(function(row,i){
  return (i+1)+'. '+row.label+' · '+row.protocol+' · '+row.delay+' ms · '+(known?row.score+'/75 分（'+row.points.join(' + ')+'）':'隐私未知，仅按延迟和地区排序');
 }).join('\n')||'等待本组探测');
 text('node-policy',campus?'校园网 · '+(route.fixed&&!route.managed?'手动优先':'隐私 55 / 延迟 30 / 地区 15'):route.fixed?'优先使用此节点 · 故障时仍会换线':'自动选择 · 香港 → 日本 → 其他');
 text('node-quality',route.checks?'近期双站通过 '+route.successes+'/'+route.checks+' · 冷却中 '+route.cooling+' 条'+(campus?'':' · 同地区优先 Hysteria2'):'');
 var events=Array.isArray(route.events)?route.events:[];
 if(events.length&&events[0].at>=requestAt&&route.at>=requestAt)waitingUntil=0;
 var pending=waitingUntil>Date.now();
 text('node-response',route.busy||pending?'正在验证线路，请稍候…':route.message||'延迟取自最近五次探测的成功样本。');
 ['probe-now','switch-node','auto-node','campus-on','campus-off'].forEach(function(op){
  var button=fieldNode(op);if(!button)return;
  button.disabled=!!(busy||route.busy||pending);
  if(op==='auto-node')button.hidden=!route.fixed||!!route.managed;
  if(op==='campus-on')button.hidden=campus;
  if(op==='campus-off')button.hidden=!campus;
 });
 var list=fieldNode('node-history'),key=JSON.stringify(events);
 if(!list||key===lastHistory)return;
 list.replaceChildren();
 events.forEach(function(event){
  var item=document.createElement('li');item.textContent=new Date(event.at*1000).toLocaleTimeString()+' · '+event.message;list.append(item);
 });
 if(!events.length)list.textContent='本次运行尚无切换记录';
 lastHistory=key;
}
function deviceRates(traffic,previous,elapsed){
 var rates=new Map();
 if(!previous||!Array.isArray(traffic.devices)||elapsed<=0)return rates;
 var prior=new Map((previous.devices||[]).map(function(row){return [row.address+'|'+row.route,row];}));
 traffic.devices.forEach(function(row){
  var key=row.address+'|'+row.route,old=prior.get(key);
  if(!old)return;
  var up=row.upload-old.upload,down=row.download-old.download;
  if(Number.isFinite(up)&&Number.isFinite(down)&&up>=0&&down>=0)
   rates.set(key,'↑ '+bytes(up/elapsed)+'/s　↓ '+bytes(down/elapsed)+'/s');
 });
 return rates;
}
var daily=false,lastDeviceView=null;
function renderDevices(traffic,now,rates){
 lastDeviceView={traffic:traffic,now:now,rates:rates};
 var panel=fieldNode('devices');
 if(!panel||!panel.replaceChildren)return;
 panel.replaceChildren();
 var rows=Array.isArray(traffic.devices)?traffic.devices:[];
 var filter=fieldNode('device-filter'),query=(filter&&filter.value||'').trim().toLowerCase();
 var labels={unknown:'入口转发',local:'局域网',direct:'默认直连',starpass:'星渡',socks:'鲜牛入口',game:'游戏共享',router:'路由器自检与本机'};
 var total=rows.length;
 if(query)rows=rows.filter(function(row){return [row.address,row.note,labels[row.route]].join(' ').toLowerCase().includes(query);});

 text('device-count',query?rows.length+' / '+total+' 条':total+' 条');
 rows.forEach(function(row){
  var line=document.createElement('div'),title=document.createElement('strong'),details=document.createElement('small');
  title.textContent=(row.route==='router'?'':(row.note?row.note+' · ':'')+row.address+' · ')+(labels[row.route]||'未知');
  var age=Number.isFinite(row.last_reply)?Math.max(0,Math.round(now-row.last_reply)):null;
  var speed=rates&&rates.get(row.address+'|'+row.route);
  if(speed){
   var current=document.createElement('span');current.className='sp-now';current.textContent=speed;line.append(current);
  }
  details.textContent='累计 ↑ '+bytes(row.upload)+'　↓ '+bytes(row.download)+'　'+(age===null?'暂无上游回包':age<5?'刚刚响应':(age<60?age+' 秒前':date(row.last_reply)));
  if(row.errors)details.textContent+=' · 转发失败 '+row.errors+' 次';
  line.prepend(title);line.append(details);panel.append(line);
 });
 if(!rows.length)panel.textContent=query?'没有匹配的设备':'等待设备连接';
}
// Each card reports observations at our listeners, never whole-device connectivity.
var wifiView=null,wifiPending=0,diagnosedRoute=null;
function activity(entries,address,now){
 var labels={starpass:'星渡',game:'游戏共享',direct:'直连',socks:'鲜牛入口',local:'局域网',unknown:'入口转发'};
 if(!address)return {label:'未指定',tone:'neutral'};
 var paths=[],ready=true,lastReply=0,lastFailure=0;
 ['shared','accelerator'].forEach(function(kind){
  var entry=entries[kind]||{},rows=(entry.traffic||{}).devices;
  if(!entry.fresh||!Array.isArray(rows)){ready=false;return;}
  rows.forEach(function(row){
   if(row.address!==address||row.route==='router'||!Number.isFinite(row.at)||!Number.isFinite(now))return;
   var elapsed=now-row.at;
   if(elapsed<0)return;
   if(elapsed>60||!Object.prototype.hasOwnProperty.call(labels,row.route))return;
   if(row.last_reply>0&&row.last_reply<=now&&now-row.last_reply<=60)lastReply=Math.max(lastReply,row.last_reply);
   if(row.last_error>0&&row.last_error<=now&&now-row.last_error<=60)lastFailure=Math.max(lastFailure,row.last_error);
   var label=labels[row.route];
   if(paths.indexOf(label)<0)paths.push(label);
  });
 });
 if(paths.length){
  var label=paths.join(' / ')+' · ';
  if(lastFailure&&lastFailure>=lastReply)return {label:label+'转发异常',tone:'bad'};
  if(!lastReply)return {label:label+'等待回包',tone:'neutral'};
  var age=now-lastReply;
  return {label:label+(age<5?'刚刚回包':Math.round(age)+' 秒前回包'),tone:'ok'};
 }
 return {label:ready?'近 60 秒未见流量':'等待读取',tone:'neutral'};
}
function overview(data){
 var entries=data.entries||{},shared=entries.shared||{},accel=entries.accelerator||{},native=data.accelerator||{};
 var clients=[['game',root.dataset.client,'Portal / 游戏设备'],['console',native.device,native.device_name||'加速设备'],['browser',root.dataset.peer,'本机浏览器']];
 clients.forEach(function(row){
  var key=row[0],el=fieldNode('recent-'+key);
  if(!el)return;
  var status=activity(entries,row[1],data.now);
  text('name-'+key,row[2]);text('address-'+key,row[1]||'—');
  el.dataset.tone=status.tone;el.textContent=status.label;
 });
 var health=data.vpn_health||{},state=fieldNode('quick-health');
 if(state){
  var age=data.now-health.checked_at,results=health.results||{};
  var ok=Number.isFinite(age)&&age>=-5&&age<=60&&health.state==='online'&&results.google==='ok'&&results.youtube==='ok';
  var wanted=data.requested||shared.route==='starpass';
  var failed=health.state==='down'&&age>=-5&&age<=60;
  var online=shared.fresh&&shared.route==='starpass'&&ok;
  state.dataset.tone=online?'ok':wanted&&failed?'bad':'neutral';
  state.textContent=!shared.fresh?'入口状态待确认':!wanted?(shared.route==='game'?'游戏共享按需运行':'共享入口直连'):
    online?'双站检测通过':failed?'星渡连接异常 · 正在重试':shared.route!=='starpass'?'星渡入口未就绪':'外网待验证';
 }
 var first=shared.fresh&&shared.access&&shared.access.paths||{};
 var second=accel.fresh&&accel.access&&accel.access.paths||{};
 var wifi=shared.fresh&&shared.wifi||{};
 wifiView=wifi;
 var allowed=first.wifi==='allowed'&&second.wifi==='allowed';
 var button=fieldNode('wifi-toggle');
 if(button){
  button.disabled=!!(busy||!shared.fresh||(!wifi.candidate&&!wifi.pinned)||wifiPending>Date.now());
  button.textContent=wifi.pinned?'撤销 Wi-Fi 授权':'放行 Wi-Fi';
 }
 if(wifiPending&&Date.now()>=wifiPending){wifiPending=0;text('wifi-message','');}
 var status=allowed?'两个入口已放行':first.wifi==='down'?'接口已关闭':
  first.wifi==='excluded'&&second.wifi==='excluded'?'未放行':
  first.wifi==='unknown'||second.wifi==='unknown'?'网段待确认':'等待两个入口同步';
 text('wifi-summary','软路由 Wi-Fi · '+status+(wifi.candidate?' · '+wifi.candidate:''));
 if(diagnosedRoute&&diagnosedRoute!==routeId(entries)){
  clearDiagnosis();text('diagnosis-note','入口已改变，请重新诊断。');
 }
}
function routeId(entries){
 return JSON.stringify(['shared','accelerator'].map(function(k){
  var e=entries[k]||{};return [e.fresh,e.route,(e.traffic||{}).session];
 }));
}
function clearDiagnosis(){
 diagnosedRoute=null;delete feedback['diagnosis-note'];
 text('diagnosis-note','');var list=fieldNode('diagnosis-list');if(list&&list.replaceChildren)list.replaceChildren();
}
function renderDiagnosis(reply){
 var list=fieldNode('diagnosis-list'),results=reply.checks;
 if(!list||!results)throw Error('没有完整的诊断结果。');
 list.replaceChildren();
 var titles={route:'默认路由',dns:'本地 DNS',shared:'共享入口',accelerator:'加速入口',core:'星渡核心',sony:'PlayStation 官网',google:'Google',youtube:'YouTube'};
 var labels={ok:'通过',off:'已关闭',skipped:'未检测',unknown:'未知',failed:'未通过',missing:'未找到',stale:'状态过期',dns:'解析失败',tls:'HTTPS 异常',timeout:'超时',connect:'连接失败',unexpected:'响应异常'};
 Object.keys(titles).forEach(function(key){
  var line=document.createElement('div'),value=document.createElement('strong'),status=results[key]||'unknown';
  value.dataset.tone=status==='ok'?'ok':['off','skipped','unknown'].includes(status)?'neutral':'bad';
  value.textContent=labels[status]||'未知';line.append(document.createTextNode(titles[key]),value);list.append(line);
 });
 var hint=results.route==='missing'?'先检查主路由和上游接入。':results.dns==='failed'?'本地解析异常，请先检查路由器 DNS。':
  results.shared!=='ok'||results.accelerator!=='ok'?'入口未就绪，请查看服务状态。':
  results.core==='failed'?'核心未启动，请查看星渡开关与订阅。':
  reply.via_proxy&&(results.google!=='ok'||results.youtube!=='ok')?'代理检测异常，请查看线路状态与自动切换记录。':
  results.sony!=='ok'?'官网未通过检测，请核对出口。':'请对照设备验流，确认客户端使用了代理。';
 text('diagnosis-note',new Date(reply.at*1000).toLocaleTimeString()+' · '+(reply.via_proxy?'网站经星渡入口检测':'星渡未就绪或已关闭，跳过双站检测')+'。'+hint);
}
async function runDiagnosis(){
 if(busy||loginExpired)return;
 var btn=fieldNode('diagnose'),panel=fieldNode('diagnosis');
 delete feedback['diagnosis-note'];clearDiagnosis();panel.hidden=false;
 var start=routeId(lastEntries);busy=true;btn.disabled=true;
 text('diagnosis-note','正在检查路由、DNS、入口和网站…');
 try{
  var reply=await call('diagnose');
  if(start!==routeId(lastEntries))throw Error('采样期间入口变化，请重新诊断。');
  diagnosedRoute=start;renderDiagnosis(reply);
 }catch(e){operationError('diagnosis-note',e);}
 finally{busy=false;btn.disabled=loginExpired;}
}
async function toggleWifi(){
 if(busy||loginExpired||!wifiView||Date.now()<wifiPending)return;
 var on=!wifiView.pinned;
 if(on&&!wifiView.candidate)return;
 if(!window.confirm(on?'允许 '+wifiView.candidate+' 网段的设备使用两个 HTTP 代理入口？仅在信任该 Wi-Fi 的所有用户时开启。':'撤销软路由 Wi-Fi 额外授权？已建立的连接会保留至断开。'))return;
 delete feedback['wifi-message'];busy=true;fieldNode('wifi-toggle').disabled=true;
 try{
  await call(on?'wifi-on':'wifi-off');
  wifiPending=Date.now()+12000;
  text('wifi-message','已保存，等待两个入口同步，约 10 秒。');
 }catch(e){operationError('wifi-message',e);}
 finally{busy=false;refresh();}
}

var lastEntries={};
var exportRows=[],lastEvents='',previousAlert='',sound=null,clients=[],rulePending=false;
function beep(){
 if(!sound||sound.state!=='running')return;
 var tone=sound.createOscillator(),gain=sound.createGain(),at=sound.currentTime;
 tone.frequency.value=660;gain.gain.setValueAtTime(0.06,at);gain.gain.exponentialRampToValueAtTime(0.001,at+0.25);
 tone.connect(gain);gain.connect(sound.destination);tone.start(at);tone.stop(at+0.26);
}
async function toggleSound(){
 var button=fieldNode('sound');
 try{
  if(sound){await sound.close();sound=null;}
  else{sound=new (window.AudioContext||window.webkitAudioContext)();await sound.resume();beep();}
  button.setAttribute('aria-pressed',String(!!sound));
  button.textContent=sound?'关闭提示音':'开启提示音';
 }catch(e){sound=null;button.textContent='浏览器不支持提示音';button.disabled=true;}
}
function renderAlerts(data){
 var messages=[],h=data.vpn_health||{},r=h.results||{},now=data.now;
 var active=data.requested||(data.entries&&data.entries.shared||{}).route==='starpass';
 if(active){
  if(!(now-h.checked_at>=-5&&now-h.checked_at<=60)||h.state==='unavailable')messages.push('星渡自检暂无有效结果，请运行一键诊断');
  else if(h.state==='down'){
   var route=data.node_route||{},counts=route.counts||{};
   var total=['ok','unstable','failed','unknown'].reduce(function(sum,key){return sum+(counts[key]||0);},0);
   if(total>0&&route.cooling===total)messages.push('全部候选线路近期检测失败，等待重试');
   var targets=['google','youtube'].filter(function(k){return r[k]&&r[k]!=='ok';});
   messages.push(targets.length?targets.map(function(k){return k==='google'?'Google':'YouTube';}).join('、')+' 检测失败，正在重试':'星渡入口或核心未就绪');
  }
 }
 if(data.sync&&data.sync.phase==='error')messages.push('订阅更新失败，请检查订阅');
 (data.subscriptions||[]).forEach(function(row){
  var info=row.info||{};
  if(!row.starpass&&!row.game)return;
  if(info.expire>0&&info.expire<=now)messages.push(row.title+' · 上次记录显示订阅已过期');
  if(info.total>0&&info.upload+info.download>=info.total)messages.push(row.title+' · 上次记录显示流量已用完');
 });
 var message=messages.join('。'),panel=fieldNode('alert');
 if(panel){
  panel.hidden=!message;
  if(previousAlert!==message){panel.textContent=message;previousAlert=message;if(message)beep();}
 }
}
function exportHistory(){
 if(!exportRows.length)return;
 var file=new Blob([JSON.stringify(exportRows,null,2)],{type:'application/json'});
 var url=URL.createObjectURL(file),link=document.createElement('a');
 link.href=url;link.download='starpass-events-'+Date.now()+'.json';
 document.body.append(link);link.click();link.remove();
 setTimeout(function(){URL.revokeObjectURL(url);},10000);
}
function renderHistory(data){
 var q=data.quality||{},events=q.events||[],panel=fieldNode('timeline');
 text('quality-summary','网络记录与提醒 · '+events.length+' 条'+(q.since&&data.now>=q.since?' · 异常 '+(data.now-q.since)+' 秒':''));
 var key=JSON.stringify(events);
 if(!panel||!panel.replaceChildren||lastEvents===key)return;
 var names={core_switch:'核心自动切换线路',online:'星渡检测通过',down:'星渡检测失败',checking:'正在检测',off:'星渡已关闭',unavailable:'自检异常',manual:'手动换线',auto:'恢复自动选择',recovery:'连续失败，自动换线',optimize:'校园网择优换线',diagnosis:'一键诊断'};
 var checks={route:'默认路由',dns:'DNS',core:'核心',shared:'共享入口',accelerator:'加速入口',sony:'PlayStation',google:'Google',youtube:'YouTube'};
 var results={ok:'正常',timeout:'超时',tls:'HTTPS 异常',connect:'连接失败',unexpected:'响应异常',missing:'缺失',stale:'过期',unknown:'未知',failed:'失败',dns:'解析失败'};
 // Export fixed fields only. Never serialize the dashboard or device rows.
 exportRows=events.filter(function(row){
  return Number.isSafeInteger(row.at)&&typeof row.event==='string'&&Object.prototype.hasOwnProperty.call(names,row.event);
 }).map(function(row){
  var result={at:row.at,event:row.event,checks:{}};
  if(Number.isSafeInteger(row.seconds))result.seconds=row.seconds;
  Object.keys(checks).forEach(function(k){
   var code=(row.checks||{})[k];
   if(typeof code==='string'&&(Object.prototype.hasOwnProperty.call(results,code)||code==='skipped'||code==='off'))result.checks[k]=code;
  });
  return result;
 });
 var download=fieldNode('export-events');if(download)download.disabled=!exportRows.length;
 panel.replaceChildren();
 if(!events.length)panel.textContent='暂无记录。运行一键诊断可保存当前结果。';
 events.forEach(function(event){
  var box=document.createElement('div'),detail=document.createElement('small');
  box.textContent=date(event.at)+' · '+(names[event.event]||'状态变化')+(Number.isFinite(event.seconds)?' · 恢复用时 '+event.seconds+' 秒':'');
  var values=event.checks||{};
  detail.textContent=Object.keys(checks).filter(function(k){return results[values[k]];}).map(function(k){return checks[k]+' '+results[values[k]];}).join(' · ');
  if(event.event==='down'&&!values.google&&!values.youtube)detail.textContent='入口或核心未就绪 '+detail.textContent;
  if(detail.textContent)box.append(detail);panel.append(box);
 });
 lastEvents=key;
}
function selectClient(){
 var client=fieldNode('rule-client'),mode=fieldNode('rule-mode');
 var row=clients.find(function(item){return item.mac===client.value;});
 mode.value=row?row.mode:'follow';
 mode.disabled=!row;fieldNode('rule-save').disabled=!row;
 text('rule-status',row?'当前策略：'+mode.options[mode.selectedIndex].textContent+' · '+(row.address||'暂未识别到设备'):'请让设备通过代理入口访问一次，再查看列表。');
}
function renderRules(rows){
 var client=fieldNode('rule-client');
 if(!client||!client.replaceChildren||rulePending||!Array.isArray(rows))return;
 text('policy-summary','设备策略 · 已设置 '+rows.filter(function(row){return row.mode!=='follow';}).length+' 台');
 if(client.options.length&&client.disabled===!rows.length&&JSON.stringify(rows)===JSON.stringify(clients))return;
 var selected=client.value,draft=fieldNode('rule-mode').value;
 var old=clients.find(function(row){return row.mac===selected;});
 clients=rows;client.replaceChildren();
 rows.forEach(function(row){
  var opt=document.createElement('option');opt.value=row.mac;
  opt.textContent=(row.note||row.address||'离线设备')+' · '+row.mac.match(/../g).join(':');
  client.append(opt);
 });
 if(!rows.length){var empty=document.createElement('option');empty.textContent='暂无可识别设备';client.append(empty);}
 client.disabled=!rows.length;
 if(rows.some(function(row){return row.mac===selected;}))client.value=selected;
 selectClient();
 if(old&&rows.some(function(row){return row.mac===selected&&row.mode===old.mode;}))fieldNode('rule-mode').value=draft;
}
async function saveRule(){
 var client=fieldNode('rule-client'),mode=fieldNode('rule-mode'),button=fieldNode('rule-save');
 if(rulePending||busy||loginExpired||!client.value)return;
 rulePending=client.disabled=mode.disabled=button.disabled=true;
 try{
  await call('device-rule',{mac:client.value,mode:mode.value});
  clients.forEach(function(row){if(row.mac===client.value)row.mode=mode.value;});
  text('rule-status','已保存 · '+mode.options[mode.selectedIndex].textContent+'，新连接生效。');
 }catch(e){text('rule-status',e.message);}
 finally{rulePending=client.disabled=mode.disabled=button.disabled=false;refresh();}
}
function render(data) {
 renderAlerts(data);renderHistory(data);renderRules(data.rules);
 lastEntries=data.entries||{};overview(data);
 loginExpired=false;var retry=fieldNode('retry');if(retry)retry.hidden=true;
 var error=fieldNode('api-error');if(error){error.hidden=true;error.textContent='';}
 var kind=root.dataset.mode==='accelerator'?'accelerator':'shared';
 var entry=data.entries&&data.entries[kind]||{},traffic=entry.traffic||{},counts=traffic.bytes||{};
 var now=performance.now(),previous=previousTraffic;
 nativeEvidence(data,data.entries&&data.entries.accelerator||{},now);
 var shared=data.entries&&data.entries.shared||{},accel=data.entries&&data.entries.accelerator||{};
 serviceSummary(shared,accel);
 renderAccess(shared);
 renderEndpoint(entry);renderFlow(data,entry,now);
 renderVpnHealth(data.vpn_health||{},data.now,shared);
 renderRoute(data.node_route||{},shared);
 text('feature-status','游戏共享：'+(shared.fresh?(shared.route==='game'?'已开启':'未运行'):'读取中')+' · 鲜牛：'+(accel.fresh?(accel.route==='socks'?'运行中':'未运行'):'读取中')+' · 星渡：'+(shared.fresh?(shared.route==='starpass'?'已开启':'已关闭'):'读取中')+'。');
 var comparable=entry.fresh&&previous&&previous.kind===kind&&previous.session===traffic.session&&previous.route===entry.route&&now>previous.at&&now-previous.at<=8000;
 var rates={};
 if(!comparable)historyRates=[];
 var elapsed=comparable?(now-previous.at)/1000:0;
 // Average over the visible polling interval so short bursts are not missed.
 ['local','external'].forEach(function(bucket){
  ['upload','download'].forEach(function(direction){
   var total=(counts[bucket]||{})[direction],before=previous&&((previous.bytes[bucket]||{})[direction]);
   var valid=entry.fresh&&Number.isFinite(total)&&total>=0;
   var rate=valid&&comparable&&Number.isFinite(before)&&total>=before?(total-before)/elapsed:NaN;
   rates[bucket+'-'+direction]=rate;
   text(bucket+'-'+direction,valid?(Number.isFinite(rate)?bytes(rate)+'/s':'采样中…'):'—');
   text(bucket+'-'+direction+'-total',valid?bytes(total):'—');
   var node=root.querySelector('[data-sp="'+bucket+'-'+direction+'"]');
   if(node)node.dataset.flow=Number.isFinite(rate)&&rate>0?'active':'idle';
  });
 });
 plot(entry.fresh?rates:null,now);
 previousTraffic=entry.fresh&&traffic.bytes?{kind:kind,route:entry.route,session:traffic.session,at:now,bytes:counts,devices:traffic.devices}:null;
 text('traffic-source',kind==='accelerator'?'加速器入口':root.dataset.mode==='starpass'?'星渡入口':'游戏共享入口');
 var routes={direct:'直连',socks:'鲜牛加速',game:'游戏共享',starpass:'OpenClash'};
 text('traffic-route',entry.fresh?'当前出口：'+(routes[entry.route]||'未知'):'入口状态暂不可用');
 text('traffic-time',entry.fresh?(kind==='accelerator'?'加速入口':'共享入口')+' · '+new Date().toLocaleTimeString():'');
 text('traffic-status',!entry.fresh?'入口状态暂不可用，正在重试':traffic.bytes?'最近 60 秒 · 仅统计此入口流量，累计值从入口启动时计算。':'等待入口统计');
 renderDevices(entry.fresh?traffic:{},data.now,deviceRates(traffic,comparable?previous:null,elapsed));
 renderSubscriptions(data.subscriptions||[]);
 var sync=data.sync||{},toggle=fieldNode('daily-toggle'),syncButton=fieldNode('sync-nodes');
 daily=!!sync.daily;
 if(toggle){toggle.textContent=daily?'每日更新已开 · 关闭':'开启每日更新';toggle.disabled=busy;}
 if(syncButton)syncButton.disabled=busy||sync.phase==='running'||!sync.active||!shared.fresh||shared.route!=='starpass';
 var syncText=(sync.message||'更新前会单独测试新节点')+(sync.count?' · 订阅候选 '+sync.count+' 条':'')+(sync.at?' · '+date(sync.at):'');
 if(sync.phase!=='running'&&daily){
  if(!sync.active)syncText+=' · 专用核心就绪后检查更新';
  else if(sync.retry_at)syncText+=sync.retry_at>data.now?' · 计划重试 '+date(sync.retry_at):' · 等待重试';
 }
 text('sync-status',syncText);
 var syncStatus=fieldNode('sync-status');if(syncStatus)syncStatus.dataset.state=sync.phase||'idle';
 var u=data.update||{};text('version',u.current||'未知');
 var message=u.message||'';
 if(u.target)message+=' · '+u.target;
 if(u.backup&&u.phase==='error')message+=' · 备份：'+u.backup;
 text('update-status',message);
 var install=root.querySelector('[data-sp="install-update"]');
 var running=['checking','downloading','installing'].indexOf(u.phase)>=0;
 if(install){install.hidden=!u.available||running;install.disabled=busy;}
 var sub=fieldNode('subscriptions-refresh');if(sub)sub.disabled=busy;
 var check=root.querySelector('[data-sp="check-update"]');if(check)check.disabled=running||busy;
 if(u.phase==='done'&&lastUpdate!==u.updated_at){lastUpdate=u.updated_at; text('update-status',message+'。刷新页面以载入新界面。');}
}
var loginExpired=false;
async function refresh() {
 if(active)return;active=true;
 try{render(await call());}
 catch(e){showReadError(e);}
 finally{active=false;}
}
function showReadError(e){
  lastEntries={};overview({});clearDiagnosis();
  renderAlerts({});clients=[];lastEvents='';choiceKey='';
  ['rule-client','rule-mode','rule-save'].forEach(function(id){var b=fieldNode(id);if(b)b.disabled=true;});
  text('rule-status','设备信息暂不可用，等待刷新。');
  text('policy-summary','设备策略 · 等待刷新');
  text('quality-summary','网络记录 · 上次读取');
  previousTraffic=previousNative=lastNativeReply=null;
  renderEndpoint({});updateFlow(null);text('flow-hint','等待恢复连接');
  ['sync-nodes','daily-toggle','install-update'].forEach(function(id){var b=fieldNode(id);if(b)b.disabled=true;});
  historyRates=[];plot(null,0);renderDevices({},0);
  serviceSummary({},{});renderAccess({});renderVpnHealth({},NaN,{});renderRoute({},{});
  nativeEvidence({}, {}, performance.now());
  text('feature-status','服务状态暂不可用。');
  text('traffic-route','');text('traffic-time','');text('traffic-status','等待读取入口统计');
  ['local','external'].forEach(function(k){['upload','download'].forEach(function(d){
   text(k+'-'+d,'—');text(k+'-'+d+'-total','—');
   var n=fieldNode(k+'-'+d);if(n)n.dataset.flow='idle';
  });});
  var retry=fieldNode('retry');
  if(retry){retry.hidden=false;retry.textContent=loginExpired?'刷新登录':'立即重试';}
  var notice=fieldNode('api-error');
  if(notice){notice.hidden=false;notice.textContent=e.message||'状态读取中断，正在重试。';}
}
function resume(){
 if(document.hidden){
  if(observation&&!observation.done)resetFlow('已离开页面，验流停止。');
  return;
 }
 previousTraffic=previousNative=lastNativeReply=null;
 if(!timer)timer=setInterval(function(){if(!document.hidden&&!loginExpired)refresh();},2000);
 refresh();
}
return baseclass.extend({
 mount:function(node,url,csrf){
  if(refreshIntegratedMenu())return;
  root=node;api=url;token=csrf;
  function on(id,type,fn){var el=fieldNode(id);if(el)el.addEventListener(type,fn);}
  if(root.querySelectorAll)root.querySelectorAll('[data-jump]').forEach(function(button){
   button.addEventListener('click',function(){
    var target=root.querySelector('#'+button.dataset.jump);
    if(!target)return;
    if(target.tagName==='DETAILS')target.open=true;
    target.focus({preventScroll:true});target.scrollIntoView({block:'start'});
   });
  });
  on('device-filter','input',function(){if(lastDeviceView)renderDevices(lastDeviceView.traffic,lastDeviceView.now,lastDeviceView.rates);});
  on('device-filter','keydown',function(e){if(e.key==='Enter')e.preventDefault();});
  on('flow-start','click',startFlow);
  on('flow-choice','change',function(){resetFlow();updateFlow(null);refresh();});
  on('copy-endpoint','click',copyEndpoint);
  on('sound','click',toggleSound);
  on('export-events','click',exportHistory);
  on('rule-client','change',selectClient);
  on('rule-save','click',saveRule);
  on('diagnose','click',runDiagnosis);
  on('diagnosis-close','click',function(){fieldNode('diagnosis').hidden=true;});
  on('wifi-toggle','click',toggleWifi);
  on('retry','click',function(){if(loginExpired)window.location.reload();else refresh();});
  ['daily-toggle','sync-nodes'].forEach(function(id){
   var button=fieldNode(id);if(!button||!button.addEventListener)return;
   button.addEventListener('click',async function(){
    if(busy||loginExpired)return;
    busy=true;button.disabled=true;delete feedback['sync-status'];
    try{
     await call(id==='daily-toggle'?(daily?'daily-off':'daily-on'):id);
     text('sync-status','请求已提交…');
    }catch(e){operationError('sync-status',e);}
    finally{busy=false;button.disabled=loginExpired;}
   });
  });
  ['check-update','install-update','subscriptions-refresh'].forEach(function(operation){
   var button=root.querySelector('[data-sp="'+operation+'"]');if(!button)return;
   button.addEventListener('click',async function(){
    if(busy||loginExpired)return;busy=true;button.disabled=true;
    delete feedback[operation==='subscriptions-refresh'?'subscription-status':'update-status'];
    text(operation==='subscriptions-refresh'?'subscription-status':'update-status',operation==='install-update'?'正在准备安装…':operation==='check-update'?'正在检查…':'正在刷新订阅…');
    try{var value=await call(operation);if(value.ok===false)throw Error(value.error||'操作未完成');if(operation==='subscriptions-refresh')text('subscription-status','刷新已提交，结果将自动显示。');await refresh();}
    catch(e){operationError(operation==='subscriptions-refresh'?'subscription-status':'update-status',e);}
    finally{busy=false;button.disabled=loginExpired;}
   });
  });
  ['switch-node','auto-node','probe-now','campus-on','campus-off'].forEach(function(operation){
   var button=fieldNode(operation);if(!button)return;
   button.addEventListener('click',async function(){
    if(busy||loginExpired||waitingUntil>Date.now())return;
    busy=true;button.disabled=true;
    delete feedback['node-response'];text('node-response','正在提交…');
    try{
     var reply=await call(operation);
     requestAt=reply.queued_at;waitingUntil=Date.now()+(operation.indexOf('campus-')===0?100000:35000);
     text('node-response','请求已提交，正在等待检测结果…');
    }catch(e){operationError('node-response',e);}
    finally{busy=false;}
   });
  });
  resume();
  document.addEventListener('visibilitychange',resume);
  window.addEventListener('pageshow',function(event){if(event.persisted)resume();});
  window.addEventListener('pagehide',function(){clearInterval(timer);timer=null;if(observation&&!observation.done)resetFlow('已离开页面，验流停止。');});
 }
});
