"""init --import's handler (§16.9): the export opened and staged by fleet/importing.py, its hosts shown, the yes taken,
then each host read over TLS pinned to its anchor where the export carries one (its version, then its pool's mark),
and, as init's run, its checks run as init --check runs them and the fleet's folder renamed into its place. No request
is sent before the yes, and a refusal leaves the home as it was but for the home's fleet lock."""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_vm.fleet import hosts, importing, opened, overrides, paths, sealed
from claude_vm.schema import printer
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
NOTHING = importing.NOTHING
ASK = "Import the fleet {fleet} into {folder}? Nothing is sent to its hosts before you answer y [y/N]: "
NO_YES = (
    "error: nobody is at a terminal to say yes to the hosts shown: {nothing}; {list} prints them with the fleet's ID,"
    " and {confirm} is the yes"
)
OTHER_ID = "error: --confirm names the fleet {given}, and the export holds the fleet {fleet}: {nothing}"
LISTED = "{confirm}   imports it with no terminal, once the hosts above are the fleet's"
TOKEN = (
    "error: the host {name}'s API at {where} refused the export's token ({why}): the host's tokens were made again"
    " since the export, and its administrator is needed to give this computer one; {nothing}"
)
UNREAD = "error: the host {name}'s API at {where} could not be read ({why}): {nothing}"
CHECKED = "The checks of {name}, as init --check runs them:"


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


class _AsCtrlC:
    """The first SIGQUIT, SIGHUP or SIGTERM raised as a KeyboardInterrupt, as a Ctrl-C is, and those after it taken as
    none, for the block, the handlers found put back at its end; one ignored on the way in stays ignored. The run's
    ladder takes them for the run and puts these back after it, so the staging folder goes on each. Main thread only."""

    SIGNALS = ("SIGQUIT", "SIGHUP", "SIGTERM")

    def __init__(self) -> None:
        self.found: dict[int, Any] = {}
        self.came = False

    def __enter__(self) -> _AsCtrlC:
        import signal
        import threading

        if threading.current_thread() is threading.main_thread():
            for name in self.SIGNALS:
                number = getattr(signal, name)
                if signal.getsignal(number) is not signal.SIG_IGN:
                    self.found[number] = signal.signal(number, self._once)
        return self

    def _once(self, _number: int, _frame: object) -> None:
        if not self.came:
            self.came = True
            raise KeyboardInterrupt

    def __exit__(self, *exc: object) -> None:
        import signal

        while self.found:
            number, handler = self.found.popitem()
            signal.signal(number, signal.SIG_DFL if handler is None else handler)


def _asked_passphrase(fd: int | None) -> Secret | None:
    from claude_vm.fleet import export, vault_verb

    if fd is None:
        return None
    typed = vault_verb._typed(fd, export.ASK)
    return Secret(typed) if typed else None


def _yes(fd: int | None, found: importing.Export, home: paths.Home, confirm: str) -> bool:
    """Whether the person said yes: --confirm, the export's own fleet ID (Refused naming both where another), else y
    typed at the terminal fd."""
    if confirm:
        if confirm != found.fleet:
            raise importing.Refused(OTHER_ID.format(given=confirm, fleet=found.fleet, nothing=NOTHING))
        return True
    from claude_vm.tui import typed

    print(ASK.format(fleet=found.fleet, folder=paths.fleet_dir(home)), end="", flush=True)
    return fd is not None and typed.read(sys.stdin).strip().lower() in ("y", "yes")


async def _read(host: opened.Host) -> str | None:
    """The host's first reads: its version, a refused token said as the administrator's to put right, then its pool's
    mark, held to the staged fleet's (importing.mark_refusal). The refusal, or None."""
    import asyncio

    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.pve.client import Denied, TooOld
    from claude_vm.vendors.transport import TransportError

    where = f"{host.fields.address}:{host.fields.api_port}"
    words = {"name": host.name, "where": where, "nothing": NOTHING}
    try:
        await asyncio.to_thread(host.client.version)
        found = await asyncio.to_thread(host.client.pool, host.pool)
    except Denied as error:
        return TOKEN.format(why=str(error), **words)
    except (TooOld, ProxmoxError, TransportError, ValueError) as error:
        return UNREAD.format(why=str(error), **words)
    return importing.mark_refusal(host.name, host.pool, found.comment, host.fleet)


def _opened(
    where: paths.Home, names: Sequence[str], key: Secret, environ: Mapping[str, str], stack: contextlib.ExitStack
) -> list[opened.Host]:
    """Each staged host opened as every workflow opens it, lenient as init --check is, its vault the staged one, which
    the export's own key opens; each closed with stack."""
    from claude_vm.hosts import model

    vault = sealed.read(where, key) or {}
    layout = hosts.Layout(where, environ)
    each = []
    for name in names:
        reached = hosts.reach(layout, model.Request(host=name, lenient=True))
        each.append(stack.enter_context(opened.connect(where, reached, None, environ=environ, vault=vault)))
    return each


