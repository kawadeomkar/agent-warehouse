"""control take at the computer that handed the fleet over (card L19c, docs/architecture/engine/11-control.md §16.11):
each VM the hand-over handed (bootstrap.json's handed) and not yet taken, one job of names.TAKE_MACHINE at a time, each
kept as taken (taken) once its job succeeded; then, once every one is, the fleet's vault removed from this computer and
its vault key too where nothing kept is opened by it. A VM whose job ended otherwise keeps the person's key, and this
computer its vault; the run says so, and a run again goes on from the first VM not taken."""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import IO, Any, Final

from claude_vm.control import names
from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import Line

TAKEN: Final = "taken"
TAKING: Final = "Proving {machine} through the controller: it signs with the fleet key, then keeps that key alone."
TOOK: Final = "{machine} answers to the fleet key alone."
UNTAKEN: Final = "{machine} keeps the person's key: {why}."
GOES_ON: Final = (
    "{count} of the fleet's VMs keep the person's key, and this computer keeps the fleet's vault: {take} goes on"
    " from the first, once the controller reaches them."
)
UNIMPORTED: Final = (
    "The controller has imported no export of this computer's, so no VM is taken and this computer keeps the fleet's"
    " vault: control run again imports it."
)
UNVAULTED: Final = "Every VM the hand-over handed answers to the fleet key alone: this computer's vault {vault} is gone"
KEY_GONE: Final = ", and its vault key {key}, which opens nothing kept here."
KEY_KEPT: Final = "; its vault key {key} stays, since {why}."
KEY_UNREAD: Final = "; its vault key stays, since where it lies is not read ({why})."
KEY_SET: Final = "vault_key_file or vault_key_command names it"
EXPORT_KEYED: Final = "the export {export} may be opened by it"
UNEXPORTED: Final = "no export of the hand-over's is kept to say it opens nothing"
UNREMOVED: Final = "error: {file} could not be removed ({why}): remove it"
UNSAID: Final = "the job ended {state}, and said no more"


def take(
    controller: state.Controller,
    control_dir: Path,
    home: Any,
    environ: Mapping[str, str],
    *,
    connect: Callable[[state.Controller, Path], transport.Session] = transport.connect,
    err: IO[str],
) -> tuple[bool, list[str]]:
    """Each VM left taken, in the order handed, then the vault removed where every one is (unvaulted), once the
    controller imported the export (imported): whether every one is, and the lines that say so. KeyboardInterrupt
    where a second Ctrl-C stops a job's following."""
    from claude_vm import checks
    from claude_vm.control import bootstrap

    kept = bootstrap.recorded(controller.folder) or {}
    handed = [each for each in kept.get("handed", []) if checks.HOST_KEY_ALIAS_RE.fullmatch(str(each))]
    if not kept.get("imported"):
        return False, [UNIMPORTED]
    lines: list[str] = []
    left, taken = 0, set(kept.get(TAKEN, []))
    for machine in handed:
        if machine in taken:
            continue
        print(TAKING.format(machine=machine), file=err, flush=True)
        why = _one(controller, control_dir, machine, connect, err)
        if why is None:
            _took(controller.folder, machine)
            lines.append(TOOK.format(machine=machine))
        else:
            left += 1
            lines.append(UNTAKEN.format(machine=machine, why=why.rstrip(".")))
    if left:
        again = Line("control", {"word": "take"}, host_flag="")
        return False, [*lines, printer.said(GOES_ON, {"count": left, "take": again})]
    return True, [*lines, unvaulted(home, kept, environ)]


def word(controller: state.Controller, control_dir: Path, home: Any, environ: Mapping[str, str]) -> int:
    """control take: take's lines said, the exit status done where every VM is taken, else failed."""
    import sys

    from claude_vm.schema.words import EXITS

    try:
        every, lines = take(controller, control_dir, home, environ, err=sys.stderr)
    except KeyboardInterrupt:
        return EXITS["cancelled"]
    for line in lines:
        print(line, file=sys.stdout if every else sys.stderr)
    return EXITS["done" if every else "failed"]


