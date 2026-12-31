"""Public catalogue readers. Never interpolate a user label into a request."""

import hashlib, html, http.client, json, re, time
from pathlib import Path
from urllib.parse import urlsplit

LIMIT = 8_000_000
ROMAN = 'I II III IV V VI VII VIII IX X XI XII XIII XIV'.lower().split()
PIN = {
    'SH04': ('00829574.4.emory.edu', '4d0bdb9ecaf23ae9ca5c385d11b30c792d0a667ea644a464f880371898ea7838'),
    'SH05': ('00829574.5.emory.edu', '537b9f5af5a09abbe6c263e8dad45c938237e87ef7c73b9daf94eccb8e894c65'),
    'SH06': ('00829574.6.emory.edu', 'd8bb7903cc3e4d5fed9b7b8a1c1f407d88a56d5342f3c3d9e882f55ad423c19d'),
    'SH07': ('00829574.7.emory.edu', 'd7ba7f61b12bed6f8d49c1bbd82c7f8910782f21581e26ee719a417c0fef357c'),
    'SH08': ('00829574.8.emory.edu', 'cb4e6d1c6ddbdaed90aee6f3be875c56a5cd7fbf039b284ae197d66a9452cb9f'),
    'SH10': ('00829574.10.emory.edu', 'd3d27340ea4a33215fcf6f0e848f9854a0d4bea7d68b00919644a1237d115971'),
    'SH11': ('00829574.11.emory.edu', '68e08a06bb67e42fac87be7c8eb82ffbd2f5e1821d9a00d501f94ff4bcbc6115'),
    'SH12': ('00829574.12.emory.edu', '582821d28567ea94df846d265f79edcc1c817e29cefd1c5041c90f4dd4d34b72'),
    'SH03': ('newschaffherzog29haucgoog', '672b7c5de85ea634d7ccca890a7745b1d25f8369f383fff8a33684d16891f35a'),
    'ANF10': ('antenicenefather10robe', '2219117b0ed334797d2e1b60a5ffd7ce1f9b400e27510e8882980a6a3358caba'),
    'CR3': ('bibliothecasymbo030scha', '172030f23b96e9c23731b755ca94b71252b1e69400ee22cf611ede58e4c29244'),
    'LOF43': ('commentaryongosp01cyri', 'af5320ced8ca4b65ab29f5a61119e29c08641c2092bc584ad480f3cff0efa827'),
}


def get(host, path, limit, cancel, redirects=2, deadline=None):
    deadline = deadline or time.monotonic() + 30
    if cancel and cancel.is_set():
        raise TimeoutError()
    conn = http.client.HTTPSConnection(host, timeout=10)
    try:
        conn.request('GET', path, headers={'User-Agent': 'ScanToText/1.4.6 (public book lookup)'})
        r = conn.getresponse()
        if redirects and (host.endswith('.archive.org') or host == 'archive.org'):
            if r.status in (301, 302, 303, 307, 308):
                u = urlsplit(r.getheader('Location', ''))
                if (
                    u.scheme != 'https'
                    or not re.fullmatch(r'[a-z0-9.-]+\.archive\.org', u.netloc)
                    or not u.path.endswith('/' + path.split('/')[-1])
                    or u.query
                ):
                    raise ValueError()
                return get(u.netloc, u.path, limit, cancel, redirects - 1, deadline)
        if r.status != 200:
            raise OSError()
        data = bytearray()
        while len(data) <= limit:
            if time.monotonic() > deadline or cancel and cancel.is_set():
                raise TimeoutError()
            chunk = r.read1(65536)
            if not chunk:
                return bytes(data)
            data.extend(chunk)
        raise ValueError()
    finally:
        conn.close()


def volume(label):
    m = re.search(r'\bvol(?:ume)?\.?\s*(\d{1,3}|[ivx]+)\b', label.lower().replace('_', ' '))
    if not m:
        return None
    return int(m[1]) if m[1].isdigit() else ROMAN.index(m[1]) + 1 if m[1] in ROMAN else -1


def terms(s):
    return set(re.findall(r'[^\W_]{3,}', s.casefold())) - set(
        'and for the with volume vol pdf scan text ocr part'.split()
    )


def similar(q, title, v):
    t = terms(title)
    return (not v or volume(title) in (None, v)) and len(t & q) >= max(2, 0.6 * min(len(t), len(q)))


