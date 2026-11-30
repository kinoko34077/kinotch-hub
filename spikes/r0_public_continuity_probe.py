"""R0 public URL observation, disposable Chromium or WebKit context only.

No accounts or user data. No production writes. Non-read HTTP methods and
service workers are blocked for this storage-only observation.
The candidate sandbox is applied only in the test browser's DOM.
"""
import json
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from r0_frame_probe import STATE_PROBE, privacy_preserving_chromium

HUB = 'https://kinoko34077.github.io/kinotch-hub/'
PAGES = 'https://kinoko34077.github.io'
STANDBY = 'https://standby-display.kinotch.workers.dev/'


def origin(url):
    u = urlsplit(url)
    return f'{u.scheme}://{u.netloc}'


def disposable(browser):
    context = browser.new_context(viewport={'width':390,'height':844},
                                  service_workers='block',accept_downloads=True)
    context.route('**/*', lambda route: route.continue_()
                  if route.request.method in ('GET','HEAD','OPTIONS')
                  else route.abort())
    return context


def app_candidates(browser):
    context = disposable(browser)
    try:
        resp = context.request.get(HUB+'catalog.json', timeout=20000)
        assert resp.ok and resp.url == HUB+'catalog.json', resp.status
        data = resp.json()
        repos = {r['id']:r for r in data['repositories']
                 if r['visibility']=='public'}
        found = {}
        for app in data['applications']:
            repo = repos.get(app['repositoryId'])
            if not repo or app['kind']=='documentation':
                continue
            url = app['canonicalUrl']
            root = PAGES+'/'+repo['fullName'].split('/')[1]+'/'
            if (repo['fullName'].startswith('kinoko34077/') and
                url.startswith(root) and origin(url)==PAGES):
                if app['id']=='repo:1408820750:main':
                    found['tarot']=app
                elif repo['fullName'].lower()=='kinoko34077/gesture-ime':
                    found['gesture']=app
            elif url==STANDBY:
                found['standby']=app
        return data['generatedAt'], found
    finally:
        context.close()


def snapshot(target, value=None):
    return target.evaluate(STATE_PROBE, {'value':value})


def vals(state):
    return tuple(state[k].get('value') for k in ('local','idb'))


def enter(page, app, sandbox='allow-scripts allow-same-origin allow-downloads'):
    url = app['canonicalUrl']
    page.goto(HUB,wait_until='domcontentloaded',timeout=20000)
    assert page.url==HUB, page.url
    tile = page.locator('button[data-app-id="'+app['id']+'"]')
    tile.wait_for(state='visible',timeout=15000)
    tile.click(timeout=10000)
    old=page.locator('#surface iframe')
    old.wait_for(state='attached',timeout=10000)
    assert old.get_attribute('sandbox')=='allow-scripts'
    assert old.get_attribute('src')==url
    if sandbox is None:
        assert origin(url)==PAGES and app['canonicalUrl']==PAGES+'/gesture-ime/'
    page.evaluate("""sandbox => {
      const old=document.querySelector('#surface iframe');
      const f=document.createElement('iframe');
      f.title=old.title;
      if(sandbox!==null) f.setAttribute('sandbox',sandbox);
      f.referrerPolicy=old.referrerPolicy;
      f.src=old.src;
      old.replaceWith(f);
    }""", sandbox)
    handle=page.locator('#surface iframe').element_handle(timeout=10000)
    frame=handle.content_frame()
    assert frame is not None
    frame.wait_for_url(lambda u: origin(u)==origin(url),
                       wait_until='domcontentloaded',timeout=20000)
    assert origin(frame.url)==origin(url), frame.url
    assert page.url==HUB
    return frame


