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


def audio_apps(browser):
    ctx=disposable(browser)
    try:
        response=ctx.request.get(HUB+'catalog.json',timeout=20000)
        assert response.ok
        data=response.json()
        repos={r['id']:r for r in data['repositories'] if r['visibility']=='public'}
        result={}
        for app in data['applications']:
            repo=repos.get(app['repositoryId'])
            if not repo or app['kind']=='documentation': continue
            name=repo['fullName'].lower()
            for key in ('frequency-warp-vst','audio-time-frequency-lab'):
                if name=='kinoko34077/'+key:
                    url=app['canonicalUrl']
                    assert origin(url)==PAGES and url.startswith(PAGES+'/'+key+'/')
                    if key in result: raise AssertionError('ambiguous app catalog '+key)
                    result[key]=app
        assert len(result)==2,result.keys()
        return data['generatedAt'],result
    finally:
        ctx.close()


def wav_input():
    import io,math,struct,wave
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(44100)
        w.writeframes(b''.join(struct.pack('<h',round(5000*math.sin(2*math.pi*440*i/44100)))
                               for i in range(44100*6)))
    return {'name':'hub-synthetic-440.wav','mimeType':'audio/wav','buffer':out.getvalue()}


def wav_output(download):
    import array,math,wave
    try:
        path=download.path()
        with wave.open(str(path),'rb') as w:
            channels,width,rate,frames=w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes()
            data=w.readframes(frames)
        assert channels==1 and width==2 and rate>0 and frames>0 and len(data)==frames*channels*width
        pcm=array.array('h');pcm.frombytes(data)
        if sys.byteorder!='little': pcm.byteswap()
        rms=math.sqrt(sum(x*x for x in pcm)/len(pcm))
        assert math.isfinite(rms) and rms>0
        return {'filename':download.suggested_filename,'channels':channels,'sampleRate':rate,
                'frames':frames,'duration':frames/rate,'rmsPCM16':round(rms,3)}
    finally:
        download.delete()


def audio_operation(browser, app, key, mode):
    ctx=disposable(browser)
    result={'status':'UNVERIFIED'}
    page=ctx.new_page()
    target=None
    try:
        if mode=='direct':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=30000)
            target=page
        else:
            target=enter_candidate(page,app)
        result['url']=target.url
        target.locator('#audio-file').set_input_files(wav_input(),timeout=30000)
        play=target.locator('#play-wet' if key=='frequency-warp-vst' else '#play-main')
        expect(play).to_be_enabled(timeout=35000)
        result['loaded']=True
        play.click(timeout=12000)
        # Observe actual advancing transport, not just the play button.
        elapsed=target.locator('#elapsed')
        initial=elapsed.inner_text()
        expect(elapsed).not_to_have_text(initial,timeout=25000)
        result['playback']={'initial':initial,'advanced':elapsed.inner_text(),
                            'indicator':target.locator('#rt-indicator').inner_text()}
        if key=='frequency-warp-vst':
            target.locator('#stop').click(timeout=8000)
        else:
            play.click(timeout=8000)
        summary=target.locator('details.offline-tool > summary')
        if not summary.is_visible():
            assert key=='audio-time-frequency-lab', 'expected export UI missing'
            assert target.locator('body').get_attribute('data-legacy-tools')!='1'
            result['exportStatus']='NOT_EXPOSED_IN_NORMAL_UI'
            result['renderEnabled']=target.locator('#render').is_enabled()
            result['status']='OBSERVED'
            return result
        if not target.locator('#render').is_visible():
            summary.click(timeout=8000)
        render=target.locator('#render')
        result['renderEnabled']=render.is_enabled()
        if result['renderEnabled']:
            render.click(timeout=10000)
            export=target.locator('#download')
            expect(export).to_be_enabled(timeout=90000)
            with ctx.expect_event('download',timeout=30000) as event:
                export.click(timeout=15000)
            result['wav']=wav_output(event.value)
            result['exportStatus']='PASS'
        else:
            result['exportStatus']='DISABLED_BY_APP'
        result['status']='OBSERVED'
    except Exception as exc:
        result['reason']=str(exc)[:900]
        if target is not None:
            try: result['appStatus']=target.locator('#status').inner_text(timeout=1000)
            except Exception: pass
    finally:
        ctx.close()
    return result


