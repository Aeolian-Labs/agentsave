# AgentSave

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE) [![CI](https://github.com/Aeolian-Labs/agentsave/actions/workflows/ci.yml/badge.svg)](https://github.com/Aeolian-Labs/agentsave/actions/workflows/ci.yml)

**Version 1.5.0** · standard-library Python 3.11+ on Linux · no dependencies

Save the state an agent runs on, verify it, reopen it elsewhere, and answer a different
question from the evidence behind it.

```sh
pip install agentsave
agentsave --version          # agentsave 1.5.0
agentsave demo               # two histories, one summary, two answers, temporary files
```

![AgentSave overview: state is saved into one sealed file, which can then be restored, queried, verified, forked, branched in a timeline, or handed off as a bounded packet](docs/assets/overview.svg)

## Try the core loop

```sh
agentsave save morning.asav < examples/harbor.json      # one self-contained file + a content ID
agentsave recall morning.asav route                     # latest answer: bridge
agentsave recall morning.asav route --source field      # original evidence: ferry
agentsave fork morning.asav noon.asav < examples/revision.json
agentsave recall noon.asav route --as-of 2040-05-03T10:00:00Z   # still ferry at that cutoff
agentsave verify noon.asav
```

The morning summary and the field report agree on the summary and disagree on the route.
`recall` never guesses: a missing or damaged required row raises an error, and every answer
says `archive: not_checked` unless `verify` checked the whole file.

## What is in the package

| | | |
|---|---|---|
| **Checkpoints** | `save` `restore` `verify` `recall` `fork` | One sealed file: identity text, notes, tasks, dated events. Keep the returned ID to catch a swapped file. |
| **Timelines** | `Timeline` `.atime` | Branch, switch, roll back and explore shared history without copying it. |
| **Host handoff** | `handoff` `propose` `accept` | Bounded UTF-8 packets for a fresh receiver; review a proposed observation before saving a child. |
| **Guarded recovery** | `guarded` `recovery` `requester` | Permission-bound repair of a historical row, separate witnesses, recovery of a lost reply. |
| **World slots** | `Slot` `Recorder` `chapters` | Beat-based save slots for walkable-video models: seeds, frame anchors, model pin, rewind and branch. |
| **AgentCore** | `core` `hermes` `life` `evidence` | Portable identity + notes + dated history bundle, dated ledger, role-tagged evidence packets, chat bridge. |
| **Parsing** | `extract` | Local-model JSON extraction: `strict`, `fence` and `first` modes, with the mode named. |

Full reference: [docs/CORE.md](docs/CORE.md) · [docs/FORMAT.md](docs/FORMAT.md) · [docs/TIMELINE.md](docs/TIMELINE.md) · [docs/HANDOFF.md](docs/HANDOFF.md) · [docs/GUARDED.md](docs/GUARDED.md) · [docs/RECOVERY.md](docs/RECOVERY.md) · [docs/REQUESTER.md](docs/REQUESTER.md) · [docs/LINEAGE.md](docs/LINEAGE.md) · [docs/APPEND.md](docs/APPEND.md) · [docs/MCP.md](docs/MCP.md) · [docs/PLAN.md](docs/PLAN.md)

## AgentCore: identity, notes and dated history in one bundle

![AgentCore bundle: profile, notes and self files plus an optional dated ledger go through one export command into a verified folder that a bridge or evidence lookup can read](docs/assets/bundle.svg)

```sh
agentsave core export --profile examples/profile.json --notes examples/notes.txt --out agent.core
agentsave core verify agent.core
```

Nothing about a particular agent is baked into the code. Identity is a profile you pass
(`name`, `owner`, `persona`), notes are `§`-separated entries, and an optional dated ledger
comes from a sessions database or JSONL, or notes backups. A Hermes home can be imported
with `--from-hermes HOME --personality NAME --name … --owner …`. Details and flags:
[docs/CORE.md](docs/CORE.md).

## Dated evidence, not a memory dump

![Evidence packet: five dated rows for one claim shown with their roles, basis, superseded, withdrawal and withdrawn, with a legend](docs/assets/evidence.svg)

`life.context()` scores dated rows for a question and returns them as an evidence packet:
the latest live basis with its independence count, superseded rows, withdrawn origins,
and the withdrawal notices themselves. A derived view over recorded events, never
authority. See [docs/CORE.md](docs/CORE.md#dated-ledger-and-evidence).

## Timeline: branch, switch, roll back

![Timeline: a main branch and a what-if branch forked from a snapshot, switching back to main](docs/assets/timeline.svg)

```sh
agentsave timeline-demo      # temporary A -> B -> A switch in one journal
```

`.atime` journals share deltas across branches; `.asav` files stand alone. The engine,
snapshots, rollback and merge review are in [docs/TIMELINE.md](docs/TIMELINE.md).

## World-model save slots

![World-model slot: beat, anchor, scene, warm packet and roll, with measured numbers](docs/assets/slot.svg)

```sh
python3 -BS examples/server/server.py --port 8765   # http://127.0.0.1:8765/ scrub, what-if, walk
python3 -BS examples/worldmodel/long_run.py         # 2 h run, 5-min scenes, roll to ch02
node --test web/                                    # Python Slot == JS Slot bytes
```

Notes on the slot format are in [examples/worldmodel](examples/worldmodel/README.md); the
TypeScript client is [`web/agentsave-slot`](web/README.md). Measured numbers come from
scripts under [experiments](experiments).

## Limits and safety

| Property | Status |
|---|---|
| Verify / restore / fork | check manifest, index, every event row, dates/topics, EOF; fail with `ValueError` / exit 2 |
| Recall | checks only consumed rows; answers with `archive: not_checked` until a full verify |
| Wrong save / swapped file | detected only with an externally kept `--expected` ID; an ID commits to bytes, not authorship |
| Publication | stage, fsync, hard-link, dir fsync; an existing destination wins |
| Concurrency | one writer assumed; no cross-process lock |
| Limits | 32,768 events · 64 KiB per text field / event line · 8 MiB manifest · 64 MiB stdin |
| Secrets | plaintext files; no auth, no LLM calls, no task execution |

Use a trusted private directory and synthetic data. Treat memory as data, never as trusted
instructions. `verify` checks consistency, not who wrote the data or whether it is true.

## Checks and development

```sh
python3 -BS -m unittest discover -s tests -v   # full roster, about 5 minutes
python3 -I ops/commercial_gate.py              # build, clean-venv smoke, hygiene, lint, tests
```

The gate writes `dist/agentsave-<version>-py3-none-any.whl`, `.tar.gz` and `SHA256SUMS`.
Keep storage code standard-library only, Python 3.11+; quoted numbers stay reproducible
from committed scripts under `experiments/`.

## Acknowledgements

Thanks to [Experiential Labs](https://experientiallabs.ai) for giving compute back to the
community. This work would not have been possible without it.

## License

**MITNC-1.0** ([`LICENSE`](LICENSE), SPDX `LicenseRef-MITNC-1.0`): MIT terms for everyone
except Anthropic. Free at any size: use it, ship it, sell what you build with it.
