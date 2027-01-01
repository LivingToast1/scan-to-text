import os, threading, unittest, tempfile
from types import SimpleNamespace
from unittest.mock import patch, mock_open

from scantotext import pipeline as p


class Scheduling(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, SCANTOTEXT_RESUME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        for context in (patch.dict(os.environ, SCANTOTEXT_THREADS='1'), patch.object(p, 'S'), patch.object(p, 'O')):
            context.start()
            self.addCleanup(context.stop)

    @patch('sys.platform', 'linux')
    def test_workers(self):
        with patch.object(os, 'sched_getaffinity', create=True) as affinity, patch(
            'scantotext.capacity.memory_limit', return_value=12
        ), patch('scantotext.capacity.core_id', side_effect=lambda i: (0, i)):
            for cpus, expected in [(1, 1), (4, 3), (64, 12)]:
                affinity.return_value = set(range(cpus))
                self.assertEqual(p.workers(), expected)
            self.assertEqual(p.workers(6), 6)
            affinity.side_effect = OSError
            with patch.object(os, 'cpu_count', return_value=4):
                self.assertEqual(p.workers(), 3)

    def test_cancel_before_start_or_after_first_result(self):
        for early in (True, False):
            cancel = threading.Event()
            pool = p.Pool(None, None, 1)
            items = iter(range(100))
            results = pool.run(int, items, cancel)
            if not early:
                next(results)
            cancel.set()
            with self.assertRaises(p.Cancelled):
                list(results)
            self.assertEqual(next(items), 0 if early else 2)
            pool.stop()  # callers also stop on exception

    def test_failure_stops_submissions(self):
        items = iter(['bad', 'bad', '3'])
        pool = p.Pool(None, None, 1)
        with self.assertRaises(ValueError):
            list(pool.run(int, items))
        self.assertEqual(next(items), '3')
        self.assertIsNone(pool.x)

    @patch('scantotext.capacity.detect', new=lambda: (2, 2))
    def test_convert_preserves_requested_order(self):
        release = threading.Event()

        def read(page):
            if page == 3:
                self.assertTrue(release.wait(3))
            return page, [(str(page), [])], {}, None

        def progress(done, total, text):
            if done == 1:
                self.assertNotEqual(text, 'Page 3 read')
                release.set()

        options = p.Options(workers=2, pages=(3, 2, 1, 5, 4, 6))
        with patch.object(p, 'check'), patch.object(p, 'one', read):
            result = p.convert(SimpleNamespace(name='test'), options, progress)
        self.assertEqual([int(page[0][0]) for page in result.pages], list(options.pages))

    @patch('sys.platform', 'darwin')
    def test_mac_pool_uses_system_readings(self):
        with patch('scantotext.capacity.subprocess.check_output', return_value='4\n4\n'), patch(
            'scantotext.capacity.memory_limit', return_value=12
        ), patch.object(os, 'sched_getaffinity', create=True) as affinity:
            self.assertEqual(p.workers(), 3)
            affinity.assert_not_called()
        with patch.object(p.thermal, 'mac_reader') as reader, patch.object(
            p, '_sensor'
        ) as sensor, patch.object(p.time, 'sleep') as pause:
            reader.return_value.side_effect = [3, 2, 1]
            p.cool(78)
            self.assertEqual(pause.call_count, 2)
            sensor.assert_not_called()

    @patch('sys.platform', 'linux')
    def test_thermal_pause(self):
        sensor = mock_open()
        sensor.return_value.read.side_effect = ['78000', '77000', '71000']
        with patch.object(p, '_sensor', return_value='cpu'), patch('builtins.open', sensor), patch.object(
            p.time, 'sleep'
        ) as pause:
            p.cool(78)
            self.assertEqual(pause.call_count, 2)
