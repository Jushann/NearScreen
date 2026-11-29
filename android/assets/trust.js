'use strict';
const encoder=new TextEncoder(), decoder=new TextDecoder();
const randomId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
const encode64=a=>btoa(String.fromCharCode(...a));
const decode64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
const dbReady=new Promise((resolve,reject)=>{
  const r=indexedDB.open('near-trust',1);
  r.onupgradeneeded=()=>r.result.createObjectStore('devices',{keyPath:'id'});
  r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error);
});
async function dbOp(mode,action){
  const db=await dbReady;
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('devices',mode), request=action(tx.objectStore('devices'));
    tx.oncomplete=()=>resolve(request.result);
    tx.onerror=tx.onabort=()=>reject(tx.error);
  });
}
let libraryRows=[],deviceSelection=null,availableDevices=new Set();
const groupExpanded={online:true,offline:true};
function liveDevice(id){return id===currentDevice&&channel?.readyState==='open';}
function onlineDevice(id){return liveDevice(id)||availableDevices.has(id);}
function deviceBadge(online){
  const badge=document.createElement('span');badge.className='devBadge'+(online?'':' off');
  badge.textContent=online?'在线':'离线';return badge;
}
function sameComputer(a,b){return a.id===b.id || !!a.hostId && a.hostId===b.hostId;}
function representative(rows){
  const rank=d=>liveDevice(d.id)?8:(availableDevices.has(d.id)?4:0)+(d.id===localStorage.lastPC?2:0);
  return rows.reduce((a,b)=>rank(b)>rank(a)?b:a);
}
function computers(){
  const groups=new Map();
  for(const d of libraryRows){
    const key=d.hostId?'host:'+d.hostId:d.id;
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(d);
  }
  return Array.from(groups.values(),representative);
}
function cardCover(element,d){
  const cover=d.wallpaper || libraryRows.find(row=>sameComputer(row,d)&&row.wallpaper)?.wallpaper;
  element.style.backgroundImage=cover?'url("data:image/jpeg;base64,'+cover+'")':'';
  element.querySelector('.winPane').hidden=!!cover;
}
async function storeCard(id,info){
  if(!/^[0-9a-f]{32}$/.test(info.hostId)||typeof info.wallpaper!=='string'||
      info.wallpaper.length>32000||!/^[A-Za-z0-9+/]*={0,2}$/.test(info.wallpaper))return;
  const db=await dbReady;
  await new Promise((resolve,reject)=>{
    const tx=db.transaction('devices','readwrite'),store=tx.objectStore('devices'),r=store.get(id);
    r.onsuccess=()=>{
      const row=r.result;
      if(row&&(row.hostId!==info.hostId||row.wallpaper!==info.wallpaper)){
        row.hostId=info.hostId;row.wallpaper=info.wallpaper;store.put(row);
      }
    };
    tx.oncomplete=resolve;tx.onabort=tx.onerror=reject;
  });
  await renderDevices();
}
const lastCardProbe=new Map();
async function fetchDeviceCards(ids){
  if(!window.Near?.exchange||el('library').hidden)return;
  for(const id of ids){
    const d=libraryRows.find(row=>row.id===id);
    if(!d||!d.key||Date.now()-(lastCardProbe.get(id)||0)<60000)continue;
    lastCardProbe.set(id,Date.now());
    try{
      const challenge=crypto.getRandomValues(new Uint8Array(16)),iv=crypto.getRandomValues(new Uint8Array(12));
      const encrypted=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(id+'/card-in')},d.key,challenge);
      const body=encode64(Uint8Array.from([...iv,...new Uint8Array(encrypted)]));
      const reply=await localExchange(d,JSON.stringify({card:1,id,body}));
      if(!reply)continue;
      const blob=decode64(JSON.parse(reply).body);
      const aad=Uint8Array.from([...encoder.encode(id+'/card-out'),...challenge]);
      const clear=await crypto.subtle.decrypt({name:'AES-GCM',iv:blob.slice(0,12),additionalData:aad},d.key,blob.slice(12));
      await storeCard(id,JSON.parse(decoder.decode(clear)));
    }catch{/* An older host may only support presence. */}
  }
}
function paintPreview(canvas,id){
  const video=el('screen');
  if(!liveDevice(id)||!video.videoWidth||video.readyState<2){canvas.hidden=true;return;}
  const width=canvas.closest('#devHero')?640:200;
  const height=Math.max(1,Math.round(width*video.videoHeight/video.videoWidth));
  if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
  canvas.getContext('2d').drawImage(video,0,0,width,height);canvas.hidden=false;
}
function renderLibrary(){
  const visible=libraryRows.some(d=>d.id===deviceSelection);
  if(!visible && deviceSelection)closeDeviceDetail();
  el('saved').hidden=visible||!libraryRows.length;el('empty').hidden=visible||!!libraryRows.length;
  if(visible){updateDeviceDetail();return;}
  const list=el('devices');list.replaceChildren();
  for(const [group,label] of [['online','在线设备'],['offline','离线设备']]){
    const online=group==='online',rows=computers().filter(d=>onlineDevice(d.id)===online);
    if(!rows.length)continue;
    const box=document.createElement('details');box.className='devGroup';box.open=groupExpanded[group];
    box.ontoggle=()=>{if(box.isConnected)groupExpanded[group]=box.open;};
    const summary=document.createElement('summary');summary.textContent=label+' '+rows.length;box.append(summary);
    for(const d of rows){
      const card=document.createElement('button');card.className='devCard'+(online?'':' off');card.onclick=()=>openDeviceDetail(d.id);
      const thumb=document.createElement('span');thumb.className='devThumb devArt';
      const pane=document.createElement('i');pane.className='winPane';
      thumb.append(pane);cardCover(thumb,d);
      if(online)thumb.append(deviceBadge(true));
      const info=document.createElement('span');info.className='devInfo';
      const name=document.createElement('b');name.textContent=d.name;
      const platform=document.createElement('i');platform.className='winMark';platform.ariaLabel='Windows';
      const arrow=document.createElement('span');arrow.className='devArrow';arrow.textContent='›';
      info.append(name,platform);card.append(thumb,info,arrow);box.append(card);
    }
    list.append(box);
  }
}
async function renderDevices(){
  libraryRows=await dbOp('readonly',s=>s.getAll());renderLibrary();return libraryRows;
}
async function refreshLibrary(){
  await renderDevices();
  if(!el('library').hidden && libraryRows.length)window.Near?.probeDevices?.(JSON.stringify(libraryRows.map(d=>d.id)));
}
function devicePresence(ids){
  fetchDeviceCards(ids);
  const next=new Set(ids);
  if(next.size===availableDevices.size&&ids.every(id=>availableDevices.has(id)))return;
  availableDevices=next;renderLibrary();
}
function openDeviceDetail(id){
  deviceSelection=id;el('deviceDetail').hidden=false;el('devActions').hidden=true;
  el('devMenu').setAttribute('aria-expanded','false');window.Near?.deviceDetail?.(true);renderLibrary();
}
function closeDeviceDetail(){
  if(!deviceSelection)return;
  deviceSelection=null;el('deviceDetail').hidden=true;window.Near?.deviceDetail?.(false);renderLibrary();
}
function updateDeviceDetail(){
  const selected=libraryRows.find(row=>row.id===deviceSelection);if(!selected)return;
  const d=representative(libraryRows.filter(row=>sameComputer(selected,row)));deviceSelection=d.id;
  el('devTitle').textContent=d.name;el('devState').replaceChildren(deviceBadge(onlineDevice(d.id)));
  cardCover(el('devHero'),d);paintPreview(el('devHero').querySelector('canvas'),d.id);
  const actions=el('devTools');actions.replaceChildren();
  for(const id of order.slice(0,3).concat('more')){
    const b=toolButton(id);
    if(id==='wake'&&!onlineDevice(d.id)){b.title='当前版本不支持离线唤醒';}
    b.onclick=()=>id==='more'?runPreviewTool('more'):enterDevice(id);actions.append(b);
  }
}
function enterDevice(action){
  const selected=libraryRows.find(row=>row.id===deviceSelection);if(!selected)return;
  const d=representative(libraryRows.filter(row=>sameComputer(selected,row)));deviceSelection=d.id;
  if(!liveDevice(d.id)&&pc&&!confirm('结束当前连接并连接这台电脑？'))return;
  tab('home');
  if(liveDevice(d.id)){if(action==='desktop')fullControl(true);else runPreviewTool(action);return;}
  localStorage.lastPC=d.id;start(d,'lan',action);
}
function deviceConnected(peer){
  if(peer===pc&&peer.pendingDeviceTool==='desktop'){peer.pendingDeviceTool=null;fullControl(true);}
}
function deviceToolsReady(peer){
  if(peer!==pc||!peer.pendingDeviceTool)return;
  const action=peer.pendingDeviceTool;peer.pendingDeviceTool=null;runPreviewTool(action);
}
el('devBack').onclick=closeDeviceDetail;
el('devHero').onclick=()=>enterDevice('desktop');
el('devMenu').onclick=()=>{el('devActions').hidden=!el('devActions').hidden;el('devMenu').setAttribute('aria-expanded',String(!el('devActions').hidden));};
el('devForget').onclick=async()=>{
  const id=deviceSelection;
  if(!id||!confirm('忘记这台电脑？下次连接需要重新配对。'))return;
  const selected=libraryRows.find(row=>row.id===id);if(!selected)return;
  const ids=libraryRows.filter(row=>sameComputer(row,selected)).map(row=>row.id);
  if(ids.includes(currentDevice))reset('已断开');
  await dbOp('readwrite',s=>ids.map(key=>s.delete(key)).pop());await renderDevices();
};
setInterval(()=>{if(!document.hidden&&!el('library').hidden)refreshLibrary().catch(()=>{});},8000);
setInterval(()=>{
  if(document.hidden||el('library').hidden)return;
  if(deviceSelection)paintPreview(el('devHero').querySelector('canvas'),deviceSelection);

},750);
async function handleTrustMessage(raw,peer){
  if(guestPeers.has(peer))return;
  const m=JSON.parse(raw);
  if(m.type==='deviceCard' && pc===peer && currentDevice===m.id){await storeCard(m.id,m);return;}
  if(m.type==='revoked'  && m.id===currentDevice){
    await dbOp('readwrite',s=>s.delete(m.id));await renderDevices();return;
  }
  if(m.type!=='trusted' || !/^[0-9a-f]{32}$/.test(m.id) || typeof m.name!=='string' || !Array.isArray(m.hosts))return;
  const key=await crypto.subtle.importKey('raw',decode64(m.key),'AES-GCM',false,['encrypt','decrypt']);
  if(pc!==peer)return;
  const row={id:m.id,name:m.name,hostId:/^[0-9a-f]{32}$/.test(m.hostId)?m.hostId:null,key,hosts:m.hosts,mqtt:m.mqtt,stun:m.stun,cloud:m.cloud===true,seq:0};
  await dbOp('readwrite',s=>s.put(row));
  localStorage.lastPC=m.id;currentDevice=m.id;send({type:'deviceCard'});
  await renderDevices();status('已记住 '+m.name+'，下次打开将自动连接');
}
async function nextSequence(id){
  const db=await dbReady;
  return new Promise((resolve,reject)=>{
    let seq;
    const tx=db.transaction('devices','readwrite'), store=tx.objectStore('devices'), req=store.get(id);
    req.onsuccess=()=>{const row=req.result;if(!row){tx.abort();return;}seq=++row.seq;store.put(row);};
    tx.oncomplete=()=>resolve(seq);tx.onerror=tx.onabort=()=>reject(Error('设备授权不存在'));
  });
}
async function requestFor(d,offer){
  const seq=await nextSequence(d.id), iv=crypto.getRandomValues(new Uint8Array(12));
  const plain=encoder.encode(JSON.stringify({seq,time:Date.now()/1000,offer}));
  const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(d.id+'/in')},d.key,plain);
  const body=new Uint8Array(12+cipher.byteLength);body.set(iv);body.set(new Uint8Array(cipher),12);
  return {seq,text:JSON.stringify({id:d.id,body:encode64(body)})};
}
async function readReply(d,seq,raw){
  const m=JSON.parse(raw);if(m.id!==d.id)throw Error('答复设备不匹配');
  const b=decode64(m.body);
  const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12),additionalData:encoder.encode(d.id+'/out')},d.key,b.slice(12));
  const r=JSON.parse(decoder.decode(plain));if(r.seq!==seq)throw Error('旧答复');
  return r.answer;
}
const localCalls=new Map();
function localResult(id,data){const cb=localCalls.get(id);if(cb)cb(data);}
function localExchange(d,request){
  return new Promise(resolve=>{
    const call=randomId();
    const done=data=>{clearTimeout(timer);localCalls.delete(call);resolve(data);};
    const timer=setTimeout(()=>done(''),d.qr?125000:22000);
    localCalls.set(call,done);
    Near.exchange(call,d.id,JSON.stringify(d.hosts),request);
  });
}
function cloudExchange(d,request,peer,read=null,timeout=24000){
  return new Promise((resolve,reject)=>{
    const client=new Paho.Client(d.mqtt || 'wss://broker.emqx.io:8084/mqtt','ns'+randomId().slice(0,20));
    const topic='nearscreen/1/'+d.id;
    let ended=false;
    function finish(value,error){
      if(ended)return;ended=true;clearTimeout(timer);clearInterval(cancel);
      try{client.disconnect();}catch{}
      if(error)reject(Error(error));else resolve(value);
    }
    const timer=setTimeout(()=>finish(null,'未收到电脑答复，请检查电脑端是否运行及设备授权'),timeout);
    const cancel=setInterval(()=>{if(pc!==peer)finish(null,'已取消');},300);
    client.onConnectionLost=()=>finish(null,'跨网配对服务已断开');
    client.onMessageArrived=async m=>{
      if(m.retained || m.payloadBytes.length>65536)return;
      try{const answer=read?await read(m.payloadString):await readReply(d,request.seq,m.payloadString);finish(answer);}catch{}
    };
    client.connect({timeout:8,mqttVersion:4,useSSL:true,onFailure:()=>finish(null,'无法连接跨网配对服务'),
      onSuccess:()=>client.subscribe(topic+'/out',{qos:1,onSuccess:()=>{
        if(pc!==peer){finish(null,'已取消');return;}
        client.send(topic+'/in',request.text,1,false);
      }})});
  });
}
async function trustedAnswer(d,offer,peer,phase){
  if(phase!=='p2p' && window.Near){
    const request=await requestFor(d,offer);
    if(pc!==peer)throw Error('已取消');
    const raw=await localExchange(d,request.text);
    if(pc!==peer)throw Error('已取消');
    if(raw)return readReply(d,request.seq,raw);
  }
  if(phase==='lan')return null;
  if(!d.cloud || !offer.stun)throw Error('此设备仅允许局域网重连');
  return cloudExchange(d,await requestFor(d,offer),peer);
}
let suspendAutoReconnect=false;
async function resumeTrusted(){
  if(suspendAutoReconnect)return;
  if(document.hidden || pc || !el("scanner").hidden)return;
  const rows=await renderDevices();
  const last=rows.find(r=>r.id===localStorage.lastPC) || (rows.length===1 && rows[0]);
  if(last && !pc && !document.hidden && !suspendAutoReconnect)start(last);
}
function onVisible(){resumeTrusted().catch(()=>status('可信设备存储不可用，可手动配对'));}
document.addEventListener('visibilitychange',onVisible);
onVisible();
