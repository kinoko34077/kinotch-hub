"""Bounded synthetic WebKit download diagnosis, no real application data."""
import json
import pathlib
from playwright.sync_api import sync_playwright, TimeoutError

BASE = 'https://download-probe.test/'
PAYLOAD = 'R0 synthetic download only'
APP = """<!doctype html><button id="go">Export</button><output id="result"></output>
<script>
const p=new URLSearchParams(location.search);
const kind=p.get('kind'), attached=p.get('attached')==='1';
document.querySelector('#go').onclick=()=>{
  const a=document.createElement('a');
  const payload='R0 synthetic download only';
  const url=kind==='http'?'/attachment':URL.createObjectURL(new Blob([payload],{type:kind==='binary'?'application/octet-stream':'application/json'}));
  a.href=url;a.download='probe.txt';
  if(attached)document.body.append(a);
  document.querySelector('#result').textContent=JSON.stringify({clicked:true,attached:a.isConnected,activation:navigator.userActivation?.isActive??null});
  a.click();
  const revoke=Number(p.get('revoke')||'-1');
  if(kind!=='http'&&revoke>=0)setTimeout(()=>URL.revokeObjectURL(url),revoke);
};
</script>"""


def observe(browser, mode, kind, attached, policy=False, referrer=False, revoke=-1):
    ctx=browser.new_context(accept_downloads=True,service_workers='block')
    downloads=[]
    ctx.on('download',lambda d: downloads.append(d))
    try:
        query=f'?kind={kind}&attached={int(attached)}&revoke={revoke}'
        sandbox=' sandbox="allow-scripts allow-same-origin allow-downloads"' if mode=='sandbox' else ''
        csp = '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'; script-src \'self\'; style-src \'self\'; img-src \'self\' https://kinoko34077.github.io; frame-src \'self\' https://kinoko34077.github.io https://standby-display.kinotch.workers.dev; object-src \'none\'; base-uri \'none\'; form-action \'none\'">' if policy else ''
        ref = ' referrerpolicy="no-referrer"' if referrer else ''
        def route(r):
            from urllib.parse import urlsplit
            u=urlsplit(r.request.url)
            if u.netloc!='download-probe.test' or r.request.method!='GET':
                return r.abort()
            if u.path=='/app':
                return r.fulfill(status=200,content_type='text/html',body=APP)
            if u.path=='/hub':
                return r.fulfill(status=200,content_type='text/html',body=f'<!doctype html>{csp}<iframe{sandbox}{ref} src="/app{query}"></iframe>')
            if u.path=='/attachment':
                return r.fulfill(status=200,headers={'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="probe.txt"'},body=PAYLOAD)
            return r.abort()
        ctx.route('**/*',route)
        p=ctx.new_page()
        messages=[]
        p.on('console',lambda m: messages.append(m.text[:250]) if m.type in ('error','warning') else None)
        p.goto(BASE+('app'+query if mode=='direct' else 'hub'))
        target=p if mode=='direct' else p.frame_locator('iframe')
        d=None
        try:
            with ctx.expect_event('download',timeout=4000) as event:
                target.locator('#go').click(timeout=5000)
            d=event.value
        except TimeoutError:
            pass
        result={'mode':mode,'kind':kind,'attached':attached,'policy':policy,'referrer':referrer,'revokeMs':revoke,'download':False,'click':None,'console':messages[:8]}
        try: result['click']=json.loads(target.locator('#result').inner_text(timeout=1000))
        except Exception: pass
        if d:
            try:
                result['download']=pathlib.Path(d.path()).read_text()==PAYLOAD
            except Exception as exc:
                result['downloadError']=str(exc)[:300]
            finally:
                d.delete()
        result['contextEvents']=len(downloads)
        result['topUrl']=p.url
        return result
    finally:
        ctx.close()


def main():
    with sync_playwright() as p:
        browser=p.webkit.launch()
        try:
            rows=[observe(browser,m,k,a) for m in ('direct','frame','sandbox')
                  for k,a in (('json',False),('json',True),('binary',True),('http',True))]
            # Change each policy variable independently, plus the real combination.
            rows += [observe(browser,'sandbox','json',False,p,r,t) for p,r,t in ((True,False,-1),(False,True,-1),(False,False,1000),(True,True,1000))]
            print('R0_DOWNLOAD_DIAG '+json.dumps({'browser':browser.version,'rows':rows}))
            # All cases must execute; the diagnostic intentionally records
            # behavioral failures as observations, not compatibility acceptance.
            assert all(r['click'] and r['click']['clicked'] for r in rows), rows
            assert any(r['download'] for r in rows if r['mode']=='direct'), rows
        finally: browser.close()


if __name__=='__main__':
    main()