def remaining_apps(browser):
    generated, apps=app_candidates(browser)
    ctx=disposable(browser)
    try:
        response=ctx.request.get(HUB+'catalog.json',timeout=20000)
        assert response.ok
        data=response.json()
        repos={r['id']:r for r in data['repositories'] if r['visibility']=='public'}
        games=[a for a in data['applications'] if a['kind']!='documentation'
               and repos.get(a['repositoryId'],{}).get('fullName','').lower()=='kinoko34077/gabor-pattern-puzzle']
        assert len(games)==1, 'ambiguous/missing puzzle'
        assert games[0]['canonicalUrl'].startswith(PAGES+'/gabor-pattern-puzzle/')
        assert generated==data['generatedAt'], 'catalog changed during lookup'
        return generated, {'gesture':apps['gesture'],'gabor':games[0],'standby':apps['standby']}
    finally:
        ctx.close()


def gesture_input(target):
    expect(target.locator('#rust-status')).to_have_text('Rust稼働中',timeout=20000)
    target.locator('#mode-test').click()
    out=target.locator('#test-output')
    expect(out).to_have_attribute('data-empty','true')
    key=target.locator('#board button.key').filter(has=target.get_by_text('あ',exact=True))
    expect(key).to_have_count(1,timeout=10000)
    key.click(timeout=8000)
    expect(out).to_have_text('あ')
    key.click(timeout=8000)
    expect(out).to_have_text('ああ')
    target.locator('#clear-test-output').click()
    expect(out).to_have_attribute('data-empty','true')
    return {'tapText':'ああ','clear':True,'rustRuntime':True}


def gabor_drag(page,target):
    canvas=target.locator('#game')
    expect(canvas).to_be_visible(timeout=20000)
    target.wait_for_function("""() => {
      const g=window.__gaborPuzzleDev?.game;
      return g&&g.viewportSized&&!g.isBusy&&g.phase==='ready'&&g.board.length>0;
    }""",timeout=20000)
    # Read the actual generated board and compute a valid swap independently.
    # No injected game action, board rewrite, randomness control or score update.
    board=target.evaluate("""() => {
      const g=window.__gaborPuzzleDev.game;
      return {board:g.board.map(r=>r.map(c=>c?.kind??0)),tile:g.tile,
              originX:g.originX,originY:g.originY,width:g.width,height:g.height};
    }""")
    cells=board['board']
    rows,cols=len(cells),len(cells[0])
    def match(x,y):
        k=cells[y][x]
        if not k:return False
        for dx,dy in ((1,0),(0,1)):
            count=1
            for sign in (-1,1):
                xx,yy=x+sign*dx,y+sign*dy
                while 0<=xx<cols and 0<=yy<rows and cells[yy][xx]==k:
                    count+=1;xx+=sign*dx;yy+=sign*dy
            if count>=3:return True
        return False
    move=None
    for y in range(rows):
        for x in range(cols):
            for xx,yy in ((x+1,y),(x,y+1)):
                if xx>=cols or yy>=rows or cells[y][x]==cells[yy][xx]:continue
                cells[y][x],cells[yy][xx]=cells[yy][xx],cells[y][x]
                valid=match(x,y) or match(xx,yy)
                cells[y][x],cells[yy][xx]=cells[yy][xx],cells[y][x]
                if valid:
                    move=((x,y),(xx,yy));break
            if move:break
        if move:break
    assert move, 'no matching swap found in actual board'
    rect=canvas.bounding_box()
    assert rect and rect['width']>0 and rect['height']>0
    def screen(p):
        x,y=p
        return (rect['x']+(board['originX']+(x+.5)*board['tile'])*rect['width']/board['width'],
                rect['y']+(board['originY']+(y+.5)*board['tile'])*rect['height']/board['height'])
    before=int(target.locator('#score-value').inner_text())
    time_before=target.locator('#clock').inner_text()
    x,y=screen(move[0]);xx,yy=screen(move[1])
    page.mouse.move(x,y);page.mouse.down()
    page.mouse.move(xx,yy,steps=8);page.mouse.up()
    target.wait_for_function("(before)=>Number(document.querySelector('#score-value').textContent)>before",arg=before,timeout=20000)
    result={'scoreBefore':before,'scoreAfter':int(target.locator('#score-value').inner_text()),
            'timeBefore':time_before,'timeAfter':target.locator('#clock').inner_text(),
            'actualPointerDrag':True}
    assert result['scoreAfter']>before
    return result


