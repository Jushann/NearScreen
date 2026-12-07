(() => {
  const root=document.documentElement, prefs=el('glassPrefs'), quality=el('glassQuality');
  const choices=['auto','ultra','balanced','fast','off'];
  quality.value=choices.includes(localStorage.glassQuality)?localStorage.glassQuality:'auto';
  for(const [key,label,defaultOn] of [['aurora','动态极光背景',true],['character','品牌角色展示',true],['motion','界面动画',true],['haptic','触觉反馈',false]]){
    const row=document.createElement('label'), input=document.createElement('input');
    row.className='switchrow';row.append(label,input);prefs.append(row);
    input.type='checkbox';input.checked=localStorage['glass_'+key]===undefined?defaultOn:localStorage['glass_'+key]==='true';
    input.onchange=()=>{localStorage['glass_'+key]=input.checked;refresh();};
    input.dataset.pref=key;
  }
  const reduce=matchMedia('(prefers-reduced-motion: reduce)');
  function refresh(){
    const glass=root.dataset.ui==='glass',session=!el('remote').hidden;
    prefs.hidden=!glass;
    for(const b of document.querySelectorAll('[data-style]'))b.setAttribute('aria-pressed',String(b.dataset.style===root.dataset.ui));
    if(!glass)return;
    let level=quality.value;
    if(level==='auto')level=navigator.hardwareConcurrency<5 || (navigator.deviceMemory||4)<4?'fast':'balanced';
    root.dataset.level=session && level!=='off'?'fast':level;
    for(const input of prefs.querySelectorAll('[data-pref]'))root.dataset[input.dataset.pref]=input.checked;
    root.dataset.animate=!session && !document.hidden && root.dataset.motion==='true' && !reduce.matches && window.Near?.motionAllowed?.()!==false;
  }
  for(const b of document.querySelectorAll('[data-style]'))b.onclick=()=>{
    root.dataset.ui=localStorage.uiStyle=b.dataset.style;window.Near?.saveUiStyle?.(b.dataset.style);refresh();applyAppearance();
  };
  quality.onchange=()=>{localStorage.glassQuality=quality.value;refresh();};
  new MutationObserver(refresh).observe(el('remote'),{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('visibilitychange',refresh);reduce.addListener(refresh);
  document.addEventListener('click',e=>{
    if(root.dataset.ui==='glass' && root.dataset.haptic==='true' && e.target.closest('button,label') && !e.target.closest('#stage'))window.Near?.glassHaptic?.();
  });
  const message=el('status'),hero=message.closest('.hero');
  function sessionState(){
    const value=message.textContent;
    hero.dataset.state=/失败|异常|超时|拒绝/.test(value)?'error':
      /正在|等待电脑|核对/.test(value)?'pending':!el('remote').hidden?'connected':'idle';
  }
  new MutationObserver(sessionState).observe(message,{childList:true,characterData:true,subtree:true});sessionState();
  const toolbar=el('rail'),fold=document.createElement('button');
  fold.id='glassRailToggle';fold.type='button';fold.setAttribute('aria-controls','rail');
  toolbar.after(fold);
  function setFolded(folded){
    toolbar.classList.toggle('glassFolded',folded);
    fold.textContent=folded?'‹':'›';
    fold.setAttribute('aria-expanded',String(!folded));
    fold.setAttribute('aria-label',folded?'展开远控工具栏':'收起远控工具栏');
  }
  fold.onclick=()=>{closeDrawer();setFolded(!toolbar.classList.contains('glassFolded'));};
  new MutationObserver(()=>{if(toolbar.hidden)setFolded(false);}).observe(toolbar,{attributes:true,attributeFilter:['hidden']});
  setFolded(false);
  const nav=document.querySelector('nav');
  function indicator(){
    nav.style.setProperty('--index',Math.max(0,Array.from(nav.children).findIndex(b=>b.getAttribute('aria-current')==='page')));
  }
  new MutationObserver(indicator).observe(nav,{subtree:true,attributes:true,attributeFilter:['aria-current']});indicator();refresh();
})();

// Keep the select as the business value and accessibility label in both themes.
(() => {
  const menu=document.createElement('div');
  menu.id='glassMenu';menu.hidden=true;document.body.append(menu);
  let owner=null,suspended=[];
  function close(){
    if(menu.hidden)return false;
    menu.hidden=true;for(const sibling of suspended)sibling.inert=false;suspended=[];owner?.setAttribute('aria-expanded','false');owner?.focus();owner=null;
    menu.replaceChildren();return true;
  }
  window.closeGlassOverlay=()=>close() || (!el('scanner').hidden && (stopScan(),true));
  function open(select){
    owner=select;
    const box=document.createElement('section'),title=document.createElement('h3');
    title.textContent=select.labels?.[0]?.firstChild?.textContent.trim() || select.getAttribute('aria-label') || '选择选项';
    box.setAttribute('role','listbox');box.setAttribute('aria-label',title.textContent);box.append(title);
    for(const option of select.options){
      const item=document.createElement('button');
      item.textContent=(option.selected?'✓　':'')+option.text;
      item.setAttribute('role','option');item.setAttribute('aria-selected',String(option.selected));item.disabled=option.disabled;
      item.onclick=()=>{const changed=select.value!==option.value;select.value=option.value;close();
        if(changed){select.dispatchEvent(new Event('input',{bubbles:true}));select.dispatchEvent(new Event('change',{bubbles:true}));}};
      box.append(item);
    }
    menu.replaceChildren(box);menu.hidden=false;
    suspended=Array.from(document.body.children).filter(e=>e!==menu && ['MAIN','NAV','SECTION'].includes(e.tagName) && !e.inert);
    suspended.forEach(e=>e.inert=true);
    select.setAttribute('aria-expanded','true');box.querySelector('[aria-selected=true]')?.focus();
  }
  menu.addEventListener('keydown',e=>{
    const items=Array.from(menu.querySelectorAll('button:not(:disabled)')),i=items.indexOf(document.activeElement);
    if(!items.length || !['Tab','ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
    e.preventDefault();
    const delta=e.key==='ArrowUp'||(e.key==='Tab' && e.shiftKey)?-1:1;
    items[e.key==='Home'?0:e.key==='End'?items.length-1:(i+delta+items.length)%items.length].focus();
  });
  menu.onclick=e=>{if(e.target===menu)close();};
  for(const name of ['pointerdown','mousedown','click','keydown'])document.addEventListener(name,e=>{
    if(e.key==='Escape' && close()){e.preventDefault();return;}
    if(document.documentElement.dataset.ui!=='glass' || e.target.tagName!=='SELECT' || e.target.disabled)return;
    if(name==='keydown' && !['Enter',' ','ArrowDown','ArrowUp'].includes(e.key))return;
    e.preventDefault();if(name==='click'||name==='keydown')open(e.target);
  },true);
})();
