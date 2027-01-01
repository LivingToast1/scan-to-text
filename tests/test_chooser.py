"""The graphics-card switch, the model list, the automatic choice and downloads. Everything runs in temp folders
with a fake llama-server and a fake download source: no real card, network or model folder is touched."""

import copy, hashlib, io, os, stat, subprocess, sys, tempfile, threading, unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scantotext import chooser, gpu, registry, report, results

RX = 'Available devices:\n  Vulkan0: AMD Radeon RX 7600 (RADV NAVI33) (8176 MiB, 7560 MiB free)\n'
SOFT = 'Available devices:\n  Vulkan0: llvmpipe (LLVM 17.0.6, 256 bits) (31999 MiB, 31999 MiB free)\n'
NONE = 'Available devices:\n  (none)\n'
TWO = RX + '  Vulkan1: Intel(R) UHD Graphics 770 (ADL-S GT1) (15928 MiB, 900 MiB free)\n'


def runner(out='', rc=0, exc=None):
    def f(cmd, **k):
        if exc:
            raise exc
        return subprocess.CompletedProcess(cmd, rc, out, '')

    return f


def check(out='', **k):
    return lambda: gpu.probe('/x/llama-server', runner=runner(out, **k))


def dev(free):
    return dict(name='Vulkan0', label='Test card', total_mb=free, free_mb=free)


def entry(id):
    return next(e for e in registry.MODELS if e['id'] == id)


class Gpu(unittest.TestCase):
    def test_real_card(self):
        p = check(RX)()
        self.assertTrue(p['ok'])
        self.assertEqual(p['device'], dict(name='Vulkan0', label='AMD Radeon RX 7600 (RADV NAVI33)', total_mb=8176, free_mb=7560))

    def test_no_card_software_card_crash_hang_missing(self):
        for p, word in (
            (check(NONE)(), 'No graphics card'),
            (check(SOFT)(), 'software renderer'),
            (check('', rc=1)(), 'could not be checked'),
            (check(exc=subprocess.TimeoutExpired('x', 20))(), 'in time'),
            (check(exc=OSError('gone'))(), 'could not be checked'),
            (gpu.probe('', runner=runner(RX)), 'not installed'),
        ):
            self.assertFalse(p['ok'])
            self.assertIsNone(p['device'])
            self.assertIn(word, p['reason'])

    def test_card_with_most_free_memory_is_used(self):
        self.assertEqual(check(TWO)()['device']['name'], 'Vulkan0')
        self.assertEqual(len(check(TWO + SOFT.split('\n')[1] + '\n')()['devices']), 2)

    def test_off_means_the_processor_said_outright(self):
        # llama-server b13813 defaults to -ngl auto: without this it would use a card by itself
        called = []
        p = gpu.plan([dict(size=10)], want=False, check=lambda: called.append(1))
        self.assertEqual((p['backend'], p['args'], called), ('cpu', ['--device', 'none'], []))
        old = os.environ.pop(gpu.ENV, None)
        try:
            self.assertEqual(gpu.plan([dict(size=10)], check=check(RX))['backend'], 'cpu')
            os.environ[gpu.ENV] = '1'
            self.assertEqual(gpu.plan([dict(size=10)], check=check(RX))['backend'], 'gpu')
        finally:
            os.environ.pop(gpu.ENV, None)
            if old is not None:
                os.environ[gpu.ENV] = old

    def test_on_uses_card_only_when_the_model_fits_whole(self):
        f = entry('paddleocr-vl-1.8')['files']
        self.assertEqual(gpu.need_mb(f), 1734 + 1024)
        p = gpu.plan(f, want=True, check=check(RX))
        self.assertEqual((p['backend'], p['args']), ('gpu', ['--device', 'Vulkan0', '-ngl', 'all']))
        small = lambda: dict(ok=True, device=dev(2000), devices=[], reason='')
        p = gpu.plan(f, want=True, check=small)
        self.assertEqual((p['backend'], p['args']), ('cpu', ['--device', 'none']))
        self.assertIn('2000 MB free', p['note'])
        self.assertEqual(gpu.plan(f, want=True, check=check(NONE))['backend'], 'cpu')

    def test_offloaded(self):
        line = '0.00.116.035 I llama_prepare_model_devices: using device Vulkan0 (AMD Radeon RX 7600)'
        self.assertEqual(gpu.assignment(line, 'Vulkan0'), 'selected')
        self.assertEqual(gpu.assignment(line, 'Vulkan1'), 'unknown')
        self.assertEqual(gpu.assignment(line + '\noffloaded 5/29 layers to GPU', 'Vulkan0'), 'partial')
        self.assertEqual(gpu.assignment(line + '\noffloaded 0/29 layers to GPU', 'Vulkan0'), 'none')
        self.assertEqual(gpu.offloaded('load_tensors: offloaded 29/29 layers to GPU\n'), (29, 29))
        self.assertIsNone(gpu.offloaded('nothing'))


