'use strict';
let micSession=null,micPending=false,micGeneration=0;
const voiceOptions={gain:100,noiseSuppression:true,echoCancellation:true,autoGainControl:true};
const micBadge=document.createElement('button');
micBadge.id='liveVoice';
micBadge.hidden=true;
micBadge.onclick=()=>stopMic();
document.body.append(micBadge);
function voiceMeter(){
  if(!micSession)return;
  const {meter,buffer,muted}=micSession;
  meter.getFloatTimeDomainData(buffer);
  let peak=0;
  if(!muted)for(const v of buffer)peak=Math.max(peak,Math.abs(v));
  const n=Math.min(100,Math.round(peak*100));
  if(el('micLevel'))el('micLevel').value=n;
  micBadge.textContent=muted?'麦克风已静音 · 关闭':'麦克风 '+n+'% · 关闭';
}
function stopMic(){
  ++micGeneration;micPending=false;
  const old=micSession;micSession=null;
  micBadge.hidden=true;
  if(!old)return;
  clearInterval(old.interval);
  old.stream.getTracks().forEach(t=>t.stop());
  old.dest.stream.getTracks().forEach(t=>t.stop());
  old.context.close().catch(()=>{});
  old.peer.voice.sender.replaceTrack(null).catch(()=>{});
  if(pc===old.peer)nsSend('mic',{action:'stop'});
  if(pageName==='远程麦克风')updateOptions();
}
async function startMic(){
  const peer=pc;
  if(!peer?.mic?.allowed||!peer.voice||micSession||micPending||document.hidden)return;
  const generation=++micGeneration;
  micPending=true;
  let stream,context;
  try{
    Near.expectMic();
    const {gain,...processing}=voiceOptions;
    stream=await navigator.mediaDevices.getUserMedia({video:false,audio:{
      sampleRate:{ideal:48000},channelCount:1,...processing}});
    if(peer!==pc||document.hidden||generation!==micGeneration||!peer.mic.allowed)throw Error();
    context=new AudioContext({sampleRate:48000,latencyHint:'interactive'});
    await context.resume();
    if(generation!==micGeneration||pc!==peer||document.hidden)throw Error();
    const volume=context.createGain(),meter=context.createAnalyser(),dest=context.createMediaStreamDestination();
    dest.channelCount=1;volume.gain.value=gain/100;
    meter.fftSize=512;
    context.createMediaStreamSource(stream).connect(volume).connect(meter).connect(dest);
    const source=stream.getAudioTracks()[0];
    source.onended=()=>{if(generation===micGeneration)stopMic();};
    micSession={volume,meter,dest,stream,context,peer,muted:false,buffer:new Float32Array(512)};
    micBadge.hidden=false;
    micSession.interval=setInterval(voiceMeter,120);voiceMeter();
    await peer.voice.sender.replaceTrack(dest.stream.getAudioTracks()[0]);
    if(pc!==peer||generation!==micGeneration)return;
    nsSend('mic',{action:'start'});
    updateOptions();
  }catch(e){
    stream?.getTracks().forEach(t=>t.stop());
    if(generation===micGeneration){
      if(micSession)stopMic();
      else context?.close().catch(()=>{});
      notice(e.name==='NotAllowedError'?'未获得手机麦克风权限':'无法启动麦克风，请检查权限或连接');
    }
  }finally{if(generation===micGeneration)micPending=false;}
}
function micStatus(){
  const m=pc?.mic;
  if(!m?.allowed)return '需在连接前打开电脑「安全 → 允许手机发送麦克风音频」';
  const device=m.device?'输入设备 · '+m.device:'没有可用虚拟音频线，仅诊断电平，不外放';
  return (m.enabled?(m.muted?'已静音':'接收 '+m.level+'%')+' · ':'')+device;
}
function micPage(body){
  row(body,micStatus()).id='micStatus';
  switchRow(body,'手机麦克风',()=>micSession?stopMic():startMic(),!!micSession,!pc?.mic?.allowed);
  const meter=document.createElement('progress');
  meter.id='micLevel';meter.max=100;meter.value=0;body.append(meter);
  switchRow(body,'静音',()=>{
    const m=micSession;if(!m)return;
    m.muted=!m.muted;
    for(const t of [m.dest.stream.getAudioTracks()[0],m.stream.getAudioTracks()[0]])t.enabled=!m.muted;
    nsSend('mic',{action:'mute',muted:m.muted});voiceMeter();updateOptions();
  },!!micSession?.muted,!micSession);
  const volume=document.createElement('input'),label=row(body,'增益 '+voiceOptions.gain+'%');
  volume.type='range';volume.min=0;volume.max=200;volume.value=voiceOptions.gain;
  volume.setAttribute('aria-label','麦克风增益');
  volume.oninput=()=>{
    voiceOptions.gain=+volume.value;label.textContent='增益 '+volume.value+'%';
    if(micSession)micSession.volume.gain.setTargetAtTime(+volume.value/100,micSession.context.currentTime,.015);
  };
  body.append(volume);
  const supported=navigator.mediaDevices?.getSupportedConstraints?.()||{};
  for(const [key,name] of [['noiseSuppression','降噪'],['echoCancellation','回声消除'],['autoGainControl','自动增益']]){
    switchRow(body,name,async()=>{
      const wanted=!voiceOptions[key];
      try{
        if(micSession){
          const source=micSession.stream.getAudioTracks()[0],{gain,...options}=voiceOptions;
          await source.applyConstraints({...options,[key]:{exact:wanted}});
          if(source.getSettings()[key]!==wanted)throw Error();
        }
        voiceOptions[key]=wanted;updateOptions();
      }catch{notice('当前音频设备无法应用此选项');}
    },voiceOptions[key],!supported[key]);
  }
  row(body,'仅限前台使用 · Opus 单声道语音 · 最高 48 kHz');
}
function privacyPage(body){
  const p=pc?.privacy,d=pc?.displays?.find(x=>x.id===pc.displayId);
  row(body,(d?.name||'当前显示器')+' · '+(d?d.width+' × '+d.height:''));
  row(body,p?.active?'本地隐私屏幕已开启':p?.pending?'正在验证远端画面…':p?.reason||'已授权 · 当前关闭');
  switchRow(body,'隐私屏幕',()=>nsSend('privacy',{enabled:!p?.active}),!!p?.active,!p?.allowed||p.pending);
  button(body,'恢复本地显示',()=>nsSend('privacy',{enabled:false}),undefined,!p?.active&&!p?.pending);
  row(body,'电脑始终显示共享提示。Ctrl + Alt + F10 可随时恢复，15 分钟后自动恢复。');
}
function advancedState(peer,m){
  if(m.mic){
    const changed=peer.mic?.allowed!==m.mic.allowed;
    peer.mic=m.mic;
    if(!m.mic.allowed&&(micPending||micSession))stopMic();
    if(changed&&pageName==='远程麦克风')updateOptions();
    if(el('micStatus'))el('micStatus').textContent=micStatus();
  }
  if(m.privacy){
    const changed=JSON.stringify(peer.privacy)!==JSON.stringify(m.privacy);
    peer.privacy=m.privacy;
    if(changed&&pageName==='隐私屏幕')updateOptions();
  }
  window.onColorState?.(peer,m);
}
function endAdvanced(peer){stopMic();window.closeHdr?.(peer);}
document.addEventListener('visibilitychange',()=>{if(document.hidden&&!micPending)stopMic();});
window.addEventListener('pagehide',stopMic);


