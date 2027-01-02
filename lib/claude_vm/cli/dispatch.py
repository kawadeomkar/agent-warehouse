"""A verb handed to its handler, or refused before any of its words reach one (docs/architecture/engine/3-cli.md §16.3).

`dispatch` calls the handler the verb's row names (`module:function` under claude_vm, imported only when that verb
runs, so a refusal or another verb never loads it), or where a flag `BY_FLAG` names was given, that flag's (init
--import --take-over's, control/take_over.py), else where an option `BY_OPTION` names was given at all, that option's
(init --export's, fleet/export.py; init --import's, engine/init_import.py; init --rekey's, engine/rekey.py), refused
where it was given empty, with the run's own words first and then the verb's values as keyword arguments, and returns
the exit status it returns. Before that, in this order:

- A Python that is no virtualenv's is refused, naming PYTHON, for every verb: the project runs only from a virtualenv,
  never a system-wide install, as tools/env-run says, and the launcher runs whatever PYTHON names. Told by sys.prefix,
  in this process, at no second start of a Python.
- An environment that lacks the packages the engine needs is refused, naming aw install, for every verb but install,
  which makes it, and help, which reads the table alone. The launcher at the checkout's top makes the checkout's own
  environment by itself on first use, and never installs into a virtualenv of the person's own unasked.
- A verb whose row has no handler yet says it is not built, and the card that builds it.
- A verb whose run is a job (the row's `changes`) is refused where the fleet's files do not exist, naming aw init, but
  for the two that come before any fleet, init and install; and it, and a run of a verb that is no job but writes the
  fleet's files or a job's (words.py's `writes`: settings, vault, host and cancel), says on standard error which fleet
  it drives where fleet/paths.py's variable or a fleet_home line chose one that is not the checkout's own or the
  installed program's (paths.own), but in a detached run, whose starter said it.
- Every verb but help, which reads the table alone, is refused where the fleet's record (fleet/record.py) numbers a
  store above what this program reads, or cannot be read, in its one sentence; then, where no store is above, a record
  lower than this program's numbers is raised to them (record.raised): a newer program's first run, a read among them,
  locks every older form out of the fleet. A raise that cannot be written refuses the verb, naming fleet.json, never
  goes on without it: the run would write under the older numbers. install neither checks nor raises: it is the way
  to a newer program and back from a bad upgrade, which _Steps.formats holds against the record as it stands.
- Where the record then names a controller, every verb but those AT_THE_COMPUTER is asked of it: CLIENT's function
  (control/client/remote.py), loaded by name as a verb's handler is, is handed the home, the record, the run's words
  and the values, and no handler of the verb's own runs here (§16.11).

Then a run --detach asks for is started detached, the same program in a session of its own (runs/detached.py's
start), which this process waits for only until it says it is under way, and the handler is never called here; and in
that run, which --detached-run marks, runs/detached.py's begin is called before its handler.

Each command a sentence here names is the printer's (schema/printer.py), the program as it was started.

Standard library only, the printer of a command, fleet/paths.py, imported only to look for a fleet, which reads at
most two client.yml files, fleet/record.py, which reads fleet.json and writes it where it raises it, under
runs/locks.py's short lock, and runs/detached.py, imported only for a run --detach or --detached-run names.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from claude_vm.cli.before import RunWords
from claude_vm.cli.parse import Refused
from claude_vm.schema import check as checks
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line, Verb, writes

if TYPE_CHECKING:
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord

# The changing verbs that run before there is a fleet, each with why.
BEFORE_A_FLEET = {
    "init": "it makes the fleet's files",
    "install": "it makes the checkout's Python environment, which comes before any fleet",
}
# A Python that is no virtualenv's, said with its path: the PYTHON a person set is the one way the launcher runs one.
NO_VIRTUALENV = (
    "error: {python} is no virtualenv's Python, and aw runs only from a virtualenv, never a system-wide install: set"
    " PYTHON to a virtualenv's python, or leave it unset and aw makes this checkout's own"
)
# The top-level modules of the packages the engine needs, which an environment lacks before aw install has run there.
NEEDS = ("ansible", "pyrage", "certifi", "pycdlib")
# The verbs that run in an environment that lacks them, each with why.
WITHOUT_PACKAGES = {
    "install": "it puts them there",
    "help": "it prints the table, which is the standard library's",
}
# §16.3
BY_OPTION = {
    ("init", "export"): "fleet.export:export",
    ("init", "import_"): "engine.init_import:init_import",
    ("init", "rekey"): "engine.rekey:rekey",
}
# §16.12
BY_FLAG = {("init", "take_over"): "control.take_over:take_over"}
EMPTY = "error: {line} takes a value, and an empty one names nothing: nothing is run"
# §16.11
CLIENT = "control.client.remote:client"
# §16.11
AT_THE_COMPUTER = {
    "init": "it makes the fleet and its hosts, in the command's own process at a computer in both modes",
    "install": "it is the client's own half of an upgrade",
    "release": "the person's computer releases a listed machine itself, then tells the controller (card L44)",
}
# §16.9
NO_FLEET = {"help": "it reads the table alone"}
# §16.9
PAST_THE_RECORD = {
    "install": "it is the way to a newer program and back from a bad upgrade: going back is held by _Steps.formats"
    " against the record as it stands, never one its own run raised",
}


def by_option(verb: Verb, values: Mapping[str, object]) -> str | None:
    """The handler BY_FLAG names for a flag of verb's given, else BY_OPTION's for an option of verb's given at all, even
    empty; None where none is given. Refused where it is given empty, so that no empty value ever runs the verb's own
    handler in its stead, nor a BY_FLAG flag's beside it (review 726's L1)."""
    for name, field in BY_OPTION:
        if name == verb.name and values.get(field) == "":
            raise Refused(printer.said(EMPTY, {"line": Line(verb.name, {field: PLACEHOLDER})}))
    for (name, field), handler in BY_FLAG.items():
        if name == verb.name and values.get(field) is True:
            return handler
    for (name, field), handler in BY_OPTION.items():
        if name == verb.name and values.get(field) is not None:
            return handler
    return None


def in_a_virtualenv() -> bool:
    """Whether this interpreter is a virtualenv's, as tools/env-run tells one: its prefix is not its base's."""
    return sys.prefix != sys.base_prefix


def first_install(verb: Verb, values: Mapping[str, object]) -> bool:
    """Whether this is a first install, install --from, which runs on the standard library alone: on uv's own Python
    where the checkout has no environment (§16.3)."""
    return verb.name == "install" and values.get("from_") is not None


def lacking(needs: tuple[str, ...] = NEEDS) -> list[str]:
    """The modules of needs this interpreter's environment cannot import: found by their spec, never imported."""
    return [name for name in needs if importlib.util.find_spec(name) is None]


