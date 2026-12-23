// AgentSave slot for the browser/Node: beats, fr: anchors, model pin, context, warm-1, openAtime(), branch map.
// Parity target: agentsave/slot.py + agentsave/timeline.py. canonical JSON = sorted keys, no spaces, UTF-8 + LF.
const canon = (v) => JSON.stringify(sort(v));
function sort(v) {
  if (Array.isArray(v)) return v.map(sort);
  if (v && typeof v === "object") {
    const o = {};
    for (const k of Object.keys(v).sort()) o[k] = sort(v[k]);
    return o;
  }
  return v;
}
const enc = (v) => new TextEncoder().encode(canon(v) + "\n");
const hex = (u8) => [...u8].map((b) => b.toString(16).padStart(2, "0")).join("");
const MAGIC = "AgentTimeline/1 ";

export class Slot {
  constructor({ identity = "world", working = "spawn", tasks = [], model = null } = {}, sha256) {
    this.identity = identity; this.working = working; this.tasks = tasks;
    this.events = []; this.branches = { main: { events: [] } }; this.branch = "main";
    this.snaps = { spawn: { b: "main", n: 0 } }; this.pending = []; this._at = null; this.blobs = new Map();
    this.sha256 = sha256 || Slot.defaultSha;
    this._model = model ? Slot.normModel(model) : null; this._modelLogged = false;
  }
  static defaultSha(u8) { // Node >= 22.3; in a browser pass `async (b) => new Uint8Array(await crypto.subtle.digest("SHA-256", b))`
    const c = globalThis.process?.getBuiltinModule?.("node:crypto");
    if (!c) throw new Error("pass sha256=(u8)=>Uint8Array in this runtime");
    return new Uint8Array(c.createHash("sha256").update(u8).digest());
  }
  static normModel(m) {
    if (typeof m !== "object" || !m || typeof m.name !== "string" || typeof m.digest !== "string")
      throw new Error("model needs {name, digest[, sampler]}");
    if (!/^sha256:[0-9a-f]{8,64}$/.test(m.digest)) throw new Error("model.digest must be sha256:<8-64 hex>");
    const sampler = m.sampler || {};
    return { name: m.name, digest: m.digest, sampler: sort(sampler) };
  }
  model() {
    const scan = (evs) => { for (let i = evs.length - 1; i >= 0; i--) if (evs[i].topic === "model") return evs[i]; };
    const e = scan(this.pending) || scan(this.events);
    if (!e) return null;
    const body = JSON.parse(e.reason);
    return { name: e.value, digest: body.digest, sampler: body.sampler || {} };
  }
  _pinModel(at) {
    if (this._model && !this._modelLogged && !this.pending.some((e) => e.topic === "model")) {
      this.pending.push({ at, topic: "model", value: this._model.name, source: "config",
        reason: canon({ digest: this._model.digest, sampler: this._model.sampler }) });
      this._modelLogged = true;
    }
  }
  _checkAt(at) {
    if (at == null) { if (!this._at) throw new Error("first beat needs at"); return this._at; }
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(at)) throw new Error("bad at");
    if (this._at && at < this._at) throw new Error("beat time cannot go backwards");
    this._at = at; return at;
  }
  _str(v, name) { if (typeof v !== "string" || !v.trim()) throw new Error(name + " must be nonblank"); return v; }
  beat(actions, seed, { at = null, pos = null, extra = [] } = {}) {
    at = this._checkAt(at); this._str(actions, "actions"); this._str(seed, "seed");
    this._pinModel(at);
    const reason = `seed:${seed}`;
    this.pending.push({ at, topic: "input", value: actions, source: "player", reason });
    if (pos != null) this.pending.push({ at, topic: "world.pos", value: this._str(pos, "pos"), source: "vla", reason });
    for (const [topic, value, source, why] of extra)
      this.pending.push({ at, topic, value, source, reason: why });
    return this;
  }
  anchor(frame, { at = null } = {}) {
    if (!(frame instanceof Uint8Array) || !frame.length) throw new Error("frame must be bytes");
    const ref = hex(this.sha256(frame)).slice(0, 16); at = this._checkAt(at);
    this._pinModel(at);
    this.blobs.set(ref, frame);
    this.pending.push({ at, topic: "frame.anchor", value: "fr:" + ref, source: "render", reason: frame.length + "B" });
    return "fr:" + ref;
  }
  flush({ working = null, snapshot = null } = {}) {
    if (this.pending.length || working != null) {
      if (working != null) this.working = this._str(working, "working");
      const b = this.branches[this.branch]; b.events = b.events.concat(this.pending); this.events = b.events;
      this.pending = [];
    }
    if (snapshot != null) this.snaps[snapshot] = { b: this.branch, n: this.branches[this.branch].events.length };
    return this;
  }
  scene(name = null, { working = null } = {}) { return this.flush({ working, snapshot: name }); }
  branch_from(ref, name) {
    this.flush();
    const sn = this.snaps[ref]; if (!sn) throw new Error("unknown snapshot " + ref);
    this.branches[name] = { events: this.branches[sn.b].events.slice(0, sn.n) }; this.branch = name;
    this._at = null; this.events = this.branches[name].events; return this;
  }
  switch(name) {
    this.flush(); if (!this.branches[name]) throw new Error("unknown branch " + name);
    this.branch = name; this.events = this.branches[name].events; this._at = null; return this;
  }
  _slice(k) {
    const evs = this.events.concat(this.pending);
    const anchors = evs.filter((e) => e.topic === "frame.anchor").map((e) => [e.at, e.value]).slice(-k);
    const floor = anchors.length ? anchors[0][0] : "";
    const tail = evs.filter((e) => (e.topic === "input" || e.topic === "world.pos") && e.at >= floor)
      .map((e) => [e.at, e.topic, e.value, e.reason]);
    const pos = [...evs].reverse().find((e) => e.topic === "world.pos")?.value ?? null;
    return { evs, anchors, floor, tail, pos };
  }
  warm(k = 8, budget = null) {
    const { anchors, tail, pos } = this._slice(k);
    const doc = { v: "worldmodel/warm-1", identity: this.identity, working: this.working, pos,
      model: this.model(), anchors, tail };
    let raw = enc(doc);
    if (budget == null) return raw;
    while (raw.length > budget) {
      if (doc.tail.length) doc.tail.shift();
      else if (doc.anchors.length > 1) doc.anchors.shift();
      else throw new Error("budget too small");
      raw = enc(doc);
    }
    return raw;
  }
  context(k = 8) { // same shape as Slot.context() in Python (ctx-1)
    const { evs, anchors: frames, floor, tail, pos } = this._slice(k);
    const actions = evs.filter((e) => e.topic === "input" && e.at >= floor && e.reason.startsWith("seed:"))
      .map((e) => [e.at, e.value, e.reason.slice(5)]);
    const pos_trail = evs.filter((e) => e.topic === "world.pos" && e.at >= floor).map((e) => [e.at, e.value]);
    return { v: "worldmodel/ctx-1", identity: this.identity, working: this.working, model: this.model(),
      pos: pos_trail.length ? pos_trail[pos_trail.length - 1][1] : null, frames, actions, pos_trail, tail,
      t0: floor, t1: evs.length ? evs[evs.length - 1].at : null };
  }
  // one-file save: { v, pin(sha256[:32] of canonical doc), doc } — verify on load
  save() {
    this.flush();
    const body = { events: this.events, working: this.working, identity: this.identity, tasks: this.tasks,
      blobs: Object.fromEntries([...this.blobs].map(([k, v]) => [k, hex(v)])) };
    const pin = hex(this.sha256(enc(body))).slice(0, 32);
    return enc({ v: "agentsave-web/1", pin, doc: body });
  }
  static load(bytes, sha256) {
    const o = JSON.parse(new TextDecoder().decode(bytes));
    if (o.v !== "agentsave-web/1") throw new Error("not agentsave-web/1");
    const body = o.doc, s = new Slot({ identity: body.identity, working: body.working, tasks: body.tasks }, sha256);
    const h = hex(s.sha256(enc(body))).slice(0, 32);
    if (h !== o.pin) throw new Error("pin mismatch");
    s.events = body.events; s.branches.main.events = body.events;
    s.blobs = new Map(Object.entries(body.blobs || {}).map(([k, v]) => [k, new Uint8Array(v.match(/../g).map((x) => parseInt(x, 16)))]));
    return { slot: s, pin: o.pin };
  }
}

