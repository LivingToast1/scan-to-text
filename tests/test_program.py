"""Run from the main folder: python3 -m unittest discover -s tests   (needs Tesseract and its language data)"""

import json, os, pathlib, subprocess, sys, tempfile, unittest, zipfile

H = os.path.dirname(os.path.abspath(__file__))
CMD = os.environ.get('SCANTOTEXT_COMMAND', '').split() or [sys.executable, '-m', 'scantotext']


def run(*a):
    return subprocess.run([*CMD, *a], capture_output=True, text=True, cwd=os.path.dirname(H))


class Program(unittest.TestCase):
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
            self.assertEqual([os.path.basename(x) for x in find(d)], [m['name'], q['name']])
            os.remove(d + '/' + m['name'])
            says(d, 'model file itself is missing')

    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'), 'needs the source folder')
    def test_photographs(self):
        sys.path.insert(0, os.path.dirname(H))
        import numpy as np
        from PIL import Image
        from scantotext import mobile, photo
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
            self.assertEqual(call('info')['scan'], dict(name='A book', pages=1))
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


if __name__ == '__main__':
    unittest.main()
