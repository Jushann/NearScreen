'use strict';
let cameraStream=null,scanGeneration=0,scanFrame=0;
let scanAsGuest=false,scanRequested=false;
const glassScan=()=>document.documentElement.dataset.ui==='glass';
const guestPeers=new WeakSet();
function stopScan(){
  ++scanGeneration;scanRequested=false;
  if(document.body.classList.contains('scanning')){document.body.classList.remove('scanning');applyAppearance();}
  el('scanner').classList.remove('verified');el('torch').hidden=true;el('torch').onclick=null;
  cancelAnimationFrame(scanFrame);
  if(cameraStream)cameraStream.getTracks().forEach(t=>t.stop());
  cameraStream=null;el('camera').classList.remove('hasFrame');
  el('camera').srcObject=null;el('scanner').hidden=true;
}
function scanStatus(message){
  if(scanAsGuest && !el('guest').hidden)el('guestStatus').textContent=message;
  else status(message);
}
function scanError(message){
  stopScan();scanStatus(message);
  if(glassScan() && !document.hidden && !el(scanAsGuest?'guest':'home').hidden){
    document.body.classList.add('scanning');window.Near?.themeSurface?.(true);
    el('scanner').hidden=false;el('scanHint').textContent=message;
  }
}
function cameraDenied(){if(scanRequested)scanError('相机权限未获准，可从相册选择二维码');}
async function beginScan(){
  if(!scanRequested)return;
  const generation=scanGeneration,guest=scanAsGuest;
  if(el(guest?'guest':'home').hidden)return;
  try{
    const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1280}},audio:false});
    if(generation!==scanGeneration){stream.getTracks().forEach(t=>t.stop());return;}
    cameraStream=stream;const video=el('camera');el('scanner').hidden=false;video.srcObject=stream;await video.play();
    if(generation!==scanGeneration)return;
    const track=stream.getVideoTracks()[0];
    el('torch').hidden=!track.getCapabilities?.().torch;
    el('torch').setAttribute('aria-pressed','false');
    el('torch').onclick=async()=>{
      const on=el('torch').getAttribute('aria-pressed')!=='true';
      try{await track.applyConstraints({advanced:[{torch:on}]});el('torch').setAttribute('aria-pressed',String(on));}
      catch{el('scanHint').textContent='手电筒暂不可用';}
    };
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true});
    let last=0,lastFallback=-600,visible=false;
    function frame(t){
      if(generation!==scanGeneration)return;
      if(t-last>125 && video.readyState>=2 && video.videoWidth){
        if(!visible){video.classList.add('hasFrame');visible=true;}
        last=t;let x=0,y=0,w=video.videoWidth,h=video.videoHeight;
        if(glassScan()){
          const v=video.getBoundingClientRect(),a=el('scanner').querySelector('.scanAim').getBoundingClientRect();
          const zoom=Math.max(v.width/w,v.height/h);
          if(!zoom || !a.width){scanFrame=requestAnimationFrame(frame);return;}
          x=(a.left-v.left+(w*zoom-v.width)/2)/zoom;y=(a.top-v.top+(h*zoom-v.height)/2)/zoom;
          w=a.width/zoom;h=a.height/zoom;
        }
        const scale=Math.min(1,960/w);
        if(canvas.width!==Math.round(w*scale))canvas.width=Math.round(w*scale);
        if(canvas.height!==Math.round(h*scale))canvas.height=Math.round(h*scale);
        ctx.drawImage(video,x,y,w,h,0,0,canvas.width,canvas.height);
        const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
        let found=jsQR(pixels.data,pixels.width,pixels.height,{inversionAttempts:'dontInvert'})?.data;
        if(!found && window.Near && Near.decodeQR && t-lastFallback>600){
          lastFallback=t;
          found=Near.decodeQR(canvas.toDataURL('image/jpeg',.85).split(',')[1]);
        }
        if(found && scanned(found,guest))return;
      }
      scanFrame=requestAnimationFrame(frame);
    }
    scanFrame=requestAnimationFrame(frame);
  }catch(e){if(generation!==scanGeneration)return;scanError('无法打开相机：'+e.message);}
}
function scanned(value,guest=false){
  try{
    if(!value.startsWith('nearscreen:1:') || value.length>1500)throw Error('二维码格式或版本不支持');
    const q=JSON.parse(value.slice(13));
    if(!/^[a-f0-9]{32}$/.test(q.i) || decode64(q.k).length!==65 || !Array.isArray(q.h) || q.h.length>4 ||
       !q.h.every(x=>typeof x==='string' && /^(?:\d{1,3}\.){3}\d{1,3}$/.test(x)) ||
       !Number.isInteger(q.e) || q.e<Date.now()/1000 || q.e>Date.now()/1000+180)throw Error('二维码已失效或格式错误');
    if(q.m && new URL(q.m).protocol!=='wss:')throw Error('需要加密的信令地址');
    if(q.s && !/^stun:[^\s]+$/.test(q.s))throw Error('无效的 STUN 地址');
    if(guest && q.guest!==true)throw Error('请更新电脑端以使用访客协助');
    const connect=()=>{stopScan();start({guest,id:q.i,name:'扫码电脑',hosts:q.h,cloud:!!q.m,mqtt:q.m,stun:q.s,qr:q},'qr');};
    if(glassScan() && !el('scanner').hidden){
      const generation=scanGeneration;
      el('scanner').classList.add('verified');el('scanHint').textContent='二维码已识别，准备配对';
      if(document.documentElement.dataset.haptic==='true')window.Near?.glassHaptic?.();
      setTimeout(()=>{if(generation===scanGeneration)connect();},240);
    }else connect();
    return true;
  }catch(e){if(glassScan())el('scanHint').textContent=e.message;scanStatus(e.message);return false;}
}
function requestScan(guest){
  stopScan();scanAsGuest=guest;
  if(guest && pc){scanStatus('请先结束当前连接。');return;}
  const container=guest?el('guestCard'):el('scan').parentElement;
  el('scanManual').hidden=guest;scanRequested=true;
  (glassScan()?document.body:container).append(el('scanner'));
  if(glassScan()){document.body.classList.add('scanning');window.Near?.themeSurface?.(true);el('scanner').hidden=false;el('scanHint').textContent='将电脑端二维码放入框内';}
  scanStatus('正在打开相机…');
  if(window.Near && Near.scanCamera)Near.scanCamera();else beginScan();
}
el('scan').onclick=()=>requestScan(false);
el('guestScan').onclick=()=>requestScan(true);
el('cancelScan').onclick=el('scanBack').onclick=stopScan;
el('scanManual').onclick=()=>{stopScan();el('start').scrollIntoView({block:'center'});el('start').focus({preventScroll:true});};
el('album').onclick=()=>{stopScan();el('qrPhoto').click();};
el('qrPhoto').onchange=async e=>{
  const file=e.target.files[0],guest=scanAsGuest;e.target.value='';
  if(!file)return;
  try{
    const bitmap=await createImageBitmap(file),canvas=document.createElement('canvas');
    const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));
    canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
    const ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();
    const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
    const code=jsQR(pixels.data,pixels.width,pixels.height)?.data;
    if(!code)throw Error('图片中未找到配对二维码，请重新扫码或选择其他图片');
    scanned(code,guest);
  }catch(error){scanStatus(error.message);el('scanHint').textContent=error.message;}
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopScan();});

