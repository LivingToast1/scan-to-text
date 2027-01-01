"""A reading model on this computer. It reads printed lines by itself; its words are then compared with the text.
The model runs in llama.cpp's server, reached through a private socket file: nothing goes over the network."""

import base64, glob, http.client, io, json, math, os, random, re, shutil, socket, subprocess, tempfile, time
import threading
from .source import ScanError

SEARCH_MODEL = 'Qwen3-1.7B-Q8_0.gguf'
SEARCH_SIZE = 1834426016
SEARCH_SHA = '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a'


def check_qwen(path):
    import hashlib

    if os.path.getsize(path) == SEARCH_SIZE:
        with open(path, 'rb') as f:
            digest = hashlib.sha256()
            for block in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() == SEARCH_SHA:
            return
    raise ScanError('Qwen3 did not pass verification. Choose the complete ' + SEARCH_MODEL + ' download.')


def install_qwen(path):
    """Copy a selected desktop file without switching or replacing the visual reader."""
    home = os.path.expanduser('~/.local/share/scan-to-text/models')
    os.makedirs(home, exist_ok=True)
    target = os.path.join(home, SEARCH_MODEL)
    if os.path.exists(target) and os.path.samefile(path, target):
        check_qwen(path)
        return target
    if os.path.getsize(path) != SEARCH_SIZE:
        raise ScanError('Choose the complete ' + SEARCH_MODEL + ' file.')
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        dest = os.path.join(tmp, SEARCH_MODEL)
        shutil.copyfile(path, dest)
        check_qwen(dest)
        os.replace(dest, target)
    return target


EXTRA = dict(
    what='Optional: book search and contextual checks',
    name=SEARCH_MODEL,
    mb=1834,
    url='https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/' + SEARCH_MODEL,
)
WANT = (
    'Choose a folder that holds a reading model for llama.cpp: the model file (.gguf) and its picture part (a .gguf file with "mmproj" in its name). '
    'Tested: GLM-OCR-Q8_0.gguf with mmproj-GLM-OCR-Q8_0.gguf, 1.4 GB together, from huggingface.co/ggml-org/GLM-OCR-GGUF.'
)
# the one tested model; the window and the Android page both show this
PAGE = 'https://huggingface.co/ggml-org/GLM-OCR-GGUF'
FILES = [
    dict(what='Model file', name='GLM-OCR-Q8_0.gguf', size=950433408),
    dict(what='Picture part', name='mmproj-GLM-OCR-Q8_0.gguf', size=484403648),
]
for _f in FILES:
    _f['url'] = PAGE + '/resolve/main/' + _f['name']
    _f['mb'] = round(_f['size'] / 1e6)
ABOUT = 'Scan to Text works without a model. With one, a second reader on this device can check the finished text. The suggested model, GLM-OCR, is free (MIT licence), takes 1.4 GB on disk and needs about 3 GB of free memory.'


def engine():
    for p in (os.environ.get('SCANTOTEXT_LLAMA'), '/app/lib/llama/llama-server', shutil.which('llama-server')):
        if p and os.path.exists(p):
            return p
    return None


def find(path):
    """folder or model file -> (model, picture part)"""
    if not path or not os.path.exists(path):
        raise ScanError('The model was not found. ' + WANT)
    d = path if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
    G = sorted(glob.glob(glob.escape(d) + '/*.gguf'))
    mm = [g for g in G if 'mmproj' in os.path.basename(g).lower()]
    from . import registry
    def text_file(g):
        k = registry.known(os.path.basename(g))
        return k and k[0]['role'] == 'text'
    M = [g for g in G if g not in mm and not text_file(g)]
    if not os.path.isdir(path):
        if path in mm or text_file(path) or not path.lower().endswith('.gguf'):
            raise ScanError(WANT)
        M = [path]
    if not M and not mm:
        raise ScanError(
            'There is no model file (.gguf) here. If a download is still running, wait until it has finished.'
        )
    if not mm:
        raise ScanError(
            'The picture part is missing. Its name begins with "mmproj". Put it together with the model file.'
        )
    if not M:
        raise ScanError('Only the picture part is here. The model file itself is missing. Put the two together.')
    if len(M) > 1:
        raise ScanError(
            'This folder holds more than one model. Keep one model and its picture part in a folder of their own.'
        )
    own = [f for f in mm if registry.known(os.path.basename(f)) and registry.pair(M[0], f)]
    for f in M + (own or mm):
        if os.path.getsize(f) < 1 or not registry.plausible(f):
            raise ScanError(
                f'{os.path.basename(f)} is not complete. Wait until the download has finished, or download it again.'
            )
    st = lambda f: set(re.split(r'[^a-z]+', os.path.basename(f).lower())) - {
        '',
        'gguf',
        'mmproj',
        'q',
        'f',
        'k',
        'm',
        's',
        'bf',
        'model',
    }
    got = own[0] if own else max(mm, key=lambda f: len(st(f) & st(M[0])))
    if not registry.pair(M[0], got):
        raise ScanError('This picture part belongs to a different model. Put the model file together with its own picture part.')
    return M[0], got