def standby_copy(page,target):
    target.locator('html[data-clock-mode="modern"]').wait_for(state='attached',timeout=18000)
    target.locator('#hour').click(timeout=6000)
    target.locator('#settings-open').click(timeout=6000)
    expect(target.locator('#settings-overlay')).to_be_visible()
    target.locator('#settings-category-system').click()
    # Synthetic textarea is the only clipboard harness. This is a disposable
    # CI browser, not the user's clipboard. Do not read/log unknown contents.
    target.evaluate("""() => {
       const t=document.createElement('textarea');t.id='hub-test-paste';
       t.style.cssText='position:fixed;top:0;left:0;width:120px;height:30px;z-index:2147483647';
       t.value='R4-SYNTHETIC-CLIPBOARD-SENTINEL';document.body.appendChild(t);
    }""")
    paste=target.locator('#hub-test-paste')
    paste.click();paste.press('Control+a');paste.press('Control+c')
    paste.fill('');paste.press('Control+v')
    if paste.input_value()!='R4-SYNTHETIC-CLIPBOARD-SENTINEL':
        paste.evaluate('(el)=>el.remove()')
        return {'status':'UNVERIFIED','reason':'CI clipboard sentinel paste unavailable'}
    paste.fill('')
    target.locator('#settings-copy-url').click(timeout=8000)
    try:
        expect(target.locator('#settings-status')).to_contain_text('URLをコピー',timeout=1800)
    except Exception:pass
    status=target.locator('#settings-status').inner_text()
    paste.click();paste.press('Control+v')
    value=paste.input_value()
    # Only report whether the expected application's settings URL was copied.
    valid=False
    try:
        u=urlsplit(value)
        valid=(origin(value)=='https://standby-display.kinotch.workers.dev'
               and u.path=='/' and bool(u.query))
    except Exception:pass
    paste.fill('R4-SYNTHETIC-CLIPBOARD-SENTINEL')
    paste.press('Control+a');paste.press('Control+c')
    paste.evaluate('(el)=>el.remove()')
    return {'actualCopiedSettingsUrl':valid,'appStatus':status,
            'unchangedSentinel':value=='R4-SYNTHETIC-CLIPBOARD-SENTINEL',
            'status':'OBSERVED'}


def remaining_operation(browser,app,key,mode):
    ctx=disposable(browser)
    try:
        if key=='standby':
            ctx.route('https://api.kinotch.workers.dev/**',lambda route:route.abort())
        page=ctx.new_page()
        if mode=='direct':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=25000)
            target=page
        else:
            target=enter_candidate(page,app)
        if key=='gesture':result=gesture_input(target)
        elif key=='gabor':result=gabor_drag(page,target)
        else:result=standby_copy(page,target)
        return {'url':target.url,'status':'OBSERVED',**result}
    except Exception as exc:
        return {'status':'UNVERIFIED','reason':str(exc)[:1200]}
    finally:
        ctx.close()


