"""Command-line interface, returning JSON on success."""

import argparse
import json
import sys

from . import __version__, fork, handoff, recall, restore, save, schema, verify
from .demo import demonstrate
from .host import DEFAULT_BUDGET


def main():
    parser = argparse.ArgumentParser(
        prog="agentsave", description="Local agent checkpoints"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="try two synthetic histories in temporary files")
    experiment = commands.add_parser(
        "host-demo", help="trace synthetic packets in fresh offline receivers"
    )
    experiment.add_argument(
        "--trace",
        action="store_true",
        help="show exact synthetic inputs, answers and receipts",
    )
    create = commands.add_parser(
        "save", help="create a new checkpoint from JSON on stdin"
    )
    create.add_argument("file")
    load = commands.add_parser(
        "restore", help="verify all events and emit saved context"
    )
    load.add_argument("file")
    load.add_argument("--full", action="store_true", help="also emit original events")
    query = commands.add_parser(
        "recall", help="look up the latest value matching a question"
    )
    packet = commands.add_parser(
        "handoff",
        help="emit just the bounded UTF-8 receiver packet",
        allow_abbrev=False,
    )
    for lookup in (query, packet):
        lookup.add_argument("file")
        lookup.add_argument("topic")
        lookup.add_argument(
            "--evidence",
            action="store_true",
            help="request the original observation even without filters",
        )
        lookup.add_argument("--source", help="only consider events from this source")
        lookup.add_argument(
            "--as-of", help="include only observations through this UTC timestamp"
        )
    packet.add_argument(
        "--expected", required=True, help="externally retained checkpoint ID"
    )
    packet.add_argument(
        "--budget",
        type=int,
        default=DEFAULT_BUDGET,
        help=f"UTF-8 bytes including LF (default {DEFAULT_BUDGET})",
    )
    packet.add_argument(
        "--with-context",
        action="store_true",
        help="verify archive and add current identity, notes and tasks (no filters)",
    )
    check = commands.add_parser(
        "verify", help="check the whole archive without printing memories"
    )
    check.add_argument("file")
    branch = commands.add_parser(
        "fork", help="append a JSON update from stdin to a new child"
    )
    branch.add_argument("parent")
    branch.add_argument("file")
    for command in (load, query, check, branch):
        command.add_argument(
            "--expected", help="require this externally retained checkpoint ID"
        )
    from . import core, timeline_cli

    timeline_cli.register(commands)
    core.register(commands)
    args = parser.parse_args()
    try:
        result = dispatch(args)
    except FileExistsError:
        parser.error("destination already exists; choose a new file")
    except FileNotFoundError:
        parser.error("checkpoint or directory not found")
    except OSError:
        if args.command in ("timeline", "timeline-demo"):
            parser.error(
                "storage error; inspect timeline status and destination before retrying"
            )
        parser.error("storage error; check the destination with verify before retrying")
    except ValueError as exc:
        parser.error(str(exc))
    if isinstance(result, bytes):
        sys.stdout.buffer.write(result)
    else:
        print(json.dumps(result, indent=2, sort_keys=True))


def dispatch(args):
    if args.command == "core":
        from . import core

        return core.dispatch(args)
    if args.command in ("timeline", "timeline-demo"):
        from . import timeline_cli

        return timeline_cli.dispatch(args)
    if args.command == "host-demo":
        from .host_demo import demonstrate_host

        return demonstrate_host(trace=args.trace)
    if args.command == "demo":
        return demonstrate()
    if args.command == "save":
        return {
            "id": save(
                args.file, schema.decode(sys.stdin.buffer.read(schema.MAX_BODY + 1))
            )
        }
    if args.command == "fork":
        return {
            "id": fork(
                args.parent,
                args.file,
                schema.decode(sys.stdin.buffer.read(schema.MAX_BODY + 1)),
                expected=args.expected,
            )
        }
    if args.command == "handoff":
        return handoff(
            args.file,
            args.topic,
            source=args.source,
            as_of=args.as_of,
            budget=args.budget,
            with_context=args.with_context,
            expected=args.expected,
            evidence=args.evidence,
        ).payload
    if args.command == "recall":
        return recall(
            args.file,
            args.topic,
            source=args.source,
            as_of=args.as_of,
            evidence=args.evidence,
            expected=args.expected,
        )
    if args.command == "verify":
        return verify(args.file, expected=args.expected)
    return restore(args.file, full=args.full, expected=args.expected)


if __name__ == "__main__":
    main()
