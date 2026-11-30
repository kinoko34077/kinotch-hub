"""Exercise PR #25's exact launcher against real public apps before publishing.

Only the Hub's static shell is served from a pinned, local checkout.
The real public catalog and real application responses remain unchanged.
No authenticated browser, user data, production mutation or iframe rewriting.
"""
import json
import hashlib
import pathlib
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from r0_public_continuity_probe import (
    HUB, PAGES, disposable, app_candidates, gesture_operation, origin
)
from r0_frame_probe import privacy_preserving_chromium

CANDIDATE = pathlib.Path(sys.argv[2]).resolve()
BLOB_FRAME_CONTROL = '--blob-frame-control' in sys.argv[3:]
LIVE_SHELL = '--live-shell' in sys.argv[3:]
assert not (LIVE_SHELL and BLOB_FRAME_CONTROL)
FRAME_POLICY = "frame-src 'self' https://kinoko34077.github.io https://standby-display.kinotch.workers.dev;"
FILES = {
    '': 'index.html', 'index.html': 'index.html', 'app.js': 'app.js',
    'catalog-runtime.js': 'catalog-runtime.js', 'style.css': 'style.css',
    'manifest.webmanifest': 'manifest.webmanifest', 'icon.svg': 'icon.svg',
    'fixture.html': 'fixture.html',
}


def candidate_context(browser):
    context = disposable(browser)
    if LIVE_SHELL:
        return context

    def shell(route):
        url = route.request.url
        if route.request.method not in ('GET','HEAD'):
            return route.abort()
        suffix = urlsplit(url).path[len(urlsplit(HUB).path):]
        if suffix in FILES:
            path = CANDIDATE / FILES[suffix]
            if BLOB_FRAME_CONTROL and FILES[suffix] == 'index.html':
                html = path.read_text(encoding='utf-8')
                assert html.count(FRAME_POLICY) == 1
                html = html.replace(FRAME_POLICY, FRAME_POLICY[:-1] + ' blob:;')
                return route.fulfill(body=html, content_type='text/html; charset=utf-8')
            return route.fulfill(path=str(path))
        # Catalog must be the live public response, not a test fixture.
        if suffix == 'catalog.json':
            return route.continue_()
        return route.abort()

    context.route(HUB+'**', shell)
    return context


def enter_candidate(page, app):
    url = app['canonicalUrl']
    if page.url != HUB:
        page.goto(HUB, wait_until='domcontentloaded', timeout=20000)
    else:
        # Use the existing home dock instead of navigating away from the shell.
        if page.locator('#stage').is_visible():
            if not page.locator('#back').is_visible():
                page.locator('#home-handle').click()
            page.locator('#back').click()
            expect(page.locator('#surface iframe')).to_have_count(0)
    expect(page.locator('#catalog-status')).to_contain_text('更新 ')
    tile = page.locator('button[data-app-id="'+app['id']+'"]')
    tile.click(timeout=15000)
    element = page.locator('#surface iframe')
    expect(element).to_have_attribute('src',url)
    expected = 'allow-scripts allow-same-origin allow-downloads' if origin(url)==PAGES else 'allow-scripts'
    expect(element).to_have_attribute('sandbox',expected)
    handle = element.element_handle()
    frame = handle.content_frame()
    assert frame is not None
    frame.wait_for_url(lambda u: origin(u)==origin(url),
                       wait_until='domcontentloaded',timeout=20000)
    assert page.url==HUB
    return frame


def external_control(browser, app):
    ctx=candidate_context(browser)
    try:
        page=ctx.new_page()
        frame=enter_candidate(page,app)
        observed=frame.evaluate("""() => {
          const result={origin:self.origin,parentAccess:false,storageError:null};
          try{result.parentAccess=!!parent.document.body}catch{}
          try{localStorage.getItem('r0-readonly')}catch(e){result.storageError=e.name}
          return result;
        }""")
        assert observed=={'origin':'null','parentAccess':False,'storageError':'SecurityError'}, observed
        return {'status':'PASS','observed':observed,'url':frame.url}
    finally:
        ctx.close()


def public_asset_readback(browser):
    context=disposable(browser)
    try:
        digests={}
        for name in ('index.html','app.js','catalog-runtime.js','sw.js'):
            url=HUB+name
            response=context.request.get(url,headers={'Cache-Control':'no-cache'},timeout=20000)
            assert response.ok and response.url==url, (name,response.status,response.url)
            actual=response.body()
            expected=(CANDIDATE/name).read_bytes()
            assert actual==expected, ('published asset mismatch',name,hashlib.sha256(actual).hexdigest(),hashlib.sha256(expected).hexdigest())
            digests[name]=hashlib.sha256(actual).hexdigest()
        return digests
    finally:
        context.close()


def observe(browser, engine):
    assets=public_asset_readback(browser) if LIVE_SHELL else None
    generated, apps=app_candidates(browser)
    results={}
    if 'gesture' in apps:
        results['gesture']=gesture_operation(browser,apps['gesture'],
                    context_factory=candidate_context,enter_app=enter_candidate,diagnostic=False,context_events=True)
    else:
        results['gesture']={'status':'UNVERIFIED','reason':'catalog entry absent'}
    try:
        results['external']=external_control(browser,apps['standby'])
    except Exception as exc:
        results['external']={'status':'UNVERIFIED','reason':str(exc)[:500]}
    print('R4_CANDIDATE_INTEGRATION '+json.dumps({
        'engine':engine,'browser':browser.version,'candidateHead':'1b694c7ca00c927fd94ad43d1b3cf7fbeb55764f',
        'catalogGeneratedAt':generated,'shell':'live public response' if LIVE_SHELL else 'exact-head static response override','publishedAssets':assets,
        'serviceWorkers':'blocked','frameSrcBlobControl':BLOB_FRAME_CONTROL,'results':results},ensure_ascii=False))
    if any(r['status']!='PASS' for r in results.values()):
        raise SystemExit(2)


def main():
    engine=sys.argv[1]
    assert engine in ('webkit','chromium')
    with sync_playwright() as p:
        if engine=='webkit':
            browser=p.webkit.launch()
            try: observe(browser,engine)
            finally: browser.close()
        else:
            harness=p.chromium.launch(args=['--enable-automation'])
            try:
                browser=privacy_preserving_chromium(p,harness,None)
                try: observe(browser,engine)
                finally: browser.close()
            finally: harness.close()


if __name__=='__main__':
    main()
