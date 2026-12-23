"""Explicit immutable, compressed copies of verified segment groups."""

import io
import zlib

from . import schema, store
from .segments import Segments, _chain, _current, _lock, _materialize, _path, _read

WIDTH = 16
MAGIC = b"AgentPages/1\n"
LIMIT = 2 * schema.MAX_BODY
WIRE_LIMIT = LIMIT + schema.MAX_HEADER


def _page(root, rev):
    schema.digest(rev)
    return root / (rev + ".apage")


def pack(root, name, *, expected):
    """Seal a branch at an explicit boundary. Return number of files added."""
    root = _path(root)
    schema.digest(expected)
    with _lock(root):
        if _current(root, name) != expected:
            raise ValueError("stale head")
        chain, _ = _chain(root, expected)
        state, _, _, _ = _materialize(root, chain)
        events = iter(state["events"])
        added = 0
        for start in range(0, len(chain), WIDTH):
            block = chain[start : start + WIDTH]
            groups = []
            for _, node in block:
                groups.append(
                    store._line(node)
                    + b"".join(store._line(next(events)) for _ in node["rows"])
                )
            raw = b"".join(reversed(groups))
            path = _page(root, block[-1][0])
            wire = MAGIC + zlib.compress(raw)
            try:
                store._publish(path, [wire])
            except FileExistsError:
                if _inflate(path, len(raw)) != raw:
                    raise ValueError("page conflict") from None
            else:
                added += 1
        return added


def _inflate(path, limit):
    raw = _read(path, WIRE_LIMIT)
    if not raw.startswith(MAGIC):
        raise ValueError("unknown page")
    z = zlib.decompressobj()
    try:
        data = z.decompress(raw[len(MAGIC) :], limit + 1)
    except zlib.error:
        raise ValueError("damaged page") from None
    if len(data) > limit or not z.eof or z.unused_data or not data.endswith(b"\n"):
        raise ValueError("incomplete or oversize page")
    return data


class _Pages:
    """Feed the original validator, in its normal tip-to-root order."""

    def __init__(self, root):
        self.root = root
        self.rows = {}
        self.page = io.BytesIO()
        self.left = LIMIT
        self.nodes = 0
        self.count = 0
        self.size = 0

    def node(self, path, limit):
        if self.page.tell() == self.size:
            body = _inflate(_page(self.root, path.stem), self.left)
            self.size = len(body)
            self.left -= self.size
            self.page = io.BytesIO(body)
            self.nodes = 0
        self.nodes += 1
        raw = self.page.readline(limit + 1)
        if self.nodes > WIDTH or len(raw) > limit or store._digest(raw) != path.stem:
            raise ValueError("invalid page node")
        node = schema.decode(raw)
        schema.fields(node, {"format", "previous", "checkpoint", "context", "rows"})
        rows = node["rows"]
        schema.sequence(rows)
        self.count += len(rows)
        if self.count > schema.MAX_EVENTS:
            raise ValueError("too many rows")
        for pin in rows:
            schema.digest(pin)
            row = self.page.readline(schema.MAX_ROW + 1)
            if len(row) > schema.MAX_ROW or store._digest(row) != pin:
                raise ValueError("wrong page row")
            self.rows[pin] = row
        return raw

    def row(self, path, limit):
        return self.rows[path.stem]


def open_packed(root, name, *, expected):
    """Read from pages only, including evidence. Never silently repair or fallback."""
    root = _path(root)
    return _open(root, name, expected, _Pages(root))


def _open(root, name, expected, pages):
    schema.digest(expected)
    if _current(root, name) != expected:
        raise ValueError("stale head")
    chain, _ = _chain(root, expected, reader=pages.node)
    if pages.page.tell() != pages.size:
        raise ValueError("trailing page data")
    state, parent, _, _ = _materialize(root, chain, reader=pages.row)
    return Segments(root, name, expected, chain[-1][1]["checkpoint"], parent, state)
