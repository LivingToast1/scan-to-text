import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from scantotext import clean, mobile, photo


class Efficiency(unittest.TestCase):
    def test_recovery_hint(self):
        app = mobile.App()
        app.looked = True
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, 'modeldir', return_value=tmp + '/parent/model'):
            parent = Path(tmp, 'parent')
            self.assertFalse(app.info({})['recovered'])
            parent.touch()
            self.assertFalse(app.info({})['recovered'])
            parent.unlink()
            parent.mkdir()
            (parent / 'recovered-ok').mkdir()
            self.assertTrue(app.info({})['recovered'])
            with patch.object(os, 'scandir', side_effect=PermissionError):
                self.assertFalse(app.has_recovered_models())

    def test_cold_import(self):
        subprocess.run([sys.executable, '-c', 'import sys; from scantotext import layer, export; '
                        'assert not {"fpdf", "scantotext.engine.correct"}.intersection(sys.modules)'], check=True)

    def test_target_encoders(self):
        im = Image.fromarray(np.random.default_rng(9).integers(0, 256, (320, 401), dtype=np.uint8))
        save = Image.Image.save
        for fallback in (False, True):
            calls = []

            def record(pic, stream, fmt, **options):
                calls.append(fmt)
                if fallback and fmt == 'TIFF':
                    raise OSError('no libtiff')
                save(pic, stream, fmt, **options)

            with patch.object(Image.Image, 'save', record):
                both = clean.packed(im, 'bw', 300, 85)
                calls.clear()
                pdf = clean.packed(im, 'bw', 300, 85, 'pdf')
                self.assertEqual(calls, ['TIFF'])
                self.assertIsNone(pdf[0])
                self.assertEqual(pdf[1:], both[1:])
                calls.clear()
                png = clean.packed(im, 'bw', 300, 85, 'zip')
                self.assertEqual(calls, ['PNG'])
                self.assertEqual(png, (*both[:2], None, None))
                with Image.open(io.BytesIO(png[0])) as result:
                    np.testing.assert_array_equal(result, clean.black(np.asarray(im), 300))
        for mode, color in [('L', 'gray'), ('RGB', 'color')]:
            args = im.convert(mode), color, 300, 85
            for target in ('pdf', 'zip'):
                self.assertEqual(clean.packed(*args, target), clean.packed(*args))

    def test_fold_wrap(self):
        for w, f in [(200, 10), (401, 20), (600, 30), (1021, 51)]:
            q = np.random.default_rng(w).random((10, w))
            for side, actual in zip((1, -1), photo._fold_maxima(q, f)):
                expected = np.max([np.roll(q, side * j, 1) for j in range(3, f)], 0)
                np.testing.assert_array_equal(actual, expected)

    def test_threshold_reference(self):
        for h, w, dpi in [(320, 401, 300), (55, 37, 400), (1, 9, 72),
                          (1032, 565, 400), (1031, 563, 300), (512, 511, 150), (264, 111, 600)]:
            page = np.random.default_rng(23).integers(0, 256, (h, w), dtype=np.uint8)
            a = page.astype(np.float32)
            n = max(1, round(dpi / 9 / 8))

            def soft(x):
                small = Image.fromarray(x).resize((max(1, w // 8), max(1, h // 8)), Image.BOX)
                buf = np.pad(np.asarray(small, np.float64), n, mode='edge')
                means = np.lib.stride_tricks.sliding_window_view(buf, (2*n+1, 2*n+1)).mean((-2, -1))
                return np.asarray(Image.fromarray(means.astype(np.float32)).resize((w, h), Image.BILINEAR))

            m = soft(a)
            d = np.sqrt(np.maximum(soft(a * a) - m * m, 0))
            np.testing.assert_array_equal(clean.black(page, dpi), a > m * (1 + 0.18 * (d / 128 - 1)))

    def test_batched_coordinates_and_ties(self):
        from scantotext.engine import columns

        def read(images, lang, psm, dpi):
            return [[((1, 1, 1), [['example', 99, 24, 24, 60, 36]])] for _ in images]

        q = np.zeros((60, 160), np.uint8)
        rows = [(50, [], 0, 33, q), (110, [], 0, 93, q)]
        for dpi, count in [(400, 3), (300, 2)]:
            out = []
            with patch.object(columns, 'tess_many', side_effect=read) as calls:
                self.assertEqual(columns._patch_rows(rows, out, 'eng', dpi, 20), 2)
                self.assertEqual(calls.call_count, count)
            self.assertEqual([o[2][0][2:] for o in out], [[4, 37, 40, 49], [4, 97, 40, 109]])

    def test_patch_modes(self):
        from scantotext.engine import columns

        img = np.full((150, 200), 255, dtype=np.uint8)
        img[82:100, 10:190] = 0
        for dpi in (300, 400):
            calls = []

            def read(m, lang, psm, z):
                calls.append((psm, z))
                return [((1, 1, 1), [['example', 98, 22, 24, 80, 40]])] if psm == 6 else []

            with patch.object(columns, 'tess', read), patch.object(columns, 'baselines', return_value=[100]), \
                    patch.object(columns, 'ink', return_value=img == 0):
                columns.column(img, 'eng', dpi, ((6, dpi),))
            self.assertEqual(calls, [(6, dpi)] + ([(7, 400)] if dpi == 400 else []) + [(7, 300), (13, 300)])
