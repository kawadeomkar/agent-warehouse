"""init --import's handler (§16.9): the export opened and staged by fleet/importing.py, its hosts shown, the yes taken,
then each host read over TLS pinned to its anchor where the export carries one (its version, then its pool's mark),
and, as init's run, its checks run as init --check runs them, each mark copied into the staged fleet.json and the
fleet's folder renamed into its place. No request is sent before the yes, and a refusal leaves the home as it was but
for the home's fleet lock and a stale staging folder swept."""

from __future__ import annotations

import contextlib
import dataclasses
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from claude_vm.fleet import hosts, importing, mark, mode, opened, overrides, paths, record, sealed
from claude_vm.schema import printer
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import plain_text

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
WRITTEN = "Interrupted once the fleet was written: it is imported, in {folder}"
UNSAID = "; the lines that say what was written, this computer's key and the aliases were not all said"


@dataclasses.dataclass
class _Done:
    """What this import did before a signal: its own rename of the fleet folder, and the lines said after it."""

    written: bool = False
    said: bool = False


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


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


async def _read(host: opened.Host) -> str | mark.Mark:
    """The host's first reads: its version, a refused token said as the administrator's to put right, then its pool's
    mark, held to the staged fleet's (importing.mark_refusal). The refusal, or the mark."""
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
    refusal = importing.mark_refusal(host.name, host.pool, found.comment, host.fleet)
    if refusal is not None:
        return refusal
    return mark.parse(found.comment) or UNREAD.format(why="its pool's comment carries no mark", **words)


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


async def _every_read(each: Sequence[opened.Host]) -> str | list[mark.Mark]:
    """Every host read (_read), in order, before any is checked: the first refusal, or each host's mark."""
    marks = []
    for host in each:
        found = await _read(host)
        if isinstance(found, str):
            return found
        marks.append(found)
    return marks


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
    home: paths.Home | None = None
    done = _Done()
    try:
        vaultkey.undumpable()
        home = paths.home(PROGRAM_ROOT, environ)
        data = importing.source(Path(os.path.abspath(os.path.expanduser(given))))
        own, place = importing.own_key(home, environ)
        with importing.INTERRUPTS.taken():
            found = importing.opened(data, [] if own is None else [own], lambda: _asked_passphrase(fd))
            importing.swept(home.root)
            importing.present(home, found.fleet)
            return _staged(home, found, given, (fd, confirm, listing), (own, place), command, values, done)
    except KeyboardInterrupt:
        if done.written and home is not None:
            folder = plain_text(str(paths.fleet_dir(home)))
            print(WRITTEN.format(folder=folder) + ("" if done.said else UNSAID), file=sys.stderr)
        else:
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
    done: _Done,
) -> int:
    """The import from its staging on, with the yes asked; done marked as the fleet's rename returns, and as the lines
    after it are said. The exit status; refusals raised, as init_import catches them."""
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
            marks = asyncio.run(_every_read(each))
            if isinstance(marks, str):
                return _refused(marks)

            async def body(running: Any) -> int:
                from claude_vm.engine.init import mark_copied

                checked = await _checked(where, each, environ, running.job)
                try:
                    for found_mark in dict.fromkeys(marks):
                        mark_copied(where, found_mark)
                except (record.Refused, mode.Refused) as refused:
                    return _refused(f"{importing.sentence(refused)}: {NOTHING}")
                try:
                    wrote = importing.written(
                        home, where, found, own, place, command, environ, then=lambda: setattr(done, "written", True)
                    )
                except importing.Refused as refused:
                    return _refused(str(refused))
                key = importing.key_said(home, names[0], environ, several=len(names) > 1)
                for line in [*checked, *wrote, key, *importing.aliases(names)]:
                    print(line)
                done.said = True
                return EXITS["done"]

            return _ran(where, command, values, body)
