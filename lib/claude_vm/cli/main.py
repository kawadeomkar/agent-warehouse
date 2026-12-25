"""aw's entry, which tools/aw runs (§16.3): the words typed read against the one table, held
by the one check, the habits applied, and the verb handed to its handler or refused in one sentence.

    aw [--attended=1] <verb> [<word>...] [<option>...]

A refusal is one line on standard error, and exits 1 (words.py's EXITS), before any of the words reach a handler: it
imports no Ansible and no module of the engine; what its sentence may say back is the rules' to say
(lib/claude_vm/schema/rules.py). A line the printer will not write (schema/printer.py's Unwritten, a
form whose one placeholder is a verb's names beside words the check takes among them), which only the code asks it for,
is said in one line too, as the code's own fault (the printer's own_fault), never as a traceback, and exits 1: here
where it reaches main, and by the run where a handler's run ends the process at once with a call still in a thread
(runs/attached.py's _end_now), which it then never reaches. A Ctrl-C at deploy's question exits 130, as a cancelled run
does.
A run refused for a lock another run holds (runs/locks.py's Held, raised out of runs.run before anything ran) is said
in Held's sentence and exits 1 too, the class read from the module a handler loaded, never imported here.
`--version` alone answers with what aw runs: the release and its folder, or the checkout, and the interpreter. Every
command it prints, and every sentence that names one, is the program as it was started: the launcher at the checkout's
top says which in STARTED_AS (aw where aw on PATH is that launcher, else what the person typed to start it), which main
takes out of the environment at once, so nothing the run starts inherits it, and hands to the printer of a command
(schema/printer.py's started_as); with none, as for tools/aw run directly, the program is aw. It takes a job's marker,
AGENT_WAREHOUSE_JOB, out of its environment as soon: a run is started by a marked process now and then (an agent's job,
a terminal of an editor a run opened), and its own children are marked by the one way a run starts them
(runs/children.py), so a child it starts any other way - route.py's ssh, proc.py's ps - would carry another job's ID.
Before that, where it was handed that marker, or outside a checkout the launcher's word that it made an environment
(AGENT_WAREHOUSE_ENV_MADE), the program runs itself again once without them (os.execve, its pid, words, -I and ignored
signals kept), so that its environment as the system shows it, which an end by marker reads (proc.py's carrying),
holds no other job's ID however it was started: ~/.local/bin/aw, tools/aw run directly, or a launcher of a script's.
Standard library only, and the modules of cli/, schema/ and fleet/paths.py, and of tui/ to ask deploy's question.
"""

from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path

from claude_vm.cli import before, dispatch, habits, parse
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS

# What the launcher at the checkout's top says the program is, as a person can run it again: aw, or what they typed. The
# printer's name for it, which a detached run's starter hands on (printer.handed).
STARTED_AS = printer.STARTED_AS
# A job's marker, which a run never inherits: runs/children.py's MARKER, held equal by tests/unit/test_aw_children.py.
MARKER = "AGENT_WAREHOUSE_JOB"
MADE = "AGENT_WAREHOUSE_ENV_MADE"
MARKERS = (MARKER, MADE)


def checkout(program: str) -> Path:
    """The checkout aw runs from, worked out from tools/aw's own path and nothing else: not the working directory, the
    environment, or where this module was imported from. A checkout has no version number of its own."""
    return Path(program).resolve().parent.parent


def version(root: Path) -> str:
    """--version's line: the release root is and its folder where it is an installed release, else the checkout; and
    the interpreter that runs, from sys.version_info."""
    from claude_vm.fleet import paths

    python = ".".join(str(part) for part in sys.version_info[:3])
    if paths.kind(root) == "installed":
        return f"aw {root.name}, installed in {root}, on Python {python}"
    return f"aw from the checkout {root}, on Python {python}"


