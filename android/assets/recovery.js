'use strict';
// Only saved devices may retry. Every new peer authenticates with a fresh sequence and ICE credentials.
let recovery=null;
let connectionState='idle';
const banner=el('recovery');
const reconnectSwitch=el('autoReconnect');
reconnectSwitch.checked=localStorage.autoReconnect!=='off';
reconnectSwitch.onchange=()=>{
  localStorage.autoReconnect=reconnectSwitch.checked?'on':'off';
  if(reconnectSwitch.checked){
    // A deliberate disconnect still requires the next connection to be manual.
    suspendAutoReconnect=localStorage.resumePaused==='1';
    return;
  }
  if(recovery || pc?.autoConnecting){
    cancelRecovery();
    if(pc?.autoConnecting)reset('已取消自动重连');
    else status('已取消自动重连');
  }
};
function recoveryText(text,failed=false){
  banner.hidden=false;
  el('recoveryText').textContent=text;
  el('retryNow').hidden=!failed;
}
function cancelRecovery(){
  if(recovery)clearTimeout(recovery.timer);
  recovery=null;
  suspendAutoReconnect=true;
  banner.hidden=true;
  connectionState='stopped';
}
function disconnectUser(reason='已断开'){
  if(pc?.features?.includes('resume'))nsSend('end');
  cancelRecovery();
  localStorage.resumePaused='1';
  reset(reason);
}
function scheduleRecovery(reason){
  const state=recovery;
  if(!state)return;
  clearTimeout(state.timer);
  if(state.tries>=6){
    connectionState='failed';
    recoveryText('重连未成功，请检查电脑端、网络和设备授权。',true);
    return;
  }
  const seconds=Math.min(16,2**state.tries);
  connectionState='offline';
  recoveryText(document.hidden?'等待返回前台':reason+' · '+seconds+' 秒后重试');
  if(!document.hidden)state.timer=setTimeout(retryConnection,seconds*1000);
}
async function retryConnection(){
  const state=recovery;
  if(!reconnectSwitch.checked||!state||document.hidden||pc||state.busy)return;
  clearTimeout(state.timer);state.busy=true;
  try{
    const row=await dbOp('readonly',s=>s.get(state.id));
    if(recovery!==state||pc)return;
    if(!row?.key){cancelRecovery();status('授权已失效，请重新扫码');return;}
    if(preferUsb&&usbAttached){cancelRecovery();offerUsb();return;}
    connectionState='retrying';
    recoveryText('正在重新连接 · '+(++state.tries)+'/6');
    await start(row,'lan',null,true);
  }catch{if(recovery===state)scheduleRecovery('暂时无法读取设备');}
  finally{state.busy=false;}
}
function lostPeer(peer,message){
  if(!peer||pc!==peer)return;
  banner.hidden=true;
  const trusted=peer.savedId;
  if(reconnectSwitch.checked && !recovery && trusted && !peer.ended && !suspendAutoReconnect && !guestPeers.has(peer)){
    recovery={id:trusted,tries:0,full:inFull(),display:peer.displayId,audio:audioOn,
      pointer:pointerMode,buttons:showButtons,view:viewOnly,tablet:tabletMode,virtual:virtualMouse,
      clip:el('sessionClip').value,quality:el('quality').value,fps:el('fps').value};
  }
  reset(message);
  if(recovery)scheduleRecovery('网络连接中断');
  else {connectionState='failed';suspendAutoReconnect=true;}
}
function restorePreferences(peer){
  if(!peer.resume)return;
  const state=peer.resume;peer.resume=null;
  if(state.display&&peer.displays?.some(d=>d.id===state.display)&&state.display!==peer.displayId)
    nsSend('display',{id:state.display});
  if(state.audio){el('soundOut').muted=false;el('soundOut').play().catch(()=>{});send({type:'audioToggle',enabled:true});}
}
function peerOpened(peer){
  peer.autoConnecting=false;
  clearTimeout(recovery?.timer);
  const state=recovery;
  recovery=null;banner.hidden=true;connectionState='connected';
  if(!state||state.id!==peer.savedId)return;
  peer.resume=state;
  pointerMode=state.pointer;showButtons=state.buttons;viewOnly=state.view;
  tabletMode=state.tablet;virtualMouse=state.virtual;
  el('quality').value=state.quality;el('fps').value=state.fps;
  requestSettings(true);
  if(state.full)fullControl(true);
  syncOverlay();
}
function networkRecovered(){
  if(document.hidden){
    if(pc?.features?.includes('resume'))nsSend('release');
    return;
  }
  if(recovery&&!pc&&connectionState!=='failed')retryConnection();
  else if(pc && !pc.usb && pc.connectionState==='disconnected')nsSend('ping');
}
window.addEventListener('online',networkRecovered);
document.addEventListener('visibilitychange',networkRecovered);
el('cancelReconnect').onclick=()=>disconnectUser('已取消重连');
el('retryNow').onclick=()=>{if(recovery){recovery.tries=0;retryConnection();}};
function heartbeat(peer){
  if(peer.usb||peer.heartbeat)return;
  peer.lastPong=performance.now();
  let lastFrames=-1,stalls=0;
  peer.heartbeat=setInterval(async()=>{
    if(peer!==pc||document.hidden)return;
    if(performance.now()-peer.lastPong>14000){lostPeer(peer,'连接无响应');return;}
    nsSend('ping');
    if(peer.nativeHdr){stalls=0;lastFrames=-1;return;}
    try{
      const stats=await peer.getStats();
      if(peer!==pc)return;
      stats.forEach(s=>{
        if(s.type!=='inbound-rtp'||s.kind!=='video')return;
        const frames=s.framesDecoded||0;
        stalls=frames===lastFrames?stalls+1:0;lastFrames=frames;
        if(stalls===1)nsSend('keyframe');
        if(stalls===2){
          const mime=stats.get(s.codecId)?.mimeType?.toLowerCase();
          const codec={'video/h264':'h264','video/h265':'hevc','video/av1':'av1'}[mime];
          if(codec)nsSend('videoError',{codec});
        }
        if(stalls>=5)lostPeer(peer,'视频接收中断');
      });
    }catch{}
  },2400);
}