async def _every_read(each: Sequence[opened.Host]) -> str | None:
    """Every host read (_read), in order, before any is checked: the first refusal, or None."""
    for host in each:
        refusal = await _read(host)
        if refusal is not None:
            return refusal
    return None


async def _checked(where: paths.Home, each: Sequence[opened.Host], environ: Mapping[str, str], job: Any) -> list[str]:
    """Each host checked as init --check checks it, writing nothing: the lines said."""
    from claude_vm.engine import init_checks

    lines: list[str] = []
    for host in each:
        own = overrides.read(where, host.name, environ=environ).host
        found = await init_checks.run(host, job=job, own={} if own is None else dict(own.settings), write=False)
        lines += [CHECKED.format(name=host.name), *found.lines(host.host_flag)]
    return lines


def _ran(where: paths.Home, command: str, values: Mapping[str, object], body: Any) -> int:
    """body as init's run, its job in the staged home's own state folder, and no log: the staging folder is the run's
    own (runs.Draft's own_dir), removed at its end, a signal's end included."""
    from claude_vm import runs

    draft = runs.Draft(
        paths.jobs_dir(where),
        "init",
        command,
        None,
        [],
        {"kind": "terminal"},
        True,
        values=values,
        logs=None,
        own_dir=where.root,
    )
    return runs.run(draft, body)


def init_import(run: Any, **values: Any) -> int:
    """init --import's handler: the export opened and staged, its hosts shown, the yes taken (at a terminal, or
    --confirm's fleet ID), then each host read and checked as a run, and the folder written; --list shows and writes
    nothing. The exit status."""
    from claude_vm.fleet import vaultkey
    from claude_vm.hosts import model
    from claude_vm.runs import ask, locks

    given, confirm, listing = str(values["import_"]), str(values.get("confirm") or ""), values.get("list") is True
    fd = None if values.get("no_prompt") is True else ask.terminal()
    if fd is None and not confirm and not listing:
        filled = {
            "list": Line("init", {"import_": given, "list": True}),
            "confirm": Line("init", {"import_": given, "confirm": PLACEHOLDER}),
        }
        return _refused(said(NO_YES, {**filled, "nothing": NOTHING}))
    environ = dict(os.environ)
    command = printer.line("init", {"import_": given}, refused=False)
    try:
        vaultkey.undumpable()
        home = paths.home(PROGRAM_ROOT, environ)
        data = importing.source(Path(os.path.abspath(os.path.expanduser(given))))
        own, place = importing.own_key(home, environ)
        with _AsCtrlC():
            found = importing.opened(data, [] if own is None else [own], lambda: _asked_passphrase(fd))
            importing.swept(home.root)
            importing.present(home, found.fleet)
            return _staged(home, found, given, (fd, confirm, listing), (own, place), command, values)
    except KeyboardInterrupt:
        print(NOTHING[0].upper() + NOTHING[1:] + ".", file=sys.stderr)
        return EXITS["cancelled"]
    except (importing.Refused, vaultkey.Failed, locks.Held) as refused:
        return _refused(str(refused))
    except (hosts.Refused, opened.Refused, overrides.Refused, paths.Refused, sealed.Refused) as error:
        return _refused(f"{importing.sentence(error)}: {NOTHING}")
    except model.Refused as error:
        return _refused(f"error: {error}: {NOTHING}")


def _staged(
    home: paths.Home,
    found: importing.Export,
    given: str,
    asked: tuple[int | None, str, bool],
    keys: tuple[Secret | None, Path],
    command: str,
    values: Mapping[str, object],
) -> int:
    """The import from its staging on, with the yes asked. The exit status; refusals raised, as init_import catches
    them."""
    import asyncio

    (fd, confirm, listing), (own, place), environ = asked, keys, dict(os.environ)
    with importing.staged(home, found) as where:
        importing.held(where, found)
        names = importing.names(where, environ)
        for line in importing.shown(where, found, environ):
            print(line)
        if listing:
            print(f"fleet {found.fleet}")
            filled = {"confirm": Line("init", {"import_": given, "confirm": found.fleet})}
            print(said(LISTED, filled))
            return EXITS["done"]
        if not _yes(fd, found, home, confirm):
            print(NOTHING[0].upper() + NOTHING[1:] + ".", file=sys.stderr)
            return EXITS["cancelled"]

        with contextlib.ExitStack() as stack:
            each = _opened(where, names, found.key, environ, stack)
            refusal = asyncio.run(_every_read(each))
            if refusal is not None:
                return _refused(refusal)

            async def body(running: Any) -> int:
                checked = await _checked(where, each, environ, running.job)
                try:
                    wrote = importing.written(home, where, found, own, place, command, environ)
                except importing.Refused as refused:
                    return _refused(str(refused))
                key = importing.key_said(home, names[0], environ, several=len(names) > 1)
                for line in [*checked, *wrote, key, *importing.aliases(names)]:
                    print(line)
                return EXITS["done"]

            return _ran(where, command, values, body)
