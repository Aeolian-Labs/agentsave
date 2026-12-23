import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.slot = Path(folder.name) / "day one.asav"
        self.state = {
            "identity": "Coastal survey assistant",
            "working": "Résumé: inspect the pier. 🌊",
            "tasks": ["Check tide"],
            "events": [
                {
                    "at": "2040-05-04T09:00:00Z",
                    "topic": "route",
                    "source": "field",
                    "value": "ferry",
                    "reason": "High tide",
                }
            ],
        }

    def cli(self, *args, stdin=b"", code=0) -> dict:
        result = subprocess.run(
            [sys.executable, "-BS", "-m", "agentsave", *args],
            input=stdin,
            capture_output=True,
            check=False,
            cwd=Path(__file__).resolve().parents[1],
            timeout=10,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"Traceback", result.stderr)
            return {"error": result.stderr}
        self.assertEqual(result.stderr, b"")
        return json.loads(result.stdout)

    def test_portable_restart(self):
        made = self.cli("save", self.slot, stdin=json.dumps(self.state).encode())
        self.assertRegex(made["id"], "^[0-9a-f]{64}$")
        moved = self.slot.with_name("recovered.asav")
        self.slot.rename(moved)
        restored = self.cli("restore", moved)
        self.assertEqual(restored["id"], made["id"])
        self.assertIsNone(restored["parent"])
        self.assertEqual(restored["summary"], {"route": "ferry"})
        for key in ("identity", "working", "tasks"):
            self.assertEqual(restored[key], self.state[key])
        self.assertNotIn("events", restored)
        self.assertEqual(restored["archive"], "complete")
        self.assertEqual(
            self.cli("restore", moved, "--full")["events"], self.state["events"]
        )

    def test_changed_question_in_new_process(self):
        field = self.state["events"][0]
        forecast = dict(
            field, at="2040-05-05T09:00:00Z", value="bridge", source="forecast"
        )
        self.state["events"].append(forecast)
        self.cli("save", self.slot, stdin=json.dumps(self.state).encode())
        current = self.cli("recall", self.slot, "route")
        self.assertEqual((current["value"], current["rows_read"]), ("bridge", 0))
        past = self.cli("recall", self.slot, "route", "--as-of", field["at"])
        self.assertEqual(past["evidence"], field)
        revised = self.cli("recall", self.slot, "route", "--source", "field")
        self.assertEqual(revised["value"], "ferry")
        self.assertEqual(revised["rows_read"], 2)
        self.assertEqual(revised["archive"], "not_checked")
        self.assertEqual(revised["evidence"], field)
        missing = self.cli("recall", self.slot, "route", "--source", "pilot")
        self.assertEqual(missing["status"], "absent")
        self.assertIsNone(missing["value"])

    def test_verify_and_pin(self):
        saved = self.cli("save", self.slot, stdin=json.dumps(self.state).encode())
        result = self.cli("verify", self.slot, "--expected", saved["id"])
        self.assertEqual(
            result, {"id": saved["id"], "archive": "complete", "event_count": 1}
        )
        for command in ("restore", "verify", "recall"):
            args = ["route"] if command == "recall" else []
            error = self.cli(command, self.slot, *args, "--expected", "0" * 64, code=2)
            self.assertIn(b"expected", error["error"])

    def test_fork_on_disk(self):
        pin = self.cli("save", self.slot, stdin=json.dumps(self.state).encode())["id"]
        target = self.slot.with_name("tomorrow.asav")
        child = self.cli(
            "fork", self.slot, target, "--expected", pin, stdin=b'{"tasks":[]}'
        )
        actual = self.cli("restore", target, "--expected", child["id"])
        self.assertEqual(actual["parent"], pin)
        self.assertEqual(actual["tasks"], [])
        self.assertEqual(actual["summary"], {"route": "ferry"})

    def test_invalid_documents_do_not_echo_or_publish(self):
        raw = json.dumps(self.state).encode()
        for i, data in enumerate(
            (
                b'{"identity":"discard me",' + raw[1:],
                raw + b"junk",
                b"[]",
                b"\xff",
                b"[" * 2000 + b"]" * 2000,
                raw.replace(b"High tide", b"\\ud800"),
            )
        ):
            with self.subTest(size=len(data)):
                self.slot = self.slot.with_name(f"invalid-{i}.asav")
                error = self.cli("save", self.slot, stdin=data, code=2)
                self.assertNotIn(b"discard me", error["error"])
                self.assertFalse(self.slot.exists())

    def test_io_errors_are_actionable(self):
        self.assertIn(b"not found", self.cli("restore", self.slot, code=2)["error"])
        self.slot.write_bytes(b"kept")
        error = self.cli(
            "save", self.slot, stdin=json.dumps(self.state).encode(), code=2
        )
        self.assertIn(b"already exists", error["error"])
        self.assertEqual(self.slot.read_bytes(), b"kept")

    def test_demo(self):
        result = self.cli("demo")
        self.assertEqual(result["same_restored_context"], True)
        self.assertEqual(result["current_route"], "bridge")
        self.assertEqual([r["route"] for r in result["field_only"]], ["ferry", "rail"])
        self.assertEqual([r["rows_read"] for r in result["field_only"]], [2, 2])
        self.assertTrue(result["agrees_with_full_replay"])