def archive(q, v, cancel):
    key = None
    if {'schaff', 'herzog'} <= q and v:
        key = f'SH{v:02}'
    elif {'creeds', 'christendom'} <= q and v == 3:
        key = 'CR3'
    elif {'ante', 'nicene', 'fathers'} <= q and v == 10:
        key = 'ANF10'
    elif {'cyril', 'john', 'commentary'} <= q and v in (None, 1, 43):
        key = 'LOF43'
    if key not in PIN:
        return {}, 'no pinned edition'
    ident, digest = PIN[key]
    data = json.loads(get('archive.org', '/metadata/' + ident, 2_000_000, cancel))
    m = data['metadata']
    if (
        m['identifier'] != ident
        or any(
            str(m.get(k, 'false')).lower() not in ('false', '0')
            for k in ('access-restricted-item', 'private', 'is_dark')
        )
        or data.get('is_dark')
        or not re.fullmatch(r'1[89]\d\d', str(m.get('date')))
        or int(m['date']) > 1930
    ):
        return {}, 'rights or access not confirmed'
    for f in data['files']:
        name = f.get('name', '')
        if re.fullmatch(r'[\w.-]+_djvu\.txt', name) and not f.get('private') and int(f['size']) <= LIMIT:
            raw = get('archive.org', f'/download/{ident}/{name}', LIMIT, cancel)
            if hashlib.sha256(raw).hexdigest() == digest:
                return {'https://archive.org/details/' + ident: raw.decode('utf-8-sig')}, 'public OCR candidate'
    return {}, 'no verified public file'


def ccel(q, v, cancel):
    data = get('ccel.org', '/ccel/schaff', 2_000_000, cancel).decode()
    hits = []
    for code, title in re.findall(r'href="https://ccel.org/ccel/schaff/([a-z0-9]+)/\1">\s*([^<]+)</a>', data):
        if code.startswith('encyc') or code == 'anf10':
            continue  # image placeholders
        if similar(q, html.unescape(title.split(', Volume')[0]), v) and (not v or volume(title) == v):
            hits.append((len(terms(title) & q), code))
    for _, code in sorted(hits, reverse=True)[:2]:
        path = f'/ccel/s/schaff/{code}/cache/{code}.txt'
        body = get('ccel.org', path, LIMIT, cancel).decode('utf-8-sig')
        header = body[:2000]
        if (
            re.search(r'(?m)^\s*Rights:\s*Public Domain\s*$', header)
            and 'Images Only' not in header
            and len(body) > 4000
            and body.count('Image of page ') < 10
        ):
            return {'https://ccel.org' + path: body}, 'public text candidate'
    return {}, 'no usable public text'


def leads(q, v, cancel, name):
    if name == 'New Advent':
        raw = get('www.newadvent.org', '/fathers/', 2_000_000, cancel).decode(errors='replace')
        titles = re.findall(r'href="../fathers/\d+\.htm">([^<]+)</a>', raw)
    else:
        raw = get('en.wikisource.org', '/wiki/Category:Christianity', 2_000_000, cancel).decode()
        titles = re.findall(r'href="/wiki/[^":]+" title="([^"]+)"', raw)
        titles += ['Ante-Nicene Fathers', 'Confessions (Augustine)']
    if not titles:
        raise ValueError()
    hits = {html.unescape(t) for t in titles if similar(q, html.unescape(t), v)}
    return {}, str(len(hits)) + ' title leads only' + example(hits, q)


def example(hits, q):
    if not hits:
        return ''
    title = min(hits, key=lambda t: (len(terms(t) ^ q), t))
    return ' (' + re.sub(r'[^\w ,.:()-]', ' ', title[:100]) + ')'


def bibliography(q, v, cancel):
    path = Path.home() / '.local/share/scan-to-text/bibliography.jsonl'
    if not path.is_file():
        return {}, 'not installed'
    if path.stat().st_size > 32_000_000:
        raise ValueError()
    counts = {'libgen': 0, 'zlibrary': 0}
    hits = set()
    with path.open(encoding='utf8') as stream:
        for line in stream:
            if cancel and cancel.is_set():
                raise TimeoutError()
            source, title, authors, year, lang = json.loads(line)
            if source in counts and similar(q, title, v):
                counts[source] += 1
                hits.add(title)
    return {}, 'LibGen %d, Z-Library %d metadata leads only' % (counts['libgen'], counts['zlibrary']) + example(hits, q)


def expand(label, cancel=None):
    q, v = terms(label[:500]), volume(label[:500])
    books, notes = {}, []
    if len(q) < 2:
        return {}, 'Insufficient title terms.'
    for name, fn in [
        ('Internet Archive', archive),
        ('CCEL', ccel),
        ('Wikisource', leads),
        ('New Advent', leads),
        ('Local index', bibliography),
    ]:
        if cancel and cancel.is_set():
            break
        try:
            found, status = fn(q, v, cancel, name) if fn is leads else fn(q, v, cancel)
            books.update(found)
        except Exception:
            status = 'unavailable'
        notes.append(name + ': ' + status)
    return dict(sorted(books.items(), key=lambda pair: 'archive.org' in pair[0])), '; '.join(notes)
