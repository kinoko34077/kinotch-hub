"""Test the actual preview entry without deploying. External URLs are intercepted, not verified."""
from datetime import datetime, timedelta, timezone
import functools
import http.server
import json
import pathlib
import threading
from playwright.sync_api import sync_playwright, expect, TimeoutError as PlaywrightTimeoutError
ROOT = pathlib.Path(__file__).resolve().parents[1]
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}/preview/'
def catalog_fixture():
    now=datetime.now(timezone.utc).replace(microsecond=0)
    ts=lambda d:d.isoformat().replace('+00:00','Z')
    definitions=[
        ('1408820750','tarot-draw','Tarot Draw','https://kinoko34077.github.io/tarot-draw/','favicon.svg'),
        ('1235346464','Micro-Chordbot','μChordbot','https://kinoko34077.github.io/Micro-Chordbot/','icons/icon-192.svg'),
        ('1416615773','frequency-warp-vst','Frequency Warp','https://kinoko34077.github.io/frequency-warp-vst/',None),
        ('969335914','standby-display','Standby Display','https://standby-display.kinotch.workers.dev/','icon-192.png')]
    repos,apps=[],[]
    for ident,name,title,url,icon in definitions:
        repos.append(dict(id=ident,fullName='kinoko34077/'+name,visibility='public',archived=False,observedAt=ts(now)))
        app=dict(id='repo:'+ident+':main',repositoryId=ident,title=title,kind='application',canonicalUrl=url,publication=dict(basis='public-deployment' if name=='standby-display' else 'github-pages',observedAt=ts(now)))
        if icon:app['iconUrl']='https://kinoko34077.github.io/'+name+'/'+icon
        apps.append(app)
    return dict(schemaVersion=1,generatedAt=ts(now),validUntil=ts(now+timedelta(days=3)),repositories=repos,applications=apps)
def mock_catalog(page,data):
    page.route('**/catalog.json',lambda route:route.fulfill(status=200,json=data))

def go_home(page):
    if not page.locator('#back').is_visible():page.locator('#home-handle').click()
    page.locator('#back').click()

def verify_worker_upgrade(browser, engine):
    # R5 research #11: real waiting/activation/cleanup, without keeping old
    # release trees or fetching live apps. Serve the current shell and a
    # synthetic predecessor with a distinct cache identity and CSS bytes.
    import re
    import hashlib
    import urllib.parse
    import time
    source=(ROOT/'preview/sw.js').read_text(encoding='utf-8')
    match=re.search(r"const CACHE='(kinotch-hub-preview-[^']+)';",source)
    assert match
    current=match.group(1)
    previous='kinotch-hub-preview-test-predecessor'
    assert previous!=current
    css=(ROOT/'preview/style.css').read_bytes()
    state={'old':True}
    fixture=catalog_fixture()
    class UpgradeHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,directory=str(ROOT),**kwargs)
        def end_headers(self):
            self.send_header('Cache-Control','no-store')
            super().end_headers()
        def log_message(self,*args):pass
        def do_GET(self):
            path=urllib.parse.urlsplit(self.path).path
            if path=='/observer.html':
                body=b'<!doctype html><title>Upgrade observer</title>';kind='text/html'
            elif path=='/preview/sw.js':
                body=(source.replace(match.group(0),"const CACHE='"+previous+"';",1) if state['old'] else source).encode()
                kind='application/javascript'
            elif path=='/preview/style.css':
                body=css+b'\n/* synthetic predecessor */\n' if state['old'] else css
                kind='text/css'
            elif path=='/preview/catalog.json':
                body=json.dumps(fixture).encode();kind='application/json'
            elif path.startswith('/preview/'):
                return super().do_GET()
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
    upgrade_server=http.server.ThreadingHTTPServer(('127.0.0.1',0),UpgradeHandler)
    threading.Thread(target=upgrade_server.serve_forever,daemon=True).start()
    origin=f'http://127.0.0.1:{upgrade_server.server_port}/'
    url=origin+'preview/'
    other='unrelated-app-test-cache'
    def await_state(page, expression, arg=None):
        # Explicitly resolve async predicates; wait_for_function may treat a
        # returned Promise as truthy before the actual predicate resolves.
        until=time.monotonic()+30
        while time.monotonic()<until:
            if page.evaluate(expression,arg) is True:
                return
            page.wait_for_timeout(100)
        detail=page.evaluate("""async scope=>{
            const r=await navigator.serviceWorker.getRegistration(scope);
            return {active:r?.active?.state,waiting:r?.waiting?.state,
                installing:r?.installing?.state,keys:await caches.keys()};
        }""",url)
        raise AssertionError((engine,'SW state timeout',detail))
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='allow')
    try:
        ctx.route('https://**/*',lambda route:route.abort())
        page=ctx.new_page()
        page.goto(url,wait_until='domcontentloaded')
        expect(page.locator('#apps button')).to_have_count(4)
        ids=page.locator('#apps button').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')
        page.evaluate('navigator.serviceWorker.ready')
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('()=>!!navigator.serviceWorker.controller')
        expect(page.locator('#apps button')).to_have_count(4)
        page.evaluate("(key)=>caches.open(key).then(c=>c.put('unrelated-test',new Response('sentinel')))",other)
        assert set(page.evaluate('caches.keys()'))=={previous,other}
        assert 'synthetic predecessor' in page.evaluate("([key,url])=>caches.open(key).then(c=>c.match(url)).then(r=>r.text())",[previous,url+'style.css'])
        # Keep an observer outside the SW scope. It must not become an old
        # client or race activation by navigating into the scope too early.
        observer=ctx.new_page()
        observer.goto(origin+'observer.html')
        assert observer.evaluate('()=>navigator.serviceWorker.controller===null')
        state['old']=False
        page.evaluate('navigator.serviceWorker.getRegistration().then(r=>r.update())')
        await_state(page,'()=>navigator.serviceWorker.getRegistration().then(r=>!!r?.waiting)')
        assert set(page.evaluate('caches.keys()'))=={previous,current,other}
        page.close()
        await_state(observer,"""async ([scope,old,now])=>{
            const r=await navigator.serviceWorker.getRegistration(scope);
            const keys=await caches.keys();
            return r?.active?.state==='activated'&&!r.waiting&&!r.installing
                &&!keys.includes(old)&&keys.includes(now);
        }""",[url,previous,current])
        keys=observer.evaluate('caches.keys()')
        assert set(keys)=={current,other},(engine,'post-activation',keys)
        # A late failed fetch from the retired worker must not recreate its
        # deleted generation. Invoke the same handler with real CacheStorage
        # and deterministic network failures, independent of browser timing.
        predecessor=source.replace(match.group(0),"const CACHE='"+previous+"';",1)
        outcomes=observer.evaluate("""async ([source,scope])=>{
            const results=[];
            for(const reject of [false,true]){
                let handler,pending;
                const worker={registration:{scope},addEventListener:(kind,fn)=>{
                    if(kind==='fetch')handler=fn;
                }};
                const fetcher=async()=>{
                    if(reject)throw new Error('synthetic network failure');
                    return new Response('unavailable',{status:503});
                };
                new Function('self','caches','fetch',source)(worker,caches,fetcher);
                handler({request:new Request(scope+'style.css'),
                    respondWith:p=>{pending=p}});
                const response=await pending;
                results.push([response.type,response.status,await caches.keys()]);
            }
            return results;
        }""",[predecessor,url])
        assert [(kind,status) for kind,status,_ in outcomes]==[('default',503),('error',0)],outcomes
        assert all(set(keys)=={current,other} for _,_,keys in outcomes),outcomes
        page=ctx.new_page()
        page.goto(url,wait_until='domcontentloaded')
        page.wait_for_function('()=>!!navigator.serviceWorker.controller')
        observer.close()
        keys=page.evaluate('caches.keys()')
        assert set(keys)=={current,other},(engine,'new client',keys)
        records=page.evaluate("""async key=>{
            const c=await caches.open(key),out={};
            for(const req of await c.keys()){
                const r=await c.match(req);
                out[new URL(req.url).pathname.slice('/preview'.length)]=Array.from(new Uint8Array(await r.arrayBuffer()));
            }return out;
        }""",current)
        # The shell contract already asserts eleven distinct entries and reload
        # requests. Here assert the actual installed bytes of every entry.
        expected={'/','/index.html','/style.css','/app.js','/catalog-runtime.js',
                  '/fixture.html','/manifest.webmanifest','/icon.svg',
                  '/apple-touch-icon.png','/icon-192.png','/icon-512.png'}
        assert set(records)==expected
        for path,raw in records.items():
            file=ROOT/'preview'/(path.lstrip('/') or 'index.html')
            assert hashlib.sha256(bytes(raw)).digest()==hashlib.sha256(file.read_bytes()).digest(),path
        assert page.evaluate("(key)=>caches.open(key).then(c=>c.match('unrelated-test')).then(r=>r.text())",other)=='sentinel'
        expect(page.locator('#apps button')).to_have_count(4)
        ctx.set_offline(True)
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#catalog-status')).to_contain_text('保持済み一覧')
        expect(page.locator('#apps button')).to_have_count(4)
        assert page.locator('#apps button').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')==ids
        assert page.evaluate('()=>typeof CatalogRuntime.launchAllow==="function"')
        print('PASS: '+engine+' worker upgrade waiting, old cache removal, no recreation on late fetch, unrelated cache preservation, exact shell bytes and offline catalog',flush=True)
    finally:
        ctx.close();upgrade_server.shutdown();upgrade_server.server_close()

