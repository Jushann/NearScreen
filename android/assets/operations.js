const inputActions=new Set(['keyStroke','imeText','leftPress','leftRelease','tablet','click','right','move','up','down','enter','backspace','esc','desktop','taskView','keyboardPanel','leftArrow','rightArrow','upArrow','downArrow','space']);
let advanced=false,audioCap=false,audioOn=false,viewOnly=false,pointerMode=false,showButtons=false;
let tabletMode=false,tabletCap=false,virtualMouse=false;
const contacts=new Map();
let holdTimer=null, dragCap=false, heldLeft=null;
let cursorX=.5,cursorY=.5,gesture=null,pageName='';
const inFull=()=>document.body.classList.contains('immersive');
const groups=['画质','屏幕','外设','安全','工具','更多','系统快捷操作'];
function notice(text){el('drawerNote').textContent=text;}
function resetOptions(){
  clearCursor();stopContacts();tabletMode=tabletCap=virtualMouse=false;
  dragCap=advanced=audioCap=audioOn=viewOnly=pointerMode=showButtons=false;
  gesture=null;cursorX=cursorY=.5;
  el('soundOut').muted=true;el('soundOut').srcObject=null;
  closeDrawer();syncOverlay();
}
function closeDrawer(){
  el('drawer').hidden=el('dismissDrawer').hidden=true;
  notice('');pageName='';
}
function backFromFullscreen(){
  if(!kbPanel.hidden){kbClose();return;}
  if(!el('drawer').hidden){if(pageName)openPage('');else closeDrawer();}
  else fullControl(false);
}
function toggleDrawer(){if(el('drawer').hidden)openPage('');else closeDrawer();}
el('drawerClose').onclick=closeDrawer;
el('dismissDrawer').onclick=closeDrawer;
function button(parent,label,run,selected,disabled=false){
  const b=document.createElement('button');b.textContent=label;
  if(selected!==undefined)b.setAttribute('aria-pressed',String(selected));
  b.disabled=disabled;b.onclick=run;parent.append(b);return b;
}
function group(parent,style){
  const box=document.createElement('div');box.className=style;parent.append(box);return box;
}
function addIcon(target,name){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  const use=document.createElementNS(svg.namespaceURI,'use');
  svg.setAttribute('aria-hidden','true');svg.setAttribute('class','actionIcon');
  use.setAttribute('href','#icon-'+name);svg.append(use);target.prepend(svg);
}
function switchRow(parent,label,run,value,disabled){
  const item=button(parent,label,run,undefined,disabled);
  item.className='optionSwitch';item.setAttribute('role','switch');item.setAttribute('aria-checked',String(value));
  const track=document.createElement('i');track.setAttribute('aria-hidden','true');item.append(track);
  return item;
}
function row(parent,text){
  const p=document.createElement('p');p.textContent=text;parent.append(p);return p;
}
function updateOptions(){if(!el('drawer').hidden)openPage(pageName);}
function toggleView(){
  stopContacts();viewOnly=!viewOnly;gesture=null;renderRail();syncOverlay();updateOptions();
}
function changeMode(pointer){
  stopContacts();pointerMode=pointer;gesture=null;syncOverlay();updateOptions();
}
function openPage(name){
  const keepPosition=!el('drawer').hidden && pageName===name;
  const scroll=keepPosition?el('drawer').scrollTop:0;
  const stripScroll=keepPosition?(el('drawerBody').querySelector('.quickOps')?.scrollLeft||0):0;
  stopContacts();pageName=name;notice('');
  const body=el('drawerBody');body.replaceChildren();
  el('drawerTitle').textContent=name||'远控操作';
  el('drawer').hidden=el('dismissDrawer').hidden=false;
  if(name)button(body,'‹  返回操作',()=>openPage(''));
  if(!name){
    const quick=document.createElement('div');quick.className='quickOps';body.append(quick);
    button(quick,'退出远控',()=>openPage('退出远控'));
    button(quick,'旋转屏幕',()=>Near.flipScreen(),undefined,!window.Near);
    button(quick,'声音',()=>{
      if(!audioCap){notice('电脑端未提供系统声音，请更新共享端');return;}
      el('soundOut').muted=false;el('soundOut').play().catch(()=>{});
      send({type:'audioToggle',enabled:!audioOn});
    },audioOn);
    button(quick,'仅观看',toggleView,viewOnly);
    if(window.Near?.smallWindow)button(quick,'小窗',()=>{closeDrawer();Near.smallWindow();});
    [...quick.children].forEach((b,i)=>addIcon(b,['exit','rotate','sound','eye','pip'][i]));
    quick.scrollLeft=stripScroll;
    const heading=document.createElement('h3');heading.textContent='操作';body.append(heading);
    const controls=group(body,'controlGroup modeGroup');
    const modes=group(controls,'modeOps');
    modes.setAttribute('role','radiogroup');
    modes.setAttribute('aria-label','输入模式');
    for(const [name,pointer] of [['屏幕触控',false],['鼠标指针',true]]){
      const label=document.createElement('label'),choice=document.createElement('input');
      choice.type='radio';choice.name='controlMode';choice.checked=pointerMode===pointer;
      choice.disabled=pointer && viewOnly;
      choice.onchange=()=>changeMode(pointer);
      label.append(choice,document.createTextNode(name));modes.append(label);

    }
    if(pointerMode){
      switchRow(controls,'显示鼠标按键',()=>{showButtons=!showButtons;syncOverlay();updateOptions();},showButtons,viewOnly);
    }else{
      switchRow(controls,'平板触控模式',()=>{stopContacts();tabletMode=!tabletMode;updateOptions();},tabletMode,!tabletCap || viewOnly);
      row(controls,tabletCap?'将多个手指的触点同步到电脑，适用于支持触摸的应用。':'请更新电脑端以使用多点触控。');
      switchRow(controls,'虚拟鼠标',()=>{virtualMouse=!virtualMouse;syncOverlay();updateOptions();},virtualMouse,!advanced || viewOnly);
    }
    const extra=group(body,'controlGroup settingsLinks');
    for(const [name,feature,icon] of [['远程麦克风','mic','tools'],['隐私屏幕','privacy','shield']]){
      const b=button(extra,name,()=>openPage(name),undefined,!pc?.features?.includes(feature));addIcon(b,icon);
    }
    const links=group(body,'controlGroup settingsLinks');
    groups.forEach((g,i)=>{
      const parent=i===groups.length-1?group(body,'controlGroup settingsLinks'):links;
      const entry=button(parent,g,()=>openPage(g));addIcon(entry,['image','screen','usb','shield','tools','more','grid'][i]);
    });
  }else if(name==='远程麦克风'){micPage(body);
  }else if(name==='隐私屏幕'){privacyPage(body);
  }else if(name==='退出远控'){
    button(body,'退出到连接',()=>{fullControl(false);tab('home');});
    row(body,'保留连接，继续预览电脑画面。');
    button(body,'退出到设备',()=>{disconnectUser('已结束远程控制');tab('library');});
    row(body,'断开本次会话并返回设备列表。');

  }else if(name==='画质'){
    for(const id of ['quality','fps']){
      const wrap=document.createElement('label');wrap.textContent=id==='quality'?'分辨率':'目标帧率';body.append(wrap);
      const select=document.createElement('select');wrap.append(select);
      const list=id==='quality'?[...el(id).options].filter(o=>!o.hidden).map(o=>[o.value,o.text]):[...new Set([30,60,120,240,el('fps').valueAsNumber])].filter(Number.isFinite).sort((a,b)=>a-b).map(f=>[f,f+' FPS']);
      for(const [v,t] of list)select.add(new Option(t,v));
      select.value=el(id).value;
      select.onchange=()=>{el(id).value=select.value;requestSettings();};
    }
    row(body,el('applied').textContent).id='drawerApplied';
    codecPicker(body);rangePicker(body);
  }else if(name==='屏幕'){
    if(pc?.features?.includes('display')){
      for(const [i,d] of pc.displays.entries()){
        const title='显示器 '+(i+1)+(d.primary?' · 主屏':'')+(d.virtual?' · 虚拟':'');
        button(body,title+' · '+d.width+'×'+d.height+' · '+d.hz+' Hz'+(d.scale?' · '+d.scale+'%':''),
          ()=>nsSend('display',{id:d.id}),d.id===pc.displayId);
        row(body,d.name+'  ('+d.left+', '+d.top+')');
      }
    }
    row(body,'接收画面 '+(pc?.nativeHdr?.w||el('screen').videoWidth)+' × '+(pc?.nativeHdr?.h||el('screen').videoHeight));
    button(body,'旋转手机画面',()=>Near.flipScreen(),undefined,!window.Near);
    button(body,'返回竖屏控制页',()=>fullControl(false));
  }else if(name==='外设'){
    button(body,'打开电脑屏幕键盘',()=>{send({type:'keyboardPanel'});closeDrawer();},undefined,!shellTools||viewOnly);
  }else if(name==='安全'){
    row(body,'控制权限由电脑端管理。开启仅观看会暂停本手机的键鼠输入。');button(body,'仅观看',toggleView,viewOnly);
  }else if(name==='工具'){
    if(pc?.features?.includes('file'))button(body,'文件传输',()=>{
      closeDrawer();fullControl(false);el('streamFiles').hidden=true;runPreviewTool('file');
    });
    if(pc?.features?.includes('clipboard'))button(body,'剪贴板权限',()=>{
      closeDrawer();fullControl(false);el('sessionExtras').scrollIntoView({block:'center'});
    });
    row(body,el('received').textContent).id='drawerStats';
    button(body,'刷新连接统计',async()=>{const peer=pc;if(peer)await showRoute(peer);if(pageName===name)updateOptions();});
  }else if(name==='更多'){
    row(body,el('status').textContent);
    button(body,'返回非全屏界面',()=>fullControl(false));
  }else if(name==='系统快捷操作'){
    for(const [label,action] of [['显示桌面','desktop'],['展开所有窗口','taskView'],['屏幕键盘','keyboardPanel'],['回车','enter'],['Esc','esc']]){
      button(body,label,()=>{send({type:action});closeDrawer();},undefined,viewOnly||(!shellTools && !['enter','esc'].includes(action)));
    }
  }
  el('drawer').scrollTop=scroll;
}
new MutationObserver(()=>{if(el('drawerApplied'))el('drawerApplied').textContent=el('applied').textContent;}).observe(el('applied'),{childList:true,characterData:true,subtree:true});
function videoBounds(){
  const v=el('screen'),r=v.getBoundingClientRect();
  const vw=pc?.nativeHdr?.w||v.videoWidth,vh=pc?.nativeHdr?.h||v.videoHeight;
  if(!vw || !r.height)return null;
  const s=Math.min(r.width/vw,r.height/vh),w=s*vw,h=s*vh;
  return {x:(r.width-w)/2,y:(r.height-h)/2,w,h};
}
let watchingCursor=false,cursorGeneration=0,cursorMeta=null;
const canvas=el('cursor').querySelector('canvas'),fallback=el('cursor').querySelector('span');
function clearCursor(){
  watchingCursor=false;cursorGeneration++;cursorMeta=null;canvas.hidden=true;fallback.hidden=false;
}
async function applyCursor(m){
  if(!watchingCursor)return;
  const generation=++cursorGeneration;
  if(!m.visible){cursorMeta=null;canvas.hidden=fallback.hidden=true;return;}
  if(typeof m.png!=='string'||m.png.length>400000||!(m.width>0 && m.height>0))return;
  try{
    const bytes=Uint8Array.from(atob(m.png),c=>c.charCodeAt(0));
    const bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'}));
    if(generation===cursorGeneration){
      canvas.width=bitmap.width;canvas.height=bitmap.height;
      canvas.getContext('2d').drawImage(bitmap,0,0);cursorMeta=m;
      canvas.hidden=false;fallback.hidden=true;syncOverlay();
    }
    bitmap.close();
  }catch{if(generation===cursorGeneration){cursorMeta=null;canvas.hidden=true;fallback.hidden=false;}}
}
function syncOverlay(){
  const b=videoBounds(),visible=inFull() && !viewOnly && b;
  el('pointerSurface').hidden=!(visible && pointerMode);
  const watch=Boolean(visible && !pc?.usb && (pointerMode || virtualMouse));
  if(watch!==watchingCursor){
    clearCursor();watchingCursor=watch;send({type:'watchCursor',enabled:watch});
  }
  if(watch && cursorMeta){
    const sx=b.w/cursorMeta.width,sy=b.h/cursorMeta.height;
    canvas.style.width=canvas.width*sx+'px';canvas.style.height=canvas.height*sy+'px';
    canvas.style.transform='translate('+(-cursorMeta.hotX*sx)+'px,'+(-cursorMeta.hotY*sy)+'px)';
  }
  el('mousePad').hidden=!(visible && pointerMode && showButtons);
  el('virtualPad').hidden=!(visible && !pointerMode && virtualMouse);
  el('cursor').hidden=!watch;
  if(visible){
    el('cursor').style.left=(b.x+cursorX*b.w)+'px';el('cursor').style.top=(b.y+cursorY*b.h)+'px';
  }
}
new ResizeObserver(syncOverlay).observe(el('stage'));el('screen').addEventListener('resize',syncOverlay);
const surface=el('screen');
surface.addEventListener('pointerdown',e=>{
  if(!inFull()||viewOnly)return;
  const b=videoBounds();if(!b || e.clientX<b.x || e.clientX>b.x+b.w || e.clientY<b.y || e.clientY>b.y+b.h)return;
  if(!pointerMode && tabletMode){
    const used=new Set([...contacts.values()].map(v=>v.id));
    const id=Array.from({length:10},(_,i)=>i+1).find(i=>!used.has(i));
    if(!id)return;
    const point={id,x:(e.clientX-b.x)/b.w,y:(e.clientY-b.y)/b.h};
    contacts.set(e.pointerId,point);surface.setPointerCapture(e.pointerId);
    send({type:'tablet',phase:'start',...point});
    if(!holdTimer)holdTimer=setInterval(()=>{for(const p of contacts.values())send({type:'tablet',phase:'move',...p});},80);
    return;
  }
  if(!pointerMode){cursorX=(e.clientX-b.x)/b.w;cursorY=(e.clientY-b.y)/b.h;return;}
});
surface.addEventListener('pointermove',e=>{
  const p=contacts.get(e.pointerId);
  if(p){
    const b=videoBounds();if(!b)return;
    p.x=Math.max(0,Math.min(1,(e.clientX-b.x)/b.w));p.y=Math.max(0,Math.min(1,(e.clientY-b.y)/b.h));
    send({type:'tablet',phase:'move',...p});return;
  }
});
surface.addEventListener('pointerup',e=>{
  const p=contacts.get(e.pointerId);
  if(p){
    send({type:'tablet',phase:'end',id:p.id});contacts.delete(e.pointerId);
    if(!contacts.size)stopContacts();return;
  }
}); 
const pointerSurface=el('pointerSurface');
pointerSurface.onpointerdown=e=>{
  if(gesture || e.button!==0 || viewOnly)return;
  e.preventDefault();gesture={id:e.pointerId,x:e.clientX,y:e.clientY,distance:0,buttonUsed:heldLeft!==null};
  pointerSurface.setPointerCapture(e.pointerId);
};
pointerSurface.onpointermove=e=>{
  if(!gesture||gesture.id!==e.pointerId)return;
  gesture.distance+=Math.abs(e.clientX-gesture.x)+Math.abs(e.clientY-gesture.y);
  movePointer(e,gesture);
};
function movePointer(e,origin){
  const b=videoBounds();if(!b)return;
  const dx=e.clientX-origin.x,dy=e.clientY-origin.y;
  origin.x=e.clientX;origin.y=e.clientY;
  cursorX=Math.max(0,Math.min(1,cursorX+dx/b.w));cursorY=Math.max(0,Math.min(1,cursorY+dy/b.h));
  syncOverlay();if(advanced)send({type:'move',x:cursorX,y:cursorY});
};
pointerSurface.onpointerup=e=>{
  if(gesture?.id!==e.pointerId)return;
  if(!gesture.buttonUsed && gesture.distance<5)send({type:'click',x:cursorX,y:cursorY});
  gesture=null;
};
pointerSurface.onlostpointercapture=pointerSurface.onpointercancel=e=>{
  if(gesture?.id===e.pointerId)gesture=null;
};
function stopContacts(){
  releaseLeft();
  if(contacts.size)send({type:'tablet',phase:'cancel'});
  contacts.clear();clearInterval(holdTimer);holdTimer=null;gesture=null;
}
surface.onpointercancel=stopContacts;
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopContacts();});
const virtualPad=el('virtualPad');
let padDrag=null;
virtualPad.onpointerdown=e=>{
  if(!e.isPrimary)return;
  virtualPad.setPointerCapture(e.pointerId);
  padDrag={x:e.clientX,y:e.clientY,total:0,start:performance.now()};
};
virtualPad.onpointermove=e=>{
  if(!padDrag||!e.isPrimary)return;
  const b=videoBounds();if(!b)return;
  const dx=e.clientX-padDrag.x,dy=e.clientY-padDrag.y;
  padDrag.total+=Math.abs(dx)+Math.abs(dy);padDrag.x=e.clientX;padDrag.y=e.clientY;
  cursorX=Math.max(0,Math.min(1,cursorX+dx*2/b.w));cursorY=Math.max(0,Math.min(1,cursorY+dy*2/b.h));
  syncOverlay();send({type:'move',x:cursorX,y:cursorY});
};
virtualPad.onpointerup=e=>{
  if(!padDrag||!e.isPrimary)return;
  if(padDrag.total<5)send({type:performance.now()-padDrag.start>500?'right':'click',x:cursorX,y:cursorY});
  padDrag=null;
};
virtualPad.onpointercancel=()=>{padDrag=null;};
virtualPad.oncontextmenu=e=>e.preventDefault();
const mousePad=el('mousePad');
function pressMouseButton(e){
  const action=e.target.closest('button')?.dataset.click;
  if(!action || !inFull() || !pointerMode || !showButtons || viewOnly)return;
  if(gesture)gesture.buttonUsed=true;
  send({type:action,x:cursorX,y:cursorY});
}
mousePad.onpointerdown=e=>{
  if(e.button!==0)return;
  e.preventDefault();
  if(dragCap && e.target.closest('button')?.dataset.click==='click' && inFull() && pointerMode && showButtons && !viewOnly){
    if(heldLeft)return;
    heldLeft={id:e.pointerId,x:e.clientX,y:e.clientY};
    if(gesture)gesture.buttonUsed=true;
    mousePad.setPointerCapture(e.pointerId);
    send({type:'leftPress',x:cursorX,y:cursorY});
  }else pressMouseButton(e);
};
mousePad.onpointermove=e=>{
  if(heldLeft?.id===e.pointerId && !gesture)movePointer(e,heldLeft);
  else if(heldLeft?.id===e.pointerId){heldLeft.x=e.clientX;heldLeft.y=e.clientY;}
};
function releaseLeft(e){
  if(!heldLeft || (e && heldLeft.id!==e.pointerId))return;
  heldLeft=null;
  send({type:'leftRelease'});
}
mousePad.onpointerup=mousePad.onpointercancel=mousePad.onlostpointercapture=releaseLeft;
window.addEventListener('blur',()=>releaseLeft());
mousePad.oncontextmenu=e=>e.preventDefault();
mousePad.onclick=e=>{
  // Keyboard and accessibility activation have no preceding pointer press.
  if(e.detail===0 && !e.pointerType)pressMouseButton(e);
};
