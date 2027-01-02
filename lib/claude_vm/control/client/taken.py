"""control take at the computer that handed the fleet over (card L19c, docs/architecture/engine/12-handover.md §16.12):
each VM the hand-over handed (bootstrap.json's handed) not yet settled, one job of names.TAKE_MACHINE at a time, each
kept as taken, gone or unaccounted as it ended; then, once every one is taken or gone, the fleet's vault removed from
this computer where it is the one the controller imported, and its vault key where nothing kept is opened by it. A run
again goes on from the first VM not settled."""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import IO, Any, Final

from claude_vm.control import names
from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import Line

TAKEN: Final = "taken"
GONE_FIELD: Final = "gone"
UNACCOUNTED_FIELD: Final = "unaccounted"
TAKING: Final = "Proving {machine} through the controller: it signs with the fleet key, then keeps that key alone."
TOOK: Final = "{machine} answers to the fleet key alone."
UNTAKEN: Final = "{machine} keeps the person's key: {why}."
PROVING: Final = "Proving {machine} again through the controller: it was taken, and is to keep the fleet key alone."
STILL: Final = "{machine} still answers to the fleet key alone."
RETAKEN: Final = (
    "{machine} let in a key beside the fleet key again, put back since it was taken: it is taken again, and answers"
    " to the fleet key alone."
)
UNPROVEN: Final = "{machine} was taken, but that it still keeps the fleet key alone is not proven: {why}."
GOES_ON: Final = (
    "Still to take, keeping the person's key: {names}; this computer keeps the fleet's vault until each is taken, and"
    " {take} goes on from the first once what each line above names is cleared: the controller reached, its hold"
    " lifted."
)
HELD_LIFTS: Final = (
    "{take} goes on once that hold is lifted, and is refused the same until then: {give_up} at the computer that holds"
    " it lifts it, or holds it for {rekey} there where that retire's hand-back owes a re-key, and {lift} with that"
    " computer's name, at any computer and a person's approval, lifts it without its word"
)
REKEY_LIFTS: Final = (
    "{rekey} at the computer that gave its retire up re-keys its store at a person's approval and lifts the hold, and"
    " {take} then goes on; run again before, it is refused the same"
)
GONE_SAID: Final = "{machine} is no longer in the controller's fleet, so it is left out of the take."
UNACCOUNTED_SAID: Final = (
    "{machine} is reached as vm_user's own account, so it keeps the person's key: nothing is taken off it, now or"
    " again."
)
UNACCOUNTED_KEPT: Final = (
    "{count} of the fleet's VMs are reached as vm_user's own account, so they keep the person's key and this computer"
    " keeps the fleet's vault: a fleet is taken where vm_automation_user names an account of its own."
)
UNIMPORTED: Final = (
    "The controller has imported no export of this computer's yet, so no VM is taken and this computer keeps the"
    " fleet's vault: the hand-over's last step imports it, writing the export again where it is missing, once {control}"
    " is run again here."
)
VAULT_CHANGED: Final = (
    "Every VM the hand-over handed answers to the fleet key alone, but this computer's vault {vault} is not the one the"
    " controller imported, so it stays: set what changed since on the controller, then remove it."
)
VAULT_CHANGED_ALONE: Final = (
    "This computer's vault {vault} is not the one the controller imported, so it stays: set what changed since on the"
    " controller, then remove it."
)
UNVAULTED: Final = "Every VM the hand-over handed answers to the fleet key alone: this computer's vault {vault} is gone"
UNVAULTED_ALONE: Final = "The controller holds the vault it imported: this computer's vault {vault} is gone"
KEY_GONE: Final = ", and its vault key {key} is gone too, since it opens nothing kept here."
KEY_KEPT: Final = "; its vault key {key} stays, since {why}."
KEY_UNREAD: Final = "; its vault key stays, since where it lies is not read ({why})."
KEY_SET: Final = "vault_key_file or vault_key_command names it"
LEFT_TO_HAND: Final = (
    "The adopted machines {names} are still to hand over, so this computer's vault {vault} and its key stay until the"
    " run that hands the last of them over: {control} goes on from them."
)
LEFT_TO_HAND_ONE: Final = (
    "The adopted machine {names} is still to hand over, so this computer's vault {vault} and its key stay until the"
    " run that hands it over: {control} goes on from it."
)
EXPORT_KEYED: Final = "the export {export} may be opened by it"
KEYED_EXPORT: Final = "an export init --export --recipient wrote was sealed to it, and opens with it alone"
UNEXPORTED: Final = "no export of the hand-over's is kept to say it opens nothing"
UNREMOVED: Final = "error: {file} could not be removed ({why}): remove it"
UNSAID: Final = "the job ended {state}, and said no more"
UNKEPT: Final = (
    "its take ended, but the controller's list of the VMs taken does not hold it yet, so it is asked again at the next"
    " take"
)
KEPT_TRIES: Final = 20
PLACED_MOST: Final = 300.0
PLACED_EVERY: Final = 5.0
PLACED_WAIT: Final = (
    "The controller's status reads have given it no address yet: its first read is under way, so the take waits for"
    " one to land, {most} s at most."
)
KEPT_EVERY: Final = 0.25
TAKE_LINE: Final = Line("control", {"word": "take"}, host_flag="")


