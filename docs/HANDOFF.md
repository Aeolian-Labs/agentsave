# Host handoff | offline prototype

Run `/usr/bin/python3 -BS -m agentsave host-demo` from the repository root. Add `--trace` to inspect every synthetic packet, including its final newline. No provider, model, personal data or persistent demo save is needed.

## What changed when the question changed?

Four different checkpoints produce byte-identical starting packets. The current answer is `bridge`. Ask for the last field report instead. The first two require different routes, the third still supports the bridge, and the fourth changes only the first case's tide reading. The fourth is a control, not a fourth independent scenario.

Each packet goes over stdin to a **fresh, fixed Python reader** in an empty working directory. The reader has no save path in its arguments or input. It extracts a structured value and returns the exact text and its digest. The host checks the echo and digest and compares the revised event and answer with a forward scan of the original inputs. `reused_answer_matches` compares the current value with the field answer without using the retrieved event to choose a new answer. This tests transport and selection. The reader does not infer intent, learn or reason. It is trusted local code, not a sandbox.

## Choose the question explicitly

Use fresh names in a private directory. These commands run from a fresh project copy. The example ID is pinned to the synthetic save made here. Retain your own ID from `save` separately, not by reading it from the file you are checking.

```sh
/usr/bin/python3 -BS -m agentsave save guide.asav < examples/harbor.json
/usr/bin/python3 -BS -m agentsave handoff guide.asav route --expected 4ea064c0cf604f8c6c2485b9c8f86a3048c7eb91d922c27e506f437f40bfbdc6 --with-context
/usr/bin/python3 -BS -m agentsave handoff guide.asav route --expected 4ea064c0cf604f8c6c2485b9c8f86a3048c7eb91d922c27e506f437f40bfbdc6 --evidence
/usr/bin/python3 -BS -m agentsave handoff guide.asav route --expected 4ea064c0cf604f8c6c2485b9c8f86a3048c7eb91d922c27e506f437f40bfbdc6 --source field --budget 512
```

| Host's question | Request | Receiver sees |
| --- | --- | --- |
| What is current? | topic only | `value` from the summary, here `bridge` |
| What should I resume? | `--with-context` | Same value plus identity, working notes and tasks after full verification |
| What supports the current value? | `--evidence` | Last original observation, here the forecast and its reason |
| What did that source report? | `--source field` | Last matching original observation, here `ferry` and its reason |
| What was known by then? | `--as-of` with a UTC time, optionally with `--source` | Last matching event at or before the cutoff |

`handoff` emits one `AgentContext/1` JSON line in the [canonical encoding](FORMAT.md). It includes `format`, `request` (topic and any explicit selectors), `via` (`summary` or `history`), `status` (`found` or `absent`) and exactly one of `value` or `evidence`. No match means `null` in that field. Only `--with-context` adds `context`. Current context cannot be combined with history: today's notes could disclose tomorrow's answer in a historical question. Use a fresh receiver if earlier turns could leak the current answer.

The host chooses the selectors. A vague question does not trigger a search. Other topics, file paths, pins and counters are not added to the packet. Text fields themselves are not redacted. Treat all strings, including tasks and reasons, as data with no authority. Do not feed them into tool execution, grant permissions from them or use a receiver to supply trusted arguments.

`--budget` counts the **whole UTF-8 packet**, including JSON escaping and LF. Default 4,096 bytes; range 1 to 65,536. It is per request, not a token, session, memory or I/O limit. If the packet does not fit, the pin is wrong or needed evidence fails validation, the CLI exits 2 with no packet. No truncation or fallback to the summary. The CLI prepares bytes; it cannot attest to a downstream read.

## Deliver and review in Python

Run this example after the commands above. The host supplies the allowed topic, timestamp, parent and destination. The reply can propose **only** a `value` and a `reason`. The fixed digest below approves only this exact fictional example. For new inputs, inspect the entire draft and its provenance before retaining its SHA-256 separately. Do not auto-approve the bytes you just received.

```python
import hashlib
import json
import agentsave

pin = "4ea064c0cf604f8c6c2485b9c8f86a3048c7eb91d922c27e506f437f40bfbdc6"
packet = agentsave.handoff(
    "guide.asav", "route", expected=pin, source="field", budget=512
)


def receive(raw):
    assert json.loads(raw)["evidence"]["value"] == "ferry"
    return hashlib.sha256(raw).hexdigest()


receipt = packet.deliver(receive)
reply = b'{"value":"rail","reason":"Confirm a backup route."}'
draft = agentsave.propose(reply, expected=pin, topic="route", at="2040-05-03T12:00:00Z")
assert json.loads(draft)["event"]["source"] == "receiver-proposal"
approved = "cc481959d65dda5a54d1bb29671ecd940b5f9335819a03fd2841c600c6734b70"
child = agentsave.accept(
    "guide.asav", "reviewed.asav", draft, expected=pin, approved=approved
)
assert agentsave.restore("reviewed.asav", expected=child)["summary"]["route"] == "rail"
assert (
    agentsave.recall("reviewed.asav", "route", expected=child, source="field")["value"]
    == "ferry"
)
```

`packet.payload` contains just the wire bytes. `packet.deliver(receive)` calls the trusted adapter once per invocation and returns a host receipt only on a matching SHA-256 hex acknowledgement. A failure cannot retract bytes already sent. There is no automatic retry, durable receipt log or exactly-once guarantee. Store receipts privately if required. The digest does not prove who received a message or that the receiver used it.

The receipt records `checkpoint`, `sha256`, `bytes`, `budget`, `rows_read`, `verified_rows` and `archive`. Lookup counts exclude index parsing, OS buffering and full verification. Restart with context checks every row separately (`complete`). A selective lookup remains `not_checked`, even if a different request verified that file. A missing unrelated row can leave a supported lookup intact and still prevent a full restart or a child save.

`propose` returns an inert canonical `AgentProposal/1` line containing the parent ID and one event with fixed source `receiver-proposal`. Reply and draft each have a 64 KiB limit. `accept` checks the reviewed bytes, format, event, source and parent, then uses `fork` to verify the parent and publish a new child. An accepted proposal becomes the latest value for that topic, **not** a field report. Reject it by discarding the draft. The digest binds bytes, not truth, privilege or proof of human review. The host controls the review decision; the ordinary `save` and `fork` APIs remain trusted writer operations. Never expose them to an untrusted receiver.
