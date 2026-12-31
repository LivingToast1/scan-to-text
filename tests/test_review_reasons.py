import unittest
from scantotext.report import review_reasons, warnings_for


class ReviewReasons(unittest.TestCase):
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
