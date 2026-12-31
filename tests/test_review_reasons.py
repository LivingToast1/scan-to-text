import unittest
from scantotext.report import review_reasons, warnings_for


class ReviewReasons(unittest.TestCase):
    def test_first_read_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from scantotext.engine.correct import _once
        import time
        barrier = Barrier(4)
        calls = []
        @_once
        def load():
            calls.append(1)
            time.sleep(.01)
            return set()
        def read(_):
            barrier.wait(timeout=5)
            return load()
        with ThreadPoolExecutor(4) as pool:
            values = list(pool.map(read, range(4)))
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(v is values[0] for v in values))

    def test_photo_flag_survives_next_render(self):
        from threading import RLock
        from scantotext.source import Source
        class Photo:
            lock = RLock()
            def render(self, p, dpi):
                self.kept = {p: (None, dpi, {'two': p == 1})}
                return p
        src = Photo()
        first = Source.render_for_ocr(src, 1, 400)
        second = Source.render_for_ocr(src, 2, 400)
        self.assertEqual(first, (1, True))
        self.assertEqual(second, (2, False))

    def test_photo(self):
        notes = dict(check=[3], pages={3: dict(low_confidence=True, retake_single_page=True)})
        messages = ' '.join(warnings_for(notes))
        self.assertIn('Low OCR confidence', messages)
        self.assertIn('Retake one page', messages)
        self.assertNotIn('missed lines', messages)

    def test_mixed_and_legacy(self):
        notes = dict(check=[1, 2], pages={'2': dict(low_confidence=True, unread_lines=1)})
        self.assertEqual(review_reasons(notes), dict(low_confidence=[2], unread_lines=[1, 2],
                                                     retake_single_page=[]))
        self.assertEqual(warnings_for({}), [])
