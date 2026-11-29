const kbPanel=el('kbPanel'),kbHead=el('kbHead'),kbBody=el('kbBody');
let kbTab='快捷键',kbPage=0,kbCombo=false,kbEditing=false,kbAdding=false;
const kbMods=['Ctrl','Shift','Alt','Win'],kbSelected=new Set();
const kbLayouts=[
  [...['1234567890','QWERTYUIOP','ASDFGHJKL','ZXCVBNM'].map(s=>Array.from(s))],
  [['-','=','[',']','\\',';',"'",
    ',','.','/'],['F1','F2','F3','F4','PrtScr','ScrLk','Pause','Esc','Tab',String.fromCharCode(96)],
   ['F5','F6','F7','F8','Ins','Home','PgUp','Caps','Up',''],
   ['F9','F10','F11','F12','Del','End','PgDn','Left','Down','Right']]
];
kbLayouts[0][2].push('Backspace');kbLayouts[0][3].push('Space','Enter');
const kbLabels={'Backspace':'⌫','Up':'▲','Down':'▼','Left':'◀','Right':'▶',
  '-':'_ −','=':'+ =','[':'{ [',']':'} ]','\\':'| \\',';':': ;',"'":'" ’',',':'< ,','.':'> .','/':'? /'};
const kbDefaults=[
 ['Ctrl+C','复制'],['Ctrl+V','粘贴'],['Alt+Tab','切换应用'],['Ctrl+A','全选'],['Ctrl+Z','撤销'],
 ['Ctrl+X','剪切'],['Ctrl+S','保存'],['Win+D','桌面'],['Win+Tab','所有窗口'],['Alt+F4','关闭窗口'],
 ['Win+L','锁屏'],['Alt+A',''],['Win','开始菜单'],['Tab','']
];
let kbShortcuts=kbDefaults.slice(),kbDraft=[];
const kbKeys=new Set([...kbMods,...kbLayouts.flat(2).filter(Boolean)]);
function kbValid(pair){
  if(!Array.isArray(pair)||pair.length!==2||!pair.every(v=>typeof v==='string')||pair[1].length>32)return false;
  const keys=pair[0].split('+');
  return keys.length<=5&&new Set(keys).size===keys.length&&kbKeys.has(keys.at(-1))&&keys.slice(0,-1).every(k=>kbMods.includes(k));
}
try{
  const stored=JSON.parse(localStorage.getItem('keyboardShortcuts'));
  if(Array.isArray(stored)&&stored.length<=100&&stored.every(kbValid))kbShortcuts=stored;
}catch{}
function kbButton(parent,text,action){
  const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=action;parent.append(b);return b;
}
function kbClose(){
  kbPanel.hidden=true;kbSelected.clear();kbEditing=kbAdding=kbCombo=false;
  kbBody.replaceChildren();
}
function kbOpen(){
  if(viewOnly)return;
  if(!keyboardReady){send({type:'keyboardPanel'});return;}
  closeDrawer();stopContacts();kbPanel.hidden=false;kbRender();
}
function kbPress(key,mods){
  if(!kbPanel.hidden && !viewOnly && keyboardReady)send({type:'keyStroke',key,mods});
}
function kbChoose(key){
  if((kbCombo||kbAdding)&&kbMods.includes(key)){
    if(kbSelected.has(key))kbSelected.delete(key);else kbSelected.add(key);
    kbRender();return;
  }
  const mods=Array.from(kbSelected);
  if(kbAdding){
    const name=el('kbName').value.trim();
    kbDraft.push([[...mods,key].join('+'),name]);kbAdding=false;
  }else kbPress(key,mods);
  kbSelected.clear();kbRender();
}
let kbNameValue='';
function kbBoard(){
  if(kbAdding){
    const name=document.createElement('input');name.id='kbName';name.placeholder='快捷键名称（可选）';name.maxLength=32;
    name.value=kbNameValue;name.oninput=()=>kbNameValue=name.value;kbBody.append(name);
  }
  const mods=document.createElement('div');mods.className='kbMods';kbBody.append(mods);
  if(!kbAdding){
    const mode=kbButton(mods,'组合键模式',()=>{kbCombo=!kbCombo;kbSelected.clear();kbRender();});
    mode.setAttribute('aria-pressed',String(kbCombo));
  }
  for(const m of kbMods){
    const b=kbButton(mods,m,()=>kbChoose(m));b.setAttribute('aria-pressed',String(kbSelected.has(m)));
  }
  if(kbAdding && kbSelected.size===1){
    const m=Array.from(kbSelected)[0];
    kbButton(kbBody,'添加单键 '+m,()=>{kbDraft.push([m,kbNameValue]);kbAdding=false;kbSelected.clear();kbRender();});
  }
  for(const row of kbLayouts[kbPage]){
    const line=document.createElement('div');line.className='kbKeys';kbBody.append(line);
    for(const k of row){
      if(!k){line.append(document.createElement('span'));continue;}
      const b=kbButton(line,kbLabels[k]||k,()=>kbChoose(k));b.ariaLabel=k;
      if(k==='Space'||k==='Enter')b.style.flexGrow='1.55';
    }
  }
  const pages=document.createElement('div');pages.className='kbPages';kbBody.append(pages);
  ['字母数字','符号和功能键'].forEach((title,i)=>{
    const b=kbButton(pages,'',()=>{kbPage=i;kbRender();});b.ariaLabel=title;b.setAttribute('aria-pressed',String(i===kbPage));
  });
}
function kbRender(){
  kbHead.replaceChildren();kbBody.replaceChildren();kbBody.scrollTop=0;
  if(kbEditing){
    kbButton(kbHead,kbAdding?'取消添加':'还原',()=>{
      if(kbAdding)kbAdding=false;else kbDraft=kbDefaults.slice();
      kbSelected.clear();kbRender();
    });
    if(!kbAdding)kbButton(kbHead,'✓ 完成',()=>{
      kbShortcuts=kbDraft;localStorage.setItem('keyboardShortcuts',JSON.stringify(kbShortcuts));kbEditing=false;kbRender();
    });
  }else{
    for(const tab of ['手机键盘','快捷键','电脑键盘']){
      const b=kbButton(kbHead,tab,()=>{kbTab=tab;kbSelected.clear();kbRender();});
      b.setAttribute('aria-pressed',String(kbTab===tab));
    }
    kbButton(kbHead,'×',kbClose).ariaLabel='关闭键盘';
  }
  if(kbAdding||kbTab==='电脑键盘'){kbBoard();return;}
  if(kbTab==='手机键盘'){
    const field=document.createElement('input');field.type='text';field.id='kbText';
    field.enterKeyHint='send';field.placeholder='输入文字，按回车发送';field.maxLength=2048;kbBody.append(field);
    let composing=false;
    field.oncompositionstart=()=>composing=true;
    field.oncompositionend=()=>composing=false;
    function submit(){
      if(composing||viewOnly||!keyboardReady||!field.value)return;
      const chars=Array.from(field.value);
      for(let i=0;i<chars.length;i+=16)send({type:'imeText',text:chars.slice(i,i+16).join('')});
      field.value='';
    }
    field.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing&&!composing&&e.keyCode!==229){e.preventDefault();submit();}
    };
    field.onbeforeinput=e=>{
      if(['insertLineBreak','insertParagraph'].includes(e.inputType)&&!e.isComposing){e.preventDefault();submit();}
    };
    // Some Android IMEs activate the form's send action without a key event.
    const form=document.createElement('form');field.replaceWith(form);form.append(field);
    form.onsubmit=e=>{e.preventDefault();submit();};
    field.focus();window.Near?.showPhoneKeyboard?.();
    return;
  }
  const grid=document.createElement('div');grid.className='kbShortcuts';kbBody.append(grid);
  const edit=kbButton(grid,kbEditing?'＋\n添加':'✎\n编辑',()=>{
    if(kbEditing){kbAdding=true;kbNameValue='';kbPage=0;kbSelected.clear();}
    else{kbDraft=kbShortcuts.slice();kbEditing=true;}
    kbRender();
  });edit.disabled=kbEditing&&kbDraft.length>=100;
  (kbEditing?kbDraft:kbShortcuts).forEach(([chord,name],i)=>{
    const b=kbButton(grid,[chord,name].filter(Boolean).join('\n'),()=>{
      if(kbEditing){kbDraft.splice(i,1);kbRender();return;}
      const seq=chord.split('+');kbPress(seq.pop(),seq);
    });
    if(kbEditing){b.className='kbRemove';b.ariaLabel='删除 '+chord;}
  });
}
let kbTouch=null;
kbBody.addEventListener('touchstart',e=>{kbTouch=e.touches.length===1?[e.touches[0].clientX,e.touches[0].clientY]:null;},{passive:true});
kbBody.addEventListener('touchend',e=>{
  if(!kbTouch||(!kbAdding&&kbTab!=='电脑键盘'))return;
  const dx=e.changedTouches[0].clientX-kbTouch[0],dy=e.changedTouches[0].clientY-kbTouch[1];kbTouch=null;
  if(Math.abs(dx)>55&&Math.abs(dx)>2*Math.abs(dy)){kbPage=dx<0?1:0;kbRender();}
},{passive:true});
