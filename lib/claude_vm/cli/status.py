"""aw status's entry (docs/architecture/engine.md §16.3): today's status engine, lib/claude_vm/status/engine.py, run in
this process with the settings cli/status_inputs.py works out; and with more than one host, and none nor a VM named, a
child of the program for each, drawn as one report (lib/claude_vm/status/hosts.py); the machines machines.yml lists
beside them, by a child of their own where there are several hosts, and alone where no Proxmox host is read.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_vm.cli import status_inputs, status_pool
from claude_vm.fleet import paths, vaultkey
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, STATUS_EXITS
from claude_vm.secret import Secret
from claude_vm.status.engine import run as read

# §16.3
PROGRAM_ROOT = Path(__file__).resolve().parents[3]


def main(
    run: Any,
    *,
    names: Sequence[str] = (),
    default_vm: bool = False,
    host: str | None = None,
    only: str | None = None,
    json: bool = False,
) -> int:
    """aw status: the report, on screen or as JSON with --json; its exit status (STATUS_EXITS, or EXITS'
    refused). names are the VMs named; with none it reads every VM the fleet made, of every host where host names none.
    Under run's emit it is one host's read, which another aw status draws."""
    environ = os.environ
    emit = getattr(run, "emit", False) is True
    opts = status_inputs.Opts(
        names=",".join(names or ()),
        only=only or "",
        json=json is True,
        set=tuple(str(word) for word in getattr(run, "set", ())),
        emit=emit,
    )
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        alone = host == status_inputs.LISTED if emit else not host and status_inputs.alone(home, opts, environ=environ)
        if alone:
            return _alone(home, opts)
        if not (emit or host or opts.names) and (every := status_inputs.every(home, environ=environ)):
            if status_inputs.lists(home):
                every.append({"name": status_inputs.LISTED, "current": False, "problem": ""})
            return _across(opts, every, status_inputs.unlocked(home, opts, environ=environ))
        key = _handed() if emit else None
        config = status_inputs.load(home, host, opts, environ=environ, noted=_noted, key=key)
    except status_inputs.Refused as refused:
        for note in refused.notes:
            _noted(note)
        return _refused(refused.sentence)
    except (paths.Refused, vaultkey.Refused) as error:
        return _refused(str(error))
    hop, given, listed = config["hop"], config.pop("pool"), config.pop("listed")
    assert isinstance(hop, dict) and isinstance(given, dict) and isinstance(listed, dict)
    kept = paths.status_cache(home) / hop["name"]
    opts = status_inputs.Opts(names=opts.names, only=opts.only, json=opts.json, cache=str(kept), emit=emit)
    reader = status_pool.Pool(given, status_pool.Listed({**listed, "machines": [], "refused": ""} if emit else listed))
    with reader.client:
        return read(opts, loader=lambda _opts, _say=None: config, reader=reader, program=status_inputs.PROGRAM)


def _alone(home: paths.Home, opts: status_inputs.Opts) -> int:
    """The listed machines read alone, with no Proxmox host, no vault and no password: the run's exit status."""
    try:
        config = status_inputs.hostless(home, opts, environ=os.environ)
    except status_inputs.Refused as refused:
        return _refused(refused.sentence)
    listed = config.pop("listed")
    assert isinstance(listed, dict)
    kept = paths.status_cache(home) / status_inputs.LISTED
    opts = status_inputs.Opts(names=opts.names, only=opts.only, json=opts.json, cache=str(kept), emit=opts.emit)
    reader = status_pool.Hostless(status_pool.Listed(listed))
    return read(opts, loader=lambda _opts, _say=None: config, reader=reader, program=status_inputs.PROGRAM)


def _across(opts: status_inputs.Opts, every: list[dict[str, object]], key: Secret) -> int:
    """Every host read at once, a child each, handed the vault's key on its standard input (the machines' own read,
    which opens no vault, none); the run's exit status."""
    from claude_vm.runs import children
    from claude_vm.status.hosts import run as read_each

    env = {**os.environ, **printer.handed()}

    def start(host: Mapping[str, Any]) -> Any:
        reading, writing = os.pipe()
        try:
            try:
                if host["name"] != status_inputs.LISTED:
                    os.write(writing, key.reveal().encode())
            finally:
                os.close(writing)
            return children.start_read(_command(opts, host["name"]), env, os.curdir, reading)
        finally:
            os.close(reading)

    note = "" if any(host["current"] for host in every) else status_inputs.none_current()
    try:
        with _taken():
            return read_each(opts, every, start, status_inputs.PROGRAM, note)
    except KeyboardInterrupt:
        print(f"{status_inputs.PROGRAM} status: interrupted", file=sys.stderr)
        return STATUS_EXITS["cancelled"]


@contextlib.contextmanager
def _taken() -> Iterator[None]:
    """The first SIGTERM, SIGHUP or SIGQUIT taken as a Ctrl-C, which ends every read, and those after it as none; one
    ignored on the way in stays ignored. A SIGQUIT goes on as a signal proc.py's hold keeps off a start: the first of
    SIGTERM and SIGHUP taken, else SIGINT, handed to a KeyboardInterrupt where it is not Python's own."""
    came: list[int] = []
    found = signal.getsignal(signal.SIGINT)

    def once(signum: int, _frame: object) -> None:
        if came:
            return
        if signum == signal.SIGQUIT and taken[0] != signal.SIGQUIT:
            signal.raise_signal(taken[0])
            return
        came.append(signum)
        if signum != signal.SIGQUIT:
            raise KeyboardInterrupt
        if not callable(signal.getsignal(signal.SIGINT)):
            signal.signal(signal.SIGINT, relayed)
        signal.raise_signal(signal.SIGINT)

    def relayed(_signum: int, _frame: object) -> None:
        signal.signal(signal.SIGINT, found)
        raise KeyboardInterrupt

    ends = (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
    taken = [each for each in ends if signal.getsignal(each) is signal.SIG_DFL]
    try:
        for each in taken:
            signal.signal(each, once)
        yield
    finally:
        for each in taken:
            signal.signal(each, signal.SIG_DFL)
        if signal.getsignal(signal.SIGINT) is relayed:
            signal.signal(signal.SIGINT, found)


def _command(opts: status_inputs.Opts, host: str) -> list[str]:
    """The read of host that _across starts: this Python, isolated, this program, and the run's words for host alone."""
    values: dict[str, object] = {"host": host}
    if opts.only:
        values["only"] = opts.only
    if opts.set:
        values["set"] = list(opts.set)
    words = printer.argv("status", values, refused=False, host_flag="", before={"emit": True})
    return [sys.executable, "-I", str(PROGRAM_ROOT / "tools" / "aw"), *words[1:]]


def _handed() -> Secret:
    """The vault's key as _across hands it on standard input; Refused where there is none."""
    vaultkey.undumpable()
    given = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
    if not given:
        raise status_inputs.Refused("--emit needs the vault's key on standard input, and is the program's own word")
    return Secret(given)


def _noted(note: Any) -> None:
    print(f"{note.level}: {note.text}", file=sys.stderr)


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]
