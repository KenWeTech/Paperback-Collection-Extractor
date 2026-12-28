import argparse, json, secrets, threading, webbrowser, urllib.error, urllib.parse, zipfile, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from extractor import extract, MAX_ARCHIVE, norm
from kavita import API, find_collection

ROOT = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(32)
STATE = {'data': None, 'api': None, 'account': None, 'matches': {}, 'plan': None, 'report': None}
LOCK = threading.Lock()

def public_candidate(x):
    return {'id': x.get('id', x.get('seriesId')), 'name': x.get('name') or x.get('originalName') or '(Unnamed)', 'library': x.get('libraryName') or '', 'library_id': x.get('libraryId'), 'names': [x[k] for k in ('name','originalName','localizedName') if isinstance(x.get(k), str) and x[k]]}

def get_series(api, sid):
    try: result = api.call('Series/'+str(sid))
    except urllib.error.HTTPError as e:
        if e.code in (403,404): return None
        raise
    if isinstance(result, dict) and result.get('id') == sid: return public_candidate(result)
    return None

def search(api, q):
    if not isinstance(q,str) or not q.strip() or len(q)>500: raise ValueError('Enter a search title (1–500 characters).')
    result = api.call('Search/search', {'queryString':q.strip(), 'includeChapterAndFiles':'false'})
    if not isinstance(result,dict) or 'series' not in result or not isinstance(result.get('series'), (list,type(None))): raise ValueError('Unexpected Kavita search response.')
    return [public_candidate(x) for x in (result.get('series') or []) if isinstance(x,dict) and type(x.get('seriesId',x.get('id'))) is int]

def match_entry(api,e):
    wanted = {norm(x) for x in e['titles']}
    direct = [x for sid in e['kavita_ids'] if (x:=get_series(api,sid)) is not None and wanted.intersection(map(norm,x['names']))]

    if len(direct)==1: return {'status':'verified ID','selected':direct[0],'candidates':direct}
    if len(direct)>1: return {'status':'ambiguous','selected':None,'candidates':direct}
    candidates = {}
    for title in e['titles'][:5]:
        for c in search(api,title): candidates[c['id']]=c
    exact = [c for c in candidates.values() if wanted.intersection(map(norm,c['names']))]

    return {'status':'title match — review' if len(exact)==1 else 'ambiguous' if len(exact)>1 else 'unmatched','selected':None,'candidates':(exact + [c for c in candidates.values() if c not in exact])[:100]}

def api_required():
    if not STATE['api']: raise ValueError('Connect to Kavita first.')
    return STATE['api']

def make_plan(selection):
    api = api_required(); data=STATE['data']
    if not data or not isinstance(selection,dict): raise ValueError('Load a backup and select collections.')
    existing=api.collections(); plan=[]; selected_map={}
    for c in data['collections']:
        name=c['name']; keys=selection.get(name,[])
        if not isinstance(keys,list) or not set(keys).issubset(c['entry_keys']): raise ValueError('Invalid membership selection.')
        if not keys: continue
        ids=set(); skipped=[]
        for k in dict.fromkeys(keys):
            e=next(x for x in data['series'] if x['key']==k)
            m=STATE['matches'].get(k,{}).get('selected')
            if m: ids.add(m['id']); selected_map[k]=m
            else: skipped.append({'key':k,'title':e['title']})
        try:
            live=find_collection(existing,name); cid=int(live['id']) if live else 0
            before=api.collection_ids(cid) if cid else set()
            plan.append({'name':name,'id':cid,'add':sorted(ids-before),'already':len(ids&before),'before':sorted(before),'skipped':skipped,'mapped_count':len(ids),'selected_count':len(set(keys))})
        except ValueError as e:
            plan.append({'name':name,'blocked':str(e),'add':[],'already':0,'skipped':skipped})
    if not plan: raise ValueError('Select at least one membership.')
    return {'id':secrets.token_urlsafe(20),'account':STATE['account'],'collections':plan,'mapped':selected_map,'selection':selection}

def apply_plan(plan):
    api=api_required(); report={'account':STATE['account'],'collections':[],'status':'complete'}

    fresh=make_plan(plan['selection'])
    if fresh['collections']!=plan['collections'] or fresh['account']!=plan['account'] or api.identity()!=plan['account']:
        raise ValueError('Destination changed since preview. Preview again; no writes made.')
    for m in plan['mapped'].values():
        live=get_series(api,m['id'])
        if not live or not set(map(norm,m['names'])).intersection(map(norm,live['names'])):
            raise ValueError('A matched series changed. Match and preview again; no writes made.')
    for p in plan['collections']:
        r={'name':p['name'],'requested_ids':p['add'],'already':p['already'],'skipped':p['skipped']}; report['collections'].append(r)
        if p['skipped']: report['status']='partial'
        if p.get('blocked'): r.update(status='blocked',error=p['blocked']); report['status']='partial'; continue
        if not p['add']: r['status']='no additions'; continue
        try:
            api.call('Collection/update-for-series',payload={'collectionTagId':p['id'],'collectionTagTitle':p['name'],'seriesIds':p['add']})
            live=find_collection(api.collections(),p['name'])
            after=api.collection_ids(int(live['id'])) if live else set()
            if not (set(p['add'])|set(p['before'])).issubset(after): raise ValueError('Post-write verification failed; refresh Kavita before retrying.')
            r.update(status='verified',added=len(p['add']))
        except Exception as e:
            r.update(status='failed or uncertain',error=error_text(e)); report['status']='partial'
            break
    if len(report['collections'])<len(plan['collections']):
        report['collections'] += [{'name':p['name'],'status':'not attempted'} for p in plan['collections'][len(report['collections']):]]
    return report

