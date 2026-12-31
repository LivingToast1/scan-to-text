import os, tempfile, unittest, zipfile
from urllib.parse import parse_qs, urlparse
import pypdfium2 as pdf
from scantotext.pipeline import Result, Options
from scantotext.mobile import App
from scantotext.source import Source
from scantotext.tools import paced
from scantotext.report import issue, save


class Reports(unittest.TestCase):
    def test_review(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, 'private-name.pdf')
            doc = pdf.PdfDocument.new()
            for i in range(4):
                doc.new_page(300 + i, 500)
            doc.save(src)
            doc.close()
            app = App()
            app.src = Source([src])
            app.opt = Options(tuple(paced([], 4)), lookup=True, book='private-title')
            app.r = Result(
                'private-heading',
                [2, 4],
                [[], []],
                dict(lookup='Qwen3: No matching title.', recheck=dict(stopped=True)),
            )
            try:
                for ext in ('.md', '.zip'):
                    app.export(dict(path=d + '/out' + ext))
                with zipfile.ZipFile(d + '/out.zip') as z:
                    self.assertEqual(set(z.namelist()), {'Scan.pdf', 'Text.pdf', 'Tools.md'})
                    with open(d + '/out.md', 'rb') as f:
                        self.assertEqual(z.read('Tools.md'), f.read())
                    text = z.read('Tools.md').decode()
                    for x in ['2, 4', 'Speed and accuracy: 4', 'Qwen3', 'Local image model: Not run', 'Stopped early']:
                        self.assertIn(x, text)
                    with pdf.PdfDocument(z.read('Scan.pdf')) as scan, pdf.PdfDocument(z.read('Text.pdf')) as trans:
                        self.assertEqual(len(scan), 2)
                        self.assertEqual(len(trans), 2)
                        self.assertEqual([scan[i].get_width() for i in range(2)], [301, 303])
                url = app.issue(dict(scan=True))
                for secret in ['private-title','private-heading','private-name','Qwen3']:
                    self.assertNotIn(secret, url)
                self.assertIn('Bad scan', parse_qs(urlparse(url).query)['title'][0])
                self.assertIn('Bug', issue())
                os.link(src, d + '/alias.zip')
                with self.assertRaises(ValueError):
                    save(app.r, app.src, app.opt, d + '/alias.zip')
            finally:
                app.src.close()
