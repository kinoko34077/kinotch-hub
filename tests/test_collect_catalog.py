import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from devflow_mapped_read import MappedReadError
from tools import collect_catalog as c

NOW=datetime(2026,11,25,tzinfo=timezone.utc)
def repo(ident=1,name='example',pages=True):
    return {'id':ident,'name':name,'full_name':'kinoko34077/'+name,'owner':{'login':'kinoko34077'},'private':False,'visibility':'public','archived':False,'has_pages':pages,'description':'must not project raw fields','token':'DO NOT OUTPUT'}
def one_page(rows):
    return lambda path:(rows,'')
def app_get(base):
    def get(url,kind):
        if url==base and kind=='html':return b'<link rel="manifest" href="manifest.json">'
        if url==base+'manifest.json' and kind=='manifest':return json.dumps({'name':'App','start_url':'./','display':'standalone','icons':[{'src':'icon.svg'}]}).encode()
        if url==base+'icon.svg' and kind=='image':return b'<svg/>'
        return None
    return get
class CatalogTests(unittest.TestCase):
    def test_public_only_and_manifest_discovery(self):
        base=c.PAGES+'/example/'
        data=c.collect([],one_page([repo()]),app_get(base),NOW)
        self.assertEqual(data['repositories'][0]['id'],'1')
        self.assertNotIn('description',data['repositories'][0])
        self.assertNotIn('token',json.dumps(data))
        app=data['applications'][0]
        self.assertEqual((app['id'],app['canonicalUrl'],app['iconUrl']),('repo:1:main',base,base+'icon.svg'))
    def test_categories_are_optional_and_do_not_admit_apps(self):
        base=c.PAGES+'/example/'
        labels={'repo:1:main':{'category':'音楽・音響'},'repo:2:main':{'category':'未公開候補'}}
        data=c.collect([],one_page([repo(),repo(2,'other',False)]),app_get(base),NOW,presentation=labels)
        self.assertEqual(len(data['applications']),1)
        self.assertEqual(data['applications'][0]['category'],'音楽・音響')
        self.assertEqual(data['applications'][0]['id'],'repo:1:main')
        old=copy.deepcopy(data)
        retained=c.collect([],one_page([repo()]),lambda *_:b'<title>temporary</title>',NOW,previous=data,presentation={})
        self.assertNotIn('category',retained['applications'][0])
        self.assertEqual(retained['applications'][0]['publication'],old['applications'][0]['publication'])
        self.assertEqual(data,old)
        self.assertNotIn('category',c.collect([],one_page([repo()]),app_get(base),NOW)['applications'][0])
        self.assertIsNone(c.collect([],one_page([repo()]),app_get(base),NOW,presentation={'repo:1:main':{'category':'\x00'}})['applications'][0].get('category'))
    def test_presentation_definition_validation(self):
        self.assertEqual(c.load_presentation()['repo:1416615773:main']['category'],'音楽・音響')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'presentation.json'
            for bad in ([],{'bad':{'category':'text'}},{'repo:1:main':None},{'repo:1:main':{}},
                        {'repo:1:main':{'category':'  '}},{'repo:1:main':{'category':' x'}},
                        {'repo:1:main':{'description':'\x00'}},{'repo:1:main':{'description':None}},
                        {'repo:1:main':{'iconUrl':'not a display field'}}):
                path.write_text(json.dumps(bad),encoding='utf-8')
                with self.subTest(bad=bad),self.assertRaises(c.CatalogError):c.load_presentation(path)
            valid={'repo:1:main':{'category':'分類'},'repo:2:main':{'description':'説明'}}
            path.write_text(json.dumps(valid),encoding='utf-8')
            self.assertEqual(c.load_presentation(path),valid)
    def test_public_descriptions_and_curated_purpose(self):
        base=c.PAGES+'/example/'
        def get(url,kind):
            if url==base and kind=='html':
                return b'<head><meta name="application-name" content="App"><meta name="description" content="Public description"><meta property="og:description" content="Secondary"></head><body><meta name="description" content="Ignore body"></body>'
            return None
        data=c.collect([],one_page([repo()]),get,NOW)
        self.assertEqual(data['applications'][0]['description'],'Public description')
        self.assertNotIn('description',data['repositories'][0])
        projected=c.collect([],one_page([repo(),repo(2,'unpublished',False)]),get,NOW,presentation={'repo:1:main':{'description':'Curated purpose','category':'用途'},'repo:2:main':{'description':'Must not admit'}})
        self.assertEqual(len(projected['applications']),1)
        self.assertEqual(projected['applications'][0]['description'],'Curated purpose')
        self.assertEqual(projected['applications'][0]['category'],'用途')
        self.assertEqual(data['applications'][0]['description'],'Public description')
        self.assertIn('description',c.load_presentation()['repo:1235346464:main'])
        for bad in ('', ' ', '\x00', '\ud800', 'a'*301, 1, None):
            self.assertIsNone(c.description_text(bad))
        metadata=c.html_metadata(b'<head><meta name="description" content=" "><meta property="og:description" content="OG"></head>')
        app={};c.apply_description(app,metadata,{'description':'Manifest'})
        self.assertEqual(app['description'],'OG')
        app={};c.apply_description(app,c.html_metadata(b'<head></head>'),{'description':'Manifest'})
        self.assertEqual(app['description'],'Manifest')

    def test_rename_identity_and_add_without_ui(self):
        a=c.collect([],one_page([repo(name='new')]),app_get(c.PAGES+'/new/'),NOW)
        self.assertEqual(a['applications'][0]['id'],'repo:1:main')
        self.assertEqual(a['applications'][0]['canonicalUrl'],c.PAGES+'/new/')
    def test_shared_pagination_and_failure(self):
        calls=[]
        def get(path):
            calls.append(path)
            return ([repo(1)],'<https://evil.example>; rel="next"') if len(calls)==1 else ([repo(2,'other',False)],'')
        self.assertEqual(len(c.collect([],get,lambda *_:None,NOW)['repositories']),2)
        self.assertEqual(calls,[c.repository_path(1),c.repository_path(2)])
        def failure(path):
            if path==c.repository_path(1):return [repo()],'<https://evil.example>; rel="next"'
            raise c.CatalogError('NETWORK')
        with self.assertRaises(c.CatalogError):c.collect([],failure,lambda *_:None,NOW)
        with self.assertRaisesRegex(MappedReadError,'PAGE_LIMIT'):
            c.collect([],lambda path:([repo()],'<https://evil.example>; rel="next"'),lambda *_:None,NOW)
    def test_reject_private_wrong_owner_and_duplicates(self):
        for rows in ([dict(repo(),private=True)],[dict(repo(),visibility='private')],[dict(repo(),owner={'login':'other'})],[repo(),repo()]):
            with self.subTest(rows=rows),self.assertRaises(c.CatalogError):c.collect([],one_page(rows),lambda *_:None,NOW)
    def test_unknown_excluded_without_publication_evidence(self):
        data=c.collect([],one_page([repo(),repo(2,'archived')|{'archived':True},repo(3,'kinotch-hub'),repo(4,'not-pages',False)]),lambda *_:None,NOW)
        self.assertEqual(len(data['repositories']),4)
        self.assertEqual(data['applications'],[])
    def test_non_pwa_and_archived_are_not_excluded(self):
        base=c.PAGES+'/example/'
        def meta(url,kind):
            if url==base and kind=='html':
                return b'<meta name="application-name" content="Ordinary app"><link rel="icon" href="favicon.svg">'
            if url==base+'favicon.svg' and kind=='image':
                return b'<svg/>'
            return None
        data=c.collect([],one_page([dict(repo(),archived=True)]),meta,NOW)
        self.assertEqual(data['applications'][0]['title'],'Ordinary app')
        self.assertEqual(data['applications'][0]['iconUrl'],base+'favicon.svg')
        def browser_manifest(url,kind):
            if kind=='html':return b'<link rel="manifest" href="manifest.json">'
            if kind=='manifest':return b'{"name":"Browser app","start_url":"./","display":"browser"}'
            return None
        self.assertEqual(c.collect([],one_page([repo()]),browser_manifest,NOW)['applications'][0]['title'],'Browser app')
        self.assertEqual(c.collect([],one_page([repo()]),lambda *_:b'<title>Documentation</title>',NOW)['applications'],[])
    def test_curated_html_icon_and_archived(self):
        base=c.PAGES+'/example/'
        definitions=[{'repositoryId':'1','key':'main','title':'App','kind':'application','target':'pages','path':''}]
        def get(url,kind):
            if kind=='html':return b'<link rel="icon" href="favicon.svg">'
            if url==base+'favicon.svg' and kind=='image':return b'<svg/>'
            return None
        data=c.collect(definitions,one_page([dict(repo(),archived=True)]),get,NOW)
        self.assertEqual(data['applications'][0]['iconUrl'],base+'favicon.svg')
    def test_curated_manifest_only_icon_and_redirected_metadata(self):
        base=c.PAGES+'/example/'
        entry={'repositoryId':'1','key':'demo','title':'Curated','kind':'demo','target':'pages','path':'demo/'}
        calls=[]
        def get(url,kind):
            calls.append((url,kind))
            if url==base+'demo/' and kind=='html':
                return c.ProbePayload(b'<link rel="manifest" href="app.json">',base+'nested/index.html')
            if url==base+'nested/app.json' and kind=='manifest':
                return c.ProbePayload(b'{"name":"Different title","start_url":"./","icons":[{"src":"https://other.example/icon.svg"},{"src":"icon.svg"}]}',base+'assets/app.json')
            if url==base+'assets/icon.svg' and kind=='image':return b'<svg/>'
            raise AssertionError((url,kind))
        data=c.collect([entry],one_page([repo()]),get,NOW)
        app=data['applications'][0]
        self.assertEqual((app['title'],app['kind'],app['canonicalUrl'],app['iconUrl']),
                         ('Curated','demo',base+'demo/',base+'assets/icon.svg'))
        self.assertEqual(calls,[(base+'demo/','html'),(base+'nested/app.json','manifest'),(base+'assets/icon.svg','image')])
    def test_curated_manifest_optional_and_only_when_needed(self):
        base=c.PAGES+'/example/'
        entry={'repositoryId':'1','key':'main','title':'Curated','kind':'application','target':'pages','path':''}
        for mode in ('explicit','html','unavailable','malformed','unsafe'):
            calls=[]
            def get(url,kind):
                calls.append((url,kind))
                if kind=='html':
                    link='https://other.example/app.json' if mode=='unsafe' else 'app.json'
                    icon='<link rel="icon" href="icon.svg">' if mode=='html' else ''
                    return (f'<link rel="manifest" href="{link}">'+icon).encode()
                if kind=='manifest':
                    if mode=='unavailable':raise c.ProbeUnavailable('NETWORK')
                    if mode=='malformed':return b'not json'
                    raise AssertionError('unnecessary or unsafe manifest fetch')
                if kind=='image' and url==base+'icon.svg':return b'<svg/>'
                raise AssertionError((url,kind))
            definition=dict(entry,icon='icon.svg') if mode=='explicit' else entry
            with self.subTest(mode=mode):
                app=c.collect([definition],one_page([repo()]),get,NOW)['applications'][0]
                self.assertEqual(app['publication']['observedAt'],c.stamp(NOW))
                self.assertEqual(app.get('iconUrl'),base+'icon.svg' if mode in ('explicit','html') else None)
                expected=[(base,'html')]
                if mode in ('explicit','html'):expected.append((base+'icon.svg','image'))
                if mode in ('unavailable','malformed'):expected.append((base+'app.json','manifest'))
                self.assertEqual(calls,expected)
    def test_url_scope_and_untrusted_manifest(self):
        base=c.PAGES+'/example/'
        for u in ('https://evil.example/a','../other/','https://kinoko34077.github.io/other/','/example/%2e%2e/','https://user@kinoko34077.github.io/example/','/example/?token=x','/example/#access_token=x'):
            self.assertIsNone(c.safe_url(u,base))
        calls=[]
        def get(url,kind):
            calls.append(url)
            return b'<link rel="manifest" href="https://evil.example/manifest.json">'
        data=c.collect([],one_page([repo()]),get,NOW)
        self.assertEqual(data['applications'],[])
        self.assertEqual(calls,[base])
    def test_curated_multi_and_non_public_removed(self):
        defs=[{'repositoryId':'1','key':'main','title':'App','kind':'application','target':'pages','path':''},{'repositoryId':'1','key':'demo','title':'Demo','kind':'demo','target':'pages','path':'demo/'}]
        a=c.collect(defs,one_page([repo()]),lambda *_:b'html',NOW)
        self.assertEqual({x['id'] for x in a['applications']},{'repo:1:main','repo:1:demo'})
        self.assertEqual(c.collect(defs,one_page([]),lambda *_:b'html',NOW)['applications'],[])
        self.assertEqual(c.collect(defs,one_page([repo(pages=False)]),lambda *_:b'html',NOW)['applications'],[])
    def test_network_assets_match_single_authority(self):
        runtime=(c.ROOT/'preview/catalog-runtime.js').read_text(encoding='utf-8')
        html=(c.ROOT/'preview/index.html').read_text(encoding='utf-8')
        self.assertEqual(c.render_network_assets(runtime,html),(runtime,html))
        first,second=c.render_network_assets(runtime,html,('https://another.example/',))
        self.assertIn('["https://another.example/"]',first)
        self.assertIn("frame-src 'self' "+c.PAGES+" https://another.example blob:;",second)
        _,no_external=c.render_network_assets(runtime,html,())
        self.assertIn("frame-src 'self' "+c.PAGES+" blob:;",no_external)
        self.assertNotIn(c.EXTERNAL_URLS[0],first)
        self.assertNotIn(c.EXTERNAL_URLS[0].rstrip('/'),second)
    def test_external_definition_rejects_unapproved_network_destination(self):
        entry={'repositoryId':'1','key':'main','title':'External','kind':'application','target':'external','url':'https://unknown.example/'}
        calls=[]
        with self.assertRaisesRegex(c.CatalogError,'INVALID_CURATED_TARGET'):
            c.collect([entry],one_page([repo(pages=False)]),lambda *a:calls.append(a),NOW)
        self.assertEqual(calls,[])
        entry['url']=c.EXTERNAL_URLS[0]
        data=c.collect([entry],one_page([repo(pages=False)]),lambda *_:b'<html/>',NOW)
        self.assertEqual(data['applications'][0]['canonicalUrl'],entry['url'])
        self.assertEqual(data['applications'][0]['publication']['basis'],'public-deployment')
        data['applications'][0]['publication']['basis']='github-pages'
        with self.assertRaisesRegex(c.CatalogError,'UNAPPROVED_URL'):c.validate_snapshot(data)
    def test_external_worker_and_icon_fallback(self):
        entry={'repositoryId':'969335914','key':'main','title':'Clock','kind':'application','target':'external','url':c.EXTERNAL_URLS[0],'icon':c.PAGES+'/standby-display/icon-192.png'}
        data=c.collect([entry],one_page([repo(969335914,'standby-display',False)]),lambda url,kind:b'html' if kind=='html' else None,NOW)
        app=data['applications'][0]
        self.assertEqual(app['canonicalUrl'],c.EXTERNAL_URLS[0])
        self.assertNotIn('iconUrl',app)
    def test_optional_icon_failure_and_malformed_manifest_urls_are_local(self):
        base=c.PAGES+'/example/'
        def get(url,kind):
            if kind=='html':return b'<link rel="manifest" href="manifest.json">'
            if kind=='manifest':return json.dumps({'name':'App','start_url':'./','display':'standalone','icons':[{'src':'https://['},{'src':'icon.svg'}]}).encode()
            if kind=='image':raise c.CatalogError('UPSTREAM_HTTP_FAILURE')
        data=c.collect([],one_page([repo()]),get,NOW)
        self.assertEqual(len(data['applications']),1)
        self.assertNotIn('iconUrl',data['applications'][0])
        def malformed(url,kind):
            if kind=='html':return b'<link rel="manifest" href="manifest.json">'
            if kind=='manifest':return json.dumps({'name':'App','start_url':'https://[','display':'standalone'}).encode()
            raise AssertionError('unexpected request')
        self.assertEqual(c.collect([],one_page([repo()]),malformed,NOW)['applications'],[])
    def test_complete_list_revokes_removed_app_despite_other_probe_failure(self):
        base=c.PAGES+'/example/'
        old=c.collect([],one_page([repo()]),app_get(base),NOW)
        self.assertEqual(len(old['applications']),1)
        def unavailable(url,kind):
            if url.startswith(c.PAGES+'/other/'):
                raise c.ProbeUnavailable('NETWORK')
            return app_get(c.PAGES+'/still/')(url,kind)
        new=c.collect([],one_page([repo(2,'other'),repo(3,'still')]),unavailable,NOW)
        self.assertEqual([a['id'] for a in new['applications']],['repo:3:main'])
        self.assertNotIn('repo:1:main',json.dumps(new))
    def test_transient_failure_retains_only_current_public_app(self):
        old=c.collect([],one_page([repo(),repo(2,'removed'),repo(3,'disabled')]),lambda url,kind: next((v for name in ('example','removed','disabled') if (v:=app_get(c.PAGES+'/'+name+'/')(url,kind)) is not None),None),NOW)
        self.assertEqual(len(old['applications']),3)
        def unavailable(url,kind):
            raise c.ProbeUnavailable('NETWORK')
        later=NOW+c.timedelta(days=5)
        new=c.collect([],one_page([repo(),repo(3,'disabled',False)]),unavailable,later,previous=old)
        self.assertEqual([a['id'] for a in new['applications']],['repo:1:main'])
        self.assertEqual(new['applications'][0],old['applications'][0])
        self.assertNotEqual(new['generatedAt'],old['generatedAt'])
        moved=c.collect([],one_page([repo(name='renamed')]),unavailable,later,previous=old)
        self.assertEqual(moved['applications'],[])
        gone=c.collect([],one_page([repo()]),lambda *_:None,later,previous=old)
        self.assertEqual(gone['applications'],[])
        non_pwa=c.collect([],one_page([repo()]),lambda url,kind:b'<html><title>App</title></html>' if kind=='html' else None,later,previous=old)
        self.assertEqual(non_pwa['applications'],[old['applications'][0]])
    def test_curated_failure_is_local_and_does_not_renew_observation(self):
        defs=[{'repositoryId':'1','key':'main','title':'App','kind':'application','target':'pages','path':''},{'repositoryId':'1','key':'demo','title':'Demo','kind':'demo','target':'pages','path':'demo/'}]
        old=c.collect(defs,one_page([repo()]),lambda *_:b'html',NOW)
        def partial(url,kind):
            if url.endswith('/demo/'):
                raise c.ProbeUnavailable('NETWORK')
            return b'html'
        new=c.collect(defs,one_page([repo()]),partial,NOW+c.timedelta(days=1),previous=old)
        self.assertEqual(len(new['applications']),2)
        byid={a['id']:a for a in new['applications']}
        self.assertEqual(byid['repo:1:demo']['publication']['observedAt'],old['generatedAt'])
        self.assertEqual(byid['repo:1:main']['publication']['observedAt'],new['generatedAt'])
        new=c.collect(defs[:1],one_page([repo()]),partial,NOW+c.timedelta(days=1),previous=old)
        self.assertEqual([a['id'] for a in new['applications']],['repo:1:main'])
    def test_list_failure_preserves_exact_old_snapshot_and_rejects_private(self):
        old=c.collect([],one_page([repo()]),app_get(c.PAGES+'/example/'),NOW)
        def unavailable(path):
            raise c.ProbeUnavailable('UPSTREAM_HTTP_403')
        data,fallback=c.collect_with_recovery([],old,True,unavailable,lambda *_:None,NOW+c.timedelta(days=5))
        self.assertTrue(fallback)
        self.assertEqual(data,old)
        with self.assertRaises(c.ProbeUnavailable):
            c.collect_with_recovery([],old,False,unavailable)
        with self.assertRaises(c.ProbeUnavailable):
            c.collect_with_recovery([],None,True,unavailable)
        with self.assertRaises(c.CatalogError):
            c.collect_with_recovery([],old,True,one_page([dict(repo(),private=True)]))
    def test_api_auth_only_for_fixed_public_list(self):
        with patch.dict(c.os.environ,{'GITHUB_TOKEN':'fixture-token'}):
            with patch.object(c,'build_opener') as builder:
                opener=builder.return_value
                response=opener.open.return_value.__enter__.return_value
                response.status=200
                response.read.return_value=b'[]'
                response.headers.get_content_type.return_value='application/json'
                response.headers.get.return_value=''
                c.get_api_page(c.repository_path(1))
                self.assertEqual(opener.open.call_args.args[0].get_header('Authorization'),'Bearer fixture-token')
                c.request(c.PAGES+'/kinotch-hub/catalog.json','application/json')
                self.assertIsNone(opener.open.call_args.args[0].get_header('Authorization'))
                with self.assertRaises(c.CatalogError):
                    c.request('https://example.com/','application/json',api_auth=True)
    def test_shared_catalog_title_length(self):
        fixture=json.loads((c.ROOT/'tests/catalog-title-cases.json').read_text(encoding='utf-8'))
        for row in fixture:
            title=row['unit']*row['count']
            with self.subTest(row=row):
                self.assertEqual(c.title_text(title)==title,row['ok'])

    def test_invalid_manifest_title_is_local_and_utf8_writable(self):
        base=c.PAGES+'/example/'
        other=c.PAGES+'/other/'
        for bad in ('\ud800', '\ufeff'):
            for fallback in (False, True):
                with self.subTest(bad=ascii(bad),fallback=fallback):
                    def get(url,kind):
                        if url==base and kind=='html':
                            meta=b'<meta name="application-name" content="Fallback">' if fallback else b''
                            return meta+b'<link rel="manifest" href="manifest.json">'
                        if url==base+'manifest.json' and kind=='manifest':
                            return json.dumps({'name':bad,'start_url':'./'}).encode()
                        return app_get(other)(url,kind)
                    data=c.collect([],one_page([repo(),repo(2,'other')]),get,NOW)
                    titles={a['id']:a['title'] for a in data['applications']}
                    self.assertEqual(titles,{'repo:1:main':'Fallback','repo:2:main':'App'} if fallback else {'repo:2:main':'App'})
                    with tempfile.TemporaryDirectory() as tmp:
                        path=Path(tmp)/'catalog.json'
                        c.write_atomic(path,data)
                        self.assertEqual(json.loads(path.read_text(encoding='utf-8')),data)

    def test_shared_public_url_contract(self):
        fixture=json.loads((c.ROOT/'tests/public-url-cases.json').read_text())
        for row in fixture['cases']:
            with self.subTest(url=row['url']):
                self.assertEqual(c.safe_url(row['url'],fixture['base'])==row['url'],row['ok'])
        definition={'repositoryId':'1','key':'main','title':'App','kind':'application',
                    'target':'pages','path':'%E9%9F%B3.html?mode=dark#settings'}
        data=c.collect([definition],one_page([repo()]),lambda *_:b'<html/>',NOW)
        self.assertEqual(data['applications'][0]['canonicalUrl'],c.PAGES+'/example/'+definition['path'])

    def test_scoped_redirects_never_forward_credentials_or_leave_scope(self):
        from urllib.error import HTTPError
        from email.message import Message
        base=c.PAGES+'/example/'
        def redirect(target):
            headers=Message();headers['Location']=target
            return HTTPError(base,302,'redirect',headers,None)
        with patch.dict(c.os.environ,{'GITHUB_TOKEN':'fixture-token'}):
            with patch.object(c,'build_opener') as builder:
                opener=builder.return_value
                response=opener.open.return_value.__enter__.return_value
                response.status=200
                response.read.return_value=b'<html/>'
                response.headers.get_content_type.return_value='text/html'
                response.headers.get.return_value=''
                opener.open.side_effect=[redirect('next%20page.html?mode=dark#panel'),opener.open.return_value]
                self.assertEqual(c.probe(base,'html'),b'<html/>')
                self.assertEqual([x.args[0].full_url for x in opener.open.call_args_list],
                                 [base,base+'next%20page.html?mode=dark'])
                self.assertTrue(all(x.args[0].get_header('Authorization') is None for x in opener.open.call_args_list))
                for target in ('https://127.0.0.1/','https://example.org/','../other/',
                               '%2e%2e/other','next?token=fixture'):
                    opener.open.reset_mock();opener.open.side_effect=redirect(target)
                    with self.assertRaises(c.ProbeUnavailable):c.probe(base,'html')
                    self.assertEqual(opener.open.call_count,1)
                opener.open.reset_mock();opener.open.side_effect=[redirect('a'),redirect('b')]*3
                with self.assertRaises(c.ProbeUnavailable):c.probe(base,'html')
                self.assertEqual(opener.open.call_count,6)
                opener.open.reset_mock();opener.open.side_effect=redirect(base+'next')
                with self.assertRaises(c.ProbeUnavailable):c.get_api_page(c.repository_path(1))
                self.assertEqual(opener.open.call_count,1)

    def test_read_previous_public_snapshot(self):
        data=c.collect([],one_page([repo()]),app_get(c.PAGES+'/example/'),NOW)
        url=c.PAGES+'/kinotch-hub/catalog.json'
        with patch.object(c,'request',return_value=(json.dumps(data).encode(),'application/json','',url)) as request:
            self.assertEqual(c.read_previous(),data)
            request.assert_called_once_with(url,'application/json')

    def test_redirected_relative_metadata(self):
        base=c.PAGES+'/example/'
        def get(url,kind):
            if url==base and kind=='html':
                return c.ProbePayload(b'<link rel="manifest" href="app.json"><link rel="icon" href="icon.svg">',base+'nested/index.html')
            if url==base+'nested/app.json' and kind=='manifest':
                return c.ProbePayload(b'{"name":"App","start_url":"./","icons":[{"src":"icon.svg"}]}',base+'assets/app.json')
            if url==base+'assets/icon.svg' and kind=='image':return b'<svg/>'
            raise AssertionError((url,kind))
        data=c.collect([],one_page([repo()]),get,NOW)
        self.assertEqual(data['applications'][0]['canonicalUrl'],base)
        self.assertEqual(data['applications'][0]['iconUrl'],base+'assets/icon.svg')

    def test_semantic_validation_and_atomic_write(self):
        base=c.PAGES+'/example/'
        valid=c.collect([],one_page([repo()]),app_get(base),NOW)
        for change in ('wrong-id','bad-url','duplicate','future'):
            data=copy.deepcopy(valid)
            if change=='wrong-id':data['applications'][0]['id']='repo:99:main'
            elif change=='bad-url':data['applications'][0]['canonicalUrl']='https://example.org/'
            elif change=='duplicate':data['applications'].append(copy.deepcopy(data['applications'][0]))
            else:data['applications'][0]['publication']['observedAt']='2030-01-01T00:00:00Z'
            with self.subTest(change=change),self.assertRaises(c.CatalogError):c.validate_snapshot(data)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'catalog.json'
            c.write_atomic(path,valid)
            before=path.read_bytes()
            with self.assertRaises(c.CatalogError):c.write_atomic(path,{})
            self.assertEqual(path.read_bytes(),before)
if __name__=='__main__':unittest.main()