class Tick(unittest.TestCase):
    def test_no_card_cancels(self):
        for out in (NONE, SOFT):
            r = chooser.enable_gpu(check=check(out))
            self.assertFalse(r['ok'])
            self.assertTrue(r['message'])
            self.assertEqual(r['warnings'], [])

    def test_card_found_warns_for_models_that_do_not_fit(self):
        r = chooser.enable_gpu(check=check(RX))
        self.assertTrue(r['ok'])
        self.assertEqual(r['warnings'], [])
        r = chooser.enable_gpu(check=lambda: dict(ok=True, device=dev(3000), devices=[], reason=''))
        self.assertTrue(r['ok'])  # a warning, not a refusal
        self.assertEqual(sorted(w.split(' needs')[0] for w in r['warnings']), ['Qwen3.5 4B'])


def data(**better):
    d = copy.deepcopy(results.R)
    for k, v in better.items():
        d[k.replace('_', '-').replace('-5', '.5').replace('1-8', '1.8').replace('1-0', '1.0').replace('1-7b', '1.7b')]['better'] = v
    return d


class Auto(unittest.TestCase):
    V = lambda s, *ids: [entry(i) for i in ids]

    def auto(s, have, **k):
        k.setdefault('ram', 32)
        return chooser.auto('vision', have=s.V(*have), **k)

    def test_shipped_data_gives_the_defaults(self):
        # no accuracy trial has passed yet, so nothing is promoted, with or without a card
        for k in (dict(), dict(use_gpu=True, device=dev(8000))):
            for role, have, want in (
                ('vision', ['glm-ocr', 'paddleocr-vl-1.8', 'minicpm-ocr-1.0'], 'glm-ocr'),
                ('text', ['qwen3-1.7b', 'qwen3.5-4b'], 'qwen3-1.7b'),
            ):
                a = chooser.auto(role, have=[entry(i) for i in have], ram=32, **k)
                self.assertEqual((a['entry']['id'], a['suggest']), (want, None))

    def test_nothing_installed(self):
        a = self.auto([])
        self.assertEqual((a['entry'], a['backend']), (None, None))

    def test_better_but_too_slow_on_the_processor_is_not_picked(self):
        a = self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=data(paddleocr_vl_1_8=True))
        self.assertEqual((a['entry']['id'], a['backend']), ('glm-ocr', 'cpu'))

    def test_better_and_fast_on_the_card_is_picked(self):
        d = data(paddleocr_vl_1_8=True)
        a = self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=d, use_gpu=True, device=dev(8000))
        self.assertEqual((a['entry']['id'], a['backend']), ('paddleocr-vl-1.8', 'gpu'))
        self.assertIn('graphics card', a['why'])
        # the card is there but the box is not ticked: the processor rule applies
        self.assertEqual(self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=d, device=dev(8000))['entry']['id'], 'glm-ocr')
        # the card is too small for it: the processor rule applies
        a = self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=d, use_gpu=True, device=dev(2000))
        self.assertEqual((a['entry']['id'], a['backend']), ('glm-ocr', 'cpu'))

    def test_better_model_not_downloaded_is_suggested_never_fetched(self):
        a = self.auto(['glm-ocr'], data=data(paddleocr_vl_1_8=True), use_gpu=True, device=dev(8000))
        self.assertEqual((a['entry']['id'], a['suggest']['id']), ('glm-ocr', 'paddleocr-vl-1.8'))

    def test_too_little_memory(self):
        a = self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=data(paddleocr_vl_1_8=True), use_gpu=True, device=dev(8000), ram=3.5)
        self.assertEqual(a['entry']['id'], 'glm-ocr')

    def test_same_answer_twice_and_ties_go_to_the_faster(self):
        d = data(paddleocr_vl_1_8=True, minicpm_ocr_1_0=True)
        k = dict(data=d, use_gpu=True, device=dev(8000))
        a = self.auto(['minicpm-ocr-1.0', 'glm-ocr', 'paddleocr-vl-1.8'], **k)
        b = self.auto(['paddleocr-vl-1.8', 'glm-ocr', 'minicpm-ocr-1.0'], **k)
        self.assertEqual((a['entry']['id'], b['entry']['id']), ('paddleocr-vl-1.8',) * 2)

    def test_untested_model_is_never_picked_automatically(self):
        d = data()
        del d['paddleocr-vl-1.8']
        a = self.auto(['glm-ocr', 'paddleocr-vl-1.8'], data=d, use_gpu=True, device=dev(8000))
        self.assertEqual(a['entry']['id'], 'glm-ocr')