def _load(handler: str) -> Callable[..., int | None]:
    """The function a row names as module:function under claude_vm, imported now."""
    module, function = handler.split(":")
    return getattr(importlib.import_module(f"claude_vm.{module}"), function)  # noqa: TID251


def not_built(verb: Verb) -> str:
    """The sentence of a verb no card has built yet, which says none of the words given."""
    return f"error: {checks.command(verb.name)} is not built yet (card {verb.card} builds it)"  # noqa: TID251


# The program's path as main was handed it (started_from), which a run --detach starts again.
_STARTED_FROM: str | None = None


def _home(program_root: Path, environ: Mapping[str, str]) -> Home:
    """The fleet's home the program drives (paths.home), its refusal said as the dispatch's."""
    from claude_vm.fleet import paths

    try:
        return paths.home(program_root, environ)
    except paths.Refused as refused:
        raise Refused(f"error: {refused}") from None


def _fleet(
    home: Home, program_root: Path, verb: Verb, environ: Mapping[str, str], err: TextIO, *, say: bool = True
) -> None:
    """Refuse a job's verb with no fleet to drive; say which fleet a job or a write drives where the variable or a
    pointer chose one that is not the program's own home (paths.own), unless told not to."""
    from claude_vm.fleet import paths

    if verb.changes and verb.name not in BEFORE_A_FLEET and not paths.fleet_dir(home).is_dir():
        raise Refused(f"error: {paths.fleet_dir(home)} missing. Run: {printer.line('init', {}, refused=False)}")
    if not say:
        return
    if home.how == "variable" and not paths.own(home, program_root, environ):
        print(f"aw drives the fleet in {home.root}, which {paths.VARIABLE} names", file=err)
    elif home.pointer is not None:
        print(f"aw drives the fleet in {home.root}, which fleet_home in {home.pointer} names", file=err)


