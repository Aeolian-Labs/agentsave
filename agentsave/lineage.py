"""Read one explicit observation family, never a replacement for full restore."""

import io
from bisect import bisect_right

from . import pages, recovery, schema, store
from ._graph import MAX_NODES
from .segments import _current, _lock, _path, _read


class _Directory(pages._Pages):
    """Observe the actual group boundaries during the normal full validation."""

    def __init__(self, root):
        super().__init__(root)
        self.blocks = []

    def node(self, path, limit):
        before = self.count
        raw = super().node(path, limit)
        if self.nodes == 1:
            digest = store._digest(self.page.getbuffer())
            self.blocks.append([path.stem, self.size, digest, []])
        self.blocks[-1][3].append(self.count - before)
        return raw


def build(root, name, destination, *, expected):
    """Index a verified packed snapshot in a new file. Retain the returned pin."""
    root, dest = _path(root), _path(destination)
    if dest.is_relative_to(root):
        raise ValueError("keep index outside the store")
    with _lock(root):
        reader = _Directory(root)
        tip = pages._open(root, name, expected, reader)
        data = store._line(
            {
                "format": "AgentLinks/1",
                "branch": name,
                "revision": expected,
                "blocks": reader.blocks,
                "links": recovery._corrections(tip._state["events"]),
            }
        )
        if len(data) > schema.MAX_HEADER:
            raise ValueError("oversize index")
        store._publish(dest, [data])
        return store._digest(data)


def _count(blocks):
    schema.sequence(blocks)
    size = nodes = total = 0
    for revision, length, digest, counts in blocks:
        schema.digest(revision)
        schema.digest(digest)
        schema.sequence(counts)
        if type(length) is not int or length < 1 or not 1 <= len(counts) <= pages.WIDTH:
            raise ValueError("invalid page range")
        size += length
        nodes += len(counts)
        for count in counts:
            if type(count) is not int or count < 0:
                raise ValueError("invalid page count")
            total += count
    if not 1 <= nodes <= MAX_NODES or size > pages.LIMIT or total > schema.MAX_EVENTS:
        raise ValueError("invalid index size")
    return total


def _family(links, row, total):
    if type(row) is not int or not 1 <= row <= total:
        raise ValueError("row unavailable")
    schema.sequence(links)
    origins = {}
    last = 0
    for parent, edit in links:
        if (
            type(parent) is not int
            or type(edit) is not int
            or not 1 <= parent < edit <= total
            or edit <= last
        ):
            raise ValueError("invalid link order")
        origins[edit] = origins.get(parent, parent)
        last = edit
    first = origins.get(row, row)
    return {first} | {k for k, v in origins.items() if v == first}


def _collect(root, blocks, end, wanted):
    # Physical order is newest node first, but rows within a node are forward.
    found = {}
    order = sorted(wanted)
    for revision, size, digest, counts in blocks:
        start = end - sum(counts)
        i = bisect_right(order, start)
        if i == len(order) or order[i] > end:
            end = start
            continue
        raw = pages._inflate(pages._page(root, revision), size)
        if len(raw) != size or store._digest(raw) != digest:
            raise ValueError("changed page")
        stream = io.BytesIO(raw)
        for count in counts:
            stream.readline()  # node header in the verified page
            for k in range(end - count + 1, end + 1):
                line = stream.readline(schema.MAX_ROW + 1)
                if k in wanted:
                    item = schema.decode(line)
                    schema.event(item)
                    found[k] = item
            end -= count
        if stream.tell() != size:
            raise ValueError("wrong page layout")
    if found.keys() != wanted:
        raise ValueError("incomplete family")
    return [{"row": k, "event": found[k]} for k in order]


def trace(root, name, index, *, expected, index_pin, row):
    """Return the whole linked family under the host's two independently kept pins."""
    root = _path(root)
    schema.digest(expected)
    schema.digest(index_pin)
    if _current(root, name) != expected:
        raise ValueError("stale head")
    data = _read(_path(index), schema.MAX_HEADER)
    if store._digest(data) != index_pin:
        raise ValueError("wrong index pin")
    catalog = schema.decode(data)
    schema.fields(catalog, {"format", "branch", "revision", "blocks", "links"})
    if (
        catalog["format"] != "AgentLinks/1"
        or catalog["branch"] != name
        or catalog["revision"] != expected
    ):
        raise ValueError("wrong index scope")
    blocks = catalog["blocks"]
    total = _count(blocks)
    wanted = _family(catalog["links"], row, total)
    return {
        "archive": "not_checked",
        "branch": name,
        "revision": expected,
        "origin": min(wanted),
        "latest": max(wanted),
        "history": _collect(root, blocks, total, wanted),
    }
