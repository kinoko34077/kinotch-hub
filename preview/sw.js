'use strict';
const CACHE='kinotch-hub-preview-v37';
const assets=['./','index.html','style.css','app.js','catalog-runtime.js','fixture.html','manifest.webmanifest','icon.svg','apple-touch-icon.png','icon-192.png','icon-512.png'].map(p=>new URL(p,self.registration.scope).href);
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(c=>c.addAll(assets.map(url=>new Request(url,{cache:'reload'}))))));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('kinotch-hub-preview-')&&k!==CACHE).map(k=>caches.delete(k))))));
self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url);url.hash='';
 if(event.request.method!=='GET'||!assets.includes(url.href))return;
 // Reading a retired generation must not recreate its deleted cache.
 const cached=()=>caches.match(url.href,{cacheName:CACHE});
 event.respondWith(fetch(event.request).then(r=>r.ok?r:cached().then(c=>c||r)).catch(()=>cached().then(r=>r||Response.error())));
});
