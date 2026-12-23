"""Enumerate a small decision panel against a forward scan of the original input."""

import itertools
import json
import tempfile
import unittest
from pathlib import Path

from agentsave import handoff, recall, restore, save


class ReplayTests(unittest.TestCase):
    def test_filter_matrix(self):
        topics = ("route", "weather")
        sources = ("field", "forecast")
        times = ("2040-01-01T10:00:00Z", "2040-01-01T10:00:00Z", "2040-01-01T12:00:00Z")
        cutoffs = (None, "2040-01-01T09:00:00Z", times[0], times[-1])
        total = 0
        with tempfile.TemporaryDirectory() as directory:
            choices = itertools.product(topics, sources)
            for slot, sequence in enumerate(itertools.product(choices, repeat=3)):
                events = [
                    {
                        "at": times[i],
                        "topic": t,
                        "source": s,
                        "value": str(i),
                        "reason": f"Log {i} ⚓",
                    }
                    for i, (t, s) in enumerate(sequence)
                ]
                path = Path(directory) / f"{slot}.asav"
                pin = save(
                    path,
                    {"identity": "Pilot", "tasks": [], "working": "", "events": events},
                )
                self.assertEqual(
                    restore(path, expected=pin, full=True)["events"], events
                )
                for topic, source, at in itertools.product(
                    (*topics, "missing"), (None, *sources, "missing"), cutoffs
                ):
                    matches = [
                        e
                        for e in events
                        if e["topic"] == topic
                        and (source is None or e["source"] == source)
                        and (at is None or e["at"] <= at)
                    ]
                    answer = recall(path, topic, source=source, as_of=at, expected=pin)
                    self.assertEqual(
                        answer["value"], matches[-1]["value"] if matches else None
                    )
                    self.assertEqual(answer["status"], "found" if matches else "absent")
                    if source is None and at is None:
                        self.assertEqual(answer["rows_read"], 0)
                    else:
                        self.assertEqual(
                            answer["evidence"], matches[-1] if matches else None
                        )
                    # Independently derive the complete visible packet from the inputs.
                    query = {"topic": topic}
                    if source is not None:
                        query["source"] = source
                    if at is not None:
                        query["as_of"] = at
                    expected = {
                        "format": "AgentContext/1",
                        "request": query,
                        "status": "found" if matches else "absent",
                    }
                    if len(query) == 1:
                        expected.update(
                            via="summary",
                            value=matches[-1]["value"] if matches else None,
                        )
                    else:
                        expected.update(
                            via="history", evidence=matches[-1] if matches else None
                        )
                    packet = handoff(path, topic, source=source, as_of=at, expected=pin)
                    self.assertEqual(json.loads(packet.payload), expected)
                    total += 1
        self.assertEqual(total, 3072)