class _C(http.client.HTTPConnection):
    def __init__(s, path, t):
        super().__init__('localhost', timeout=t)
        s.path = path

    def connect(s):
        s.sock = socket.socket(socket.AF_UNIX)
        s.sock.settimeout(s.timeout)
        s.sock.connect(s.path)


class Reader:
    def __init__(s, path, cancel=None, *, search=False):
        s.p = None
        s.model, s.mm = (path, None) if search else find(path)
        s.name = os.path.splitext(os.path.basename(s.model))[0]
        e = engine()
        if not e:
            raise ScanError('The program that runs local models (llama-server from llama.cpp) is not installed.')
        from . import registry

        # the one place a model is loaded: every listed file is hashed here (once; later runs use the mark)
        state = {f: registry.status(f) for f in (s.model, s.mm) if f}
        bad = [f for f, x in state.items() if x == 'failed']
        if bad:
            raise ScanError(os.path.basename(bad[0]) + ' did not pass verification. Download it again.')
        s.listed = state[s.model] == 'verified'
        k = registry.known(os.path.basename(s.model))
        s.prompt = k[0]['prompt'] if s.listed and not search and k[0]['prompt'] else registry.GENERIC
        s.d = tempfile.mkdtemp(prefix='stt')
        s.sock = s.d + '/m.sock'
        s.log = open(s.d + '/log', 'w+')
        s.drain = None
        env = dict(os.environ)
        env['LD_LIBRARY_PATH'] = os.path.dirname(e) + ':' + env.get('LD_LIBRARY_PATH', '')
        from . import gpu

        # The processor unless the user switched the graphics card on; said outright either way, because
        # llama-server would otherwise take a card by itself. A model that fails to load on the card is
        # loaded again on the processor, and the report says which of the two did the work.
        plan = gpu.plan([s.model, s.mm])
        s.backend, s.backend_note = plan['backend'], plan['note']
        try:
            try:
                s._start(e, env, search, cancel, plan['args'])
            except ScanError as x:
                if plan['backend'] != 'gpu':
                    raise
                s._stop()
                s.backend, s.backend_note = 'cpu', 'The graphics card could not load the model: ' + str(x)[:160]
                s._start(e, env, search, cancel, gpu.plan([s.model, s.mm], want=False)['args'])
            if s.backend == 'gpu':
                state = gpu.assignment(s._startup_log(), plan['args'][1])
                if state in ('partial', 'none', 'unknown'):
                    s._stop()
                    s.backend = 'cpu'
                    s.backend_note = ('The server did not confirm graphics card use.' if state == 'unknown'
                                      else 'The server did not offload the full model.')
                    s._start(e, env, search, cancel, gpu.plan([], want=False)['args'])
        except BaseException:
            s.close()
            raise

    def _capture(s, pipe):
        # Keep at most 1 MiB of startup evidence in memory. Drain subsequent
        # output without retaining it: debug logs can include request contents.
        with pipe:
            while chunk := pipe.read1(65536):
                if not s.ready.is_set():
                    s.startup.extend(chunk)
                    del s.startup[:-1048576]

    def _startup_log(s):
        if s.drain:
            s.ready.set()
            return bytes(s.startup).decode('utf-8', 'replace')
        s.log.seek(0)
        return s.log.read()

    def _finish_drain(s):
        if s.drain:
            s.drain.join()
            s.drain = None

    def _start(s, e, env, search, cancel, device):
        from .pipeline import Cancelled

        debug = s.backend == 'gpu'
        s.p = subprocess.Popen(
            [
                e,
                '-m',
                s.model,
                *(['--jinja', '--no-warmup'] if search else ['--mmproj', s.mm]),
                '--host',
                s.sock,
                '-t',
                '2' if search else str(max(1, (os.cpu_count() or 2) // 2)),
                '-c',
                '4096',
                '-np',
                '1',
                '--no-webui',
                '--cache-ram',
                '0',
                *device,
                *(['-lv', '5'] if debug else []),
            ],
            stdout=subprocess.PIPE if debug else s.log,
            stderr=subprocess.STDOUT,
            env=env,
        )
        if debug:
            s.ready = threading.Event()
            s.startup = bytearray()
            s.drain = threading.Thread(target=s._capture, args=(s.p.stdout,), daemon=True)
            s.drain.start()
        for _ in range(1200):
            if cancel and cancel.is_set():
                raise Cancelled()
            if s.p.poll() is not None:
                if s.drain:
                    s.drain.join()
                L = [l for l in s._startup_log().split('\n') if ' E ' in l or 'rror' in l]
                raise ScanError(
                    'The model could not be loaded. '
                    + (
                        re.sub(r'^[\d. ]+E ', '', L[0])[:200]
                        if L
                        else 'The file may be damaged or of a kind this version does not know.'
                    )
                )
            try:
                if s._call('GET', '/health', t=5)[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.25)
        raise ScanError('The model took too long to load.')

    def _stop(s):
        """end the server but keep the folder, so it can be started again"""
        if s.p:
            s.p.terminate()
            try:
                s.p.wait(10)
            except subprocess.TimeoutExpired:
                s.p.kill()
                s.p.wait()
            s.p = None
        s._finish_drain()
        if os.path.exists(s.sock):
            os.remove(s.sock)
        s.log.seek(0)
        s.log.truncate()

    def _call(s, m, path, body=None, t=300):
        c = _C(s.sock, t)
        try:
            c.request(m, path, json.dumps(body) if body else None, {'Content-Type': 'application/json'})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b'{}')
        finally:
            c.close()

    def read(s, a):
        from PIL import Image

        b = io.BytesIO()
        Image.fromarray(a).save(b, 'PNG')
        u = 'data:image/png;base64,' + base64.b64encode(b.getvalue()).decode()
        try:
            st, r = s._call(
                'POST',
                '/v1/chat/completions',
                dict(
                    temperature=0,
                    max_tokens=200,
                    messages=[
                        dict(
                            role='user',
                            content=[dict(type='image_url', image_url=dict(url=u)), dict(type='text', text=s.prompt)],
                        )
                    ],
                ),
            )
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise ScanError('The model stopped answering. There may be too little memory for it.') from e
        if st != 200:
            raise ScanError('The model could not read a line: ' + str(r.get('error', {}).get('message', ''))[:200])
        return r['choices'][0]['message']['content'] or ''

    def close(s):
        if s.p and s.p.poll() is None:
            s.p.terminate()
            try:
                s.p.wait(5)
            except subprocess.TimeoutExpired:
                s.p.kill()
                s.p.wait()
        s._finish_drain()
        s.log.close()
        shutil.rmtree(s.d, ignore_errors=True)


def smaller(a, by=0.75):
    """a line at 300 instead of 400 dpi: a third less time for the model, and as many words read rightly on 295 test lines"""
    import numpy as np
    from PIL import Image

    im = Image.fromarray(a)
    return np.array(im.resize((max(1, int(im.width * by)), max(1, int(im.height * by))), Image.LANCZOS))


def spread(X):
    """share of words confirmed, with a 95 % range that allows for errors standing together in one line"""
    n = sum(x[1] for x in X)
    if not n:
        return None
    p = sum(x[0] for x in X) / n
    R = random.Random(1)
    B = sorted(
        (lambda Y: sum(y[0] for y in Y) / sum(y[1] for y in Y))([X[R.randrange(len(X))] for _ in X])
        for _ in range(1000)
    )
    z = 1.96
    w = z * z / n
    mid = (p + w / 2) / (1 + w)
    h = z * math.sqrt(p * (1 - p) / n + w / (4 * n)) / (1 + w)
    return dict(
        percent=round(100 * p, 1),
        low=round(100 * min(B[25], mid - h), 1),
        high=round(100 * max(B[974], min(1, mid + h)), 1),
        words=n,
        lines=len(X),
    )


def confirm(
    src, r, langs, path, lines=60, guard=True, progress=lambda d, n, t: None, cancel=None, maxtemp=77, doubts=-1,
    *, text_model='', choice=''
):
    """read lines with the model and compare. lines: size of the random sample, 0 for every line.
    doubts: how many lines with open questions are read besides the sample, the least certain first; -1 for all of them.
    When cancelled, what was read so far is kept, but no percentage is given: the lines are read in page order, so an unfinished sample is not a random one.
    -> r.notes['model'], and fewer or better-founded entries in r.notes['review']"""
    from .engine import recheck as K, letterfix as F
    from .pipeline import Cancelled, cool

    F.load()
    lex = K.lexicon(langs)
    historic = {p: F.oldpage(pg) for p, pg in zip(r.numbers, r.pages)}
    old = {p: guard and value for p, value in historic.items()}
    r.notes.pop('context', None)
    A = [
        (p, bi, li, l)
        for p, pg in zip(r.numbers, r.pages)
        for bi, (t, L) in enumerate(pg)
        if t != 'layer'
        for li, (k, l) in enumerate(L)
        if any(re.search(r'\w', w[0]) for w in l)
    ]
    if not A:
        raise ScanError('There is no text to check.')
    R = random.Random(7)
    wt = lambda l: sum(bool(re.search(r'\w', w[0])) for w in l)
    S = set(range(len(A)))
    if lines and lines < len(A):
        S = set(sorted(S, key=lambda i: -(R.random() ** (1 / wt(A[i][3]))))[:lines])  # every word equally likely
    V = {id(v['word']): v for v in r.notes.get('review', [])}
    ask = [i for i, a in enumerate(A) if i not in S and any(id(w) in V for w in a[3])]
    if doubts >= 0:
        ask = sorted(ask, key=lambda i: min(w[1] for w in A[i][3] if id(w) in V))[:doubts]
    todo = sorted(S | set(ask))
    done = 0
    stopped = False
    progress(0, len(todo), 'Loading the model')
    from .context import proof, decide

    suggestions = {}
    try:
        if 'eng' in langs:
            suggestions, info = proof(
                path, A, lex, min(48, lines or 48, doubts if doubts > 0 else 48), progress, cancel, maxtemp, text_model
            )
            r.notes['context'] = info
            priority = [i for i, a in enumerate(A) if any(id(w) in suggestions for w in a[3])]
            extra = list(dict.fromkeys(i for i in priority + ask if i not in S))
            todo = sorted(S | set(extra if doubts < 0 else extra[:doubts]))
            progress(0, len(todo), 'Reading the scan independently')
        cool(maxtemp, cancel, lambda t: progress(0, len(todo), t))
        m = Reader(path, cancel)
    except Cancelled:
        r.notes['model'] = dict(
            percent=None,
            words=0,
            lines=0,
            name='',
            whole=False,
            fixed=[],
            skipped=0,
            read=0,
            of=len(todo),
            stopped=True,
        )
        return r.notes['model']
    begun = time.time()
    X = []
    fixed = []
    skipped = 0
    new = []
    closed = set()
    g = None
    at = None
    try:
        for n, i in enumerate(todo):
            if cancel and cancel.is_set():
                stopped = True
                break
            p, bi, li, l = A[i]
            done = n + 1
            if at != p:
                g = src.render(p, 400)
                at = p
            c = K.strip(g, l)
            if min(c.shape) < 12 or c.shape[0] > 260:
                skipped += 1
                continue
            cool(maxtemp, cancel, lambda t: progress(n, len(todo), t))
            T = [w[0] for w in l]
            D, ok, ia = K.align(T, K.tidy(m.read(smaller(c))))
            ia = [x for x in ia if not K.OTHER.search(T[x])]
            ok = set(ok)
            if i in S and ia:
                X.append((sum(x in ok for x in ia), len(ia)))
            for x in ia:
                w = l[x]
                v = V.get(id(w))
                proposal = suggestions.get(id(w))
                if x in ok:
                    if v:
                        closed.add(id(w))  # two readings and the text agree: nothing to ask
                    continue
                if proposal:
                    visual = D.get(x, '')
                    if K.core(visual)[1] == K.core(proposal)[1]:
                        info['agreed'] += 1
                    fix = decide(w[0], proposal, visual, lex, historic[p])
                    if fix and (not v or not v.get('suggest') or K.flat(v['suggest']) == K.flat(fix)):
                        fixed.append([p, w[0], fix])
                        w[0] = fix
                        closed.add(id(w))
                        info['corrected'] += 1
                    else:
                        item = dict(suggest=proposal, why='context', keep=True, visual=visual)
                        if v:
                            v.update(item)
                        else:
                            new.append(dict(page=p, word=w, old=w[0], **item))
                    continue
                if x not in D:
                    continue
                f, s = K.settle(w[0], [v['suggest']] if v and v.get('suggest') else [], D[x], lex, old[p])
                if not f and v and v.get('suggest') and K.flat(v['suggest']) != K.flat(D[x]):
                    f, s = None, D[x]
                if f:
                    fixed.append([p, w[0], f])
                    w[0] = f
                    closed.add(id(w))
                elif s:
                    h = K.known(K.core(w[0])[1], lex) and not K.known(
                        K.core(s)[1], lex
                    )  # the text has a real word and the model has none: probably the model's error
                    if v:
                        v.update(suggest=s, why='model', keep=h)
                    else:
                        new.append(dict(page=p, word=w, old=w[0], suggest=s, why='model', keep=h))
            progress(n + 1, len(todo), 'Lines read by the model' + left(time.time() - begun, n + 1, len(todo)))
    finally:
        m.close()
    r.notes['review'] = order(r, [v for v in r.notes.get('review', []) if id(v['word']) not in closed] + new)
    q = not stopped and spread(X) or dict(percent=None, words=0, lines=0)
    r.notes['model'] = dict(
        q,
        name=m.name,
        choice=choice,
        backend=getattr(m, 'backend', None),
        backend_note=getattr(m, 'backend_note', ''),
        listed=getattr(m, 'listed', None),
        whole=len(S) == len(A),
        fixed=fixed,
        skipped=skipped,
        read=done,
        of=len(todo),
        stopped=stopped,
        context=r.notes.get('context'),
    )
    return r.notes['model']


def left(spent, n, of):
    """time still needed, once a few lines show the speed"""
    s = spent / n * (of - n)
    return (
        '' if n < 3 or s < 60 else f', about {round(s/60)} min left' if s < 5400 else f', about {s/3600:.1f} hours left'
    )


def order(r, V):
    at = {id(w): n for n, w in enumerate(w for pg in r.pages for _, L in pg for _, l in L for w in l)}
    return sorted((v for v in V if id(v['word']) in at), key=lambda v: at[id(v['word'])])


def sentence(m):
    ctx = m.get('context')
    if ctx:
        return (
            sentence(dict(m, context=None))
            + f' Qwen3: {ctx["state"]}. Checked {ctx["checked"]}, suggested {ctx["proposed"]}, visually agreed {ctx["agreed"]}, corrected {ctx["corrected"]}.'
        )
    if m.get('stopped'):
        return (
            f'The model check was stopped after {m["read"]} of {m["of"]} lines. The text is complete; a share of confirmed words is given only for a finished check.'
            + (f' Words corrected: {len(m["fixed"])}.' if m['fixed'] else '')
        )
    if m['percent'] is None:
        return 'The model found no words it could compare.'
    return (
        f'The model confirmed {m["percent"]} % of {m["words"]} words '
        + (
            'in the whole text'
            if m['whole']
            else f'in {m["lines"]} lines chosen at random (likely range for the whole text: {m["low"]} to {m["high"]} %)'
        )
        + f'. {len(m["fixed"])} word'
        + (' was' if len(m['fixed']) == 1 else 's were')
        + ' corrected.'
    )


def entry(x):
    """-> (what to put into the field of the review, why the word is open)"""
    w = x['word'][0]
    s = x['suggest']
    return (s if s and not x.get('keep') else w), {
        'context': f'Qwen3 suggests: {s}. Image reading: {x.get("visual") or "uncertain"}. Check the scan.',
        'model': f'The local model reads: {s}',
        'readings': f'A second reading: {s}',
        'unclear': 'This word is in no dictionary or was hard to read.',
    }[x['why']]