def take(
    controller: state.Controller,
    control_dir: Path,
    home: Any,
    environ: Mapping[str, str],
    *,
    connect: Callable[[state.Controller, Path], transport.Session] = transport.connect,
    err: IO[str],
) -> tuple[bool, list[str]]:
    """Each VM left taken, in the order handed, then the vault removed where every one is (unvaulted) and the record
    hands no machine over still, once the controller imported the export (imported): whether every one is, and the
    lines that say so; a VM recorded taken is taken again first, and named where a key beside the fleet key was let
    in again (card L19c). KeyboardInterrupt where a second Ctrl-C stops a job's following."""
    from claude_vm import checks
    from claude_vm.control import bootstrap

    kept = bootstrap.recorded(controller.folder) or {}
    handed = [each for each in kept.get("handed", []) if checks.HOST_KEY_ALIAS_RE.fullmatch(str(each))]
    if not kept.get("imported"):
        return False, [printer.said(UNIMPORTED, {"control": Line("control", {}, host_flag="")})]
    lines: list[str] = []
    left, settled = list[str](), {field: set(kept.get(field, [])) for field in (TAKEN, GONE_FIELD, UNACCOUNTED_FIELD)}
    for machine in handed:
        shown, again = named(kept, machine), machine in settled[TAKEN]
        if machine in settled[GONE_FIELD]:
            continue
        if machine in settled[UNACCOUNTED_FIELD]:
            lines.append(UNACCOUNTED_SAID.format(machine=shown))
            continue
        print((PROVING if again else TAKING).format(machine=shown), file=err, flush=True)
        end = _one(controller, control_dir, machine, connect, err)
        if isinstance(end, Settled):
            _kept_as(controller.folder, end.field, machine)
            settled[end.field].add(machine)
            said = STILL if again and end == TOOK_END else TOOK if end == RETOOK and not again else end.said
            lines.append(said.format(machine=shown))
        else:
            left.append(shown)
            lines.append((UNPROVEN if again else UNTAKEN).format(machine=shown, why=end.rstrip(".")))
    if left:
        return False, [*lines, goes_on(left)]
    if unaccounted := settled[UNACCOUNTED_FIELD] & set(handed):
        return True, [*lines, UNACCOUNTED_KEPT.format(count=len(unaccounted))]
    if left_to_hand := _handing(home):
        from claude_vm.fleet import sealed

        filled = {"names": ", ".join(left_to_hand), "vault": sealed.path(home), "control": Line("control", {})}
        return True, [*lines, printer.said(LEFT_TO_HAND if len(left_to_hand) > 1 else LEFT_TO_HAND_ONE, filled)]
    return True, [*lines, unvaulted(home, kept, environ)]


def goes_on(left: Sequence[str]) -> str:
    """GOES_ON of the VMs left to take, as the take names them (named): the hand-over's end and NEXT STEPS say it."""
    return printer.said(GOES_ON, {"names": ", ".join(left), "take": TAKE_LINE})


def owed(folder: Path) -> tuple[str, ...]:
    """untaken of folder, none where its bootstrap record is not control's, which control's own runs refuse."""
    from claude_vm.control import bootstrap

    try:
        return untaken(folder)
    except bootstrap.Refused:
        return ()


def untaken(folder: Path) -> tuple[str, ...]:
    """The VMs folder's bootstrap record keeps handed and none of taken, gone or unaccounted, as the take names them
    (named), once the controller imported the export; none before, where the take names none either."""
    from claude_vm import checks
    from claude_vm.control import bootstrap

    kept = bootstrap.recorded(folder) or {}
    settled = {each for field in (TAKEN, GONE_FIELD, UNACCOUNTED_FIELD) for each in kept.get(field, [])}
    handed = [each for each in kept.get("handed", []) if checks.HOST_KEY_ALIAS_RE.fullmatch(str(each))]
    return tuple(named(kept, each) for each in handed if each not in settled) if kept.get("imported") else ()


