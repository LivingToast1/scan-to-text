import tempfile, unittest, zipfile
from pathlib import Path
from types import SimpleNamespace
from scantotext import export


class Multilingual(unittest.TestCase):
    def test_preserve_source_marks(self):
        from scantotext.layer import _matches
        self.assertFalse(_matches('ספר 123', 'ספר \u200e123'))
        self.assertFalse(_matches('שָׁ', 'שׁ'))
        self.assertFalse(_matches('ספר \u200e)', 'ספר ('))

    def test_exports(self):
        lines = ['שלום עולם.', 'שָׁלוֹם עוֹלָם', 'ܫܠܡܐ ܥܠܡܐ.', 'كتاب العربية', 'سلام',
                 'English שלום', 'שלום 123 עולם', 'הספר 123', 'Հայերեն русский',
                 'ספר \u200e123 (עמוד)', '(שלום עולם)', 'ספר (עמוד 123) ולשון', 'العربية ١٢٣', '123 שלום עולם',
                 'En. (שלום עולם) book', 'ⲡⲗⲟⲅⲟⲥ ግዕዝ', 'Сло́во бѣ̀', 'שלום עולם\nשלום עולם']
        pages = [[('layer', [(0, [[s, 99]]) for s in line.splitlines()])] for line in lines]
        r = SimpleNamespace(title='Book', numbers=list(range(1, len(lines)+1)), pages=pages, notes={})
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'book'
            export.pdf(r, str(base.with_suffix('.pdf')))
            self.assertEqual(r.notes['layer_verified'], r.numbers)
            export.odt(r, base.with_suffix('.odt'))
            export.txt(r, base.with_suffix('.txt'))
            with zipfile.ZipFile(base.with_suffix('.odt')) as z:
                content = z.read('content.xml').decode()
                self.assertIn('Text_20_body_RTL', content)
                self.assertIn('rl-tb', z.read('styles.xml').decode())
            plain = base.with_suffix('.txt').read_text(encoding='utf8')
            for line in lines[:-1]:
                self.assertIn(line, content)
                self.assertIn(line, plain)
