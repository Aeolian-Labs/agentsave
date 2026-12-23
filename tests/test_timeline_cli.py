import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentsave import Timeline


def run(*args, data=None, reject=None):
    p = subprocess.run(
        [sys.executable, "-BS", "-m", "agentsave", *args],
        input=json.dumps(data).encode() if data is not None else b"",
        capture_output=True,
        timeout=20,
        check=False,
    )
    if reject is not None:
        if (
            p.returncode != 2
            or p.stdout
            or reject not in p.stderr.decode()
            or b"Traceback" in p.stderr
        ):
            raise AssertionError((p.returncode, p.stderr[:350]))
    elif p.returncode != 0 or p.stderr:
        raise AssertionError(p.stderr[:520])
    return p.stdout


class NavigationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "lab.atime"

    def call(self, op, *args, **opts):
        return run("timeline", op, self.path, *args, **opts)

    def test_restart_demo(self):
        result = json.loads(run("timeline-demo", "--keep", self.path))
        self.assertEqual(result, json.loads(run("timeline-demo")))
        self.assertEqual(result["decisions"], ["D", "L", "D"])
        self.assertEqual(result["changed_rows"], [5])
        self.assertTrue(result["identical_packets"])
        self.assertTrue(result["exact_recovery"])
        self.assertEqual(json.loads(self.call("status")), result["status"])
        for ref, letters in [
            ("day4", "DDLL"),
            ("first", "DDLLDLLLLL"),
            ("alternative", "DDLLLLLLLL"),
            ("main", "DDLLDLLLLLD"),
        ]:
            state = json.loads(self.call("restore", ref, "--full"))
            self.assertEqual("".join(e["value"] for e in state["events"]), letters)

    def test_cold_switch_evidence_pins_and_exact_exports(self):
        revision = None

        def change(op, *args, **opts):
            nonlocal revision
            res = json.loads(
                self.call(
                    op, *args, *(["--revision", revision] if revision else []), **opts
                )
            )
            revision = res["revision"]
            return res

        def full(*refs):
            return self.call("restore", *refs, "--full")

        def row(i, v):
            return {
                "at": f"2040-06-{i:02}T02:00:00Z",
                "topic": "fault",
                "value": v,
                "source": "log",
                "reason": "Reported",
            }

        def update(letter):
            return {
                "working": "later",
                "tasks": [],
                "events": [row(5, letter), row(6, "L")],
            }

        root = {
            "identity": "Observer",
            "tasks": ["Inspect"],
            "working": "Early",
            "events": [row(i, v) for i, v in enumerate("DDLL", 1)],
        }
        start = change("init", data=root)
        old = full()
        change("snapshot", "early")
        self.call("record", data={}, reject="--revision")
        self.call("record", "--revision", start["revision"], data={}, reject="revision")
        a = change("record", data=update("D"))
        original = full()
        change("rollback", "early")
        self.assertEqual(old, full())
        self.call("record", "--revision", revision, data={}, reject="branch")
        change("branch", "other")
        b = change("record", data=update("L"))
        other = full()
        self.assertEqual(
            json.loads(self.call("diff", "main", "other"))["events"],
            [{"row": 5, "left": row(5, "D"), "right": row(5, "L")}],
        )
        packets = []
        conclusions = []
        for branch, same, wrong, target in [
            ("main", a, b, original),
            ("other", b, a, other),
            ("main", a, b, original),
        ]:
            change("switch", branch)
            self.assertEqual(target, full())
            self.call(
                "restore", "--expected", wrong["id"], reject="expected checkpoint"
            )
            self.call(
                "handoff",
                "fault",
                "--expected",
                wrong["id"],
                reject="expected checkpoint",
            )
            packets.append(
                self.call(
                    "handoff", "fault", "--expected", same["id"], "--with-context"
                )
            )
            seq = "".join(e["value"] for e in json.loads(full())["events"])
            conclusions.append(seq.split("LL", 1)[1][0])
        self.assertEqual(len(set(packets)), 1)
        self.assertEqual(conclusions, ["D", "L", "D"])
        slot = self.root / "one.asav"
        self.call("export", slot)
        change("record", data={"events": [row(7, "D")]})
        self.assertEqual(other, full("other"))
        self.assertEqual(
            original, run("restore", slot, "--full", "--expected", a["id"])
        )
        again = self.root / "again.atime"
        run("timeline", "import", again, slot, "--expected", a["id"])
        self.assertEqual(original, run("timeline", "restore", again, "--full"))
        args = ["blend", "other", "5", "--at", row(8, "L")["at"]]
        draft = self.call("preview", *args)
        self.call(
            "merge",
            *args,
            "--revision",
            revision,
            "--approved",
            "0" * 64,
            reject="approval",
        )
        change("merge", *args, "--approved", hashlib.sha256(draft).hexdigest())
        self.assertEqual(
            json.loads(full())["events"][-1]["source"], f"inherited:{b['id']}:5"
        )
        saved = self.root / "saved"
        recovered = self.root / "recovered"
        self.call("backup", saved, "--revision", revision)
        run("timeline", "recover", recovered, saved, "--revision", revision)
        self.assertEqual(self.path.read_bytes(), recovered.read_bytes())

    def test_explorer_escapes_content_and_is_read_only(self):
        bad = '</summary><script>go()</script>&"'
        t = (
            Timeline.create(
                self.path,
                {"identity": bad, "working": bad, "tasks": [bad], "events": []},
            )
            .branch("second")
            .record({"working": "later"})
        )
        out = self.root / "view.atime.html"
        before = self.path.read_bytes()
        self.call("explore", out)
        html = out.read_text()
        self.assertNotIn("<script", html.lower())
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn(t.revision, html)
        self.assertIn("second", html)
        self.assertIn("main", html)
        self.assertEqual(html.count("<details"), 2)
        self.call("explore", out, reject="already exists")
        self.assertEqual(self.path.read_bytes(), before)