def named(kept: Mapping[str, Any], identity: str) -> str:
    """identity as the take says it: "<name> (<identity>)", its name the one bootstrap.json kept as it was handed
    (bootstrap.HANDED_NAMES, card L67), or the identity alone where none of one line was kept."""
    from claude_vm.control import bootstrap

    name = kept.get(bootstrap.HANDED_NAMES, {}).get(identity)
    plain = isinstance(name, str) and name.isprintable() and name.strip() == name and 0 < len(name) <= 63
    return f"{name} ({identity})" if plain else identity


def _handing(home: Any) -> tuple[str, ...]:
    """The machines the fleet's record at home still hands over (review 663's H2: the vault stays for them)."""
    from claude_vm.fleet import record as records

    held = records.read(home)
    return held.handing_over.machines if held is not None and held.handing_over is not None else ()


def word(controller: state.Controller, control_dir: Path, home: Any, environ: Mapping[str, str]) -> int:
    """control take: take's lines said, the exit status done where every VM is settled, else failed."""
    import sys

    from claude_vm.fleet import record as records
    from claude_vm.schema.words import EXITS

    try:
        every, lines = take(controller, control_dir, home, environ, err=sys.stderr)
    except KeyboardInterrupt:
        return EXITS["cancelled"]
    except records.Refused as refused:
        print(refused, file=sys.stderr)
        return EXITS["refused"]
    for line in lines:
        print(line, file=sys.stdout if every else sys.stderr)
    return EXITS["done" if every else "failed"]


@dataclass(frozen=True)
class Settled:
    """How a take ended settled: the record's field it is kept in, and what is said of it."""

    field: str
    said: str


TOOK_END: Final = Settled(TAKEN, TOOK)
RETOOK: Final = Settled(TAKEN, RETAKEN)
GONE: Final = Settled(GONE_FIELD, GONE_SAID)
UNACCOUNTED: Final = Settled(UNACCOUNTED_FIELD, UNACCOUNTED_SAID)


def _one(
    controller: state.Controller,
    control_dir: Path,
    machine: str,
    connect: Callable[[state.Controller, Path], transport.Session],
    err: IO[str],
) -> str | Settled:
    """machine's take started and followed to its end: how it settled (TOOK_END, RETOOK where it took a line out,
    GONE, UNACCOUNTED), else why, the job's own last word or the controller's."""
    from claude_vm.control import retire
    from claude_vm.control.client import follow, remote
    from claude_vm.control.job import take as taking
    from claude_vm.control.service import api

    sessions: list[transport.Session] = []

    def reopen() -> transport.Session:
        sessions.append(connect(controller, control_dir))
        return sessions[-1]

    events: list[Mapping[str, object]] = []
    params = {"machine": machine, remote.REQUEST_ID: secrets.token_hex(16)}
    try:
        job, session, cancel = _placed(params, reopen, err)
        ended = follow.follow(job, events.append, reopen, session, cancel=cancel, say=partial(print, file=err))
    except transport.Answered as answered:
        refused = f"the controller refused {names.TAKE_MACHINE}: {answered.message}"
        lifts = {api.HELD: HELD_LIFTS, api.REKEYING: REKEY_LIFTS}.get(answered.code)
        if lifts is not None:
            lines = {"rekey": retire.REKEY_LINE, "give_up": retire.GIVE_UP_LINE, "lift": retire.LIFT_LINE}
            return f"{refused.rstrip('.')}; {printer.said(lifts, {**lines, 'take': TAKE_LINE})}"
        return GONE if answered.code == taking.GONE else refused
    except transport.Skewed as skewed:
        return str(skewed).removeprefix("error: ")
    except (transport.Lost, remote.Unasked, remote.Unknown) as error:
        return f"the controller did not answer {names.TAKE_MACHINE} ({error})"
    finally:
        for each in sessions:
            each.close()
    if ended.stopped:
        raise KeyboardInterrupt
    if ended.state == "succeeded" and any(each.get("kind") == taking.UNACCOUNTED for each in events):
        return UNACCOUNTED
    if ended.state == "succeeded":
        took = [each.get("data") for each in events if each.get("kind") == taking.TAKEN]
        removed = sum(int(data.get(taking.REMOVED) or 0) for data in took if isinstance(data, Mapping))
        settled = _kept_there(reopen, machine)
        return RETOOK if settled == TOOK_END and removed else settled
    if ended.skewed or ended.lost:
        return ended.skewed or ended.lost
    ends = [str(each.get("text")) for each in events if each.get("kind") == "end" and not each.get("machine")]
    return (ends[-1] if ends else "").removeprefix("Refused: ") or UNSAID.format(state=ended.state)


