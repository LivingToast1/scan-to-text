"""The program's work as seen by the Android window: every call takes and gives JSON; long work runs in one thread."""

import base64, io, json, os, pickle, shutil, threading, time, traceback
from . import __version__
from .tools import TOOLS, LANGS, DEFAULT, HELP, GROUPS, LEVELS, PACE
from .source import Source, ScanError, parse_pages


def read(f):
    with open(f, encoding='utf8') as i:
        return json.load(i)


def write(f, x):
    """the old file is replaced only by a complete new one"""
    with open(f + '~', 'w', encoding='utf8') as o:
        json.dump(x, o)
    os.replace(f + '~', f)


BESIDE = ('', '.small', '.page', '.note')  # what is kept for each photograph
LINES = 20  # a phone needs many seconds for each line the model reads


class App:
    def __init__(s):
        s.src = None
        s.r = None
        s.opt = None
        s.cancel = threading.Event()
        s.st = dict(busy=False, done=0, total=0, text='', error='', event='', n=0)
        s.texts = []
        s.cache = (0, None)
        s.name = ''
        s.plock = threading.Lock()
        s.tlock = threading.Lock()
        s.looked = False

    # ---- called from the window
    def info(s, a):
        from .packs import PACKS, installed
        from .model import ABOUT, FILES, PAGE, EXTRA, SEARCH_MODEL
        from . import perplexity as X, clean as C

        s.restore()
        return dict(
            setup=dict(about=ABOUT, files=FILES, qwen=EXTRA, page=PAGE),
            qwen=os.path.isfile(os.path.join(s.modeldir(), SEARCH_MODEL)),
            recovered=s.has_recovered_models(),
            version=__version__,
            tools=[t._asdict() for t in TOOLS],
            groups=GROUPS,
            langs=LANGS,
            downloads=sorted(PACKS.keys() - installed()),
            default=DEFAULT,
            levels=[l._asdict() for l in LEVELS],
            pace=sorted(PACE),
            help=HELP,
            model=s.modelname(),
            scan=s.scan(),
            clean=dict(title=C.TITLE, about=C.ABOUT, colours=C.COLOURS),
            pplx=dict(title=X.TITLE, cost=X.COST, sent=X.SENT, again=X.AGAIN, prompt=X.PROMPT),
        )

    def scan(s):
        return dict(name=s.name, pages=s.src.n, pdf=s.src.kind == 'pdf') if s.src else None

    def status(s, a):
        return dict(s.st, result=s.r is not None, review=len(s.r.notes.get('review', [])) if s.r else 0)

    def open(s, a):
        if s.st['busy']:
            raise ScanError('Wait until the current work is finished.')
        n = Source(a['paths'])
        s.src and s.src.close()
        s.src = n
        s.r = None
        s.cache = (0, None)
        s.name = a.get('name') or n.name
        n.name = s.name
        s.keep()
        return s.scan()

    # ---- a finished text is kept in the app's own space until another scan is opened, so that it survives the app being closed
    def kept(s):
        return os.path.join(os.path.dirname(os.environ['SCANTOTEXT_PHOTOS'].rstrip('/')), 'finished-text')

    def keep(s, r=None, opt=None):
        f = s.kept()
        r = r or s.r
        opt = opt or s.opt
        try:
            if r is None:
                if os.path.exists(f):
                    os.remove(f)
                return
            with open(f + '~', 'wb') as o:
                pickle.dump((__version__, s.name, list(s.src.paths), r, opt), o)
            os.replace(f + '~', f)
        except Exception:
            traceback.print_exc()  # the text itself is still open; only the copy failed

    def restore(s):
        if s.looked:
            return
        s.looked = True
        if s.src or not os.path.exists(s.kept()):
            return
        try:
            with open(s.kept(), 'rb') as i:
                v, name, paths, r, opt = pickle.load(i)
            if v != __version__ or not all(map(os.path.exists, paths)):
                return
            s.src = Source(paths, ordered=True)
            s.src.store = s.own(paths)
            s.src.name = s.name = name
            s.r = r
            s.opt = opt
        except Exception:
            traceback.print_exc()
            s.src = s.r = None

    def own(s, paths):
        d = os.path.abspath(os.environ['SCANTOTEXT_PHOTOS'])
        return all(os.path.dirname(os.path.abspath(p)) == d for p in paths)

    # ---- photographs of pages: files in one folder, their order in a list; the list survives a restart
    def _order(s, new=None):
        d = os.environ['SCANTOTEXT_PHOTOS']
        f = d + '/order.json'
        if new is not None:
            write(f, new)
            return new
        try:
            return [n for n in read(f) if os.path.exists(d + '/' + n)]
        except (OSError, ValueError):
            return []

    def photos(s, a):
        return s._order()

    def photoadd(s, a):
        """files: [[file, name it had]]; pictures added together are put in the order of their names"""
        from .source import natural

        with s.plock:
            L = s._order()
            return s._order(L + [f for f, n in sorted(a['files'], key=lambda x: natural(x[1])) if f not in L])

    def photoorder(s, a):
        """new order; the files of removed photographs are deleted, unless the open scan still uses them"""
        d = os.environ['SCANTOTEXT_PHOTOS']
        gone = set(a.get('gone', ()))
        with s.plock:
            L = s._order()
            K = [n for n in a['names'] if n in L and n not in gone]
            N = s._order(K + [n for n in L if n not in K and n not in gone])
            used = {os.path.basename(p) for p in s.src.paths} if s.src else set()
            for n in gone & set(L):
                for x in BESIDE:
                    if n not in used and os.path.exists(d + '/' + n + x):
                        os.remove(d + '/' + n + x)
        return N

    def photo(s, a):
        """the page as it will be read, small, and what may be wrong with it"""
        d = os.environ['SCANTOTEXT_PHOTOS']
        n = os.path.basename(a['name'])
        t = d + '/' + n + '.small'
        try:
            r = read(t)
            assert r['version'] == __version__
            return r
        except (OSError, ValueError, KeyError, AssertionError):
            pass
        with s.tlock:
            q = Source(d + '/' + n)
            q.store = True
            im = q.render(1, 60, gray=False)
            k = q.kept.get(1, (0, 0, {}))[2]
            q.close()
            im.thumbnail((360, 480))
            b = io.BytesIO()
            im.save(b, 'JPEG', quality=78)
            w = (
                'Two whole pages are in this photo. Photograph each page by itself.'
                if k.get('two')
                else (
                    'This photo may be blurred.'
                    if k.get('sharp', 99) < 50
                    else '' if k.get('lines', True) else 'No lines of text were found.'
                )
            )
            write(
                t,
                dict(
                    version=__version__,
                    image='data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode(),
                    warn=w,
                ),
            )
        return read(t)

    def photouse(s, a):
        if s.st['busy']:
            raise ScanError('Wait until the current work is finished.')
        d = os.environ['SCANTOTEXT_PHOTOS']
        L = s._order()
        if not L:
            raise ScanError('There are no photographs yet.')
        n = Source([d + '/' + x for x in L], ordered=True)
        n.store = True
        s.src and s.src.close()
        s.src = n
        s.r = None
        s.cache = (0, None)
        s.name = n.name = time.strftime('Photographs %Y-%m-%d')
        keep = {x + y for x in L for y in BESIDE} | {'order.json'}
        for x in os.listdir(d):
            if x not in keep:
                os.remove(d + '/' + x)
        s.keep()
        return s.scan()

    def text(s, a):
        with open(a['path'], encoding='utf8', errors='replace') as f:
            s.texts = [f.read()]
        return True

    def modeldir(s):
        return os.environ['SCANTOTEXT_MODEL']

    def has_recovered_models(s):
        parent = os.path.dirname(os.path.abspath(s.modeldir()))
        try:
            with os.scandir(parent) as entries:
                return any(e.name.startswith('recovered-') and e.is_dir(follow_symlinks=False) for e in entries)
        except OSError:
            return False  # An unavailable recovery hint must not prevent startup.

    def modelname(s):
        from .model import find

        try:
            return os.path.basename(find(s.modeldir())[0])
        except ScanError:
            return ''

    def model(s, a):
        """new model files were copied to a waiting folder: use them if they are complete"""
        from .model import find, SEARCH_MODEL, check_qwen

        t, dest = a['path'], s.modeldir()
        q, old = os.path.join(t, SEARCH_MODEL), os.path.join(dest, SEARCH_MODEL)
        if s.st['busy']:
            raise ScanError('Wait for conversion to finish before installing models.')

        def park(path):
            import tempfile
            folder = tempfile.mkdtemp(prefix='recovered-', dir=os.path.dirname(os.path.abspath(dest)))
            saved = os.path.join(folder, 'model')
            os.rename(path, saved)
            return saved

        try:
            backup = dest + '.previous'
            prior = None
            for entry in (dest, backup):
                if os.path.islink(entry) or (os.path.lexists(entry) and not os.path.isdir(entry)):
                    park(entry)
            if os.path.isdir(backup):
                if not os.path.exists(dest):
                    os.rename(backup, dest)
                else:
                    prior = os.path.join(backup, SEARCH_MODEL)
            if os.path.lexists(q):
                if os.path.islink(q) or not os.path.isfile(q):
                    raise ScanError('Choose a regular Qwen3 model file.')
                check_qwen(q)
                if len(os.listdir(t)) == 1:
                    os.makedirs(dest, exist_ok=True)
                    os.replace(q, old)
                    if prior:
                        park(backup)
                    return SEARCH_MODEL
            find(t)
            keep_live = False
            # A broken optional copy must not block a valid visual pair.
            # Link only into staging, so failure leaves the live pair intact.
            if not os.path.exists(q):
                for candidate in (old, prior):
                    if not candidate or os.path.islink(candidate) or not os.path.isfile(candidate):
                        continue
                    try:
                        check_qwen(candidate)
                        os.link(candidate, q)
                    except ScanError:
                        continue
                    except OSError:
                        # An unreadable or unlinkable live copy may still be
                        # good. Keep it intact rather than deleting it below.
                        keep_live |= candidate == old
                        continue
                    break
            saved = park(backup) if prior else None
            moved = False
            try:
                if os.path.isdir(dest):
                    os.rename(dest, backup)
                    moved = True
                os.rename(t, dest)
            except OSError:
                if moved:
                    os.rename(backup, dest)
                if saved:
                    os.rename(saved, backup)
                    os.rmdir(os.path.dirname(saved))
                raise
            if keep_live:
                park(backup)
            else:
                shutil.rmtree(backup, ignore_errors=True)
        finally:
            shutil.rmtree(t, ignore_errors=True)
        return s.modelname()

    def stop(s, a):
        s.cancel.set()
        return True

    def picture(s, a):
        p = a['page']
        im = s.src.render(p, a.get('dpi', 110), gray=False)
        b = io.BytesIO()
        im.save(b, 'JPEG', quality=82)
        return 'data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode()

    def page(s, a):
        from .export import page_text

        P = s.r.numbers if s.r else list(range(1, s.src.n + 1))
        p = a['page'] if a['page'] in P else P[0]
        i = P.index(p)
        t = None
        if s.r:
            t = page_text(s.r.pages[i], 'hyphens' in s.opt.tools) or (
                'This page could not be read: ' + s.r.errors[p]
                if p in s.r.errors
                else '[No text recognised on this page of the scan]'
            )
        return dict(page=p, prev=P[i - 1] if i else 0, next=P[i + 1] if i + 1 < len(P) else 0, of=s.src.n, text=t)

    def _go(s, text, f):
        if s.st['busy']:
            raise ScanError('Wait until the current work is finished.')
        s.cancel = threading.Event()
        s.st.update(busy=True, done=0, total=0, text=text, error='', event='')

        def run():
            ev = er = ''
            try:
                ev = f()
            except ScanError as e:
                er = str(e)
            except BaseException as e:
                if type(e).__name__ == 'Cancelled':
                    ev = dict(kind='stopped')
                else:
                    traceback.print_exc()
                    er = f'{type(e).__name__}: {e}'
            s.st.update(busy=False, event=ev, error=er, n=s.st['n'] + 1)

        threading.Thread(target=run, daemon=True).start()
        return True

    def tick(s, d, n, t):
        s.st.update(done=d, total=n, text=t)

    def language(s, a):
        from .packs import install
        return s._go('Downloading language data', lambda: dict(kind='language', code=install(a['code'], s.cancel)))

    def choose(s, a):
        P = parse_pages(a.get('pages', ''), s.src.n)

        def f():
            from .auto import choose

            r = choose(s.src, P, s.tick, s.cancel, bool(s.texts), model='slow' if s.modelname() else False)
            return dict(
                kind='choice',
                tools=r['tools'],
                langs=r['langs'],
                reasons={k: v[1] for k, v in r['reasons'].items()},
                notes=r['notes'],
                language_warning=r.get('language_warning'),
            )

        return s._go('Looking at sample pages', f)

    def options(s, a):
        from .pipeline import Options

        return Options(
            tuple(a['tools']),
            tuple(a['langs']),
            tuple(parse_pages(a.get('pages', ''), s.src.n)),
            tuple(s.texts),
            model=s.modeldir(),
            lines=a.get('lines', LINES),
            doubts=a.get('lines', LINES) or -1,
            maxtemp=77,
            lookup=bool(a.get('lookup')),
            book=a.get('book', ''),
        )

    def convert(s, a):
        from .pipeline import convert, check

        o = s.options(a)
        check(o)

        def f():
            r = convert(s.src, o, s.tick, s.cancel, ready=lambda r: s.keep(r, o))
            s.r = r
            s.opt = o
            s.keep()
            return dict(kind='converted', **s.summary())

        return s._go('Starting', f)

    def summary(s):
        from .model import sentence
        from .report import warnings_for

        n = s.r.notes
        return dict(
            pages=len(s.r.pages),
            words=n['words'],
            letters=n['letters'],
            lookup=n.get('lookup', ''),
            blank=n.get('blank', []),
            contrast=len(n.get('contrast', [])),
            fixed=len(n.get('recheck', {}).get('fixed', ())),
            review=len(n.get('review', [])),
            check=n['check'],
            review_messages=warnings_for(n),
            failed=sorted(s.r.errors),
            model=sentence(n['model']) if n.get('model') else '',
            partial=bool(n.get('model', {}).get('stopped')),
            stopped=bool(n.get('recheck', {}).get('stopped')),
        )

    def double(s, a):
        from .pipeline import recheck

        def f():
            recheck(s.src, s.r, s.opt, s.tick, s.cancel)
            s.keep()
            return dict(kind='double', **s.summary())

        return s._go('Double-checking', f)

    def confirm(s, a):
        from .model import confirm, find

        find(s.modeldir())
        n = a.get('lines', LINES)

        def f():
            confirm(
                s.src, s.r, s.opt.langs, s.modeldir(), n, 'oldspelling' in s.opt.tools, s.tick, s.cancel, 0, n or -1
            )
            s.keep()
            return dict(kind='confirmed', **s.summary())

        return s._go('Loading the model', f)

    def review(s, a):
        V = s.r.notes.get('review', [])
        i = a['i']
        if i >= len(V):
            return dict(end=True, left=len(V))
        from PIL import Image, ImageDraw
        from .model import entry

        x = V[i]
        w = x['word']
        if s.cache[0] != x['page']:
            s.cache = (x['page'], s.src.render(x['page'], 400))
        g = s.cache[1]
        x0, y0, x1, y1 = [int(k) for k in w[2:6]]
        h = max(30, y1 - y0)
        X, Y = max(0, x0 - 5 * h), max(0, y0 - 2 * h)
        im = Image.fromarray(g[Y : y1 + 2 * h, X : x1 + 5 * h]).convert('RGB')
        ImageDraw.Draw(im).rectangle((x0 - X - 8, y0 - Y - 8, x1 - X + 8, y1 - Y + 8), outline=(28, 113, 216), width=4)
        b = io.BytesIO()
        im.save(b, 'JPEG', quality=85)
        return dict(
            end=False,
            left=len(V),
            page=x['page'],
            now=w[0],
            suggest=entry(x)[0],
            why=entry(x)[1],
            image='data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode(),
        )

    def settle(s, a):
        x = s.r.notes['review'].pop(a['i'])
        t = ' '.join((a.get('text') or '').split())
        if t:
            x['word'][0] = t
        s.keep()
        return len(s.r.notes['review'])

    def export(s, a):
        from .report import save

        save(s.r, s.src, s.opt, a['path'])
        if a['path'].lower().endswith(('.pdf', '.zip')):
            return '\n'.join(s.r.notes.get('pdf_warnings', [])[:5])
        return ''

    def issue(s, a):
        from .report import issue

        return issue(bool(a.get('scan')), s.r, getattr(s, 'opt', None))

    def cleanfile(s, a=None):
        return os.path.join(os.path.dirname(s.kept()), 'clean-copy.pdf')

    def clean(s, a):
        """a copy without text waits in the app's own space until the window has asked where to save it"""
        from .clean import save

        P = parse_pages(a.get('pages', ''), s.src.n)

        def f():
            e = save(s.src, s.cleanfile(), P, a['colour'], progress=s.tick, cancel=s.cancel, maxtemp=77, title=s.name)
            return dict(kind='clean', pages=len(P) - len(e), failed=sorted(e))

        return s._go('Starting', f)

    def perplexity(s, a):
        """scan and text for Perplexity: separate files, or one .zip where only one can be passed on"""
        from . import perplexity as X

        shutil.rmtree(a['dir'], ignore_errors=True)
        os.makedirs(a['dir'])
        P = X.files(s.r, s.src, 'hyphens' in s.opt.tools, a['dir'])
        w = X.large(P)
        if w:
            shutil.rmtree(a['dir'], ignore_errors=True)
            raise ScanError(w)
        if a.get('zip'):
            # The Android provider grants access to one named file in a child directory.
            folder = os.path.join(a['dir'], 'archive')
            os.makedirs(folder, exist_ok=True)
            z = os.path.join(folder, os.path.basename(os.path.dirname(P[0])) + '.zip')
            X.packed(P, z)
            shutil.rmtree(os.path.dirname(P[0]))
            return [z]
        return P


A = App()


def call(name, arg='{}'):
    if name.startswith('_') or name in (
        'tick',
        'summary',
        'options',
        'scan',
        'modeldir',
        'kept',
        'keep',
        'restore',
        'own',
    ):
        return json.dumps(dict(error='Unknown call'))
    try:
        return json.dumps(dict(ok=getattr(A, name)(json.loads(arg or '{}'))), ensure_ascii=False)
    except ScanError as e:
        return json.dumps(dict(error=str(e)))
    except Exception as e:
        traceback.print_exc()
        return json.dumps(dict(error=f'{type(e).__name__}: {e}'))
