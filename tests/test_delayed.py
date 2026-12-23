import json
import unittest

from experiments import delayed as d


class Delayed(unittest.TestCase):
    def test_matched(self):
        rows = list(d.trials())
        self.assertEqual(len(rows), 96)
        self.assertEqual(len({x[:4] for x in rows}), 96)
        self.assertEqual(len({x[-1] for x in rows}), 96)
        for i, p, b, mode, wire in rows:
            data = json.loads(json.loads(wire)["messages"][1]["content"])
            self.assertEqual(len(data["log"]), p)
            self.assertEqual(json.loads(wire)["max_tokens"], 1024)
            self.assertEqual(data["log"][2][1], "wind")
            self.assertEqual(d.solve(wire), d.target(i, p, b))
            self.assertEqual(data["log"][0][1], ("D", "L")[b])
            self.assertNotIn("branch", data)
        for i in range(8):
            self.assertEqual(d.target(i, 24, 0)[1:], d.target(i, 24, 1)[1:])
            self.assertEqual(
                sum(d.target(i, p, 0)[1] != d.target(i, p, 1)[1] for p in (36, 48)), 1
            )

    def test_format_and_decision(self):
        msg = '{"route":"north","pick":"J"}'
        fence = "```json\n" + msg + "\n```"
        self.assertIsNone(d.parse("direct", fence, False))
        self.assertEqual(d.parse("direct", fence, True), (None, "north", "J"))
        for bad in (
            "extra " + msg,
            msg + "!",
            msg.replace("{", '{"pick":"K",'),
            msg.replace("north", "norh"),
        ):
            self.assertIsNone(d.parse("direct", bad, True))
        self.assertIsNone(d.parse("probe", msg, True))

    def test_oracle_and_wrong_action(self):
        items = list(d.trials())
        answers = []
        for i, p, b, m, wire in items:
            same, route, pick = d.solve(wire)
            values = {"route": route, "pick": pick}
            if m == "probe":
                values["same"] = same
            answers.append(json.dumps(values))
        self.assertEqual(d.score(items, answers, True)["probe"]["paired"], 8)
        answers[0] = (
            answers[0].replace('"J"', '"X"').replace('"K"', '"J"').replace('"X"', '"K"')
        )
        result = d.score(items, answers, False)[items[0][3]]
        self.assertEqual(
            (result["paired"], result["route"], result["pick"]), (7, 48, 47)
        )
        with self.assertRaises(ValueError):
            d.score(items, answers[:-1], True)
