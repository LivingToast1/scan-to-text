import hashlib, os, tempfile, unittest
from pathlib import Path
from unittest import mock

from scantotext import model, registry
from scantotext.source import ScanError

LIVE = os.path.expanduser(registry.HOME)


def fake(part, name, data):
    return dict(part=part, name=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.before = sorted(os.listdir(LIVE)) if os.path.isdir(LIVE) else None
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name)
        self.home = self.d / 'home'
        self.M, self.P = b'model-bytes' * 50, b'picture-bytes' * 40
        self.T = b'text-bytes' * 30
        base = dict(id='v-base', role='vision', tier='base', default=False, label='B', repo='a/b', rev='1' * 40, licence='MIT', prompt='BASE:', ram_gb=1,
                    files=[fake('model', 'base.gguf', self.M + b'b'), fake('mmproj', 'mmproj-base.gguf', self.P + b'b')])
        opt = dict(id='v-opt', role='vision', tier='optional', default=True, label='O', repo='a/c', rev='2' * 40, licence='MIT', prompt='OPT:', ram_gb=1,
                   files=[fake('model', 'opt.gguf', self.M), fake('mmproj', 'mmproj-opt.gguf', self.P)])
        txt = dict(id='t-base', role='text', tier='base', default=True, label='T', repo='a/d', rev='3' * 40, licence='MIT', prompt=None, ram_gb=1,
                   files=[fake('model', 'text.gguf', self.T)])
        self.base, self.opt, self.txt = base, opt, txt
        for p in (mock.patch.object(registry, 'MODELS', [base, opt, txt]), mock.patch.object(registry, 'HOME', str(self.home))):
            p.start()
            self.addCleanup(p.stop)
        self.state = self.d / 'state'
        p = mock.patch.dict(os.environ, {'SCANTOTEXT_RESUME': str(self.state)})
        p.start()
        self.addCleanup(p.stop)
        registry._SEEN.clear()
        self.later = mock.patch.object(registry, '_now', lambda: __import__('time').time_ns() + 10**10)  # files have settled
        self.later.start()
        self.addCleanup(self.later.stop)
        self.addCleanup(self.t.cleanup)

    def tearDown(self):
        self.assertEqual(sorted(os.listdir(LIVE)) if os.path.isdir(LIVE) else None, self.before)

    def put(self, name, data, where=None):
        where = where or self.home
        where.mkdir(parents=True, exist_ok=True)
        (where / name).write_bytes(data)
        return str(where / name)

    def both(self, e, m, p):
        self.put(e['files'][0]['name'], m)
        self.put(e['files'][1]['name'], p)

    def test_real_entries_are_pinned(self):
        self.addCleanup(mock.patch.object(registry, 'MODELS', registry.MODELS).stop)
        mock.patch.stopall()
        ids = set()
        for e in registry.MODELS:
            self.assertRegex(e['rev'], '^[0-9a-f]{40}$')
            self.assertTrue(e['licence'] and e['repo'] and e['role'] in ('text', 'vision'))
            self.assertNotIn(e['id'], ids)
            ids.add(e['id'])
            for f in e['files']:
                self.assertRegex(f['sha256'], '^[0-9a-f]{64}$')
                self.assertGreater(f['size'], 10**8)
                self.assertIn('/resolve/' + e['rev'] + '/', registry.url(e, f))
                self.assertNotIn('/main/', registry.url(e, f))
        for role in ('text', 'vision'):
            self.assertEqual(sum(e['role'] == role and e['tier'] == 'base' for e in registry.MODELS), 1)
            self.assertEqual(sum(e['role'] == role and e['default'] for e in registry.MODELS), 1)
        self.assertEqual({e['id'] for e in registry.MODELS if e['default']}, {'qwen3-1.7b', 'glm-ocr'})

    def test_old_constants_agree_with_the_registry(self):
        mock.patch.stopall()
        e, f = registry.known(model.SEARCH_MODEL)
        self.assertEqual((f['size'], f['sha256'], e['role']), (model.SEARCH_SIZE, model.SEARCH_SHA, 'text'))
        for k in model.FILES:
            self.assertEqual(registry.known(k['name'])[1]['size'], k['size'])
            self.assertEqual(registry.known(k['name'])[0]['id'], 'glm-ocr')

    def test_good_files_choose_default_then_base_then_none(self):
        self.assertIsNone(registry.choose('vision'))
        self.both(self.base, self.M + b'b', self.P + b'b')
        self.assertEqual(registry.choose('vision')['id'], 'v-base')
        self.both(self.opt, self.M, self.P)
        self.assertEqual(registry.choose('vision')['id'], 'v-opt')
        self.assertEqual(registry.choose('vision', want='v-base')['id'], 'v-base')

    def test_wrong_hash_same_size_falls_back_to_base(self):
        self.both(self.base, self.M + b'b', self.P + b'b')
        self.both(self.opt, self.M[:-1] + b'X', self.P)
        self.assertEqual(registry.status(str(self.home / 'opt.gguf')), 'failed')
        self.assertEqual(registry.choose('vision')['id'], 'v-base')

    def test_wrong_size_and_truncated(self):
        self.both(self.opt, self.M + b'extra', self.P[:100])
        self.assertIsNone(registry.choose('vision'))
        for n in ('opt.gguf', 'mmproj-opt.gguf'):
            self.assertEqual(registry.status(str(self.home / n)), 'failed')
        with self.assertRaises(ScanError):
            model.find(str(self.home))

    def test_swapped_picture_part(self):
        self.put('opt.gguf', self.M)
        self.put('mmproj-base.gguf', self.P + b'b')
        self.assertIsNone(registry.choose('vision'))
        with self.assertRaisesRegex(ScanError, 'different model'):
            model.find(str(self.home))
        self.assertFalse(registry.pair(str(self.home / 'opt.gguf'), str(self.home / 'mmproj-own.gguf')))

    def test_link_is_judged_by_its_target(self):
        real = self.put('opt.gguf', self.M, self.d / 'else')
        self.home.mkdir()
        os.symlink(real, self.home / 'opt.gguf')
        self.put('mmproj-opt.gguf', self.P)
        self.assertEqual(registry.choose('vision')['id'], 'v-opt')
        Path(real).write_bytes(self.M[:-1] + b'X')
        os.utime(real, ns=(0, os.stat(real).st_mtime_ns + 10**9))
        self.assertEqual(registry.status(str(self.home / 'opt.gguf')), 'failed')
        self.assertIsNone(registry.choose('vision'))

    def test_fresh_file_is_not_marked(self):
        self.later.stop()
        self.addCleanup(self.later.start)
        self.both(self.opt, self.M, self.P)
        p = self.home / 'opt.gguf'
        self.assertEqual(registry.status(str(p)), 'verified')
        self.assertEqual(registry._SEEN, {})
        p.write_bytes(self.M[:-1] + b'X')  # same size, possibly the same clock tick
        self.assertEqual(registry.status(str(p)), 'failed')

    def test_no_second_hash_when_nothing_can_be_written(self):
        self.both(self.opt, self.M, self.P)
        with mock.patch.object(registry, '_save', return_value=False):
            self.assertEqual(model.find(str(self.home))[0], str(self.home / 'opt.gguf'))
            self.assertEqual(registry.status(str(self.home / 'opt.gguf')), 'verified')
            with mock.patch.object(registry, 'digest', side_effect=AssertionError('hashed twice')):
                model.find(str(self.home))
                self.assertEqual(registry.status(str(self.home / 'opt.gguf')), 'verified')

    def test_find_never_hashes(self):
        self.both(self.opt, self.M, self.P)
        with mock.patch.object(registry, 'digest', side_effect=AssertionError('hashed in the window')):
            model.find(str(self.home))

    def test_mark_survives_in_state_folder_when_model_folder_is_read_only(self):
        self.both(self.opt, self.M, self.P)
        os.chmod(self.home, 0o555)
        self.addCleanup(os.chmod, self.home, 0o755)
        p = str(self.home / 'opt.gguf')
        self.assertEqual(registry.status(p), 'verified')
        self.assertFalse((self.home / '.scan-to-text-verified.json').exists())
        registry._SEEN.clear()  # as in a new run of the program
        with mock.patch.object(registry, 'digest', side_effect=AssertionError('hashed twice')):
            self.assertEqual(registry.status(p), 'verified')

    def test_listed_model_with_unlisted_picture_part(self):
        self.put('opt.gguf', self.M)
        self.put('mmproj-mine.gguf', b'p' * 30)
        with self.assertRaisesRegex(ScanError, 'different model'):
            model.find(str(self.home))

    def test_name_case_is_ignored(self):
        p = self.put('OPT.GGUF', self.M[:-1] + b'X')
        self.assertEqual(registry.status(p), 'failed')
        self.assertEqual(registry.known('Opt.gguf')[0]['id'], 'v-opt')

    def test_install_over_a_link_leaves_the_target_alone(self):
        other = self.put('other.bin', b'keep me', self.d / 'else')
        self.home.mkdir()
        os.symlink(other, self.home / 'opt.gguf')
        good = self.put('opt.gguf', self.M, self.d / 'dl')
        target = registry.install(good, self.opt, self.opt['files'][0])
        self.assertFalse(os.path.islink(target))
        self.assertEqual(Path(target).read_bytes(), self.M)
        self.assertEqual(Path(other).read_bytes(), b'keep me')

    def test_changed_file_is_checked_again(self):
        self.both(self.opt, self.M, self.P)
        p = self.home / 'opt.gguf'
        self.assertEqual(registry.status(str(p)), 'verified')
        with mock.patch.object(registry, 'digest', side_effect=AssertionError('hashed twice')):
            self.assertEqual(registry.status(str(p)), 'verified')
        st = os.stat(p)
        p.write_bytes(self.M[:-1] + b'X')
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.assertEqual(registry.status(str(p)), 'failed')

    def test_install_checks_before_replacing(self):
        good = self.put('opt.gguf', self.M, self.d / 'dl')
        target = registry.install(good, self.opt, self.opt['files'][0])
        self.assertEqual(Path(target).read_bytes(), self.M)
        bad = self.put('opt.gguf', self.M[:-1] + b'X', self.d / 'dl2')
        with self.assertRaises(ValueError):
            registry.install(bad, self.opt, self.opt['files'][0])
        short = self.put('opt.gguf', self.M[:40], self.d / 'dl3')
        with self.assertRaises(ValueError):
            registry.install(short, self.opt, self.opt['files'][0])
        self.assertEqual(Path(target).read_bytes(), self.M)
        self.assertEqual(sorted(os.listdir(self.home)), ['opt.gguf'])

    def test_prompt_follows_verified_bytes_not_name(self):
        self.both(self.opt, self.M, self.P)
        self.assertEqual(registry.prompt(str(self.home / 'opt.gguf')), 'OPT:')
        own = self.put('glm-ocr-lookalike.gguf', b'x' * 10, self.d / 'own')
        self.assertEqual(registry.prompt(own), registry.GENERIC)
        self.assertEqual(registry.status(own), 'unlisted')
        bad = self.put('opt.gguf', self.M[:-1] + b'X', self.d / 'bad')
        self.assertEqual(registry.prompt(bad), registry.GENERIC)

    def test_unlisted_pair_still_found(self):
        a = self.put('mine.gguf', b'm' * 20, self.d / 'own')
        b = self.put('mmproj-mine.gguf', b'p' * 20, self.d / 'own')
        self.assertEqual(model.find(str(self.d / 'own')), (a, b))

    def test_text_base_missing_means_no_model(self):
        self.assertIsNone(registry.choose('text'))
        self.put('text.gguf', self.T)
        self.assertEqual(registry.choose('text')['id'], 't-base')


if __name__ == '__main__':
    unittest.main()
