"""Check receipts against what the fresh interpreter actually received."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agentsave
from agentsave.host_demo import observe

ROOT = Path(__file__).resolve().parents[1]


class ReceiverTests(unittest.TestCase):
    def test_compact_demo_keeps_the_reuse_control_visible(self):
        raw = subprocess.check_output(
            [sys.executable, "-BS", "-m", "agentsave", "host-demo"],
            cwd=ROOT,
            timeout=20,
        )
        self.assertEqual(
            json.loads(raw),
            {
                "cases": 4,
                "identical_start_packets": True,
                "current": "bridge",
                "field_reports": ["ferry", "rail", "bridge", "ferry"],
                "matched_replay": 4,
                "reused_answer_matches": 1,
                "irrelevant_edit_preserved_packet": True,
                "history_rows_read": [2, 2, 2, 2],
                "verified_at_restart": [4, 4, 4, 4],
            },
        )

    def test_same_start_different_supported_answers(self):
        run = subprocess.run(
            [sys.executable, "-BS", "-m", "agentsave", "host-demo", "--trace"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(run.stderr)
        report = json.loads(run.stdout)
        rows = report["cases"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({r["current"]["received"] for r in rows}), 1)
        self.assertEqual(len({r["current"]["receipt"]["checkpoint"] for r in rows}), 4)
        self.assertEqual(
            [r["revised"]["answer"] for r in rows], ["ferry", "rail", "bridge", "ferry"]
        )
        self.assertEqual(
            rows[0]["revised"]["received"], rows[-1]["revised"]["received"]
        )
        self.assertEqual(
            [r["reuse_matches"] for r in rows], [False, False, True, False]
        )
        for row in rows:
            current, revised = row["current"], row["revised"]
            for submission in (current, revised):
                raw = submission["received"].encode()
                trace = submission["receipt"]
                self.assertEqual(hashlib.sha256(raw).hexdigest(), trace["sha256"])
                self.assertEqual(len(raw), trace["bytes"])
                self.assertLessEqual(trace["bytes"], trace["budget"])
            self.assertEqual(current["answer"], "bridge")
            self.assertEqual(current["receipt"]["verified_rows"], 4)
            self.assertEqual(current["receipt"]["rows_read"], 0)
            self.assertIn("context", json.loads(current["received"]))
            self.assertEqual(
                revised["receipt"]["checkpoint"], current["receipt"]["checkpoint"]
            )
            self.assertEqual(revised["receipt"]["rows_read"], 2)
            self.assertEqual(revised["receipt"]["verified_rows"], 0)
            self.assertEqual(revised["receipt"]["archive"], "not_checked")
            received = json.loads(revised["received"])
            self.assertNotIn("context", received)
            self.assertEqual(received["evidence"], row["replay"])
            self.assertEqual(received["evidence"]["source"], "field")
            self.assertEqual(row["replay"]["value"], revised["answer"])

    def test_task_text_stays_data_and_absence_stays_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            slot = Path(directory) / "task.asav"
            canary = Path(directory) / "unexpected"
            task = f"touch {canary}"
            state = {
                "identity": "Pilot ⚓",
                "working": "Résumé",
                "tasks": [task],
                "events": [],
            }
            pin = agentsave.save(slot, state)
            raw = slot.read_bytes()
            restart = observe(
                agentsave.handoff(slot, "route", expected=pin, with_context=True)
            )
            self.assertEqual(
                json.loads(restart["received"])["context"]["tasks"], [task]
            )
            self.assertIsNone(restart["answer"])
            past = observe(
                agentsave.handoff(slot, "route", expected=pin, source="field")
            )
            self.assertIsNone(past["answer"])
            self.assertNotIn(task, past["received"])
            self.assertFalse(canary.exists())
            self.assertEqual(slot.read_bytes(), raw)

    def test_no_receipt_on_wrong_echo_bad_digest_or_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            slot = Path(folder) / "test.asav"
            pin = agentsave.save(
                slot, {"identity": "Pilot", "working": "", "tasks": [], "events": []}
            )
            packet = agentsave.handoff(slot, "route", expected=pin)
            for text, digest, problem in [
                ("changed", hashlib.sha256(packet.payload).hexdigest(), "echo"),
                (packet.payload.decode(), "0" * 64, "acknowledgement"),
            ]:
                reply = json.dumps(
                    {"received": text, "sha256": digest, "answer": None}
                ).encode()
                fake = subprocess.CompletedProcess([], 0, reply, b"")
                with (
                    patch("subprocess.run", return_value=fake) as run,
                    self.assertRaisesRegex(ValueError, problem),
                ):
                    observe(packet)
                run.assert_called_once()
            with (
                patch(
                    "subprocess.run", side_effect=subprocess.TimeoutExpired([], 10)
                ) as run,
                self.assertRaisesRegex(ValueError, "receiver failed"),
            ):
                observe(packet)
            run.assert_called_once()
