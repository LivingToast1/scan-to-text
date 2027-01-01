"""Run from the main folder: python3 -m unittest discover -s tests   (needs Tesseract and its language data)"""

import json, os, pathlib, subprocess, sys, tempfile, unittest, zipfile

H = os.path.dirname(os.path.abspath(__file__))
CMD = os.environ.get('SCANTOTEXT_COMMAND', '').split() or [sys.executable, '-m', 'scantotext']
if CMD[0] == '/usr/bin/scan-to-text':
    sys.path.insert(0, '/usr/lib/scan-to-text')


def run(*a):
    return subprocess.run([*CMD, *a], capture_output=True, text=True, cwd=os.path.dirname(H))


class Program(unittest.TestCase):
    @unittest.skipIf(
        bool(os.environ.get('SCANTOTEXT_COMMAND')) and CMD[0] != '/usr/bin/scan-to-text',
        'requires PDF authoring dependencies',
    )
    def test_layer(self):
        from fpdf import FPDF
        from PIL import Image, ImageDraw, ImageFont
        from scantotext.engine.mkpdf import F

        with tempfile.TemporaryDirectory() as d:
            doc = FPDF(unit='pt', format='letter')
            line = 'The leaves of this book contain a short history of the church.'
            im = Image.new('RGB', (1224, 1584), 'white')
            draw = ImageDraw.Draw(im)
            font = ImageFont.truetype(F, 29)
            for y in range(200, 700, 50):
                draw.text((100, y), line, fill='black', font=font)
            for k in range(3):
                doc.add_page()
                doc.set_font('Helvetica', size=14)
                if k != 2:
                    for y in range(100, 350, 25):
                        doc.text(50, y, line if not k else 'An entirely unrelated sentence about boats in a harbour.')
                doc.image(im, 0, 0, 612, 792)
            doc.output(d + '/mixed.pdf')
            r = run('convert', d + '/mixed.pdf', '--level', '4', '--json', '-o', d + '/out.pdf', '-o', d + '/out.txt')
            self.assertEqual(r.returncode, 0, r.stderr)
            report = json.loads(r.stdout)
            self.assertEqual(report['extracted'], [1])
            self.assertEqual(report['verified_pdf_text'], [1])
            text = pathlib.Path(d + '/out.txt').read_text()
            self.assertNotIn('harbour', text)
            self.assertGreaterEqual(text.count('leaves'), 27)
            r = run(
                'convert',
                d + '/mixed.pdf',
                '--level',
                '1',
                '--pages',
                '1',
                '--force-ocr',
                '--json',
                '-o',
                d + '/fresh.pdf',
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['extracted'], [])

    def convert(self, n, *a):
        with tempfile.TemporaryDirectory() as d:
            o = [d + '/x' + e for e in ('.txt', '.pdf', '.odt')]
            r = run('convert', f'{H}/{n}.pdf', '--auto', '--json', *a, *[x for f in o for x in ('-o', f)])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(pathlib.Path(o[1]).read_bytes()[:5], b'%PDF-')
            z = zipfile.ZipFile(o[2])
            self.assertEqual(z.namelist()[0], 'mimetype')
            self.assertIn('content.xml', z.namelist())
            return json.loads(r.stdout), ' '.join(pathlib.Path(o[0]).read_text('utf8').split())

    def test_english(self):
        r, t = self.convert('english')
        self.assertEqual(r['languages'], ['eng'])
        self.assertGreater(r['words'], 100)

    def test_latin(self):
        r, t = self.convert('latin')
        self.assertIn('lat', r['languages'])

    def test_columns(self):
        r, t = self.convert('columns')
        self.assertIn('columns', r['tools'])
        self.assertIn(
            'They follow the order of synagogue usages. The reading of the Old Testament was not the only reminiscence of the synagogue.',
            t,
        )

    def test_scan_kept(self):
        r = run('convert', H + '/english.pdf', '-o', H + '/english.pdf')
        self.assertEqual(r.returncode, 2)

    def test_wrong_use(self):
        self.assertEqual(run('convert', 'missing.pdf', '-o', '/tmp/x.odt').returncode, 2)
        self.assertEqual(run('convert', H + '/english.pdf', '--tools', 'nonsense', '-o', '/tmp/x.odt').returncode, 2)

    def test_tools(self):
        self.assertEqual(len(json.loads(run('tools', '--json').stdout)['tools']), 15)

    def test_doublecheck(self):
        r, t = self.convert('latin', '--with', 'doublecheck')
        self.assertIn('double_check', r)
        self.assertFalse(r['double_check']['failed'])

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_rules(self):
        sys.path.insert(0, os.path.dirname(H))
        from scantotext.engine import recheck as K

        L = K.lexicon(('eng', 'lat'))
        self.assertEqual(K.settle('sunary', ['sundry'] * 3, None, L, False)[0], 'sundry')
        self.assertIsNone(K.settle('understanded', [], 'understood', L, False)[0])
        self.assertIsNone(K.settle('Locuste', [], 'Locusta', L, False)[0])

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_model_folder(self):
        sys.path.insert(0, os.path.dirname(H))
        from scantotext.model import find, FILES
        from scantotext.source import ScanError

        def says(d, t):
            with self.assertRaises(ScanError) as e:
                find(d)
            self.assertIn(t, str(e.exception))

        def put(d, k, n):
            with open(d + '/' + k['name'], 'wb') as f:
                f.truncate(n)

        with tempfile.TemporaryDirectory() as d:
            m, q = FILES
            says(d, 'no model file')
            put(d, m, m['size'])
            says(d, 'picture part is missing')
            put(d, q, 1000)
            says(d, 'not complete')
            put(d, q, q['size'])
            self.assertEqual([os.path.basename(x) for x in find(d)], [m['name'], q['name']])  # quick look: size only
            from scantotext import registry

            self.assertEqual(registry.status(d + '/' + m['name']), 'failed')  # the loader hashes and refuses it
            os.remove(d + '/' + m['name'])
            says(d, 'model file itself is missing')

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_photographs(self):
        sys.path.insert(0, os.path.dirname(H))
        import numpy as np
        from PIL import Image
        from scantotext import mobile, photo
        from scantotext.pipeline import unreliable

        self.assertTrue(unreliable([('body', [(0, [['x', 32]] * 50)])]))
        self.assertFalse(unreliable([('body', [(0, [['x', 94]] * 50)])]))
        self.assertFalse(unreliable([('body', [(0, [['x', 32]] * 5)])]))
        from scantotext.source import Source

        with tempfile.TemporaryDirectory() as top:
            d = top + '/photos'
            os.mkdir(d)
            q = Source(H + '/english.pdf')
            g = q.render(1, 300)
            q.close()
            h, w = g.shape
            im = Image.fromarray(np.minimum(g, 235))
            W, Hh = w * 5 // 4, h * 5 // 4
            Q = np.array([(0.12, 0.1), (0.86, 0.14), (0.92, 0.93), (0.08, 0.9)]) * [W, Hh]
            A = []
            b = []
            for (X, Y), (x, y) in zip([(0, 0), (w, 0), (w, h), (0, h)], Q):
                A += [[x, y, 1, 0, 0, 0, -X * x, -X * y], [0, 0, 0, x, y, 1, -Y * x, -Y * y]]
                b += [X, Y]
            t = im.transform(
                (W, Hh),
                Image.PERSPECTIVE,
                tuple(np.linalg.solve(np.array(A, float), np.array(b, float))),
                Image.BICUBIC,
                fillcolor=60,
            )
            c = photo.corners(t)
            self.assertIsNotNone(c)
            self.assertLess(np.abs(c * [W, Hh] - Q).max(), 0.02 * Hh)
            from unittest.mock import patch

            with patch.object(photo, 'pitch', return_value=0), patch.object(photo, 'corners', return_value=c):
                aligned, dpi, note = photo.page(t)
                self.assertAlmostEqual(dpi, aligned.height / 9.5)
                self.assertFalse(note['lines'])
            blank = Image.new('L', (960, 1280), 255)
            self.assertFalse(photo.flatten(blank, blank.height / 60)[1])
            self.assertFalse(photo.looks(blank, rotated=True))
            sideways = blank.transpose(Image.Transpose.ROTATE_90)

            def words(n):
                return [(0, [['print', 90]] * n)]

            for scores, expected in [([0, 85, 10], 90), ([1, 12, 80], 270), ([2, 18, 19], 0), ([35], 0)]:
                with patch('scantotext.engine.ocrlib.tess', side_effect=list(map(words, scores))):
                    self.assertEqual(photo.sideways(sideways), expected)
            with patch.object(photo, 'flat', return_value=False), patch.object(photo, 'pitch', return_value=0):
                self.assertTrue(photo.looks(t, rotated=True))
                self.assertFalse(photo.looks(t))
            Image.fromarray(g).save(d + '/scan.jpg', dpi=(300, 300))
            s = Source(d + '/scan.jpg')
            s.render(1, 300)
            self.assertEqual(s.kept, {})
            s.close()  # an ordinary scan is left alone
            os.environ['SCANTOTEXT_PHOTOS'] = d
            call = lambda n, **a: json.loads(mobile.call(n, json.dumps(a)))
            N = [f'photo_{i}.jpg' for i in range(12)]
            for n in N:
                t.save(d + '/' + n)
            self.assertEqual(call('photoadd', files=[[n, n] for n in N[::-1]])['ok'], N)
            O = N[::-1]
            self.assertEqual(call('photoorder', names=O)['ok'], O)
            self.assertEqual(call('photo', name=N[0])['ok']['warn'], '')
            self.assertEqual(call('photoorder', names=O[1:], gone=O[:1])['ok'], O[1:])
            self.assertFalse(os.path.exists(d + '/' + O[0]))
            self.assertEqual(call('photouse')['ok']['pages'], 11)
            self.assertEqual([os.path.basename(p) for p, _ in mobile.A.src.pages], O[1:])
            mobile.A.src.close()
            mobile.A.src = None

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_facing_page(self):
        """a close photograph with a strip of the facing page, left or right: only the page itself is kept, and its lines are level"""
        import sys, tempfile, json
        import numpy as np
        from PIL import Image

        sys.path.insert(0, os.path.dirname(H))
        from scantotext import mobile, photo
        from scantotext.source import Source

        q = Source(H + '/english.pdf')
        g = np.minimum(q.render(1, 300), 235)
        q.close()
        q = Source(H + '/latin.pdf')
        f = np.minimum(np.asarray(Image.fromarray(q.render(1, 300)).resize(g.shape[::-1])), 235)
        q.close()
        h, w = g.shape

        def bend(a, d):
            return np.stack([np.pad(a[:, i], (d[i], 0), constant_values=60)[:h] for i in range(a.shape[1])], 1)

        for side in ('right', 'left'):
            a, b = (g, f) if side == 'right' else (g[:, ::-1], f[:, ::-1])
            t = np.linspace(0, 1, w)
            c = np.clip((t - 0.6) / 0.4, 0, 1)
            n = w // 4
            u = np.linspace(0, 1, n)
            a = bend(a, (c**2.5 * 0.03 * h).astype(int)) * (1 - 0.6 * c**8)
            b = bend(b[:, w // 8 : w // 8 + n], ((1 - u) ** 1.3 * 0.1 * h).astype(int)) * (
                0.4 + 0.5 * np.clip(u * 3, 0, 1) ** 0.5
            )
            a = np.concatenate([a, b], 1)[h // 50 : -h // 50, w // 60 :]
            if side == 'left':
                a = a[:, ::-1]
            im = Image.fromarray(a.astype(np.uint8))
            B = photo.binding(im)
            self.assertIsNotNone(B, side)
            self.assertEqual(B[0], side)
            self.assertLess(
                abs(
                    float(np.median(B[1])) - (w - w // 60) / a.shape[1]
                    if side == 'right'
                    else float(np.median(B[1])) - n / a.shape[1]
                ),
                0.02,
            )
            o, d, k = photo.page(im)
            self.assertTrue(k['facing'])
            self.assertFalse(k['two'])
            self.assertLess(o.width, 1.1 * w)
        q = Source(H + '/columns.pdf')
        self.assertIsNone(photo.binding(Image.fromarray(q.render(1, 300))))
        q.close()
        self.assertIsNone(photo.binding(Image.fromarray(g)))  # flat pages have no fold
        with tempfile.TemporaryDirectory() as d:  # a photograph is prepared once and then taken from the stored copy
            os.environ['SCANTOTEXT_PHOTOS'] = d
            f = d + '/photo_1.jpg'
            im.save(f)
            real = photo.page
            N = []
            photo.page = lambda im: (N.append(1), real(im))[1]
            try:
                call = lambda n, **a: json.loads(mobile.call(n, json.dumps(a)))['ok']
                call('photoadd', files=[['photo_1.jpg', 'a']])
                call('photo', name='photo_1.jpg')
                call('photouse')
                call('picture', page=1)
                self.assertEqual(len(N), 1)
                mobile.A.src.close()
                mobile.A.src = None
                self.assertEqual(
                    sorted(os.listdir(d)),
                    ['order.json', 'photo_1.jpg', 'photo_1.jpg.note', 'photo_1.jpg.page', 'photo_1.jpg.small'],
                )
                call('photoorder', names=[], gone=['photo_1.jpg'])
                self.assertEqual(os.listdir(d), ['order.json'])
            finally:
                photo.page = real

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_text_survives(self):
        sys.path.insert(0, os.path.dirname(H))
        import time
        from scantotext import mobile

        with tempfile.TemporaryDirectory() as top:
            os.environ.update(SCANTOTEXT_PHOTOS=top + '/photos', SCANTOTEXT_MODEL=top + '/model')
            os.mkdir(top + '/photos')

            def call(n, **a):
                r = json.loads(mobile.call(n, json.dumps(a)))
                self.assertIn('ok', r, r)
                return r['ok']

            mobile.A = mobile.App()
            self.assertIsNone(call('info')['scan'])
            call('open', paths=[H + '/english.pdf'], name='A book')
            call('convert', tools=[], langs=['eng'])
            while call('status')['busy']:
                time.sleep(0.2)
            self.assertEqual(call('status')['error'], '')
            t = call('page', page=1)['text']
            self.assertGreater(len(t), 500)
            mobile.A.src.close()
            mobile.A = mobile.App()
            self.assertEqual(call('info')['scan'], dict(name='A book', pages=1, pdf=True))
            self.assertTrue(call('status')['result'])
            self.assertEqual(call('page', page=1)['text'], t)
            call('export', path=top + '/x.odt')
            call('open', paths=[H + '/latin.pdf'])
            self.assertFalse(os.path.exists(mobile.A.kept()))
            mobile.A.src.close()
            mobile.A = mobile.App()

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_batches(self):
        """many pictures in one start of Tesseract give what each gives alone"""
        sys.path.insert(0, os.path.dirname(H))
        from scantotext.engine import ocrlib, recheck
        from scantotext.source import Source

        s = Source(H + '/latin.pdf')
        g = s.render(1, 400)
        s.close()
        L = [l for _, X in ocrlib.page(g, 'lat') for _, l in X][:6]
        self.assertEqual(len(L), 6)
        C = [recheck.strip(g, l) for l in L]
        blank = C[0] * 0 + 255
        C.insert(2, blank)  # a picture without print must not shift the others
        self.assertEqual(ocrlib.tess_many(C, 'lat', 7, 400), [ocrlib.tess(c, 'lat', 7, 400) for c in C])
        self.assertEqual(ocrlib.tess_many([], 'lat', 7), [])

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_model_check(self):
        """a stopped check keeps the text, the number of lines is limited, and a phone does not switch the model on by itself"""
        sys.path.insert(0, os.path.dirname(H))
        import threading
        from scantotext import auto, model, pipeline
        from scantotext.source import Source

        read = []
        stop = threading.Event()
        after = [99]

        class Fake:
            name = 'fake'

            def __init__(s, path, cancel=None):
                pass

            def read(s, a):
                read.append(1)
                if len(read) >= after[0]:
                    stop.set()
                return ''

            def close(s):
                pass

        old = model.Reader, model.find, model.engine
        model.Reader = Fake
        model.find = lambda p: ('m', 'q')
        model.engine = lambda: 'e'
        try:
            s = Source(H + '/latin.pdf')
            early = []
            o = pipeline.Options(('doublecheck', 'confirm'), ('lat',), lines=4, doubts=3, maxtemp=0)
            r = pipeline.convert(s, o, cancel=stop, ready=early.append)
            self.assertIs(early[0], r)
            self.assertGreater(len(r.notes['review']), 0)
            self.assertLessEqual(len(read), 7)
            self.assertEqual(r.notes['model']['lines'], 4)
            self.assertFalse(r.notes['model']['stopped'])
            read.clear()
            after[0] = 2
            r = pipeline.convert(s, o, cancel=stop)
            self.assertEqual(len(read), 2)
            self.assertTrue(r.notes['model']['stopped'])
            self.assertIsNone(r.notes['model']['percent'])
            self.assertGreater(r.notes['words'], 100)
            self.assertIn('stopped after 2 of', model.sentence(r.notes['model']))
            with self.assertRaises(pipeline.Cancelled):
                pipeline.convert(s, o, cancel=stop)  # stopped before the text was complete
            s.close()
        finally:
            model.Reader, model.find, model.engine = old
        page = dict(
            page=1,
            words=300,
            angle=0,
            conf=90,
            margin=0,
            foot=0,
            height=9,
            small=8,
            ruled=0,
            mark=False,
            old=0,
            lang={l: (90 if l == 'eng' else 0) for l in auto.FW},
            greek=0,
            poly=0,
            hyph=0,
            two=False,
            missed=0,
            native=300,
            stored=0,
        )
        self.assertNotIn('confirm', auto.decide([page], model='slow')['tools'])
        self.assertIn('confirm', auto.decide([page], model=True)['tools'])

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_flyers(self):
        """each item of a list is a paragraph, light print on dark ground is read, and noise read from a picture is not shown"""
        sys.path.insert(0, os.path.dirname(H))
        from PIL import Image, ImageDraw, ImageFont
        from scantotext import pipeline
        from scantotext.engine import flyers
        from scantotext.export import page_text
        from scantotext.source import Source

        F = os.path.join(os.path.dirname(H), 'scantotext', 'data', 'DejaVuSerif.ttf')
        small, large = ImageFont.truetype(F, 30), ImageFont.truetype(F, 46)
        A = ['Gloves and a small hand trowel', 'Seeds or cuttings to share', 'Sturdy shoes']

        def flyer(ink, ground, mark):
            im = Image.new('L', (1275, 1650), ground)
            d = ImageDraw.Draw(im)
            d.text((110, 100), 'Spring Garden Workshop', font=large, fill=ink)
            d.text((110, 220), 'Join us on Saturday for a morning of planting. I will', font=small, fill=ink)
            d.text((110, 262), 'confirm the exact time once the hall is booked.', font=small, fill=ink)
            for i, t in enumerate(A):
                if mark:
                    d.text((130, 350 + 42 * i), mark, font=small, fill=ink)
                else:
                    d.text((120, 350 + 42 * i), f'{i + 1}.', font=small, fill=ink)
                d.text((180, 350 + 42 * i), t, font=small, fill=ink)
            d.text((110, 520), 'Parking is free on the north side of the bridge.', font=small, fill=ink)
            return im

        def text(im):
            with tempfile.TemporaryDirectory() as d:
                im.save(d + '/x.png')
                s = Source(d + '/x.png')
                r = pipeline.convert(s, pipeline.Options(('straighten', 'repair', 'clean', 'hyphens'), maxtemp=0))
                s.close()
            self.assertEqual(r.errors, {})
            return page_text(r.pages[0]).split('\n\n')

        for ink, ground in ((20, 250), (245, 25), (250, 110)):
            t = text(flyer(ink, ground, '•'))
            for a in A:
                self.assertIn('• ' + a, t)
            self.assertIn('I will confirm the exact time', ' '.join(t))
            self.assertTrue(t[-1].startswith('Parking'), t)
        t = text(flyer(20, 250, ''))
        for i, a in enumerate(A):
            self.assertIn(f'{i + 1}. {a}', t)

        page = lambda t, c: [('body', [[(1, 0, 0), [[w, c, 0, 0, 9, 9] for w in t.split()]]])]
        self.assertTrue(flyers.nonsense(page('ny “tlie ata coe / bocce mage oe awe', 40)))
        for t in ('Finis', 'Caput primum de Trinitate', 'ἐν ἀρχῇ ἦν ὁ λόγος', 'Of the Vnitie of the Churche', '137'):
            self.assertFalse(flyers.nonsense(page(t, 82)), t)
        s = Source(H + '/latin.pdf')
        g = s.render(1, 400)
        s.close()
        self.assertIs(pipeline.upright(g, ('clean',), 'lat'), g)  # an ordinary page is left alone

    def test_levels(self):
        """the slider sets only the tools that decide speed, and follows the switches"""
        from scantotext.tools import DEFAULT, LEVELS, PACE, level, paced

        self.assertEqual(level(DEFAULT), 3)
        for i in range(1, len(LEVELS) + 1):
            t = paced(['columns', 'confirm', *DEFAULT], i)
            self.assertEqual(level(t), i)
            self.assertEqual(set(t) - PACE, {'columns', 'confirm'})
        self.assertEqual(level(['letters']), 0)

    def test_perplexity(self):
        """the files for a check hold the same pages in the same order, and the scan stays as it was"""
        from scantotext import perplexity as X
        from scantotext.source import Source
        from PIL import Image
        from scantotext.pipeline import Result

        page = [('body', [[(1, 0, 0), [['word', 90, 0, 0, 9, 9]]]])]
        v = dict(page=3, old='tbe', suggest='the', why='double-check')
        with tempfile.TemporaryDirectory() as d:
            import pypdfium2 as P

            n = P.PdfDocument.new()
            [n.new_page(300 + i, 500) for i in range(4)]
            n.save(d + '/a book.pdf')
            n.close()
            s = Source(d + '/a book.pdf')
            from scantotext.mobile import App
            from scantotext.pipeline import Options

            app = App()
            app.src, app.r, app.opt = s, Result('a', [2, 3], [page, page]), Options()
            root = pathlib.Path(d, 'perplexity')
            bundle = pathlib.Path(app.perplexity({'dir': str(root), 'zip': True})[0])
            self.assertEqual(bundle.parent.parent, root)
            with zipfile.ZipFile(bundle) as check:
                self.assertIsNone(check.testzip())
                self.assertEqual(len(check.namelist()), 2)
            p = X.files(Result('a', [2, 3], [page, page], dict(review=[v])), s, True, d)
            self.assertEqual([os.path.basename(x)[7:] for x in p], ['scan.pdf', 'text.txt', 'doubtful words.tsv'])
            q = P.PdfDocument(p[0])
            self.assertEqual([round(x.get_width()) for x in q], [301, 302])
            q.close()
            with open(p[1], encoding='utf8') as f:
                self.assertEqual([l for l in f if l[0] == '['], ['[Scan page 2]\n', '[Scan page 3]\n'])
            with open(p[2], encoding='utf8') as f:
                self.assertIn('3\ttbe\tthe\t', f.read())
            q = X.files(Result('a', [1, 2, 3, 4], [page] * 4), s, True, d)  # a second folder, the first is kept
            s.close()
            self.assertEqual(len(q), 2)
            with open(q[0], 'rb') as a, open(d + '/a book.pdf', 'rb') as b:
                self.assertEqual(a.read(), b.read())
            X.packed(p, d + '/x.zip')
            with zipfile.ZipFile(d + '/x.zip') as z:
                self.assertEqual(len(z.namelist()), 3)
            for i, m in enumerate(('1', 'RGB', 'P')):
                Image.new(m, (600, 900)).save(f'{d}/p{i}.png')
            s = Source([f'{d}/p{i}.png' for i in range(3)])
            p = X.files(Result('a', [1, 3], [page] * 2), s, True, d)
            s.close()
            q = P.PdfDocument(p[0])
            self.assertEqual(len(q), 2)
            q.close()

    @unittest.skipIf(
        bool(os.environ.get('SCANTOTEXT_COMMAND')) and CMD[0] != '/usr/bin/scan-to-text',
        'requires PDF rendering dependencies',
    )
    def test_clean_copy(self):
        """pictures only: without Tesseract, without text, in the size of the scan, level, and with black print on white"""
        import zipfile
        import numpy as np
        import pypdfium2 as P
        from PIL import Image, ImageDraw
        from scantotext.engine.twocol import angle

        env = dict(os.environ, SCANTOTEXT_TESSERACT='/nonexistent')
        go = lambda *a: subprocess.run(
            [*CMD, 'convert', *a, '--mode', 'image'], env=env, capture_output=True, text=True
        )
        with tempfile.TemporaryDirectory() as d:
            im = Image.new('RGB', (1700, 2200), (236, 226, 200))
            q = ImageDraw.Draw(im)
            for y in range(250, 1950, 50):
                for x in range(200, 1450, 90):
                    q.rectangle((x, y, x + 60, y + 18), fill=(30, 20, 20))
            q.rectangle((200, 100, 500, 180), fill=(200, 30, 30))
            im.rotate(1.5, Image.BICUBIC, fillcolor=(236, 226, 200)).save(d + '/a.png', dpi=(200, 200))
            for c in ('gray', 'color', 'bw'):
                r = go(d + '/a.png', '--color-mode', c, '-o', f'{d}/{c}.pdf')
                self.assertEqual(r.returncode, 0, r.stderr)
                s = P.PdfDocument(f'{d}/{c}.pdf')
                self.assertEqual(s[0].get_textpage().get_text_range().strip(), '')
                self.assertLess(abs(s[0].get_width() - 612) + abs(s[0].get_height() - 792), 60)
                p = s[0].render(scale=200 / 72).to_pil()
                s.close()
                a = np.asarray(p.convert('L'))
                self.assertGreater(np.median(a), 180, c)
                self.assertLess(np.percentile(a, 2), 80, c)
                self.assertLess(abs(angle(a)), 0.3, c)
                r, g, b = np.asarray(p.convert('RGB'), int).transpose(2, 0, 1)
                self.assertEqual(bool((r - g > 100).sum() > 5000), c == 'color')
            r = go(d + '/a.png', '--color-mode', 'bw', '-o', d + '/a.zip')
            self.assertEqual(r.returncode, 0, r.stderr)
            with zipfile.ZipFile(d + '/a.zip') as z:
                self.assertEqual(z.namelist(), ['page_00001.png'])
            for a in (('--tools', 'columns'), ('--auto',), ('--work', d), ('--quality', '5')):
                self.assertEqual(go(d + '/a.png', *a, '-o', d + '/b.pdf').returncode, 2, a)
            self.assertEqual(go(d + '/a.png', '-o', d + '/b.odt').returncode, 2)
            self.assertFalse([f for f in os.listdir(d) if f[0] == 'b' and f != 'bw.pdf'])

    @unittest.skipIf(
        bool(os.environ.get('SCANTOTEXT_COMMAND')) and CMD[0] != '/usr/bin/scan-to-text', 'requires image dependencies'
    )
    def test_clean_without_libtiff(self):
        """as on Android: black and white is then stored in another way"""
        from unittest import mock
        import numpy as np
        from PIL import Image
        from scantotext import clean

        im = Image.fromarray(np.tile(np.uint8([[255] * 30 + [0] * 10]), (400, 10)))
        self.assertIn('CCITT', clean.packed(im, 'bw', 300, 85)[2])
        own = Image.Image.save
        no = lambda s, f, *a, **k: (
            (_ for _ in ()).throw(OSError('no libtiff')) if a and a[0] == 'TIFF' else own(s, f, *a, **k)
        )
        with mock.patch.object(Image.Image, 'save', no):
            q = clean.packed(im, 'bw', 300, 85)
        self.assertIn('Flate', q[2])
        self.assertTrue(q[3])


if __name__ == '__main__':
    unittest.main()