const rangeMode=el('rangeMode');
rangeMode.value=localStorage.rangeMode||'auto';
rangeMode.onchange=()=>{localStorage.rangeMode=rangeMode.value;refreshHdr(true);};
let colorToken=0;
function rangePicker(body){
  if(!pc?.features?.includes('hdr')){row(body,'本次会话仅支持 SDR');return;}
  const pick=rangeMode.cloneNode(true),wrap=document.createElement('label');
  pick.removeAttribute('id');pick.value=rangeMode.value;
  pick.onchange=()=>{rangeMode.value=pick.value;rangeMode.onchange();};
  wrap.textContent='动态范围';wrap.append(pick);body.append(wrap);
  row(body,colorLabel(pc)).id='colorLabel';
}
function colorLabel(peer){
  const h=peer.hdr;
  if(!h?.source?.active)return 'SDR · 8 bit · 电脑系统 HDR 未开启';
  if(peer.nativeHdr&&h.mode==='PQ')return 'HDR · BT.2020 PQ · 10 bit · '+h.encoder+' · '+peer.nativeHdr.name+(h.ackMs?' · 呈现确认 '+h.ackMs+' ms':'');
  if(h.reason)return 'SDR · '+h.reason;
  if(h.mode==='mapped')return 'SDR · BT.709 8 bit · 色调映射';
  return 'SDR · 8 bit · 正在检查 HDR 链路';
}
function hideHdr(peer){
  if(!peer)return;
  if(peer.nativeHdr||peer.hdrToken){
    peer.nativeHdr=null;peer.hdrToken=null;
    document.documentElement.classList.remove('nativeHDR');
    HdrOutput.stop();layoutRail();syncOverlay();
  }
}
function closeHdr(peer){
  if(!peer)return;
  hideHdr(peer);
  const wire=peer.colorWire;peer.colorWire=null;
  wire?.close();
}
function colorFailed(peer){
  if(peer!==pc)return;
  peer.hdrFailed=true;
  hideHdr(peer);nsSend('hdrError');
  el('extensionState').textContent='HDR 输出失败，已请求 SDR 色调映射';
}
function refreshHdr(retry=false){
  const peer=pc;
  if(!peer?.features?.includes('hdr')||!window.HdrOutput||!peer.hdr)return;
  if(retry)peer.hdrFailed=false;
  const h=peer.hdr;
  const full=inFull()&&!document.hidden&&h.source?.active&&h.policy!=='sdr'&&rangeMode.value!=='sdr'&&h.capture;
  if(!full||peer.hdrFailed){
    hideHdr(peer);
    nsSend('hdr',{mode:rangeMode.value,full:false});return;
  }
  peer.colorCaps=JSON.parse(HdrOutput.capabilities());
  if(!peer.colorCaps.pq||!Object.keys(peer.colorCaps.modes||{}).length){colorFailed(peer);return;}
  if(peer.hdrToken&&peer.colorWire?.readyState==='connecting')return;
  if(peer.hdrToken){sendRange(peer);return;}
  peer.hdrToken=++colorToken;
  HdrOutput.start(peer.hdrToken);
}
function sendRange(peer){
  if(peer!==pc||!peer.hdrToken||(!peer.usb&&peer.colorWire?.readyState!=='open'))return;
  nsSend('hdr',{mode:rangeMode.value,full:true,pq:peer.colorCaps.modes,hlg:peer.colorCaps.hlg});
}
function hdrEvent(token,kind,epoch,n,w,h,name){
  const peer=pc;
  if(!peer||peer.hdrToken!==token)return;
  if(kind==='ready'){
    if(peer.usb||peer.colorWire){sendRange(peer);return;}
    const ch=peer.colorWire=peer.createDataChannel('hdr-v1',{ordered:true,priority:'high'});
    ch.binaryType='arraybuffer';
    ch.onopen=()=>sendRange(peer);
    ch.onclose=()=>{if(pc===peer&&peer.colorWire===ch){peer.colorWire=null;colorFailed(peer);}};
    ch.onmessage=e=>{
      if(peer!==pc||!peer.hdrToken||peer.colorWire!==ch)return;
      if(!(e.data instanceof ArrayBuffer)||e.data.byteLength>24606||
         !HdrOutput.block(peer.hdrToken,encode64(new Uint8Array(e.data))))colorFailed(peer);
    };
  }else if(kind==='failed')colorFailed(peer);
  else if(kind==='frame'){
    nsSend('hdrAck',{epoch,frame:n});
    const now=performance.now();
    if(peer.nativeHdr?.epoch!==epoch||peer.nativeHdr?.w!==w||peer.nativeHdr?.h!==h){
      peer.nativeHdr={w,h,name,epoch,at:now,n};
      document.documentElement.classList.add('nativeHDR');
      nsSend('decoder',{name});
      layoutRail();syncOverlay();
    }
    const s=peer.nativeHdr;
    if(now-s.at>=1000){
      el('received').textContent='HDR · '+w+'×'+h+' · '+Math.round(1000*(n-s.n)/(now-s.at))+' fps · '+name;
      s.at=now;s.n=n;
    }
  }
}
function onColorState(peer,m){
  if(!m.hdr)return;
  const changed=peer.hdr?.source?.active!==m.hdr.source?.active||peer.hdr?.policy!==m.hdr.policy;
  peer.hdr=m.hdr;
  if(changed)refreshHdr(true);
  if(peer.nativeHdr && (!m.hdr.source?.active||m.hdr.policy==='sdr'||m.hdr.reason||rangeMode.value==='sdr'))hideHdr(peer);
  if(el('colorLabel'))el('colorLabel').textContent=colorLabel(peer);
  if(m.hdr.source?.active||changed)el('extensionState').textContent=colorLabel(peer);
}
document.addEventListener('visibilitychange',()=>refreshHdr(!document.hidden));
