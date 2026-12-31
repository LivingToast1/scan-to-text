import random, unittest
from unittest.mock import Mock, patch

import numpy as np
from scantotext import pipeline
from scantotext.engine import columns, letterfix, ocrlib, recheck


class ToolEngine(unittest.TestCase):
    def test_compare_requires_twenty_unique_anchors(self):
        words = [f'word{i}' for i in range(24)]
        self.assertIsNone(pipeline.place(words[:-1], words))
        self.assertIsNone(pipeline.place(words * 3, words))
        self.assertIsNone(pipeline.place(words, list(reversed(words))))
        marked = [word.upper() for word in words]
        self.assertEqual(pipeline.place(marked, words).split(), ['0'] * 6 + marked + ['0'] * 6)

    def test_join_switch_preserves_compounds(self):
        from scantotext.engine.mkpdf import paras

        page = [('body', [((1, 1, i), [[text]]) for i, text in enumerate(['state-', 'ment well-', 'known'])])]
        self.assertEqual(paras(page, True), [('body', ['statement well-known'])])
        self.assertEqual(paras(page, False), [('body', ['state- ment well- known'])])

    def test_confirm_limits_reads_and_closes_reader(self):
        from scantotext import model

        src = Mock()
        src.render.return_value = np.full((400, 300), 255, np.uint8)
        rows = [((1, 1, i), [['liber', 95, 20, y, 130, y + 20]]) for i, y in enumerate(range(30, 350, 40))]
        result = pipeline.Result('test', [1], [[('body', rows)]])
        with patch.object(model, 'Reader') as reader, patch.object(letterfix, 'load'):
            reader.return_value.read.return_value = 'liber'
            report = model.confirm(src, result, ('lat',), '', lines=3, maxtemp=78)
            reader.return_value.close.assert_called_once()
            self.assertEqual(reader.return_value.read.call_count, 3)
            self.assertEqual(report['percent'], 100)
            src.render.assert_called_once()

    def test_overlap_cutoff(self):
        rng = random.Random(145)
        for distance in (10, 10 * 4 / 3):
            for n in range(40):
                ys = [0, distance, 2 * distance] + [rng.randrange(30) / 2 for _ in range(n)]
                rng.shuffle(ys)
                expected = sum(abs(y - z) < distance for i, y in enumerate(ys) for z in ys[:i])
                self.assertEqual(ocrlib._overlaps(ys, distance), expected)

    def test_group_lines_and_preserve_order(self):
        image = np.full((800, 420), 255, np.uint8)
        rows = []
        for n in range(16):
            y = 20 + 40 * n
            image[y:y + 9, 10:405] = 0
            rows.append(((1, 0, n), [[f'word{n}', 94, 10, y, 385, y + 18]]))
        rows.append(((1, 0, 16), [['end', 90, 390, 24, 405, 42]]))
        with patch.object(ocrlib, 'tess', return_value=rows[::-1]), patch.object(ocrlib, 'edges') as edges:
            result = ocrlib.page(image, 'eng', 300, notes=False, cols=False)
            edges.assert_not_called()
        lines = result[0][1]
        self.assertEqual([line[0][0] for _, line in lines], [f'word{i}' for i in range(16)])
        self.assertEqual(lines[0][1][1][0], 'end')

    def test_small_blocks_keep_positions(self):
        image = np.full((600, 400), 255, np.uint8)
        blocks = [(100 * i, 100 * i + 80) for i in range(5)]
        calls = []

        def batch(pictures, lang, psm, dpi):
            calls.append((len(pictures), dpi))
            return [[((1, 1, 1), [['reading', 96, 30, 30, 230, 54]])] for _ in pictures]

        with (
            patch.object(columns, 'small', return_value=blocks),
            patch.object(columns, 'baselines', return_value=[]),
            patch.object(columns, 'tess', return_value=[]),
            patch.object(columns, 'tess_many', batch),
        ):
            rows = columns.column(image, 'eng')
        self.assertEqual(calls, [(4, 600), (4, 400), (1, 600), (1, 400)])
        self.assertEqual([line[0][3] for _, line in rows], [0, 100, 200, 300, 400])

    def test_old_spelling_skips_loading(self):
        words = [[w, 98, 0, 0, 20, 10] for w in 'the haue vpon selfe'.split()]
        with patch.object(letterfix, 'load') as load:
            self.assertEqual(letterfix.fix([('body', [(0, words)])], None, 1), [])
            load.assert_not_called()

    def test_recheck_groups_by_line(self):
        def batch(pictures, lang, psm, dpi):
            return [[(0, [[str(dpi), 90], [str(i), 90]])] for i in range(len(pictures))]

        with patch.object(recheck, 'tess_many', batch):
            self.assertEqual(recheck.readings([], 'eng'), [])
            actual = recheck.readings([np.full((26, 240), 255, np.uint8)] * 3, 'eng')
        self.assertEqual(actual, [tuple([str(z), str(i)] for z in (300, 520, 400)) for i in range(3)])

    def test_layout_and_repair_switches(self):
        page = np.arange(300 * 400, dtype=np.uint8).reshape(300, 400)
        with (
            patch.object(ocrlib, 'page', return_value=[]) as read,
            patch('scantotext.engine.twocol.angle', return_value=0) as angle,
            patch('scantotext.engine.twocol.cols', return_value=[]) as cols,
            patch('scantotext.engine.ruled.find', return_value=None) as index,
            patch('scantotext.engine.cover.missed', return_value=0) as missed,
            patch('scantotext.engine.cover.unc', return_value=(0, 0)),
        ):
            pipeline.read(page, (), 'eng')
            self.assertEqual(read.call_args.kwargs, dict(notes=False, cols=False, mark=False))
            for method in (angle, cols, index, missed):
                method.assert_not_called()
            switches = ('straighten', 'fine', 'columns', 'index', 'notes', 'footnotes', 'watermark', 'repair')
            pipeline.read(page, switches, 'eng')
            for method in (angle, cols, index, missed):
                method.assert_called_once()
            self.assertEqual(read.call_args.kwargs, dict(notes=True, cols=True, mark=True))
            self.assertEqual([c.args[2] for c in read.call_args_list], [300, 400, 300])
