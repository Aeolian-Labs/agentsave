"""Replay a bounded delta journal. Only record operations create new states."""

import re
from dataclasses import dataclass

from . import schema, store

MAX_STEPS = 1024
MAX_NODES = 256
MAX_REPLAY = 128 * 1024 * 1024


@dataclass(frozen=True)
class Node:
    key: str
    previous: str | None
    branch: str
    pin: str
    parent_id: str | None
    state: dict

    def chunks(self):
        return store._encode(self.state, self.parent_id)[1]

    def restore(self, full=False) -> dict:
        events = self.state["events"]
        result = dict(
            self.state,
            id=self.pin,
            parent=self.parent_id,
            archive="complete",
            event_count=len(events),
            summary={e["topic"]: e["value"] for e in events},
        )
        if not full:
            del result["events"]
        return result


class Graph:
    def __init__(self, steps):
        schema.sequence(steps)
        if not 1 <= len(steps) <= MAX_STEPS:
            raise ValueError("invalid timeline length")
        self.nodes: dict[str, Node] = {}
        self.branches: dict[str, str] = {}
        self.labels: dict[str, str] = {}
        self.active: str | None = "main"
        self.cost = 0
        root = steps[0]
        schema.fields(root, {"state", "parent"})
        if root["parent"] is not None:
            schema.digest(root["parent"])
        self._add(root["state"], None, root["parent"])
        for step in steps[1:]:
            self._step(step)

    def extended(self, additional, total):
        """Copy cursor and indexes. Existing internal nodes are never edited."""
        from copy import copy

        if not 1 <= total <= MAX_STEPS:
            raise ValueError("invalid timeline length")
        result = copy(self)
        result.nodes = self.nodes.copy()
        result.labels = self.labels.copy()
        result.branches = self.branches.copy()
        for step in additional:
            result._step(step)
        return result

    def _add(self, state, previous, parent):
        if self.active is None:
            raise ValueError("create or switch to a branch before recording")
        if len(self.nodes) >= MAX_NODES:
            raise ValueError("snapshot limit reached")
        pin, chunks = store._encode(state, parent)
        self.cost += sum(map(len, chunks))
        if self.cost > MAX_REPLAY:
            raise ValueError("timeline replay budget exceeded")
        self.key = f"@{len(self.nodes) + 1}"
        self.nodes[self.key] = Node(self.key, previous, self.active, pin, parent, state)
        self.branches[self.active] = self.key

    def resolve(self, ref=None):
        if ref is None:
            return self.nodes[self.key]
        if isinstance(ref, str):
            key = self.branches.get(ref, self.labels.get(ref, ref))
            if key in self.nodes:
                return self.nodes[key]
        raise ValueError("unknown snapshot or branch")

    def new_name(self, name):
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_-]{0,39}", name
        ):
            raise ValueError("invalid name")
        if name in self.branches or name in self.labels:
            raise ValueError("name already used")

    def _step(self, step):
        if not isinstance(step, dict) or "op" not in step:
            raise ValueError("invalid timeline operation")
        op = step.get("op")
        if op == "record":
            schema.fields(step, {"op", "update"})
            previous = self.resolve()
            state = store._apply(previous.state, step["update"])
            self._add(state, previous.key, previous.pin)
            if any(
                e["source"].startswith("inherited:")
                for e in step["update"].get("events", [])
            ):
                raise ValueError("reserved inheritance source")
        elif op == "merge":
            schema.fields(step, {"op", "name", "donor", "rows", "at"})
            previous = self.resolve()
            state, _, _ = self.selection(
                step["name"], step["donor"], step["rows"], step["at"]
            )
            self.active = step["name"]
            self._add(state, previous.key, previous.pin)
        elif op == "snapshot":
            schema.fields(step, {"op", "name"})
            self.new_name(step["name"])
            self.labels[step["name"]] = self.key
        elif op == "branch":
            schema.fields(step, {"op", "name", "ref"})
            self.new_name(step["name"])
            self.key = self.resolve(step["ref"]).key
            self.active = step["name"]
            self.branches[step["name"]] = self.key
        elif op == "switch":
            schema.fields(step, {"op", "name"})
            name = step["name"]
            if not isinstance(name, str) or name not in self.branches:
                raise ValueError("unknown branch")
            self.active = name
            self.key = self.branches[name]
        elif op == "rollback":
            schema.fields(step, {"op", "ref"})
            if not isinstance(step["ref"], str):
                raise ValueError("expected snapshot")
            self.active = None
            self.key = self.resolve(step["ref"]).key
        else:
            raise ValueError("invalid timeline operation")

    def lineage(self, node):
        while True:
            yield node.key
            if node.previous is None:
                return
            node = self.nodes[node.previous]

    def common(self, a, b):
        ancestors = set(self.lineage(a))
        return self.nodes[next(k for k in self.lineage(b) if k in ancestors)]

    def selection(self, name, donor, rows, at):
        self.new_name(name)
        schema.timestamp(at)
        schema.sequence(rows)
        if not isinstance(donor, str) or not 1 <= len(rows) <= 16:
            raise ValueError("select a donor and 1 to 16 rows")
        target = self.resolve()
        source = self.resolve(donor)
        original = source.state["events"]
        prev = len(self.common(target, source).state["events"])
        selected = []
        incoming = []
        for row in rows:
            if type(row) is not int or not prev < row <= len(original):
                raise ValueError("use distinct increasing donor rows after the fork")
            prev = row
            event = original[row - 1]
            if at < event["at"] or event["source"].startswith("inherited:"):
                raise ValueError(
                    "cannot backdate or re-import an inherited observation"
                )
            selected.append(event)
            incoming.append(
                dict(
                    event,
                    at=at,
                    source=f"inherited:{source.pin}:{row}",
                    reason=store._line(event).decode().rstrip(),
                )
            )
        state = store._apply(target.state, {"events": incoming})
        return state, selected, incoming
