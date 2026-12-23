import unittest

from experiments.fence_diagnostic import unwrap


class FenceCheck(unittest.TestCase):
    def test_only_whole_single_fence(self):
        self.assertEqual(unwrap("```json\n{}\n```"), "{}")
        self.assertEqual(unwrap("```\n{}\n```"), "{}")
        for bad in [
            "{} extra",
            "earlier ```json\n{}\n```",
            "```json\n{}\n```\nextra",
            "```\n{}\n```\n```\n{}\n```",
        ]:
            self.assertEqual(unwrap(bad), bad)
