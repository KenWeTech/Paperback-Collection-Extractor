import io,json,zipfile,unittest, threading, urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from extractor import extract
from kavita import API
import app

def fixture():
    b=io.BytesIO(); tabs=[{'name':'Reading','sortOrder':0},{'name':'Later','sortOrder':1}]
    with zipfile.ZipFile(b,'w') as z:
        z.writestr('__LIBRARY_MANGA_V4',json.dumps({'a':{'primarySource':{'id':'a'},'libraryTabs':tabs},'b':{'primarySource':{'id':'b'},'libraryTabs':[tabs[0]]},'c':{'primarySource':{'id':'c'},'libraryTabs':[tabs[1]]}}))
        z.writestr('__SOURCE_MANGA_V4',json.dumps({'a':{'sourceId':'Kavya','mangaId':'10','mangaInfo':{'id':'a'}},'b':{'sourceId':'Kavya','mangaId':'99','mangaInfo':{'id':'b'}},'c':{'sourceId':'Other','mangaId':'10','mangaInfo':{'id':'c'}}}))
        z.writestr('__MANGA_INFO_V4',json.dumps({'a':{'titles':['Example A'],'image':'https://example.invalid/?apiKey=SECRET'},'b':{'titles':['Missing']},'c':{'titles':['Example C','Alternate C']}}))
    return b.getvalue()

