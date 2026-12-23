import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "server"))
import server as ws


class WorldServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.demo = ws.WorldDemo(Path(cls.tmp.name), chunks=120)
        cls.srv = ws.make_server(cls.demo, port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def get(self, path):
        with urlopen(self.base + path) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def post(self, path, body):
        req = Request(self.base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urlopen(req) as r:
            return json.loads(r.read())

    def test_01_built_demo_shape(self):
        st = self.demo.state()
        self.assertEqual(st["events"], 120 * 2 + 30 + 1)  # 120 inputs+pos, anchor per 4 chunks, model pin
        self.assertEqual(len(st["anchors"]), 30)
        self.assertEqual(st["snapshots"], ["m20", "m40", "m60", "m80", "m100", "m120"])
        self.assertEqual(st["branches"], ["main"])
        self.assertEqual(len(st["pin"]), 64)

    def test_02_page_and_state(self):
        code, ctype, raw = self.get("/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"AgentSave", raw)
        st = json.loads(self.get("/api/state")[2])
        self.assertEqual(st["anchors"][0][1][:3], "fr:")
        self.assertEqual(st["branch"], "main")
        self.assertEqual(st["model"]["name"], "oasis-dit-1.3")
        self.assertEqual(st["model"]["sampler"]["fps"], 2)
        self.assertEqual(st["t0"], "2040-06-01T00:00:00Z")
        self.assertEqual(st["t1"], "2040-06-01T00:00:59Z")
        self.assertEqual(st["snap_at"]["m20"], "2040-06-01T00:00:09Z")
        self.assertEqual(st["snap_at"]["m120"], "2040-06-01T00:00:59Z")

    def test_03_blob_is_svg_matching_ref(self):
        ref = self.demo.state()["anchors"][3][1]
        code, ctype, raw = self.get("/api/slots/demo/blob/" + ref[3:])
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "image/svg+xml")
        self.assertTrue(raw.startswith(b"<svg "))
        self.assertEqual(ref, "fr:" + __import__("hashlib").sha256(raw).hexdigest()[:16])
        with self.assertRaises(HTTPError) as e:
            self.get("/api/slots/demo/blob/" + "0" * 16)
        self.assertEqual(e.exception.code, 404)

    def test_04_warm_packet_is_bounded_json(self):
        code, ctype, raw = self.get("/api/slots/demo/warm?k=8&budget=4096")
        self.assertEqual((code, ctype), (200, "application/json"))
        self.assertLessEqual(len(raw), 4096)
        doc = json.loads(raw)
        self.assertEqual(doc["v"], "worldmodel/warm-1")
        self.assertEqual(len(doc["anchors"]), 8)
        self.assertEqual(doc["anchors"][-1][1], self.demo.state()["anchors"][-1][1])

    def test_05_walk_chunk_appends_anchor_and_event(self):
        before = self.demo.state()
        j = self.post("/api/slots/demo/chunk", {"actions": "f", "frame": True, "pos": "1,1"})
        self.assertTrue(j["anchor"].startswith("fr:"))
        self.assertEqual(j["state"]["events"], before["events"] + 3)
        self.assertEqual(len(j["state"]["anchors"]), len(before["anchors"]) + 1)
        self.assertEqual(j["state"]["pos"], "1,1")

    def test_06_whatif_rewinds_branches_and_switch_back(self):
        main_events = self.demo.state()["events"]
        st = self.post("/api/slots/demo/whatif", {"ref": "m20", "chunks": 12})
        self.assertEqual(st["branch"], "whatif-m20")
        self.assertIn("whatif-m20", st["branches"])
        self.assertEqual(st["events"], 45 + 1 + 12 * 2 + 3)  # m20 (20 chunks, 5 anchors, model) + 12 beats + 3 anchors
        w = self.post("/api/slots/demo/whatif", {"ref": "m20", "chunks": 4})
        self.assertEqual(w["branch"], "whatif-m20-2")  # stays on main untouched, new name for repeat
        back = self.post("/api/slots/demo/switch", {"name": "main"})
        self.assertEqual(back["branch"], "main")
        self.assertEqual(back["events"], main_events)
        self.assertEqual(back["pos"], self.demo.state()["pos"])
        with self.assertRaises(HTTPError):
            self.post("/api/slots/demo/whatif", {"ref": "m999"})

    def test_07_map_html_and_bad_input(self):
        code, _ctype, raw = self.get("/api/slots/demo/map")
        self.assertEqual(code, 200)
        self.assertIn(b"<", raw)
        with self.assertRaises(HTTPError) as e:
            self.get("/nope")
        self.assertEqual(e.exception.code, 404)
        with self.assertRaises(HTTPError) as e:
            self.post("/api/slots/demo/switch", {"name": "bad name!"})
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(ws.make_frame(5, "1,1"), ws.make_frame(5, "1,1"))  # deterministic svg
        self.assertNotEqual(ws.make_frame(5, "1,1"), ws.make_frame(5, "1,1", "WHATIF"))


if __name__ == "__main__":
    unittest.main()
