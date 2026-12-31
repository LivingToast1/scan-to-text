import unittest
from unittest.mock import patch
from scantotext import capacity as c
from scantotext.source import ScanError


class CapacityTests(unittest.TestCase):
    def test_boolean_is_not_a_worker_count(self):
        for value in (True, False):
            with self.assertRaises(ScanError):
                c.plan(value)
        self.assertEqual(c.plan(1)['workers'], 1)
        self.assertFalse(c.plan(0)['manual'])

    def test_affinity(self):
        with patch.object(c.sys, 'platform', 'linux'), patch.object(
            c.os, 'sched_getaffinity', return_value={1, 7, 2}, create=True
        ), patch.object(c, 'core_id', side_effect=lambda cpu: (0, cpu % 6)):
            self.assertEqual(c.detect(), (2, 3))
            with patch.object(c, 'core_id', side_effect=PermissionError):
                self.assertEqual(c.detect(), (None, 3))

    def test_mac(self):
        with patch.object(c.sys, 'platform', 'darwin'), patch.object(c.subprocess, 'check_output', return_value='6\n12\n'):
            self.assertEqual(c.detect(), (6, 12))

    def test_small_machine(self):
        with patch.object(c, 'detect', return_value=(1, 1)):
            self.assertEqual(c.plan()['workers'], 1)
            self.assertEqual(c.plan(8)['workers'], 1)

    def test_android(self):
        with patch.object(c, 'detect', return_value=(8, 8)), patch.object(c.thermal, 'android', return_value=True):
            self.assertEqual(c.plan(7)['workers'], 1)
            self.assertEqual(c.plan()['maximum'], 1)

    def test_override(self):
        with patch.object(c, 'detect', return_value=(6, 12)):
            self.assertEqual(c.plan(5)['workers'], 5)
            self.assertEqual(c.plan(5, pages=2)['workers'], 2)
            self.assertEqual(c.plan(12)['workers'], 12)
            self.assertLess(c.plan()['workers'], 12)
            with self.assertRaises(ScanError):
                c.plan(-1)
            with self.assertRaises(ScanError):
                c.plan(999)

    def test_automatic_budget(self):
        with patch.object(c, 'detect', return_value=(6, 12)), patch.object(c, 'memory_limit') as mem:
            mem.return_value = 20
            self.assertEqual(c.plan()['automatic'], 10)
            mem.return_value = 3
            self.assertEqual(c.plan()['automatic'], 3)
            self.assertEqual(c.plan(4)['workers'], 4)
