"""Synthetic-only individual appends to original pages; no loose fallback or GC."""

import copy
import os
import zlib

from agentsave import lineage, pages, schema, segments, store


def _stage(root, node, rows, tail, level):
    # The page name commits to the newest node, not to the grouping or codec.
    revision = store._digest(node)
    path = pages._page(root, revision)
    body = b"".join([node, *rows, *tail])
    wire = pages.MAGIC + zlib.compress(body, level)
    if len(body) > pages.LIMIT or len(wire) > pages.WIRE_LIMIT:
        raise ValueError("oversize page")
    try:
        store._publish(path, [wire])
    except FileExistsError:
        pass  # A prior interrupted write may have staged exactly this page.
    if pages._inflate(path, len(body)) != body:
        raise ValueError("page conflict")
    return revision


def _create(path, state, *, level=-1):
    root = segments._path(path)
    state = copy.deepcopy(state)
    pin, chunks = store._encode(state, None)
    node = segments._node(None, pin, state, chunks[2:], 0)
    root.mkdir(mode=0o700)
    with segments._lock(root):
        rev = _stage(root, node, chunks[2:], [], level)
        store._publish(segments._head(root, "main"), [store._line(rev)])
    fd = os.open(root.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return rev, pin


def _rollover(chain, reader, width):
    # The validator checked canonical nodes and every row occurrence. Reuse
    # exactly the last width-1 groups, newest first, only on the closing step.
    groups, remainder = divmod(len(chain), width)
    if [len(block[3]) for block in reader.blocks] != [1] * remainder + [width] * groups:
        raise ValueError("unexpected page layout")
    tail = []
    if remainder + 1 == width:
        for _, node in reversed(chain[groups * width :]):
            tail.append(store._line(node))
            tail.extend(reader.rows[pin] for pin in node["rows"])
    return tail


def _record(path, update, *, expected, width: object = pages.WIDTH, level=-1):
    if type(width) is not int or not 1 <= width <= pages.WIDTH:
        raise ValueError("invalid width")
    root = segments._path(path)
    schema.digest(expected)
    with segments._lock(root) as fd:
        if segments._current(root, "main") != expected:
            raise ValueError("stale head")
        reader = lineage._Directory(root)
        chain, size = segments._chain(root, expected, reader=reader.node)
        if reader.page.tell() != reader.size:
            raise ValueError("trailing page data")
        if len(chain) >= segments.MAX_NODES:
            raise ValueError("snapshot limit reached")
        base, _, _, _ = segments._materialize(root, chain, reader=reader.row)
        tail = _rollover(chain, reader, width)
        delta = copy.deepcopy(update)
        state = store._apply(base, delta)
        pin, chunks = store._encode(state, chain[-1][1]["checkpoint"])
        rows = chunks[2 + len(base["events"]) :]
        node = segments._node(expected, pin, delta, rows, size)
        rev = _stage(root, node, rows, tail, level)
        segments._advance(segments._head(root, "main"), rev, fd)
        return rev, pin
