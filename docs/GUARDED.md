# Guard a recovery and pack a checkpoint

These are two optional Python interfaces for the local Linux prototype. Work in a
private directory with synthetic inputs. The example uses sibling directories only
to demonstrate the roles. In real custody the witness must be outside the failure
domain of the permit and its pin. Nothing here configures that storage for you.

## Try both paths

From the repository root use `/usr/bin/python3 -BS` with the following code.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from agentsave import Segments, guarded, pages

def report(day, value, source):
    return {"at": f"2042-03-{day:02}T09:00:00Z", "topic": "route",
            "value": value, "source": source, "reason": "survey"}

with TemporaryDirectory() as tmp:
    d = Path(tmp)
    root, old = d / "lab.aseg", d / "day1.asav"
    witness, policy = d / "separate.awit", d / "grant.authority"
    first = Segments.create(root, {"identity": "guide", "working": "",
        "tasks": [], "events": [report(1, "bridge", "scout")]})
    first.export(old)
    tip = first.record({"events": [report(2, "ferry", "correction:1"),
                                   report(3, "bridge", "correction:2")]})
    pin = guarded.issue(root, "main", policy, witness, source=old,
        ancestor=first.revision, expected=tip.revision, grants={1: 3}, previous=None)
    pages.pack(root, "main", expected=tip.revision)
    # Remove only the first observation in this disposable store.
    import json
    node = json.loads((root / (first.revision + ".node")).read_bytes())
    (root / (node["rows"][0] + ".row")).unlink()
    view = pages.open_packed(root, "main", expected=tip.revision)
    copy = d / "restored.asav"
    receipt = guarded.repair(policy, witness, copy, expected=pin, row=1)
    state = guarded.reopen(policy, witness, copy, expected=pin, row=1)
    assert state == tip.restore() == view.restore()
    print(receipt["version"], [e["value"] for e in state["events"]])
    revoked = d / "revoked.authority"
    current = guarded.withdraw(policy, witness, revoked, expected=pin, row=1)
    for offered, reference in [(policy, pin), (revoked, current)]:
        try:
            guarded.reopen(offered, witness, copy, expected=reference, row=1)
        except ValueError:
            print("held")
        else:
            raise AssertionError("revoked recovery accepted")
```

The version is 3; all three dated observations survive. Both attempts after
withdrawal are held. The damaged store and the standalone copy remain as they were.

For a host that must also detect a witness restored after a lost reply, see
[requester recovery](REQUESTER.md). Enroll before use and route all admissions
through that API. The direct calls above do not check a requester record.

## What is authorized

- A host reviews an **intact** head and one export of that head or a known ancestor.
  `grants={1: 3}` means the exact historical bytes of row 1 may fill **row 1 only**
  in the accepted history, with explicit acknowledgment of revision row 3. Row
  numbers are one-based. Follow `correction:N` links to the original row; the last
  correction in that family is the current version. A new reading on the same topic
  without an explicit link is a different observation. `1: 1` would be rejected in
  the example even though the first and last values match. The early export is
  never allowed to supply the missing correction. Updates elsewhere still require
  review of the new branch head; unchanged version numbers remain eligible.
- One witness directory per branch. Use a new path only for initial enrollment.
  `issue(..., previous=last_pin)` replaces the whole grant set under the existing
  witness, invalidating prior publication receipts. `withdraw` needs just the current
  pin, policy and witness. It removes one grant, leaving unrelated receipts usable.
  Use fresh permit and output names. Keep **each new returned pin** separately, with
  the previous record for reconciliation. Do not derive the expected pin from media
  being recovered. Permission records are not encrypted and are not user authentication.
- `guarded.repair` validates the full enrolled backup object. It uses one granted
  row to fill one hole, checks the entire accepted checkpoint and publishes a new
  standalone copy. It stores a use record tied to the output file identity in the
  witness directory. `guarded.reopen` checks the current grant, head, use record and
  exact output again. Copying, editing or moving the file can invalidate its receipt.
  Use this call at admission time. No automatic promotion or continuing lease.
- The witness directory is a **host-supplied trust root**. The latest head there
  must agree with the other pin. A missing, unreadable or inconsistent latest record
  blocks use. Never reinitialize a missing witness as a workaround. Rolling back all
  trusted copies together can still succeed. A second filename on one disk cannot
  establish independent retention. The caller controls the paths and must protect them.
- Cooperative writers lock the witness directory, then the store when needed.
  `issue` publishes a fresh permit before replacing the witness. Use `withdraw`
  for a revocation: it replaces and syncs the witness **first**. Before replacement
  the withdrawal has not committed. After replacement the old pin fails, even if
  the process exited before publishing the new permit or returning its pin.
- After an interrupted withdrawal, stop admissions and reconcile. With the original
  permit, its independently retained **old** pin and the exact row requested, call
  `guarded.finish_withdrawal(policy, witness, revoked, expected=pin, row=1)`
  for the example above. This verifies that the witness already names exactly that
  removal. It cannot start a withdrawal or move the witness. It verifies an existing
  identical permit or writes a missing one without replacing a competing file.
  Save the returned pin separately. On conflict, use a fresh private permit path;
  on missing or inconsistent evidence, keep admissions stopped. Until reconciliation
  even unrelated grants may be unavailable. Do not infer a pin from recovered media.
- Host pin storage, publication and receipt are not one transaction. Issuance can
  leave an orphan permit, and a repair without its use record cannot be admitted.
  No intent is recorded before witness replacement. Tests interrupt processes,
  not disks or power; use separate backups and investigate I/O errors before retrying.
- Scope is recovery permission, not access control. Copies, backups, pages and memory
  already read remain plaintext. Ordinary `restore`, [legacy recovery](RECOVERY.md)
  and reading a packed snapshot do **not** enforce this policy. Never treat those
  paths as guarded admission. Keep them out of an untrusted consumer's reach. No
  guarantees for hostile directories, concurrent uncooperative mutation or power loss.

## What a page changes

`pages.pack(root, branch, expected=revision)` explicitly revalidates the loose
chain and saves compressed groups of up to 16 consecutive nodes plus their rows.
Each immutable `.apage` is named for its last revision. Full groups can be shared;
a partial group gets a different name on the next seal. Repeat sealing verifies
existing groups instead of overwriting them. Publication can leave a partial set.
No automatic packing, pruning or changes to the record path.

`pages.open_packed` checks the mutable head against the required revision, reads
only the selected pages, limits decompression and checks every node and row against
the original chain before materializing the selected checkpoint. It returns a
`Segments` handle. Restore and export work with just the head, pages and pin;
recording and branching still require the original loose store. Each path fails
on damage to its own dependencies; neither silently switches to the other.
Damage to a shared page affects any **packed** view using that page. Keep loose
files and independent backups. Only seal at selected boundaries: saving every
partial tail consumes extra space and still requires a full read on every pack.