// Read a Python `.atime` (AgentTimeline/1): tag sha256(MAGIC+body) verified, then replay the journal.
export function openAtime(bytes, sha256) {
  const sha = sha256 || Slot.defaultSha;
  const head = new TextDecoder().decode(bytes.slice(0, MAGIC.length));
  if (head !== MAGIC) throw new Error("not an AgentTimeline/1 file");
  const nl = bytes.indexOf(10, MAGIC.length);
  const tag = new TextDecoder().decode(bytes.slice(MAGIC.length, nl));
  const body = bytes.slice(nl + 1);
  const want = hex(sha(concat(bytes.slice(0, MAGIC.length), body)));
  if (want !== tag) throw new Error("invalid or damaged timeline");
  const steps = JSON.parse(new TextDecoder().decode(body));
  if (!Array.isArray(steps) || !steps.length) throw new Error("invalid timeline length");
  const nodes = {}; let n = 0, key = null, active = "main";
  const branches = {}, labels = {};
  const add = (state) => {
    const k = "@" + (++n); nodes[k] = state; branches[active] = k; key = k;
  };
  const resolve = (ref) => (ref == null ? key : branches[ref] ?? labels[ref] ?? ref);
  const root = steps[0];
  add({ identity: root.state.identity, working: root.state.working, tasks: root.state.tasks, events: root.state.events });
  for (const st of steps.slice(1)) {
    if (st.op === "record") {
      if (active == null) throw new Error("create or switch to a branch before recording");
      const base = nodes[key], u = st.update || {};
      add({ identity: base.identity, working: u.working ?? base.working, tasks: u.tasks ?? base.tasks,
        events: base.events.concat(u.events || []) });
    } else if (st.op === "snapshot") labels[st.name] = key;
    else if (st.op === "branch") { key = resolve(st.ref); active = st.name; branches[st.name] = key; }
    else if (st.op === "switch") { if (!(st.name in branches)) throw new Error("unknown branch"); active = st.name; key = branches[st.name]; }
    else if (st.op === "rollback") { active = null; key = resolve(st.ref); }
    else throw new Error("op not supported in JS reader: " + st.op);
  }
  const state = nodes[key];
  const s = new Slot({ identity: state.identity, working: state.working, tasks: state.tasks }, sha);
  s.events = state.events;
  s.branches = Object.fromEntries(Object.entries(branches).map(([name, k]) => [name, { events: nodes[k].events }]));
  s.branch = active || "main"; s.snaps = Object.fromEntries(Object.entries(labels).map(([name, k]) => [name, { k }]));
  s._model = s.model();
  return s;
}
function concat(a, b) { const o = new Uint8Array(a.length + b.length); o.set(a, 0); o.set(b, a.length); return o; }
export { canon, enc };
