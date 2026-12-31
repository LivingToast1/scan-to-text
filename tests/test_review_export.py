from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import pypdfium2 as pdf

from scantotext import cli, export, perplexity
from scantotext.engine import scripts


def result(lines, tag='body'):
    page = [(tag, [((i, 0, 0), [[s, 95, 0, 0, 20, 20]]) for i, s in enumerate(lines)])]
    notes = dict(words=len(lines), letters=0, repaired=[], extracted=[], check=[], stats={})
    return SimpleNamespace(pages=[page], numbers=[1], title='Probe', notes=notes, errors={})


class ReviewOutput(TestCase):
    def test_empty_language_segments(self):
        src = SimpleNamespace(name='Book', n=1, paths=[])
        for raw, expected in [('eng, ', ('eng',)), ('eng++lat', ('eng', 'lat')), (' , + ', None), ('', None)]:
            with self.subTest(raw=raw), patch('scantotext.source.Source', return_value=src), \
                 patch('scantotext.pipeline.convert', return_value=result(['text'])) as convert, \
                 patch('scantotext.report.save'), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                status = cli.main(['convert', 'input.pdf', '--level', '1', '--lang', raw, '-o', 'out.pdf'])
                if expected:
                    self.assertEqual(status, 0)
                    self.assertEqual(convert.call_args.args[1].langs, expected)
                else:
                    self.assertEqual(status, 2)
                    convert.assert_not_called()

    def test_empty(self):
        self.assertEqual(scripts.line(None, '', 11), 0)

    def test_unsupported(self):
        with TemporaryDirectory() as td:
            out = str(Path(td) / 'text.pdf')
            r = result(['first ★ last'])
            with self.assertWarnsRegex(UserWarning, 'unsupported OCR'):
                export.pdf(r, out)
            self.assertTrue(r.notes['pdf_warnings'])
            with pdf.PdfDocument(out) as doc:
                self.assertIn('first □ last', doc[0].get_textpage().get_text_bounded())
            with self.assertRaises(ValueError):
                export.pdf(result(['first ★ last'], 'layer'), out)

    def test_dense(self):
        with TemporaryDirectory() as td:
            out = str(Path(td) / 'dense.pdf')
            with self.assertWarnsRegex(UserWarning, 'dense text'):
                export.pdf(result(['Row ' + str(n) for n in range(190)] + ['Final row']), out)
            with pdf.PdfDocument(out) as doc:
                self.assertEqual(len(doc), 1)
                self.assertIn('Final row', doc[0].get_textpage().get_text_bounded(bottom=30))

    def test_both_tsv_writers_and_language_spaces(self):
        r = result(['body'])
        r.notes['review'] = [dict(page=1, old='a\tb', suggest='c\nd', why='e\rf')]
        with TemporaryDirectory() as td:
            tsv = Path(td) / 'review.tsv'
            src = SimpleNamespace(name='Book', n=1, paths=[])
            with patch('scantotext.source.Source', return_value=src), \
                 patch('scantotext.pipeline.convert', return_value=r) as convert, \
                 patch('scantotext.report.save'), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                status = cli.main(['convert', 'input.pdf', '--level', '1', '--lang', 'eng, lat',
                                   '--review', str(tsv), '-o', str(Path(td) / 'out.pdf')])
            self.assertEqual(status, 0)
            self.assertEqual(convert.call_args.args[1].langs, ('eng', 'lat'))
            with patch.object(perplexity, 'scan'):
                other = Path(perplexity.files(r, src, True, td)[-1])
            self.assertEqual(other.read_bytes(), tsv.read_bytes())
            self.assertEqual(tsv.read_text().splitlines()[1:], ['1\ta b\tc d\te f'])
