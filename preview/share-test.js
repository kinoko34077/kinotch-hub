'use strict';
// Fixed public comparison target: no user-supplied URL, new permission or upload.
const target=document.querySelector('#test-url');
const url=target.href,title='5D Gomoku';
const buttons=[...document.querySelectorAll('[data-share-case]')];
const fileButton=buttons.find(button=>button.dataset.shareCase==='file-url');
const imageStatus=document.querySelector('#image-status'),result=document.querySelector('#share-result');
let imageFile=null,busy=false;
function updateButtons(){
  for(const button of buttons)button.disabled=busy||(button===fileButton&&!imageFile);
}
async function prepareImage(){
  try{
    // Prepare before user activation: never await a network request in the share click.
    const response=await fetch(document.querySelector('#test-icon').src);
    if(!response.ok)throw new Error('HTTP '+response.status);
    const blob=await response.blob();
    if(blob.type!=='image/png'||!blob.size)throw new Error('PNG取得不可');
    imageFile=new File([blob],'5D-Gomoku.png',{type:'image/png'});
    imageStatus.textContent='添付用PNG準備完了';
  }catch(error){imageStatus.textContent='PNG取得失敗：'+error.message+'（A・B・Dは使用可能）';}
  updateButtons();
}
for(const button of buttons)button.addEventListener('click',async()=>{
  if(busy)return;
  const mode=button.dataset.shareCase;
  const payload=mode==='title-url'?{title,url}:mode==='url'?{url}:imageFile?{url,files:[imageFile]}:null;
  const label=mode==='title-url'?'A':mode==='url'?'B':'C';
  if(!payload)return;
  if(typeof navigator.share!=='function'){result.textContent=label+'：Web Share API非対応';return;}
  if(mode==='file-url'&&typeof navigator.canShare==='function'&&!navigator.canShare(payload)){result.textContent=label+'：このデータ形式は共有非対応';return;}
  busy=true;updateButtons();result.textContent=label+'：共有呼出中';
  try{
    await navigator.share(payload);
    result.textContent=label+'：共有API完了（画像表示は目視で判定）';
  }catch(error){
    result.textContent=label+'：'+(error?.name==='AbortError'?'取消':(error?.name||'Error')+' '+(error?.message||'共有失敗'));
  }finally{busy=false;updateButtons();}
});
prepareImage();
