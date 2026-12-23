# AgentSave/1 | format specification

**Format version: 1** — every save starts with the literal prefix `AgentSave/1 ` ("AgentSave/1", space).

All lengths are bytes. No BOM, compression or executable serialization. Each line ends in exactly one LF. Canonical JSON is Python `json.dumps` with sorted keys, `ensure_ascii=False` and separators `(',', ':')`, encoded as UTF-8. No duplicate keys. Event order is the time at which observations became available, with list order breaking ties.

1. ASCII `AgentSave/1 ` (including the space), lowercase hex ID and LF. The ID is SHA-256 of that prefix followed by the complete manifest line including its LF.
2. Manifest JSON: `identity`, `working`, `tasks`, `parent` (null or parent ID), `summary` (latest string value by topic), `index` (one entry per original event in order).
3. Zero or more event JSON lines, each with `at`, `topic`, `value`, `source`, `reason`. No unlisted suffix is valid for a full restore.

Each index entry is `[at, topic, length, sha256]`. Length and lowercase SHA-256 include the event LF. The first row starts after the manifest. Accumulated lengths, never paths from the save, locate subsequent rows. The index deliberately omits source and reason as searchable fields. The host gets a small projection; the reader still parses an index linear in the number of events.

Limits: 32,768 events, 64 KiB per UTF-8 text field and per encoded event line, 8 MiB manifest, 64 MiB total event bytes. CLI stdin is separately capped at 64 MiB. `restore --full` is an inspection result with metadata, not a `save` document. These bounds are for small prototypes; no eviction or silent truncation occurs.

## Check boundaries

`restore`, `verify` and `fork` validate the manifest, ordered index, event bytes, event schema, matching dates and topics, recomputed summary and end of file. `recall` validates the manifest and only the event records it consumes. It can answer when an unrelated row is unavailable, even though a later restore will fail. A summary lookup trusts the stored summary; it cannot detect a deliberately re-authored summary by itself. Use a trusted externally retained ID and full verification before accepting a checkpoint. The ID commits to bytes, not to the creator, the truth of an event, the latest branch or the validity of its ancestry. There is no automatic choice of newest checkpoint.

See [Host handoff](HANDOFF.md) for the separate receiver and proposal formats. Neither changes `AgentSave/1`.

## Publication

Use a stable local Linux directory controlled by the caller. Write a new private temporary file in that directory, flush and sync it, then hard-link it to a new destination, unlink the temporary name, and sync the directory. A competing destination wins; the library never replaces it. A crash may leave a private `.agentsave-*` file. Errors after linking can leave a complete file with uncertain durability. Inspect `verify` and the intended content before retrying. Use filesystems supporting hard links and directory sync. Reads refuse final symlinks and non-regular files. No protection against a hostile directory, another process with the same account rewriting files, or simultaneous mutation of caller-owned input objects. No power-loss qualification.
