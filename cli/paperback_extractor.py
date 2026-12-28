import io, json, zipfile, unicodedata

SCHEMA = 'paperback-collections/v1'
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBER = 32 * 1024 * 1024

def norm(s):
    return unicodedata.normalize('NFKC', s).casefold().strip()

def extract(raw):
    if len(raw) > MAX_ARCHIVE:
        raise ValueError('Archive exceeds 64 MiB.')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        versions = [v for v in (4, 5) if f'__LIBRARY_MANGA_V{v}' in z.namelist()]
        if len(versions) != 1:
            raise ValueError('Unsupported or mixed backup: expected one V4 or V5 library table.')
        version = versions[0]
        names = [f'__{name}_V{version}' for name in ('LIBRARY_MANGA', 'SOURCE_MANGA', 'MANGA_INFO')]
        if version == 5:
            names.append('__LIBRARY_TAB_V5')
            if '__MANAGED_COLLECTION_SNAPSHOT_V5' in z.namelist():
                names.append('__MANAGED_COLLECTION_SNAPSHOT_V5')
        tables = []
        for name in names:
            if z.namelist().count(name) != 1:
                raise ValueError('Unsupported backup: missing or duplicate ' + name)
            if z.getinfo(name).file_size > MAX_MEMBER:
                raise ValueError('Backup table exceeds 32 MiB: ' + name)
            with z.open(name) as f:
                b = f.read(MAX_MEMBER + 1)
            if len(b) > MAX_MEMBER:
                raise ValueError('Backup table exceeds size limit.')
            table = json.loads(b)
            if not isinstance(table, dict):
                raise ValueError('Unsupported table shape: ' + name)
            tables.append(table)
    library, sources, info = tables[:3]
    entries, collections, warnings = [], {}, []
    tab_table = tables[3] if version == 5 else {}
    if version == 5 and len(tables) > 4 and tables[4]:
        warnings.append('Managed collection snapshots are not imported; only library tab definitions and explicit memberships are recovered.')

    def register(tab):
        if not isinstance(tab, dict):
            raise ValueError('Unsupported library tab shape.')
        name = tab.get('name')
        if not isinstance(name, str) or not name.strip():
            return None
        n = norm(name)
        if n not in collections:
            collections[n] = {'name': name.strip(), 'order': tab.get('sortOrder', 0)}
        return n

    for tab in tab_table.values():
        register(tab)
    for k, row in library.items():
        tabs = row.get('libraryTabs', [])
        if not isinstance(tabs, list):
            raise ValueError('Unsupported libraryTabs shape.')
        names = []
        for tab in tabs:
            if not isinstance(tab, dict):
                raise ValueError('Unsupported library tab reference.')
            n = register(tab_table.get(tab.get('id'), tab))
            if n is not None and n not in names:
                names.append(n)
        if version == 5:
            refs = row.get('attachedSources', [])
            if not isinstance(refs, list):
                raise ValueError('Unsupported attachedSources shape.')
        else:
            refs = [row.get('primarySource')] + (row.get('secondarySources') or []) + (row.get('trackedSources') or [])
        primary = next((ref for ref in refs if isinstance(ref, dict)), {}) if version == 5 else (row.get('primarySource') or {})
        source = sources.get(primary.get('id'), {})
        titles, source_ids = [], []
        for ref in refs:
            if not isinstance(ref, dict): continue
            src = sources.get(ref.get('id'), {})
            meta = info.get((src.get('mangaInfo') or {}).get('id'), {})
            raw_titles = [meta.get('primaryTitle')] + (meta.get('secondaryTitles') or []) if version == 5 else meta.get('titles', [])
            for title in raw_titles:
                if isinstance(title, str) and title.strip() and title.strip() not in titles:
                    titles.append(title.strip())

            sid = src.get('sourceId')
            mid = src.get('mangaId')
            if isinstance(sid, str) and sid.casefold() in ('kavya', 'kavita') and str(mid).isdigit() and 0 < int(mid) <= 2147483647:
                if int(mid) not in source_ids: source_ids.append(int(mid))
        if not titles:
            warnings.append('A library entry has no recoverable title; kept as unresolved.')
        entries.append({'key': str(len(entries)+1), 'title': titles[0] if titles else '(Unknown title)', 'titles': titles, 'kavita_ids': source_ids, 'source': source.get('sourceId') if isinstance(source.get('sourceId'), str) else 'Unknown', 'collections': [collections[n]['name'] for n in names]})
    ordered = sorted(collections, key=lambda k: (collections[k]['order'] if isinstance(collections[k]['order'], (int,float)) else 0, k))
    entries.sort(key=lambda e: (norm(e['title']), e['key']))
    return {'schema': SCHEMA, 'series': entries, 'collections': [{'name': collections[k]['name'], 'entry_keys': [e['key'] for e in entries if collections[k]['name'] in e['collections']]} for k in ordered], 'warnings': warnings}