def _unmarked(program: str) -> None:
    """This process, the program's own start (sys.argv[0] is program, never a caller's in its own process), run again
    once in place without MARKERS where it was handed MARKER, or MADE outside a checkout, whose launcher alone sets it
    for its install: os.execve of sys.executable, its first word too, keeps the pid, the virtualenv (§16.3), and past
    sys.orig_argv's first the interpreter's options and the words. Where the exec fails, sys.executable is empty, or
    PYTHONEXECUTABLE, which CPython makes sys.executable under -I too, is set, it goes on as it was."""
    if not any(name in os.environ for name in MARKERS) or not sys.executable or not sys.argv:
        return
    if "PYTHONEXECUTABLE" in os.environ:
        return
    if Path(sys.argv[0]).resolve() != Path(program).resolve():
        return
    if MARKER not in os.environ:
        from claude_vm.fleet import paths

        if paths.kind(checkout(program)) == "checkout":
            return
    environ = {name: value for name, value in os.environ.items() if name not in MARKERS}
    try:
        os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], environ)
    except OSError:
        return


def main(argv: list[str]) -> int:
    """argv as tools/aw hands it on: its own path, then the words typed. Returns the exit status, the verb's own where
    standard output was closed under it: said quietly, standard output then /dev/null (§16.3)."""
    status = EXITS["refused"]
    try:
        status = _main(argv)
        sys.stdout.flush()
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno(), inheritable=False)
        os.close(devnull)
    return status


def _main(argv: list[str]) -> int:
    program, words = argv[0], argv[1:]
    _unmarked(program)
    os.environ.pop(MARKER, None)
    printer.started_as(os.environ.pop(STARTED_AS, None))
    if words == ["--version"]:
        print(version(checkout(program)))
        return EXITS["done"]
    try:
        reading = parse.read(words)
        verb = VERBS[reading.verb]
        values, said = habits.names(verb, reading.values)
        for line in said:
            print(line, file=sys.stderr)
        try:
            values = habits.stage(verb, values, sys.stdin, sys.stderr)
            run, values = before.run_words(reading.before, values, os.environ)
            sourced = _sourced(verb.name, values, run, checkout(program))
            if sourced is None:
                return EXITS["refused"]
            dispatch.started_from(program)
            return dispatch.dispatch(checkout(program), verb, sourced, values)
        except KeyboardInterrupt:
            # Ctrl-C at deploy's question, or in a verb that does not end it itself: ended with nothing more said.
            return EXITS["cancelled"]
    except parse.Refused as refused:
        print(refused.sentence, file=sys.stderr)
        return EXITS["refused"]
    except printer.Unwritten as unwritten:
        # A line the printer will not write, which only the code asks it for: said as the code's own fault, in the
        # printer's sentence, which never says a value, and never as a traceback. A run that ends the process at once
        # with a call still in a thread says it the same way (runs/attached.py's _end_now).
        print(printer.own_fault(unwritten), file=sys.stderr)
        return EXITS["refused"]
    except Exception as error:
        sentence = _held(error)
        if sentence is None:
            raise
        print(sentence, file=sys.stderr)
        return EXITS["refused"]


def _sourced(verb: str, values: dict[str, object], run: before.RunWords, root: Path) -> before.RunWords | None:
    """run with what a repository sync carries from, cli/started.py's source, loaded only where a value it reads is
    given (--project, --session); None, said, where aw's start cannot be read."""
    if not any(values.get(option) for option in ("project", "session")):
        return run
    from claude_vm.cli import started

    try:
        source = started.source(verb, values, started.here(os.environ), root, os.environ)
    except started.Unread as unread:
        print(started.said(unread), file=sys.stderr)
        return None
    return dataclasses.replace(run, source=source)


def _held(error: BaseException) -> str | None:
    """error's sentence where it is runs/locks.py's Held - a run refused for a lock another run holds, raised out of
    runs.run before anything ran - else None. Read from the module only where a handler loaded it: this module imports
    none of a run's."""
    locks = sys.modules.get("claude_vm.runs.locks")
    held = getattr(locks, "Held", None)
    if isinstance(held, type) and isinstance(error, held):
        return str(getattr(error, "sentence", "")) or None
    return None
