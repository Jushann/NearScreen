'use strict';
// Versioned application messages are only exchanged after the control channel opens.
const nsVersion=2;
const codecLabels={auto:'自动',h264:'H.264',hevc:'HEVC',av1:'AV1',vp8:'VP8'};
const decoderCaps=JSON.parse(window.Near?.videoDecoders?.() || '{}');
const featureOffer=()=>({v:nsVersion,codec:el('videoCodec').value,decode:decoderCaps});
function nsSend(op,fields={}){
  if(channel?.readyState==='open')send({type:'ns',v:nsVersion,op,...fields});
}
function initFeatures(peer){
  peer.features=[];
  peer.probe=setTimeout(()=>{
    if(pc===peer && !peer.features.length)el('extensionState').textContent='电脑端使用兼容模式，升级电脑端后可使用新功能。';
  },4500);
  if(!peer.usb){
    const features=['display','codec','resume'];
    if(window.Near?.expectMic)features.push('mic');
    features.push('privacy');if(window.HdrOutput)features.push('hdr');
    if(window.TextSync)features.push('clipboard');
    if(window.Documents)features.push('file');
    nsSend('hello',{features});
  }
}
function endFeatures(peer){
  clearTimeout(peer?.probe);
  clearInterval(peer?.heartbeat);
  el('extensionState').textContent='';
  el('sessionExtras').hidden=true;
  window.endAdvanced?.(peer);
  window.stopSharing?.();
  window.endTransfers?.(peer);
}
function featureMessage(m,peer){
  if(peer!==pc || m.v!==nsVersion)return;
  if(m.op==='hello'){
    clearTimeout(peer.probe);
    if(!Array.isArray(m.features))return;
    peer.features=m.features;heartbeat(peer);
    el('sessionExtras').hidden=false;
    el('extensionState').textContent='';
    peer.displays=m.displays;peer.displayId=m.selected;
    peer.allowed=m.clipboard;
    peer.files=m.files;
    peer.encoder=m.encoder;
    window.advancedState?.(peer,m);
    window.syncPolicies?.();
    window.restoreTransfers?.(peer);
    if(peer.features.includes('file')&&!el('filePanel').hidden){
      el('filePanel').hidden=true;
      if(peer.files&&window.Documents)el('streamFiles').hidden=false;
    }
    window.restorePreferences?.(peer);
    updateOptions();
  }else if(m.op==='advanced'){advancedState(peer,m);
  }else if(m.op==='video'){
    peer.encoder=m.encoder;
    peer.videoName=m.codec;
    el('extensionState').textContent='编码 '+m.encoder+' · '+(m.reason||'已协商')+(peer.hdr?' · '+colorLabel(peer):'')+
      (m.decoderLimit?' · 解码能力上限 '+m.decoderLimit+' fps':'');
  }else if(m.op==='display'){
    peer.displays=m.displays;peer.displayId=m.selected;cursorX=cursorY=.5;syncOverlay();
    if(pageName==='屏幕')updateOptions();
  }else if(m.op==='end'){
    peer.ended=true;localStorage.resumePaused='1';cancelRecovery();reset(m.reason==='revoked'?'设备授权已撤销':'电脑已停止共享');
  }else if(m.op==='error'){
    el('extensionState').textContent=m.message||m.code;
    if(inFull())notice(m.message||m.code);
  }else if(m.op==='pong'){
    peer.lastPong=performance.now();
  }else if(m.op==='clip'||m.op==='policy'||m.op==='clipAck')window.onClipboardMessage?.(m);
}
function codecPicker(body){
  if(!pc?.features?.includes('codec')){row(body,'当前电脑端使用兼容编码。');return;}
  const wrap=document.createElement('label');wrap.textContent='首选编码';
  const pick=el('videoCodec').cloneNode(true);pick.removeAttribute('id');pick.value=el('videoCodec').value;
  pick.onchange=()=>{el('videoCodec').value=pick.value;selectCodec();};
  wrap.append(pick);body.append(wrap);
  row(body,el('extensionState').textContent);
}
function selectCodec(){
  const codec=el('videoCodec').value;
  localStorage.videoCodec=codec;
  if(pc?.features?.includes('codec')){nsSend('codec',{codec});if(inFull())window.refreshHdr?.(true);}
  else if(pc)el('extensionState').textContent='本次连接使用兼容编码。';
}
el('videoCodec').value=localStorage.videoCodec||'auto';
el('videoCodec').onchange=selectCodec;
function videoSample(s,stats){
  const codec=stats.get(s.codecId)?.mimeType?.split('/')[1]||'';
  const kind=({'H264':'h264','H265':'hevc','AV1':'av1'})[codec.toUpperCase()];
  const candidate=decoderCaps[kind]?.decoder;
  const info=s.decoderImplementation || (s.powerEfficientDecoder?'硬件加速':
      candidate?'N/A · 硬解候选 '+candidate:'N/A');
  if(pc?.features?.includes('codec') && pc.decoder!==info){
    pc.decoder=info;nsSend('decoder',{name:info});
  }
  const delay=s.framesDecoded>0?Math.round(s.totalDecodeTime*1000/s.framesDecoded):null;
  return ' · '+codec+' · 解码 '+info+(Number.isFinite(delay)?' · '+delay+' ms':'');
}