def probe(browser, label, app, engine='chromium'):
    context=disposable(browser)
    try:
        page=context.new_page()
        page.set_default_timeout(12000)
        url=app['canonicalUrl']
        page.goto(url,wait_until='domcontentloaded',timeout=20000)
        assert origin(page.url)==origin(url), page.url
        seed=snapshot(page,'direct')
        assert vals(seed)==('direct','direct'), seed
        seed_url = page.url
        page.close()
        # Do not navigate away from an application while its startup fallback
        # can still schedule a competing top-level navigation (Standby).
        # Keep the browser context, but use a distinct Hub tab.
        hub = context.new_page()
        hub.set_default_timeout(12000)
        frame=enter(hub,app)
        before=snapshot(frame)
        frame_url = frame.url
        written=snapshot(frame,'embedded')
        frame=enter(hub,app)
        reopened=snapshot(frame)
        reopened_url=frame.url
        hub.close()
        page=context.new_page()
        page.goto(url,wait_until='domcontentloaded',timeout=20000)
        after=snapshot(page)
        after_url=page.url
        same=origin(url)==PAGES
        passed=(
            vals(before)==(('direct','direct') if same else (None,None))
            and vals(written)==('embedded','embedded')
            and vals(reopened)==('embedded','embedded')
            and vals(after)==(('embedded','embedded') if same else ('direct','direct'))
            and before['parentAccess']==same
        )
        storage_usable = vals(written)==('embedded','embedded')
        embedded_persistent = vals(reopened)==('embedded','embedded')
        direct_to_embedded = {k:before[k].get('value')=='direct' for k in ('local','idb')}
        embedded_to_direct = {k:after[k].get('value')=='embedded' for k in ('local','idb')}
        return {'app':label,'url':url,
                'status':('PASS' if passed else 'FAIL') if engine=='chromium' else 'OBSERVED',
                'matchesChromiumHypothesis':passed,
                'storageUsable':storage_usable,'embeddedPersistent':embedded_persistent,
                'directToEmbedded':direct_to_embedded,'embeddedToDirect':embedded_to_direct,
                'observedUrls':{'directSeed':seed_url,'embedded':frame_url,
                                'embeddedReopened':reopened_url,'directAfter':after_url},
                'seed':seed,'before':before,'written':written,
                'reopened':reopened,'after':after}
    finally:
        context.close()



