import unittest

from agentsave import extract

GOOD = {"route": "north", "pick": "K"}


class ExtractTest(unittest.TestCase):
    def test_strict_only_whole_object(self):
        self.assertEqual(extract.parse('{"route":"north","pick":"K"}', "strict"), GOOD)
        self.assertIsNone(
            extract.parse('```json\n{"route":"north","pick":"K"}\n```', "strict")
        )
        self.assertIsNone(
            extract.parse('Answer:\n{"route":"north","pick":"K"}', "strict")
        )

    def test_fence_no_prose_around_object(self):
        body = '```json\n{"route":"north","pick":"K"}\n```'
        self.assertEqual(extract.parse(body, "fence"), GOOD)
        self.assertEqual(extract.parse('{"route":"north","pick":"K"}', "fence"), GOOD)
        self.assertIsNone(extract.parse(body + "\nDone.", "fence"))
        self.assertIsNone(
            extract.parse('Answer:\n{"route":"north","pick":"K"}', "fence")
        )

    def test_first_handles_fence_prose_and_nesting(self):
        body = '```json\n{"route":"north","pick":"K"}\n```'
        for text in (
            body,
            "Here is my answer:\n" + body + "\nHope that helps.",
            'So route is {"route":"north","pick":"K"} and that is final.',
            '{"route":"north","pick":"K","why":{"a":1,"b":[2,3]}}',
            'noise {not json} then {"route":"north","pick":"K"}',
        ):
            got = extract.parse(text, "first")
            if not isinstance(got, dict):
                self.fail(f"no object for {text!r}")
            self.assertEqual({k: got[k] for k in ("route", "pick")}, GOOD, text)

    def test_first_takes_earliest_object(self):
        text = 'First {"a":1} then {"b":2}'
        self.assertEqual(extract.parse(text, "first"), {"a": 1})
        text = '```json\n{"a":1}\n```\nand plain {"b":2}'
        self.assertEqual(extract.parse(text, "first"), {"a": 1})

    def test_non_object_json_is_none(self):
        self.assertIsNone(extract.parse("[1, 2]", "strict"))
        self.assertIsNone(extract.parse("42", "first"))
        # an object inside a list is still the first object found anywhere
        self.assertEqual(extract.parse('["a", {"b":1}]', "first"), {"b": 1})
        self.assertEqual(
            extract.parse('{"a": [1, {"b": 2}]}', "first"), {"a": [1, {"b": 2}]}
        )

    def test_bad_input(self):
        self.assertIsNone(extract.parse("", "first"))
        self.assertIsNone(extract.parse("no json here", "first"))
        self.assertIsNone(extract.parse("```json\nnot json\n```", "first"))
        self.assertIsNone(extract.parse(None, "first"))
        with self.assertRaises(ValueError):
            extract.parse("{}", "lenient")

    def test_report_states_mode(self):
        body = '```json\n{"route":"north","pick":"K"}\n```'
        self.assertEqual(extract.parse_report('{"a":1}'), ({"a": 1}, "strict"))
        self.assertEqual(extract.parse_report(body), (GOOD, "fence"))
        self.assertEqual(extract.parse_report("Answer: " + body), (GOOD, "first"))
        self.assertEqual(extract.parse_report("nothing"), (None, None))
        self.assertEqual(extract.extract_json(body), GOOD)


if __name__ == "__main__":
    unittest.main()