async function deviceIdentity(){
  const db=await new Promise((ok,fail)=>{
    const r=indexedDB.open('near-identity',1);r.onupgradeneeded=()=>r.result.createObjectStore('keys');
    r.onsuccess=()=>ok(r.result);r.onerror=()=>fail(r.error);
  });
  try{
    const fresh=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify']);
    return await new Promise((ok,fail)=>{
      const tx=db.transaction('keys','readwrite'),store=tx.objectStore('keys'),r=store.get('phone');
      let key;r.onsuccess=()=>{key=r.result||fresh;if(!r.result)store.put(key,'phone');};
      tx.oncomplete=()=>ok(key);tx.onerror=tx.onabort=()=>fail(tx.error);
    });
  }finally{db.close();}
}
async function qrAnswer(d,offer,peer){
  const q=d.qr,subtle=crypto.subtle;
  const remote=await subtle.importKey('raw',decode64(q.k),{name:'ECDH',namedCurve:'P-256'},false,[]);
  const ep=await subtle.generateKey({name:'ECDH',namedCurve:'P-256'},false,['deriveBits']);
  const shared=await subtle.deriveBits({name:'ECDH',public:remote},ep.privateKey,256);
  const km=await subtle.importKey('raw',shared,'HKDF',false,['deriveBits']);
  const key=new Uint8Array(await subtle.deriveBits({name:'HKDF',hash:'SHA-256',salt:encoder.encode(q.i),info:encoder.encode('NearScreen QR v1')},km,256));
  const tag=new Uint8Array(39);tag.set(key);tag.set(encoder.encode('compare'),32);
  const code=String(new DataView(await subtle.digest('SHA-256',tag)).getUint32(0)%1000000).padStart(6,'0');
  const cipher=await subtle.importKey('raw',key,'AES-GCM',false,['encrypt','decrypt']);
  const identity=d.guest?await subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},false,['sign','verify']):await deviceIdentity();
  const signed=encoder.encode(JSON.stringify({id:q.i,guest:d.guest===true,name:window.Near?Near.model():'Android',offer}));
  const signature=await subtle.sign({name:'ECDSA',hash:'SHA-256'},identity.privateKey,signed);
  const data=encoder.encode(JSON.stringify({signed:encode64(signed),identity:encode64(new Uint8Array(await subtle.exportKey('raw',identity.publicKey))),signature:encode64(new Uint8Array(signature))}));
  const iv=crypto.getRandomValues(new Uint8Array(12)),aad='QR1/'+q.i+'/';
  const encrypted=await subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(aad+'in')},cipher,data);
  const blob=new Uint8Array(12+encrypted.byteLength);blob.set(iv);blob.set(new Uint8Array(encrypted),12);
  const text=JSON.stringify({qr:1,id:q.i,pub:encode64(new Uint8Array(await subtle.exportKey('raw',ep.publicKey))),body:encode64(blob)});
  const read=async raw=>{
    const x=JSON.parse(raw);if(x.id!==q.i)throw Error('会话不匹配');
    const body=decode64(x.body);
    const answer=JSON.parse(decoder.decode(await subtle.decrypt({name:'AES-GCM',iv:body.slice(0,12),additionalData:encoder.encode(aad+'out')},cipher,body.slice(12))));
    if(d.guest && !answer.error && answer.guest!==true)throw Error('电脑没有确认访客模式');
    return answer;
  };
  if(pc!==peer)throw Error('已取消');
  status('请在电脑核对 '+code+'，再允许本次连接');
  if(q.h.length && window.Near){
    const raw=await localExchange(d,text);
    if(pc!==peer)throw Error('已取消');
    if(raw)return read(raw);
  }
  if(!q.m || el('local').checked)throw Error('局域网配对不可达，请检查电脑防火墙');
  return cloudExchange(d,{text},peer,read,Math.max(1000,q.e*1000-Date.now()));
}

