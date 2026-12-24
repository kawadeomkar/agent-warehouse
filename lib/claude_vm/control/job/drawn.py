"""A base run's drawing carried from a controller's job to its client (docs/architecture/engine/11-control.md §16.11):
the run's declaration, title and host as the first event, each line its run said on standard output or error as an
event, the run's own events between them; the client draws them with runs/live.py's view as the run is drawn at a
computer, and collects each save a SAVED event names."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from claude_vm.runs.stages import Declared, Stage, Step

DECLARED: Final = "run.declared"
SAID: Final = "run.said"
SAVED: Final = "job.saved"
UNSTARTED: Final = "job.unstarted"  # §16.11
STREAMS: Final = ("stdout", "stderr")


@dataclass(frozen=True)
class Drawing:
    """What a client's view of a job's run is made of: the run's declaration, its title, the host its header names
    ("" for none), whether it is a check, and when the run began, as its record says (None where it says nothing)."""

    declared: Declared
    title: str
    host: str = ""
    check: bool = False
    started: float | None = None


def data(drawing: Drawing) -> dict[str, object]:
    """drawing as the data of a DECLARED event."""
    stages = [
        {
            "key": stage.key,
            "label": stage.label,
            "steps": [{"key": step.key, "label": step.label} for step in stage.steps],
            "each_machine": stage.each_machine,
            "quiet": stage.quiet,
        }
        for stage in drawing.declared.stages
    ]
    return {
        "verb": drawing.declared.title,
        "stages": stages,
        "title": drawing.title,
        "host": drawing.host,
        "check": drawing.check,
        "started": drawing.started,
    }


def read(given: Mapping[str, object]) -> Drawing | None:
    """The Drawing a DECLARED event's data gives; None where it is not one, which the client then draws as lines."""
    verb, title, host, check, stages = (given.get(name) for name in ("verb", "title", "host", "check", "stages"))
    if not (isinstance(title, str) and isinstance(host, str) and type(check) is bool and isinstance(stages, list)):
        return None
    started = given.get("started")
    began = float(started) if isinstance(started, (int, float)) and not isinstance(started, bool) else None
    try:
        made = tuple(_stage(stage) for stage in stages)
        return Drawing(Declared(str(verb), made), title, host, check, began)
    except (TypeError, ValueError, KeyError):
        return None


def _stage(given: object) -> Stage:
    if not isinstance(given, dict) or not isinstance(given.get("steps"), list):
        raise TypeError("a stage is an object with its steps")
    steps = tuple(Step(step["key"], step["label"]) for step in given["steps"])
    each, quiet = given.get("each_machine"), given.get("quiet")
    if type(each) is not bool or type(quiet) is not bool:
        raise TypeError("a stage says whether it is each machine's and quiet")
    return Stage(given["key"], given["label"], steps, each_machine=each, quiet=quiet)