class Rows(unittest.TestCase):
    def test_every_listed_model_is_offered(self):
        with tempfile.TemporaryDirectory() as d:
            R = chooser.rows('vision', d, ram=32) + chooser.rows('text', d, ram=32)
            self.assertEqual(sorted(r['id'] for r in R), sorted(e['id'] for e in registry.MODELS))
            for r in R:
                self.assertFalse(r['installed'])
                self.assertTrue(r['licence'] and r['size'].endswith('GB'))
            self.assertEqual({r['id']: r['tag'] for r in R}['glm-ocr'], 'Default')
            self.assertEqual({r['id']: r['tag'] for r in R}['paddleocr-vl-1.8'], 'Tested')

    def test_warnings_inform_and_do_not_forbid(self):
        e = entry('minicpm-ocr-1.0')
        W = chooser.warnings(e, ram=32)
        self.assertTrue(any('3.2 times' in w for w in W), W)
        self.assertEqual(chooser.warnings(e, dev(8000), True, ram=32), [])
        W = chooser.warnings(e, dev(1000), True, ram=2)
        self.assertEqual(len(W), 3)  # memory, card, speed
        d = data()
        del d[e['id']]
        self.assertEqual(chooser.tag(e, d), 'Untested')
        self.assertIn('Not tested with this program.', chooser.warnings(e, ram=32, data=d))

    def test_hand_pick_wins_over_automatic_when_installed(self):
        with tempfile.TemporaryDirectory() as d:
            p = chooser.pick('vision', 'minicpm-ocr-1.0', d, ram=32)
            self.assertTrue(p['automatic'])  # not installed: falls back, and says so
            self.assertIsNone(p['entry'])

    def test_results_window(self):
        t = results.report(entry('paddleocr-vl-1.8'))
        for x in ('Apache-2.0', '82.1 %', '39 lines', 'Processor only: 4.01', 'Graphics card: 0.39', 'Hebrew: Not yet tested', 'Hand-checked text: Not yet tested', '2026-12-31', 'RX 7600'):
            self.assertIn(x, t)
        self.assertNotIn('31', t.replace('2026-12-31', ''))  # the unverified 31 % figure is not shown
        t = results.report(dict(entry('glm-ocr'), id='mine', label='Mine'), data={})
        self.assertIn('Not yet tested', t)

    def test_every_listed_model_has_recorded_results(self):
        self.assertEqual(sorted(results.R), sorted(e['id'] for e in registry.MODELS))
        self.assertFalse(any(r['better'] for r in results.R.values()))


