import hashlib, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from scantotext import mobile, model, context
from scantotext.source import ScanError


class Optional(unittest.TestCase):
    def test_english_not_latin(self):
        from scantotext.engine.correct import correct
        line = [[w, 93, 0, 0, 0, 0] for w in 'His sepulture was removed from the midst of them'.split()]
        pages = [[('body', [((1, 1, 1), line)])]]
        correct(pages, [])
        self.assertEqual(line[1][0], 'sepulture')

    def test_latin_survives_english_guard(self):
        from scantotext.engine.correct import correct
        line = [[w, 93, 0, 0, 0, 0] for w in 'locus sepulture est'.split()]
        correct([[('body', [((1, 1, 1), line)])]], [])
        self.assertEqual(line[1][0], 'sepulturæ')

    def test_hyphen(self):
        from scantotext.layer import read_layer
        from unittest.mock import Mock

        tp = Mock()
        tp.get_text_bounded.return_value = 'state\x02ment and bad\x02word'
        with (
            patch('pypdfium2.raw.FPDFText_GetUnicode', return_value=2),
            patch('pypdfium2.raw.FPDFText_IsHyphen', return_value=1) as mark,
        ):
            self.assertEqual(read_layer(tp), 'statement and bad\x02word')
            mark.return_value = 0
            self.assertEqual(read_layer(tp), tp.get_text_bounded.return_value)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.dest = self.home / 'model'
        self.app = mobile.App()
        self.enterContext(patch.dict(os.environ, HOME=tmp.name, SCANTOTEXT_MODEL=str(self.dest)))
        self.enterContext(patch.multiple(model, SEARCH_SIZE=4, SEARCH_SHA=hashlib.sha256(b'good').hexdigest()))

    def load(self, files):
        t = self.home / 'incoming'
        t.mkdir()
        for name, data in files.items():
            (t / name).write_bytes(data)
        self.app.model({'path': str(t)})

    def test_qwen_alone(self):
        self.load({model.SEARCH_MODEL: b'good'})
        self.assertEqual(self.app.modelname(), '')
        self.assertTrue(context.model_file(str(self.dest)))
        with self.assertRaises(ScanError):
            model.find(str(self.dest / model.SEARCH_MODEL))

    def test_both_orders(self):
        pair = {'test.gguf': b'abc', 'mmproj-test.gguf': b'def'}
        self.load(pair)
        self.load({model.SEARCH_MODEL: b'good'})
        self.assertEqual(self.app.modelname(), 'test.gguf')
        self.load(pair)
        self.assertEqual((self.dest / model.SEARCH_MODEL).read_bytes(), b'good')
        with self.assertRaises(ScanError):
            self.load({model.SEARCH_MODEL: b'evil'})
        self.assertEqual((self.dest / model.SEARCH_MODEL).read_bytes(), b'good')
        self.assertEqual(self.app.modelname(), 'test.gguf')

    def test_desktop(self):
        path = self.home / 'download.gguf'
        path.write_bytes(b'good')
        target = model.install_qwen(path)
        self.assertEqual(context.model_file(''), target)
        self.assertEqual(model.install_qwen(target), target)
        path.write_bytes(b'evil')
        with self.assertRaises(ScanError):
            model.install_qwen(path)
        self.assertEqual(Path(target).read_bytes(), b'good')
