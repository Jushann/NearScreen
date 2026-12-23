'use strict';
const randomTag=()=>Array.from(crypto.getRandomValues(new Uint8Array(12)),v=>v.toString(16).padStart(2,'0')).join('');
const clipDefault=el('clipboardMode'),clipSession=el('sessionClip');
clipDefault.value=localStorage.clipboardMode||'off';
clipSession.innerHTML=clipDefault.innerHTML;
let syncToken='',lastClip='',clipAt=0,recentClips=new Set();
function stopSharing(){
  syncToken=lastClip='';clipAt=0;recentClips.clear();
  window.TextSync?.enable('',false);
}
function requestClip(){
  stopSharing();
  if(!pc?.features?.includes('clipboard')||!window.TextSync)return;
  pc.outbound=pc.inbound=false;
  nsSend('policy',{clipboard:clipSession.value});
}
function syncPolicies(){
  el('sessionExtras').hidden=!window.TextSync||!pc.features.includes('clipboard');
  clipSession.value=guestPeers.has(pc)||!pc.savedId&& !pc.resume?'off':pc.resume?.clip||clipDefault.value;
  requestClip();
}
clipDefault.onchange=()=>{
  localStorage.clipboardMode=clipDefault.value;
  if(pc&&!guestPeers.has(pc)){clipSession.value=clipDefault.value;requestClip();}
};
clipSession.onchange=requestClip;
el('clipSend').onclick=()=>window.TextSync?.send();
function onClipboardMessage(m){
  if(!pc?.features?.includes('clipboard'))return;
  const note=el('clipState');
  if(m.op==='policy'){
    pc.files=!!m.files;
    window.filePolicyChanged?.();
    pc.outbound=m.send&&['both','send'].includes(clipSession.value);
    pc.inbound=m.receive&&['both','receive'].includes(clipSession.value);
    syncToken=randomTag();
    window.TextSync?.enable(syncToken,pc.outbound);
    note.textContent=pc.outbound?(pc.inbound?'前台双向同步':'手机仅发送'):pc.inbound?'手机仅接收':
      clipSession.value==='off'?'已关闭':'请在电脑「安全」页允许对应方向';
    el('clipSend').hidden=!pc.outbound;
  }else if(m.op==='clipAck'){
    note.textContent=({OK:'文本已同步到电脑',DUPLICATE:'内容未变化',BUSY:'电脑剪贴板忙，请重试'})[m.status]||'电脑未接受文本';
  }else if(m.op==='clip'&&pc.inbound&&m.source==='host'&&m.mime==='text/plain'&&/^[0-9a-f]{24}$/.test(m.id)){
    if(typeof m.text!=='string'||!m.text||m.text.includes('\0')||m.size>8192||encoder.encode(m.text).length!==m.size)return;
    if(recentClips.has(m.id)||m.text===lastClip){nsSend('clipAck',{id:m.id,status:'DUPLICATE'});return;}
    const now=Date.now();
    if(document.hidden||now-clipAt<350){nsSend('clipAck',{id:m.id,status:'BUSY'});return;}
    recentClips.add(m.id);
    if(recentClips.size>64)recentClips.delete(recentClips.values().next().value);
    lastClip=m.text;clipAt=now;
    TextSync.put(syncToken,m.id,m.text);
  }
}
function clipResult(token,id,ok){
  if(token!==syncToken||!pc?.inbound)return;
  if(!ok)lastClip='';
  nsSend('clipAck',{id,status:ok?'OK':'DENIED'});
  el('clipState').textContent=ok?'已接收电脑文本':'请在前台接收文本';
}
function clipChanged(token,text,manual){
  if(token!==syncToken||!pc?.outbound||document.hidden)return;
  if(!text||text.includes('\0')){
    if(manual)el('clipState').textContent='没有可发送的普通文本（上限 8 KiB）';
    return;
  }
  if(!manual&&(lastClip===text||Date.now()-clipAt<350))return;
  lastClip=text;clipAt=Date.now();
  nsSend('clip',{id:randomTag(),mime:'text/plain',size:encoder.encode(text).length,source:'controller',text});
}