def verify_tool_scope(browser, engine):
    ctx=browser.new_context(viewport={'width':320,'height':700},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        now=data['generatedAt']
        ident='1495018740'
        data['repositories'].append(dict(id=ident,fullName='kinoko34077/misc-tools',visibility='public',archived=False,observedAt=now))
        # Include the old index as an application to exercise cached pre-tab data.
        for key,title,path in [('main','Misc Tools',''),('morse-lab','Morse Lab','morse-lab/'),('other-tool','Other Tool','other-tool/')]:
            data['applications'].append(dict(id='repo:'+ident+':'+key,repositoryId=ident,title=title,kind='application',canonicalUrl='https://kinoko34077.github.io/misc-tools/'+path,publication=dict(basis='github-pages',observedAt=now)))
        mock_catalog(page,data)
        page.route('https://kinoko34077.github.io/misc-tools/**',lambda route:route.fulfill(status=200,body='<title>Tool</title><p>Tool loaded</p>',content_type='text/html'))
        page.goto(base)
        tabs=page.locator('#launcher-scopes')
        ordinary=tabs.locator('[data-scope=apps]')
        tools=tabs.locator('[data-scope=tools]')
        visible=page.locator('#apps button:visible')
        morse=page.locator('[data-app-id="repo:1495018740:morse-lab"]')
        other=page.locator('[data-app-id="repo:1495018740:other-tool"]')
        expect(ordinary).to_have_attribute('aria-pressed','true')
        expect(visible).to_have_count(4)
        expect(page.locator('[data-app-id="repo:1495018740:main"]')).to_have_count(0)
        page.locator('#app-query').fill('Tarot')
        expect(visible).to_have_count(1)
        tools.click()
        expect(tools).to_have_attribute('aria-pressed','true')
        expect(visible).to_have_count(2)
        expect(page.locator('#app-query')).to_have_value('')
        assert page.url.endswith('#tools')
        page.locator('#app-query').fill('Morse')
        expect(visible).to_have_count(1)
        morse.click(button='right')
        expect(page.locator('#menu-browser')).to_have_attribute('href','https://kinoko34077.github.io/misc-tools/morse-lab/')
        page.locator('#menu-favorite').click()
        expect(morse).to_have_attribute('data-favorite','')
        morse.click()
        expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/misc-tools/morse-lab/')
        expect(page.frame_locator('iframe').locator('p')).to_have_text('Tool loaded')
        go_home(page)
        expect(tools).to_have_attribute('aria-pressed','true')
        expect(page.locator('#app-query')).to_have_value('Morse')
        ordinary.click()
        expect(page.locator('#app-query')).to_have_value('Tarot')
        page.locator('#search-clear').click()
        page.locator('#app-sort').select_option('manual')
        page.locator('#manual-edit').click()
        expect(tools).to_be_disabled()
        page.locator('#manual-save').click()
        ordinary_order=visible.evaluate_all('xs=>xs.map(x=>x.dataset.appId)')
        tools.click()
        expect(page.locator('#app-query')).to_have_value('Morse')
        page.locator('#search-clear').click()
        page.locator('#manual-edit').click()
        expect(ordinary).to_be_disabled()
        morse.click()
        other.click()
        page.locator('#manual-save').click()
        expect(visible).to_have_count(2)
        assert visible.evaluate_all('xs=>xs.map(x=>x.dataset.appId)')==['repo:1495018740:other-tool','repo:1495018740:morse-lab']
        ordinary.click()
        assert visible.evaluate_all('xs=>xs.map(x=>x.dataset.appId)')==ordinary_order
        page.goto(base+'#tools')
        expect(tools).to_have_attribute('aria-pressed','true')
        expect(visible).to_have_count(2)
        page.reload()
        expect(tools).to_have_attribute('aria-pressed','true')
        expect(visible).to_have_count(2)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        # Cached pre-tab catalog retains the same leaf tools if fetching fails.
        page.unroute('**/catalog.json')
        page.route('**/catalog.json',lambda route:route.abort())
        page.reload()
        expect(tools).to_have_attribute('aria-pressed','true')
        expect(visible).to_have_count(2)
        expect(page.locator('#catalog-status')).to_contain_text('保持済み一覧')
        expect(page.locator('[data-app-id="repo:1495018740:main"]')).to_have_count(0)
        print('PASS: '+engine+' Misc Tools scope, old index removal, direct launch/return, independent filters/order, deep link, favorite and cached catalog')
    finally:
        ctx.close()

def verify_production_share(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block')
    try:
        page=ctx.new_page()
        mock_catalog(page,catalog_fixture())
        ctx.add_init_script("""(() => {
          window.shareCalls=[];window.copyCalls=[];window.shareError='';window.copyError=false;
          Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{
            window.shareCalls.push(data);
            if(window.shareError)throw new DOMException('test',window.shareError);
          }});
          Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async url=>{
            window.copyCalls.push(url);if(window.copyError)throw new Error('denied');
          }}});
        })()""")
        page.goto(base)
        tarot=page.locator('[data-alias=tarot]')
        chord=page.locator('[data-alias=chord]')
        menu=page.locator('#app-menu')
        share=page.locator('#menu-share')
        first='https://kinoko34077.github.io/tarot-draw/'
        second='https://kinoko34077.github.io/Micro-Chordbot/'
        for tile,url in [(tarot,first),(chord,second)]:
            tile.click(button='right')
            share.click()
            expect(menu).to_be_hidden()
            assert page.evaluate('window.shareCalls.at(-1)')=={'text':url}
        assert page.evaluate('window.copyCalls')==[]
        page.evaluate("window.shareError='AbortError'")
        tarot.click(button='right')
        share.click()
        expect(menu).to_be_visible()
        assert page.evaluate('window.shareCalls.at(-1)')=={'text':first}
        assert page.evaluate('window.copyCalls')==[]
        expect(page.locator('#manual-share')).to_be_hidden()
        page.evaluate("window.shareError='NotAllowedError'")
        share.click()
        expect(menu).to_be_hidden()
        assert page.evaluate('window.copyCalls')==[first]
        page.evaluate("window.copyError=true")
        chord.click(button='right')
        share.click()
        expect(page.locator('#manual-share')).to_be_visible()
        expect(page.locator('#share-url')).to_have_value(second)
        expect(page.locator('#share-url')).to_be_focused()
        page.keyboard.press('Escape')
        expect(menu).to_be_hidden()
        # No Web Share API is a supported production fallback, not a diagnostic mode.
        page.evaluate("""() => {Object.defineProperty(navigator,'share',{configurable:true,value:undefined});window.copyError=false;}""")
        tarot.click(button='right')
        share.click()
        expect(menu).to_be_hidden()
        assert page.evaluate('window.copyCalls.at(-1)')==first
        print('PASS: '+engine+' production share exact text-only URL, two apps, cancel, rejected/unsupported share copy/manual fallback')
    finally:
        ctx.close()

def verify_theme_details(browser, engine):
    ctx=browser.new_context(viewport={'width':320,'height':700},service_workers='block',color_scheme='light')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        data['applications'][0]['category']='音楽'
        data['applications'][0]['description']='アプリ説明 <b>文字列</b>'
        data['repositories'][0]['description']='リポジトリ説明'
        mock_catalog(page,data)
        page.goto(base)
        expect(page.locator('#apps button')).to_have_count(4)
        theme=page.locator('#theme-toggle')
        root=page.locator('html')
        expect(theme).to_have_attribute('data-mode','dark')
        expect(root).to_have_attribute('data-theme','dark')
        dark=page.locator('body').evaluate('el=>getComputedStyle(el).color')
        stage_scheme=page.locator('#stage').evaluate('el=>getComputedStyle(el).colorScheme')
        page.locator('#layout-toggle').click()
        theme.click()
        expect(root).to_have_attribute('data-theme','light')
        expect(theme).to_have_attribute('data-mode','light')
        assert page.locator('body').evaluate('el=>getComputedStyle(el).color')!=dark
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        expect(page.locator('meta[name="theme-color"]')).to_have_attribute('content','#f0f4fa')
        assert page.locator('#stage').evaluate('el=>getComputedStyle(el).colorScheme')==stage_scheme
        page.reload()
        expect(theme).to_have_attribute('data-mode','light')
        expect(page.locator('#apps')).to_have_attribute('data-list','')
        theme.click()
        expect(theme).to_have_attribute('data-mode','system')
        expect(root).to_have_attribute('data-theme','light')
        page.emulate_media(color_scheme='dark')
        expect(root).to_have_attribute('data-theme','dark')
        page.reload()
        expect(theme).to_have_attribute('data-mode','system')
        expect(root).to_have_attribute('data-theme','dark')
        theme.click()
        expect(theme).to_have_attribute('data-mode','dark')
        # Malformed preference falls back without losing other fields.
        page.evaluate("""() => {const k='kinotch-hub.preferences.v1',p=JSON.parse(localStorage.getItem(k));p.theme='invalid';localStorage.setItem(k,JSON.stringify(p));}""")
        page.reload()
        expect(theme).to_have_attribute('data-mode','dark')
        expect(page.locator('#apps')).to_have_attribute('data-list','')
        tarot=page.locator('[data-alias=tarot]')
        tarot.click(button='right')
        panel=page.locator('#app-details')
        expect(page.locator('#menu-details')).to_have_count(0)
        expect(panel).to_be_visible()
        expect(page.locator('#menu-title')).to_have_text('Tarot Draw')
        expect(page.locator('#detail-category')).to_have_text('音楽')
        expect(page.locator('#detail-description')).to_have_text('アプリ説明 <b>文字列</b>')
        expect(page.locator('#detail-description b')).to_have_count(0)
        expect(page.locator('#detail-repo-description')).to_have_count(0)
        expect(page.locator('#detail-url')).to_have_attribute('href','https://kinoko34077.github.io/tarot-draw/')
        expect(page.locator('#detail-repo')).to_have_attribute('href','https://github.com/kinoko34077/tarot-draw')
        # A newer public snapshot updates details in place and preserves focus.
        newer=json.loads(json.dumps(data))
        stamp=datetime.fromisoformat(newer['generatedAt'])+timedelta(seconds=1)
        newer['generatedAt']=stamp.isoformat().replace('+00:00','Z')
        newer['validUntil']=(stamp+timedelta(days=3)).isoformat().replace('+00:00','Z')
        for repo in newer['repositories']:repo['observedAt']=newer['generatedAt']
        for app in newer['applications']:app['publication']['observedAt']=newer['generatedAt']
        newer['applications'][0]['description']='更新後の説明'
        newer['applications'][0]['category']='更新分類'
        page.locator('#detail-url').focus()
        mock_catalog(page,newer)
        page.wait_for_function('!refreshing')
        page.evaluate('refreshCatalog()')
        expect(page.locator('#detail-description')).to_have_text('更新後の説明')
        expect(page.locator('#detail-category')).to_have_text('更新分類')
        expect(page.locator('#detail-url')).to_be_focused()
        assert page.locator('iframe').count()==0
        page.keyboard.press('Escape')
        expect(page.locator('#app-menu')).to_be_hidden()
        expect(tarot).to_be_focused()
        page.locator('[data-alias=chord]').click(button='right')
        expect(panel).to_be_visible()
        expect(page.locator('#menu-title')).to_have_text('μChordbot')
        expect(page.locator('#detail-description')).to_have_text('説明は未登録です')
        expect(page.locator('#detail-category')).to_be_hidden()
        page.set_viewport_size({'width':700,'height':320})
        expect(page.locator('#app-menu')).to_have_attribute('data-placement','side')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.keyboard.press('Escape')
        expect(page.locator('#app-menu')).to_be_hidden()
        # Persistence rejection stays local; other controls still work.
        page.evaluate("""() => {Storage.prototype.setItem=function(){throw Error('denied')}}""")
        theme.click()
        expect(theme).to_have_attribute('data-mode','light')
        expect(root).to_have_attribute('data-theme','light')
        expect(page.locator('#feedback')).to_contain_text('端末に保存できません')
        print('PASS: '+engine+' theme persistence, system live change, invalid/denied storage, app details exact public text and links, missing metadata, focus and rotation')
    finally:
        ctx.close()

def verify_wallpaper_menu_theme(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':844},device_scale_factor=1,service_workers='block',color_scheme='light')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        data['applications'][0]['category']='音楽'
        data['applications'][0]['description']='用途説明'
        mock_catalog(page,data)
        page.goto(base)
        expect(page.locator('#apps button')).to_have_count(4)
        theme=page.locator('#theme-toggle')
        root=page.locator('html')
        # Transparent, fixed test-only sampling rectangle; element screenshots
        # account for scroll offsets themselves in both browser engines.
        page.evaluate("""() => {
            const probe=document.createElement('div');probe.id='wallpaper-sample';
            Object.assign(probe.style,{position:'fixed',left:'0',top:'100px',width:'6px',height:'500px',pointerEvents:'none'});
            document.body.append(probe);
        }""")
        sample=page.locator('#wallpaper-sample')
        def wallpaper():
            assert sample.bounding_box()=={'x':0,'y':100,'width':6,'height':500}
            return sample.screenshot()
        def verify_wallpaper():
            page.evaluate('scrollTo(0,0)')
            before=wallpaper()
            old_height=page.evaluate('document.documentElement.scrollHeight')
            page.locator('#repo-summary').click()
            page.locator('details').last.locator('summary').click()
            page.locator('#layout-toggle').click()
            page.evaluate('scrollTo(0,0)')
            assert page.evaluate('document.documentElement.scrollHeight')>old_height
            assert wallpaper()==before,(engine,'wallpaper moved on expansion')
            page.evaluate('scrollTo(0,80)')
            assert page.evaluate('scrollY')>0
            assert wallpaper()==before,(engine,'wallpaper moved on scroll')
            page.evaluate('scrollTo(0,0)')
            page.locator('#layout-toggle').click()
            page.locator('details').last.locator('summary').click()
            page.locator('#repo-summary').click()
            page.evaluate('scrollTo(0,0)')
            assert wallpaper()==before,(engine,'wallpaper moved on collapse')
        def colors():
            return page.evaluate("""() => {
                const css=(id,p)=>getComputedStyle(document.querySelector(id))[p];
                return [css('#context-preview','backgroundColor'),css('#context-actions','backgroundColor'),
                    css('#menu-open','color'),css('#detail-description','color'),css('#detail-category','color'),
                    css('#detail-url','color'),css('#detail-repo','color'),css('#menu-cancel','color'),
                    css('#menu-share','borderTopColor'),css('#share-url','backgroundColor'),css('#share-url','color'),
                    css('#app-menu','colorScheme'),getComputedStyle(document.querySelector('#app-menu'),'::backdrop').backgroundColor];
            }""")
        def open_menu():
            page.locator('[data-alias=tarot]').click(button='right')
            expect(page.locator('#app-menu')).to_be_visible()
        def close_menu():
            page.keyboard.press('Escape')
            expect(page.locator('#app-menu')).to_be_hidden()
        verify_wallpaper()
        open_menu()
        dark=colors()
        assert dark[0]==dark[1] and dark[2]==dark[3] and dark[5]==dark[6]==dark[7]
        assert dark[11]=='dark'
        close_menu()
        theme.click()
        expect(root).to_have_attribute('data-theme','light')
        verify_wallpaper()
        open_menu()
        light=colors()
        assert light[0]==light[1] and light[2]==light[3] and light[5]==light[6]==light[7]
        assert light[11]=='light' and all(a!=b for a,b in zip(dark,light)),(engine,dark,light)
        close_menu()
        theme.click()
        expect(theme).to_have_attribute('data-mode','system')
        open_menu()
        assert colors()==light
        page.emulate_media(color_scheme='dark')
        expect(root).to_have_attribute('data-theme','dark')
        assert colors()==dark
        page.set_viewport_size({'width':844,'height':390})
        assert colors()==dark
        close_menu()
        assert page.locator('#stage').evaluate('el=>getComputedStyle(el).colorScheme') not in ('dark','light')
        print('PASS: '+engine+' fixed viewport wallpaper expansion/collapse/scroll, themed menu tokens and live OS changes')
    finally:
        ctx.close()

def verify_context_icon(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        mock_catalog(page,data)
        pending=[]
        released=False
        image='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="red"/></svg>'
        def hold(route):
            if released:
                route.fulfill(status=200,content_type='image/svg+xml',body=image)
            else:
                pending.append(route)
        page.route('**/tarot-draw/favicon.svg',hold)
        page.route('**/tarot-draw/updated.svg',lambda route:route.fulfill(status=200,content_type='image/svg+xml',body=image.replace('red','blue')))
        page.route('**/tarot-draw/missing.svg',lambda route:route.fulfill(status=404,body='missing'))
        page.goto(base,wait_until='domcontentloaded')
        tile=page.locator('[data-alias=tarot]')
        tile.click(button='right')
        card=page.locator('#detail-icon')
        expect(card.locator('.glyph')).to_be_visible()
        expect(card.locator('img')).to_be_hidden()
        assert pending,(engine,'no delayed icon request')
        released=True
        for route in pending:route.fulfill(status=200,content_type='image/svg+xml',body=image)
        expect(tile.locator('img')).to_be_visible()
        expect(card.locator('img')).to_be_visible()
        expect(card.locator('.glyph')).to_be_hidden()
        page.locator('#detail-url').focus()
        def publish(name,seconds):
            newer=json.loads(json.dumps(data))
            stamp=datetime.fromisoformat(data['generatedAt'])+timedelta(seconds=seconds)
            newer['generatedAt']=stamp.isoformat().replace('+00:00','Z')
            newer['validUntil']=(stamp+timedelta(days=3)).isoformat().replace('+00:00','Z')
            for repo in newer['repositories']:repo['observedAt']=newer['generatedAt']
            for app in newer['applications']:app['publication']['observedAt']=newer['generatedAt']
            newer['applications'][0]['iconUrl']='https://kinoko34077.github.io/tarot-draw/'+name
            mock_catalog(page,newer)
            page.wait_for_function('!refreshing')
            page.evaluate('refreshCatalog()')
        publish('updated.svg',1)
        expect(card.locator('img')).to_have_attribute('src','https://kinoko34077.github.io/tarot-draw/updated.svg')
        expect(card.locator('img')).to_be_visible()
        expect(page.locator('#detail-url')).to_be_focused()
        publish('missing.svg',2)
        expect(card.locator('img')).to_have_attribute('src','https://kinoko34077.github.io/tarot-draw/missing.svg')
        expect(card.locator('img')).to_be_hidden()
        expect(card.locator('.glyph')).to_be_visible()
        expect(page.locator('#app-menu')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#app-menu')).to_be_hidden()
        print('PASS: '+engine+' context icon delayed load, live icon revision and failure fallback')
    finally:
        ctx.close()

def verify_context_placement(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':1100},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        data['applications'][0]['description']='確認済みの用途説明'
        mock_catalog(page,data)
        page.goto(base)
        expect(page.locator('#apps button')).to_have_count(4)
        target=page.locator('[data-alias=tarot]')
        target.click(button='right')
        menu=page.locator('#app-menu')
        expect(page.locator('#app-details')).to_be_visible()
        expect(menu).to_have_attribute('data-placement','split')
        tile=target.bounding_box()
        card=page.locator('#context-preview').bounding_box()
        actions=page.locator('#context-actions').bounding_box()
        assert card['y']+card['height']<=tile['y'] and actions['y']>=tile['y']+tile['height'],(engine,tile,card,actions)
        page.locator('#menu-cancel').click()
        expect(menu).to_be_hidden()
        # Put the selected list item near the bottom of a short portrait viewport.
        page.locator('#layout-toggle').click()
        page.set_viewport_size({'width':390,'height':640})
        bottom=page.locator('#apps button').last
        bottom.click(button='right')
        expect(menu).to_be_visible()
        box=menu.bounding_box()
        assert box['y']>=0 and box['y']+box['height']<=640,(engine,box)
        assert page.locator('#context-preview').bounding_box()['y']<bottom.bounding_box()['y']
        page.keyboard.press('Escape')
        expect(menu).to_be_hidden()
        print('PASS: '+engine+' immediate context preview, split above/below tile, portrait upper space, landscape side layout in theme/details')
    finally:
        ctx.close()

def verify_organization(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        mock_catalog(page,data)
        ctx.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock app</h1>',content_type='text/html'))
        page.goto(base)
        tarot=page.locator('[data-alias=tarot]')
        chord=page.locator('[data-alias=chord]')
        view=page.locator('#app-view')
        sort=page.locator('#app-sort')
        tiles=page.locator('#apps button:visible')
        expect(tiles).to_have_count(4)
        tarot.evaluate('el=>window.favoriteTile=el')
        # Count actual search work and unchanged accessibility writes, not timing.
        page.evaluate("""() => {
          const targets=new Set(apps.map(a=>a.title+' '+a.url));
          const normalize=String.prototype.normalize;
          let normalizations=0,mutations=0;
          String.prototype.normalize=function(...args){
            if(targets.has(String(this)))normalizations++;
            return normalize.apply(this,args);
          };
          const observer=new MutationObserver(records=>mutations+=records.length);
          observer.observe(document.querySelector('#apps'),{subtree:true,attributes:true,
            attributeFilter:['aria-haspopup','aria-pressed','aria-label']});
          observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
          observer.observe(document.querySelector('meta[name="theme-color"]'),{attributes:true,attributeFilter:['content']});
          for(const id of ['#theme-toggle','#layout-toggle']){
            observer.observe(document.querySelector(id),{attributes:true,childList:true,characterData:true,subtree:true,
              attributeFilter:['data-mode','aria-label','title','aria-pressed','disabled']});
          }
          window.readSearchWork=()=>{
            mutations+=observer.takeRecords().length;
            const result=[normalizations,mutations];normalizations=mutations=0;return result;
          };
          window.stopSearchWork=()=>{observer.disconnect();String.prototype.normalize=normalize;};
        }""")
        try:
            query=page.locator('#app-query')
            query.fill('ＴＡＲＯＴ')
            expect(tiles).to_have_count(1)
            assert page.evaluate('readSearchWork()')==[4,0]
            query.fill('ＴＡＲＯＴ draw')
            expect(tiles).to_have_count(1)
            assert page.evaluate('readSearchWork()')==[0,0]
            page.locator('#search-clear').click()
            expect(tiles).to_have_count(4)
            assert page.evaluate('readSearchWork()')==[0,0]
            assert tarot.evaluate('el=>el===window.favoriteTile')
        finally:
            page.evaluate('stopSearchWork()')
        tarot.click(button='right')
        page.locator('#menu-favorite').click()
        expect(tarot).to_have_attribute('data-favorite','')
        assert tarot.evaluate('el=>el===window.favoriteTile')
        view.select_option('favorites')
        expect(tiles).to_have_count(1)
        expect(tarot).to_be_visible()
        page.locator('#app-query').fill('chord')
        expect(tiles).to_have_count(0)
        page.locator('#search-clear').click()
        expect(tarot).to_be_visible()
        view.select_option('all')
        for app in (tarot,tarot,chord):
            app.click()
            expect(page.locator('#stage')).to_be_visible()
            go_home(page)
        view.select_option('recent')
        expect(tiles).to_have_count(2)
        sort.select_option('recent')
        expect(tiles.first).to_have_attribute('data-alias','chord')
        sort.select_option('frequency')
        expect(tiles.first).to_have_attribute('data-alias','tarot')
        view.select_option('all')
        warp=page.locator('[data-alias=warp]')
        warp.click(button='right')
        with page.expect_popup() as popup:
            page.locator('#menu-browser').click()
        popup.value.close()
        view.select_option('recent')
        expect(tiles).to_have_count(3)
        sort.select_option('recent')
        expect(tiles.first).to_have_attribute('data-alias','warp')
        page.reload()
        expect(tiles).to_have_count(4)
        expect(view).to_have_value('all')
        expect(tarot).to_have_attribute('data-favorite','')
        view.select_option('recent')
        expect(tiles).to_have_count(3)
        page.locator('details').last.locator('summary').click()
        page.locator('#history-reset').click()
        expect(tiles).to_have_count(0)
        view.select_option('favorites')
        tarot.click(button='right')
        page.locator('#menu-favorite').click()
        expect(tiles).to_have_count(0)
        expect(view).to_be_focused()
        view.select_option('all')
        page.evaluate("localStorage.setItem('kinotch-hub.preferences.v1','{broken')")
        page.reload()
        expect(tiles).to_have_count(4)
        expect(tarot).not_to_have_attribute('data-favorite','')
        page.evaluate("""() => {const original=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key==='kinotch-hub.preferences.v1')throw Error('denied');return original.call(this,key,value);};}""")
        tarot.click()
        go_home(page)
        view.select_option('recent')
        expect(tarot).to_be_visible()
        expect(tiles).to_have_count(1)
        # Confirmed removal cannot be reintroduced by local preferences.
        data['applications']=[a for a in data['applications'] if a['id']!='repo:1408820750:main']
        stamp=datetime.now(timezone.utc).replace(microsecond=0)+timedelta(seconds=2)
        data['generatedAt']=stamp.isoformat().replace('+00:00','Z')
        data['validUntil']=(stamp+timedelta(days=3)).isoformat().replace('+00:00','Z')
        page.unroute('**/catalog.json')
        mock_catalog(page,data)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(tarot).to_have_count(0)
        expect(tiles).to_have_count(0)
        print('PASS: '+engine+' favorite, search conjunction, recent/frequency, reload, removal, reset, corrupt and denied storage')
    finally:
        ctx.close()

def verify_manual_order(browser, engine):
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        mock_catalog(page,data)
        ctx.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock app</h1>',content_type='text/html'))
        page.goto(base)
        tiles=page.locator('#apps button:visible')
        expect(tiles).to_have_count(4)
        ids=lambda:tiles.evaluate_all('els=>els.map(el=>el.dataset.appId)')
        original=ids()
        tile=lambda ident:page.locator('[data-app-id="'+ident+'"]')
        sort=page.locator('#app-sort')
        edit=page.locator('#manual-edit')
        save=page.locator('#manual-save')
        cancel=page.locator('#manual-cancel')
        tile(original[0]).click(button='right')
        page.locator('#menu-favorite').click()
        sort.select_option('manual')
        edit.click()
        expect(page.locator('#app-query')).to_be_disabled()
        expect(sort).to_be_disabled()
        tile(original[0]).click()
        expect(tile(original[0])).to_have_attribute('aria-pressed','true')
        tile(original[-1]).click()
        expect(tiles.last).to_have_attribute('data-app-id',original[0])
        expect(page.locator('#stage')).to_be_hidden()
        tile(original[1]).click(button='right')
        expect(page.locator('#app-menu')).not_to_be_visible()
        cancel.click()
        assert ids()==original
        edit.click()
        start=tile(original[0]).bounding_box()
        target=tile(original[-1]).bounding_box()
        page.mouse.move(start['x']+start['width']/2,start['y']+start['height']/2)
        page.mouse.down()
        page.mouse.move(target['x']+target['width']/2,target['y']+target['height']/2,steps=8)
        expect(tile(original[-1])).to_have_attribute('data-drop-target','')
        page.mouse.up()
        expect(tiles.last).to_have_attribute('data-app-id',original[0])
        tile(original[0]).press('ArrowLeft')
        expected=original[1:3]+[original[0],original[3]]
        assert ids()==expected
        expect(tile(original[0])).to_be_focused()
        save.click()
        expect(edit).to_be_focused()
        page.reload()
        expect(sort).to_have_value('manual')
        expect(tiles).to_have_count(4)
        assert ids()==expected
        expect(tile(original[0])).to_have_attribute('data-favorite','')
        page.locator('#app-query').fill('chord')
        expect(edit).to_be_disabled()
        page.locator('#search-clear').click()
        assert ids()==expected
        sort.select_option('name')
        assert ids()==original
        sort.select_option('manual')
        assert ids()==expected
        edit.click()
        page.locator('#manual-reset').click()
        assert ids()==original
        page.keyboard.press('Escape')
        assert ids()==expected
        edit.click()
        page.locator('#manual-reset').click()
        save.click()
        assert ids()==original
        # Old or malformed optional manual state cannot resurrect a removed app.
        page.evaluate("""localStorage.setItem('kinotch-hub.preferences.v1',JSON.stringify({version:1,manualActive:true,manualOrder:['repo:999:main','bad','repo:1408820750:main','repo:1408820750:main']}))""")
        page.reload()
        expect(tiles).to_have_count(4)
        expect(sort).to_have_value('manual')
        expect(tiles.first).to_have_attribute('data-app-id','repo:1408820750:main')
        data['applications']=[a for a in data['applications'] if a['id']!='repo:1408820750:main']
        stamp=datetime.now(timezone.utc).replace(microsecond=0)+timedelta(seconds=2)
        data['generatedAt']=stamp.isoformat().replace('+00:00','Z')
        data['validUntil']=(stamp+timedelta(days=3)).isoformat().replace('+00:00','Z')
        page.unroute('**/catalog.json')
        mock_catalog(page,data)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(tiles).to_have_count(3)
        assert 'repo:1408820750:main' not in ids()
        page.evaluate("""() => {const original=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key==='kinotch-hub.preferences.v1')throw Error('denied');return original.call(this,key,value);};}""")
        remaining=ids()
        edit.click()
        tile(remaining[0]).press('ArrowRight')
        save.click()
        assert ids()==[remaining[1],remaining[0],remaining[2]]
        expect(page.locator('#feedback')).to_contain_text('端末に保存できません')
        tile(remaining[0]).click()
        expect(page.locator('#stage')).to_be_visible()
        go_home(page)
        print('PASS: '+engine+' manual order drag, tap, keyboard, cancel/reset, reload, filter, removed ID and denied storage')
    finally:
        ctx.close()

def verify_list_layout(browser, engine):
    ctx=browser.new_context(viewport={'width':320,'height':568},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        mock_catalog(page,data)
        ctx.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock app</h1>',content_type='text/html'))
        page.goto(base)
        tiles=page.locator('#apps button:visible')
        expect(tiles).to_have_count(4)
        order=lambda:tiles.evaluate_all('els=>els.map(el=>el.dataset.appId)')
        original=order()
        chord=page.locator('[data-alias=chord]')
        chord.evaluate('el=>window.listTile=el')
        toggle=page.locator('#layout-toggle')
        expect(toggle).to_have_attribute('aria-pressed','false')
        toggle.click()
        expect(toggle).to_have_attribute('aria-pressed','true')
        expect(page.locator('#apps')).to_have_attribute('data-list','')
        assert chord.evaluate('el=>el===window.listTile')
        assert order()==original
        a,b=tiles.nth(0).bounding_box(),tiles.nth(1).bounding_box()
        assert abs(a['x']-b['x'])<1 and b['y']>a['y']+a['height']
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        chord.click(button='right')
        page.locator('#menu-favorite').click()
        page.locator('#app-query').fill('chord')
        expect(tiles).to_have_count(1)
        expect(chord).to_have_attribute('data-favorite','')
        chord.click()
        expect(page.locator('#stage')).to_be_visible()
        go_home(page)
        expect(chord).to_be_focused()
        expect(page.locator('#app-query')).to_have_value('chord')
        page.locator('#search-clear').click()
        page.locator('#app-sort').select_option('manual')
        page.locator('#manual-edit').click()
        expect(toggle).to_be_disabled()
        tiles.first.press('ArrowDown')
        page.locator('#manual-save').click()
        expected=[original[1],original[0],*original[2:]]
        assert order()==expected
        page.reload()
        expect(toggle).to_have_attribute('aria-pressed','true')
        expect(tiles).to_have_count(4)
        assert order()==expected
        page.set_viewport_size({'width':844,'height':390})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        toggle.click()
        expect(toggle).to_have_attribute('aria-pressed','false')
        assert order()==expected
        page.reload()
        expect(toggle).to_have_attribute('aria-pressed','false')
        expect(tiles).to_have_count(4)
        expect(chord).to_have_attribute('data-favorite','')
        page.evaluate("""localStorage.setItem('kinotch-hub.preferences.v1',JSON.stringify({version:1,layout:'unknown'}))""")
        page.reload()
        expect(toggle).to_have_attribute('aria-pressed','false')
        page.evaluate("""() => {const original=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key==='kinotch-hub.preferences.v1')throw Error('denied');return original.call(this,key,value);};}""")
        toggle.click()
        expect(toggle).to_have_attribute('aria-pressed','true')
        expect(page.locator('#feedback')).to_contain_text('端末に保存できません')
        print('PASS: '+engine+' list layout, same tile, filter, menu, launch, order, reload, resize, invalid and denied storage')
    finally:
        ctx.close()

def verify_categories(browser, engine):
    ctx=browser.new_context(viewport={'width':320,'height':568},service_workers='block')
    try:
        page=ctx.new_page()
        data=catalog_fixture()
        data['applications'][0]['category']='生活・実用'
        data['applications'][1]['category']='音楽・音響'
        data['applications'][2]['category']='音楽・音響'
        data['applications'][3]['category']='\x00'
        mock_catalog(page,data)
        ctx.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock app</h1>',content_type='text/html'))
        page.goto(base)
        view=page.locator('#app-view')
        tiles=page.locator('#apps button:visible')
        expect(tiles).to_have_count(4)
        expect(view.locator('option[value="category:音楽・音響"]')).to_have_count(1)
        chord=page.locator('[data-alias=chord]')
        chord.evaluate('el=>window.categoryTile=el')
        view.select_option('category:音楽・音響')
        expect(tiles).to_have_count(2)
        page.locator('#app-query').fill('chord')
        expect(tiles).to_have_count(1)
        expect(chord).to_be_visible()
        page.locator('#search-clear').click()
        page.set_viewport_size({'width':568,'height':320})
        expect(view).to_have_value('category:音楽・音響')
        expect(tiles).to_have_count(2)
        assert chord.evaluate('el=>el===window.categoryTile')
        chord.click()
        go_home(page)
        expect(view).to_have_value('category:音楽・音響')
        expect(chord).to_be_focused()
        view.select_option('unclassified')
        expect(tiles).to_have_count(1)
        expect(page.locator('[data-alias=clock]')).to_be_visible()
        view.select_option('category:生活・実用')
        expect(tiles).to_have_count(1)
        data['applications'][0].pop('category')
        stamp=datetime.now(timezone.utc).replace(microsecond=0)+timedelta(seconds=2)
        data['generatedAt']=stamp.isoformat().replace('+00:00','Z')
        data['validUntil']=(stamp+timedelta(days=3)).isoformat().replace('+00:00','Z')
        page.unroute('**/catalog.json')
        mock_catalog(page,data)
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(tiles).to_have_count(0)
        expect(view).to_have_value('category:生活・実用')
        view.select_option('all')
        expect(tiles).to_have_count(4)
        view.select_option('unclassified')
        expect(tiles).to_have_count(2)
        print('PASS: '+engine+' categories, uncategorized, search, return, resize and catalog update')
    finally:
        ctx.close()

def verify_mobile_matrix(browser, engine):
    # Actual launcher and generated catalog; only external responses are fixtures.
    # Viewport changes test web layout, not OS rotation or physical safe areas.
    data=json.loads((ROOT/'preview/catalog.json').read_text(encoding='utf-8'))
    count=sum(a['kind']!='documentation' for a in data['applications'])
    for width,height in ((320,568),(390,844),(430,932),(768,1024)):
        ctx=browser.new_context(viewport={'width':width,'height':height},
                                is_mobile=True,has_touch=True,device_scale_factor=2,
                                service_workers='block')
        try:
            page=ctx.new_page()
            page.route('https://**/*',lambda route:route.fulfill(
                status=200,body='<h1>Mock external candidate</h1>',content_type='text/html'))
            page.goto(base+'#fixture')
            expect(page.locator('#apps button')).to_have_count(count+1)
            probe=page.locator('[data-app-id=probe]')
            handle=page.locator('#home-handle')
            back=page.locator('#back')
            session=ctx.new_cdp_session(page) if engine=='chromium' else None
            def touch(kind,points):
                session.send('Input.dispatchTouchEvent',{'type':kind,'touchPoints':points})
            def center(locator):
                box=locator.bounding_box()
                assert box is not None
                return box['x']+box['width']/2,box['y']+box['height']/2
            def bounds(locator):
                box=locator.bounding_box()
                size=page.viewport_size
                assert box is not None and box['x']>=-1 and box['y']>=-1 and box['x']+box['width']<=size['width']+1 and box['y']+box['height']<=size['height']+1,(engine,size,box)
                return box
            def grid():
                layout=page.evaluate("""() => ({
                    width:innerWidth,height:innerHeight,
                    overflow:document.documentElement.scrollWidth>innerWidth+1,
                    clipped:[...document.querySelectorAll('.app-name')].filter(e=>e.scrollHeight>e.clientHeight+1||e.scrollWidth>e.clientWidth+1).map(e=>e.textContent)
                })""")
                size=page.viewport_size
                assert layout['width']==size['width'] and layout['height']==size['height'],(engine,size,layout)
                assert not layout['overflow'] and not layout['clipped'],(engine,size,layout)
            def drag(dx,dy,target=handle):
                x,y=center(target)
                if session:
                    touch('touchStart',[{'x':x,'y':y}])
                    touch('touchMove',[{'x':x+dx,'y':y+dy}])
                    touch('touchEnd',[])
                else:
                    # WebKit has tap automation; this is a real mouse-pointer drag,
                    # not a claim of physical touch swipe equivalence.
                    page.mouse.move(x,y)
                    page.mouse.down()
                    page.mouse.move(x+dx,y+dy,steps=4)
                    page.mouse.up()
            def check_frame(size):
                rect=bounds(page.locator('iframe'))
                assert abs(rect['width']-size['width'])<=1 and abs(rect['height']-size['height'])<=1,(engine,size,rect)
                bounds(handle)
                assert page.locator('iframe').evaluate('el=>el===window.matrixFrame')
                expect(page.frame_locator('iframe').locator('#draft')).to_have_value('keep across rotation')
            grid()
            search=page.locator('#app-query')
            clear=page.locator('#search-clear')
            tarot=page.locator('[data-alias=tarot]')
            tarot.evaluate('el=>window.searchTile=el')
            search.fill('ＴＡＲＯＴ draw')
            expect(page.locator('#apps button:visible')).to_have_count(1)
            expect(tarot).to_be_visible()
            expect(page.locator('#search-status')).to_have_text('1件のアプリ')
            search.fill('no-match-987654321')
            expect(page.locator('#apps button:visible')).to_have_count(0)
            expect(page.locator('#search-status')).to_contain_text('該当するアプリがありません')
            clear.tap()
            expect(search).to_have_value('')
            expect(search).to_be_focused()
            expect(page.locator('#apps button:visible')).to_have_count(count+1)
            assert tarot.evaluate('el=>el===window.searchTile')
            search.fill('tarot-draw')
            expect(tarot).to_be_visible()
            page.set_viewport_size({'width':height,'height':width})
            expect(search).to_have_value('tarot-draw')
            expect(page.locator('#apps button:visible')).to_have_count(1)
            page.set_viewport_size({'width':width,'height':height})
            clear.tap()
            grid()
            probe.scroll_into_view_if_needed()
            if session:
                x,y=center(probe)
                touch('touchStart',[{'x':x,'y':y}])
                expect(page.locator('#app-menu')).to_be_visible()
                touch('touchEnd',[])
            else:
                probe.click(button='right')
            # The original long-press release must not activate any menu action.
            expect(page.locator('#app-menu')).to_be_visible()
            expect(page.locator('iframe')).to_have_count(0)
            expect(page.locator('#app-details')).to_be_visible()
            expect(page.locator('#manual-share')).to_be_hidden()
            bounds(page.locator('#app-menu'))
            page.locator('#menu-cancel').tap()
            expect(page.locator('#app-menu')).to_be_hidden()
            # Keep a menu open while a wide viewport becomes narrow.
            # Select the rightmost visible tile so stale x coordinates fail.
            page.set_viewport_size({'width':height,'height':width})
            if width==430:
                probe.click(button='right')
                bounds(page.locator('#app-menu'))
                page.evaluate("""Object.defineProperty(navigator,'share',{configurable:true,value:undefined});
                    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('denied')}}})""")
                page.locator('#menu-share').click()
                expect(page.locator('#manual-share')).to_be_visible()
                expect(page.locator('#share-url')).to_be_focused()
                expect(page.locator('#share-url')).to_have_value(base+'fixture.html')
                bounds(page.locator('#app-menu'))
                page.locator('#menu-cancel').tap()
                expect(page.locator('#app-menu')).to_be_hidden()
                expect(page.locator('iframe')).to_have_count(0)
            tile_id=page.locator('#apps button').evaluate_all("""tiles=>tiles
                .filter(e=>{const r=e.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})
                .sort((a,b)=>b.getBoundingClientRect().right-a.getBoundingClientRect().right)[0].dataset.appId""")
            wide_tile=page.locator('[data-app-id="'+tile_id+'"]')
            wide_tile.click(button='right')
            title=page.locator('#menu-title').inner_text()
            expect(page.locator('#menu-open')).to_be_focused()
            bounds(page.locator('#app-menu'))
            for w,h in ((width,height),(height,width),(width,height)):
                page.set_viewport_size({'width':w,'height':h})
                page.wait_for_function("""() => {
                    const m=document.querySelector('#app-menu'),r=m.getBoundingClientRect();
                    return m.open&&r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1;
                }""")
                bounds(page.locator('#app-menu'))
                expect(page.locator('#menu-title')).to_have_text(title)
                expect(page.locator('#menu-open')).to_be_focused()
            page.locator('#menu-cancel').tap()
            expect(page.locator('#app-menu')).to_be_hidden()
            expect(page.locator('iframe')).to_have_count(0)
            probe.scroll_into_view_if_needed()
            probe.tap()
            frame=page.frame_locator('iframe')
            frame.locator('#draft').fill('keep across rotation')
            page.locator('iframe').evaluate('el=>window.matrixFrame=el')
            expect(back).to_be_hidden()
            check_frame(page.viewport_size)
            drag(-65,0)
            expect(back).to_be_visible()
            bounds(back)
            drag(35,0)
            expect(back).to_be_hidden()
            y0=handle.bounding_box()['y']
            drag(0,60)
            assert handle.bounding_box()['y']>y0+30
            drag(-round(width*.65),0)
            expect(page.locator('#home-dock')).to_have_attribute('data-side','left')
            check_frame(page.viewport_size)
            # Change orientation without replacing the running iframe or its input.
            page.set_viewport_size({'width':height,'height':width})
            check_frame(page.viewport_size)
            handle.tap()
            expect(back).to_be_visible()
            bounds(back)
            handle.tap()
            expect(back).to_be_hidden()
            drag(round(height*.65),0)
            expect(page.locator('#home-dock')).to_have_attribute('data-side','right')
            drag(-65,0)
            expect(back).to_be_visible()
            check_frame(page.viewport_size)
            # Moving on the return button is not a tap; keep the running frame.
            drag(0,-20,back)
            check_frame(page.viewport_size)
            expect(back).to_be_visible()
            # Record the actual event path at the first rotation-dependent return.
            page.evaluate("""() => {
                window.matrixEvents=[];
                for(const kind of ['pointerdown','pointerup','pointercancel','touchstart','touchend','click'])
                    document.addEventListener(kind,e=>window.matrixEvents.push({
                        kind,target:e.target.id||e.target.tagName,x:e.clientX,y:e.clientY,
                        pointerType:e.pointerType,detail:e.detail
                    }),true);
            }""")
            before=page.evaluate("""() => {
                const b=document.querySelector('#back'),r=b.getBoundingClientRect(),v=visualViewport;
                return {rect:[r.x,r.y,r.width,r.height],
                        hit:document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.id,
                        viewport:[v.width,v.height,v.scale,v.offsetLeft,v.offsetTop],
                        scroll:[scrollX,scrollY],focus:document.activeElement?.id};
            }""")
            back.tap()
            try:
                # Observe the delayed compatibility-click window as well as immediate return.
                page.wait_for_timeout(400)
                expect(page.locator('iframe')).to_have_count(0)
            except AssertionError:
                print('RETURN_DIAGNOSTIC',engine,width,height,before,page.evaluate("""() => ({
                    events:window.matrixEvents,stage:document.querySelector('#stage').hidden,
                    expanded:document.querySelector('#home-dock').dataset.expanded,
                    frame:document.querySelector('iframe')?.getAttribute('src')
                })"""),flush=True)
                raise
            grid()
            # A different catalog target must be usable after rotation and return.
            tile=page.locator('[data-alias=tarot]')
            tile.scroll_into_view_if_needed()
            tile.tap()
            expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/tarot-draw/')
            expect(page.frame_locator('iframe').locator('h1')).to_have_text('Mock external candidate')
            handle.tap()
            expect(back).to_be_visible()
            back.press('Enter')
            expect(page.locator('iframe')).to_have_count(0)
            page.set_viewport_size({'width':width,'height':height})
            grid()
            print(f'PASS: mobile matrix {engine} {width}x{height} <-> {height}x{width}: layout, menu resize, tap, drag, retained input, switch, home',flush=True)
        finally:
            ctx.close()

try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # Inspect the actual install handler's Requests without relying on
        # browser HTTP-cache heuristics. Existing real SW/offline tests follow.
        install_page=browser.new_page()
        install_page.goto('about:blank')
        sw=(ROOT/'preview/sw.js').read_text(encoding='utf-8')
        requests=install_page.evaluate("""async source => {
            let installed,done;
            const self={registration:{scope:'https://example.test/hub/'},
                        addEventListener:(kind,handler)=>{if(kind==='install')installed=handler;}};
            const result=[];
            const caches={open:async()=>({addAll:async requests=>{
                for(const r of requests)result.push([r.url,r.cache]);
            }})};
            new Function('self','caches',source)(self,caches);
            installed({waitUntil:p=>{done=p}});
            await done;return result;
        }""",sw)
        assert len(requests)==11 and len({url for url,_ in requests})==11
        assert all(url.startswith('https://example.test/hub/') and mode=='reload' for url,mode in requests)
        install_page.close()
        print('PASS: all eleven shell precache requests bypass browser HTTP cache on install')
        for viewport in ({'width':390,'height':844},{'width':844,'height':390}):
            page = browser.new_page(viewport=viewport)
            page.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock external candidate</h1>',content_type='text/html'))
            page.route('**/tarot-draw/favicon.svg',lambda route:route.fulfill(status=200,content_type='image/svg+xml',body='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="red"/></svg>'))
            page.route('**/standby-display/icon-192.png',lambda route:route.abort())
            mock_catalog(page,catalog_fixture())
            page.goto(base+'#fixture')
            expect(page.locator('#apps button')).to_have_count(5)
            assert page.locator('.app-icon').count()==5
            page.locator('[data-alias=tarot] img').wait_for(state='visible')
            assert page.locator('[data-alias=tarot] img').evaluate('img=>img.naturalWidth')==32
            assert not page.locator('[data-alias=tarot] .glyph').is_visible()
            expect(page.locator('[data-alias=clock] img')).to_have_js_property('complete', True)
            assert page.locator('[data-alias=clock] .glyph').is_visible()
            assert not page.locator('[data-alias=clock] img').is_visible()
            if viewport['width']==390:
                assert page.locator('#apps').evaluate("el=>getComputedStyle(el).gridTemplateColumns.split(' ').length")==4
            tile=page.locator('[data-alias=tarot]')
            tile.click(button='right')
            assert page.locator('#app-menu').is_visible()
            assert page.locator('#menu-title').inner_text()=='Tarot Draw'
            assert page.locator('iframe').count()==0
            page.evaluate("Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{window.shared=data}})")
            page.locator('#menu-share').click()
            page.locator('#app-menu').wait_for(state='hidden')
            assert page.evaluate("() => window.shared")=={'text':'https://kinoko34077.github.io/tarot-draw/'}
            tile.focus()
            page.keyboard.press('Shift+F10')
            assert page.locator('#app-menu').is_visible()
            page.evaluate("""Object.defineProperty(navigator,'share',{configurable:true,value:undefined});
              Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async url=>{window.copied=url}}})""")
            page.locator('#menu-share').click()
            page.locator('#app-menu').wait_for(state='hidden')
            assert page.evaluate("() => window.copied")=='https://kinoko34077.github.io/tarot-draw/'
            tile.click(button='right')
            page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('denied')}}})")
            page.locator('#menu-share').click()
            page.locator('#manual-share').wait_for(state='visible')
            assert page.locator('#share-url').input_value()=='https://kinoko34077.github.io/tarot-draw/'
            page.keyboard.press('Escape')
            page.locator('#app-menu').wait_for(state='hidden')
            assert page.locator('iframe').count()==0
            manifest=page.request.get(base+'manifest.webmanifest').json()
            assert manifest['scope']=='./' and manifest['start_url']=='./' and manifest['display']=='standalone'
            assert page.locator('link[rel="apple-touch-icon"]').get_attribute('href')=='./apple-touch-icon.png'
            assert {(i['src'],i['sizes']) for i in manifest['icons']}=={('./icon.svg','any'),('./icon-192.png','192x192'),('./icon-512.png','512x512')}
            for name,size in [('apple-touch-icon.png',180),('icon-192.png',192),('icon-512.png',512)]:
                response=page.request.get(base+name)
                assert response.ok and response.headers['content-type'].split(';')[0]=='image/png'
                raw=response.body()
                assert raw[:8]==b'\x89PNG\r\n\x1a\n' and int.from_bytes(raw[16:20],'big')==size and int.from_bytes(raw[20:24],'big')==size
            page.locator('[data-app-id=probe]').click()
            frame=page.frame_locator('iframe')
            frame.locator('#draft').fill('test')
            assert frame.locator('#draft').input_value()=='test'
            frame.locator('#check').click()
            assert json.loads(frame.locator('#result').inner_text())=={'storage':False,'parentAccess':False}
            assert page.url==base+'#fixture'
            rect=page.locator('iframe').bounding_box()
            assert rect['width']==viewport['width'] and rect['height']==viewport['height'],rect
            go_home(page)
            assert page.locator('iframe').count()==0
            for app_id,url in [('tarot','https://kinoko34077.github.io/tarot-draw/'),('chord','https://kinoko34077.github.io/Micro-Chordbot/'),('warp','https://kinoko34077.github.io/frequency-warp-vst/'),('clock','https://standby-display.kinotch.workers.dev/')]:
                page.locator(f'[data-alias={app_id}]').click()
                assert page.locator('iframe').get_attribute('src')==url
                assert page.locator('iframe').get_attribute('sandbox')=='allow-scripts'
                assert page.url==base+'#fixture'
                go_home(page)
            page.evaluate('navigator.serviceWorker.ready')
            page.goto(base)
            page.reload()
            page.wait_for_function('() => !!navigator.serviceWorker.controller')
            expect(page.locator('#apps button')).to_have_count(4)
            page.unroute('**/catalog.json')
            page.route('**/catalog.json',lambda route:route.abort())
            page.context.set_offline(True)
            page.reload()
            expect(page.locator('#apps button')).to_have_count(4)
            page.context.set_offline(False)
            page.close()
        context=browser.new_context(viewport={'width':390,'height':844},has_touch=True,is_mobile=True)
        page=context.new_page()
        page.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock external candidate</h1>',content_type='text/html'))
        mock_catalog(page,catalog_fixture())
        page.goto(base+'#fixture')
        tile=page.locator('[data-app-id=probe]')
        tile.wait_for()
        rect=tile.bounding_box()
        x,y=rect['x']+rect['width']/2,rect['y']+rect['height']/2
        session=context.new_cdp_session(page)
        def touch(kind, points):
            session.send('Input.dispatchTouchEvent',{'type':kind,'touchPoints':points})
        touch('touchStart',[{'x':x,'y':y}])
        page.locator('#app-menu').wait_for(state='visible')
        touch('touchEnd',[])
        page.wait_for_timeout(150)
        assert page.locator('#app-menu').is_visible(), 'long press release dismissed menu'
        assert page.locator('iframe').count()==0
        page.locator('#menu-cancel').tap()
        page.locator('#app-menu').wait_for(state='hidden')
        touch('touchStart',[{'x':x,'y':y}])
        touch('touchMove',[{'x':x,'y':y+30}])
        page.wait_for_timeout(650)
        touch('touchEnd',[])
        assert not page.locator('#app-menu').is_visible(), 'scroll triggered long press'
        assert page.locator('iframe').count()==0
        tile.tap()
        page.frame_locator('iframe').locator('#draft').wait_for()
        handle=page.locator('#home-handle')
        expect(page.locator('#back')).to_be_hidden()
        expect(page.locator('#stage-browser,#stage-retry')).to_have_count(0)
        box=handle.bounding_box()
        assert box['width']<=16 and box['height']<=56
        def swipe(dx,dy):
            r=handle.bounding_box()
            sx,sy=r['x']+r['width']/2,r['y']+r['height']/2
            touch('touchStart',[{'x':sx,'y':sy}])
            touch('touchMove',[{'x':sx+dx,'y':sy+dy}])
            touch('touchEnd',[])
        swipe(-65,0)
        expect(page.locator('#back')).to_be_visible()
        # No iframe replacement when changing the dock.
        page.frame_locator('iframe').locator('#draft').fill('keep')
        swipe(35,0)
        expect(page.locator('#back')).to_be_hidden()
        handle.tap()
        expect(page.locator('#back')).to_be_visible()
        handle.tap()
        expect(page.locator('#back')).to_be_hidden()
        y0=handle.bounding_box()['y']
        swipe(0,100)
        assert handle.bounding_box()['y']>y0+50
        expect(page.locator('#back')).to_be_hidden()
        swipe(-300,0)
        expect(page.locator('#home-dock')).to_have_attribute('data-side','left')
        expect(page.locator('#back')).to_be_hidden()
        swipe(70,0)
        expect(page.locator('#back')).to_be_visible()
        expect(page.frame_locator('iframe').locator('#draft')).to_have_value('keep')
        page.locator('#back').tap()
        context.close()
        # New application arrives as data, with no individual launch permission.
        ctx=browser.new_context()
        page=ctx.new_page()
        page.route('https://**/*',lambda route:route.fulfill(status=200,body='<h1>Mock external candidate</h1>',content_type='text/html'))
        data=catalog_fixture()
        now=data['generatedAt']
        data['repositories'].append(dict(id='99',fullName='kinoko34077/new-app',visibility='public',archived=True,observedAt=now))
        data['applications'].append(dict(id='repo:99:main',repositoryId='99',title='New app',kind='application',canonicalUrl='https://kinoko34077.github.io/new-app/',publication=dict(basis='github-pages',observedAt=now)))
        mock_catalog(page,data)
        page.goto(base)
        fresh=page.locator('[data-app-id="repo:99:main"]')
        expect(page.locator('#repo-summary')).to_have_text('公開リポジトリ (5)')
        page.locator('#repo-summary').click()
        expect(page.locator('#repo-list [data-repo-id="99"]')).to_have_attribute('href','https://github.com/kinoko34077/new-app')
        page.locator('#repo-summary').click()
        fresh.click()
        assert not page.locator('#app-menu').is_visible()
        expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/new-app/')
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts')
        expect(page.locator('#stage-browser,#stage-retry')).to_have_count(0)
        page.frame_locator('iframe').locator('h1').wait_for()
        expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/new-app/')
        go_home(page)
        fresh.click(button='right')
        expect(page.locator('#app-menu')).to_be_visible()
        page.locator('#menu-cancel').click()
        # Removal in a newer snapshot replaces cached state, never merges.
        page.unroute('**/catalog.json')
        data['repositories'].pop();data['applications'].pop()
        t=datetime.fromisoformat(now)+timedelta(seconds=1)
        data['generatedAt']=t.isoformat().replace('+00:00','Z')
        mock_catalog(page,data)
        page.reload()
        expect(page.locator('#apps button')).to_have_count(4)
        assert fresh.count()==0
        expect(page.locator('#repo-list [data-repo-id="99"]')).to_have_count(0)
        # Stale catalog retains usable links; known removals do not return.
        page.unroute('**/catalog.json')
        expired=datetime.now(timezone.utc)-timedelta(days=4)
        data['generatedAt']=expired.replace(microsecond=0).isoformat().replace('+00:00','Z')
        for item in data['repositories']:item['observedAt']=data['generatedAt']
        for item in data['applications']:item['publication']['observedAt']=data['generatedAt']
        data['validUntil']=(expired+timedelta(days=3)).replace(microsecond=0).isoformat().replace('+00:00','Z')
        page.evaluate("(data)=>localStorage.setItem('kinotch-hub.catalog.v1',JSON.stringify(data))",data)
        mock_catalog(page,data)
        page.reload()
        expect(page.locator('#catalog-status')).to_contain_text('更新遅延')
        expect(page.locator('#apps button')).to_have_count(4)
        page.locator('[data-alias=tarot]').click()
        expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/tarot-draw/')
        go_home(page)
        assert fresh.count()==0
        ctx.close()
        # Saved catalog is visible before the network responds; identical
        # successful observations must not rewrite storage or replace tiles.
        ctx=browser.new_context(service_workers='block')
        page=ctx.new_page()
        data=catalog_fixture()
        page.route('https://**/*',lambda route:route.abort())
        page.add_init_script(script="""(() => {
            localStorage.setItem('kinotch-hub.catalog.v1', %s);
            window.catalogWrites=0;
            const setItem=Storage.prototype.setItem;
            Storage.prototype.setItem=function(key,value){
                if(key==='kinotch-hub.catalog.v1')window.catalogWrites++;
                return setItem.call(this,key,value);
            };
        })();""" % json.dumps(json.dumps(data,ensure_ascii=False,separators=(',',':'))))
        pending=[]
        page.route('**/catalog.json',lambda route:pending.append(route))
        with page.expect_request('**/catalog.json'):
            page.goto(base,wait_until='domcontentloaded')
        expect(page.locator('#apps button')).to_have_count(4,timeout=2000)
        expect(page.locator('#catalog-status')).to_contain_text('保持済み一覧')
        assert len(pending)==1
        tile=page.locator('[data-alias=tarot]')
        tile.evaluate('el=>window.cachedTile=el')
        tile.focus()
        pending.pop().fulfill(status=200,json=data)
        page.wait_for_function('() => !refreshing')
        expect(page.locator('#catalog-status')).not_to_contain_text('保持済み一覧')
        assert page.evaluate('window.catalogWrites')==0
        assert tile.evaluate('el=>el===window.cachedTile&&document.activeElement===el')
        # Subsequent successful refresh of the same content is also write-free.
        page.unroute('**/catalog.json')
        mock_catalog(page,data)
        page.evaluate('refreshCatalog()')
        assert page.evaluate('window.catalogWrites')==0
        # A genuine newer deletion still replaces and persists the snapshot.
        data['applications'].pop(0);data['repositories'].pop(0)
        data['generatedAt']=(datetime.fromisoformat(data['generatedAt'])+timedelta(seconds=1)).isoformat().replace('+00:00','Z')
        data['validUntil']=(datetime.fromisoformat(data['generatedAt'])+timedelta(days=3)).isoformat().replace('+00:00','Z')
        page.evaluate('refreshCatalog()')
        expect(page.locator('#apps button')).to_have_count(3)
        assert page.evaluate('window.catalogWrites')==1
        assert page.evaluate("JSON.parse(localStorage.getItem(CatalogRuntime.key)).applications.length")==3
        ctx.close()
        # The final network result still wins at equal generation on startup.
        ctx=browser.new_context(service_workers='block')
        page=ctx.new_page()
        old_data=catalog_fixture()
        mock_catalog(page,old_data)
        page.goto(base)
        page.wait_for_function('() => !refreshing')
        equal=json.loads(json.dumps(old_data))
        removed=equal['applications'].pop(0)['id']
        equal['repositories'].pop(0)
        page.unroute('**/catalog.json')
        mock_catalog(page,equal)
        page.reload()
        page.wait_for_function('() => !refreshing')
        expect(page.locator('#apps button')).to_have_count(3)
        expect(page.locator('[data-app-id="'+removed+'"]')).to_have_count(0)
        ctx.close()
        print('PASS: cached-first startup before network, unchanged catalog zero writes, newer and equal-generation startup deletion persisted')
        # Partial publication retention is distinct from a fresh catalog generation.
        ctx=browser.new_context()
        page=ctx.new_page()
        data=catalog_fixture()
        mock_catalog(page,data)
        page.goto(base)
        expect(page.locator('#apps button')).to_have_count(4)
        expect(page.locator('#catalog-status')).not_to_contain_text('確認保留')
        def advance_observations(held=()):
            t=datetime.fromisoformat(data['generatedAt'])+timedelta(seconds=1)
            data['generatedAt']=t.isoformat().replace('+00:00','Z')
            data['validUntil']=(t+timedelta(days=3)).isoformat().replace('+00:00','Z')
            for repo in data['repositories']:repo['observedAt']=data['generatedAt']
            for app in data['applications']:
                if app['id'] not in held:app['publication']['observedAt']=data['generatedAt']
            page.evaluate('refreshCatalog()')
        first=data['applications'][0]['id']
        advance_observations((first,))
        expect(page.locator('#catalog-status')).to_contain_text('確認保留 1件')
        expect(page.locator('#apps button')).to_have_count(4)
        advance_observations()
        expect(page.locator('#catalog-status')).not_to_contain_text('確認保留')
        # A temporarily failed storage write must not permit a stale response
        # to resurrect a deletion after storage becomes available again.
        older=json.loads(json.dumps(data))
        page.evaluate("""() => {
            window.originalSetItem=Storage.prototype.setItem;
            Storage.prototype.setItem=function(key,value){
                if(key===CatalogRuntime.key)throw Error('fixture storage unavailable');
                return window.originalSetItem.call(this,key,value);
            };
        }""")
        data['applications'].pop(0);data['repositories'].pop(0)
        advance_observations()
        expect(page.locator('#apps button')).to_have_count(3)
        page.evaluate('() => { Storage.prototype.setItem=window.originalSetItem; }')
        page.unroute('**/catalog.json')
        mock_catalog(page,older)
        page.evaluate('refreshCatalog()')
        expect(page.locator('#apps button')).to_have_count(3)
        assert page.evaluate("JSON.parse(localStorage.getItem(CatalogRuntime.key)).applications.length")==3
        page.unroute('**/catalog.json')
        page.route('**/catalog.json',lambda route:route.abort())
        page.reload()
        expect(page.locator('#apps button')).to_have_count(3)
        expect(page.locator('[data-app-id="'+first+'"]')).to_have_count(0)
        ctx.close()
        print('PASS: partial publication status/recovery and in-memory snapshot storage recovery')
        # A delayed response/failure in one tab must adopt a newer catalog
        # already saved by another tab sharing the same origin storage.
        for fail in (False,True):
            ctx=browser.new_context(service_workers='block')
            ctx.route('https://**/*',lambda route:route.abort())
            page_a=ctx.new_page()
            page_b=ctx.new_page()
            older=catalog_fixture()
            newer=json.loads(json.dumps(older))
            removed=newer['applications'].pop(0)['id']
            newer['repositories'].pop(0)
            t=datetime.fromisoformat(newer['generatedAt'])+timedelta(seconds=1)
            newer['generatedAt']=t.isoformat().replace('+00:00','Z')
            newer['validUntil']=(t+timedelta(days=3)).isoformat().replace('+00:00','Z')
            for repo in newer['repositories']:repo['observedAt']=newer['generatedAt']
            for app in newer['applications']:app['publication']['observedAt']=newer['generatedAt']
            for tab in (page_a,page_b):
                mock_catalog(tab,older)
                tab.goto(base)
                expect(tab.locator('#apps button')).to_have_count(4)
                tab.wait_for_function('() => !refreshing')
            page_a.unroute('**/catalog.json')
            pending=[]
            page_a.route('**/catalog.json',lambda route:pending.append(route))
            with page_a.expect_request('**/catalog.json'):
                page_a.evaluate('() => { void refreshCatalog(); }')
            page_b.unroute('**/catalog.json')
            mock_catalog(page_b,newer)
            page_b.evaluate('refreshCatalog()')
            expect(page_b.locator('#apps button')).to_have_count(3)
            assert page_b.evaluate("JSON.parse(localStorage.getItem(CatalogRuntime.key)).generatedAt")==newer['generatedAt']
            assert len(pending)==1
            if fail:pending[0].abort()
            else:pending[0].fulfill(status=200,json=older)
            expect(page_a.locator('#apps button')).to_have_count(3)
            expect(page_a.locator('[data-app-id="'+removed+'"]')).to_have_count(0)
            assert page_a.evaluate("JSON.parse(localStorage.getItem(CatalogRuntime.key)).generatedAt")==newer['generatedAt']
            page_a.unroute('**/catalog.json')
            page_a.route('**/catalog.json',lambda route:route.abort())
            page_a.reload()
            expect(page_a.locator('#apps button')).to_have_count(3)
            expect(page_a.locator('[data-app-id="'+removed+'"]')).to_have_count(0)
            ctx.close()
        print('PASS: concurrent catalog reads adopt latest stored deletion on delayed response/failure')
        # Live refresh must not replace unchanged controls, dismiss a valid
        # menu, reload a running frame, or keep a removed target launchable.
        ctx=browser.new_context(viewport={'width':390,'height':844})
        page=ctx.new_page()
        page.route('https://**/*',lambda route:route.fulfill(status=200,body='<input id="draft">',content_type='text/html'))
        data=catalog_fixture()
        def advance():
            data['generatedAt']=(datetime.fromisoformat(data['generatedAt'])+timedelta(seconds=1)).isoformat().replace('+00:00','Z')
            data['validUntil']=(datetime.fromisoformat(data['generatedAt'])+timedelta(days=3)).isoformat().replace('+00:00','Z')
            page.evaluate('refreshCatalog()')
        mock_catalog(page,data)
        page.goto(base)
        tile=page.locator('[data-alias=tarot]')
        tile.wait_for()
        tile.evaluate('el=>window.originalTile=el')
        search=page.locator('#app-query')
        search.fill('ＴＡＲＯＴ draw')
        expect(page.locator('#apps button:visible')).to_have_count(1)
        tile.focus()
        advance()
        assert tile.evaluate('el=>el===window.originalTile&&document.activeElement===el')
        tile.click(button='right')
        page.locator('#menu-share').focus()
        advance()
        expect(page.locator('#app-menu')).to_be_visible()
        assert page.locator('#menu-share').evaluate('el=>document.activeElement===el')
        assert tile.evaluate('el=>el===window.originalTile')
        # Metadata change is not a changed URL. Keep the dialog/selection.
        data['applications'][0]['title']='Tarot Draw renamed'
        advance()
        expect(page.locator('#menu-title')).to_have_text('Tarot Draw renamed')
        expect(page.locator('#app-menu')).to_be_visible()
        page.locator('#menu-open').click()
        frame=page.frame_locator('iframe')
        frame.locator('#draft').fill('unsaved draft')
        page.locator('iframe').evaluate('el=>window.originalFrame=el')
        advance()
        assert page.locator('iframe').evaluate('el=>el===window.originalFrame')
        expect(frame.locator('#draft')).to_have_value('unsaved draft')
        # Removal must revoke new actions, without replacing the active page.
        data['applications'].pop(0);data['repositories'].pop(0)
        advance()
        expect(page.locator('#stage-browser,#stage-retry')).to_have_count(0)
        expect(page.locator('#home-handle')).to_be_visible()
        expect(frame.locator('#draft')).to_have_value('unsaved draft')
        go_home(page)
        expect(tile).to_have_count(0)
        expect(search).to_have_value('ＴＡＲＯＴ draw')
        expect(search).to_be_focused()
        expect(page.locator('#search-status')).to_contain_text('該当するアプリがありません')
        page.locator('#search-clear').click()
        expect(page.locator('#apps button:visible')).to_have_count(3)
        chord=page.locator('[data-alias=chord]')
        chord.click(button='right')
        data['applications'].pop(0);data['repositories'].pop(0)
        advance()
        expect(page.locator('#app-menu')).to_be_hidden()
        expect(chord).to_have_count(0)
        assert page.locator('iframe').count()==0
        # First expansion uses the latest snapshot, not a stale startup list.
        expect(page.locator('#repo-list a')).to_have_count(0)
        expect(page.locator('#repo-summary')).to_have_text('公開リポジトリ (2)')
        page.locator('#repo-summary').click()
        expect(page.locator('#repo-list a')).to_have_count(2)
        link=page.locator('[data-repo-id="'+data['repositories'][0]['id']+'"]')
        link.focus()
        link.evaluate('el=>window.originalRepoLink=el')
        advance()
        assert link.evaluate('el=>el===window.originalRepoLink&&document.activeElement===el')
        data['applications'].pop(0);data['repositories'].pop(0)
        advance()
        expect(page.locator('#repo-list a')).to_have_count(1)
        expect(page.locator('#repo-summary')).to_be_focused()
        page.locator('#repo-summary').click()
        data['applications'].clear();data['repositories'].clear()
        advance()
        expect(page.locator('#repo-list a')).to_have_count(0)
        page.locator('#repo-summary').click()
        expect(page.locator('#repo-summary')).to_have_text('公開リポジトリ (0)')
        ctx.close()
        print('PASS: deferred list uses latest snapshot, stable focus, confirmed removal and empty list')
        # Real generated artifact (not the fixture) must be admitted by the
        # actual launcher. Mock only off-origin images, never catalog.json.
        ctx=browser.new_context()
        page=ctx.new_page()
        page.route('https://**/*',lambda route:route.abort())
        real=json.loads((ROOT/'preview/catalog.json').read_text(encoding='utf-8'))
        page.goto(base)
        expect(page.locator('#catalog-status')).to_contain_text('更新 ')
        expect(page.locator('#apps button')).to_have_count(sum(a['kind']!='documentation' and a['id']!='repo:1495018740:main' for a in real['applications']))
        for item in real['applications']:
            if item['kind']!='documentation' and item['id']!='repo:1495018740:main':
                expect(page.locator('[data-app-id="'+item['id']+'"]')).to_have_count(1)
        expect(page.locator('#repo-summary')).to_have_text(f"公開リポジトリ ({len(real['repositories'])})")
        expect(page.locator('#repo-list a')).to_have_count(0)
        page.locator('#repo-summary').click()
        expect(page.locator('#repo-list a')).to_have_count(len(real['repositories']))
        page.locator('#repo-summary').click()
        print(f"PASS: deferred repository list, 0 -> {len(real['repositories'])} links on first open")
        # App names (including publication kind) must not be truncated by layout.
        for width in (320, 390, 430, 768):
            page.set_viewport_size({'width':width,'height':844})
            layout=page.evaluate("""() => ({
                clipped:[...document.querySelectorAll('.app-name')].filter(e=>e.scrollHeight>e.clientHeight+1 || e.scrollWidth>e.clientWidth+1).map(e=>e.textContent),
                overflow:document.documentElement.scrollWidth>innerWidth
            })""")
            assert not layout['clipped'] and not layout['overflow'], (width,layout)
        print('PASS: complete app names and no horizontal overflow at 320/390/430/768 px')
        # Client guards independently reject bad publication/visibility data.
        assert page.evaluate("""() => {
            const raw=JSON.parse(localStorage.getItem('kinotch-hub.catalog.v1'));
            const bad=structuredClone(raw);bad.repositories[0].visibility='private';
            try{CatalogRuntime.admit(bad);return false}catch{return true}
        }""")
        ctx.close()

        # Actual production-origin routing, served entirely by mock responses.
        # The existing localhost fixture must remain opaque.
        ctx=browser.new_context(service_workers='block',accept_downloads=True,geolocation={'latitude':0,'longitude':0})
        page=ctx.new_page()
        prod='https://kinoko34077.github.io/kinotch-hub/'
        data=catalog_fixture()
        now=data['generatedAt']
        data['repositories'].append(dict(id='99',fullName='kinoko34077/new-app',visibility='public',archived=False,observedAt=now))
        data['applications'].append(dict(id='repo:99:main',repositoryId='99',title='New app',kind='application',canonicalUrl='https://kinoko34077.github.io/new-app/%E9%9F%B3.html?mode=dark#settings',publication=dict(basis='github-pages',observedAt=now)))
        probe_html="""<!doctype html><button id="save">Save</button><button id="export">Export</button><output id="result"></output><script>
        document.querySelector('#save').onclick=()=>{
          const out={storage:false,parentAccess:false};
          try{localStorage.setItem('hub-r4-probe','value');out.storage=localStorage.getItem('hub-r4-probe')==='value'}catch{}
          try{out.parentAccess=parent!==self&&!!parent.document.body}catch{}
          document.querySelector('#result').textContent=JSON.stringify(out);
        };
        document.querySelector('#export').onclick=()=>{
          const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['r4-export'],{type:'text/plain'}));a.download='r4.txt';a.click();
        };
        </script>"""
        def prod_route(route):
            url=route.request.url
            if url==prod+'catalog.json':
                return route.fulfill(status=200,json=data)
            if url.startswith(prod):
                name=url[len(prod):].split('?')[0].split('#')[0] or 'index.html'
                if name in ('index.html','app.js','catalog-runtime.js','style.css','fixture.html','manifest.webmanifest','icon.svg','apple-touch-icon.png','icon-192.png','icon-512.png'):
                    return route.fulfill(path=str(ROOT/'preview'/name))
                return route.abort()
            if url in ('https://kinoko34077.github.io/new-app/%E9%9F%B3.html?mode=dark','https://standby-display.kinotch.workers.dev/'):
                return route.fulfill(status=200,body=probe_html,content_type='text/html')
            return route.abort()
        page.route('https://**/*',prod_route)
        page.goto(prod+'#fixture')
        expect(page.locator('#apps button')).to_have_count(6)
        vectors=json.loads((ROOT/'tests/public-url-cases.json').read_text())
        assert page.evaluate("""fixture=>{
          const raw=JSON.parse(localStorage.getItem('kinotch-hub.catalog.v1'));
          return fixture.cases.every(row=>{
            const copy=structuredClone(raw);
            copy.applications.find(a=>a.id==='repo:99:main').canonicalUrl=row.url;
            try{CatalogRuntime.admit(copy);return row.ok}catch{return !row.ok}
          });
        }""",vectors), 'shared public URL contract mismatch'
        title_vectors=json.loads((ROOT/'tests/catalog-title-cases.json').read_text(encoding='utf-8'))
        assert page.evaluate("""rows=>{
          const raw=JSON.parse(localStorage.getItem('kinotch-hub.catalog.v1'));
          return rows.every(row=>{
            const copy=structuredClone(raw);
            copy.applications.find(a=>a.id==='repo:99:main').title=row.unit.repeat(row.count);
            try{CatalogRuntime.admit(copy);return row.ok}catch{return !row.ok}
          });
        }""",title_vectors), 'shared catalog title length mismatch'
        policy=page.locator('meta[http-equiv="Content-Security-Policy"]').get_attribute('content')
        directives={part.strip().split()[0]:part.strip().split()[1:] for part in policy.split(';') if part.strip()}
        assert directives['frame-src']==["'self'",'https://kinoko34077.github.io','https://standby-display.kinotch.workers.dev','blob:']
        assert directives['script-src']==["'self'"] and directives['object-src']==["'none'"]
        assert page.evaluate("""() => {
          const raw=JSON.parse(localStorage.getItem('kinotch-hub.catalog.v1'));
          const items=CatalogRuntime.admit(raw).items;
          const app=items.find(a=>a.id==='repo:99:main');
          const external=items.find(a=>a.alias==='clock');
          return CatalogRuntime.launchAllow(external,location.origin)==='screen-wake-lock https://standby-display.kinotch.workers.dev; geolocation https://standby-display.kinotch.workers.dev'
            && CatalogRuntime.launchAllow({...external},location.origin)===''
            && CatalogRuntime.launchAllow(external,'https://other.example')===''
            && CatalogRuntime.launchAllow(app,location.origin)===''
            && CatalogRuntime.launchAllow(CatalogRuntime.fixture,location.origin)===''
            && CatalogRuntime.launchSandbox(external,location.origin)==='allow-scripts allow-same-origin'
            && CatalogRuntime.launchSandbox({...external},location.origin)==='allow-scripts'
            && CatalogRuntime.launchSandbox(external,'https://other.example')==='allow-scripts'
            && CatalogRuntime.launchSandbox(app,location.origin)==='allow-scripts allow-same-origin allow-downloads'
            && CatalogRuntime.launchSandbox({...app},location.origin)==='allow-scripts'
            && CatalogRuntime.launchSandbox(app,'https://other.example')==='allow-scripts'
            && CatalogRuntime.launchSandbox(CatalogRuntime.fixture,location.origin)==='allow-scripts';
        }""")
        page.locator('[data-app-id="repo:99:main"]').click()
        expect(page.locator('iframe')).to_have_attribute('src','https://kinoko34077.github.io/new-app/%E9%9F%B3.html?mode=dark#settings')
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts allow-same-origin allow-downloads')
        assert page.locator('iframe').get_attribute('allow') is None
        frame=page.frame_locator('iframe')
        frame.locator('#save').click()
        assert json.loads(frame.locator('#result').inner_text())=={'storage':True,'parentAccess':True}
        assert page.evaluate("localStorage.getItem('hub-r4-probe')")=='value'
        with page.expect_download() as event:
            frame.locator('#export').click()
        download=event.value
        assert pathlib.Path(download.path()).read_text()=='r4-export'
        download.delete()
        go_home(page)
        page.locator('[data-alias=clock]').click()
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts allow-same-origin')
        expect(page.locator('iframe')).to_have_attribute('allow','screen-wake-lock https://standby-display.kinotch.workers.dev; geolocation https://standby-display.kinotch.workers.dev')
        frame=page.frame_locator('iframe')
        frame.locator('#save').click()
        assert json.loads(frame.locator('#result').inner_text())=={'storage':True,'parentAccess':False}
        assert frame.locator('#result').evaluate("""() => {
          const p=document.permissionsPolicy||document.featurePolicy;
          return p.allowsFeature('screen-wake-lock')&&p.allowsFeature('geolocation')
            && !p.allowsFeature('camera')&&!p.allowsFeature('microphone')&&!p.allowsFeature('clipboard-read');
        }""")
        # Delegation is not a browser permission grant. Fresh context, synthetic
        # coordinates only, no grant_permissions and no outgoing location request.
        assert frame.locator('#result').evaluate("""async () => {
          const permission=await navigator.permissions.query({name:'geolocation'});
          return permission.state!=='granted';
        }""")
        assert frame.locator('#result').evaluate("""() => new Promise(resolve=>{
          const timer=setTimeout(()=>resolve(true),2500);
          navigator.geolocation.getCurrentPosition(()=>{clearTimeout(timer);resolve(false)},()=>{clearTimeout(timer);resolve(true)},{timeout:1500,maximumAge:0});
        })""")
        # Normal external origin must not grant downloads or parent DOM access.
        try:
            with page.expect_download(timeout=2000):
                frame.locator('#export').click(timeout=1000)
        except PlaywrightTimeoutError as exc:
            assert 'download' in str(exc), str(exc)
        else:
            raise AssertionError('external app unexpectedly downloaded a file')
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts allow-same-origin')
        go_home(page)
        page.locator('[data-app-id=probe]').click()
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts')
        go_home(page)
        # Simulate an old cached runtime API with the new app.js. No exception
        # or permission escalation while independently cached assets mix.
        runtime=(ROOT/'preview/catalog-runtime.js').read_text(encoding='utf-8')
        assert runtime.count('key,launchSandbox,launchAllow}')==1
        old_api=runtime.replace('key,launchSandbox,launchAllow}','key}')
        page.route(prod+'catalog-runtime.js',lambda route:route.fulfill(body=old_api,content_type='application/javascript'))
        page.reload()
        page.locator('[data-app-id="repo:99:main"]').click()
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts')
        expect(page.locator('#stage')).to_be_visible()
        assert page.locator('iframe').get_attribute('allow') is None
        go_home(page)
        # Mixed v10 runtime with sandbox selection but no allow delegation.
        v10_api=runtime.replace('key,launchSandbox,launchAllow}','key,launchSandbox}')
        page.unroute(prod+'catalog-runtime.js')
        page.route(prod+'catalog-runtime.js',lambda route:route.fulfill(body=v10_api,content_type='application/javascript'))
        page.reload()
        page.locator('[data-alias=clock]').click()
        expect(page.locator('iframe')).to_have_attribute('sandbox','allow-scripts allow-same-origin')
        assert page.locator('iframe').get_attribute('allow') is None
        go_home(page)
        ctx.close()
        verify_worker_upgrade(browser,'chromium')
        verify_tool_scope(browser,'chromium')
        verify_production_share(browser,'chromium')
        verify_theme_details(browser,'chromium')
        verify_wallpaper_menu_theme(browser,'chromium')
        verify_context_placement(browser,'chromium')
        verify_context_icon(browser,'chromium')
        verify_organization(browser,'chromium')
        verify_manual_order(browser,'chromium')
        verify_list_layout(browser,'chromium')
        verify_categories(browser,'chromium')
        verify_mobile_matrix(browser,'chromium')
        browser.close()
        browser=p.webkit.launch()
        verify_worker_upgrade(browser,'webkit')
        verify_tool_scope(browser,'webkit')
        verify_production_share(browser,'webkit')
        verify_theme_details(browser,'webkit')
        verify_wallpaper_menu_theme(browser,'webkit')
        verify_context_placement(browser,'webkit')
        verify_context_icon(browser,'webkit')
        verify_organization(browser,'webkit')
        verify_manual_order(browser,'webkit')
        verify_list_layout(browser,'webkit')
        verify_categories(browser,'webkit')
        verify_mobile_matrix(browser,'webkit')
        browser.close()
    print('PASS: icon grid, context menu, native share mock, clipboard fallback, manual copy, keyboard, touch long press/scroll/tap, 2 viewports, input, isolation, return, data-driven routing (mocked), stale links retained, edge home dock/swipe/reposition, public repository references, live refresh interaction continuity, manifest, offline shell')
finally:
    server.shutdown()
    server.server_close()
