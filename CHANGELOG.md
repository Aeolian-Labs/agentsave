# Changelog

All notable changes to AgentSave. Format: [Keep a Changelog](https://keepachangelog.com/). Versioning: semver; the on-disk format version is separate (`Format version: 1`, prefix `AgentSave/1`).

## [1.5.0] - 2026-12-23

Clean standalone open-source release: AgentCore becomes profile-driven, the docs are
reorganised, and personal defaults are gone from the package.

### Added
- `agentsave core` CLI: `export` (`--profile JSON` + `--notes`/`--self`/`--at`, or `--from-hermes`), `verify`, `restore`, `trace`, `accept`, `settle`; e.g. `agentsave core export --profile examples/profile.json --notes examples/notes.txt --out agent.core`.
- `agentsave.hermes`: adapter for a Hermes agent home (`persona`, `profile`, `notes`, `self_dir`, `export`, `fuse`); reads `personalities:` in `config.yaml`, `memories/MEMORY.md` (`§`), `self/*` and `state.db` sessions. Identity always comes from the caller.
- `agentsave.life` generic ledger: `session_events()` accepts a SQLite `sessions` table or JSONL; `memory_events()` records `"<N> notes: <preview>"` snapshots from a notes file and `.bak-YYYY-MM-DD[-HHMMSS]` backups; `life.export(out, profile, sessions=, notes=)`, `life.fuse(..., sessions_db=)`, `life.view`, `life.context`.
- `agentsave.evidence` (`AgentEvidence/1`): role-tagged evidence packets (`basis`, `superseded`, `withdrawn`, `withdrawal`, `observation`); `packet`, `claim`, `render`, `LEGEND`; configurable `stream_topics`.
- `agentsave.extract`: `strict` / `fence` / `first` JSON parsing with `parse_report` naming the mode used.
- `agentsave.bridge`: OpenAI-compatible proxy (`agent-core` model); bundle frame plus optional `--life` evidence rows; `--mapping-tail` or an optional `tail.txt` in the bundle (`core export --tail-file`).
- `docs/CORE.md`; reference docs moved under `docs/`; `examples/profile.json` and `examples/notes.txt`; `MANIFEST.in` ships `docs/` in the sdist.
- Gate checks: `wheel.no_private_strings`, `docs.no_private`, `docs.links`, and `cli.core_*` smoke tests in a clean venv.

### Changed
- `core.export(out, profile, notes=, notes_text=, self_dir=, extra=, at=, origin=)` replaces `core.export(hermes, out, extra=)`; `life.events(sessions=, notes=)` replaces `life.events(hermes, days=)`; `life.export_life` is now `life.export`; `life.fuse(..., sessions_db=)` replaces `hermes=`. Hermes-home calls live in `agentsave.hermes`.
- `tests/test_core.py` and `tests/test_life.py` are hermetic: temporary SQLite and notes fixtures, no private home, no personal counts; absolute `sys.path` inserts removed.
- README rewritten for a standalone release; version 1.5.0.

### Removed
- Internal business and planning docs (`SALE.md`, `ASSIGNMENT.md`, `LAUNCH.md`, `CORE-V1.md`, `GOAL-CORE-V1.md`, `RELEASE-CORE-V1.md`) from the repository.
- Personal defaults from package code: fixed identity names, fixed bootstrap timestamp, notes-probe text, persona-specific wording and the `triska-core` model name.

## [1.4.0] - 2026-12-23

Open-source flip: core goes MITNC-1.0, money on fit (port/service/day).

### Changed
- LICENSE = MITNC-1.0 (MIT + no Anthropic; free at any org size, no 1M gate); `pyproject` license `LicenseRef-MITNC-1.0`; `web/LICENSE` + npm license file synced. PolyForm-SB tiers dropped. README badge = MITNC + CI. `COMMERCIAL.md` removed.

## [1.3.1] - 2026-12-23

Core v2 folded in (from the parallel Core session): `agentsave/life.py` dated life ledger.

### Added
- `life.events(hermes, days=7)` → `session` rows from `state.db` (read-only) + `memory-snapshot` rows from `memories/MEMORY.md.bak*` and current; `life.export_life(hermes, out, days)` → `.core` bundle via `core.export(..., extra=)` with day-batched records (`record` per day, not per event); `life.context(bundle, question, limit=16)` → IDF + date/time/topic-hinted dated retrieval (a dated question returns that day's snapshot first).
- `tests/test_life.py` (2: ≥70 events in 7 days with 6+ memory snapshots; export → core.verify → dated answer).

### Changed
- `core.export(hermes, out, extra=None)`; events sorted by `at` and written grouped per calendar day (fewer nodes for a 40-day ledger).

## [1.3.0] - 2026-12-23

Polish pass for the world-slot sell: measured 2 h run, torn-file tests, UI strip, npm package, CI, quickstart.

### Added
- `examples/worldmodel/long_run.py` — 2 h @ 2 chunks/s: 14,400 chunks → 32,401 ev, 26 nodes, 3,615 anchors, loop 2.9 s; 5-min scene record median 102 ms p95 180; context 82 ms; warm 76 ms / 4,069 B; export 7.03 MB 155 ms; verify 299 ms; restore full 278 ms; roll 208 ms → `ch02.atime` 23.8 KB; `open_latest` 1 ms pin ok. Rule: replay budget 128 MiB = nodes × full-state, so ≤ ~26–50 nodes per 2 h → 5-min scene (30 s scenes hit the budget at 120 nodes).
- `tests/test_torn.py` (6): every truncation point 0..n-1 fails ValueError and never rewrites; single-byte flips fail the tag; valid-JSON bogus op fails replay; `.agentsave-*` leftovers ignored; `.asav` tamper caught by verify/restore; wrong pin.
- Server/UI: `/api/state` adds `t0`, `t1`, `snap_at`; page shows `t+X / total`, a snapshot strip (⏱ m20…m120 jumps to its frame), `⧉ copy warm` (clipboard + execCommand fallback).
- `web/package.json` (`agentsave-slot@1.3.0`, exports/types/files, node >=22.3) + `web/agentsave.d.ts` + `web/LICENSE`; `npm pack --dry-run` 5 files 7.5 kB.
- `.github/workflows/ci.yml` (gate on 3.11+3.14, node --test web/, npm pack) and `ops/publish.md` (twine/npm/tag checklist).
- README: world-slot quickstart section at the top.

### Changed
- Version 1.3.0; `examples/worldmodel/README.md` long-run table; `tests/test_world_server.py` asserts t0/t1/snap_at.

## [1.2.0] - 2026-12-23

World-slot P0: model pin, context + Recorder, roll/chapters, gc, JS reader.

### Added
- Model pin: `model={"name","digest":"sha256:<8-64 hex>","sampler":{scalars}}` on `Slot.create`/`set_model` → one `model` event before the first beat; `Slot.model()`; `Slot.open(expect_model=digest|name)` raises `model mismatch` / `no model pin`; `warm-1` now carries `model`; same model twice ok, different pin → `model already pinned`.
- `Slot.context(k)` → `worldmodel/ctx-1` {model, pos, frames[[at,fr:]], actions[[at,value,seed]], pos_trail, tail, t0, t1}.
- `Recorder(slot, anchor_every=4, scene_every=20, model=None, label="c", anchor_offset=True)`: `.step(actions, seed, at, frame, pos, note, extra)` anchors chunk 0 + every Nth, one flush+snapshot per scene (`c20`, `c40`); `.close(name, note)`; validation of every arg.
- `Slot.roll(new_path=None, k=8)` → `chapters.json` (`chapters/1`: n,file,pin,model_digest,first_at,last_at,events,anchors,prev) + `chNN.atime` sharing the blobs dir, seeded with model pin, last k anchors (copied refs), `chapter.start` event and the tail actions; `Slot.open_latest(dir, expect_model=)`; rolling an older chapter refused.
- `Slot.gc(aggressive=False, dry_run=False)` → {kept, removed, bytes}: conservative = refs across all branches, aggressive = active branch only; only 16-hex blobs touched.
- JS (`web/agentsave.mjs`): model emit + `model()` + `warm().model` + `context()` + `openAtime(bytes, sha256)` (tag verified, record/snapshot/branch/switch/rollback replayed, branches/snaps rebuilt). Fixture carries model + a real `.atime`; `node --test web/` 7/7.
- Tests: `tests/test_slot_v2.py` (10: model pin, context, Recorder, roll, gc).
- `examples/server`: demo slot pins the model; `/api/state` has `model`.

### Changed
- `warm-1` adds `"model"` (null when unpinned) — same bytes across Python/JS; budgets in fixture bumped (560/520).
- `recorder.py` + `chapters()` exported in `__all__`.

## [1.1.0] - 2026-12-22

World-model slot + raised caps. License for 1.1.0+: PolyForm Small Business 1.0.0 + paid commercial tier (COMMERCIAL.md) — replaces MITNC-1.0 used on v1.0.0.

### Added
- `agentsave.Slot`: beat-buffered timeline for walkable-video worlds. `beat(actions, seed, at, pos, extra)` buffers `input` (seed in `reason`) + `world.pos`; `anchor(frame_bytes, at)` hashes the real frame, stores `slot.atime.blobs/<hash16>` and buffers `frame.anchor = fr:<ref>`; `flush(working, snapshot)` / `scene(name)` = one checkpoint per scene; `branch_from(ref, name)` / `switch(name)`; `warm(k, budget)` = bounded UTF-8 packet (last k anchors + tail actions since the first anchor), trims oldest tail/anchor first; `blob(ref)`, `summary()`, `export(path)`, `pin`, `revision`.
- `examples/worldmodel/` 30-min sim + measured table (8,128 events / 60 scenes / 900 anchors: record 21 ms median, restore 74 ms, warm k=8 4 KB, `.asav` 1.76 MB).
- `tests/test_slot.py` (9 tests incl. 32,768-event slot and refusal).

### Added
- `examples/server/`: loopback demo (120 chunks, m20..m120 snaps, SVG frames, `/whatif` rewind→branch, warm/blob/map/chunk API) + `index.html` player; `tests/test_world_server.py` (7).
- `web/agentsave.mjs`: ESM port of `Slot` (beats/anchors/warm-1/save+pin/branch), `node --test web/` 5/5 byte-parity vs Python fixture.

### Changed
- Caps: events 8,192 → **32,768**; manifest 2 → **8 MiB**; save/stdin/timeline line 16 → **64 MiB**; timeline steps 512 → **1,024**; state nodes 128 → **256**; replay budget 64 → **128 MiB**. Docs updated (FORMAT.md, TIMELINE.md, README table). Format bytes unchanged (`AgentSave/1`, `AgentTimeline/1`).

## [1.0.0] - 2026-12-22

First packaged release. Python 3.11+, standard library only, Linux. License: `MITNC-1.0` (`LicenseRef-MITNC-1.0`) — MIT-style, Anthropic excluded (code, models, crawlers); TDM rights reserved.

### Added
- `pip install agentsave` with the `agentsave` console script and `python -m agentsave` (`--version`, `--help`).
- Public API in `agentsave`: `save`, `restore`, `recall`, `verify`, `fork`, `handoff`, `propose`, `accept`, `Timeline`, `Segments`, `__version__`, with an explicit `__all__`.
- Single-source version: `agentsave.__version__` drives the package metadata.
- `ops/commercial_gate.py`: offline release gate (build wheel+sdist, clean-venv install, CLI/API smoke, wheel/sdist hygiene, sdist rebuild parity, ruff, full test roster).
- `FORMAT.md` now carries **Format version: 1** explicitly; README opens with the install/quickstart block.

### Existing capability shipped as 1.0
- `.asav` single-file saves: summary, ordered events (`at`, `topic`, `value`, `source`, `reason`), full index with per-row lengths and SHA-256, no-clobber publication (staged file, sync, hard-link, dir sync).
- `recall` with `--source`, `--as-of`, `--evidence`; `handoff` bounded UTF-8 receiver packet (`--budget`, `--expected`, `--with-context`).
- `fork` children with parent ID and full history copy; `--expected` pins on restore/verify/recall/fork.
- `Timeline`: `.atime` journals with branches, warm edits, grouped `record_many`, rollback to a snapshot, `.atime.html` map; exports to standalone `.asav`.
- `Segments` / guarded recovery: immutable segmented `.aseg` stores, pinned backups, selective restore of one observation keeping later corrections, requester intent records, block-tail and packed-page formats.
- Error contract: `ValueError` for invalid data, `OSError` for storage; CLI exits 0 on success (including `absent`) and 2 on user/data errors.

### Limits (unchanged in 1.0)
- Saves are plaintext; no auth of source or truth of claims. The ID commits to bytes, not to who wrote them.
- `recall` alone reports `archive: not_checked`; full verification reads the whole archive.
- No concurrent-writer guarantee, no power-loss qualification; hard links + directory sync required.
