"""Exercise the Hub launcher against real public apps, before or after publishing.

In candidate mode only the Hub's shell comes from a pinned checkout.
In live-shell mode actual public assets are compared byte-for-byte.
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
PUBLISHED_EXTERNAL = '--published-external' in sys.argv[3:]
assert not PUBLISHED_EXTERNAL or LIVE_SHELL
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
    expected = ('allow-scripts allow-same-origin allow-downloads' if origin(url)==PAGES else
                'allow-scripts allow-same-origin' if PUBLISHED_EXTERNAL else 'allow-scripts')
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


def observe_standby(browser, app, mode):
    # Three independent disposable profiles; no accounts, permissions or
    # application response overrides. Candidate flags are test-only.
    ctx=disposable(browser)
    try:
        page=ctx.new_page()
        messages=[]
        page.on('console',lambda m: messages.append(m.text[:500]) if m.type=='error' else None)
        page.on('pageerror',lambda e: messages.append(str(e)[:500]))
        if mode=='direct':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
            target=page
        else:
            target=enter_candidate(page,app)
            if mode=='normal-origin-control':
                # Only the exact catalog-confirmed external application.
                assert app['canonicalUrl']=='https://standby-display.kinotch.workers.dev/'
                page.evaluate("""url => {
                  const old=document.querySelector('#surface iframe');
                  const frame=document.createElement('iframe');
                  frame.title=old.title;frame.referrerPolicy=old.referrerPolicy;
                  frame.setAttribute('sandbox','allow-scripts allow-same-origin');
                  frame.src=url;old.replaceWith(frame);
                }""",app['canonicalUrl'])
                handle=page.locator('#surface iframe').element_handle()
                target=handle.content_frame()
                assert target is not None
                target.wait_for_url(lambda u: origin(u)==origin(app['canonicalUrl']),wait_until='domcontentloaded',timeout=20000)
        # Wait for actual boot completion or legacy fallback, not iframe load.
        # The application's own fallback deadline is 15 seconds.
        try:
            target.locator('html[data-clock-mode="modern"]').wait_for(state='attached',timeout=18000)
        except Exception:
            pass
        state=target.evaluate("""() => {
          const out={mode:document.documentElement.dataset.clockMode||null,
                     origin:self.origin,path:location.pathname,
                     moduleParsed:window.StandbyBoot?.moduleParsed??null,
                     parentAccess:false,storageError:null};
          try{out.parentAccess=parent!==self&&!!parent.document.body}catch{}
          try{localStorage.getItem('r0-readonly')}catch(e){out.storageError=e.name}
          return out;
        }""")
        state['legacy']=state['path'].startswith('/legacy/')
        state['topUrl']=page.url
        state['errors']=messages[:12]
        if mode!='direct':
            assert page.url==HUB
            assert not state['parentAccess']
        return state
    finally:
        ctx.close()


def standby_settings(browser, app):
    # UI-only writes to a disposable profile; no real account/data, no permission grants.
    ctx=disposable(browser)
    try:
        def open_settings(target):
            target.locator('html[data-clock-mode="modern"]').wait_for(state='attached',timeout=18000)
            target.locator('#hour').click(timeout=5000)
            target.locator('#settings-open').click(timeout=5000)
            expect(target.locator('#settings-overlay')).to_be_visible()
            target.locator('#settings-category-clock').click()
            return read(target)

        def read(target):
            return {k:target.locator('#setting-clock-'+k).is_checked()
                    for k in ('seconds','fast-blink')}

        def toggle(target, key):
            before=read(target)[key]
            target.locator('label.control-row:has(#setting-clock-'+key+')').click()
            assert read(target)[key] != before
            assert '自動保存に失敗' not in target.locator('#settings-status').inner_text()
            return read(target)

        def normal_frame(hub):
            old=enter_candidate(hub,app)
            if PUBLISHED_EXTERNAL:
                return old
            assert app['canonicalUrl']=='https://standby-display.kinotch.workers.dev/'
            hub.evaluate("""url => {
              const old=document.querySelector('#surface iframe');
              const frame=document.createElement('iframe');
              frame.title=old.title;frame.referrerPolicy=old.referrerPolicy;
              frame.setAttribute('sandbox','allow-scripts allow-same-origin');
              frame.src=url;old.replaceWith(frame);
            }""",app['canonicalUrl'])
            frame=hub.locator('#surface iframe').element_handle().content_frame()
            assert frame is not None
            frame.wait_for_url(lambda u: origin(u)==origin(app['canonicalUrl']),
                               wait_until='domcontentloaded',timeout=20000)
            return frame

        direct=ctx.new_page()
        direct.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
        initial=open_settings(direct)
        direct_saved=toggle(direct,'seconds')
        direct.close()
        direct=ctx.new_page()
        direct.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
        direct_reopen=open_settings(direct)
        assert direct_reopen==direct_saved, (direct_reopen,direct_saved)
        direct.close()
        hub=ctx.new_page()
        frame=normal_frame(hub)
        hub_before=open_settings(frame)
        hub_saved=toggle(frame,'fast-blink')
        frame=normal_frame(hub)
        hub_reopen=open_settings(frame)
        assert hub_reopen==hub_saved, (hub_reopen,hub_saved)
        boundary=frame.evaluate("""() => {
          let parentAccess=false;
          try{parentAccess=!!parent.document.body}catch{}
          return {origin:self.origin,parentAccess}
        }""")
        assert boundary=={'origin':origin(app['canonicalUrl']),'parentAccess':False}, boundary
        hub.close()
        direct=ctx.new_page()
        direct.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
        direct_after=open_settings(direct)
        return {'initial':initial,'directSaved':direct_saved,'directReopen':direct_reopen,
                'hubBefore':hub_before,'hubSaved':hub_saved,'hubReopen':hub_reopen,
                'directAfter':direct_after,'boundary':boundary,
                'directToEmbeddedShared':hub_before==direct_saved,
                'embeddedToDirectShared':direct_after==hub_saved}
    finally:
        ctx.close()


def standby_capabilities(browser, app, mode, engine):
    # All geolocation comes from a synthetic coordinate in a disposable CI
    # browser. No real position, no user profile, no API network transmission.
    from urllib.parse import parse_qs
    ctx=disposable(browser)
    app_origin=origin(app['canonicalUrl'])
    api_origin='https://api.kinotch.workers.dev'
    assert app_origin=='https://standby-display.kinotch.workers.dev'
    requests=[]
    errors=[]
    try:
        ctx.set_geolocation({'latitude':0,'longitude':0,'accuracy':100})
        granted=mode not in ('candidate-denied','published-wake')
        if granted and engine!='chromium':
            ctx.grant_permissions(['geolocation'],origin=app_origin)
        def route_request(route):
            u=urlsplit(route.request.url)
            if route.request.method not in ('GET','HEAD','OPTIONS'):
                return route.abort()
            if origin(route.request.url)==api_origin:
                paths={'/v1/time':{'serverTime':1700000000000},
                       '/v1/calendar/rokuyo':[{'rokuyo':'先勝'}],
                       '/v1/weather':{'weather':'Clear','temp':17},
                       '/v1/astronomy/moon':{'result':[{'age':14.5}]}}
                if u.path not in paths:
                    return route.abort()
                if u.path in ('/v1/weather','/v1/astronomy/moon'):
                    q=parse_qs(u.query)
                    # Never transmit coordinates or log non-synthetic values.
                    try:
                        synthetic=float(q['lat'][0])==0 and float(q['lon'][0])==0
                    except (KeyError,ValueError,IndexError):
                        synthetic=False
                    requests.append({'path':u.path,'synthetic':synthetic})
                    if not synthetic:
                        return route.abort()
                return route.fulfill(status=200,json=paths[u.path],
                    headers={'Access-Control-Allow-Origin':'*'})
            if origin(route.request.url) in (PAGES,app_origin):
                return route.continue_()
            return route.abort()
        ctx.route('**/*',route_request)
        page=ctx.new_page()
        if engine=='chromium' and mode!='published-wake':
            # CDP permission settings are scoped to this disposable context
            # and the exact embedding/embedded pair. grantPermissions would
            # deny unrelated permissions and miss the cross-origin pair.
            session=ctx.new_cdp_session(page)
            info=session.send('Target.getTargetInfo')['targetInfo']
            assert info.get('browserContextId'), 'test context ID missing'
            outer=app_origin if mode=='direct-granted' else PAGES
            for feature,setting in [('geolocation','granted' if granted else 'denied'),('screen-wake-lock','granted')]:
                session.send('Browser.setPermission',{'permission':{'name':feature},'setting':setting,
                    'origin':outer,'embeddedOrigin':app_origin,'browserContextId':info['browserContextId']})
            session.detach()
        page.on('console',lambda m: errors.append(m.text[:240])
                if m.type in ('error','warning') and
                any(k in m.text.lower() for k in ('wake lock','wake-lock','geolocation','location lookup','permission policy','permissions policy')) else None)
        if mode=='direct-granted':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
            target=page
        else:
            target=enter_candidate(page,app)
            if mode=='published-wake':
                expect(page.locator('#surface iframe')).to_have_attribute('allow','screen-wake-lock '+app_origin)
            if mode.startswith('candidate-'):
                # Test-only delegation; sandbox and source remain unchanged.
                page.evaluate("""url => {
                  const old=document.querySelector('#surface iframe');
                  const frame=document.createElement('iframe');
                  frame.title=old.title;frame.referrerPolicy=old.referrerPolicy;
                  frame.setAttribute('sandbox',old.getAttribute('sandbox'));
                  frame.setAttribute('allow','geolocation '+new URL(url).origin+'; screen-wake-lock '+new URL(url).origin);
                  frame.src=url;old.replaceWith(frame);
                }""",app['canonicalUrl'])
                target=page.locator('#surface iframe').element_handle().content_frame()
                assert target is not None
                target.wait_for_url(lambda u: origin(u)==app_origin,wait_until='domcontentloaded',timeout=20000)
        target.locator('html[data-clock-mode="modern"]').wait_for(state='attached',timeout=18000)
        # Browser policy status is only diagnostic; actual application status is decisive.
        policy=target.evaluate("""() => {
          const p=document.permissionsPolicy||document.featurePolicy;
          const known=p&&p.features?p.features():null;
          const state=k=>p&&(!known||known.includes(k))?p.allowsFeature(k):null;
          return {geolocation:state('geolocation'),wakeLock:state('screen-wake-lock'),
                  wakeLockApi:!!navigator.wakeLock,visibility:document.visibilityState};
        }""")
        try:
            target.locator('#location-status:is([data-status="active"],[data-status="error"])').wait_for(state='attached',timeout=14000)
        except Exception:
            pass
        try:
            target.locator('#wake-lock-status:is([data-status="active"],[data-status="error"],[data-status="unsupported"])').wait_for(state='attached',timeout=5000)
        except Exception:
            pass
        location=target.locator('#location-status').get_attribute('data-status')
        wake=target.locator('#wake-lock-status').get_attribute('data-status')
        if location=='active':
            expect(target.locator('#weather')).to_have_text('☀17℃',timeout=12000)
            expect(target.locator('#moon-phase')).to_have_text('🌕',timeout=12000)
        observed={'locationStatus':location,'wakeStatus':wake,'policy':policy,
                  'weather':target.locator('#weather').inner_text(),
                  'moon':target.locator('#moon-phase').inner_text(),
                  'mockRequests':requests,'errors':errors[:8]}
        if mode!='direct-granted':
            assert page.url==HUB
            assert target.evaluate('()=>{try{return !!parent.document.body}catch{return false}}') is False
        assert all(r['synthetic'] for r in requests), 'unexpected non-synthetic coordinate'
        if mode in ('candidate-denied','published-wake'):
            assert location!='active' and not requests, observed
        if mode=='published-wake':
            if policy['wakeLock'] is not None:
                assert policy['wakeLock'] is True and policy['geolocation'] is False, observed
            if not page.locator('#back').is_visible():
                page.locator('#home-handle').click()
            page.locator('#back').click()
            expect(page.locator('#surface iframe')).to_have_count(0)
            assert target.is_detached()
            observed['frameDestroyedOnHome']=True
        return observed
    finally:
        ctx.close()


def observe(browser, engine):
    assert LIVE_SHELL and PUBLISHED_EXTERNAL
    assets=public_asset_readback(browser)
    generated, apps=app_candidates(browser)
    results={}
    for mode in ('published-wake',):
        try:
            results[mode]=standby_capabilities(browser,apps['standby'],mode,engine)
        except Exception as exc:
            results[mode]={'status':'UNVERIFIED','reason':str(exc)[:500]}
    print('R4_STANDBY_CAPABILITIES '+json.dumps({
        'engine':engine,'browser':browser.version,'catalogGeneratedAt':generated,
        'publishedAssets':assets,'serviceWorkers':'blocked','syntheticLocation':True,'permissionOverride':False,'frameOverride':False,
        'apiResponses':'mocked, no outgoing API transmission','results':results},ensure_ascii=False))
    if any(x.get('status')=='UNVERIFIED' for x in results.values()):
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