def error_text(e):
    if isinstance(e,urllib.error.HTTPError): return f'HTTP {e.code} at {getattr(e,"migration_endpoint","Kavita API")}; server: {e.headers.get("Server","unknown")}. Check URL, credentials, permissions or API version.'
    if isinstance(e,(ValueError,OSError,zipfile.BadZipFile)): return str(e)
    return 'Unexpected data or API response ('+type(e).__name__+').'

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def reply(self,status,body,kind='application/json; charset=utf-8'):
        if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"); self.end_headers(); self.wfile.write(body)
    def local(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
    def do_GET(self):
        if not self.local(): return self.reply(403,{'error':'Local access only.'})
        if self.path=='/': return self.reply(200,(ROOT/'index.html').read_text().replace('__TOKEN__',TOKEN).encode(),'text/html; charset=utf-8')
        if self.path in ('/ui.js','/style.css'): return self.reply(200,(ROOT/self.path[1:]).read_bytes(),'text/javascript; charset=utf-8' if self.path.endswith('.js') else 'text/css; charset=utf-8')
        return self.reply(404,{'error':'Not found'})
    def do_POST(self):
        if not self.local() or self.headers.get('X-Local-Token')!=TOKEN or self.headers.get('Origin') not in (None,'http://'+self.headers.get('Host','')): return self.reply(403,{'error':'Local session validation failed.'})
        if not LOCK.acquire(blocking=False): return self.reply(409,{'error':'Another operation is running.'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<=n<=MAX_ARCHIVE: raise ValueError('Request exceeds size limit.')
            raw=self.rfile.read(n); route=self.path
            b=json.loads(raw) if route!='/api/extract' else None
            if route=='/api/extract':
                data=extract(raw); STATE.update(data=data,matches={},plan=None,report=None); out=data
            elif route=='/api/connect':
                STATE.update(api=None,account=None,matches={},plan=None,report=None)
                url=b['url'].strip().rstrip('/'); mode=b['mode']; key=b.get('key','').strip(); user=b.get('username','').strip(); pw=b.get('password','')
                if mode not in ('auto','key-login','password'): raise ValueError('Invalid login mode.')
                if urllib.parse.urlsplit(url).scheme=='http' and not b.get('allow_http'): raise ValueError('Confirm trusted-network HTTP before connecting.')
                if mode=='password' and (not user or not pw): raise ValueError('Username and password required.')
                if mode!='password' and (not key or any(x.isspace() for x in key) or '://' in key): raise ValueError('Enter only your Auth/API Key.')
                api=API(url,None); account=api.authenticate(mode,key if mode!='password' else None,user if mode=='password' else None,pw if mode=='password' else None)
                STATE.update(api=api,account=account); out=account
            elif route=='/api/disconnect':
                STATE.update(api=None,account=None,matches={},plan=None,report=None); out={'ok':True}
            elif route=='/api/match':
                api=api_required(); data=STATE['data']; STATE['plan']=None
                if not data: raise ValueError('Load backup first.')
                e=next((x for x in data['series'] if x['key']==b['key']),None)
                if not e: raise ValueError('Unknown entry.')
                out=match_entry(api,e); STATE['matches'][e['key']]=out
            elif route=='/api/search': out=search(api_required(),b['query'])
            elif route=='/api/inspect':
                sid=b['id']
                if type(sid) is not int or sid<=0: raise ValueError('Enter a positive numeric series ID.')
                out=get_series(api_required(),sid)
            elif route=='/api/resolve':
                api=api_required(); k=b['key']; sid=b.get('id')
                if not STATE['data'] or k not in {e['key'] for e in STATE['data']['series']}: raise ValueError('Unknown entry.')
                if sid is not None and (type(sid) is not int or sid<=0): raise ValueError('Invalid series ID.')
                live=get_series(api,sid) if sid is not None else None
                if sid is not None and not live: raise ValueError('Series unavailable.')
                out={'status':'manually confirmed' if live else 'skipped','selected':live,'candidates':STATE['matches'].get(k,{}).get('candidates',[])}; STATE['matches'][k]=out; STATE['plan']=None
            elif route=='/api/preview':
                STATE['plan']=None; out=make_plan(b['selection']); STATE['plan']=out
            elif route=='/api/apply':
                plan=STATE['plan']; STATE['plan']=None
                if not plan or b.get('id')!=plan['id'] or b.get('confirm')!='IMPORT': raise ValueError('A current preview and IMPORT confirmation are required.')
                out=apply_plan(plan); STATE['report']=out
            else: return self.reply(404,{'error':'Not found'})
            self.reply(200,out)
        except Exception as e: self.reply(400,{'error':error_text(e)})
        finally: LOCK.release()

def main():
    p=argparse.ArgumentParser(description="Paperback Collection Extractor local web app"); p.add_argument('--port',type=int,default=8765); p.add_argument('--no-browser',action='store_true'); a=p.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler); url=f'http://127.0.0.1:{server.server_port}/'; print('Open '+url+' — Ctrl+C to stop.',flush=True)
    if not a.no_browser: threading.Timer(.3,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=='__main__': main()
