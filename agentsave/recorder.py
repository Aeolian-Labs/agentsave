"""Recorder: one call per chunk; anchor every N, scene flush+snapshot every M (one node per scene)."""

from __future__ import annotations

import re

LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,24}$")


class Recorder:
    """Glue for the inference loop:

        rec = Recorder(slot, model=MODEL, anchor_every=4, scene_every=20)
        for chunk in stream:
            rec.step(actions, seed, at=at, frame=webp_bytes, pos=pos, note=f"pos {pos}")
        rec.close()

    Chunk 0 anchors, then every `anchor_every`-th; every `scene_every` chunks it flushes one record
    labelled `<label><n>` (so 1 node per scene). scene_every=0 disables auto-scenes (flush on close).
    """

    def __init__(self, slot, *, anchor_every: int = 4, scene_every: int = 20, model=None,
                 label: str = "c", anchor_offset: bool = True):
        if type(anchor_every) is not int or not 1 <= anchor_every <= 64:
            raise ValueError("anchor_every must be 1..64")
        if type(scene_every) is not int or scene_every < 0 or scene_every > 100000:
            raise ValueError("scene_every must be 0 or 1..100000")
        if model is not None:
            slot.set_model(model)
        if not LABEL.match(label):
            raise ValueError("label: letters/digits/_/- only, starts with a letter")
        self.slot = slot
        self.anchor_every = anchor_every
        self.scene_every = scene_every
        self.label = label
        self.anchor_offset = anchor_offset
        self.n = 0

    def step(self, actions: str, seed: str, *, at: str, frame: bytes | None = None, pos: str | None = None,
             note: str | None = None, extra=()) -> Recorder:
        """Record one chunk: beat + optional anchor; auto scene flush every `scene_every` chunks."""
        anchor_now = frame is not None and (
            self.n % self.anchor_every == 0 if self.anchor_offset else (self.n + 1) % self.anchor_every == 0)
        self.slot.beat(actions, seed, at=at, pos=pos, extra=extra)
        if anchor_now:
            self.slot.anchor(frame, at=at)
        self.n += 1
        if self.scene_every and self.n % self.scene_every == 0:
            self.slot.scene(f"{self.label}{self.n}", working=note)
        return self

    def close(self, name: str | None = None, *, note: str | None = None):
        """Flush what is buffered; optional snapshot name. Returns the slot."""
        if name is not None:
            self.slot.scene(name, working=note)
        else:
            self.slot.flush(working=note)
        return self.slot
