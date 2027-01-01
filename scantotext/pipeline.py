"""Conversion: every page is read in a separate process, then the whole text is cleaned and compared."""

import glob, json, multiprocessing as mp, os, re, subprocess, time, threading
from concurrent.futures import wait, FIRST_COMPLETED
from dataclasses import dataclass, field
from itertools import islice
import numpy as np
from PIL import Image
from .source import Source, ScanError
from .tools import BY
from . import thermal, resume

_local = threading.local()

S = None
O = None


class Cancelled(Exception):
    pass


@dataclass
class Options:
    tools: tuple = ()
    langs: tuple = ('eng',)
    pages: tuple = ()
    compare: tuple = ()  # texts, not paths
    workers: int = 0
    model: str = ''  # folder of a local reading model
    lines: int = 60  # lines the model reads as a sample; 0 = all
    doubts: int = -1  # doubtful lines it reads besides the sample, worst first; -1 = all
    maxtemp: int = 77  # CPU degrees C on Linux; Android and Mac use native signals
    force_ocr: bool = False
    lookup: bool = False
    book: str = ''
    text_model: str = ''  # registry ID, 'auto', or legacy default
    model_choice: str = ''


@dataclass
class Result:
    title: str
    numbers: list  # scan page numbers
    pages: list  # page readings
    notes: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)


def check(o):
    bad = [t for t in o.tools if t not in BY]
    if bad:
        raise ScanError('Unknown tool: ' + ', '.join(bad))
    if not o.langs:
        raise ScanError('Choose at least one language.')
    have = languages()
    miss = [l for l in o.langs if l not in have]
    if miss:
        raise ScanError('Language data not installed: ' + ', '.join(miss))
    if 'compare' in o.tools and not any(t.strip() for t in o.compare):
        raise ScanError('"Compare with another text" needs a text file.')
    if 'confirm' in o.tools:
        from .model import find, engine

        find(o.model)
        if not engine():
            raise ScanError('The program that runs local models (llama-server from llama.cpp) is not installed.')


def languages():
    import subprocess
    from .engine.ocrlib import TESS

    try:
        r = subprocess.run([TESS, '--list-langs'], capture_output=True, text=True)
    except OSError as e:
        raise ScanError('Tesseract, the reading engine, was not found.') from e
    from .packs import installed
    lines = (r.stdout + '\n' + r.stderr).strip().splitlines()
    return {line.strip() for line in lines[1:] if line.strip()} | installed()


def _sensor():
    for h in sorted(glob.glob('/sys/class/hwmon/hwmon*')):
        try:
            with open(h + '/name') as f:
                name = f.read().strip()
            if name in ('k10temp', 'coretemp', 'zenpower', 'cpu_thermal') and os.path.exists(h + '/temp1_input'):
                return h + '/temp1_input'
        except OSError:
            pass


    for zone in sorted(glob.glob('/sys/class/thermal/thermal_zone*')):
        try:
            with open(zone + '/type') as f:
                if f.read().strip().lower() in ('cpu-thermal', 'cpu_thermal', 'x86_pkg_temp', 'soc-thermal'):
                    return zone + '/temp'
        except OSError:
            pass


def cool(limit, cancel=None, notify=None):
    thermal.wait(limit, _sensor, cancel or getattr(_local, 'cancel', None), notify, time.sleep)


def _init(paths, password, o, ordered=False):
    global S, O
    try:
        os.nice(5)
    except OSError:
        pass
    S = Source(paths, password, ordered=ordered)
    O = o


