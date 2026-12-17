'use strict';
const diagnostic=location.hash==='#fixture';
const initialApps=()=>diagnostic?[CatalogRuntime.fixture]:[];
let apps=initialApps(),snapshot=null,refreshing=false,lastRefresh=0;
const home=document.querySelector('#home'),stage=document.querySelector('#stage'),surface=document.querySelector('#surface'),back=document.querySelector('#back');
const menu=document.querySelector('#app-menu'),menuTitle=document.querySelector('#menu-title'),menuNote=document.querySelector('#menu-note');
const openButton=document.querySelector('#menu-open'),shareButton=document.querySelector('#menu-share'),browserLink=document.querySelector('#menu-browser');
const manualShare=document.querySelector('#manual-share'),shareUrl=document.querySelector('#share-url'),feedback=document.querySelector('#feedback');
const detailToggle=document.querySelector('#menu-details'),detailPanel=document.querySelector('#app-details');
const detailIcon=document.querySelector('#detail-icon'),detailName=document.querySelector('#detail-name'),detailCategory=document.querySelector('#detail-category'),detailDescription=document.querySelector('#detail-description'),detailUrl=document.querySelector('#detail-url'),detailRepo=document.querySelector('#detail-repo'),detailNoRepo=document.querySelector('#detail-no-repo'),detailRepoDescription=document.querySelector('#detail-repo-description');
const previewCard=document.querySelector('#context-preview'),actionCard=document.querySelector('#context-actions');
let detailIconSource=null;
const detailsReady=!!(detailPanel&&detailCategory&&detailDescription&&detailUrl&&detailRepo);
if(detailToggle)detailToggle.hidden=true;
function setDetailsOpen(open){
  if(!detailsReady)return;
  detailPanel.hidden=!open;
  if(open&&selected)updateDetails(selected.app);
}
function updateDetails(app){
  const set=(node,value)=>{if(node&&node.textContent!==value)node.textContent=value;};
  set(detailName,app.title);set(detailCategory,app.category||'');
  detailCategory.hidden=!app.category;
  set(detailDescription,app.description||'説明は未登録です');
  const url=appUrl(app);
  if(detailUrl.href!==url)detailUrl.href=url;
  set(detailUrl,url.replace(/^https:\/\//,''));
  detailRepo.hidden=!app.repository;
  if(detailNoRepo)detailNoRepo.hidden=!!app.repository;
  if(app.repository){const href='https://github.com/'+app.repository;if(detailRepo.href!==href)detailRepo.href=href;set(detailRepo,app.repository);}
  else{detailRepo.removeAttribute('href');set(detailRepo,'');}
  set(detailRepoDescription,app.repositoryDescription||'');
  const source=selected?.button.querySelector('.app-icon');
  if(detailIcon&&source&&detailIconSource!==source){
    detailIconSource=source;detailIcon.replaceChildren(createAppIcon(app));
  }
}
let sourceButton=null,selected=null,press=null,blockedClick=null,backdropPressed=false;
function currentApp(app){return app&&apps.find(a=>a.id===app.id&&a.url===app.url);}
function eligible(app){return !!currentApp(app);}
const dock=document.querySelector('#home-dock'),handle=document.querySelector('#home-handle');
let dockGesture=null,backPress=null;
function expandHome(expanded){
  dock.dataset.expanded=String(expanded);back.hidden=!expanded;handle.setAttribute('aria-expanded',String(expanded));
  handle.setAttribute('aria-label',expanded?'ホーム操作を折り畳む':'ホーム操作を展開');
  handle.textContent=dock.dataset.side==='left'?(expanded?'‹':'›'):(expanded?'›':'‹');
  if(!expanded&&document.activeElement===back)handle.focus({preventScroll:true});
}
function setDockSide(side){dock.dataset.side=side;expandHome(!back.hidden);}
handle.addEventListener('pointerdown',e=>{
  if(!e.isPrimary||e.button!==0)return;
  dockGesture={id:e.pointerId,x:e.clientX,y:e.clientY,top:dock.getBoundingClientRect().top+dock.getBoundingClientRect().height/2,vertical:false,moved:false};
  handle.setPointerCapture(e.pointerId);
});
handle.addEventListener('pointermove',e=>{
  const g=dockGesture;if(!g||g.id!==e.pointerId)return;
  const dx=e.clientX-g.x,dy=e.clientY-g.y;
  if(Math.hypot(dx,dy)>10)g.moved=true;
  if(g.vertical||(Math.abs(dy)>10&&Math.abs(dy)>Math.abs(dx)*1.25)){
    g.vertical=true;
    dock.style.setProperty('--dock-y',Math.max(0,Math.min(100,(g.top+dy)/Math.max(1,stage.clientHeight)*100))+'%');
  }
});
handle.addEventListener('pointerup',e=>{
  const g=dockGesture;if(!g||g.id!==e.pointerId)return;
  dockGesture=null;
  const dx=e.clientX-g.x,dy=e.clientY-g.y;
  if(g.vertical)return;
  if(Math.abs(dx)>24&&Math.abs(dx)>Math.abs(dy)*1.25){
    const inward=dock.dataset.side==='left'?dx:-dx;
    if(inward>stage.clientWidth*.55){setDockSide(dock.dataset.side==='left'?'right':'left');}
    else expandHome(inward>0);
  }else if(!g.moved&&Math.hypot(dx,dy)<=10){expandHome(back.hidden);}
});
for(const name of ['pointercancel','lostpointercapture'])handle.addEventListener(name,e=>{
  if(dockGesture?.id===e.pointerId)dockGesture=null;
});
// Pointer taps are handled exactly once by pointerup. Keyboard/AT clicks
// have no pointing device; do not rely on synthesized touch click delivery.
handle.addEventListener('click',e=>{
  if(e.detail===0&&!e.pointerType)expandHome(back.hidden);
});
handle.addEventListener('keydown',e=>{
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();setDockSide(e.key==='ArrowLeft'?'left':'right');}
});

function loadFrame(app){
  const frame=document.createElement('iframe');
  frame.title=app.title;frame.setAttribute('sandbox',(typeof CatalogRuntime.launchSandbox==='function'?CatalogRuntime.launchSandbox(app,location.origin):'allow-scripts'));frame.referrerPolicy='no-referrer';
  const allow=typeof CatalogRuntime.launchAllow==='function'?CatalogRuntime.launchAllow(app,location.origin):'';
  if(allow)frame.setAttribute('allow',allow);
  frame.src=appUrl(app);
  surface.replaceChildren(frame);
}
function appUrl(app){return new URL(app.url,document.baseURI).href;}
function launch(app,button){
  app=currentApp(app);if(!app)return;
  sourceButton=button;
  loadFrame(app);recordLaunch(app);home.hidden=true;stage.hidden=false;expandHome(false);handle.focus({preventScroll:true});
}
function returnHome(){if(stage.hidden)return;backPress=null;surface.replaceChildren();stage.hidden=true;home.hidden=false;const id=sourceButton?.dataset.appId;expandHome(false);renderApps();([...document.querySelectorAll('#apps button:not([hidden])')].find(b=>b.dataset.appId===id)||searchInput)?.focus();sourceButton=null;}
function clearPress(){if(press){clearTimeout(press.timer);press=null;}}
function positionMenu(){
  if(!menu.open||!selected)return;
  const r=selected.button.getBoundingClientRect(),w=window.innerWidth,h=window.innerHeight;
  const pad=getComputedStyle(home),left=Math.max(12,parseFloat(pad.paddingLeft)||0),right=Math.max(12,parseFloat(pad.paddingRight)||0),top=Math.max(12,parseFloat(pad.paddingTop)||0),bottom=Math.max(12,parseFloat(pad.paddingBottom)||0);
  const clamp=(x,lo,hi)=>Math.max(lo,Math.min(x,Math.max(lo,hi)));
  const gap=8,side=!!(previewCard&&actionCard&&w-left-right>=560&&h<520);
  menu.dataset.placement=side?'side':'stack';menu.style.setProperty('--context-gap',gap+'px');
  menu.style.maxWidth=Math.max(0,w-left-right)+'px';
  menu.style.maxHeight=Math.max(0,h-top-bottom)+'px';
  let m=menu.getBoundingClientRect(),x=r.left+r.width/2-m.width/2,y;
  if(side){
    const before=r.left-left,after=w-right-r.right;
    if(after>=m.width+gap&&after>=before)x=r.right+gap;
    else if(before>=m.width+gap)x=r.left-m.width-gap;
    y=r.top+r.height/2-m.height/2;
  }else{
    const before=r.top-top,after=h-bottom-r.bottom;
    const p=previewCard?.getBoundingClientRect(),a=actionCard?.getBoundingClientRect();
    if(p&&a&&before>=p.height+gap&&after>=a.height+gap){
      menu.dataset.placement='split';menu.style.setProperty('--context-gap',(r.height+gap*2)+'px');
      m=menu.getBoundingClientRect();y=r.top-gap-p.height;
    }else if(before>=m.height+gap&&(before>=after||after<m.height+gap)){
      menu.dataset.placement='above';y=r.top-m.height-gap;
    }else if(after>=m.height+gap){
      menu.dataset.placement='below';y=r.bottom+gap;
    }else{
      y=r.top+r.height/2-m.height/2;
    }
  }
  menu.style.left=clamp(x,left,w-right-m.width)+'px';
  menu.style.top=clamp(y,top,h-bottom-m.height)+'px';
}
window.addEventListener('resize',positionMenu);
function showMenu(app,button){
  app=currentApp(app);if(menu.open||!app||button.hidden)return;
  clearPress();selected={app,button};button.setAttribute('aria-expanded','true');
  menuTitle.textContent=app.title;menuNote.textContent=app.note;browserLink.href=appUrl(app);openButton.hidden=false;
  manualShare.hidden=true;setDetailsOpen(true);feedback.textContent='';backdropPressed=false;
  updateFavoriteAction(app);
  menu.showModal();
  positionMenu();menu.scrollTop=0;
  openButton.focus({preventScroll:true});
}
function closeMenu(restoreFocus=true){
  const old=selected;selected=null;setDetailsOpen(false);
  old?.button.setAttribute('aria-expanded','false');
  if(menu.open)menu.close();
  if(detailIcon){detailIcon.replaceChildren();detailIconSource=null;}
  if(restoreFocus&&!home.hidden)old?.button.focus();
}
menu.addEventListener('cancel',e=>{e.preventDefault();closeMenu();});
menu.addEventListener('close',()=>{if(!menu.open&&selected)closeMenu();});
const outsideCards=target=>target===menu||(previewCard&&actionCard&&target instanceof Element&&!target.closest('#context-preview,#context-actions'));
menu.addEventListener('pointerdown',e=>{backdropPressed=outsideCards(e.target);});
menu.addEventListener('click',e=>{if(outsideCards(e.target)&&backdropPressed)closeMenu();backdropPressed=false;});
document.querySelector('#menu-cancel').addEventListener('click',()=>closeMenu());
openButton.addEventListener('click',()=>{if(!selected||!eligible(selected.app))return;const {app,button}=selected;closeMenu(false);launch(app,button);});
function openSelectedInBrowser(e){if(!selected||!eligible(selected.app)){e.preventDefault();return;}recordLaunch(selected.app);closeMenu();renderApps();}
browserLink.addEventListener('click',openSelectedInBrowser);
detailUrl?.addEventListener('click',openSelectedInBrowser);
shareButton.addEventListener('click',async()=>{
  if(!selected||!eligible(selected.app)){return;}const current=selected,url=appUrl(current.app);
  if(typeof navigator.share==='function'){
    try{await navigator.share({text:url});if(selected===current&&menu.open)closeMenu();return;}
    catch(e){if(e?.name==='AbortError')return;}
  }
  try{if(!navigator.clipboard?.writeText)throw new Error('unavailable');await navigator.clipboard.writeText(url);if(selected===current&&menu.open){closeMenu();feedback.textContent='リンクをコピーしました';}}
  catch{if(selected===current&&menu.open){manualShare.hidden=false;shareUrl.value=url;positionMenu();shareUrl.focus();shareUrl.select();}}
});
const appList=document.querySelector('#apps');
// One launcher, two presentation scopes. The stable repository ID groups
// all its tools without granting any new admission or launch capability.
const miscRepositoryPrefix='repo:1495018740:';
const launcherEntries=items=>items.filter(app=>app.id!==miscRepositoryPrefix+'main');
const groupOf=app=>app.id.startsWith(miscRepositoryPrefix)?'tools':'apps';
const scopeControl=document.querySelector('#launcher-scopes');
const scopeButtons=[...scopeControl?.querySelectorAll('button[data-scope]')||[]];
const scopesReady=scopeButtons.length===2&&!diagnostic;
let activeScope=scopesReady&&location.hash==='#tools'?'tools':'apps',scopesSeen=activeScope==='tools';
const scopeFilters=new Map();
const inScope=app=>!scopesReady||groupOf(app)===activeScope;
const scopedApps=()=>apps.filter(inScope);
function updateScopeControls(){
  if(!scopesReady)return;
  scopesSeen||=apps.some(app=>groupOf(app)==='tools');
  if(scopeControl.hidden===scopesSeen)scopeControl.hidden=!scopesSeen;
  for(const button of scopeButtons){
    const disabled=manualDraft!==null;
    if(button.disabled!==disabled)button.disabled=disabled;
    const pressed=String(button.dataset.scope===activeScope);
    if(button.getAttribute('aria-pressed')!==pressed)button.setAttribute('aria-pressed',pressed);
  }
  const label=activeScope==='tools'?'Misc Tools一覧':'アプリ一覧';
  if(appList.getAttribute('aria-label')!==label)appList.setAttribute('aria-label',label);
}
function switchScope(scope,writeURL=true){
  if(!scopesReady||!['apps','tools'].includes(scope)||scope===activeScope||manualDraft!==null)return;
  scopeFilters.set(activeScope,{query:searchInput?.value||'',view:viewControl?.value||'all'});
  if(press)blockedClick=press.button;clearPress();
  activeScope=scope;scopesSeen=true;
  const filters=scopeFilters.get(scope)||{query:'',view:'all'};
  if(searchInput)searchInput.value=filters.query;
  if(organizationReady)updateViewCategories(filters.view);
  if(writeURL)try{history.replaceState(history.state,'',scope==='tools'?'#tools':location.pathname+location.search);}catch{}
  renderApps();
}
const searchInput=document.querySelector('#app-query'),searchClear=document.querySelector('#search-clear'),searchStatus=document.querySelector('#search-status');
function normalizeSearch(value){return value.normalize('NFKC').toLowerCase();}
function searchTerms(){return normalizeSearch(searchInput?.value||'').trim().split(/\s+/u).filter(Boolean);}
// Launcher preferences are local, independent of catalog admission and URLs.
const organization=document.querySelector('#app-organization'),viewControl=document.querySelector('#app-view'),sortControl=document.querySelector('#app-sort'),favoriteAction=document.querySelector('#menu-favorite'),historyReset=document.querySelector('#history-reset');
const organizationReady=!!(organization&&viewControl&&sortControl&&favoriteAction&&historyReset);
const categoryOptions=document.querySelector('#app-categories');
const manualTools=document.querySelector('#manual-tools'),manualEdit=document.querySelector('#manual-edit'),manualSave=document.querySelector('#manual-save'),manualCancel=document.querySelector('#manual-cancel'),manualReset=document.querySelector('#manual-reset'),manualHelp=document.querySelector('#manual-help');
const manualReady=!!(organizationReady&&manualTools&&manualEdit&&manualSave&&manualCancel&&manualReset&&manualHelp&&sortControl.querySelector('option[value="manual"]'));
let manualDraft=null,manualSelectedId=null,manualDrag=null;
const layoutToggle=document.querySelector('#layout-toggle'),themeToggle=document.querySelector('#theme-toggle');
const themeModes=['dark','light','system'],themeLabels={dark:'ダーク',light:'ライト',system:'OS連動'},themeIcons={dark:'☾',light:'☀',system:'◐'};
const systemTheme=matchMedia('(prefers-color-scheme: dark)');
const preferencesKey='kinotch-hub.preferences.v1';
const validPreferenceId=id=>typeof id==='string'&&id.length<=256&&/^repo:[1-9][0-9]*:[a-z0-9][a-z0-9-]*$/.test(id);
function emptyPreferences(){return {favorites:new Set(),history:new Map(),manualOrder:[],manualActive:false,layout:'grid',theme:'dark'};}
function decodePreferences(raw){
  const p=emptyPreferences();
  try{
    if(!raw||raw.length>2000000)return p;
    const value=JSON.parse(raw);
    if(value?.version!==1)return p;
    if(Array.isArray(value.favorites))for(const id of value.favorites.slice(0,4000))if(validPreferenceId(id))p.favorites.add(id);
    if(Array.isArray(value.manualOrder))p.manualOrder=[...new Set(value.manualOrder.slice(0,4000).filter(validPreferenceId))];
    p.manualActive=value.manualActive===true;
    p.layout=value.layout==='list'?'list':'grid';
    p.theme=themeModes.includes(value.theme)?value.theme:'dark';
    if(Array.isArray(value.history))for(const pair of value.history.slice(0,4000)){
      if(Array.isArray(pair)&&pair.length===2&&validPreferenceId(pair[0])&&Number.isSafeInteger(pair[1])&&pair[1]>0&&!p.history.has(pair[0]))p.history.set(pair[0],pair[1]);
    }
  }catch{}
  return p;
}
let lastPreferenceRaw=null,preferences=emptyPreferences();
function refreshPreferences(){
  if(!organizationReady)return;
  try{
    const raw=localStorage.getItem(preferencesKey);
    if(raw!==lastPreferenceRaw){preferences=decodePreferences(raw);lastPreferenceRaw=raw;}
  }catch{}
}
function savePreferences(){
  const raw=JSON.stringify({version:1,favorites:[...preferences.favorites],history:[...preferences.history],manualOrder:preferences.manualOrder,manualActive:preferences.manualActive,layout:preferences.layout,theme:preferences.theme});
  try{localStorage.setItem(preferencesKey,raw);lastPreferenceRaw=raw;}
  catch{feedback.textContent='端末に保存できません。この画面内でのみ保持します';}
}
function recordLaunch(app){
  if(!organizationReady||!validPreferenceId(app.id))return;
  refreshPreferences();
  const count=Math.min(Number.MAX_SAFE_INTEGER,(preferences.history.get(app.id)||0)+1);
  preferences.history.delete(app.id);
  preferences.history=new Map([[app.id,count],...preferences.history]);
  if(preferences.history.size>4000)preferences.history.delete([...preferences.history.keys()].at(-1));
  savePreferences();
}
function updateFavoriteAction(app){
  if(!favoriteAction)return;
  favoriteAction.hidden=!organizationReady||!validPreferenceId(app?.id);
  if(!favoriteAction.hidden)favoriteAction.textContent=preferences.favorites.has(app.id)?'お気に入りから解除':'お気に入りに追加';
}
function sequenceFor(items,order){
  const available=items.filter(app=>validPreferenceId(app.id)).map(app=>app.id);
  const present=new Set(available),kept=[...new Set(order.filter(id=>present.has(id)))],known=new Set(kept);
  return [...kept,...available.filter(id=>!known.has(id))];
}
function manualSequence(order=manualDraft??preferences.manualOrder){return sequenceFor(scopedApps(),order);}
function mergeScopeOrder(scoped,global=sequenceFor(apps,preferences.manualOrder)){
  const ids=new Set(scoped);let i=0;
  return global.map(id=>ids.has(id)?scoped[i++]:id);
}
function clearManualDrag(){
  if(!manualDrag)return;
  const {button,id,target}=manualDrag;manualDrag=null;
  target?.removeAttribute('data-drop-target');
  if(button.hasPointerCapture(id))button.releasePointerCapture(id);
}
function moveManual(from,to){
  if(manualDraft===null||from===to)return;
  const ids=manualSequence(),a=ids.indexOf(from),b=ids.indexOf(to);
  if(a<0||b<0)return;
  ids.splice(a,1);ids.splice(b,0,from);manualDraft=ids;manualSelectedId=null;
  renderApps();renderedTiles.get(from)?.button.focus({preventScroll:true});
}
function manualTap(id){
  if(!validPreferenceId(id))return;
  if(manualSelectedId&&manualSelectedId!==id){moveManual(manualSelectedId,id);return;}
  manualSelectedId=manualSelectedId===id?null:id;renderApps();
}
function updateManualControls(){
  if(!manualReady)return;
  const active=sortControl.value==='manual',full=viewControl.value==='all'&&!searchTerms().length;
  if(manualDraft!==null&&(!active||!full)){clearManualDrag();manualDraft=null;manualSelectedId=null;}
  const editing=manualDraft!==null,available=scopedApps().some(app=>validPreferenceId(app.id));
  if(manualSelectedId&&!apps.some(a=>a.id===manualSelectedId))manualSelectedId=null;
  manualTools.hidden=!active;manualTools.toggleAttribute('data-editing',editing);
  appList.toggleAttribute('data-editing',editing);
  manualEdit.hidden=editing;manualEdit.disabled=!full||!available;
  manualSave.hidden=manualCancel.hidden=manualReset.hidden=!editing;
  manualHelp.textContent=editing?'ドラッグ、または移動元と移動先を順にタップ。矢印キーでも移動できます。':!full?'全件表示・検索なしで配置を編集できます。':'';
  manualHelp.hidden=!manualHelp.textContent;
  viewControl.disabled=sortControl.disabled=editing;
  if(searchInput)searchInput.disabled=editing;
}
function finishManual(save){
  if(manualDraft===null)return;
  clearManualDrag();
  if(save){
    const order=manualSequence();refreshPreferences();
    preferences.manualOrder=mergeScopeOrder(order).slice(0,4000);preferences.manualActive=true;savePreferences();
  }
  manualDraft=null;manualSelectedId=null;renderApps();manualEdit.focus({preventScroll:true});
}
function orderedApps(){
  const sort=sortControl?.value;
  if(sort==='manual'&&manualReady){
    const rank=new Map(mergeScopeOrder(manualSequence()).map((id,i)=>[id,i]));
    return [...apps].sort((a,b)=>(rank.get(a.id)??-1)-(rank.get(b.id)??-1));
  }
  if(sort!=='recent'&&sort!=='frequency')return apps;
  const rank=new Map([...preferences.history.keys()].map((id,i)=>[id,i]));
  const recent=id=>rank.get(id)??Infinity;
  return [...apps].sort((a,b)=>sort==='frequency'?
    (preferences.history.get(b.id)||0)-(preferences.history.get(a.id)||0):
    (recent(a.id)===recent(b.id)?0:recent(a.id)<recent(b.id)?-1:1));
}
function updateViewCategories(old=viewControl?.value||'all'){
  if(!organizationReady||!categoryOptions)return;
  const catalogApps=scopedApps().filter(app=>validPreferenceId(app.id));
  const labels=new Set(catalogApps.map(app=>app.category).filter(Boolean));
  if(old.startsWith('category:'))labels.add(old.slice('category:'.length));
  const options=[...labels].sort((a,b)=>a.localeCompare(b,'ja')).map(label=>['category:'+label,label]);
  if(catalogApps.some(app=>!app.category)||old==='unclassified')options.push(['unclassified','未分類']);
  const signature=JSON.stringify(options);
  if(categoryOptions.dataset.signature===signature){if(viewControl.value!==old)viewControl.value=old;return;}
  categoryOptions.dataset.signature=signature;
  categoryOptions.replaceChildren(...options.map(([value,label])=>{
    const option=document.createElement('option');option.value=value;option.textContent=label;return option;
  }));
  categoryOptions.hidden=!options.length;
  viewControl.value=old;
}
let renderedTiles=new Map();
function sameAppearance(a,b){return a.url===b.url&&a.title===b.title&&a.iconUrl===b.iconUrl&&a.glyph===b.glyph&&a.alias===b.alias;}
function createAppIcon(app){
  const icon=document.createElement('span');icon.className='app-icon';icon.setAttribute('aria-hidden','true');
  const glyph=document.createElement('span');glyph.className='glyph';glyph.textContent=app.glyph;icon.append(glyph);
  if(app.iconUrl){const img=document.createElement('img');img.alt='';img.draggable=false;img.referrerPolicy='no-referrer';img.hidden=true;
    img.addEventListener('load',()=>{img.hidden=false;glyph.hidden=true;});
    img.addEventListener('error',()=>{img.hidden=true;glyph.hidden=false;});img.src=app.iconUrl;icon.append(img);}
  return icon;
}
function createTile(app){
  const button=document.createElement('button');button.type='button';button.className='tile';button.dataset.appId=app.id; if(app.alias)button.dataset.alias=app.alias;
  button.setAttribute('aria-haspopup','dialog');button.setAttribute('aria-expanded','false');button.setAttribute('aria-describedby','gesture-hint');
  const title=document.createElement('span');title.className='app-name';title.textContent=app.title;button.append(createAppIcon(app),title);
  button.addEventListener('pointerdown',e=>{
    blockedClick=null;clearPress();
    if(manualDraft!==null){
      if(!e.isPrimary||e.button!==0||!validPreferenceId(app.id)||manualDrag)return;
      manualDrag={id:e.pointerId,x:e.clientX,y:e.clientY,button,moved:false,target:null};
      button.setPointerCapture(e.pointerId);return;
    }
    if(!e.isPrimary||e.button!==0||e.pointerType==='mouse')return;
    const p={id:e.pointerId,x:e.clientX,y:e.clientY,button,timer:0};
    p.timer=setTimeout(()=>{if(press!==p)return;blockedClick=button;showMenu(app,button);},500);press=p;
  });
  button.addEventListener('pointermove',e=>{
    const d=manualDrag;if(!d||d.button!==button||d.id!==e.pointerId)return;
    if(Math.hypot(e.clientX-d.x,e.clientY-d.y)>10)d.moved=true;
    if(!d.moved)return;
    const hit=document.elementFromPoint(e.clientX,e.clientY)?.closest('.tile');
    const target=hit&&hit!==button&&appList.contains(hit)&&!hit.hidden&&validPreferenceId(hit.dataset.appId)?hit:null;
    if(d.target!==target){d.target?.removeAttribute('data-drop-target');d.target=target;target?.setAttribute('data-drop-target','');}
  });
  button.addEventListener('pointerup',e=>{
    const d=manualDrag;if(!d||d.button!==button||d.id!==e.pointerId)return;
    const moved=d.moved,target=d.target?.dataset.appId;clearManualDrag();
    if(moved){blockedClick=button;if(target)moveManual(app.id,target);}
  });
  for(const name of ['pointercancel','lostpointercapture'])button.addEventListener(name,e=>{
    if(manualDrag?.button===button&&manualDrag.id===e.pointerId)clearManualDrag();
  });
  // A completed tile long press opens a modal before touchend.
  // Cancel its compatibility click so releasing the original touch cannot activate a menu item.
  button.addEventListener('touchend',e=>{if(menu.open&&blockedClick===button&&e.cancelable)e.preventDefault();},{passive:false});
  button.addEventListener('contextmenu',e=>{e.preventDefault();clearPress();blockedClick=button;if(manualDraft===null)showMenu(app,button);});
  button.addEventListener('keydown',e=>{
    if(manualDraft!==null){
      const offset=({ArrowLeft:-1,ArrowUp:-1,ArrowRight:1,ArrowDown:1})[e.key];
      if(offset){e.preventDefault();const ids=manualSequence(),index=ids.indexOf(app.id);if(index>=0&&ids[index+offset])moveManual(app.id,ids[index+offset]);}
      if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10'))e.preventDefault();
      return;
    }
    if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10')){e.preventDefault();showMenu(app,button);}
  });
  button.addEventListener('click',e=>{
    if(manualDraft!==null){if(!button.hidden&&blockedClick!==button&&eligible(app))manualTap(app.id);blockedClick=null;return;}
    if(button.hidden||menu.open||(blockedClick===button&&e.detail!==0)){blockedClick=null;return;}launch(app,button);
  });
  return button;
}
function updateLayout(){
  if(!layoutToggle)return;
  const list=preferences.layout==='list';
  appList.toggleAttribute('data-list',list);
  layoutToggle.hidden=false;
  const disabled=manualDraft!==null,label=list?'▦ グリッド':'☰ リスト';
  if(layoutToggle.disabled!==disabled)layoutToggle.disabled=disabled;
  if(layoutToggle.getAttribute('aria-pressed')!==String(list))layoutToggle.setAttribute('aria-pressed',String(list));
  if(layoutToggle.textContent!==label)layoutToggle.textContent=label;
}
function applyTheme(){
  const mode=preferences.theme,effective=mode==='system'?(systemTheme.matches?'dark':'light'):mode;
  if(document.documentElement.dataset.theme!==effective)document.documentElement.dataset.theme=effective;
  const meta=document.querySelector('meta[name="theme-color"]'),color=effective==='dark'?'#111827':'#f0f4fa';
  if(meta.content!==color)meta.content=color;
  if(themeToggle){
    themeToggle.hidden=false;
    if(themeToggle.dataset.mode!==mode){
      themeToggle.dataset.mode=mode;themeToggle.textContent=themeIcons[mode];
      themeToggle.setAttribute('aria-label','現在 '+themeLabels[mode]+'。押すと表示モードを切替');themeToggle.title='現在: '+themeLabels[mode];
    }
  }
}
function renderApps(){
  applyTheme();updateViewCategories();updateManualControls();updateLayout();updateScopeControls();
  const focused=document.activeElement?.dataset?.appId;
  const previous=renderedTiles,next=new Map(),desired=[];
  for(const app of orderedApps()){
    const old=previous.get(app.id),reuse=old&&sameAppearance(old.app,app);
    const button=reuse?old.button:createTile(app);
    next.set(app.id,{app,button,searchText:reuse?old.searchText:undefined});desired.push(button);
  }
  let changed=appList.children.length!==desired.length||desired.some((button,i)=>appList.children[i]!==button);
  if(changed){
    // A changing grid must not complete a gesture against a moved/replaced tile.
    if(press){blockedClick=press.button;clearPress();}
    if(manualDrag){blockedClick=manualDrag.button;clearManualDrag();}
    for(const {button} of previous.values())if(!desired.includes(button))button.remove();
    for(let i=0;i<desired.length;i++)if(appList.children[i]!==desired[i])appList.insertBefore(desired[i],appList.children[i]||null);
  }
  renderedTiles=next;
  const terms=searchTerms(),visible=[],view=viewControl?.value||'all';
  if(historyReset)historyReset.disabled=!preferences.history.size;
  for(const entry of next.values()){
    const {app,button}=entry;
    const haystack=terms.length&&inScope(app)?(entry.searchText??=normalizeSearch(app.title+' '+app.url)):'';
    const favorite=preferences.favorites.has(app.id);
    button.toggleAttribute('data-favorite',favorite);
    const editable=manualDraft!==null&&inScope(app)&&validPreferenceId(app.id),chosen=editable&&manualSelectedId===app.id;
    button.toggleAttribute('data-move-selected',chosen);
    if(editable){button.removeAttribute('aria-haspopup');if(button.getAttribute('aria-pressed')!==String(chosen))button.setAttribute('aria-pressed',String(chosen));}
    else{if(button.getAttribute('aria-haspopup')!=='dialog')button.setAttribute('aria-haspopup','dialog');button.removeAttribute('aria-pressed');}
    if(favorite){const label=app.title+'（お気に入り）';if(button.getAttribute('aria-label')!==label)button.setAttribute('aria-label',label);}else button.removeAttribute('aria-label');
    const hidden=!inScope(app)||!terms.every(term=>haystack.includes(term))||(view==='favorites'&&!favorite)||(view==='recent'&&!preferences.history.has(app.id))||
      (view.startsWith('category:')&&app.category!==view.slice('category:'.length))||
      (view==='unclassified'&&(!validPreferenceId(app.id)||!!app.category));
    if(button.hidden!==hidden){button.hidden=hidden;changed=true;}
    if(!hidden)visible.push(button);
  }
  if(changed&&press){blockedClick=press.button;clearPress();}
  if(searchInput&&searchClear&&searchStatus){
    searchClear.disabled=manualDraft!==null||searchInput.value==='';
    searchStatus.hidden=(!terms.length&&view==='all'&&!(activeScope==='tools'&&!visible.length))||(!snapshot&&!diagnostic);
    const message=visible.length?visible.length+'件のアプリ':'該当するアプリがありません';
    if(searchStatus.textContent!==message)searchStatus.textContent=message;
  }
  if(selected){
    const app=currentApp(selected.app);
    if(!app||next.get(app.id).button.hidden){closeMenu(false);if(!home.hidden)(visible[0]||searchInput||document.querySelector('#catalog-retry')).focus({preventScroll:true});}
    else{
      const reposition=changed||selected.app.title!==app.title||selected.app.note!==app.note||(detailsReady&&!detailPanel.hidden&&(selected.app.description!==app.description||selected.app.category!==app.category||selected.app.repository!==app.repository||selected.app.repositoryDescription!==app.repositoryDescription));
      selected.button.setAttribute('aria-expanded','false');
      selected.app=app;selected.button=next.get(app.id).button;selected.button.setAttribute('aria-expanded','true');
      menuTitle.textContent=app.title;menuNote.textContent=app.note;updateFavoriteAction(app);
      if(detailsReady&&!detailPanel.hidden)updateDetails(app);
      if(reposition)positionMenu();
    }
  }
  if(changed&&focused&&!menu.open&&!home.hidden){
    const old=previous.get(focused),replacement=next.get(focused);
    if(old&&replacement&&!replacement.button.hidden&&old.app.url===replacement.app.url)replacement.button.focus({preventScroll:true});
    else if(document.activeElement===document.body||document.activeElement?.hidden)(visible[0]||searchInput)?.focus({preventScroll:true});
  }
}
const catalogStatus=document.querySelector('#catalog-status');
function renderRepositories(data){
  const panel=document.querySelector('#repo-panel'),list=document.querySelector('#repo-list'),label=document.querySelector('#repo-summary');
  label.textContent='公開リポジトリ ('+data.repositories.length+')';panel.hidden=false;
  // Do not construct a closed secondary list on startup. Once used, keep
  // its normal incremental refresh behavior, including confirmed removals.
  if(!panel.open&&!list.dataset.signature)return;
  const rows=[...data.repositories].sort((a,b)=>a.fullName.localeCompare(b.fullName,'ja'));
  const focused=document.activeElement?.dataset?.repoId;
  const signature=JSON.stringify(rows.map(r=>[r.id,r.fullName]));
  if(list.dataset.signature===signature)return;
  list.dataset.signature=signature;
  const fragment=document.createDocumentFragment();
  for(const repo of rows){
    const li=document.createElement('li'),link=document.createElement('a');
    link.dataset.repoId=repo.id;link.href='https://github.com/'+repo.fullName;
    link.target='_blank';link.rel='noopener noreferrer';link.textContent=repo.fullName.split('/')[1];
    li.append(link);fragment.append(li);
  }
  list.replaceChildren(fragment);
  if(focused)([...list.querySelectorAll('a')].find(a=>a.dataset.repoId===focused)||label).focus();
}
function displayCatalog(next,replaceEqual=false){
  if(!snapshot||next.generated>snapshot.generated||
      (replaceEqual&&next.generated===snapshot.generated&&next.data!==snapshot.data)){
    snapshot=next;apps=[...initialApps(),...launcherEntries(next.items)];renderApps();renderRepositories(next.data);
  }
  const active=snapshot;const age=Date.now()-active.generated;
  catalogStatus.textContent=(next.source==='cached'?'保持済み一覧 · ':'')+(Date.now()>=active.expires||age>30*3600000?'更新遅延 · ':'')+'更新 '+new Date(active.generated).toLocaleString('ja-JP')+' · '+launcherEntries(active.items).length+'件'+(active.held?' · 確認保留 '+active.held+'件':'');
}
async function refreshCatalog(){
  if(refreshing)return;refreshing=true;lastRefresh=Date.now();
  try{
    let early=false;
    const next=await CatalogRuntime.read(snapshot,cached=>{
      if(!snapshot){early=true;displayCatalog(cached);}
    });
    if(!next){catalogStatus.textContent=snapshot?'取得失敗 · 保存済み一覧 · 更新 '+new Date(snapshot.generated).toLocaleString('ja-JP'):'公開カタログを取得できません';document.querySelector('#catalog-retry').hidden=false;return;}
    document.querySelector('#catalog-retry').hidden=next.source!=='cached';
    // On startup the final read result wins over the provisional display
    // at equal generation, preserving the previous startup selection.
    displayCatalog(next,early);
  }finally{refreshing=false;}
}
document.querySelector('#repo-panel').addEventListener('toggle',e=>{
  if(e.currentTarget.open&&snapshot)renderRepositories(snapshot.data);
});
if(searchInput&&searchClear&&searchStatus){
  document.querySelector('#app-search').hidden=false;
  searchInput.addEventListener('input',renderApps);
  searchClear.addEventListener('click',()=>{searchInput.value='';renderApps();searchInput.focus({preventScroll:true});});
}
if(organizationReady){
  refreshPreferences();organization.hidden=false;historyReset.hidden=false;
  viewControl.addEventListener('change',renderApps);
  themeToggle?.addEventListener('click',()=>{
    refreshPreferences();preferences.theme=themeModes[(themeModes.indexOf(preferences.theme)+1)%themeModes.length];savePreferences();applyTheme();
  });
  systemTheme.addEventListener?.('change',()=>{if(preferences.theme==='system')applyTheme();});
  layoutToggle?.addEventListener('click',()=>{
    if(manualDraft!==null)return;
    clearPress();refreshPreferences();
    preferences.layout=preferences.layout==='list'?'grid':'list';
    savePreferences();renderApps();
  });
  sortControl.addEventListener('change',()=>{
    if(manualReady){refreshPreferences();const active=sortControl.value==='manual';if(active!==preferences.manualActive){preferences.manualActive=active;savePreferences();}}
    renderApps();
  });
  if(manualReady){
    if(preferences.manualActive)sortControl.value='manual';
    manualEdit.addEventListener('click',()=>{
      if(sortControl.value!=='manual'||viewControl.value!=='all'||searchTerms().length||manualEdit.disabled)return;
      clearPress();manualDraft=manualSequence(preferences.manualOrder);manualSelectedId=null;renderApps();
      (renderedTiles.get(manualDraft[0])?.button||manualSave).focus({preventScroll:true});
    });
    manualSave.addEventListener('click',()=>finishManual(true));
    manualCancel.addEventListener('click',()=>finishManual(false));
    manualReset.addEventListener('click',()=>{if(manualDraft!==null){clearManualDrag();manualDraft=manualSequence([]);manualSelectedId=null;renderApps();}});
  }
  favoriteAction.addEventListener('click',()=>{
    if(!selected||!eligible(selected.app)||!validPreferenceId(selected.app.id))return;
    const {app,button}=selected;refreshPreferences();
    if(preferences.favorites.has(app.id))preferences.favorites.delete(app.id);
    else if(preferences.favorites.size<4000)preferences.favorites.add(app.id);
    else return;
    closeMenu(false);savePreferences();renderApps();
    (button.isConnected&&!button.hidden?button:viewControl).focus({preventScroll:true});
  });
  historyReset.addEventListener('click',()=>{
    refreshPreferences();preferences.history.clear();savePreferences();renderApps();
  });
  window.addEventListener('storage',e=>{
    if(e.key!==preferencesKey&&e.key!==null)return;
    refreshPreferences();applyTheme();if(!home.hidden)renderApps();
  });
}
for(const button of scopeButtons)button.addEventListener('click',()=>switchScope(button.dataset.scope));
window.addEventListener('hashchange',()=>{
  if(!scopesReady||location.hash==='#fixture')return;
  const scope=location.hash==='#tools'?'tools':'apps';
  if(scope!==activeScope&&manualDraft!==null)finishManual(false);
  switchScope(scope,false);
});
renderApps();refreshCatalog();
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(Date.now()-lastRefresh>300000)refreshCatalog();}});
document.addEventListener('pointermove',e=>{if(press&&press.id===e.pointerId&&Math.hypot(e.clientX-press.x,e.clientY-press.y)>10)clearPress();},{passive:true});
for(const name of ['pointerup','pointercancel'])document.addEventListener(name,e=>{if(press&&press.id===e.pointerId)clearPress();},{passive:true});
window.addEventListener('blur',()=>{clearPress();clearManualDrag();});window.addEventListener('scroll',clearPress,{passive:true});
menu.addEventListener('contextmenu',e=>e.preventDefault());
// Like the handle, complete a primary pointer tap on pointerup. Some
// touch sequences after a swipe never synthesize a click.
back.addEventListener('pointerdown',e=>{
  if(!e.isPrimary||e.button!==0)return;
  backPress={id:e.pointerId,x:e.clientX,y:e.clientY};
  back.setPointerCapture(e.pointerId);
});
back.addEventListener('pointermove',e=>{
  const p=backPress;if(p&&p.id===e.pointerId&&Math.hypot(e.clientX-p.x,e.clientY-p.y)>10)backPress=null;
});
back.addEventListener('pointerup',e=>{
  const p=backPress;if(!p||p.id!==e.pointerId)return;
  backPress=null;
  const r=back.getBoundingClientRect();
  if(Math.hypot(e.clientX-p.x,e.clientY-p.y)<=10&&e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom)returnHome();
});
for(const name of ['pointercancel','lostpointercapture'])back.addEventListener(name,e=>{
  if(backPress?.id===e.pointerId)backPress=null;
});
// Returning on pointerup can reveal a tile before WebKit synthesizes its click.
// Cancel only this button's touch compatibility click, not application touches.
back.addEventListener('touchend',e=>{if(e.cancelable)e.preventDefault();},{passive:false});
// Preserve keyboard/assistive activation without a duplicate pointer click.
back.addEventListener('click',e=>{if(e.detail===0&&!e.pointerType)returnHome();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){if(!stage.hidden)returnHome();else if(manualDraft!==null){e.preventDefault();finishManual(false);}}});
if('serviceWorker' in navigator)navigator.serviceWorker.register('sw.js').catch(()=>{feedback.textContent='オフライン準備に失敗しました';});
document.querySelector('#catalog-retry').addEventListener('click',refreshCatalog);
window.addEventListener('online',refreshCatalog);
