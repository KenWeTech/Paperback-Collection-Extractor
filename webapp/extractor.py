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