def _held(home: Home, verb: Verb) -> FleetRecord | None:
    """Refuse verb where the fleet's record numbers a store above what this program reads (record.KNOWN), or cannot be
    read; else raise a lower record to this program's numbers (record.raised): the record as it stands then. Neither
    for a verb PAST_THE_RECORD, which gets None."""
    from claude_vm.fleet import record

    if verb.name in PAST_THE_RECORD:
        return None
    try:
        found = record.read(home)
    except record.Refused as refused:
        raise Refused(str(refused)) from None
    refusal = None if found is None else record.refuse_newer(found, record.KNOWN)
    if refusal is not None:
        raise Refused(refusal)
    try:
        return record.raised(home) or found
    except record.Refused as refused:
        raise Refused(str(refused)) from None


def controlled(found: FleetRecord | None, verb: Verb) -> bool:
    """Whether verb is asked of a controller: the record names one, and verb is not one AT_THE_COMPUTER."""
    from claude_vm.fleet import record

    return found is not None and found.controller != record.NONE and verb.name not in AT_THE_COMPUTER


def started(program_root: Path) -> str:
    """The program a run --detach starts again: its path as main was handed it, else program_root's tools/aw."""
    return str(program_root / "tools" / "aw") if _STARTED_FROM is None else _STARTED_FROM


def started_from(program: str) -> None:
    """The program's path as main was handed it, which a run --detach starts again (dispatch)."""
    global _STARTED_FROM
    _STARTED_FROM = program


def dispatch(
    program_root: Path,
    verb: Verb,
    run: RunWords,
    values: Mapping[str, object],
    *,
    environ: Mapping[str, str] | None = None,
    err: TextIO | None = None,
) -> int:
    """Run verb's handler with run and values, and return its exit status; raises Refused before it where the verb
    cannot run here. A run --detach asks for is started detached instead, from the program's path as main was handed
    it (started_from; program_root's tools/aw where none was given), and its starter's exit status returned."""
    env = os.environ if environ is None else environ
    if not in_a_virtualenv() and not first_install(verb, values):
        raise Refused(NO_VIRTUALENV.format(python=sys.executable))
    if verb.name not in WITHOUT_PACKAGES and (missing := lacking()):
        install = printer.line("install", {}, refused=False)
        lacks = ", ".join(missing)
        raise Refused(f"error: the Python environment {sys.prefix} lacks {lacks}, which uv.lock pins: run {install}")
    if verb.handler is None:
        raise Refused(not_built(verb))
    handler = by_option(verb, values) or verb.handler
    home = None if verb.name in NO_FLEET else _home(program_root, env)
    if home is not None and (verb.changes or writes(verb.name, values)):
        _fleet(home, program_root, verb, env, err or sys.stderr, say=not run.detached_run)
    found = None if home is None else _held(home, verb)
    if home is not None and found is not None and controlled(found, verb):
        if run.detached_run:
            from claude_vm.runs import detached

            detached.begin()
        asked = _load(CLIENT)(home, found, verb, run, values, environ=env)
        return EXITS["done"] if asked is None else asked
    if run.detach and not run.detached_run:
        from claude_vm.runs import detached

        return detached.start(started(program_root), verb.name, run, values, env)
    if run.detached_run:
        from claude_vm.runs import detached

        detached.begin()
    status = _load(handler)(run, **values)
    return EXITS["done"] if status is None else status
