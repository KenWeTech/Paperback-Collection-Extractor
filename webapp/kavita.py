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


