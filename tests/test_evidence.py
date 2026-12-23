import copy
import json
import unittest

from agentsave import evidence


def row(at, topic, value, source, reason="r", **extra):
    d = {"at": at, "topic": topic, "value": value, "source": source, "reason": reason}
    d.update(extra)
    return d


# Unrelated dated rows so token IDF is not zero for a small synthetic world.
NOISE = [
    row(
        "2025-12-01T10:00:00Z",
        "session",
        "unrelated morning chat",
        "session:n1",
        "chat",
    ),
    row(
        "2025-12-02T10:00:00Z",
        "session",
        "unrelated evening chat",
        "session:n2",
        "chat",
    ),
    row(
        "2025-12-03T10:00:00Z", "session", "unrelated lunch chat", "session:n3", "chat"
    ),
]


def world(rows):
    return NOISE + rows


def role(pkt, value):
    return next(r["role"] for r in pkt["rows"] if r["value"] == value)


class ClaimRolesTest(unittest.TestCase):
    def test_basis_and_superseded(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:P"),
                row("2026-01-02T10:00:00Z", "gate", "L", "report:B"),
            ]
        )
        pkt = evidence.packet(evs, "gate decision", limit=10)
        self.assertEqual(role(pkt, "D"), "superseded")
        self.assertEqual(role(pkt, "L"), "basis")
        base = next(r for r in pkt["rows"] if r["role"] == "basis")
        self.assertEqual(base["independence"], 2)
        self.assertEqual(base["support_rows"], 2)
        sup = next(r for r in pkt["rows"] if r["role"] == "superseded")
        self.assertEqual(sup["basis_at"], "2026-01-02T10:00:00Z")

    def test_single_row_stays_observation(self):
        evs = world([row("2026-01-01T10:00:00Z", "owner", "Example Owner", "bootstrap")])
        pkt = evidence.packet(evs, "who is the owner", limit=10)
        self.assertEqual(role(pkt, "Example Owner"), "observation")

    def test_streams_are_not_claims(self):
        evs = [
            row(
                "2026-01-01T10:00:00Z",
                "session",
                "first chat title",
                "session:aaa111",
                "chat",
            ),
            row(
                "2026-01-02T10:00:00Z",
                "session",
                "second chat title",
                "session:bbb222",
                "chat",
            ),
            row(
                "2026-01-01T12:00:00Z",
                "memory-snapshot",
                "19 notes",
                "backup:a",
                "snapshot",
            ),
            row(
                "2026-01-02T12:00:00Z",
                "memory-snapshot",
                "20 notes",
                "current",
                "snapshot",
            ),
        ]
        pkt = evidence.packet(evs, "memory session snapshot chat", limit=10)
        self.assertEqual(len(pkt["rows"]), 4)
        self.assertTrue(all(r["role"] == "observation" for r in pkt["rows"]))
        self.assertIsNone(evidence.claim_key(evs[0]))
        self.assertIsNone(evidence.claim_key(evs[2]))

    def test_custom_stream_topics(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "chat", "hello", "s:1"),
                row("2026-01-02T10:00:00Z", "chat", "bye", "s:2"),
            ]
        )
        default = evidence.packet(evs, "chat")
        self.assertEqual(role(default, "bye"), "basis")
        custom = evidence.packet(evs, "chat", stream_topics=frozenset({"chat", "session"}))
        self.assertTrue(all(r["role"] == "observation" for r in custom["rows"]))
        self.assertIsNone(
            evidence.claim(evs, "chat", stream_topics=frozenset({"chat", "session"}))["basis"]
        )
        self.assertIsNotNone(evidence.claim(evs, "chat")["basis"])

    def test_explicit_claim_key(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "mood", "calm", "chat:1", claim="mood"),
                row("2026-01-02T10:00:00Z", "feeling", "tired", "chat:2", claim="mood"),
            ]
        )
        pkt = evidence.packet(evs, "mood feeling calm tired", limit=10)
        self.assertEqual(role(pkt, "calm"), "superseded")
        self.assertEqual(role(pkt, "tired"), "basis")


