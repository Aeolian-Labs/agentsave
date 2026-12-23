import unittest

from experiments.recovery_matrix import drill, question, uncertain
from experiments.segment_cost import measure


class RecoveryMatrix(unittest.TestCase):
    def test_old_index_and_witness(self):
        self.assertEqual(question("DDLLDLLLLL"), "D")
        self.assertEqual(question("DDLLLLLLLL"), "L")
        self.assertTrue(uncertain("DDLLDLLLLL", 4))
        self.assertEqual(question("DDDDDDDDLL"), "-")

    def test_drill(self):
        rows = list(drill("DDLLDLLLLL"))
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[4], ["?", "D", True, True, False])
        self.assertEqual(rows[9][2:], [False, True, False])

    def test_real_bytes_and_encodes(self):
        result = measure(8)
        self.assertEqual(result["journal"]["cold_encodes"], 9)
        self.assertEqual(result["segments"]["cold_encodes"], 1)
        self.assertGreater(result["segments"]["cold_files"], 1)
        self.assertLess(result["segments"]["written"], result["journal"]["written"])