class Download(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.home = self.t.name
        self.bytes = {'a.gguf': b'A' * 3000, 'mmproj-a.gguf': b'B' * 2000}
        self.e = dict(
            id='t', role='vision', tier='optional', default=False, label='T', repo='o/r', rev='abc', licence='MIT', prompt=None, ram_gb=1,
            files=[dict(part=p, name=n, size=len(b), sha256=hashlib.sha256(b).hexdigest()) for p, (n, b) in zip(('model', 'mmproj'), self.bytes.items())],
        )
        self.asked = []
        chooser.CHUNK, self.chunk = 512, chooser.CHUNK
        self.addCleanup(lambda: setattr(chooser, 'CHUNK', self.chunk))

    def opener(self, swap=None, fail=None):
        def f(url, timeout=0):
            self.asked.append(url)
            name = url.rsplit('/', 1)[1]
            if name == fail:
                raise OSError('network down')
            return io.BytesIO((swap or {}).get(name, self.bytes[name]))

        return f

    def ls(self):
        return sorted(os.listdir(self.home))

    def test_download_verifies_and_installs(self):
        seen = []
        p = chooser.download(self.e, self.home, opener=self.opener(), progress=lambda a, b, n: seen.append((a, b)), free=10**9)
        self.assertEqual(p, os.path.join(self.home, 'a.gguf'))
        self.assertEqual([x for x in self.ls() if not x.startswith('.')], ['a.gguf', 'mmproj-a.gguf'])
        self.assertEqual(self.asked, ['https://huggingface.co/o/r/resolve/abc/a.gguf', 'https://huggingface.co/o/r/resolve/abc/mmproj-a.gguf'])
        self.assertEqual(seen[-1], (5000, 5000))
        self.assertTrue(chooser.present(self.e, self.home))
        self.asked.clear()
        chooser.download(self.e, self.home, opener=self.opener(), free=10**9)
        self.assertEqual(self.asked, [])  # nothing is fetched twice

    def test_wrong_bytes_are_refused_and_leave_nothing(self):
        for swap in ({'a.gguf': b'X' * 3000}, {'a.gguf': b'A' * 2999}, {'a.gguf': b'A' * 4000}):
            with self.assertRaises(ValueError):
                chooser.download(self.e, self.home, opener=self.opener(swap), free=10**9)
            self.assertEqual(self.ls(), [])

    def test_wrong_download_does_not_replace_a_good_file(self):
        chooser.download(self.e, self.home, opener=self.opener(), free=10**9)
        os.remove(os.path.join(self.home, 'mmproj-a.gguf'))
        with self.assertRaises(ValueError):
            chooser.download(self.e, self.home, opener=self.opener({'mmproj-a.gguf': b'X' * 2000}), free=10**9)
        with open(os.path.join(self.home, 'a.gguf'), 'rb') as f:
            self.assertEqual(f.read(), self.bytes['a.gguf'])
        self.assertFalse(chooser.present(self.e, self.home))

    def test_cancel_and_network_failure_leave_nothing(self):
        stop = threading.Event()
        with self.assertRaises(chooser.Stopped):
            chooser.download(self.e, self.home, opener=self.opener(), cancel=stop, progress=lambda a, b, n: a >= 1024 and stop.set(), free=10**9)
        self.assertEqual(self.ls(), [])
        with self.assertRaises(OSError):
            chooser.download(self.e, self.home, opener=self.opener(fail='a.gguf'), free=10**9)
        self.assertEqual(self.ls(), [])

    def test_full_disk_is_refused_before_anything_is_fetched(self):
        with self.assertRaises(ValueError) as x:
            chooser.download(self.e, self.home, opener=self.opener(), free=5000 + chooser.SPARE - 1)
        self.assertIn('Not enough room', str(x.exception))
        self.assertEqual((self.asked, self.ls()), ([], []))

    def test_second_file_failure_reuses_verified_first_part(self):
        with self.assertRaisesRegex(ValueError, 'This file was not installed'):
            chooser.download(self.e, self.home, opener=self.opener({'mmproj-a.gguf': b'bad'}), free=10**9)
        self.assertEqual(self.ls(), ['a.gguf'])
        self.assertFalse(chooser.present(self.e, self.home))
        self.asked.clear()
        chooser.download(self.e, self.home, opener=self.opener(), free=10**9)
        self.assertEqual([url.split('/')[-1] for url in self.asked], ['mmproj-a.gguf'])

    def test_remove(self):
        chooser.download(self.e, self.home, opener=self.opener(), free=10**9)
        chooser.remove(self.e, self.home)
        self.assertEqual([x for x in self.ls() if not x.startswith('.')], [])


SERVER = r'''#!%s
import os, socket, sys
a = sys.argv[1:]
open(os.environ['FAKE_LOG'], 'a').write(' '.join(a) + '\n')
card = a[a.index('--device') + 1] != 'none'
if card and os.environ.get('FAKE_CARD') == 'fails':
    print('0.00 E failed to allocate Vulkan0 buffer'); sys.exit(1)
if card and '-lv' in a and a[a.index('-lv') + 1] == '5' and os.environ.get('FAKE_CARD') != 'quiet':
    print('0.00.116.035 I llama_prepare_model_devices: using device Vulkan0 (AMD Radeon RX 7600)')
    print('0.00.237.564 D load_tensors: layer   0 assigned to device Vulkan0, is_swa = 0')
    n = 12 if os.environ.get('FAKE_CARD') == 'partial' else 29
    print('0.00.572.633 I load_tensors: offloaded', str(n) + '/29 layers to GPU', flush=True)
else:
    print('0.02.932.223 I srv  server_run_i: model loaded', flush=True)
s = socket.socket(socket.AF_UNIX); s.bind(a[a.index('--host') + 1]); s.listen(5)
while True:
    c, _ = s.accept(); c.recv(65536)
    c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}'); c.close()
''' % sys.executable


class Load(unittest.TestCase):
    """the real Reader against a fake llama-server"""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        d = self.t.name
        self.server = d + '/llama-server'
        with open(self.server, 'w') as f:
            f.write(SERVER)
        os.chmod(self.server, os.stat(self.server).st_mode | stat.S_IXUSR)
        os.mkdir(d + '/m')
        for n in ('mine.gguf', 'mmproj-mine.gguf'):
            with open(f'{d}/m/{n}', 'wb') as f:
                f.write(b'x' * 100)
        self.log = d + '/args'
        self.env = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.env)))
        os.environ.update(SCANTOTEXT_LLAMA=self.server, FAKE_LOG=self.log)
        os.environ.pop(gpu.ENV, None)
        self.probe = gpu.probe
        self.addCleanup(lambda: setattr(gpu, 'probe', self.probe))

    def load(self, card=None, fails=False):
        from scantotext.model import Reader

        if card is not None:
            os.environ[gpu.ENV] = '1'
            gpu.plan.__kwdefaults__['check'] = check(card)
            self.addCleanup(lambda: gpu.plan.__kwdefaults__.__setitem__('check', self.probe))
        if fails:
            os.environ['FAKE_CARD'] = 'fails'
        r = Reader(self.t.name + '/m')
        try:
            with open(self.log) as log:
                return r.backend, r.backend_note, r.listed, log.read().strip().split('\n')
        finally:
            r.close()

    def test_selected_text_model_loaded_for_both_tasks_and_reported(self):
        from scantotext import context, lookup, model, pipeline
        home = Path(self.t.name) / 'm'
        models = copy.deepcopy(registry.MODELS)
        for e in models:
            if e['role'] == 'text':
                f = e['files'][0]
                payload = e['id'].encode()
                f.update(size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
                (home / f['name']).write_bytes(payload)
        selected = entry('qwen3.5-4b')['files'][0]['name']
        options = pipeline.Options(model=str(home / 'mine.gguf'), text_model='qwen3.5-4b')
        call = model.Reader._call
        def respond(reader, method, path, *args, **kw):
            if path == '/health':
                return call(reader, method, path, *args, **kw)
            return 200, {'choices': [{'message': {'content': '{"name":"search_books","arguments":{"title":"Pride"}}'}}]}
        lookup_info = {}
        with patch.object(registry, 'MODELS', models), patch.object(registry, 'HOME', str(home)), \
                patch.object(model.Reader, '_call', respond), patch.object(context, 'targets', return_value=[(0, 0)]), \
                patch.object(context, 'suggest', return_value={}), patch.object(pipeline, 'cool'):
            self.assertEqual(model.find(str(home))[0], options.model)
            title, reader = lookup.tool_query('Pride 123', options.model, None, options.text_model, lookup_info)
            self.assertEqual((title, reader), ('Pride', Path(selected).stem))
            _, ctx = context.proof(options.model, [], {}, 1, lambda *a: None, None, 0, options.text_model)
            self.assertIsNone(context.model_file(options.model, 'glm-ocr'))
            self.assertEqual(Path(context.model_file(options.model, 'auto')).name, 'Qwen3-1.7B-Q8_0.gguf')
            (home / selected).unlink()
            self.assertIsNone(context.model_file(options.model, options.text_model))
        args = Path(self.log).read_text().splitlines()
        self.assertEqual(len(args), 2)
        for line in args:
            self.assertIn('-m ' + str(home / selected) + ' ', line)
            self.assertIn('--device none', line)
        result = pipeline.Result('test', [], [], dict(context=ctx, lookup_model=lookup_info))
        text = report.markdown(result, options)
        for key in ('Title lookup model', 'Contextual review'):
            self.assertIn(key + ': Completed; ' + Path(selected).stem + ' (verified), on the processor, chosen by hand', text)

    def test_box_off_runs_on_the_processor(self):
        b, note, listed, calls = self.load()
        self.assertEqual((b, note, listed, len(calls)), ('cpu', '', False, 1))
        self.assertIn('--device none', calls[0])
        self.assertNotIn('-lv', calls[0])

    def test_box_on_with_a_card(self):
        b, note, _, calls = self.load(RX)
        self.assertEqual((b, note, len(calls)), ('gpu', 'AMD Radeon RX 7600 (RADV NAVI33)', 1))
        self.assertIn('--device Vulkan0 -ngl all', calls[0])
        self.assertIn('-lv 5', calls[0])

    def test_quiet_server_does_not_claim_gpu(self):
        os.environ['FAKE_CARD'] = 'quiet'
        backend, note, _, calls = self.load(RX)
        self.assertEqual((backend, len(calls)), ('cpu', 2))
        self.assertIn('did not confirm', note)
        self.assertNotIn('-lv', calls[1])

    def test_partial_offload_restarts_on_cpu(self):
        os.environ['FAKE_CARD'] = 'partial'
        backend, note, _, calls = self.load(RX)
        self.assertEqual((backend, len(calls)), ('cpu', 2))
        self.assertIn('full model', note)
        self.assertIn('--device none', calls[1])

    def test_box_on_but_the_card_is_gone_at_start(self):
        b, note, _, calls = self.load(NONE)
        self.assertEqual((b, len(calls)), ('cpu', 1))
        self.assertIn('No graphics card', note)
        self.assertIn('--device none', calls[0])

    def test_card_fails_to_load_the_model_then_the_processor_does(self):
        b, note, _, calls = self.load(RX, fails=True)
        self.assertEqual((b, len(calls)), ('cpu', 2))
        self.assertIn('could not load', note)
        self.assertIn('--device Vulkan0', calls[0])
        self.assertIn('--device none', calls[1])

    def test_report_names_model_and_backend(self):
        n = dict(model=dict(name='GLM-OCR-Q8_0', listed=True, backend='gpu', backend_note='card'))
        self.assertEqual(report.used(n), '; GLM-OCR-Q8_0 (verified), on the graphics card')
        n = dict(model=dict(name='mine', listed=False, backend='cpu', backend_note='No graphics card was found.', choice='automatically'))
        self.assertEqual(report.used(n), '; mine (untested model), on the processor (No graphics card was found), chosen automatically')
        self.assertEqual(report.used({}), '')
        self.assertEqual(report.used(dict(model=dict(name='', stopped=True))), '')


if __name__ == '__main__':
    unittest.main()