class WithdrawalTest(unittest.TestCase):
    def rows(self):
        return [
            row("2026-01-17T10:00:00Z", "gate", "D", "report:P"),
            row("2026-01-18T10:00:00Z", "gate", "L", "report:B"),
            row("2026-01-19T10:00:00Z", "gate", "M", "report:Q"),
            row(
                "2026-01-20T10:00:00Z", "withdraw", "report:P", "audit", "audit notice"
            ),
            row(
                "2026-01-21T10:00:00Z", "withdraw", "report:Q", "audit", "audit notice"
            ),
        ]

    def test_withdrawn_origin_is_never_basis(self):
        pkt = evidence.packet(
            world(self.rows()), "gate decision withdraw report", limit=10
        )
        self.assertEqual(role(pkt, "D"), "withdrawn")
        self.assertEqual(role(pkt, "M"), "withdrawn")
        self.assertEqual(role(pkt, "L"), "basis")
        notice = next(r for r in pkt["rows"] if r["role"] == "withdrawal")
        self.assertEqual(notice["retracts"], "report:P")
        self.assertEqual(notice["role"], "withdrawal")

    def test_fallback_withdrawal_clears_basis(self):
        evs = world(
            self.rows()
            + [
                row(
                    "2026-01-22T10:00:00Z",
                    "withdraw",
                    "report:B",
                    "audit",
                    "audit notice",
                )
            ]
        )
        claim = evidence.claim(evs, "gate")
        self.assertIsNone(claim["basis"])
        self.assertTrue(claim["no_live_basis"])
        self.assertEqual({r["value"] for r in claim["withdrawn"]}, {"D", "L", "M"})
        pkt = evidence.packet(evs, "gate", limit=10)
        self.assertIn("gate", pkt["no_live_basis"])
        gate_rows = [r for r in pkt["rows"] if r["topic"] == "gate"]
        self.assertTrue(all(r["role"] == "withdrawn" for r in gate_rows))

    def test_first_withdrawal_trap(self):
        # D13: a reader that applies only the latest notice revives L on the withdrawn P.
        pkt = evidence.packet(world(self.rows()), "gate withdraw report", limit=10)
        basis = [r for r in pkt["rows"] if r["role"] == "basis"]
        self.assertEqual(
            [(r["value"], r["origin"]) for r in basis], [("L", "report:B")]
        )
        self.assertTrue(all(r["origin"] not in {"report:P", "report:Q"} for r in basis))

    def test_dated_cutoff(self):
        evs = world(self.rows())
        before = evidence.packet(
            evs, "gate withdraw report", as_of="2026-01-19T12:00:00Z"
        )
        self.assertEqual(role(before, "D"), "superseded")
        self.assertEqual(role(before, "M"), "basis")
        self.assertFalse(any(r["role"] == "withdrawal" for r in before["rows"]))
        after = evidence.packet(
            evs, "gate withdraw report", as_of="2026-01-21T12:00:00Z"
        )
        self.assertEqual(role(after, "D"), "withdrawn")
        self.assertEqual(role(after, "M"), "withdrawn")
        self.assertEqual(role(after, "L"), "basis")
        mid = evidence.claim(evs, "gate", as_of="2026-01-20T12:00:00Z")
        self.assertEqual(mid["basis"]["value"], "M")
        self.assertEqual([r["value"] for r in mid["withdrawn"]], ["D"])
        with self.assertRaises(ValueError):
            evidence.packet(evs, "gate", as_of="2026-01-20")

    def test_withdrawal_survives_a_later_row_from_same_origin(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:P"),
                row("2026-01-02T10:00:00Z", "withdraw", "report:P", "audit", "notice"),
                row(
                    "2026-01-03T10:00:00Z", "gate", "D", "report:P", "revived citation"
                ),
            ]
        )
        claim = evidence.claim(evs, "gate")
        self.assertIsNone(claim["basis"])
        self.assertEqual(len(claim["withdrawn"]), 2)

    def test_unknown_notice_origin_does_not_crash(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:P"),
                row(
                    "2026-01-02T10:00:00Z",
                    "withdraw",
                    "report:nobody",
                    "audit",
                    "notice",
                ),
            ]
        )
        pkt = evidence.packet(evs, "gate withdraw report", limit=10)
        self.assertEqual(role(pkt, "D"), "observation")
        self.assertTrue(any(r["role"] == "withdrawal" for r in pkt["rows"]))


