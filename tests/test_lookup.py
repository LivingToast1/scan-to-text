import gzip, unittest
from unittest.mock import patch
from scantotext import lookup
from scantotext.pipeline import Options


class Lookup(unittest.TestCase):
    def test_off(self):
        self.assertFalse(Options().lookup)

    def test_paths(self):
        table = (
            b'Text#,Type,Title,Authors\n1342,Text,Pride and Prejudice,Austen\n../x,Text,Pride and Prejudice,Austen\n'
        )
        with patch.object(lookup, 'download', side_effect=[gzip.compress(table), b'Project Gutenberg']) as get:
            books, _ = lookup.find('Pride and Prejudice')
            self.assertEqual(list(books), ['https://www.gutenberg.org/ebooks/1342'])
            self.assertEqual([c.args[0] for c in get.call_args_list], ['feeds/pg_catalog.csv.gz', '1342/pg1342.txt'])

    def test_catalogue_unicode_and_ties(self):
        table = (
            'Text#,Type,Title,Authors\r\n'
            '9,Text,"The Café,\r\nParis",René\r\n'
            '3,Text,Café Paris,René\r\n'
            '1,Text,Café Paris,Other\r\n'
        )
        data = gzip.compress(table.encode('utf-8-sig'))
        self.assertEqual(lookup.candidates('SCAN Café Paris René.pdf', data), [3, 9])

    def test_catalogue_limit_after_decompression(self):
        table = b'Text#,Type,Title,Authors\n9,Text,Paris Guide,' + b'x' * 65536
        with patch.object(lookup, 'CATALOGUE_LIMIT', len(table)):
            self.assertEqual(lookup.candidates('Paris Guide', gzip.compress(table)), [9])
            with self.assertRaisesRegex(ValueError, 'Catalogue too large'):
                lookup.candidates('Paris Guide', gzip.compress(table + b'x'))

    def test_offline(self):
        with patch.object(lookup, 'download', side_effect=TimeoutError):
            self.assertFalse(lookup.find('Title')[0])

    def test_passages(self):
        sample = [str(i) for i in range(200)]
        pages = [[('ocr', [(None, [[x] for x in sample])])]]
        self.assertFalse(lookup.matched({'other': ' '.join(sample[:65])}, pages))
        self.assertEqual(lookup.matched({'book': ' '.join(sample)}, pages), 'book')

    def test_passage_zones_order_and_threshold(self):
        phrases = [' '.join(str(i) for i in range(n, n + 8)) for n in range(0, 96, 8)]
        pages = [[('ocr', [(None, [[p] for p in phrases])])]]
        books = {
            'missing first': ' '.join(phrases[4:]),
            'missing middle': ' '.join(phrases[:4] + phrases[8:]),
            'reversed': ' '.join(reversed(phrases)),
            'five': ' '.join(phrases[3:7] + phrases[8:9]),
            'six': ' '.join(phrases[3:9]),
            'all': ' '.join(phrases),
        }
        self.assertEqual(lookup.matched(books, pages), 'six')

    def test_repeated_passage_cannot_fill_another_zone(self):
        phrases = [' '.join(str(i) for i in range(n, n + 8)) for n in range(0, 64, 8)]
        scan = phrases + phrases[:4]
        pages = [[('ocr', [(None, [[p] for p in scan])])]]
        self.assertEqual(lookup.matched({'book': ' '.join(scan)}, pages), '')

    def test_wrong_tool(self):
        with patch('os.path.isfile', return_value=True), patch('scantotext.model.Reader') as reader:
            reader.return_value._call.return_value = (
                200,
                {'choices': [{'message': {'content': '{"name":"browse","arguments":{"title":"Pride"}}'}}]},
            )
            self.assertEqual(lookup.tool_query('Pride and Prejudice', 'folder', None)[1], 'Catalogue fallback')

    def run_tool(self, response=None, *, raises=None):
        record = dict(name='Qwen3.5-4B-Q4_K_M', listed=True, backend='gpu', choice='by hand', sha256='0' * 64)
        with patch('os.path.isfile', return_value=True), patch('scantotext.model.Reader') as reader, \
                patch('scantotext.context.record', return_value=record):
            if raises:
                reader.return_value._call.side_effect = raises
            else:
                reader.return_value._call.return_value = response
            info = {}
            title, name = lookup.tool_query('Pride and Prejudice', 'folder', None, 'qwen3.5-4b', info)
            return title, name, info

    def test_loaded_model_timeout_is_unavailable(self):
        _, _, info = self.run_tool(raises=TimeoutError)
        self.assertEqual(info['state'], 'Unavailable')
        self.assertEqual(info['name'], 'Qwen3.5-4B-Q4_K_M')

    def test_loaded_model_http_error_is_unavailable(self):
        _, _, info = self.run_tool((503, {'error': 'offline'}))
        self.assertEqual(info['state'], 'Unavailable')

    def test_loaded_model_malformed_success_is_unavailable(self):
        _, _, info = self.run_tool((200, {'choices': []}))
        self.assertEqual(info['state'], 'Unavailable')
        _, _, info = self.run_tool((200, {'choices': [{'message': {}}]}))
        self.assertEqual(info['state'], 'Unavailable')

    def test_loaded_model_unsuitable_title_is_catalogue_fallback(self):
        _, _, info = self.run_tool((
            200,
            {'choices': [{'message': {'content': '{"name":"browse","arguments":{"title":"Pride"}}'}}]},
        ))
        self.assertEqual(info['state'], 'Catalogue fallback')

    def test_loaded_model_valid_title_is_completed(self):
        title, _, info = self.run_tool((
            200,
            {'choices': [{'message': {'content': '{"name":"search_books","arguments":{"title":"Pride"}}'}}]},
        ))
        self.assertEqual(title, 'Pride')
        self.assertEqual(info['state'], 'Completed')
