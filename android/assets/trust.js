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
async function renderDevices(){
  const rows=await dbOp('readonly',s=>s.getAll());
  const list=el('devices');list.replaceChildren();el('saved').hidden=!rows.length; el('empty').hidden=!!rows.length;
  for(const d of rows){
    const row=document.createElement('p'), label=document.createElement('span');
    label.textContent=d.name+' · '+d.id.slice(-6)+' ';
    const join=document.createElement('button');join.textContent='连接';
    join.onclick=()=>{localStorage.lastPC=d.id;start(d);};
    const forget=document.createElement('button');forget.textContent='忘记';
    forget.onclick=async()=>{
      if(currentDevice===d.id)reset('已断开');
      await dbOp('readwrite',s=>s.delete(d.id));await renderDevices();
      status('本机已忘记 '+d.name);
    };
    row.append(label,join,forget);list.append(row);
  }
  return rows;
}
async function handleTrustMessage(raw,peer){
  if(guestPeers.has(peer))return;
  const m=JSON.parse(raw);
  if(m.type==='revoked' && m.id===currentDevice){
    await dbOp('readwrite',s=>s.delete(m.id));await renderDevices();return;
  }
  if(m.type!=='trusted' || !/^[0-9a-f]{32}$/.test(m.id) || typeof m.name!=='string' || !Array.isArray(m.hosts))return;
  const key=await crypto.subtle.importKey('raw',decode64(m.key),'AES-GCM',false,['encrypt','decrypt']);
  if(pc!==peer)return;
  const row={id:m.id,name:m.name,key,hosts:m.hosts,mqtt:m.mqtt,stun:m.stun,cloud:m.cloud===true,seq:0};
  await dbOp('readwrite',s=>s.put(row));
  localStorage.lastPC=m.id;currentDevice=m.id;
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
async function resumeTrusted(){
  if(document.hidden || pc || !el("scanner").hidden)return;
  const rows=await renderDevices();
  const last=rows.find(r=>r.id===localStorage.lastPC) || (rows.length===1 && rows[0]);
  if(last && !pc && !document.hidden)start(last);
}
function onVisible(){resumeTrusted().catch(()=>status('可信设备存储不可用，可手动配对'));}
document.addEventListener('visibilitychange',onVisible);
onVisible();
