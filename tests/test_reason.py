import tempfile
import unittest
from pathlib import Path

from experiments import reason as r


class Reason(unittest.TestCase):
    def packets(self):
        out = {}
        for i in range(8):
            w = r.world(i)
            with tempfile.TemporaryDirectory() as tmp:
                chain, full, _ = r._store(w, Path(tmp))
                for q in r.QUESTS:
                    for a in r.ARMS:
                        out[i, q, a] = r.payload(w, a, q, chain, full)
        return out

    def test_oracle_matrix(self):
        p = self.packets()
        for i in range(8):
            w = r.world(i)
            for q in r.QUESTS:
                expect = w["x"]
                if w["kind"] == "A" and q != "q1":
                    for a in ("S", "L"):
                        self.assertEqual(r.solve(p[i, q, a])[0], w["x"])
                    for a in ("C", "F"):
                        self.assertEqual(r.solve(p[i, q, a])[0], w["y"])
                else:
                    for a in r.ARMS:
                        self.assertEqual(r.solve(p[i, q, a])[0], expect)
                for a in r.ARMS:
                    route, pick = r.solve(p[i, q, a])
                    self.assertEqual(pick, next(k for k, c in w["carriers"] if c == route))

    def test_packet_shapes(self):
        p = self.packets()
        self.assertEqual(len(p), 128)
        self.assertEqual([len(p[0, "q1", a]["rows"]) for a in r.ARMS], [0, 1, 3, 4])
        self.assertEqual([len(p[2, "q1", a]["rows"]) for a in r.ARMS], [0, 1, 3, 5])
        self.assertNotIn("notice", p[0, "q1", "C"])
        self.assertIn("notice", p[0, "qa", "C"])
        self.assertEqual(p[0, "q1", "S"]["current"], {"route": r.world(0)["x"]})

    def test_parse_modes(self):
        good = '{"route": "south", "pick": "K"}'
        fenced = "```json\n" + good + "\n```"
        prose = fenced + "\n\n**Reasoning:** because P is discredited."
        self.assertIsNone(r.parse(fenced, "strict"))
        self.assertEqual(r.parse(fenced, "fence"), ("south", "K"))
        self.assertIsNone(r.parse(prose, "fence"))
        self.assertEqual(r.parse(prose, "first"), ("south", "K"))
        self.assertEqual(r.parse("note: " + good, "first"), ("south", "K"))
        self.assertIsNone(r.parse('{"route":"east","pick":"K"}', "first"))
        self.assertIsNone(r.parse('{"route":"south","pick":"K","basis":"x"}', "first"))

    def test_roster_and_self_score(self):
        items = list(r.trials())
        self.assertEqual(len(items), 128)
        self.assertEqual(len({(i, q, a) for i, q, a, _ in items}), 128)
        stats = r.score(items, r.offline_answers())
        self.assertEqual(stats["strict"]["joint"], {"C": 8, "F": 8})
        self.assertEqual(stats["first"][("A", "C", "qa")]["exact"], 4)
        # constant baseline (north/J) passes only the one B world with X=north, J->north
        bad = ['{"route":"north","pick":"J"}'] * 128
        self.assertEqual(r.score(items, bad)["first"]["joint"], {"C": 1, "F": 1})


if __name__ == "__main__":
    unittest.main()