def piano_candidate(browser):
    ctx=disposable(browser)
    try:
        res=ctx.request.get(HUB+'catalog.json',timeout=20000)
        assert res.ok
        data=res.json()
        ids={r['id'] for r in data['repositories'] if r['visibility']=='public'
             and r['fullName'].lower()=='kinoko34077/microtone-piano'}
        apps=[a for a in data['applications'] if a['repositoryId'] in ids and a['kind']!='documentation']
        assert len(apps)==1
        app=apps[0]
        assert app['canonicalUrl'].startswith(PAGES+'/microtone-piano/')
        return data['generatedAt'],app
    finally:ctx.close()


def piano_note(browser,app,mode):
    ctx=disposable(browser)
    # Pass-through observation only. Real native node methods are called
    # unchanged. A successful start is not physical sound onset.
    ctx.add_init_script("""() => {
      const evidence={starts:[],stops:[]};let next=0;
      Object.defineProperty(window,'__hubNoteEvidence',{value:evidence});
      const ids=new WeakMap();
      for(const name of ['AudioBufferSourceNode','OscillatorNode']){
        const proto=window[name]?.prototype;
        if(!proto)continue;
        for(const op of ['start','stop']){
          const original=proto[op];
          proto[op]=function(...args){
            const result=original.apply(this,args);
            if(!ids.has(this))ids.set(this,++next);
            const row={node:ids.get(this),type:name,contextState:this.context.state,
                       hasBuffer:name==='AudioBufferSourceNode'?!!this.buffer:null};
            evidence[op==='start'?'starts':'stops'].push(row);
            return result;
          };
        }
      }
    }""".replace("() => {","(() => {",1)+")()")
    try:
        page=ctx.new_page()
        if mode=='direct':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=25000)
            target=page
        else:target=enter_candidate(page,app)
        keys=target.locator('[data-keyboard-viewport="lower"] [data-key-color="white"] [data-depth][data-invalid="false"]')
        expect(keys.first).to_be_visible(timeout=25000)
        # Locate a visible, labelled, playable white segment unobstructed
        # by black keys. Frame-local hit test; bounding_box is top-level.
        def point_now():
            return target.evaluate("""() => {
          for(const el of document.querySelectorAll('[data-keyboard-viewport="lower"] [data-key-color="white"] [data-depth][data-invalid="false"]')){
            if(!el.textContent.trim())continue;
            const r=el.getBoundingClientRect(), x=r.left+r.width/2,y=r.top+r.height/2;
            if(x<10||x>innerWidth-10||y<10||y>innerHeight-10)continue;
            if(el.contains(document.elementFromPoint(x,y))){
              return {column:el.parentElement.dataset.keyColumn,depth:el.dataset.depth,x,y};
            }
          }return null;
        }""")
        # The keyboard virtualizes columns and applies the initial scroll asynchronously.
        # Wait for a stable visible hit-test rather than retaining an offscreen locator.
        import time
        until=time.monotonic()+15;point=None;previous=None;stable=0
        while time.monotonic()<until:
            now=point_now()
            stable=stable+1 if now and now==previous else 0
            if stable>=4:
                point=now;break
            previous=now;page.wait_for_timeout(250)
        assert point,'no stable visible playable note segment'
        x,y=point['x'],point['y']
        if mode!='direct':
            rect=page.locator('#surface iframe').bounding_box()
            x+=rect['x'];y+=rect['y']
        before=target.evaluate('()=>window.__hubNoteEvidence.starts.length')
        page.mouse.move(x,y);page.mouse.down()
        try:
            target.wait_for_function('(n)=>window.__hubNoteEvidence.starts.length>n',arg=before,timeout=25000)
            note=target.evaluate('n=>window.__hubNoteEvidence.starts.slice(n).find(x=>x.contextState==="running")',before)
            assert note,'native start without running audio context'
        finally:page.mouse.up()
        target.wait_for_function('(n)=>window.__hubNoteEvidence.stops.some(x=>x.node===n)',arg=note['node'],timeout=15000)
        return {'status':'OBSERVED','nativeStart':note['type'],'runningContext':True,
                'hasBuffer':note['hasBuffer'],'nativeStop':True,'url':target.url}
    except Exception as exc:return {'status':'UNVERIFIED','reason':str(exc)[:1000]}
    finally:ctx.close()


