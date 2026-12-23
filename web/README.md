# web/ — AgentSave slot in ESM (browser / Node, zero deps)

`agentsave.mjs`: port of `agentsave/slot.py` for Next.js/Three.js/WebGPU stacks. Same events, same
`warm-1` bytes as Python (checked by `agentsave.test.mjs` against `fixture.json`, which the Python
`Slot` produces).

```js
import { Slot } from "./agentsave.mjs";
// browser: pass WebCrypto so hashing stays async-free in your loop (pre-hash frame on the worker)
const sha = async (b) => new Uint8Array(await crypto.subtle.digest("SHA-256", b));
const s = new Slot({ identity: "town" }, nodeOrWebSha);      // Node: defaultSha uses node:crypto
s.beat("fygrl", seed, { at: "2040-06-01T00:00:00Z", pos: "12,34" });
s.anchor(frameBytes, { at: "2040-06-01T00:00:00Z" });        // fr:<hash16>, blob kept in s.blobs
s.flush({ working: "pos 12,34" });
const packet = s.warm(8, 4096);                              // Uint8Array, byte-identical to Python
s.branch_from("m20", "whatif"); s.switch("main");
const bytes = s.save();                                      // agentsave-web/1 + pin (sha256[:32])
const { slot, pin } = Slot.load(bytes, sha);                 // throws "pin mismatch" on tamper
const ctx = s.context(8);                                    // {model, frames, actions:[[at,action,seed]], pos_trail, tail, t0, t1}
const py = openAtime(atimeBytes, sha);                       // reads the Python .atime: tag sha verified, journal replayed
```

`openAtime` = the one-format story: `AgentTimeline/1` file in → `Slot` out (events, branches, snapshots, working,
model). `merge` ops are refused in the JS reader (Python only); `record/snapshot/branch/switch/rollback` covered.

- `s.blobs` is a `Map<hex16, Uint8Array>` — write to OPFS/IndexedDB (`agentSave/<slot>/<ref>`) or POST to the server.
- Snapshots = `{branch, n}` (n = event count at the label); `branch_from` slices, `switch` swaps refs.
- Client→server: `packet` (4 KB) over WS; server `restore(full=True)` + blobs → seed the context.

Tests / oracle:

```sh
/usr/bin/python3 -BS web/make_fixture.py   # rewrites fixture.json from the Python Slot (68 beats, 173 events)
node --test web/                           # 7 tests: events+ctx+3 warm packets byte-equal, branch, save/load, openAtime, validation
```
