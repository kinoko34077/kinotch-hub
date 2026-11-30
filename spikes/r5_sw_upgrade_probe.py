"""R5: real SW upgrade with exact released shells on isolated loopback.
No browser user profile, application execution or production mutation.
"""
import functools
import hashlib
import http.server
import json
import pathlib
import sys
import threading
import time
import urllib.request
from playwright.sync_api import sync_playwright, expect
from r0_frame_probe import privacy_preserving_chromium

OLD=pathlib.Path(sys.argv[2]).resolve()
NEW=pathlib.Path(sys.argv[3]).resolve()
ASSETS=['index.html','style.css','app.js','catalog-runtime.js','fixture.html','manifest.webmanifest','icon.svg']
OLD_CACHE='kinotch-hub-preview-v8'
NEW_CACHE='kinotch-hub-preview-v11'
OTHER='unrelated-app-test-cache'
PUBLIC='https://kinoko34077.github.io/kinotch-hub/catalog.json'

def run(browser):
    with urllib.request.urlopen(PUBLIC,timeout=20) as response:
        assert response.geturl()==PUBLIC and response.status==200
        catalog=response.read(2000001)
    assert len(catalog)<=2000000
    data=json.loads(catalog)
    assert data['schemaVersion']==1 and all(r['visibility']=='public' for r in data['repositories'])
    assert OLD_CACHE in (OLD/'sw.js').read_text()
    assert NEW_CACHE in (NEW/'sw.js').read_text()
    state={'root':OLD}
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            from urllib.parse import urlsplit
            path=urlsplit(self.path).path
            if path=='/kinotch-hub/catalog.json':
                body=catalog;content='application/json'
            elif path.startswith('/kinotch-hub/'):
                name=path[len('/kinotch-hub/'):] or 'index.html'
                if name not in ASSETS+['sw.js']:
                    self.send_error(404);return
                body=(state['root']/name).read_bytes()
                content={'html':'text/html','js':'application/javascript','css':'text/css',
                         'svg':'image/svg+xml','webmanifest':'application/manifest+json'}[name.rsplit('.',1)[1]]
            else:self.send_error(404);return
            self.send_response(200)
            self.send_header('Content-Type',content)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def log_message(self,*args):pass
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/kinotch-hub/'
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='allow')
    def wait_eval(page,expr,seconds=35):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if page.evaluate(expr):return
            page.wait_for_timeout(250)
        raise AssertionError('wait failed: '+expr)
    def visible_ids(page):
        expect(page.locator('#catalog-status')).to_contain_text('更新 ',timeout=20000)
        return page.locator('#apps button[data-app-id]').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')
    def cache_keys(page):
        return page.evaluate('()=>caches.keys()')
    def installed(page,version):
        wait_eval(page,'()=>navigator.serviceWorker.getRegistration().then(r=>!!r?.active)')
        page.reload(wait_until='domcontentloaded',timeout=25000)
        wait_eval(page,'()=>!!navigator.serviceWorker.controller')
        assert version in cache_keys(page)
    try:
        page=ctx.new_page()
        page.goto(url,wait_until='domcontentloaded',timeout=25000)
        before=visible_ids(page);assert before
        installed(page,OLD_CACHE)
        page.evaluate("(key)=>caches.open(key).then(c=>c.put('unrelated-test',new Response('sentinel')))",OTHER)
        assert set(cache_keys(page))=={OLD_CACHE,OTHER}
        state['root']=NEW
        page.evaluate('()=>navigator.serviceWorker.getRegistration().then(r=>r.update())')
        wait_eval(page,'()=>navigator.serviceWorker.getRegistration().then(r=>!!r?.waiting)')
        assert set(cache_keys(page))=={OLD_CACHE,NEW_CACHE,OTHER}
        page.close()
        page=ctx.new_page()
        page.goto(url,wait_until='domcontentloaded',timeout=25000)
        wait_eval(page,"()=>caches.keys().then(k=>k.includes('kinotch-hub-preview-v11')&&!k.includes('kinotch-hub-preview-v8'))")
        installed(page,NEW_CACHE)
        assert set(cache_keys(page))=={NEW_CACHE,OTHER}
        # Compare actual cached asset bytes without requiring crypto.subtle in
        # a browser build: use the returned bytes and Python hashlib.
        records=page.evaluate("""async key=>{
            const c=await caches.open(key),out={};
            for(const req of await c.keys()){
              const r=await c.match(req);out[new URL(req.url).pathname]=Array.from(new Uint8Array(await r.arrayBuffer()));
            }return out;
        }""",NEW_CACHE)
        expected={'/kinotch-hub/':NEW/'index.html',**{'/kinotch-hub/'+n:NEW/n for n in ASSETS}}
        assert set(records)==set(expected)
        for path,file in expected.items():
            assert hashlib.sha256(bytes(records[path])).digest()==hashlib.sha256(file.read_bytes()).digest(),path
        assert page.evaluate("(key)=>caches.open(key).then(c=>c.match('unrelated-test')).then(r=>r.text())",OTHER)=='sentinel'
        assert visible_ids(page)==before
        ctx.set_offline(True)
        page.reload(wait_until='domcontentloaded',timeout=25000)
        expect(page.locator('#catalog-status')).to_contain_text('保存済み一覧',timeout=20000)
        assert visible_ids(page)==before
        assert page.evaluate('()=>typeof CatalogRuntime.launchAllow==="function"')
        print('R5_SW_UPGRADE '+json.dumps({'status':'PASS','old':'v8','new':'v11',
           'catalogGeneratedAt':data['generatedAt'],'apps':len(before),'cachedAssets':len(records),
           'waitingBeforeOldClientClosed':True,'oldCacheRemoved':True,
           'unrelatedCachePreserved':True,'exactCachedBytes':True,'offlineNewShell':True}))
    finally:
        ctx.close();server.shutdown();server.server_close()

with sync_playwright() as p:
    if sys.argv[1]=='webkit':
        browser=p.webkit.launch()
        try:run(browser)
        finally:browser.close()
    else:
        harness=p.chromium.launch(args=['--enable-automation'])
        try:
            browser=privacy_preserving_chromium(p,harness,None)
            try:run(browser)
            finally:browser.close()
        finally:harness.close()
