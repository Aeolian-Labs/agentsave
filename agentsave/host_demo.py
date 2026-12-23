"""Observe the exact bytes received in disposable offline processes."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import schema, store
from .demo import _event
from .host import handoff


def observe(packet) -> dict:
    """Only the synthetic demo echoes data. Never log a real prompt this way."""
    reader = Path(__file__).resolve().with_name("_receiver.py")
    observed = {}

    def receive(raw):
        with TemporaryDirectory(prefix="agentsave-receiver-") as empty:
            try:
                result = subprocess.run(
                    [sys.executable, "-IBS", str(reader)],
                    cwd=empty,
                    env={},
                    input=raw,
                    capture_output=True,
                    timeout=10,
                    check=True,
                )
            except subprocess.SubprocessError:
                raise ValueError("demo receiver failed") from None
        reply = schema.decode(result.stdout)
        schema.fields(reply, {"answer", "received", "sha256"})
        if result.stderr or reply["received"] != raw.decode("utf-8"):
            raise ValueError("demo receiver did not echo the packet")
        observed.update(answer=reply["answer"], received=reply["received"])
        return reply["sha256"]

    receipt = packet.deliver(receive)
    return dict(observed, receipt=receipt)


def demonstrate_host(*, trace=False):
    """The last case changes only an unrelated observation from the first case."""
    cases = []
    with TemporaryDirectory(prefix="agentsave-host-") as folder:
        for index, (route, tide) in enumerate(
            [
                ("ferry", "high"),
                ("rail", "high"),
                ("bridge", "high"),
                ("ferry", "low"),
            ]
        ):
            path = Path(folder) / f"case-{index}.asav"
            events = [
                _event(8, "route", "road", "field", "Earlier survey."),
                _event(
                    9, "route", route, "field", f"Inspector confirmed {route} access."
                ),
                _event(10, "route", "bridge", "forecast", "Reopening predicted."),
                _event(11, "tide", tide, "buoy", "Gauge reading."),
            ]
            pin = store.save(
                path,
                {
                    "identity": "Harbor guide",
                    "working": "Plan a crossing",
                    "tasks": ["Confirm departure"],
                    "events": events,
                },
            )
            current = observe(handoff(path, "route", expected=pin, with_context=True))
            revised = observe(handoff(path, "route", expected=pin, source="field"))
            replay = [
                e for e in events if e["topic"] == "route" and e["source"] == "field"
            ][-1]
            if (
                schema.decode(revised["received"].encode())["evidence"] != replay
                or revised["answer"] != replay["value"]
            ):
                raise ValueError("receiver disagrees with replay")
            cases.append(
                {
                    "current": current,
                    "revised": revised,
                    "replay": replay,
                    "reuse_matches": current["answer"] == replay["value"],
                }
            )
    if trace:
        return {"cases": cases}
    starts = [c["current"] for c in cases]
    revisions = [c["revised"] for c in cases]
    return {
        "cases": len(cases),
        "identical_start_packets": len({s["received"] for s in starts}) == 1,
        "current": starts[0]["answer"],
        "field_reports": [r["answer"] for r in revisions],
        "matched_replay": sum(
            c["revised"]["answer"] == c["replay"]["value"] for c in cases
        ),
        "reused_answer_matches": sum(c["reuse_matches"] for c in cases),
        "irrelevant_edit_preserved_packet": revisions[0]["received"]
        == revisions[-1]["received"],
        "history_rows_read": [r["receipt"]["rows_read"] for r in revisions],
        "verified_at_restart": [s["receipt"]["verified_rows"] for s in starts],
    }
