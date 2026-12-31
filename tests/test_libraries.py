import unittest, threading, json
from unittest.mock import patch
from scantotext import libraries as lib


class PublicBooks(unittest.TestCase):
    def test_original_volume_survives_short_query(self):
        import gzip
        from scantotext.lookup import candidates

        data = gzip.compress(
            b'Text#,Type,Title,Authors\n1,Text,Creeds of Christendom Vol II,Schaff\n2,Text,Creeds of Christendom Vol III,Schaff\n'
        )
        self.assertEqual(candidates('Creeds of Christendom', data, 'Creeds Vol 3'), [2])

    def test_volume(self):
        self.assertEqual(lib.volume('Creeds_Vol03'), 3)
        self.assertEqual(lib.volume('Vol. III'), 3)
        with patch.object(lib, 'get') as get:
            self.assertFalse(lib.archive({'creeds', 'christendom'}, 2, None)[0])
            get.assert_not_called()

    def test_private(self):
        ident = lib.PIN['CR3'][0]
        for flag in [{'access-restricted-item': 'true'}, {'date': '2019'}]:
            data = {'metadata': {'identifier': ident, 'date': '1919', **flag}, 'files': []}
            with patch.object(lib, 'get', return_value=json.dumps(data)) as g:
                self.assertFalse(lib.archive({'creeds', 'christendom'}, 3, None)[0])
                self.assertEqual(g.call_count, 1)

    def test_rights(self):
        index = b'<a href="https://ccel.org/ccel/schaff/creeds3/creeds3">Creeds of Christendom, Volume III.</a>'
        for header, ok in [
            ('Rights: Public Domain', True),
            ('Rights: Private', False),
            ('Rights: Public Domain\nImages Only', False),
        ]:
            with patch.object(lib, 'get', side_effect=[index, (header + '\n' + 'text ' * 900).encode()]):
                self.assertEqual(
                    bool(lib.ccel(lib.terms('The Creeds of Christendom Volume 3 Philip Schaff'), 3, None)[0]), ok
                )

    def test_no_label_in_paths(self):
        with (
            patch.object(lib, 'get', side_effect=TimeoutError) as g,
            patch.object(lib, 'bibliography', return_value=({}, 'absent')),
        ):
            books, msg = lib.expand('Schaff Herzog Volume 08 /secretlabel')
            self.assertFalse(books)
            self.assertNotIn('secretlabel', str(g.call_args_list))
            self.assertIn('absent', msg)
            stop = threading.Event()
            stop.set()
            g.reset_mock()
            lib.expand('private label', stop)
            g.assert_not_called()

    def test_redirect(self):
        with patch.object(lib.http.client, 'HTTPSConnection') as c:
            response = c.return_value.getresponse.return_value
            response.status = 302
            response.getheader.return_value = 'https://archive.org.example.com/file'
            with self.assertRaises(ValueError):
                lib.get('archive.org', '/file', 100, None)
            self.assertEqual(c.call_count, 1)
