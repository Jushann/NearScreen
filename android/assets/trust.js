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
  if(ids.includes(currentDevice)||ids.includes(recovery?.id))disconnectUser();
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
    peer.ended=true;cancelRecovery();
    await dbOp('readwrite',s=>s.delete(m.id));await renderDevices();return;
  }
  if(m.type!=='trusted' || !/^[0-9a-f]{32}$/.test(m.id) || typeof m.name!=='string' || !Array.isArray(m.hosts))return;
  const key=await crypto.subtle.importKey('raw',decode64(m.key),'AES-GCM',false,['encrypt','decrypt']);
  if(pc!==peer)return;
  const row={id:m.id,name:m.name,hostId:/^[0-9a-f]{32}$/.test(m.hostId)?m.hostId:null,key,hosts:m.hosts,mqtt:m.mqtt,stun:m.stun,cloud:m.cloud===true,seq:0};
  await dbOp('readwrite',s=>s.put(row));
  if(pc!==peer)return;peer.savedId=m.id;localStorage.lastPC=m.id;currentDevice=m.id;
  if(peer.features?.includes('clipboard'))syncPolicies();
  send({type:'deviceCard'});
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
let suspendAutoReconnect=localStorage.resumePaused==='1';
const usbAvailable=typeof window.Near?.usbControl==='function';
let preferUsb=usbAvailable && Near.prefersUsb();
let usbAttached=usbAvailable && Near.usbCableConnected();
let usbCode='', usbWaiting=false;
function refreshUsbChoice(){
  el('preferUsb').checked=preferUsb;
  el('preferUsb').disabled=!usbAvailable;
  el('usbChoice').hidden=!preferUsb || !usbAttached || !!pc;
  el('usbHint').textContent=usbCode?'USB 连接码　'+usbCode+'　·　在电脑端允许本次控制':'已检测到 USB 数据线';
}
function offerUsb(){
  if(!preferUsb || !usbAttached || document.hidden || pc || !el('scanner').hidden)return false;
  if(!usbWaiting){usbWaiting=true;Near.usbControl();}
  refreshUsbChoice();return true;
}
function stopUsb(){
  usbWaiting=false;usbCode='';Near.usbClose();refreshUsbChoice();
}
// One USB response carries length-prefixed Annex B access units throughout the session.
async function usbVideo(peer){
  if(!window.VideoDecoder || !window.MediaStreamTrackGenerator){peer.jpegReason='WebView 不支持视频轨道';return;}
  const tags=['avc1.420034','hvc1.1.6.L153.B0','av01.0.12M.08'],names=['h264','hevc','av1'];
  const config={codec:tags[0],optimizeForLatency:true,hardwareAcceleration:'prefer-hardware'};
  let format=-1, generation=0;
  let decoder,writer,track,watchdog;
  const abort=new AbortController();
  function fallback(error){
    if(pc!==peer || abort.signal.aborted)return;
    peer.jpegReason=error?.name || '解码失败';
    Near.usbSend(peer.code,JSON.stringify({type:'usbJpeg'}));
    abort.abort();
  }
  try{
    if(pc!==peer)return;
    if(!(await VideoDecoder.isConfigSupported(config)).supported){peer.jpegReason='缺少 H.264 硬解';return;}
    if(pc!==peer)return;
    track=new MediaStreamTrackGenerator({kind:'video'});
    track.contentHint="motion";
    writer=track.writable.getWriter();
    peer.abortVideo=()=>abort.abort();
    let credits=0,frames=0,lastShown=null,previous=performance.now(),lastOutput=0,firstInput=0;
    const video=el('screen');
    watchdog=setInterval(()=>{
      if(peer.nativeHdr){lastOutput=performance.now();return;}
      if(firstInput && performance.now()-(lastOutput || firstInput)>3500)fallback();
    },1000);
    function rebuild(id){
      const epoch=++generation;
      if(decoder && decoder.state!=='closed')decoder.close();
      format=id;firstInput=lastOutput=0;
      decoder=new VideoDecoder({error:error=>{
        if(epoch!==generation || pc!==peer)return;
        if(!format)return fallback(error);
        nsSend('videoError',{codec:names[id]});format=-1;
      },output(frame){
      if(epoch!==generation){frame.close();return;}
      if(pc!==peer || abort.signal.aborted){frame.close();return;}
      lastOutput=performance.now();
      if(peer.avcTrack!==track){
        peer.avcTrack=track;
        video.srcObject=new MediaStream([track]);
        video.play().catch(()=>{});
      }
      const width=frame.displayWidth,height=frame.displayHeight;
      writer.write(frame).then(()=>{
        if(pc===peer && !abort.signal.aborted && ++credits===4){
          credits=0;Near.usbSend(peer.code,'AVC_OK4');
        }
      },fallback);
      frame.close();
      frames++;
      const now=performance.now();
      if(now-previous>=1000){
        const stats=video.getVideoPlaybackQuality();
        const shown=stats.totalVideoFrames-stats.droppedVideoFrames;
        const rate=count=>Math.round(count*1000/(now-previous));
        el('received').textContent='USB '+codecLabels[names[id]]+' · '+width+' × '+height+' · 解码 '+rate(frames)+' fps'+
          (lastShown===null?'':' · 渲染估算 '+rate(shown-lastShown)+' fps');
        frames=0;lastShown=shown;previous=now;
      }
    }});
      decoder.configure({...config,codec:tags[id]});
      const candidate=decoderCaps[names[id]]?.decoder;
      nsSend('decoder',{name:'WebCodecs / '+codecLabels[names[id]]+(candidate?' · 候选 '+candidate:'')});
    }
    const handshake={...featureOffer(),decode:{...decoderCaps}};
    for(let i=0;i<tags.length;i++){
      if(!(await VideoDecoder.isConfigSupported({...config,codec:tags[i]})).supported)delete handshake.decode[names[i]];
    }
    if(pc!==peer)return;
    handshake.features=['display','codec','hdr'];
    nsSend('hello',handshake);
    const response=fetch('/usb/'+peer.code+'/stream',{signal:abort.signal});
    Near.usbSend(peer.code,JSON.stringify({type:'usbAvc'}));
    const reader=(await response).body.getReader();
    let pending=new Uint8Array(0),timestamp=0;
    while(pc===peer && !abort.signal.aborted){
      const {value,done}=await reader.read();
      if(done)break;
      let data=value;
      if(pending.length){data=new Uint8Array(pending.length+value.length);data.set(pending);data.set(value,pending.length);}
      let offset=0;
      while(offset+4<=data.length){
        const length=new DataView(data.buffer,data.byteOffset+offset,4).getUint32(0);
        if(length<2 || length>16777216)throw Error('video packet length');
        if(offset+4+length>data.length)break;
        offset+=4;
        const id=(data[offset]>>1)&3,key=(data[offset]&1)!==0;
        if(id>2)throw Error('未知 USB 视频格式');
        if(id!==format){
          if(!key&&!firstInput)firstInput=performance.now();
          if(!key){Near.usbSend(peer.code,'AVC_OK');offset+=length;continue;}
          rebuild(id);
        }
        timestamp+=Math.round(1000000/(peer.targetFps || 30));
        if(!firstInput)firstInput=performance.now();
        decoder.decode(new EncodedVideoChunk({type:key?'key':'delta',timestamp,
          data:data.subarray(offset+1,offset+length)}));
        offset+=length;
      }
      pending=data.slice(offset);
    }
  }catch(error){fallback(error);}
  finally{
    clearInterval(watchdog);
    if(decoder && decoder.state!=='closed')decoder.close();
    if(writer)writer.abort().catch(()=>{});
    track?.stop();
    if(pc===peer && peer.avcTrack){peer.avcTrack=null;el('screen').srcObject=peer.stream;}
  }
}
window.usbExtension=(code,payload)=>{
  if(pc?.usb && pc.code===code)featureMessage(JSON.parse(payload),pc);
};
window.usbEvent=(kind,code,sequence)=>{
  if(kind==='end'){
    if(code!==usbCode)return;
    if(pc?.usb && pc.code===code){reset('电脑已结束 USB 共享');tab('home');}
    usbCode='';usbWaiting=false;refreshUsbChoice();
    if(preferUsb && usbAttached)setTimeout(offerUsb,350);
    return;
  }
  if(!usbWaiting || !preferUsb || !usbAttached)return;
  if(kind==='ready'){usbCode=code;refreshUsbChoice();return;}
  if(kind==='settings' && pc?.usb && pc.code===code){
    const quality=['360p','720p','1080p','2K'][(sequence>>8)-1], fps=sequence&255;
    if(!quality || fps<30 || fps>240)return;
    clearTimeout(settingsTimer);
    el('applied').textContent='USB 目标 · '+quality+' / '+fps+' FPS';
    if(el('drawerApplied'))el('drawerApplied').textContent=el('applied').textContent;
    pc.targetFps=fps;Near.streamRefreshRate(fps);
    return;
  }
  if(kind!=='frame' || code!==usbCode || (pc && !pc.usb))return;
  if(!pc){
    const surface=document.createElement('canvas');
    const peer={usb:true,code,surface,stream:null,count:0,last:performance.now(),close(){
      clearInterval(this.liveness);this.abortVideo?.();this.stream?.getTracks().forEach(track=>track.stop());stopUsb();
    }};
    peer.liveness=setInterval(()=>{
      if(pc===peer && Near.usbVideoStalled(code)){
        reset('USB 连接已中断');tab('home');
      }
    },1000);
    peer.networkQuality=el('quality').value;peer.networkFps=el('fps').value;
    for(const option of el('quality').options)option.hidden=['4K','native'].includes(option.value);
    el('quality').value=localStorage.usbQuality || (['4K','native'].includes(peer.networkQuality)?'2K':peer.networkQuality);
    el('fps').value=localStorage.usbFps || peer.networkFps;
    pc=peer;
    channel={readyState:'open',send(raw){
      const e=JSON.parse(raw);
      const keys={desktop:['Win','D'],taskView:['Win','Tab'],enter:['','Enter'],esc:['','Esc'],keyboardPanel:['Win+Ctrl','O']};
      if(keys[e.type]){
        const [mods,key]=keys[e.type];raw=JSON.stringify({type:'keyStroke',mods:mods?mods.split('+'):[],key});
      }
      if(inputActions.has(e.type)||e.type==="ns")Near.usbSend(code,raw);
    }};
    el('remote').hidden=false;el('pair').hidden=true;el('stop').hidden=false;
    tab('home');el('sessionTitle').textContent='正在控制桌面';status('已连接 · USB');
    advanced=dragCap=shellTools=keyboardReady=true;renderRail();renderTools();
    el('quality').closest('.streamOpts').hidden=false;
    initFeatures(peer);requestSettings(true);refreshUsbChoice();
  }
  const peer=pc,image=new Image();
  image.onload=()=>{
    if(pc!==peer)return;
    if(peer.avcTrack){peer.abortVideo?.();el('screen').srcObject=peer.stream;}
    const canvas=peer.surface;
    if(canvas.width!==image.width || canvas.height!==image.height){canvas.width=image.width;canvas.height=image.height;}
    canvas.getContext('2d',{alpha:false}).drawImage(image,0,0);
    if(!peer.stream){
      peer.stream=canvas.captureStream();el('screen').srcObject=peer.stream;
      el('screen').play().catch(()=>{});
    }
    const now=performance.now();peer.count++;
    if(now-peer.last>=1000){
      el('received').textContent='USB JPEG'+(peer.jpegReason?'（'+peer.jpegReason+'）':'')+' · '+image.width+' × '+image.height+' / '+Math.round(peer.count*1000/(now-peer.last))+' fps';
      peer.count=0;peer.last=now;
    }
    Near.usbSend(code,'OK');
    if(!peer.triedAvc){peer.triedAvc=true;usbVideo(peer);}
  };
  image.onerror=()=>{if(pc===peer)reset('USB 画面读取失败，请重新连接');};
  image.src='/usb/'+code+'/'+sequence;
};
window.usbCableChanged=connected=>{
  if(usbAttached===connected)return;
  usbAttached=connected;
  if(connected && preferUsb && pc && !pc.usb && channel?.readyState!=='open')reset('正在切换到 USB');
  if(!connected){if(pc?.usb)reset('USB 已断开');else stopUsb();}
  refreshUsbChoice();onVisible();
};
el('preferUsb').onchange=()=>{
  const enabled=el('preferUsb').checked;
  if(enabled && usbAttached && pc && !pc.usb && channel?.readyState==='open' &&
      !confirm('结束当前网络会话并切换到 USB？')){refreshUsbChoice();return;}
  if(!Near.saveUsbPreference(enabled)){refreshUsbChoice();return;}
  preferUsb=enabled;
  if(enabled && usbAttached && pc && !pc.usb)reset('正在切换到 USB');
  if(!enabled){if(pc?.usb)reset('USB 已断开');else stopUsb();}
  refreshUsbChoice();onVisible();
};
refreshUsbChoice();
async function resumeTrusted(){
  if(recovery || offerUsb() || suspendAutoReconnect || !reconnectSwitch.checked)return;
  if(document.hidden || pc || !el("scanner").hidden)return;
  const rows=await renderDevices();
  const last=rows.find(r=>r.id===localStorage.lastPC) || (rows.length===1 && rows[0]);
  if(last && !pc && !document.hidden && !suspendAutoReconnect && reconnectSwitch.checked &&
     !recovery && el('scanner').hidden && !(preferUsb && usbAttached))start(last,'lan',null,false,true);
}
function onVisible(){resumeTrusted().catch(()=>status('可信设备存储不可用，可手动配对'));}
document.addEventListener('visibilitychange',onVisible);
window.addEventListener('DOMContentLoaded',onVisible);