def _one(
    controller: state.Controller,
    control_dir: Path,
    machine: str,
    connect: Callable[[state.Controller, Path], transport.Session],
    err: IO[str],
) -> str | None:
    """machine's take started and followed to its end: None where it succeeded, else why, the job's own last word."""
    from claude_vm.control.client import follow, remote

    sessions: list[transport.Session] = []

    def reopen() -> transport.Session:
        sessions.append(connect(controller, control_dir))
        return sessions[-1]

    events: list[Mapping[str, object]] = []
    params = {"machine": machine, remote.REQUEST_ID: secrets.token_hex(16)}
    try:
        try:
            job, session, cancel = remote._start(names.TAKE_MACHINE, params, reopen(), reopen)
        except transport.Answered as answered:
            return f"the controller refused {names.TAKE_MACHINE}: {answered.message}"
        except (transport.Lost, remote.Unasked, remote.Unknown) as error:
            return f"the controller did not answer {names.TAKE_MACHINE} ({error})"
        ended = follow.follow(job, events.append, reopen, session, cancel=cancel, say=partial(print, file=err))
    finally:
        for each in sessions:
            each.close()
    if ended.stopped:
        raise KeyboardInterrupt
    if ended.state == "succeeded":
        return None
    if ended.skewed or ended.lost:
        return ended.skewed or ended.lost
    ends = [str(each.get("text")) for each in events if each.get("kind") == "end" and not each.get("machine")]
    return (ends[-1] if ends else "").removeprefix("Refused: ") or UNSAID.format(state=ended.state)


def _took(folder: Path, machine: str) -> None:
    """machine kept as taken in folder's bootstrap record."""
    from claude_vm import store as atomic
    from claude_vm.control import bootstrap

    said = bootstrap.recorded(folder)
    if said is not None and machine not in said.get(TAKEN, []):
        written = {**said, TAKEN: [*said.get(TAKEN, []), machine]}
        atomic.replace(folder / bootstrap.RECORD, json.dumps(written, indent=2) + "\n", 0o600)


def unvaulted(home: Any, kept: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    """The fleet's vault at home removed, then its vault key where it lies at the fleet's own place and the export
    kept (kept's export) is sealed with a passphrase, so opened by nothing of the key's (Q4 of card L19c): the line."""
    from claude_vm.fleet import overrides, paths, sealed, vaultkey

    vault = sealed.path(home)
    try:
        with sealed.held(home):
            vault.unlink(missing_ok=True)
    except (sealed.Refused, OSError) as error:
        return UNREMOVED.format(file=vault, why=getattr(error, "strerror", None) or str(error))
    said = UNVAULTED.format(vault=vault)
    try:
        key_file, key_command = overrides.vault_key(overrides.resolve(home, None, environ=environ))
        key = vaultkey.place(home, key_file, environ=environ)
    except (overrides.Refused, paths.Refused, vaultkey.Misplaced) as error:
        return said + KEY_UNREAD.format(why=str(error).removeprefix("error: ").rstrip("."))
    why = _keyed(kept.get("export"))
    if why:
        return said + KEY_KEPT.format(key=key, why=why)
    try:
        gone = vaultkey.taken_out(home, key_file, key_command, environ=environ)
    except OSError as error:
        return f"{said}. {UNREMOVED.format(file=key, why=error.strerror or type(error).__name__)}"
    return said + (KEY_GONE.format(key=key) if gone else KEY_KEPT.format(key=key, why=KEY_SET))


def _keyed(export: object) -> str:
    """Why the vault key stays, the export kept not one sealed with a passphrase alone; empty where it may go."""
    from claude_vm.fleet import export as exports

    if not isinstance(export, str) or not os.path.isfile(export):
        return UNEXPORTED
    try:
        with open(export, "rb") as stream:
            head = stream.read(4096).split(b"\n", 2)
    except OSError:
        return UNEXPORTED
    sealed_by_passphrase = len(head) > 1 and head[1].startswith(exports.PASSPHRASE)
    return "" if sealed_by_passphrase else EXPORT_KEYED.format(export=export)