class IndependenceTest(unittest.TestCase):
    def test_repeated_origin_counts_once(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:North"),
                row(
                    "2026-01-02T10:00:00Z",
                    "gate",
                    "D",
                    "report:North",
                    "South repeats North",
                ),
                row(
                    "2026-01-03T10:00:00Z",
                    "gate",
                    "D",
                    "report:North",
                    "East repeats South",
                ),
            ]
        )
        pkt = evidence.packet(evs, "gate report repeat", limit=10)
        base = next(r for r in pkt["rows"] if r["role"] == "basis")
        self.assertEqual(base["independence"], 1)
        self.assertEqual(base["support_rows"], 3)

    def test_withdrawing_origin_removes_all_copies(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:North"),
                row("2026-01-02T10:00:00Z", "gate", "D", "report:North", "copy"),
                row("2026-01-03T10:00:00Z", "gate", "D", "report:South"),
                row(
                    "2026-01-04T10:00:00Z",
                    "withdraw",
                    "report:North",
                    "audit",
                    "notice",
                ),
            ]
        )
        claim = evidence.claim(evs, "gate")
        self.assertEqual(claim["basis"]["value"], "D")
        self.assertEqual(claim["basis"]["origin"], "report:South")
        self.assertEqual(len(claim["withdrawn"]), 2)
        self.assertEqual(claim["basis"]["independence"], 1)

    def test_unknown_provenance_is_not_one(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "unknown"),
                row("2026-01-02T10:00:00Z", "gate", "L", "report:B"),
            ]
        )
        pkt = evidence.packet(evs, "gate decision", limit=10)
        base = next(r for r in pkt["rows"] if r["role"] == "basis")
        self.assertEqual(base["independence"], "unknown")
        self.assertEqual(evidence.origin(evs[-2]), "unknown")
        self.assertEqual(
            evidence.origin(row("2026-01-01T10:00:00Z", "t", "v", " ")), "unknown"
        )


class SelectionAndRenderTest(unittest.TestCase):
    def test_dated_selection_keeps_old_format_contract(self):
        evs = [
            row(
                "2026-11-01T12:00:00Z",
                "memory-snapshot",
                "19 notes; contains 'ferry log': yes",
                "backup:a",
                "backup",
            ),
            row(
                "2026-11-02T12:00:00Z",
                "memory-snapshot",
                "19 notes; contains 'ferry log': no",
                "backup:b",
                "backup",
            ),
            row(
                "2026-11-03T12:00:00Z",
                "memory-snapshot",
                "20 notes; contains 'ferry log': yes",
                "current",
                "current",
            ),
        ]
        pkt = evidence.packet(
            evs,
            "Did your memory notes on 2026-11-02 mention the ferry log disk?",
            limit=10,
        )
        text = evidence.render(pkt)
        line = next(x for x in text.splitlines() if x.startswith("[2026-11-02"))
        self.assertIn("ferry log': no", line)
        self.assertIn("[observation]", line)

    def test_date_digits_do_not_boost_message_counts(self):
        evs = world(
            [
                row(
                    "2026-12-01T10:00:00Z",
                    "session",
                    "noise",
                    "session:n1",
                    "chat session, model m, 12 messages",
                ),
                row(
                    "2026-12-01T11:00:00Z",
                    "session",
                    "other noise",
                    "session:n2",
                    "chat session, model m, 22 messages",
                ),
                row(
                    "2026-12-22T20:43:00Z",
                    "session",
                    "the target session",
                    "session:t1",
                    "chat session, model m, 7 messages",
                ),
            ]
        )
        pkt = evidence.packet(evs, "What happened on 2026-12-22 at 20:43?", limit=1)
        self.assertEqual(pkt["rows"][0]["value"], "the target session")

    def test_packet_is_json_and_inputs_untouched(self):
        evs = world(
            [
                row("2026-01-01T10:00:00Z", "gate", "D", "report:P"),
                row("2026-01-02T10:00:00Z", "gate", "L", "report:B"),
                row("2026-01-03T10:00:00Z", "withdraw", "report:P", "audit", "notice"),
            ]
        )
        before = copy.deepcopy(evs)
        pkt = evidence.packet(evs, "gate", limit=10)
        self.assertEqual(evs, before)
        json.dumps(pkt)
        self.assertEqual(pkt["format"], "AgentEvidence/1")
        self.assertEqual(pkt["as_of"], "latest")
        self.assertIn("withdrawn", evidence.LEGEND)
        self.assertIn("independence", evidence.LEGEND)

    def test_empty_events(self):
        pkt = evidence.packet([], "anything")
        self.assertEqual(pkt["rows"], [])
        self.assertEqual(evidence.render(pkt), "")
        self.assertIsNone(evidence.claim([], "gate")["basis"])


if __name__ == "__main__":
    unittest.main()
