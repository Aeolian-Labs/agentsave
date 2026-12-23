"""Scratch-only study. No AgentSave API. Use only the disposable main branch.

Inputs are the independently held revision AND index pin emitted by this
experiment on that branch. Neither a path nor a self-reported hash is a pin.
"""

from agentsave import schema, store
from agentsave import segments as seg

# Cache holds metadata, not original observations. Keep a separate fixture cap.
LIMIT = 3 * schema.MAX_BODY


def _checked(folder, pin, suffix, limit):
    schema.digest(pin)
    raw = seg._read(folder / (pin + suffix), limit)
    if store._digest(raw) != pin:
        raise ValueError("damaged index or segment")
    return raw


def _write(cache, data, suffix):
    if len(data) > LIMIT:
        raise ValueError("oversize index")
    key = seg._blob(cache, data, suffix)
    _checked(cache, key, suffix, len(data))
    return key


def _directory(cache, rev, count, pins):
    return _write(cache, store._line(["main", rev, count, pins]), ".lidx")


def _widths(count):
    # 13 snapshots occupy ranges of 8, 4 and 1. One line per snapshot.
    if type(count) is not int or not 1 <= count <= seg.MAX_NODES:
        raise ValueError("snapshot limit reached")
    while count:
        width = 1 << (count.bit_length() - 1)
        yield width
        count -= width


def _entry(rev, checkpoint, size, context, entries, events):
    rows = [[*info, item["value"]] for info, item in zip(entries, events, strict=True)]
    return store._line([rev, checkpoint, size, context, rows])


def _base(root, cache, expected):
    schema.digest(expected)
    if root == cache or root in cache.parents or cache in root.parents:
        raise ValueError("separate the scratch index")
    if seg._current(root, "main") != expected:
        raise ValueError("stale main")


def _build(root, cache, expected):
    root, cache = seg._path(root), seg._path(cache)
    with seg._lock(root):
        _base(root, cache, expected)
        chain, _ = seg._chain(root, expected)
        state, _, chunks, _ = seg._materialize(root, chain)
        index = schema.decode(chunks[1])["index"]
        entries = []
        start = 0
        for rev, node in chain:
            end = start + len(node["rows"])
            entries.append(
                _entry(
                    rev,
                    node["checkpoint"],
                    len(store._line(node)),
                    node["context"],
                    index[start:end],
                    state["events"][start:end],
                )
            )
            start = end
        if sum(map(len, entries)) > LIMIT:
            raise ValueError("oversize index")
        pins = []
        start = 0
        for width in _widths(len(chain)):
            pins.append(
                _write(cache, b"".join(entries[start : start + width]), ".block")
            )
            start += width
        return _directory(cache, expected, len(chain), pins)


def _load(cache, expected, pin):
    raw = _checked(cache, pin, ".lidx", 1024)
    name, rev, count, pins = schema.decode(raw)
    if name != "main" or rev != expected:
        raise ValueError("wrong index scope")
    blocks, entries = [], []
    left = LIMIT
    for width, key in zip(_widths(count), pins, strict=True):
        data = _checked(cache, key, ".block", left)
        lines = data.splitlines(keepends=True)
        if len(lines) != width:
            raise ValueError("wrong index range")
        entries.extend(map(schema.decode, lines))
        blocks.append(data)
        left -= len(data)
    if entries[-1][0] != expected:
        raise ValueError("wrong index tip")
    return pins, blocks, entries, left


def _old_bytes(root, entries):
    # A verified index says what bytes belonged here. Check they are still here.
    for rev, _, length, _, rows in entries:
        _checked(root, rev, ".node", length)
        for _, _, size, key, _ in rows:
            _checked(root, key, ".row", size)


def _step(root, cache, expected, pin, update):
    """Strict experiment. Only the benchmark removes the old-byte check."""
    root, cache = seg._path(root), seg._path(cache)
    with seg._lock(root) as fd:
        _base(root, cache, expected)
        pins, blocks, entries, left = _load(cache, expected, pin)
        count = len(entries) + 1
        keep = len(list(_widths(count))) - 1
        _old_bytes(root, entries)
        context, summary, index = {}, {}, []
        total = size = 0
        for _, _, length, fields, rows in entries:
            size += length
            context.update(fields)
            for at, topic, n, key, value in rows:
                index.append([at, topic, n, key])
                summary[topic] = value
                total += n
        events = store._additions(update)
        fields = {k: v for k, v in update.items() if k != "events"}
        context.update(fields)
        schema.context(context)
        start = len(index)
        added, _ = store._extend_index(index, summary, total, events)
        checkpoint, _ = store._manifest(context, entries[-1][1], index, summary)
        node = seg._node(expected, checkpoint, update, added, size)
        rev = store._digest(node)
        line = _entry(rev, checkpoint, len(node), fields, index[start:], events)
        if len(line) > left:
            raise ValueError("oversize index")
        seg._stage(root, node, added)
        _checked(root, rev, ".node", len(node))
        for row in added:
            _checked(root, store._digest(row), ".row", len(row))
        # Carry the trailing ranges only. Earlier blocks remain immutable.
        merged = b"".join([*blocks[keep:], line])
        block = _write(cache, merged, ".block")
        receipt = _directory(cache, rev, count, pins[:keep] + [block])
        seg._advance(seg._head(root, "main"), rev, fd)
        return rev, checkpoint, receipt
