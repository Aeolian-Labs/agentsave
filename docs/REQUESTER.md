# If a withdrawal loses its reply

A host withdrew permission to restore an observation. The service recorded it, but
its caller crashed before saving the new permission reference. With the current
witness, [guarded recovery](GUARDED.md) still refuses the old permission. If the
service restores yesterday’s witness, however, the caller’s old reference matches
again. A receipt saved **after** the call cannot protect this interval.

`agentsave.requester` is an optional host-side safeguard for a sequence of
withdrawals from one issued permit. It saves the intended change **before**
calling the service. If confirmation is lost, it holds both new repairs and
reopening of existing copies. This does not delete observations or undo past use.

## Try it

Run `/usr/bin/python3 -BS` in the project root. This disposable example simulates
a failure after the service recorded a withdrawal but before it published the
successor permit. Row 2 is withdrawn; the older D in row 1 is still needed.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from agentsave import Segments, guarded, requester, store


def event(day, value, source="inspection"):
    return {"at": f"2040-01-{day:02d}T00:00:00Z", "topic": "route",
            "source": source, "reason": "survey", "value": value}


with TemporaryDirectory() as tmp:
    d = Path(tmp)
    root, donor = d / "base.aseg", d / "day2.asav"
    policy, new = d / "old.authority", d / "next.authority"
    witness, book = d / "service.awit", d / "host.areq"
    first = Segments.create(root, {"identity": "guide", "working": "", "tasks": [],
                                   "events": [event(1, "D"), event(2, "F")]})
    first.export(donor)
    tip = first.record({"events": [event(3, "L", "correction:1"),
                                   event(4, "D", "correction:3")]})
    pin = guarded.issue(root, "main", policy, witness, expected=tip.revision,
        source=donor, ancestor=first.revision, grants={1: 4, 2: 2}, previous=None)
    requester.enroll(book, policy, witness, expected=pin)
    # Only in this temporary fixture: remove the original D and repair a copy.
    import json
    node = json.loads((root / (first.revision + ".node")).read_bytes())
    (root / (node["rows"][0] + ".row")).unlink()
    copy = d / "copy.asav"
    requester.repair(book, policy, witness, copy, expected=pin, row=1)
    publish = store._publish
    def interrupt(path, chunks):
        if path == new:
            raise OSError("synthetic interruption")
        publish(path, chunks)
    try:
        with patch.object(store, "_publish", interrupt):
            requester.withdraw(book, policy, witness, new, expected=pin, row=2)
    except OSError as error:
        assert str(error) == "synthetic interruption"
    else:
        raise AssertionError("missed interruption")
    try:
        requester.reopen(book, policy, witness, copy, expected=pin, row=1)
    except ValueError as error:
        assert str(error) == "requester pending or stale"
        print("held")
    else:
        raise AssertionError("unconfirmed use")
    current = requester.reconcile(book, policy, witness, new, expected=pin, row=2)
    saved = requester.reopen(book, new, witness, copy, expected=current, row=1)
    assert saved == tip.restore()
    print([item["value"] for item in saved["events"]])
```

Expected: `held`, then `['D', 'F', 'L', 'D']`. The correction and subsequent return
to D remain two distinct events. Withdrawal of row 2 prevents using the donor to
fill **that hole**. It does not redact row 2 from a complete checkpoint.

## Host contract

* Enroll once at a verified current permit, before damage. Protect the original
  requester path, its latest head and records separately from the witness, store,
  permits and pins. The example shows roles only. Never enroll a substitute to
  clear a hold. No cancellation, regrant or policy replacement through this API.
* All cooperating callers must use the same book and `requester` functions. They
  lock the book first, then use the witness and store locks. Direct `guarded`
  calls do not consult this book. This is a local recovery policy, not an access
  control system. No untrusted directories, concurrent outside mutation or aliases.
* Keep accepted permits, returned pins and requested rows independently. A pending
  record binds old pin, exact row and deterministic successor, not its filename.
  Confirmation checks the actual successor bytes and witness. Keep the returned
  new pin even when the last grant is gone. Ready and pending records are immutable
  files; only `latest.head` selects the current one. An orphan file is not a request.
* After interruption, inspect the fault before proceeding. `reconcile` requires
  the old policy, **independently retained old pin** and row. It can republish a
  missing successor only if the matching withdrawal is already witnessed. It can
  recover the reply again after confirmation. It never moves the service head or
  resends the request. On a competing destination leave it intact; use a fresh path
  for the same permit. On conflicting or lost evidence, stop.
* Before pending-head replacement no request has been dispatched. After that
  replacement even unrelated repairs wait for confirmation. An old witness cannot
  distinguish a request never sent from one applied and rolled back. There is no
  automated escape from this hold. Restoring both heads and the old pin together
  still admits the old grant. Individual file syncs cannot guarantee survival of
  a disk failure. This has not been tested across physical failure domains.
* The optional route adds a permit precheck, a requester head and record read
  to ordinary admission. Each completed withdrawal normally adds two records,
  two requester head replacements and their syncs. No automatic pruning or
  background processing. The separate packed-page measurements do not include this.

## Restart experiment

Run `/usr/bin/python3 -BS -m experiments.requester_cuts` on Linux. One synthetic
history, two requested rows, six process stops, each with the witness retained or
reset to its initial head. These are 24 paired checks, not independent histories.
Each checks both reopening and new publication, then tries reconciliation. The two
admission decisions must agree. Every newly published copy must match the intact
export byte for byte. Exit codes: 71 before intent replacement, 72 after intent
sync, 73 after witness sync, 74 after permit publication, 75 immediately before
confirmation replacement and 76 after confirmation sync. Stops 71 and 72 have no
witness change, so writing the initial head back there is a no-change control.

| After the service advanced | Guarded alone | Through requester |
|---|---|---|
| Old pin, current witness | 0/8 admitted | 0/8 admitted |
| Old pin, restored witness, used row withdrawn | 4/4 admitted | 0/4 admitted |
| Old pin, restored witness, unrelated row withdrawn | 4/4 admitted | 0/4 admitted |

Three of the four used-row replays occurred before local confirmation. The fourth
lost the return to the caller after confirmation. With an intact advanced witness,
all eight reconciled twice without applying another withdrawal. Using the new pin,
all four used-row cases stayed blocked; all four unrelated ones recovered exactly.
The earlier hold also delayed all four pre-dispatch checks at exit 72. The output
SHA-256 including LF was `ac516cf5f0d7efce7e853e19b07b2c8f9bad7867e7f7c5166ad1f7d0590d75ee`.
These are process exits on synthetic files, not a model study or power-loss test.