def pwa_live(browser):
    # Real SW registration, no response interception or permission grants.
    # Only the public launcher is opened; no user account or app execution.
    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='allow')
    try:
        page=ctx.new_page()
        page.goto(HUB,wait_until='domcontentloaded',timeout=25000)
        expect(page.locator('#catalog-status')).to_contain_text('更新 ',timeout=20000)
        before=page.locator('#apps button[data-app-id]').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')
        assert before
        import time
        def await_eval(expression,seconds):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                if page.evaluate(expression):return
                page.wait_for_timeout(250)
            raise AssertionError('SW wait timeout: '+expression)
        await_eval('()=>navigator.serviceWorker.getRegistration().then(r=>!!r?.active)',30)
        page.reload(wait_until='domcontentloaded',timeout=25000)
        await_eval('()=>!!navigator.serviceWorker.controller',20)
        caches_seen=page.evaluate("""async () => {
            const r=await navigator.serviceWorker.ready;
            const keys=await caches.keys();
            const out={scope:r.scope,controller:navigator.serviceWorker.controller.scriptURL,caches:{}};
            for(const k of keys.filter(k=>k.startsWith('kinotch-hub-preview-'))){
                const c=await caches.open(k);
                out.caches[k]=(await c.keys()).map(r=>r.url).sort();
            }return out;
        }""")
        assert caches_seen['scope']==HUB and caches_seen['controller']==HUB+'sw.js'
        assert list(caches_seen['caches'])==['kinotch-hub-preview-v11'],caches_seen
        assert len(caches_seen['caches']['kinotch-hub-preview-v11'])==8,caches_seen
        ctx.set_offline(True)
        page.reload(wait_until='domcontentloaded',timeout=25000)
        expect(page.locator('#catalog-status')).to_contain_text('保存済み一覧',timeout=20000)
        offline=page.locator('#apps button[data-app-id]').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')
        assert offline==before
        expect(page.locator('#catalog-retry')).to_be_visible()
        ctx.set_offline(False)
        retry=page.locator('#catalog-retry')
        recovery='automatic-online-event'
        try:
            expect(retry).to_be_hidden(timeout=5000)
        except AssertionError:
            recovery='manual-retry'
            try: retry.click(timeout=3000)
            except Exception:
                if retry.is_visible():raise
                recovery='automatic-online-event'
        expect(retry).to_be_hidden(timeout=20000)
        expect(page.locator('#catalog-status')).not_to_contain_text('保存済み一覧')
        after=page.locator('#apps button[data-app-id]').evaluate_all('(xs)=>xs.map(x=>x.dataset.appId).sort()')
        assert after
        return {'status':'OBSERVED','scope':caches_seen['scope'],'controller':caches_seen['controller'],
                'cacheGeneration':'v11','cachedAssets':8,'onlineApps':len(before),
                'offlineApps':len(offline),'recoveredApps':len(after),'offlineRetained':True,
                'onlineRetryRecovered':True,'recoveryMode':recovery}
    except Exception as exc:return {'status':'UNVERIFIED','reason':str(exc)[:1200]}
    finally:ctx.close()


