'use strict';
// File bytes never enter localStorage. One in-flight block leaves room for control and video.
const FILE_MAX=8*1024**3,BLOCK=32768;
const jobs=[],fileHistory=[],jobNotice=message=>el('jobNotice').textContent=message;
const fileErrors={DENIED:'电脑已禁用文件传输',INVALID:'协议错误',SIZE:'文件大小超限',EXISTS:'文件已存在，请另选名称',
  SPACE:'剩余空间不足',NAME:'文件名不安全或过长',CHANGED:'原文件已改变',CANCELLED:'已取消选择',HASH:'完整性校验失败',
  EXPIRED:'续传记录已过期，请重新选择文件',OFFSET:'续传位置不一致',IO:'读写失败，请检查文件权限',BUSY:'电脑正在选择文件',LIMIT:'任务数量超限'};
let cancelling=null,wire=null,fileOwner=null,currentJob=null,pickID=null,jobTimer,ackTimer,drawAt=0,lastInput=0;
function readable(n){
  const i=n>=1073741824?3:n>=1048576?2:n>=1024?1:0;
  return (n/1024**i).toFixed(i?1:0)+' '+['B','KiB','MiB','GiB'][i];
}
function drawJobs(force=true){
  if(!force&&performance.now()-drawAt<250)return;
  drawAt=performance.now();
  const list=el('jobList');list.replaceChildren();
  for(const j of [...jobs,...fileHistory]){
    const a=document.createElement('article'),info=document.createElement('p');
    a.textContent=(j.file||j.upload?'↑ ':'↓ ')+j.name+' · '+readable(j.size);
    const active=currentJob===j;
    info.textContent=j.status;
    if(!j.finished){
      const bar=document.createElement('progress');
      bar.max=Math.max(1,j.size);bar.value=j.offset;a.append(bar);
      info.textContent+=' · '+readable(j.offset);
      if(j.speed&&active&&!j.paused)info.textContent+=' · '+readable(j.speed)+'/s · 剩余 '+Math.ceil((j.size-j.offset)/j.speed)+' 秒';
    }
    a.append(info);
    function action(label,fn){const b=document.createElement('button');b.textContent=label;b.onclick=fn;a.append(b);}
    if(j.savable){
      if(!j.saving)action('保存到手机',()=>saveJob(j));
    }else if(j.failed){
      action('重试',()=>retryJob(j));
    }else if(!j.finished){
      action(j.paused?'继续':'暂停',()=>{
        j.paused=!j.paused;
        j.status=j.paused?'已暂停':'等待传输';j.started=performance.now();j.base=j.offset;
        if(!j.paused){if(active)advance(j);else pumpJobs();}
        drawJobs();
      });
    }
    if(!j.finished&&!j.saving)action('取消',()=>cancelJob(j));
    list.append(a);
  }
}
function showTransfers(){
  if(!window.Documents){toolStatus('请使用新版 Android 客户端');return;}
  const panel=el('streamFiles');panel.hidden=!panel.hidden;
  if(!panel.hidden){drawJobs();panel.scrollIntoView({block:'nearest'});}
}
function sendFileMeta(op,id,more={}){
  wire.send(JSON.stringify({v:2,op,id,...more}));
}
function authorized(){return pc?.features?.includes('file')&&pc.files&&!viewOnly&&window.Documents;}
function openWire(){
  if(!authorized()){jobNotice('需要授权的加密连接和文件传输权限');return;}
  if(wire?.readyState==='open'){pumpJobs();return;}
  if(wire?.readyState==='connecting')return;
  const ch=wire=pc.createDataChannel('file-v2',{ordered:true,priority:'very-low'});
  ch.binaryType='arraybuffer';
  ch.onopen=()=>{if(wire===ch)pumpJobs();};
  ch.onclose=()=>{
    if(wire!==ch)return;
    wire=null;cancelling=null;
    if(pickID){pickID=null;jobNotice('选择文件中断，请重试');}
    if(currentJob){
      clearTimeout(jobTimer);clearTimeout(ackTimer);
      Object.assign(currentJob,{failed:true,error:'LINK',waiting:false,status:'通道中断，重连后续传'});
      currentJob=null;drawJobs();
    }
  };
  ch.onmessage=e=>{
    if(wire!==ch)return;
    try{fileReply(e.data);}
    catch{if(currentJob)failJob(currentJob,'协议错误');else jobNotice('数据无效');}
  };
}
function pumpJobs(){
  if(!authorized()||currentJob||cancelling)return;
  if(wire?.readyState!=='open'){if(pickID||jobs.some(j=>!j.failed&&!j.savable&&!j.paused))openWire();return;}
  if(pickID){sendFileMeta('pick',pickID);jobNotice('等待电脑选择要发送的文件');return;}
  const j=jobs.find(j=>!j.failed&&!j.savable&&!j.paused);
  if(!j)return;
  currentJob=j;
  if(!Documents.begin(j.id,!j.upload,String(j.size))){failJob(j,'手机缓存空间不足或任务过多');return;}
  j.started=performance.now();j.base=j.offset;j.speed=0;
  j.status=j.upload&&!j.ready?'等待电脑选择保存位置':'正在续传';
  sendFileMeta(j.upload&&!j.ready?'offer':'resume',j.id,{name:j.name,size:j.size});
  j.waiting=true;
  drawJobs();
}
function trackAck(j){
  j.waiting=true;
  clearTimeout(ackTimer);
  ackTimer=setTimeout(()=>{if(j===currentJob&&j.waiting)wire?.close();},30000);
}
function advance(j){
  if(j!==currentJob||j.waiting||j.paused||wire?.readyState!=='open')return;
  clearTimeout(jobTimer);
  if(!authorized()){j.paused=true;j.status='已暂停';drawJobs();return;}
  const rate=+el('fileRate').value||Infinity;
  // Interactive input, high RTT or loss decrease the budget before the next read.
  const slowed=performance.now()-lastInput<900||pc.congested;
  const cap=Math.min(rate,slowed?256:inFull()?1024:4096);
  const delay=Math.max(0,(j.lastSend||0)+BLOCK*1000/(cap*1024)-performance.now());
  j.status='传输中';
  j.speed=(j.offset-j.base)*1000/Math.max(1,performance.now()-j.started);
  drawJobs(false);
  const ch=wire;
  jobTimer=setTimeout(async()=>{
    if(ch!==wire||currentJob!==j||j.paused||j.waiting)return;
    if(ch.bufferedAmount>BLOCK||channel?.bufferedAmount>4096){jobTimer=setTimeout(()=>advance(j),25);return;}
    j.lastSend=performance.now();trackAck(j);
    try{
      if(!j.upload){sendFileMeta('next',j.id,{offset:j.offset});return;}
      if(j.offset===j.size){
        j.sha=Documents.hash(j.id);
        if(!j.sha)throw Error();
        sendFileMeta('finish',j.id,{sha256:j.sha});return;
      }
      const block=await j.file.slice(j.offset,j.offset+BLOCK).arrayBuffer();
      if(currentJob!==j||ch!==wire||ch.readyState!=='open')return;
      if(!block.byteLength)throw Error();
      j.pending=block;
      ch.send(block);
    }catch{if(currentJob===j&&ch===wire)failJob(j,'文件读取失败');}
  },delay);
}
function appendBlock(j,block){
  if(!block||block.byteLength>BLOCK||!Documents.block(j.id,String(j.offset),encode64(new Uint8Array(block))))throw Error();
  j.offset+=block.byteLength;
}
function fileReply(raw){
  const j=currentJob;
  const m=typeof raw==='string'?JSON.parse(raw):null;
  if(m&&m.v!==2)return;
  if(cancelling){
    if(m?.op==='cancelled'&&m.id===cancelling){cancelling=null;pumpJobs();}
    return;
  }
  if(m?.op==='cancelled')return;
  if(m?.op==='error'){
    const reason=fileErrors[m.code]||'传输失败';
    if(pickID){pickID=null;jobNotice(reason);pumpJobs();}
    else if(j)failJob(j,reason,m.code);
    return;
  }
  if(pickID&&m?.op==='list'&&m.id===pickID){
    pickID=null;jobNotice('');
    const items=m.items;
    if(!Array.isArray(items)||!items.length||items.length>16||items.length+jobs.length>32||
       !items.every(x=>/^[0-9a-f]{32}$/.test(x.id)&&typeof x.name==='string'&&!/[\\/\x00-\x1f]/.test(x.name)&&
         x.name.length<=180&&Number.isSafeInteger(x.size)&&x.size>=0&&x.size<=FILE_MAX))throw Error();
    if(confirm('接收以下文件到手机缓存，校验后选择保存位置？\n'+items.map(x=>x.name+' · '+readable(x.size)).join('\n'))){
      for(const item of items)jobs.push({id:item.id,name:item.name,size:item.size,offset:0,upload:false,status:'排队中'});
    }else for(const item of items)sendFileMeta('cancel',item.id);
    drawJobs();pumpJobs();return;
  }
  if(!j||m&&m.id!==j.id)return;
  clearTimeout(ackTimer);j.waiting=false;
  if(!m&&!j.upload){
    appendBlock(j,raw);
  }else if(m?.op==='ready'||m?.op==='ack'){
    if(m.op==='ready'&&m.upload!==j.upload)throw Error();
    if(j.upload){
      if(m.offset!==j.offset&&m.offset===j.offset+j.pending?.byteLength)appendBlock(j,j.pending);
      j.pending=null;
      if(m.offset!==j.offset)throw Error();
    }
    j.ready=true;
    if(m.done){j.sha=Documents.hash(j.id);sendFileMeta('finish',j.id,{sha256:j.sha});trackAck(j);return;}
  }else if(m?.op==='digest'&&!j.upload){
    j.sha=Documents.hash(j.id);
    if(!j.sha||m.sha256!==j.sha){failJob(j,'完整性校验失败','HASH');return;}
    sendFileMeta('finish',j.id,{sha256:j.sha});trackAck(j);return;
  }else if(m?.op==='done'&&j.sha){
    if(j.sha!==m.sha256){failJob(j,'完整性校验失败','HASH');return;}
    currentJob=null;
    if(j.upload)finishJob(j,'已发送 · SHA-256 通过');
    else{j.status='已校验，待保存';j.savable=true;drawJobs();pumpJobs();}
    return;
  }else throw Error();
  if(j.paused)drawJobs();else advance(j);
}
function saveJob(j){
  if(!Documents.save(j.id,j.name)){jobNotice('请先完成上一次保存');return;}
  j.saving=true;j.status='选择保存位置';drawJobs();
}
function fileSaved(id,ok){
  const j=jobs.find(x=>x.id===id);if(!j)return;
  if(ok)finishJob(j,'已保存 · SHA-256 通过');
  else{j.saving=false;j.status='未保存，请重新选择位置';drawJobs();}
}
function finishJob(j,status){
  if(j===currentJob){currentJob=null;clearTimeout(jobTimer);clearTimeout(ackTimer);}
  Documents.discard(j.id);
  jobs.splice(jobs.indexOf(j),1);
  fileHistory.unshift({name:j.name,size:j.size,upload:j.upload,status,finished:true});
  if(fileHistory.length>20)fileHistory.pop();
  drawJobs();pumpJobs();
}
function cancelJob(j){
  if(wire?.readyState==='open')sendFileMeta('cancel',j.id);
  // Retain the ordered stream until cancellation is acknowledged. Ignore a late block.
  if(j===currentJob&&wire?.readyState==='open')cancelling=j.id;
  finishJob(j,'已取消');
}
function failJob(j,message,code){
  clearTimeout(ackTimer);clearTimeout(jobTimer);
  j.failed=true;j.status=message;j.error=code;j.waiting=false;currentJob=null;
  drawJobs();pumpJobs();
}
function retryJob(j){
  if(!authorized())return jobNotice('请先连接授权电脑');
  if(['HASH','CHANGED','EXPIRED','OFFSET','IO','SPACE','EXISTS'].includes(j.error)){
    if(!j.upload){cancelJob(j);el('getMany').click();return;}
    if(wire?.readyState==='open')sendFileMeta('cancel',j.id);
    Documents.discard(j.id);
    Object.assign(j,{id:randomId(),offset:0,pending:null,ready:false,sha:null});
  }
  j.error=null;j.failed=j.paused=false;j.status='等待重试';drawJobs();pumpJobs();
}
function queueUploads(files){
  if(!authorized())return;
  if(files.length>16||files.length+jobs.length>32||files.some(f=>f.size>FILE_MAX||f.name.length>180))return jobNotice('每批最多 16 个，单个文件最多 8 GiB，文件名最多 180 个字符。');
  for(const file of files)jobs.push({id:randomId(),file,name:file.name,size:file.size,upload:true,offset:0,status:'排队中'});
  jobNotice('');drawJobs();pumpJobs();
}
function clearTransfers(){
  for(const j of jobs)window.Documents?.discard(j.id);
  jobs.length=fileHistory.length=0;fileOwner=null;jobNotice('');drawJobs();
}
function endTransfers(peer){
  const old=wire;wire=currentJob=pickID=cancelling=null;
  old?.close();clearTimeout(jobTimer);clearTimeout(ackTimer);
  el('streamFiles').hidden=true;
  if(!peer){if(!recovery)clearTransfers();return;}
  if(!peer.savedId||peer.ended||!recovery)clearTransfers();
  else{
    fileOwner=peer.savedId;
    for(const j of jobs)if(!j.savable&&!j.failed){j.waiting=false;j.status=j.paused?'已暂停':'等待重连';}
  }
}
function restoreTransfers(peer){
  if(fileOwner&&peer.savedId!==fileOwner)clearTransfers();
  fileOwner=peer.savedId;
  if(jobs.length&&peer.features.includes('file')){
    for(const j of jobs)if(j.error==='LINK'){j.failed=false;j.error=null;}
    el('streamFiles').hidden=false;drawJobs();pumpJobs();
  }
}
function filePolicyChanged(){
  if(!pc.files&&wire){wire.close();jobNotice('电脑已关闭文件权限');}
}
el('sendMany').onclick=()=>el('pickMany').click();
el('pickMany').onchange=e=>{queueUploads([...e.target.files]);e.target.value='';};
el('getMany').onclick=()=>{
  if(currentJob||pickID||cancelling)return jobNotice('请先完成当前传输');
  if(authorized()){pickID=randomId();openWire();}
};
