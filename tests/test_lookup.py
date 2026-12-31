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

    def test_offline(self):
        with patch.object(lookup, 'download', side_effect=TimeoutError):
            self.assertFalse(lookup.find('Title')[0])

    def test_passages(self):
        sample = [str(i) for i in range(200)]
        pages = [[('ocr', [(None, [[x] for x in sample])])]]
        self.assertFalse(lookup.matched({'other': ' '.join(sample[:65])}, pages))
        self.assertEqual(lookup.matched({'book': ' '.join(sample)}, pages), 'book')

    def test_wrong_tool(self):
        with patch('os.path.isfile', return_value=True), patch('scantotext.model.Reader') as reader:
            reader.return_value._call.return_value = (
                200,
                {'choices': [{'message': {'content': '{"name":"browse","arguments":{"title":"Pride"}}'}}]},
            )
            self.assertEqual(lookup.tool_query('Pride and Prejudice', 'folder', None)[1], 'Catalogue fallback')
