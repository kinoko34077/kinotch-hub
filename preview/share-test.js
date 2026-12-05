'use strict';
// Fixed public comparison target. All variants derive from the same public PNG.
const target=document.querySelector('#test-url');
const url=target.href,title='5D Gomoku';
const buttons=[...document.querySelectorAll('[data-share-case]')];
const imageStatus=document.querySelector('#image-status'),formatStatus=document.querySelector('#format-status'),result=document.querySelector('#share-result');
const cases={
  'title-url':{label:'A',data:{title,url}},
  url:{label:'B',data:{url}},
  'file-url':{label:'C',data:{url},format:'png'},
  text:{label:'E',data:{text:url}},
  'text-png':{label:'F',data:{text:url},format:'png'},
  png:{label:'G',data:{},format:'png'},
  jpeg:{label:'H',data:{},format:'jpeg'},
  ico:{label:'I',data:{},format:'ico'},
  'title-text-png':{label:'J',data:{title,text:url},format:'png'},
  'url-jpeg':{label:'K',data:{url},format:'jpeg'},
  'url-ico':{label:'L',data:{url},format:'ico'}
};
const files={};
let busy=false;
function updateButtons(){
  for(const button of buttons){
    const test=cases[button.dataset.shareCase];
    button.disabled=busy||!!(test.format&&!files[test.format]);
  }
}
function canvasFor(image,size){
  const canvas=document.createElement('canvas');canvas.width=canvas.height=size;
  const ctx=canvas.getContext('2d');
  if(!ctx)throw new Error('Canvas非対応');
  // White matte for JPEG; retain alpha for PNG/ICO.
  return {canvas,ctx};
}
function encode(canvas,type){
  return new Promise((resolve,reject)=>canvas.toBlob(blob=>{
    if(blob&&blob.type===type&&blob.size)resolve(blob);
    else reject(new Error(type+'変換非対応'));
  },type,0.95));
}
async function prepareJpeg(image){
  const {canvas,ctx}=canvasFor(image,512);
  ctx.fillStyle='#fff';ctx.fillRect(0,0,512,512);ctx.drawImage(image,0,0,512,512);
  files.jpeg=new File([await encode(canvas,'image/jpeg')],'5D-Gomoku.jpg',{type:'image/jpeg'});
}
async function prepareIco(image){
  const {canvas,ctx}=canvasFor(image,256);
  ctx.drawImage(image,0,0,256,256);
  const png=await encode(canvas,'image/png');
  // ICONDIR (6 bytes), ICONDIRENTRY (16 bytes), PNG payload.
  // Width/height byte 0 represents 256; offsets and lengths are little endian.
  const header=new ArrayBuffer(22),view=new DataView(header);
  view.setUint16(2,1,true);view.setUint16(4,1,true);
  view.setUint16(10,1,true);view.setUint16(12,32,true);
  view.setUint32(14,png.size,true);view.setUint32(18,22,true);
  files.ico=new File([header,png],'5D-Gomoku.ico',{type:'image/x-icon'});
}
async function prepareImage(){
  let blob;
  try{
    const response=await fetch(document.querySelector('#test-icon').src);
    if(!response.ok)throw new Error('HTTP '+response.status);
    blob=await response.blob();
    if(blob.type!=='image/png'||!blob.size)throw new Error('PNG取得不可');
    files.png=new File([blob],'5D-Gomoku.png',{type:'image/png'});
    imageStatus.textContent='添付用PNG準備完了';
  }catch(error){
    imageStatus.textContent='PNG取得失敗：'+error.message+'（A・B・D・Eは使用可能）';
    formatStatus.textContent='JPEG・ICO準備不可：元画像なし';
    updateButtons();return;
  }
  updateButtons();
  // Use the already fetched bytes; no extra network request or CSP relaxation.
  // FileReader data URLs would require an img-src exception; createImageBitmap avoids it.
  let image;
  try{
    image=await createImageBitmap(blob);
    const results=await Promise.allSettled([prepareJpeg(image),prepareIco(image)]);
    formatStatus.textContent=results.map((r,i)=>
      ['JPEG','ICO'][i]+(r.status==='fulfilled'?'準備完了':'準備失敗：'+r.reason.message)
    ).join(' ／ ');
  }catch(error){formatStatus.textContent='JPEG・ICO準備失敗：'+error.message;}
  finally{image?.close();updateButtons();}
}
for(const button of buttons)button.addEventListener('click',async()=>{
  if(busy)return;
  const {label,data,format}=cases[button.dataset.shareCase];
  if(format&&!files[format])return;
  const payload=format?{...data,files:[files[format]]}:{...data};
  if(typeof navigator.share!=='function'){result.textContent=label+'：Web Share API非対応';return;}
  if(format&&typeof navigator.canShare==='function'&&!navigator.canShare(payload)){result.textContent=label+'：このデータ形式は共有非対応';return;}
  busy=true;updateButtons();result.textContent=label+'：共有呼出中';
  try{
    await navigator.share(payload);
    result.textContent=label+'：共有API完了（画像表示は目視で判定）';
  }catch(error){
    result.textContent=label+'：'+(error?.name==='AbortError'?'取消':(error?.name||'Error')+' '+(error?.message||'共有失敗'));
  }finally{busy=false;updateButtons();}
});
prepareImage();
