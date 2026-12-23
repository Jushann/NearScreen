const toolDefs={
  file:['文件传输','M3 17V5h7l2 3h9v5M12 16h9l-3-3m3 7h-9l3 3'],
  watch:['观看模式','M3 5h18v14H3z M10 9l5 3-5 3z'],
  terminal:['终端','M2 4h20v16H2z M6 9l3 3-3 3m6 0h5'],
  wake:['远程开机','M3 18V5h18v7M12 7v5m-3-3a4 4 0 1 0 6 0m0 12q0-5 6-6'],
  restart:['重启','M4 10a8 8 0 1 1 0 5M4 4v6h6'],
  shutdown:['关机','M12 2v10m-5-7a9 9 0 1 0 10 0'],
  more:['更多','M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z']
};
const defaults=['file','watch','terminal','wake','restart','shutdown'];
let order=defaults.slice(),editing=false,previewCap=false,fileChannel=null;
try{
  const saved=JSON.parse(localStorage.previewOrder||'null');
  if(Array.isArray(saved)&&saved.length===defaults.length&&defaults.every(id=>saved.includes(id)))order=saved;
}catch{}
function toolStatus(msg){
  el('fileStatus').textContent=msg;el('fileStatus').hidden=!msg;
}
function toolButton(id){
  const b=document.createElement('button');
  const [name,path]=toolDefs[id];
  b.innerHTML='<svg class="toolIcon" viewBox="0 0 24 24" aria-hidden="true"><path d="'+path+'"/></svg>';
  b.append(name);b.setAttribute('aria-label',name);
  b.disabled=id==='wake';
  if(b.disabled)b.title='当前电脑已开机';
  b.onclick=()=>runPreviewTool(id);
  return b;
}
function renderTools(){
  const bar=el('previewBar'),list=el('toolsList');
  bar.replaceChildren(...order.slice(0,3).concat('more').map(toolButton));
  list.replaceChildren();
  order.forEach((id,i)=>{
    const row=document.createElement('div');row.className='toolRow';
    const name=toolButton(id);name.className='toolName';name.disabled||=editing;row.append(name);
    if(editing)for(const delta of [-1,1]){
      const b=document.createElement('button');b.textContent=delta<0?'↑':'↓';
      b.setAttribute('aria-label',toolDefs[id][0]+(delta<0?'上移':'下移'));
      const to=i+delta;b.disabled=to<0||to>=order.length;
      b.onclick=()=>{[order[i],order[to]]=[order[to],order[i]];localStorage.previewOrder=JSON.stringify(order);renderTools();};
      row.append(b);
    }
    list.append(row);
  });
  el('toolOrder').textContent=editing?'完成':'调整顺序';
  if(deviceSelection)updateDeviceDetail();
}
function closeMoreTools(){
  editing=false;el('moreTools').hidden=true;window.Near?.toolsPage?.(false);renderTools();
}
function runPreviewTool(id){
  if(id==='more'){
    el('moreTools').hidden=false;window.Near?.toolsPage?.(true);renderTools();return;
  }
  closeMoreTools();
  if(deviceSelection){enterDevice(id);return;}
  if(id==='watch'){if(!viewOnly)toggleView();fullControl(true);return;}
  if(id==='file'&&pc?.features?.includes('file')){
    if(viewOnly||!pc.files){toolStatus('请关闭仅观看，并在电脑安全页允许文件传输及远程键盘。');return;}
    showTransfers();return;
  }
  if(!previewCap){toolStatus(pc?.usb?'当前 USB 共享端不支持此工具。':'此工具需要新版电脑端及电脑端键盘授权。');return;}
  if(viewOnly){toolStatus('请先在全屏操作菜单中关闭「仅观看」。');return;}
  if(id==='file'){el('filePanel').hidden=!el('filePanel').hidden;return;}
  if(id==='terminal'){send({type:id});fullControl(true);return;}
  if(['restart','shutdown'].includes(id)&&confirm('请求'+toolDefs[id][0]+'这台电脑？')){
    send({type:id});toolStatus('请在电脑上确认'+toolDefs[id][0]+'请求。');
  }
}
function resetPreviewActions(){
  if(fileChannel){fileChannel.close();fileChannel=null;}
  previewCap=false;closeMoreTools();el('filePanel').hidden=true;toolStatus('');
}
el('toolsBack').onclick=closeMoreTools;
el('toolOrder').onclick=()=>{editing=!editing;renderTools();};
el('uploadFile').onclick=()=>{if(!fileChannel)el('pickUpload').click();};
el('pickUpload').onchange=()=>{
  const file=el('pickUpload').files[0];el('pickUpload').value='';
  if(file)startFile(file);
};
el('downloadFile').onclick=()=>startFile(null);
function startFile(file){
  const limit=8*1024*1024;
  if(fileChannel||!pc||!previewCap||viewOnly)return;
  if(file&&file.size>limit){toolStatus('文件超过 8 MiB。');return;}
  const ch=pc.createDataChannel('preview-file');ch.binaryType='arraybuffer';fileChannel=ch;
  let count=0,size=null,name='',chunks=[],complete=false;
  toolStatus('等待电脑选择文件或保存位置…');
  ch.onopen=()=>ch.send(JSON.stringify({direction:file?'upload':'download',size:file?.size||0,name:file?.name||''}));
  ch.onclose=()=>{
    if(fileChannel===ch){fileChannel=null;if(!complete)toolStatus('传输已取消或连接中断。');}
  };
  ch.onmessage=async({data})=>{
    try{
      if(ch!==fileChannel)return;
      if(data==='done'){
        if(file){toolStatus('文件已发送到电脑。');}
        else{
          if(count!==size)throw Error();
          const reader=new FileReader();
          reader.onload=()=>{if(reader.result)Near.saveTransfer(name,String(reader.result).split(',')[1]||'');};
          reader.readAsDataURL(new Blob(chunks));toolStatus('请选择手机上的保存位置。');
        }
        complete=true;ch.close();return;
      }
      if(file){
        if(data!=='ready'&&data!=='ack')throw Error();
        if(count===file.size){ch.send('finish');return;}
        const block=await file.slice(count,count+16384).arrayBuffer();ch.send(block);count+=block.byteLength;
      }else{
        if(size===null){
          const meta=JSON.parse(data);size=meta.size;name=meta.name;
          if(!Number.isInteger(size)||size<0||size>limit||typeof name!=='string')throw Error();
        }else{
          if(!(data instanceof ArrayBuffer)||!data.byteLength||count+data.byteLength>size)throw Error();
          chunks.push(data);count+=data.byteLength;
        }
        ch.send('next');
      }
      toolStatus('文件传输 '+Math.floor(count*100/(file?.size||size||1))+'%');
    }catch{ch.close();}
  };
}
renderTools();