def _placed(
    params: Mapping[str, str], reopen: Callable[[], transport.Session], err: IO[str]
) -> tuple[str, transport.Session, Any]:
    """The take's job started, asked again PLACED_EVERY seconds apart for PLACED_MOST at most, said once, while the
    controller refuses it for no status read having landed with the machine's address (signins.UNPLACED): the first
    read of a hand-over's last step may land after its takes are asked (L43's sitting, card L19c)."""
    import time

    from claude_vm.control.client import remote
    from claude_vm.control.service.signins import UNPLACED

    end, said = time.monotonic() + PLACED_MOST, False
    while True:
        try:
            return remote._start(names.TAKE_MACHINE, params, reopen(), reopen)
        except transport.Answered as answered:
            if answered.code != UNPLACED or time.monotonic() >= end:
                raise
            if not said:
                print(PLACED_WAIT.format(most=round(PLACED_MOST)), file=err, flush=True)
                said = True
        time.sleep(PLACED_EVERY)


def _kept_there(reopen: Callable[[], transport.Session], machine: str) -> str | Settled:
    """TOOK_END once the controller's list of the VMs taken holds machine, read back (api.TAKEN; review 649's L3),
    asked KEPT_TRIES times, KEPT_EVERY seconds apart; UNKEPT where it never does, or the controller's own word."""
    import time

    from claude_vm.control.service import api

    session = reopen()
    try:
        for _ in range(KEPT_TRIES):
            answer = session.call(api.TAKEN, {"machine": machine})
            if isinstance(answer, Mapping) and answer.get("taken") is True:
                return TOOK_END
            time.sleep(KEPT_EVERY)
    except transport.Answered as answered:
        return f"the controller refused {api.TAKEN}: {answered.message}"
    except transport.Lost as error:
        return f"the controller did not answer {api.TAKEN} ({error})"
    finally:
        session.close()
    return UNKEPT


def _kept_as(folder: Path, field: str, machine: str) -> None:
    """machine kept in folder's bootstrap record under field (TAKEN, GONE_FIELD, UNACCOUNTED_FIELD)."""
    from claude_vm import store as atomic
    from claude_vm.control import bootstrap

    said = bootstrap.recorded(folder)
    if said is not None and machine not in said.get(field, []):
        written = {**said, field: [*said.get(field, []), machine]}
        atomic.replace(folder / bootstrap.RECORD, json.dumps(written, indent=2) + "\n", 0o600)


def unvaulted(home: Any, kept: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    """The fleet's vault at home removed where it is the one the controller imported (kept's imported_vault), then its
    vault key where it lies at the fleet's own place, no export was sealed to it (keyed_export) and the export kept is
    sealed with a passphrase, so opened by nothing of the key's (Q4 of card L19c): the line, which names the VMs only
    where kept's handed holds one."""
    from claude_vm import checks
    from claude_vm.control import bootstrap
    from claude_vm.fleet import overrides, paths, sealed, vaultkey

    vault = sealed.path(home)
    vms = any(checks.HOST_KEY_ALIAS_RE.fullmatch(str(each)) for each in kept.get("handed", []))
    try:
        with sealed.held(home):
            if vault.exists() and sealed.digest(home) != kept.get("imported_vault"):
                return (VAULT_CHANGED if vms else VAULT_CHANGED_ALONE).format(vault=vault)
            vault.unlink(missing_ok=True)
    except (sealed.Refused, OSError) as error:
        return UNREMOVED.format(file=vault, why=getattr(error, "strerror", None) or str(error))
    said = (UNVAULTED if vms else UNVAULTED_ALONE).format(vault=vault)
    try:
        values = overrides.resolve(home, None, environ=environ)
        key_file, key_command = overrides.vault_key(values)
        key = vaultkey.place(home, key_file, environ=environ)
        named = values["vault_key_file"].layer != overrides.DEFAULT
    except (overrides.Refused, paths.Refused, vaultkey.Misplaced) as error:
        return said + KEY_UNREAD.format(why=str(error).removeprefix("error: ").rstrip("."))
    why = KEYED_EXPORT if kept.get(bootstrap.KEYED) is True else _keyed(kept.get("export"))
    if why:
        return said + KEY_KEPT.format(key=key, why=why)
    try:
        gone = vaultkey.taken_out(home, key_file if named else None, key_command, environ=environ)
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
