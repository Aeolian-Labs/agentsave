"""AgentSave: local, declarative checkpoints for external agent state."""

__version__ = "1.5.0"

from . import core, evidence, extract, hermes, life
from .host import accept, handoff, propose
from .recorder import Recorder
from .segments import Segments
from .slot import Slot, chapters
from .store import fork, recall, restore, save, verify
from .timeline import Timeline

__all__ = [
    "Recorder",
    "Segments",
    "Slot",
    "Timeline",
    "__version__",
    "accept",
    "chapters",
    "core",
    "evidence",
    "extract",
    "fork",
    "handoff",
    "hermes",
    "life",
    "propose",
    "recall",
    "restore",
    "save",
    "verify",
]
