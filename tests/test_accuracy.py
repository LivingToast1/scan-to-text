import unittest
from unittest.mock import patch, Mock
import numpy as np
from scantotext import context, model, pipeline
from scantotext.engine import faint, letterfix as F, recheck as K


class Accuracy(unittest.TestCase):
    def test_blank_and_suspicious(self):
        paper = np.tile(np.linspace(192, 225, 800, dtype=np.uint8), (1000, 1))
        n = {}
        faint.inspect(paper, [], n, [], 'eng')
        self.assertTrue(n['likely_blank'])
        paper[400:422, 230:335] = 10
        n = {}
        faint.inspect(paper, [], n, [], 'eng')
        self.assertNotIn('likely_blank', n)
        self.assertTrue(n['unread_lines'])

    def test_normal_print_unchanged(self):
        g = np.full((400, 600), 245, dtype=np.uint8)
        g[100:300:12, 100:500] = 5
        with patch('scantotext.engine.ocrlib.tess') as tess:
            faint.inspect(g, [('body', [])], {}, ['letters'], 'eng')
            tess.assert_not_called()

    def test_faint_word(self):
        def line(text, confidence):
            return [(None, [[w, confidence] for w in text.split()])]

        a = 'a man went to the knisht and gave him a letter'
        b = a.replace('knisht', 'knight')
        pg = [('body', line(a, 65))]
        self.assertFalse(faint.reconcile(pg, line(b, 70), 'eng'))
        self.assertEqual(faint.reconcile(pg, line(b, 97), 'eng'), [['knisht', 'knight']])
        self.assertFalse(faint.reconcile(pg, line(b.replace('knight', 'night'), 99), 'eng'))

    def test_agreement_is_required(self):
        F.load()
        lex = K.lexicon(['eng'])
        self.assertEqual(context.decide('knisht,', 'knight,', 'knight', lex, False), 'knight,')
        for a, b, c, old in [
            ('knisht', 'knight', 'night', False),
            ('knisht', 'knight', '', False),
            ('knisht', 'knight', 'knight', True),
            ('Knight', 'Night', 'Night', False),
            ('night', 'sight', 'sight', False),
        ]:
            self.assertIsNone(context.decide(a, b, c, lex, old))

    def test_combined(self):
        for visual, expected in [('a knight came', 'knight'), ('a night came', 'knisht'), ('a knisht came', 'knisht')]:
            line = [[w, 64, i * 60, 30, i * 60 + 50, 65] for i, w in enumerate(['a', 'knisht', 'came'])]
            result = pipeline.Result('Test', [1], [[('body', [(None, line)])]])
            s = Mock()
            s.render.return_value = np.full((100, 200), 210, dtype=np.uint8)
            info = dict(state='Completed', checked=1, proposed=1, agreed=0, corrected=0)
            with (
                patch.object(context, 'proof', return_value=({id(line[1]): 'knight'}, info)),
                patch.object(model, 'Reader') as reader,
            ):
                reader.return_value.read.return_value = visual
                reader.return_value.name = 'visual'
                model.confirm(s, result, ['eng'], 'folder', lines=0, maxtemp=0)
            self.assertEqual(line[1][0], expected)
            self.assertEqual(info['corrected'], int(expected == 'knight'))
            if visual == 'a night came':
                self.assertTrue(result.notes['review'][0]['keep'])

    def test_context_rejects_sentences(self):
        reader = Mock()
        reader._call.return_value = (200, {'choices': [{'message': {'content': '["replace the entire sentence"]'}}]})
        self.assertEqual(context.suggest(reader, [(1, 0, 0, [['knisht', 64]])], [(0, 0)]), {})
