// Byte-parity: Python Slot (fixture oracle) vs web/agentsave.mjs. Run: node --test web/
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { Slot, openAtime } from "./agentsave.mjs";

const fx = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url)));
const sha = (u8) => new Uint8Array(createHash("sha256").update(u8).digest());
const MEV = fx.events.find((e) => e.topic === "model");
const MODEL_CFG = { name: MEV.value, digest: JSON.parse(MEV.reason).digest, sampler: JSON.parse(MEV.reason).sampler };
const build = () => {
  const s = new Slot({ identity: fx.identity, tasks: fx.tasks, model: MODEL_CFG }, sha);
  fx.beats.forEach((b, i) => {
    s.beat(b.actions, b.seed, { at: b.at, pos: b.pos, extra: b.extra });
    if (b.anchor) s.anchor(new Uint8Array(Buffer.from(b.anchor, "hex")), { at: b.at });
    s.flush({ working: `beat ${i} pos ${b.pos}` });
    if (fx.snapshots[`m${i}`] != null) s.flush({ snapshot: `m${i}` });
  });
  return s;
};

test("events identical to Python (68 beats, 174 events, model pin first)", () => {
  const s = build();
  assert.equal(s.events.length, fx.events.length);
  assert.equal(s.events[0].topic, "model");
  assert.deepEqual(s.events, fx.events);
  assert.equal(s.model().name, "oasis-dit-1.3");
});

test("warm-1 packets byte-identical (model included)", () => {
  const s = build();
  const d = (u8) => new TextDecoder().decode(u8);
  assert.equal(d(s.warm()), fx.warm.default);
  assert.equal(d(s.warm(2, 560)), fx.warm.k2_budget560);
  assert.equal(d(s.warm(1, 520)), fx.warm.k1_budget520);
  assert.ok(d(s.warm()).includes('"model":{"digest":"sha256:'));
});

test("context(2) equals Python ctx-1", () => {
  const s = build();
  assert.deepEqual(s.context(2), fx.ctx);
  assert.equal(s.context(2).model.name, "oasis-dit-1.3");
});

test("branch_from m20 -> whatif beat -> switch main matches Python", () => {
  const s = build();
  s.branch_from("m20", "whatif");
  s.beat("r", "w0", { at: "2040-06-01T00:01:40Z", pos: "0,9" }).flush({ working: "whatif" });
  assert.deepEqual(s.events, fx.whatif_events);
  s.switch("main");
  assert.deepEqual(s.events, fx.main_events);
});

test("save/load roundtrip, pin detects tamper", () => {
  const s = build();
  const bytes = s.save();
  const { slot, pin } = Slot.load(bytes, sha);
  assert.equal(pin.length, 32);
  assert.deepEqual(slot.events, fx.events);
  assert.equal(slot.blobs.size, 34);
  const tampered = new TextDecoder().decode(bytes).replace("beat 67 pos", "beat 67 pos ");
  assert.throws(() => Slot.load(new TextEncoder().encode(tampered), sha), /pin mismatch|JSON/);
});

test("openAtime reads the Python .atime: tag verified, events/snapshots/branches", () => {
  const raw = new Uint8Array(readFileSync(new URL("./fixture.atime", import.meta.url)));
  const s = openAtime(raw, sha);
  assert.deepEqual(s.events, fx.events);
  assert.deepEqual(Object.keys(s.branches).sort(), fx.timeline.branches);
  assert.deepEqual(Object.keys(s.snaps).sort(), fx.timeline.snapshots);
  assert.equal(s.working, fx.timeline.working);
  assert.equal(s.model().name, "oasis-dit-1.3");
  assert.deepEqual(new TextDecoder().decode(s.warm()), fx.warm.default); // warm from the Python file == warm from JS
  const bad = raw.slice(); bad[bad.length - 3] ^= 1;
  assert.throws(() => openAtime(bad, sha), /invalid or damaged timeline/);
  assert.throws(() => openAtime(new TextEncoder().encode("nope"), sha), /not an AgentTimeline/);
});

test("validation matches Python rules", () => {
  const s = new Slot({}, sha);
  assert.throws(() => s.beat("f", "s"), /first beat needs at/);
  s.beat("f", "s", { at: "2040-06-01T00:00:00Z" });
  assert.throws(() => s.beat("f", "s", { at: "2040-05-31T23:59:59Z" }), /backwards/);
  assert.throws(() => s.beat("", "s", { at: "2040-06-01T00:00:01Z" }), /nonblank/);
  assert.throws(() => s.beat("f", "s", { at: "yesterday" }), /bad at/);
  assert.throws(() => new Slot({ model: { name: "x", digest: "sha1:abcd" } }, sha), /sha256/);
});