def fixture_v5():
    b=io.BytesIO()
    tabs={'r':{'id':'r','name':'Reading','sortOrder':0},'l':{'id':'l','name':'Later','sortOrder':1},'e':{'id':'e','name':'Empty','sortOrder':2}}
    library={'a':{'attachedSources':[{'id':'a'},{'id':'alt'}],'libraryTabs':[{'id':'r','name':'Old name'},{'id':'l'}]},'b':{'attachedSources':[{'id':'b'}],'libraryTabs':[{'id':'r'}]},'c':{'attachedSources':[{'id':'c'}],'libraryTabs':[{'id':'l'}]},'d':{'attachedSources':[{'id':'d'}],'libraryTabs':[]}}
    sources={k:{'sourceId':'Kavya' if k!='c' else 'Other','mangaId':v,'mangaInfo':{'id':k}} for k,v in [('a','10'),('alt','11'),('b','99'),('c','10'),('d','42')]}
    info={'a':{'primaryTitle':'Example A','secondaryTitles':['Example A','Alternate A'],'thumbnailUrl':'https://example.invalid/?apiKey=SECRET'},'alt':{'primaryTitle':'Another A','secondaryTitles':[]},'b':{'primaryTitle':'Missing'},'c':{'primaryTitle':'Example C','secondaryTitles':['Alternate C']},'d':{'primaryTitle':'Unassigned'}}
    with zipfile.ZipFile(b,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,table in [('LIBRARY_MANGA',library),('SOURCE_MANGA',sources),('MANGA_INFO',info),('LIBRARY_TAB',tabs),('MANAGED_COLLECTION_SNAPSHOT',{})]:
            z.writestr('__'+name+'_V5',json.dumps(table))
    return b.getvalue()

class Fake(BaseHTTPRequestHandler):
    data={10:{'id':10,'name':'Example A'},20:{'id':20,'name':'Example C','originalName':'Alternate C'}}
    cols={}; members={}; writes=0; jwt_only=False
    def log_message(self,*a): pass
    def reply(self,x,status=200):
        b=json.dumps(x).encode(); self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def auth(self): return self.headers.get('Authorization')=='Bearer token' or (not self.jwt_only and self.headers.get('x-api-key')=='key')
    def do_GET(self):
        from urllib.parse import urlsplit,parse_qs
        if not self.auth(): return self.reply({},401)
        p=urlsplit(self.path); q=parse_qs(p.query)
        if p.path=='/api/Account': return self.reply({'username':'test','kavitaVersion':'0.9.1.4'})
        if p.path=='/api/Collection': return self.reply(list(self.cols.values()))
        if p.path=='/api/Search/search': return self.reply({'series':[dict(x,seriesId=x['id']) for x in self.data.values() if q['queryString'][0] in x.values()]})
        if p.path=='/api/Series/series-by-collection': return self.reply([{'id':i} for i in self.members[int(q['collectionId'][0])]])
        if p.path.startswith('/api/Series/'):
            x=self.data.get(int(p.path.split('/')[-1]));return self.reply(x or {},200 if x else 404)
        return self.reply({},404)
    def do_POST(self):
        x=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path=='/api/Account/login': return self.reply({'token':'token'} if x.get('apiKey')=='key' or x.get('password')=='pw' else {},200 if x.get('apiKey')=='key' or x.get('password')=='pw' else 401)
        if not self.auth(): return self.reply({},401)
        if self.path=='/api/Collection/update-for-series':
            type(self).writes+=1; i=x['collectionTagId'] or len(self.cols)+1
            self.cols.setdefault(i,{'id':i,'title':x['collectionTagTitle'],'source':0}); self.members.setdefault(i,set()).update(x['seriesIds']);return self.reply({})
        return self.reply({},404)

class Tests(unittest.TestCase):
    def setUp(self):
        Fake.cols={};Fake.members={};Fake.writes=0;Fake.jwt_only=False
        self.s=ThreadingHTTPServer(('127.0.0.1',0),Fake);threading.Thread(target=self.s.serve_forever,daemon=True).start();self.url=f'http://127.0.0.1:{self.s.server_port}'
        self.api=API(self.url,None); a=self.api.authenticate('auto','key');self.d=extract(fixture());app.STATE.update(data=self.d,api=self.api,account=a,matches={},plan=None,report=None)
    def tearDown(self):self.s.shutdown();self.s.server_close()
    def test_extract(self):
        self.assertEqual(len(self.d['series']),3);self.assertEqual(sum(len(c['entry_keys']) for c in self.d['collections']),4);self.assertNotIn('SECRET',json.dumps(self.d));self.assertEqual(next(e for e in self.d['series'] if e['title']=='Example C')['kavita_ids'],[])
        with self.assertRaises(zipfile.BadZipFile):extract(b'bad')
    def test_extract_v5(self):
        d=extract(fixture_v5())
        self.assertEqual(len(d['series']),4)
        self.assertEqual([(c['name'],len(c['entry_keys'])) for c in d['collections']],[('Reading',2),('Later',2),('Empty',0)])
        a=next(e for e in d['series'] if e['title']=='Example A')
        self.assertEqual(a['titles'],['Example A','Alternate A','Another A'])
        self.assertEqual(a['kavita_ids'],[10,11])
        self.assertEqual(next(e for e in d['series'] if e['title']=='Unassigned')['collections'],[])
        self.assertNotIn('SECRET',json.dumps(d))
        app.STATE['data']=d
        for e in d['series']:app.STATE['matches'][e['key']]=app.match_entry(self.api,e)
        p=app.make_plan({c['name']:c['entry_keys'] for c in d['collections']})
        self.assertEqual([c['name'] for c in p['collections']],['Reading','Later'])
        self.assertEqual(sum(len(c['add']) for c in p['collections']),2)
        r=app.apply_plan(p)
        self.assertEqual(r['status'],'partial')
        self.assertEqual(Fake.writes,2)
        self.assertEqual(sum(map(len,Fake.members.values())),2)
    def test_auth(self):
        Fake.jwt_only=True;self.assertEqual(API(self.url,None).authenticate('auto','key')['username'],'test');self.assertEqual(API(self.url,None).authenticate('password',username='test',password='pw')['username'],'test')
    def test_migrate(self):
        for e in self.d['series']:app.STATE['matches'][e['key']]=app.match_entry(self.api,e)
        e=next(e for e in self.d['series'] if e['title']=='Example C');m=app.STATE['matches'][e['key']];self.assertEqual(m['status'],'title match — review');self.assertIsNone(m['selected']);m['selected']=app.get_series(self.api,20)
        selection={c['name']:c['entry_keys'] for c in self.d['collections']};p=app.make_plan(selection);self.assertEqual(Fake.writes,0);self.assertEqual(sum(len(c['add']) for c in p['collections']),3)
        r=app.apply_plan(p);self.assertEqual(r['status'],'partial');self.assertEqual(Fake.writes,2);self.assertEqual(sum(map(len,Fake.members.values())),3)
        p2=app.make_plan(selection);self.assertEqual(sum(len(c['add']) for c in p2['collections']),0);app.apply_plan(p2);self.assertEqual(Fake.writes,2)
    def test_drift(self):
        e=self.d['series'][0];app.STATE['matches'][e['key']]=app.match_entry(self.api,e);p=app.make_plan({c['name']:c['entry_keys'] for c in self.d['collections']});Fake.cols[1]={'id':1,'title':'Reading','source':0};Fake.members[1]=set();
        with self.assertRaises(ValueError):app.apply_plan(p)
        self.assertEqual(Fake.writes,0)
if __name__=='__main__':unittest.main()
