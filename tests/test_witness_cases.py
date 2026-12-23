import unittest

from experiments.witness_cases import exercise


class Cases(unittest.TestCase):
    def test_rollover(self):
        report = exercise("D", "L")
        self.assertEqual(report["restored"], 3)
        self.assertEqual(report["joint_rewind_only"], 1)
        self.assertEqual(report["refused"], 8)
