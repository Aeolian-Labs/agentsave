"""Timeline commands. All selection metadata stays on the host."""

import sys

from . import Timeline, schema
from .host import DEFAULT_BUDGET


def register(commands):
    demo = commands.add_parser(
        "timeline-demo",
        help="branch, reconsider, switch back and recover a synthetic journal",
        allow_abbrev=False,
    )
    demo.add_argument(
        "--keep", metavar="FILE", help="publish the finished example at a new path"
    )
    parser = commands.add_parser(
        "timeline", help="manage named snapshots and branches", allow_abbrev=False
    )
    actions = parser.add_subparsers(dest="action", required=True)

    def action(op, help_text, *, write=False):
        p = actions.add_parser(
            op, help=help_text, description=help_text, allow_abbrev=False
        )
        p.add_argument("file", help="local timeline path (.atime)")
        if op not in ("init", "import"):
            p.add_argument(
                "--revision",
                required=write,
                help="expected timeline revision, including branch selection",
            )
        return p

    action("init", "create from save JSON on stdin")
    imp = action("import", "start from an existing verified checkpoint")
    imp.add_argument("source")
    imp.add_argument("--expected", required=True)
    action("status", "verify the timeline and list names and active revision")
    action("log", "list all checkpoints in creation order")
    load = action("restore", "inspect a checkpoint without switching")
    load.add_argument("ref", nargs="?")
    load.add_argument("--expected")
    load.add_argument("--full", action="store_true")
    action(
        "record", "append a trusted JSON update from stdin and checkpoint", write=True
    )
    action(
        "snapshot", "give the selected checkpoint a permanent name", write=True
    ).add_argument("name")
    branch = action("branch", "create a new branch and select it", write=True)
    branch.add_argument("name")
    branch.add_argument("ref", nargs="?")
    action(
        "rollback", "select a snapshot without moving any branch", write=True
    ).add_argument("ref")
    action("switch", "resume a branch at its tip", write=True).add_argument("name")
    diff = action("diff", "compare context and ordered observations")
    diff.add_argument("left")
    diff.add_argument("right")
    exp = action("export", "publish an independent .asav file")
    exp.add_argument("destination")
    exp.add_argument("ref", nargs="?")
    view = action("explore", "create a private, read-only HTML map of all branches")
    view.add_argument("destination")
    view.add_argument("--compare", nargs=2, metavar=("LEFT", "RIGHT"))
    action(
        "backup", "save and verify a separate recovery copy", write=True
    ).add_argument("destination")
    action(
        "recover", "rebuild a NEW timeline file from a pinned backup", write=True
    ).add_argument("backup")
    for op, desc in [
        ("preview", "emit the exact inheritance draft for review"),
        ("merge", "apply a reviewed selection on a new branch"),
    ]:
        p = action(op, desc, write=op == "merge")
        p.add_argument("name")
        p.add_argument("donor")
        p.add_argument("rows", type=int, nargs="+", help="1-based event positions")
        p.add_argument("--at", required=True, help="UTC time of inheritance")
        if op == "merge":
            p.add_argument(
                "--approved",
                required=True,
                help="SHA-256 of the reviewed preview including LF",
            )
    packet = action("handoff", "emit a bounded packet from the selected snapshot")
    packet.add_argument("topic")
    packet.add_argument("--expected", required=True)
    packet.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    packet.add_argument("--source")
    packet.add_argument("--as-of")
    packet.add_argument("--evidence", action="store_true")
    packet.add_argument("--with-context", action="store_true")


def dispatch(a):
    if a.command == "timeline-demo":
        from .timeline_demo import demonstrate_timeline

        return demonstrate_timeline(a.keep)
    op = a.action
    if op == "init":
        return Timeline.create(
            a.file, schema.decode(sys.stdin.buffer.read(schema.MAX_BODY + 1))
        ).status()
    if op == "import":
        return Timeline.import_save(a.file, a.source, expected=a.expected).status()
    if op == "recover":
        return Timeline.recover(a.backup, a.file, expected=a.revision).status()
    t = Timeline.open(a.file, expected=a.revision)
    if op == "status":
        return t.status()
    if op == "log":
        return t.log()
    if op == "record":
        return t.record(
            schema.decode(sys.stdin.buffer.read(schema.MAX_BODY + 1))
        ).status()
    if op == "restore":
        return t.restore(a.ref, full=a.full, expected=a.expected)
    if op == "snapshot":
        return t.snapshot(a.name).status()
    if op == "branch":
        return t.branch(a.name, a.ref).status()
    if op == "rollback":
        return t.rollback(a.ref).status()
    if op == "switch":
        return t.switch(a.name).status()
    if op == "diff":
        return t.diff(a.left, a.right)
    if op == "export":
        return {"id": t.export(a.destination, a.ref)}
    if op == "explore":
        return t.explore(a.destination, compare=a.compare)
    if op == "backup":
        return {"revision": t.backup(a.destination)}
    if op == "preview":
        return t.preview(a.name, a.donor, a.rows, a.at)
    if op == "merge":
        return t.merge(a.name, a.donor, a.rows, a.at, approved=a.approved).status()
    if op == "handoff":
        return t.handoff(
            a.topic,
            source=a.source,
            as_of=a.as_of,
            with_context=a.with_context,
            evidence=a.evidence,
            expected=a.expected,
            budget=a.budget,
        ).payload
    raise ValueError("unknown timeline operation")
