// Type surface for agentsave-slot (web/agentsave.mjs). Python parity: agentsave/slot.py.

export type Sha256 = (bytes: Uint8Array) => Uint8Array;

export type ModelSampler = Record<string, string | number | boolean | null>;
export interface ModelPin {
  name: string;
  digest: string; // "sha256:<8-64 hex>"
  sampler?: ModelSampler;
}
export interface EventRow {
  at: string; // UTC "YYYY-MM-DDTHH:MM:SSZ"
  topic: string;
  value: string;
  source: string;
  reason: string;
}
export interface WarmDoc {
  v: "worldmodel/warm-1";
  identity: string;
  working: string;
  pos: string | null;
  model: ModelPin | null;
  anchors: [string, string][]; // [at, "fr:<hash16>"]
  tail: [string, "input" | "world.pos", string, string][]; // [at, topic, value, reason]
}
export interface ContextDoc {
  v: "worldmodel/ctx-1";
  identity: string;
  working: string;
  model: ModelPin | null;
  pos: string | null;
  frames: [string, string][];
  actions: [string, string, string][]; // [at, action, seed]
  pos_trail: [string, string][];
  tail: [string, string, string, string][];
  t0: string;
  t1: string | null;
}

export interface SlotOptions {
  identity?: string;
  working?: string;
  tasks?: string[];
  model?: ModelPin | null;
}

export class Slot {
  constructor(opts?: SlotOptions, sha256?: Sha256);
  static defaultSha(bytes: Uint8Array): Uint8Array;
  identity: string;
  working: string;
  tasks: string[];
  events: EventRow[];
  branches: Record<string, { events: EventRow[] }>;
  branch: string;
  snaps: Record<string, { b?: string; n?: number; k?: string }>;
  blobs: Map<string, Uint8Array>;
  model(): ModelPin | null;
  beat(actions: string, seed: string, opts?: { at?: string | null; pos?: string | null; extra?: [string, string, string, string][] }): this;
  anchor(frame: Uint8Array, opts?: { at?: string | null }): string; // returns "fr:<hash16>"
  flush(opts?: { working?: string | null; snapshot?: string | null }): this;
  scene(name?: string | null, opts?: { working?: string | null }): this;
  branch_from(ref: string, name: string): this;
  switch(name: string): this;
  warm(k?: number, budget?: number | null): Uint8Array;
  context(k?: number): ContextDoc;
  save(): Uint8Array;
  static load(bytes: Uint8Array, sha256?: Sha256): { slot: Slot; pin: string };
}

/** Read a Python `.atime` (AgentTimeline/1): tag sha256(MAGIC+body) verified, journal replayed. */
export function openAtime(bytes: Uint8Array, sha256?: Sha256): Slot;

export function canon(v: unknown): string;
export function enc(v: unknown): Uint8Array;