def tarot_restore(browser,app):
    ctx=disposable(browser)
    try:
        # Settings only; never send actual reading/shuffle requests.
        page=ctx.new_page()
        def settings(target):
            target.locator('#settingsButton').click(timeout=10000)
            expect(target.locator('#settingsDialog')).to_be_visible()
            return target.locator('#majorOnlyCheckbox')
        page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=25000)
        check=settings(page)
        initial=check.is_checked()
        check.set_checked(not initial)
        page.locator('#settingsDone').click()
        page.close()
        hub=ctx.new_page()
        frame=enter_candidate(hub,app)
        check=settings(frame)
        assert check.is_checked()!=initial,'direct setting missing in Hub'
        check.set_checked(initial)
        frame.locator('#settingsDone').click()
        frame=enter_candidate(hub,app)
        assert settings(frame).is_checked()==initial,'embedded setting not restored'
        hub.close()
        page=ctx.new_page()
        page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=25000)
        assert settings(page).is_checked()==initial,'Hub setting missing in direct'
        return {'status':'OBSERVED','directToHub':True,'hubReopen':True,'hubToDirect':True}
    except Exception as exc:return {'status':'UNVERIFIED','reason':str(exc)[:1000]}
    finally:ctx.close()


def chord_candidate(browser):
    ctx=disposable(browser)
    try:
        r=ctx.request.get(HUB+'catalog.json',timeout=20000);assert r.ok
        d=r.json()
        ids={x['id'] for x in d['repositories'] if x['visibility']=='public'
             and x['fullName'].lower()=='kinoko34077/micro-chordbot'}
        apps=[x for x in d['applications'] if x['repositoryId'] in ids and x['kind']!='documentation'
              and x['canonicalUrl']==PAGES+'/Micro-Chordbot/']
        assert len(apps)==1
        return apps[0]
    finally:ctx.close()


def chord_operation(browser,app,mode):
    ctx=disposable(browser)
    try:
        page=ctx.new_page()
        if mode=='direct':
            page.goto(app['canonicalUrl'],wait_until='domcontentloaded',timeout=25000)
            target=page
        else:target=enter_candidate(page,app)
        rows=target.locator('#pitchPresetList tbody tr')
        expect(rows.first).to_be_attached(timeout=30000)
        target.locator('#settingsMenuBtn').click(timeout=10000)
        expect(target.locator('#settingsDrawer')).to_be_visible()
        warning=target.locator('#runtimeWarningMessage').inner_text()
        result={'status':'OBSERVED','presetRows':rows.count(),
                'initializationFailure':'初期化に失敗' in warning,
                'settingsOpened':True}
        try:
            with ctx.expect_event('download',timeout=12000) as e:
                target.locator('#exportBtn').click(timeout=8000)
            d=e.value
            try:
                with open(d.path(),encoding='utf-8') as stream:payload=json.load(stream)
                assert isinstance(payload,dict) and payload
                result['projectExport']='PASS'
                result['exportName']=d.suggested_filename
            finally:d.delete()
        except Exception as exc:
            result['projectExport']='UNVERIFIED'
            result['exportReason']=str(exc)[:500]
        return result
    except Exception as exc:return {'status':'UNVERIFIED','reason':str(exc)[:1000]}
    finally:ctx.close()


def observe(browser, engine):
    assert LIVE_SHELL and PUBLISHED_EXTERNAL
    assets=public_asset_readback(browser)
    generated,app=piano_candidate(browser)
    results={'pwa':pwa_live(browser)}
    # Other 3 piano conditions passed at the prior exact head.
    if engine=='chromium':results['pianoDirect']=piano_note(browser,app,'direct')
    _,apps=app_candidates(browser)
    results['tarot']=tarot_restore(browser,apps['tarot'])
    chord=chord_candidate(browser)
    results['chord']={mode:chord_operation(browser,chord,mode) for mode in ('direct','hub')}
    print('R4_RESIDUAL_R5_PWA '+json.dumps({'engine':engine,'browser':browser.version,
        'catalogGeneratedAt':generated,'publishedAssets':assets,'frameOverride':False,
        'results':results},ensure_ascii=False))
    flat=[results['pwa'],results['tarot'],*results['chord'].values()]
    if 'pianoDirect' in results:flat.append(results['pianoDirect'])
    if any(x['status']=='UNVERIFIED' for x in flat):raise SystemExit(2)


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
