# AgentCore bundle: identity, notes and dated history in one file tree

An `AgentCore/1` bundle is one folder that carries an agent's identity card, memory notes,
optional self files, dated history and a policy file, with a manifest that makes any edit
visible to `verify`. It is built from a profile you supply; nothing about a particular agent
is hardcoded. The bundle is plain JSON plus AgentSave segment storage, so it can be copied
to another host, verified there, and rolled back to an earlier bundle by keeping its digest.

## Build a bundle

```sh
agentsave core export --profile examples/profile.json --notes examples/notes.txt --out agent.core
agentsave core verify agent.core
agentsave core restore agent.core ./copy.core      # fresh copy, same pins
```

`--profile` is a JSON object with three nonblank strings:

```json
{"name": "Example Agent", "owner": "Example Owner", "persona": "You are a careful local assistant."}
```

`--notes` is a text file whose entries are separated by `§`; each entry becomes one
`memory-note-NN` event and the file is copied verbatim to `memory-notes.md`. `--self DIR`
copies every file in `DIR` into `self/` (for example `appearance.md`). `--at` sets the
timestamp of the bootstrap events (UTC `YYYY-MM-DDTHH:MM:SSZ`, default now).

## Bundle layout

| path | content |
|---|---|
| `identity.json` | `{name, owner, persona}` |
| `memory-notes.md` | notes text as supplied |
| `self/*` | optional files copied from `--self` |
| `policy.json` | `AgentPolicy/1`: `current`, accepted `versions`, append-only `history` |
| `history.aseg/` | packed segment store with the dated event history |
| `history.alink` | lineage index over the history |
| `pins.json` | checkpoint ID, revision, index pin, event count |
| `manifest.json` | SHA-256 of every other file |

Every bundle records bootstrap events `name`, `owner` and `persona` from the profile and
one `memory-note-NN` event per note, all with source `bootstrap` or `memory-notes`. Extra
dated events (a ledger, see below) can be passed in `extra`.

## Policy revisions

```sh
agentsave core accept agent.core P2 --text "Answer from dated evidence first."
agentsave core settle agent.core                   # accept; --cancel records a refused revision
agentsave core trace agent.core 4                  # family chain of one history row
```

`accept` writes a pending revision and reseals the bundle; `settle` moves it into the
policy history, makes it current when accepted, and reseals again. Cancelled revisions stay
in `history` and never become current. `verify` re-checks the manifest, the history pin,
the index pin and the identity event.

## Dated ledger and evidence

`agentsave.life` imports two generic sources as dated events:

* `notes`: a notes file plus backups named `<file>.bak-YYYY-MM-DD[-HHMMSS]`. Each backup is
  a `memory-snapshot` event whose value is `"<N> notes: <preview>"`; the current file is
  recorded with today's date.
* `sessions`: a SQLite database with a `sessions(id, title, model, started_at,
  message_count)` table (an optional `messages` table adds the last user line to fused
  events), or a JSONL file with those keys. Each row within `days` becomes a `session` event.

```python
from agentsave import core, life

profile = {"name": "Example Agent", "owner": "Example Owner", "persona": "..."}
life.export("ledger.core", profile, sessions="state.db", notes="memories/MEMORY.md", days=7)
life.context("ledger.core", "What did the notes on 2026-11-02 say about the harbor tide?")
life.fuse("ledger.core", "fused.core", "session-id", sessions_db="state.db")
life.view("fused.core", "trimmed.core", drop=["session:"])
```

`life.context` scores dated rows by date, time of day, IDF-weighted tokens, topic hints and
numeric matches, and returns them as an evidence packet (see below). `life.fuse` appends
one session as a dated event and is a no-op when that session is already present;
`life.view` writes a new bundle without events whose source starts with a given prefix.

### Evidence packets

`agentsave.evidence` turns rows relevant to a question into a role-tagged packet:

* `basis`: the latest live row for a claim key, with `independence` = distinct dated
  origins behind the live rows (`unknown` when provenance has no origin)
* `superseded`: an older live row the basis replaced
* `withdrawn`: a row whose origin a dated `withdraw` notice retracted; never current
* `withdrawal`: the notice itself (`value` = the origin it retracts)
* `observation`: a dated row with no competing claim

Claim keys are `row["claim"]` when present, else `row["topic"]`. Stream topics (default
`session` and `memory-snapshot`, change with `stream_topics=`) and the `withdraw` notice
stay observations instead of competing values. `evidence.packet(events, question, limit=10,
as_of=None, stream_topics=...)` returns the structured packet, `evidence.claim(events,
key, ...)` returns one claim with its full role trail, and `evidence.render(packet)` writes
one line per row with its role tag. `evidence.LEGEND` describes the tags.

## Hermes adapter

`agentsave.hermes` reads a Hermes agent home: `personalities:` in `config.yaml`,
`memories/MEMORY.md` (`§`-separated), `self/*` and `state.db` sessions. Identity still comes
from the caller.

```sh
agentsave core export --from-hermes ~/.hermes --personality assistant \
    --name "Example Agent" --owner "Example Owner" --days 7 --out agent.core
```

`--profile` may be combined with `--from-hermes`: the profile then supplies `name`, `owner`
and `persona`, while notes, self files and dated ledger rows come from the home. Python:
`hermes.export(out, home, "assistant", name=..., owner=..., days=7)` and
`hermes.fuse(bundle, out, session_id)`.

## Chat bridge

`agentsave.bridge` is a small OpenAI-compatible proxy: it prepends the bundle frame
(identity, policy, memory notes, optional appearance notes) to the system message, forwards
to an upstream chat server and passes the reply through, streaming or not. With `--life` it
also appends relevant dated evidence rows for the last user message.

```sh
python3 -m agentsave.bridge --bundle agent.core --life ledger.core \
    --upstream http://127.0.0.1:19977 --port 20010 --model-name agent-core
```

`--mapping-tail` replaces the closing instruction line; a bundle can also carry its own line in `tail.txt` (`core export --tail-file FILE`), which the bridge uses when no flag is given. The proxy makes no policy decisions
in code: what the model does with the packet is the model's behaviour, not a tested property.

## Limits

Bundles are plaintext and checksums only prove consistency, not who created them or whether
the notes are true. Keep a bundle in a trusted directory. The evidence packet is a derived
view over recorded rows; it is not authority and does not authenticate origins.