def size(m, k):
    return np.array(Image.fromarray(m).resize((max(1, m.shape[1] // k), max(1, m.shape[0] // k)), Image.BOX))


def read(g, T, lang, scan=None):
    """g: page at 400 dpi; scan: the same page before upright() -> (reading with boxes at 400 dpi, notes)"""
    from .engine.ocrlib import page, within
    from .engine.twocol import angle, cols, back, score, flow, worse
    from .engine.cover import missed, unc
    from .engine.margins import clean
    from .engine import pictures, ruled, vocab

    note = {}
    h, w = g.shape
    if g.std() < 4:
        return [], note
    t = angle(g) if 'straighten' in T else 0
    t = t if abs(t) >= 0.2 else 0
    r = (
        Image.fromarray(g).rotate(t, resample=Image.BICUBIC, expand=True, fillcolor=int(np.median(g[::5, ::5])))
        if t
        else Image.fromarray(g)
    )
    if t:
        note['turned'] = t
    C = {}

    def at(z):
        if z not in C:
            C[z] = np.array(r if z == 400 else r.resize((r.width * 3 // 4, r.height * 3 // 4), Image.LANCZOS))
        return C[z]

    def done(pg, z):
        pg = [(a, [[list(k), [list(q) for q in l]] for k, l in L]) for a, L in pg or []]
        return back(pg, t, w * z / 400, h * z / 400, at(z).shape[1], at(z).shape[0], 400 / z)

    pg_ = lambda z, notes, foot: page(at(z), lang, z, notes=notes, cols=foot, mark='watermark' in T)
    z = 400 if 'fine' in T else 300
    pg = None
    t0 = time.monotonic()
    if 'index' in T:
        f = ruled.find(at(400))
        if f:
            pg = done(ruled.read(at(400), lang, *f), 400)
            note['layout'] = f'{f[0]} ruled columns'
    if pg is None and 'columns' in T:
        q = cols(at(z), lang, z, strict=True)
        if q:
            pg = done(q, z)
            note['layout'] = '2 columns'
    if pg is None:
        pg = done(pg_(z, 'notes' in T, 'footnotes' in T), z)
        if z == 400 and sum(len(l) for _, L in pg for _, l in L) < 150:  # large lettering is read better when smaller
            z = 300
            pg = done(pg_(z, 'notes' in T, 'footnotes' in T), z)
    # an engraving or table read as solid text takes Tesseract half a minute and yields nonsense
    patience = max(4, 5 * (time.monotonic() - t0))
    if 'repair' in T:
        s4, s8 = size(g, 4), size(g, 8)
        m0 = missed(s4, pg, 400)
        u, n = unc(s8, pg, 400)
        if n > 300 and (m0 >= 2 or u >= 120 and u > 0.03 * n):
            voc = vocab.common()
            spots = pictures.find(size(at(300), 6))

            def plain(z):  # without the pictures
                if not spots:
                    return at(z)
                a = at(z).copy()
                k = z / 50
                for x0, y0, x1, y1 in spots:
                    a[int(y0 * k) : int(y1 * k), int(x0 * k) : int(x1 * k)] = int(np.median(a[::7, ::7]))
                return a

            S0 = score(pg)
            R = [(S0, 'kept', pg)]
            slow = set()
            for zz in (400, 300):
                for nm, fn in (
                    ('page', lambda: pg_(zz, 'notes' in T, True)),
                    ('columns', lambda: cols(plain(zz), lang, zz)),
                ):
                    if (nm, zz) == (('columns' if note.get('layout') == '2 columns' else 'page'), z) or nm in slow:
                        continue
                    try:
                        with within(patience):
                            q = done(fn(), zz)
                    except subprocess.TimeoutExpired:
                        slow.add(nm)
                        continue
                    except Exception:
                        continue
                    R.append((score(q), f'{nm} {zz}', q))
            R = [x for x in R if x[1] == 'kept' or not 0 <= flow(pg, x[2]) < 0.35 and not worse(pg, x[2], voc)]
            R.sort(key=lambda x: -x[0])
            best = R[0]
            for x in R:
                if x[1].startswith('page') and x[0] > 0.97 * R[0][0]:
                    best = x
                    break
            if best[0] < 1.03 * S0:
                best = next(x for x in R if x[1] == 'kept')
            if best[1] != 'kept':
                pg = best[2]
                note['repaired'] = best[1]
            left = missed(s4, pg, 400)
            if left >= 2:
                note['unread_lines'] = left
    clean(pg)
    if 'watermark' in T:
        from .engine.ocrlib import MARK

        for a, L in pg:
            L[:] = [x for x in L if not (x[1][0][3] > 0.9 * h and MARK.search(' '.join(q[0] for q in x[1])))]
    if 'clean' in T:
        from .engine import flyers

        if lang == 'eng':
            flyers.pronoun(pg)
        k = flyers.more(pg, (g, 255 - g) if scan is None or scan is g else (scan, g, 255 - scan), lang)
        if k:
            note['large'] = k
        n = flyers.lists(pg, g)
        if n:
            note['items'] = n
        if flyers.nonsense(pg):
            note['picture'] = True
            flyers.rest(pg)
    return [b for b in pg if b[1]], note


def upright(g, T, lang):
    """light print on dark ground is turned into dark print on light ground before anything else"""
    if 'clean' not in T or g[::4, ::4].std() < 4:
        return g
    from .engine import flyers

    return flyers.light(g, lang)


def unreliable(pg):
    """A dense block of guesses can pass the missing-line check."""
    scores = [w[1] for tag, lines in pg if tag != 'layer' for _, line in lines for w in line]
    return len(scores) >= 40 and sum(c < 50 for c in scores) > len(scores) * 0.60


def one(p):
    try:
        cool(O.maxtemp)
        lang = '+'.join(O.langs)
        if not O.force_ocr and S.pdf and 'confirm' not in O.tools:
            from .layer import extract

            layer = extract(S, p, lang)
            if layer:
                return p, *layer, None
        if isinstance(S, Source):
            s, two_pages = S.render_for_ocr(p, 400)
        else:
            s, two_pages = S.render(p, 400), False
        g = upright(s, O.tools, lang)
        pg, note = read(g, O.tools, lang, s)
        from .engine.faint import inspect

        inspect(g, pg, note, O.tools, lang)
        if unreliable(pg):
            note['low_confidence'] = True
            if two_pages:
                note['retake_single_page'] = True
        if g is not s:
            note['dark'] = True
        if 'letters' in O.tools and pg:
            from .engine import letterfix

            f = letterfix.fix(pg, g, 1.0, 'oldspelling' in O.tools)
            if f:
                note['letters'] = f
        return p, json.loads(json.dumps(pg, default=float, ensure_ascii=False)), note, None
    except (thermal.ThermalError, Cancelled):
        raise
    except Exception as e:
        return p, [], {}, f'{type(e).__name__}: {e}'


def tidy(a):
    """one page of a copy without text -> files in the folder d; only their description goes back"""
    p, colour, straighten, dpi, quality, d, target = a
    try:
        from . import clean

        cool(O.maxtemp)
        im, z = clean.one(S, p, colour, straighten, dpi)
        data, end, head, raw = clean.packed(im, colour, z, quality, target)
        for x, b in ((end, data), ('.raw', raw)):
            if b is not None:
                with open(os.path.join(d, f'{p}{x}'), 'wb') as f:
                    f.write(b)
                    f.flush()
                    os.fsync(f.fileno())
        return p, (im.size, z, end, head), None
    except (thermal.ThermalError, Cancelled):
        raise
    except Exception as e:
        return p, None, f'{type(e).__name__}: {e}'


def again(a):
    p, pg, langs, guard, temp, turned = a
    try:
        from .engine import recheck

        cool(temp)
        g = S.render(p, 400)
        if turned:
            from .engine import flyers

            m = flyers.dark(g)
            g = g if m is None else flyers.flip(g, m)
        return p, recheck.page(pg, g, langs, guard), None
    except (thermal.ThermalError, Cancelled):
        raise
    except Exception as e:
        return p, [], f'{type(e).__name__}: {e}'


def recheck(src, r, o, progress=lambda d, n, t: None, cancel=None):
    """double-check a finished result: safe corrections are made, open questions go to r.notes['review']"""
    from .model import order

    N = r.notes.get('pages', {})
    items = [
        (
            p,
            pg,
            tuple(o.langs),
            'oldspelling' in o.tools,
            o.maxtemp,
            bool((N.get(p) or N.get(str(p)) or {}).get('dark')),
        )
        for p, pg in zip(r.numbers, r.pages)
        if pg and pg[0][0] != 'layer'
    ]
    at = {p: pg for p, pg in zip(r.numbers, r.pages)}
    fixed = []
    V = []
    bad = []
    done = 0
    stopped = False
    progress(0, len(items), 'Double-checking')
    if items:
        pool = Pool(src, o, min(workers(o.workers), len(items)))
        pool.notify = lambda t: progress(done, len(items), t)
        try:
            for p, F, e in pool.run(again, items, cancel):
                done += 1
                progress(done, len(items), 'Pages double-checked')
                if e:
                    bad.append(p)
                for bi, li, wi, new, sug in F:
                    w = at[p][bi][1][li][1][wi]
                    if new:
                        fixed.append([p, w[0], new])
                        w[0] = new
                    else:
                        V.append(dict(page=p, word=w, old=w[0], suggest=sug, why='readings' if sug else 'unclear'))
        except BaseException as e:
            pool.stop()
            if not isinstance(e, Cancelled):
                raise
            stopped = True  # what was found so far still counts
    r.notes['review'] = order(r, V)
    r.notes['recheck'] = dict(fixed=sorted(fixed), failed=sorted(bad), stopped=stopped, pages=done)
    r.notes.pop('model', None)
    r.notes.pop('context', None)
    return r.notes['recheck']


def workers(n=0):
    from .capacity import plan
    return plan(n)['workers']


def _thread_job(fn, item, stop):
    _local.cancel = stop
    try:
        return fn(item)
    finally:
        del _local.cancel


class Pool:
    """worker processes; stop() ends them at once. Android has no such processes: there threads start the reading engine."""

    def __init__(s, src, o, n):
        s.window = 2 * n
        s.limit = getattr(o, 'maxtemp', 0)
        s.notify = None
        s.stop_event = threading.Event() if os.environ.get('SCANTOTEXT_THREADS') else None
        if thermal.android():
            s.window = n = 1
        if os.environ.get('SCANTOTEXT_THREADS'):
            global S, O
            from concurrent.futures import ThreadPoolExecutor

            S = src
            O = o
            s.x = ThreadPoolExecutor(n)
            return
        from concurrent.futures import ProcessPoolExecutor

        s.x = ProcessPoolExecutor(
            n, mp_context=mp.get_context('spawn'), initializer=_init,
            initargs=(src.paths, src.password, o, getattr(src, 'ordered', False))
        )

    def run(s, fn, items, cancel=None):
        # Keep a spare page per worker without rescanning a whole book on every wait.
        items = iter(items)
        pending = set()
        try:
            while True:
                if cancel and cancel.is_set():
                    raise Cancelled()
                if len(pending) < s.window:
                    if not pending:
                        thermal.wait(s.limit, _sensor, cancel, s.notify)
                    for i in islice(items, s.window - len(pending)):
                        pending.add(s.x.submit(_thread_job, fn, i, s.stop_event) if s.stop_event else s.x.submit(fn, i))
                if not pending:
                    break
                done, pending = wait(pending, timeout=0.3, return_when=FIRST_COMPLETED)
                for f in done:
                    yield f.result()
        except BaseException:
            s.stop()
            raise
        s.x.shutdown()

    def stop(s):
        if s.x is None:
            return
        P = list((getattr(s.x, '_processes', None) or {}).values())
        if s.stop_event:
            s.stop_event.set()
        s.x.shutdown(wait=bool(s.stop_event), cancel_futures=True)
        s.x = None
        for p in P:
            p.terminate()


def key(src, o):
    return resume.identity(src, ['ocr', o.force_ocr, sorted(o.tools), list(o.langs)])[:32]


def convert(src, o, progress=lambda done, total, text: None, cancel=None, work=None, ready=None):
    """work: folder that keeps finished pages, so that a stopped conversion can go on later.
    ready(result) is called once the text is complete, before the checks. Stopping during a check returns the text; stopping earlier raises Cancelled.
    """
    check(o)
    P = list(o.pages) or list(range(1, src.n + 1))
    books = {}
    notice = ''
    lookup_model = {}
    if o.lookup and src.kind == 'pdf':
        from .lookup import tool_query, find, matched

        progress(0, len(P), 'Step 0: Looking for a public text')
        label = o.book.strip()
        if not label:
            try:
                label = src.pdf.get_metadata_value('Title')
            except Exception:
                pass
        cool(o.maxtemp, cancel, lambda t: progress(0, len(P), t))
        query, reader = tool_query(label or src.name, o.model, cancel, o.text_model, lookup_model)
        if cancel and cancel.is_set():
            raise Cancelled()
        from .libraries import expand

        books, msg = find(query, cancel, label or src.name)
        extra, details = expand(label or src.name or query, cancel)
        books.update(extra)
        notice = (
            reader + ': Gutenberg: ' + ('candidate downloaded' if books.keys() - extra.keys() else msg) + '; ' + details
        )
        if cancel and cancel.is_set():
            raise Cancelled()
    G = {}
    f = None
    cache = None
    cool(o.maxtemp, cancel, lambda t: progress(0, len(P), t))
    if not work and getattr(src, 'paths', None):
        cache = resume.folder(src, ['ocr', o.force_ocr, sorted(o.tools), list(o.langs)])
        for p in P:
            r = resume.load(cache, p)
            if isinstance(r, list) and len(r) == 4 and r[0] == p and not r[3]:
                G[p] = r[1:]
    if work:
        os.makedirs(work, exist_ok=True)
        f = os.path.join(work, key(src, o) + '.jsonl')
        if os.path.exists(f):
            with open(f, 'rb+') as log:
                for l in log:
                    if not l.endswith(b'\n'):
                        log.truncate(log.tell() - len(l))
                        break
                    try:
                        r = json.loads(l)
                    except ValueError:
                        continue
                    if (isinstance(r, list) and len(r) == 4 and r[0] in P and not r[3]
                            and isinstance(r[1], list) and isinstance(r[2], dict)):
                        G[r[0]] = r[1:]
    todo = [p for p in P if p not in G]
    progress(len(G), len(P), 'Starting')
    if todo:
        log = open(f, 'a', encoding='utf8') if f else None
        pool = Pool(src, o, min(workers(o.workers), len(todo)))
        pool.notify = lambda t: progress(len(G), len(P), t)
        try:
            for r in pool.run(one, todo, cancel):
                G[r[0]] = r[1:]
                if cache and not r[3]:
                    resume.store(cache, r[0], r)
                if log:
                    log.write(json.dumps(r, ensure_ascii=False) + '\n')
                    log.flush()
                    os.fsync(log.fileno())
                progress(len(G), len(P), f'Page {r[0]} read')
        except BaseException:
            pool.stop()
            raise
        finally:
            if log:
                log.close()
    if cancel and cancel.is_set():
        raise Cancelled()
    cool(o.maxtemp, cancel, lambda t: progress(len(P), len(P), t))
    pages = [[(a, [(tuple(k), l) for k, l in L]) for a, L in G[p][0]] for p in P]
    notes = {p: G[p][1] for p in P if G[p][1]}
    err = {p: G[p][2] for p in P if G[p][2]}
    stats = {}
    url = matched(books, pages) if books else ''
    if url:
        notice += '; matching passages at ' + url
    elif books:
        notice += '; no verified passage match'
    if 'clean' in o.tools or 'compare' in o.tools or url:
        progress(len(P), len(P), 'Comparing texts' if 'compare' in o.tools else 'Cleaning up')
        raw = [pg for pg in pages if not pg or pg[0][0] != 'layer']
        if raw:
            refs = tuple(o.compare) if 'compare' in o.tools else ()
            stats = finish(raw, refs + ((books[url],) if url else ()))
    n = dict(
        pages=notes,
        lookup=notice,
        lookup_model=lookup_model,
        blank=[p for p, v in notes.items() if v.get('likely_blank')],
        contrast=[p for p, v in notes.items() if v.get('contrast')],
        contrast_fixes=[[p, *change] for p, v in notes.items() for change in v.get('contrast_fixes', [])],
        extracted=[p for p in P if 'layer_agreement' in notes.get(p, {})],
        stats=stats,
        words=sum(len(l) for pg in pages for _, L in pg for _, l in L),
        letters=sum(len(v.get('letters', ())) for v in notes.values()),
        repaired=[p for p, v in notes.items() if 'repaired' in v],
        check=[p for p, v in notes.items() if v.get('unread_lines') or v.get('low_confidence')],
    )
    title = ' '.join(o.book.split()) if o.lookup and o.book.strip() else src.name.replace('_', ' ')
    r = Result(title, P, pages, n, err)
    if cache and not err:
        r._resume_dir = cache
    if ready:
        ready(r)
    if 'doublecheck' in o.tools and recheck(src, r, o, progress, cancel)['stopped']:
        return r
    if 'confirm' in o.tools:
        from .model import confirm

        confirm(src, r, o.langs, o.model, o.lines, 'oldspelling' in o.tools, progress, cancel, o.maxtemp, o.doubts,
                text_model=o.text_model, choice=o.model_choice)
    return r


def place(T, W):
    """the part of the longer text T that these pages W come from, padded so that W fills its middle two thirds"""
    low = [w.lower() for w in T]
    # A repeated phrase cannot anchor a match. Keep only unique positions.
    at = {}
    for k in range(len(low) - 4):
        phrase = tuple(low[k : k + 5])
        at[phrase] = None if phrase in at else k
    M = [(k, pos) for k in range(len(W) - 4) if (pos := at.get(tuple(W[k : k + 5]))) is not None]
    if len(M) < 20:
        return None
    q = max(5, len(M) // 10)
    med = lambda V: sorted(V)[len(V) // 2]
    i1, j1, i2, j2 = (
        med([m[0] for m in M[:q]]),
        med([m[1] for m in M[:q]]),
        med([m[0] for m in M[-q:]]),
        med([m[1] for m in M[-q:]]),
    )
    r = (j2 - j1) / (i2 - i1) if i2 > i1 else 1
    if not 0.6 < r < 1.7:
        return None
    a, b = round(j1 - i1 * r), round(j2 + (len(W) - i2) * r)
    m = (b - a) // 4
    lo, hi = a - m, b + m
    return ' '.join(['0'] * max(0, -lo) + T[max(0, lo) : hi] + ['0'] * max(0, hi - len(T)))


def finish(pages, texts=()):
    from .engine import correct

    for p in pages:  # æ read as "se", "z" or a colon in common Latin words
        for _, L in p:
            for _, l in L:
                for q in l:
                    m = re.match(r"^(\W*)([^\W\d_]{4,}i)(?:z|ze|se)(\W*)$", q[0])
                    e = re.match(r"^(\W*)([Ee]cclesi)([:;,.]*)$", q[0])
                    if e:
                        q[0] = e[1] + e[2] + 'æ' + e[3].strip(':;')
                    elif m and m[2].lower() in correct._IAE:
                        q[0] = m[1] + m[2] + 'æ' + m[3]
    W = []
    unused = 0
    if texts:
        own = [
            w.lower()
            for w in correct.wtok('\n'.join(' '.join(w[0] for w in l) for pg in pages for _, L in pg for _, l in L))
        ]
        for t in texts:
            x = place(correct.wtok(t), own)
            if x:
                W.append(x)
            else:
                unused += 1
    correct.TOL = 0.12
    st, log, _ = correct.correct(pages, W, (1 / 6, 5 / 6))
    return dict(st, texts_used=len(W), texts_unused=unused)
