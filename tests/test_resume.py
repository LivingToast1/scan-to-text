import os, threading, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from scantotext import thermal, pipeline as p, clean
from scantotext.source import Source, ScanError


class Restart(unittest.TestCase):
    def test_xdg_state_home(self):
        from scantotext import resume
        with patch.dict(os.environ, SCANTOTEXT_RESUME='', HOME=str(self.path), XDG_STATE_HOME=str(self.root)):
            with patch.object(tempfile, 'gettempdir', side_effect=FileNotFoundError):
                self.assertEqual(resume.root(), self.root / 'scan-to-text/resume')
        with patch.dict(os.environ, SCANTOTEXT_RESUME='', HOME=str(self.path), XDG_STATE_HOME='relative',
                        XDG_CACHE_HOME=str(self.root / 'fallback')):
            self.assertEqual(resume.root(), self.root / 'fallback/scan-to-text/resume')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, SCANTOTEXT_RESUME=temp.name, SCANTOTEXT_THREADS='1')
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root / 'scan.png'
        Image.new('L', (120, 120), 255).save(self.path)

    def test_mobile_hold_after_restart(self):
        stop = threading.Event()
        with patch.object(thermal, 'android', return_value=True), patch.object(thermal, 'phone') as sensor:
            self.assertEqual(p.workers(12), 1)
            sensor.return_value = (2, 330)
            with self.assertRaises(p.Cancelled):
                thermal.wait(0, None, stop, lambda _: stop.set())
            self.assertTrue((self.root / 'cooling').exists())
            sensor.side_effect = [(1, 350), (0, 370), (0, 360)]
            sleeps = []
            thermal.wait(0, None, sleep=sleeps.append)
            self.assertEqual(sleeps, [3, 3])
            sensor.side_effect = [(-1, 390), (-1, 350)]
            thermal.wait(0, None, sleep=sleeps.append)
            self.assertEqual(len(sleeps), 3)
            sensor.side_effect = None
            sensor.return_value = (-1, -1)
            with self.assertRaises(ScanError):
                thermal.wait(0, None, sleep=sleeps.append)

    def test_no_hot_timeout_or_sensor_bypass(self):
        with patch.object(thermal, 'reading', side_effect=[True] * 205 + [None, False]):
            pauses = []
            thermal.wait(77, None, sleep=pauses.append)
            self.assertEqual(len(pauses), 206)
        with patch.object(thermal, 'reading', side_effect=[True] + [OSError()] * 3):
            with self.assertRaises(ScanError):
                thermal.wait(77, None, sleep=pauses.append)

    def test_mac(self):
        with patch.object(thermal.sys, 'platform', 'darwin'), patch.object(thermal, 'mac_reader') as reader:
            reader.return_value.side_effect = [3, 2, 1]
            waits = []
            thermal.wait(77, None, sleep=waits.append)
            self.assertEqual(waits, [3, 3])

    def test_image_resume(self):
        dst = str(self.root / 'out.pdf')
        stop = threading.Event()
        def progress(n, total, msg):
            if n:
                stop.set()
        with self.assertRaises(p.Cancelled):
            clean.save(Source(self.path), dst, progress=progress, cancel=stop)
        self.assertFalse(os.path.exists(dst))
        with patch.object(clean, 'one', side_effect=AssertionError) as one:
            self.assertFalse(clean.save(Source(self.path), dst))
            one.assert_not_called()
        self.assertEqual(Source(dst).n, 1)

    def test_checkpoint_before_callback(self):
        def interrupt(n, total, msg):
            if n:
                raise RuntimeError('interrupted')
        o = p.Options()
        with patch.object(p, 'check'), patch.object(p, 'one', return_value=(1, [], {}, None)) as read:
            with self.assertRaises(RuntimeError):
                p.convert(Source(self.path), o, interrupt)
            new = self.path.rename(self.root / 'other.png')
            p.convert(Source(new), o)
            self.assertEqual(read.call_count, 1)
            next(self.root.glob('*/1')).write_bytes(b'broken')
            p.convert(Source(new), o)
            self.assertEqual(read.call_count, 2)
            Image.new('L', (120, 120), 128).save(new)
            p.convert(Source(new), o)
            self.assertEqual(read.call_count, 3)
            p.convert(Source(new), p.Options(force_ocr=True))
            self.assertEqual(read.call_count, 4)

    def test_renamed_image_order(self):
        other = self.root / 'two.png'
        Image.new('L', (120, 120), 50).save(other)
        files = [other, self.path]
        self.assertNotEqual(p.key(Source(files), p.Options()), p.key(Source(files, ordered=True), p.Options()))
        before = p.key(Source(files), p.Options())
        files[1] = self.path.rename(self.root / 'zzz.png')
        self.assertNotEqual(before, p.key(Source(files), p.Options()))

    def test_no_poll_does_not_reset_pause(self):
        latch = self.root / 'cooling'
        latch.touch()
        with patch.object(thermal.sys, 'platform', 'linux'):
            thermal.wait(0, None)
        self.assertTrue(latch.exists())

    def test_sensor_failure_is_not_a_bad_page(self):
        with patch.object(p, 'O', p.Options()), patch.object(p, 'cool', side_effect=thermal.ThermalError):
            with self.assertRaises(thermal.ThermalError):
                p.one(1)

    def test_explicit_log(self):
        src = Source(self.path)
        o = p.Options()
        log = self.root / (p.key(src, o) + '.jsonl')
        log.write_bytes(b'[]\n[1,[],{},"failed"]\n[1,[]')
        with patch.object(p, 'check'), patch.object(p, 'one', return_value=(1, [], {}, None)) as read:
            p.convert(src, o, work=self.root)
            p.convert(src, o, work=self.root)
            self.assertEqual(read.call_count, 1)

    def test_zip_releases_only_after_success(self):
        from scantotext import report
        r = p.Result('sample', [1], [[]])
        r._resume_dir = self.root / 'pages'
        r._resume_dir.mkdir()
        page = r._resume_dir / '1'
        page.touch()
        with patch.object(report, '_save') as save:
            report.save(r, None, None, 'report.md')
            self.assertTrue(page.exists())
            save.side_effect = OSError
            with self.assertRaises(OSError):
                report.save(r, None, None, 'failed.zip')
            self.assertTrue(page.exists())
            save.side_effect = None
            report.save(r, None, None, 'ok.zip')
            self.assertFalse(page.exists())
