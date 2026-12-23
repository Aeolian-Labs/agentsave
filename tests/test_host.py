"""The receiver sees exactly one bounded, canonical document."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, cast

import agentsave

ROOT = Path(__file__).resolve().parents[1]


def encode(obj):
    return (
        json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


class HostTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.slot = Path(folder.name) / "first.asav"
        self.state = json.loads((ROOT / "examples/harbor.json").read_bytes())
        self.pin = agentsave.save(self.slot, self.state)

    def test_current_delivery_has_only_requested_summary(self):
        self.assertTrue(hasattr(agentsave, "handoff"), "missing handoff API")
        packet = agentsave.handoff(self.slot, "route", expected=self.pin)
        received = []

        def receive(raw):
            received.append(raw)
            return hashlib.sha256(raw).hexdigest()

        trace = packet.deliver(receive)
        expected = encode(
            {
                "format": "AgentContext/1",
                "request": {"topic": "route"},
                "via": "summary",
                "status": "found",
                "value": "bridge",
            }
        )
        self.assertEqual(received, [expected])
        self.assertEqual(packet.payload, expected)
        self.assertEqual(
            trace,
            {
                "checkpoint": self.pin,
                "sha256": hashlib.sha256(expected).hexdigest(),
                "bytes": len(expected),
                "budget": 4096,
                "rows_read": 0,
                "verified_rows": 0,
                "archive": "not_checked",
            },
        )

    def test_delivery_refuses_wrong_ack_without_retry(self):
        calls = []
        packet = agentsave.handoff(self.slot, "route", expected=self.pin)
        with self.assertRaisesRegex(ValueError, "acknowledgement"):
            packet.deliver(calls.append)
        self.assertEqual(calls, [packet.payload])

    def test_only_deliver_whole_utf8_line_including_lf(self):
        other = self.slot.with_name("wide.asav")
        self.state["events"][-1]["value"] = '⚓"\n' * 1024
        pin = agentsave.save(other, self.state)
        calls = []
        with self.assertRaisesRegex(ValueError, "budget"):
            agentsave.handoff(other, "route", expected=pin).deliver(calls.append)
        self.assertFalse(calls)
        full = agentsave.handoff(other, "route", expected=pin, budget=65536).payload
        self.assertGreater(len(full), len(full.decode()))
        for budget in (0, True, None, -1, 65537, float("inf"), len(full) - 1):
            with (
                self.subTest(budget=budget),
                self.assertRaisesRegex(ValueError, "budget"),
            ):
                agentsave.handoff(
                    other, "route", expected=pin, budget=cast(Any, budget)
                )
        exact = agentsave.handoff(other, "route", expected=pin, budget=len(full))
        self.assertEqual(exact.payload, full)
        self.assertEqual(full[-1:], b"\n")

    def test_filtered_delivery_is_only_original_evidence_or_absent(self):
        event = self.state["events"][0]
        for source, cutoff, match in [
            ("field", None, event),
            (None, event["at"], event),
            ("field", event["at"], event),
            ("missing", None, None),
            ("forecast", event["at"], None),
            (None, "2040-05-03T08:59:59Z", None),
        ]:
            query = {"topic": "route"}
            if source is not None:
                query["source"] = source
            if cutoff is not None:
                query["as_of"] = cutoff
            with self.subTest(query=query):
                packet = agentsave.handoff(
                    self.slot, "route", expected=self.pin, source=source, as_of=cutoff
                )
                body = {
                    "format": "AgentContext/1",
                    "request": query,
                    "via": "history",
                    "status": "found" if match else "absent",
                    "evidence": match,
                }
                self.assertEqual(packet.payload, encode(body))
                self.assertEqual(packet.archive, "not_checked")
                self.assertEqual(packet.verified_rows, 0)
                self.assertNotIn(b"bridge", packet.payload)

    def test_required_evidence_never_falls_back_to_summary(self):
        self.slot.write_bytes(self.slot.read_bytes().replace(b"ferry", b"wrong"))
        calls = []
        with self.assertRaisesRegex(ValueError, "changed evidence"):
            agentsave.handoff(
                self.slot, "route", expected=self.pin, source="field"
            ).deliver(calls.append)
        self.assertEqual(calls, [])
        self.assertIn(
            b"bridge", agentsave.handoff(self.slot, "route", expected=self.pin).payload
        )

    def test_resume_context_requires_opt_in_and_complete_archive(self):
        context = {k: self.state[k] for k in ("identity", "working", "tasks")}
        packet = agentsave.handoff(
            self.slot, "route", expected=self.pin, with_context=True
        )
        current = json.loads(
            agentsave.handoff(self.slot, "route", expected=self.pin).payload
        )
        self.assertEqual(packet.payload, encode(dict(current, context=context)))
        self.assertEqual(
            (packet.archive, packet.verified_rows, packet.rows_read), ("complete", 3, 0)
        )
        with self.assertRaisesRegex(ValueError, "budget"):
            agentsave.handoff(
                self.slot,
                "route",
                expected=self.pin,
                with_context=True,
                budget=len(packet.payload) - 1,
            )
        for args in ({"source": "field"}, {"as_of": self.state["events"][0]["at"]}):
            with self.assertRaisesRegex(ValueError, "context"):
                agentsave.handoff(
                    self.slot,
                    "route",
                    expected=self.pin,
                    with_context=True,
                    source=args.get("source"),
                    as_of=args.get("as_of"),
                )

    def test_unrelated_missing_row_blocks_resume_but_not_support(self):
        other = self.slot.with_name("partial.asav")
        last = dict(self.state["events"][1], at="2040-05-03T12:00:00Z")
        pin = agentsave.fork(self.slot, other, {"events": [last]}, expected=self.pin)
        other.write_bytes(other.read_bytes()[: -len(encode(last))])
        field = agentsave.handoff(other, "route", expected=pin, source="field")
        self.assertEqual(json.loads(field.payload)["evidence"], self.state["events"][0])
        self.assertEqual((field.archive, field.rows_read), ("not_checked", 2))
        with self.assertRaisesRegex(ValueError, "changed evidence"):
            agentsave.handoff(other, "route", expected=pin, with_context=True)

    def test_no_implicit_permission_or_unpinned_host(self):
        for kw in (
            {"expected": None},
            {"expected": "0" * 64},
            {"expected": self.pin, "with_context": "false"},
            {"expected": self.pin, "with_context": 1},
            {"expected": self.pin, "source": ""},
        ):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                agentsave.handoff(self.slot, "route", **cast(Any, kw))

    def test_cli_emits_only_wire_bytes_or_nothing(self):
        def run(*args):
            return subprocess.run(
                [
                    sys.executable,
                    "-BS",
                    "-m",
                    "agentsave",
                    "handoff",
                    self.slot,
                    "route",
                    *args,
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                timeout=10,
            )

        flags = ("--expected", self.pin)
        expected = agentsave.handoff(
            self.slot, "route", source="field", expected=self.pin
        ).payload
        good = run(*flags, "--source", "field", "--budget", str(len(expected)))
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(good.stdout, expected)
        self.assertFalse(good.stderr)
        resume = run(*flags, "--with-context")
        self.assertEqual(
            json.loads(resume.stdout)["context"]["tasks"], self.state["tasks"]
        )
        at = self.state["events"][0]["at"]
        self.assertEqual(
            json.loads(run(*flags, "--as-of", at).stdout)["evidence"],
            self.state["events"][0],
        )
        for bad in [
            (),
            ("--expected", "f" * 64),
            (*flags, "--budget", "0"),
            (*flags, "--source", "field", "--budget", str(len(expected) - 1)),
            (*flags, "--source", "field", "--with-context"),
        ]:
            fail = run(*bad)
            self.assertEqual((fail.returncode, fail.stdout), (2, b""))
            self.assertNotIn(b"ferry", fail.stderr)

    def test_why_without_knowing_source_or_time(self):
        run = subprocess.run(
            [
                sys.executable,
                "-BS",
                "-m",
                "agentsave",
                "handoff",
                self.slot,
                "route",
                "--expected",
                self.pin,
                "--evidence",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        doc = json.loads(run.stdout)
        self.assertEqual(
            doc,
            {
                "format": "AgentContext/1",
                "request": {"topic": "route", "evidence": True},
                "via": "history",
                "status": "found",
                "evidence": self.state["events"][-1],
            },
        )
        self.assertEqual(
            agentsave.handoff(
                self.slot, "route", expected=self.pin, evidence=True
            ).rows_read,
            1,
        )
        with self.assertRaises(ValueError):
            agentsave.handoff(
                self.slot, "route", expected=self.pin, evidence=cast(Any, "yes")
            )
        with self.assertRaises(ValueError):
            agentsave.handoff(
                self.slot, "route", expected=self.pin, evidence=True, with_context=True
            )