import json
import unicodedata
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def norm(value):
    return unicodedata.normalize('NFKC', value or '').casefold().strip()


class API:
    def __init__(self, base, key, timeout=30, use_proxy=False):
        base = base.strip().rstrip('/')
        u = urllib.parse.urlsplit(base)
        if u.scheme not in ('https', 'http') or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError('Use a full HTTP(S) Kavita base URL without credentials, query or fragment.')
        self.base = base
        self.headers = {'Accept': 'application/json',
                        'User-Agent': 'Paperback-Collection-Migrator/1.0'}
        if key:
            self.headers['x-api-key'] = key
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler() if use_proxy else urllib.request.ProxyHandler({}),
            NoRedirect())

    def call(self, route, query=None, payload=None):
        url = self.base + '/api/' + route
        if query:
            url += '?' + urllib.parse.urlencode(query)
        headers = dict(self.headers)
        body = None
        if payload is not None:
            body = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw.strip() and 'json' in resp.headers.get('Content-Type', '').lower() else None
        except urllib.error.HTTPError as e:
            e.migration_endpoint = f'{req.get_method()} {self.base}/api/{route}'
            raise
        except (OSError, urllib.error.URLError) as e:
            raise OSError(f'{req.get_method()} {self.base}/api/{route}: {e}') from e

    def login(self, key=None, username=None, password=None):


        self.headers.pop('x-api-key', None)
        self.headers.pop('Authorization', None)
        result = self.call('Account/login', payload={
            'username': username or 'Paperback Migration',
            'password': password if password is not None else '',
            'apiKey': key or None})
        if not isinstance(result, dict) or not isinstance(result.get('token'), str) or not result['token']:
            raise ValueError('Login did not return a JWT token. Check Kavita URL and authentication.')
        self.headers['Authorization'] = 'Bearer ' + result['token']


    def authenticate(self, mode, key=None, username=None, password=None):
        if mode == 'auto':
            self.headers['x-api-key'] = key
            try:
                self.collections()
            except urllib.error.HTTPError as e:
                if e.code not in (401, 403):
                    raise
                e.close()
            else:
                return self.identity()
        self.login(key=key, username=username, password=password)
        self.collections()
        return self.identity()

    def identity(self):
        a = self.call('Account')
        if not isinstance(a, dict) or not a.get('username'):
            raise ValueError('Could not verify Kavita account identity.')
        return {'username': a['username'], 'version': a.get('kavitaVersion', 'unknown')}

    def collections(self):
        result = self.call('Collection', {'ownedOnly': 'true'})
        if not isinstance(result, list):
            raise ValueError('Collection API did not return a list. Check URL and authentication.')
        return result

    def collection_ids(self, cid):
        ids = set()
        page = 1
        while True:
            batch = self.call('Series/series-by-collection', {'collectionId': cid, 'PageNumber': page, 'PageSize': 100})
            if not isinstance(batch, list):
                raise ValueError('Collection membership API returned an unexpected response.')
            current = {int(item['id']) for item in batch}
            if current & ids:
                raise ValueError('Collection pagination repeated entries; stopping safely.')
            ids.update(current)
            if len(batch) < 100:
                return ids
            page += 1


def find_collection(existing, name):
    matches = [c for c in existing if norm(c.get('title')) == norm(name)]
    if len(matches) > 1:
        raise ValueError('Multiple owned collections match ' + name)
    if matches and matches[0].get('source', 0) not in (0, None):
        raise ValueError('Collection is externally managed: ' + name)
    return matches[0] if matches else None



import argparse, csv, getpass, secrets, sys
from pathlib import Path

STATE = {'data': None, 'api': None, 'account': None, 'matches': {}}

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