def gesture_operation(browser, app, context_factory=disposable, enter_app=enter, diagnostic=True, context_events=False):
    """Exercise the app's actual validated Profile and actual file export.

    All edits are synthetic and stored only in the disposable browser.
    No app internals or direct storage API are used for this acceptance check.
    """
    context = context_factory(browser)
    result = {'app':'gesture','status':'UNVERIFIED','steps':{}}
    steps = result['steps']
    direct_name = 'R0 direct acceptance'
    embedded_name = 'R0 embedded acceptance'

    def ready(target):
        expect(target.locator('#rust-status')).to_have_text('Rust稼働中',timeout=20000)
        target.locator('#mode-edit').click(timeout=10000)
        expect(target.locator('#profile-title')).to_be_enabled(timeout=10000)

    def rename_save(target, name):
        target.locator('#profile-title').fill(name)
        target.locator('#rename-profile').click()
        expect(target.locator('#profile-name')).to_contain_text(name)
        target.locator('#save-local').click()
        expect(target.locator('#save-info')).to_contain_text('ブラウザに保存済',timeout=10000)

    def contains_value(value, name):
        if isinstance(value,dict):
            return any(contains_value(v,name) for v in value.values())
        if isinstance(value,list):
            return any(contains_value(v,name) for v in value)
        return isinstance(value,str) and value==name


    def download_check(page, target, name):
        try:
            waiter = page.context.expect_event('download',timeout=10000) if context_events else page.expect_download(timeout=10000)
            with waiter as event:
                target.locator('#export-profile').click()
            download=event.value
            try:
                with open(download.path(),encoding='utf-8') as stream:
                    data=json.load(stream)
                assert contains_value(data,name), 'export missing edited profile name'
                return {'status':'PASS','url':page.url,'eventScope':'context' if context_events else 'page'}
            finally:
                download.delete()
        except Exception as exc:
            return {'status':'UNVERIFIED','reason':type(exc).__name__+': '+str(exc)[:350],
                    'topUrl':page.url,'targetUrl':target.url}

    try:
        direct = context.new_page()
        direct.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
        ready(direct)
        rename_save(direct,direct_name)
        steps['directSave']=True
        direct_export=download_check(direct,direct,direct_name)
        result['directExportControl']=direct_export
        direct.close()

        hub=context.new_page()
        frame=enter_app(hub,app)
        ready(frame)
        expect(frame.locator('#profile-title')).to_have_value(direct_name)
        steps['directToEmbeddedAppRestore']=True
        rename_save(frame,embedded_name)
        steps['embeddedSave']=True
        embedded_export=download_check(hub,frame,embedded_name)
        result['candidateExport']=embedded_export
        steps['embeddedJsonExport']=embedded_export['status']=='PASS'

        frame=enter_app(hub,app)
        ready(frame)
        expect(frame.locator('#profile-title')).to_have_value(embedded_name)
        steps['embeddedAppRestore']=True
        hub.close()
        direct=context.new_page()
        direct.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=20000)
        ready(direct)
        expect(direct.locator('#profile-title')).to_have_value(embedded_name)
        steps['embeddedToDirectAppRestore']=True
        result['status']='PASS' if all(steps.values()) else 'FAIL'
        if diagnostic and not steps['embeddedJsonExport']:
            direct.close()
            # Diagnostic only: an owned same-origin app without sandbox in a
            # disposable browser. Never a production policy or deployment.
            hub=context.new_page()
            frame=enter(hub,app,sandbox=None)
            ready(frame)
            expect(frame.locator('#profile-title')).to_have_value(embedded_name)
            result['unsandboxedSameOriginControl']=download_check(hub,frame,embedded_name)
    except AssertionError as exc:
        result['status']='FAIL'
        result['reason']=str(exc)[:500]
    except Exception as exc:
        result['reason']=type(exc).__name__+': '+str(exc)[:500]
    finally:
        context.close()
    return result



def observe(browser, engine):
    generated, apps = app_candidates(browser)
    reports = []
    for label in ('tarot','gesture','standby'):
        if label not in apps:
            reports.append({'app':label,'status':'UNVERIFIED','reason':'catalog candidate absent'})
            continue
        try:
            reports.append(probe(browser,label,apps[label],engine))
        except Exception as exc:
            reports.append({'app':label,'status':'UNVERIFIED',
                            'reason':type(exc).__name__+': '+str(exc)[:350]})
    print('R0_PUBLIC_CONTINUITY '+json.dumps(
        {'catalogGeneratedAt':generated,'browser':browser.version,'engine':engine,
         'serviceWorkers':'blocked','reports':reports},ensure_ascii=False))
    operation=gesture_operation(browser,apps['gesture']) if 'gesture' in apps else {'app':'gesture','status':'UNVERIFIED','reason':'catalog candidate absent'}
    print('R0_APP_OPERATION '+json.dumps({'engine':engine,'browser':browser.version,'report':operation},ensure_ascii=False))
    # A WebKit observation is not a Chromium acceptance assertion.
    # Do not turn storage denial or partition differences into an execution failure.
    expected = 'PASS' if engine=='chromium' else 'OBSERVED'
    if any(r['status']!=expected for r in reports) or operation['status']!='PASS':
        raise SystemExit(2)


def main():
    engine = sys.argv[1] if len(sys.argv)>1 else 'chromium'
    assert engine in ('chromium','webkit'), engine
    with sync_playwright() as p:
        if engine == 'webkit':
            browser = p.webkit.launch()
            try:
                observe(browser,engine)
            finally:
                browser.close()
            return
        harness=p.chromium.launch(args=['--enable-automation'])
        try:
            browser=privacy_preserving_chromium(p,harness,None)
            try:
                observe(browser,engine)
            finally:
                browser.close()
        finally:
            harness.close()


if __name__=='__main__':
    main()
