"""Synthetic histories with one current answer and two different reasons to revise."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .store import fork, recall, restore, save


def _event(hour, topic, value, source, reason):
    return {
        "at": f"2040-05-03T{hour:02}:00:00Z",
        "topic": topic,
        "value": value,
        "source": source,
        "reason": reason,
    }


def demonstrate():
    """Create two independent children, then ask a source-specific question."""
    with TemporaryDirectory(prefix="agentsave-demo-") as folder:
        parent = Path(folder) / "start.asav"
        pin = save(
            parent,
            {
                "identity": "Harbor guide",
                "working": "Plan a crossing",
                "tasks": ["Confirm departure"],
                "events": [_event(8, "weather", "clear", "buoy", "Morning report")],
            },
        )
        branches = [
            ("ferry", "The ferry crew confirmed boarding."),
            ("rail", "The station confirmed the train is running."),
        ]
        children = []
        for name, reason in branches:
            path = Path(folder) / f"{name}.asav"
            events = [
                _event(9, "route", name, "field", reason),
                _event(10, "tide", "high", "buoy", "Harbor gauge"),
                _event(11, "route", "bridge", "forecast", "Reopening predicted."),
            ]
            children.append(
                (path, fork(parent, path, {"events": events}, expected=pin))
            )

        contexts, answers, matches = [], [], []
        for path, child in children:
            context = restore(path, expected=child)
            context.pop("id")  # Different files, identical working context.
            contexts.append(context)
            result = recall(path, "route", source="field", expected=child)
            history = restore(path, expected=child, full=True)["events"]
            replay = [
                e for e in history if e["topic"] == "route" and e["source"] == "field"
            ][-1]
            matches.append(
                result["evidence"] == replay and result["value"] == replay["value"]
            )
            answers.append(
                {
                    "route": result["value"],
                    "reason": result["evidence"]["reason"],
                    "rows_read": result["rows_read"],
                    "total_rows": len(history),
                }
            )
        return {
            "same_restored_context": contexts[0] == contexts[1],
            "current_route": contexts[0]["summary"]["route"],
            "revised_question": "Which route did the last field report recommend?",
            "field_only": answers,
            "agrees_with_full_replay": all(matches),
        }
