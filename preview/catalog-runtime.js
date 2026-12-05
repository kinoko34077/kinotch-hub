'use strict';
// Hub catalog admission. Public URL validation is independent of launch compatibility.
const CatalogRuntime=(()=>{
  const DAY=86400000, OWNER='kinoko34077', PAGES='https://kinoko34077.github.io';
  const EXTERNAL_URLS=Object.freeze(["https://standby-display.kinotch.workers.dev/"]); // generated: publication-network
  const key='kinotch-hub.catalog.v1';
  // Only catalog-admitted Pages entries may enter the approved shared origin.
  // This is a trust boundary, NOT isolation from the Hub parent.
  const managedPages=new WeakSet();
  // Existing explicitly configured public deployments; never grant download capability here.
  const managedExternal=new WeakSet();
  // Cosmetic fallback metadata only; never an admission or launch policy.
  const appearance=Object.freeze({
    'repo:1408820750:main':{alias:'tarot',glyph:'✦'},
    'repo:1235346464:main':{alias:'chord',glyph:'μ'},
    'repo:1416615773:main':{alias:'warp',glyph:'≈'},
    'repo:969335914:main':{alias:'clock',glyph:'◷'}
  });
  const fixture=Object.freeze({id:'probe',title:'動作確認用',note:'入力・画面領域・復帰',url:'fixture.html',glyph:'✓'});
  function time(value){
    if(typeof value!=='string'||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(value))throw Error('invalid time');
    const ms=Date.parse(value);if(!Number.isFinite(ms)||new Date(ms).toISOString().replace('.000Z','Z')!==value)throw Error('invalid time');return ms;
  }
  function scoped(value,base){
    if(typeof value!=='string'||!value||value.length>1024||!/^[A-Za-z0-9._~!$&()*+,;=:@/?#%\-]+$/.test(value)||/%(?![0-9A-Fa-f]{2})/.test(value))return false;
    try{
      const rawPath=value.split(/[?#]/,1)[0].replace(/^https:\/\/[^/]+/,'');
      for(const s of rawPath.split('/')){
        if(!s.includes('%'))continue;
        const d=decodeURIComponent(s);
        if(d==='.'||d==='..'||/[/\\%?#\x00-\x1f\x7f]/.test(d))return false;
      }
      const u=new URL(value),b=new URL(base);
      if(u.href!==value||u.protocol!=='https:'||u.origin!==b.origin||u.username||u.password||
         !u.pathname.startsWith(b.pathname)||u.pathname.includes('//')||
         !/^\/[A-Za-z0-9._~/%-]*$/.test(u.pathname)||u.pathname.split('/').some(s=>s==='.'||s==='..'))return false;
      for(const part of [u.search.slice(1),u.hash.slice(1)]){
        const decoded=decodeURIComponent(part);
        if(/[\x00-\x1f\x7f\\%]/.test(decoded))return false;
        for(const m of decoded.matchAll(/(?:^|[?&#;])([^=&?#;]+)=/g)){
          const key=m[1].toLowerCase().replace(/[^a-z0-9]/g,'');
          if(['token','accesstoken','refreshtoken','idtoken','apikey','key','auth','authorization','password','passwd','secret','credential','signature','sig','code'].includes(key)||key.startsWith('xamz')||key.startsWith('xgoog'))return false;
        }
      }
      return true;
    }catch{return false;}
  }
  function validTitle(value){
    return typeof value==='string'&&value.length<=200&&
      !/^[\s\u0085]*$/.test(value)&&!/[\u0000-\u001f\uD800-\uDFFF]/u.test(value)&&
      (value.length<=100||[...value].length<=100);
  }
  function publicDescription(value){
    if(typeof value!=='string'||value.length>600||/[\u0000-\u0008\u000b\u000c\u000e-\u001f\uD800-\uDFFF]/u.test(value))return '';
    const text=value.trim().replace(/\s+/gu,' ');
    return [...text].length<=300?text:'';
  }
  function admit(data,now=Date.now()){
    if(!data||data.schemaVersion!==1||!Array.isArray(data.repositories)||!Array.isArray(data.applications)||data.repositories.length>1000||data.applications.length>4000)throw Error('invalid catalog');
    const generated=time(data.generatedAt),expires=time(data.validUntil);
    if(generated>now+300000||expires<=generated||expires-generated>3*DAY)throw Error('invalid catalog time');
    const repos=new Map(),names=new Set(),ids=new Set(),urls=new Set();
    for(const r of data.repositories){
      if(!r||typeof r.id!=='string'||! /^[1-9][0-9]*$/.test(r.id)||typeof r.fullName!=='string'||!/^kinoko34077\/[A-Za-z0-9._-]+$/.test(r.fullName)||['.','..'].includes(r.fullName.split('/')[1])||r.visibility!=='public'||typeof r.archived!=='boolean'||time(r.observedAt)>generated||repos.has(r.id)||names.has(r.fullName.toLowerCase()))throw Error('invalid repository');
      repos.set(r.id,r);names.add(r.fullName.toLowerCase());
    }
    const items=[];let held=0;
    for(const a of data.applications){
      const r=a&&repos.get(a.repositoryId);
      if(!r||r.fullName.toLowerCase()===OWNER+'/kinotch-hub'||typeof a.id!=='string'||!/^repo:[1-9][0-9]*:[a-z0-9][a-z0-9-]*$/.test(a.id)||!a.id.startsWith('repo:'+r.id+':')||!validTitle(a.title)||!['application','preview','demo','documentation'].includes(a.kind)||!a.publication||time(a.publication.observedAt)>generated||ids.has(a.id)||urls.has(a.canonicalUrl))throw Error('invalid application');
      const root=PAGES+'/'+r.fullName.split('/')[1]+'/',external=EXTERNAL_URLS.includes(a.canonicalUrl);
      if(!((external&&a.publication.basis==='public-deployment')||(scoped(a.canonicalUrl,root)&&a.publication.basis==='github-pages')))throw Error('invalid app URL');
      if(a.iconUrl!==undefined&&!scoped(a.iconUrl,root))throw Error('invalid icon URL');
      ids.add(a.id);urls.add(a.canonicalUrl);
      if(a.kind==='documentation')continue;
      if(time(a.publication.observedAt)<time(r.observedAt))held++;
      const p=appearance[a.id];
      const item=Object.freeze({id:a.id,title:a.title,url:a.canonicalUrl,iconUrl:a.iconUrl,glyph:p?.glyph??Array.from(a.title.trim())[0],alias:p?.alias,
        category:validTitle(a.category)?a.category.trim():undefined,description:publicDescription(a.description),repository:r.fullName,repositoryDescription:typeof r.description==='string'?r.description.trim().slice(0,2000):'',note:''});
      if(!external&&a.publication.basis==='github-pages')managedPages.add(item);
      if(external&&a.publication.basis==='public-deployment')managedExternal.add(item);
      items.push(item);
    }
    return {data,generated,expires,held,items:items.sort((a,b)=>a.title.localeCompare(b.title,'ja'))};
  }
  function cached(previous){
    try{
      const raw=localStorage.getItem(key);
      if(previous&&raw===previous.raw)return previous;
      return {raw,value:raw?admit(JSON.parse(raw)):null};
    }catch{return {raw:null,value:null};}
  }
  async function read(previous=null,onCached){
    const newest=(a,b)=>a&&(!b||a.generated>b.generated)?a:b;
    const initial=cached();
    let old=newest(previous,initial.value);
    // A validated last-good catalog is usable while the network is pending.
    if(old&&onCached)onCached({...old,source:'cached'});
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),8000);
    function persist(value,stored){
      try{
        const raw=JSON.stringify(value.data);
        if(raw===stored.raw&&stored.value)return stored.value;
        localStorage.setItem(key,raw);
      }catch{}
      return value;
    }
    function retain(stored=cached(initial)){
      old=newest(old,stored.value);
      if(!old)return null;
      // Recover storage after a failed write without restoring an older catalog.
      if(old!==stored.value)old=persist(old,stored);
      return {...old,source:'cached'};
    }
    try{
      const response=await fetch('catalog.json',{cache:'no-store',signal:controller.signal});
      if(!response.ok)throw Error('unavailable');
      const raw=await response.text();if(raw.length>2000000)throw Error('oversized');
      const current=admit(JSON.parse(raw));
      // Another open Hub may have saved a newer catalog during this fetch.
      const stored=cached(initial);
      old=newest(old,stored.value);
      if(old&&old.generated>current.generated)return retain(stored);
      return {...persist(current,stored),source:'network'};
    }catch{return retain();}
    finally{clearTimeout(timer);}
  }
  function managedExternalOrigin(app,hubOrigin){
    if(!managedExternal.has(app)||hubOrigin!==PAGES)return '';
    const origin=new URL(app.url).origin;
    return origin===PAGES?'':origin;
  }
  function launchSandbox(app,hubOrigin){
    if(managedPages.has(app)&&hubOrigin===PAGES&&new URL(app.url).origin===PAGES){
      return 'allow-scripts allow-same-origin allow-downloads';
    }
    if(managedExternalOrigin(app,hubOrigin)){
      return 'allow-scripts allow-same-origin';
    }
    return 'allow-scripts';
  }
  function launchAllow(app,hubOrigin){
    const origin=managedExternalOrigin(app,hubOrigin);
    if(!origin)return '';
    const features=['screen-wake-lock'];
    // Restore the existing Standby weather/moon capability, not a browser grant.
    // Other external origins do not inherit location access from admission alone.
    if(origin==='https://standby-display.kinotch.workers.dev')features.push('geolocation');
    return features.map(feature=>feature+' '+origin).join('; ');
  }
  return Object.freeze({fixture,admit,read,key,launchSandbox,launchAllow});
})();