def load_data(path):
    with path.open('rb') as f:
        raw = f.read(MAX_ARCHIVE+1)
    if len(raw)>MAX_ARCHIVE:
        raise ValueError('Input exceeds 64 MiB.')
    if path.suffix.lower() != '.json':
        return extract(raw)
    obj=json.loads(raw)
    if not isinstance(obj,dict) or not isinstance(obj.get('series'),list) or not isinstance(obj.get('collections'),list):
        raise ValueError('Invalid collections JSON.')
    legacy=obj.get('schema') is None
    if not legacy and obj.get('schema')!=SCHEMA:
        raise ValueError('Unsupported collections schema.')
    entries={}
    for e in obj['series']:
        k=str(e['series_id'] if legacy else e['key'])
        if k in entries or not isinstance(e['title'],str):
            raise ValueError('Duplicate key or invalid title in JSON.')
        titles=e.get('titles') or [e['title']]
        hints=[e['series_id']] if legacy else e.get('kavita_ids',[])
        if not isinstance(titles,list) or any(not isinstance(t,str) for t in titles) or not isinstance(hints,list) or any(type(i) is not int or not 0<i<=2147483647 for i in hints):
            raise ValueError('Invalid title or ID list in JSON.')
        entries[k]={'key':k,'title':e['title'],'titles':list(dict.fromkeys([e['title']]+titles)),'kavita_ids':list(dict.fromkeys(hints)),'source':'Kavita' if legacy else str(e.get('source','Unknown')),'collections':[]}
    collections=[]; names=set()
    for c in obj['collections']:
        name=c['name']
        if not isinstance(name,str) or not name.strip() or norm(name) in names:
            raise ValueError('Invalid or duplicate collection name.')
        names.add(norm(name))
        keys=c['series_ids'] if legacy else c['entry_keys']
        if not isinstance(keys,list):
            raise ValueError('Invalid collection membership list.')
        keys=list(dict.fromkeys(str(k) for k in keys))
        for k in keys:
            if k not in entries: raise ValueError('Collection refers to unknown series '+k)
            entries[k]['collections'].append(name)
        collections.append({'name':name,'entry_keys':keys})
    return {'schema':SCHEMA,'series':list(entries.values()),'collections':collections,'warnings':[]}


def select_data(data, names, excluded):
    wanted={norm(n) for n in names}; available={norm(c['name']) for c in data['collections']}
    if wanted-available: raise ValueError('Unknown collections: '+', '.join(sorted(wanted-available)))
    by_key={e['key']:e for e in data['series']}
    unknown=set(excluded)-set(by_key)
    if unknown: raise ValueError('Unknown excluded entry keys: '+', '.join(sorted(unknown)))
    cs=[{'name':c['name'],'entry_keys':[k for k in c['entry_keys'] if k not in excluded]} for c in data['collections'] if not wanted or norm(c['name']) in wanted]
    originally_empty={c['name'] for c in data['collections'] if not c['entry_keys']}
    cs=[c for c in cs if c['entry_keys'] or c['name'] in originally_empty]
    keys=dict.fromkeys(k for c in cs for k in c['entry_keys'])
    return {'schema':SCHEMA,'series':[dict(by_key[k],collections=[c['name'] for c in cs if k in c['entry_keys']]) for k in keys],'collections':cs}


def csv_safe(value):
    value=str(value)
    if value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')): return "'"+value
    return value


def export_data(data, dest):
    dest.mkdir(parents=True,exist_ok=True)
    paths=[dest/('paperback_collections.'+ext) for ext in ('json','txt','csv')]
    if any(p.exists() for p in paths): raise ValueError('Export files already exist. Choose an empty output directory.')
    entries={e['key']:e for e in data['series']}
    with paths[0].open('x',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')
    with paths[1].open('x',encoding='utf-8') as f:
        for c in data['collections']:
            f.write(f"{c['name']} ({len(c['entry_keys'])})\n")
            for k in c['entry_keys']: f.write('- '+entries[k]['title']+'\n')
            f.write('\n')
    with paths[2].open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['collection','title','source','kavita_ids','entry_key','alternate_titles'])
        for c in data['collections']:
            if not c['entry_keys']: w.writerow([csv_safe(c['name']), '', '', '', '', ''])
            for k in c['entry_keys']:
                e=entries[k];w.writerow(map(csv_safe,[c['name'],e['title'],e['source'],';'.join(map(str,e['kavita_ids'])),k,' | '.join(e['titles'])]))
    for p in paths: print('Exported:',p)


def resolve_entry(api,e,m):
    print(f"\n[{e['key']}] {e['title']} — {m['status']}")
    candidates=m['candidates']
    while True:
        for c in candidates: print(f"  ID {c['id']}: {c['name']} ({c['library'] or 'library '+str(c['library_id'])})")
        answer=input('Enter destination ID, /search title, or Enter to skip: ').strip()
        if not answer: return None
        if answer.startswith('/'):
            candidates=search(api,answer[1:]);continue
        if not answer.isdecimal() or int(answer)<=0: print('Invalid ID.');continue
        live=get_series(api,int(answer))
        if not live: print('Series unavailable.');continue
        if input(f"Confirm {live['name']} (ID {live['id']})? [y/N] ").strip().lower()=='y': return live


def main():
    p=argparse.ArgumentParser(description='Extract Paperback collections and optionally migrate to Kavita. Preview by default.')
    p.add_argument('input',type=Path,help='.pas4 or .pas5 backup, or collections JSON')
    p.add_argument('--list',action='store_true',help='List collection memberships and entry keys')
    p.add_argument('--export',type=Path,metavar='DIR',help='Export TXT, CSV and JSON into a new or empty directory')
    p.add_argument('--collection',action='append',default=[],help='Select a collection by name; repeat to select more')
    p.add_argument('--exclude-entry',action='append',default=[],help='Skip an entry key from all selected collections; repeat as needed')
    p.add_argument('--migrate',action='store_true',help='Connect and preview migration')
    p.add_argument('--apply',action='store_true',help='Preview and apply after confirmation')
    p.add_argument('--url',help='Kavita base URL')
    p.add_argument('--auth',choices=['auto','key-login','password'],default='auto')
    p.add_argument('--resolve',action='store_true',help='Interactively review unmatched series')
    p.add_argument('--report',type=Path,help='Save migration results JSON after apply')
    p.add_argument('--timeout',type=int,default=30)
    p.add_argument('--use-proxy',action='store_true')
    a=p.parse_args()
    if a.timeout<=0: p.error('--timeout must be positive')
    if a.report and not a.apply: p.error('--report requires --apply')
    if a.report and a.report.exists(): p.error('--report file already exists')
    recovered=load_data(a.input)
    for warning in recovered.get('warnings', []): print('Warning:', warning)
    data=select_data(recovered,a.collection,a.exclude_entry)
    print(f"{len(data['collections'])} collections; {len(data['series'])} entries; {sum(len(c['entry_keys']) for c in data['collections'])} memberships")
    entries={e['key']:e for e in data['series']}
    for c in data['collections']:
        print(f"{c['name']}: {len(c['entry_keys'])}")
        if a.list:
            for k in c['entry_keys']: print(f"  [{k}] {entries[k]['title']}")
    if a.export: export_data(data,a.export)
    if not (a.migrate or a.apply): return 0
    if not data['series']: raise ValueError('No memberships selected.')
    url=a.url or input('Kavita base URL: ').strip()
    if urllib.parse.urlsplit(url).scheme=='http' and input('HTTP sends credentials unencrypted. Continue on trusted network? [y/N] ').strip().lower()!='y': return 1
    api=API(url,None,timeout=a.timeout,use_proxy=a.use_proxy)
    if a.auth=='password':
        user=input('Kavita username: ').strip(); password=getpass.getpass('Kavita password: ')
        if not user or not password: raise ValueError('Username and password required.')
        account=api.authenticate(a.auth,username=user,password=password)
    else:
        key=getpass.getpass('Kavita Auth/API Key: ').strip()
        if not key or any(c.isspace() for c in key) or '://' in key: raise ValueError('Enter only your Auth/API Key.')
        account=api.authenticate(a.auth,key=key)
    print(f"Connected: {account['username']} (Kavita {account['version']})")
    STATE.update(data=data,api=api,account=account,matches={})
    for e in data['series']:
        m=match_entry(api,e)
        if not m['selected'] and a.resolve:
            live=resolve_entry(api,e,m)
            if live: m.update(selected=live,status='manually confirmed')
        STATE['matches'][e['key']]=m
        print(f"[{e['key']}] {e['title']}: {m['status']}"+(f" (ID {m['selected']['id']})" if m['selected'] else ' — skipped'))
    plan=make_plan({c['name']:c['entry_keys'] for c in data['collections']})
    print('\nMigration preview:')
    for c in plan['collections']:
        if c.get('blocked'): print(f"{c['name']}: blocked — {c['blocked']}")
        else: print(f"{c['name']}: {'merge' if c['id'] else 'create'}, {len(c['add'])} to add, {c['already']} already present, {len(c['skipped'])} skipped")
    if not a.apply:
        print('Preview only. No collections changed. Run with --apply to import.');return 0
    if any(c.get('blocked') or c['skipped'] for c in plan['collections']): print('Unresolved entries and blocked collections will be skipped. Review the preview.')
    if input('Type IMPORT to apply verified changes: ').strip()!='IMPORT': print('Cancelled. No writes made.');return 1
    report=apply_plan(plan)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if a.report:
        with a.report.open('x',encoding='utf-8') as f: json.dump(report,f,ensure_ascii=False,indent=2);f.write('\n')
    return 0 if report['status']=='complete' else 2


if __name__=='__main__':
    try: sys.exit(main())
    except (KeyboardInterrupt,EOFError): print('\nCancelled.',file=sys.stderr);sys.exit(1)
    except Exception as e: print('Migration stopped: '+error_text(e),file=sys.stderr);sys.exit(1)
