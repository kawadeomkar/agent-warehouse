"""init --rekey's handler (§16.4): this computer's public key added to each VM's cloud-init keys in Proxmox (sshkeys)
with the digest of the read the VM was owned on, and each that runs restarted by Proxmox, whose start puts it there (one
that holds it untaken, restarted alone); a stopped one takes it at its next start. What that does is said and the names
typed at a terminal first, as init's run under the fleet's lock. A machine machines.yml lists refuses the run by name
before anything else: its key is the person's to put there."""

from __future__ import annotations

import dataclasses
import os
import sys
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..fleet import hosts, overrides, paths, registry, sealed
from ..guest.keys import Key, parsed
from ..hosts import model
from ..pve.client import DigestMismatch, ProxmoxError, Stopped, Unsent
from ..schema.printer import line, said
from ..schema.words import EXITS, Line
from ..text import banner, one_line
from ..vendors.transport import TransportError, Unknown
from . import adoption, confirm, fleet

if TYPE_CHECKING:
    from ..runs.attached import Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
TITLE = "CONFIRM KEY"
NO_KEY = (
    "error: this computer has no public key at {file} to put on the VMs: make one with ssh-keygen -t ed25519, then run"
    " {line} again"
)
NOT_A_KEY = "error: {file} holds no public key ssh reads (its type, then its key in base64): nothing was changed"
NO_NAMES = "error: {line} names no VM: give the VMs' names, comma-separated"
NO_TERMINAL = (
    "error: nothing was changed: {line} says what it does and takes the VMs' names typed at a terminal, and there is"
    " none here"
)
HEAD = "This puts this computer's key, {key}, on {names}{on}, through the cloud-init keys Proxmox gives them:"
RUNS = "{name} runs: Proxmox restarts it, which ends whatever runs there now, Claude Code's work among it."
AGAIN = (
    "{name} runs, and its cloud-init keys hold this key already, which its cloud-init has not taken: nothing is"
    " written, and Proxmox restarts it, which ends whatever runs there now, Claude Code's work among it."
)
STOPPED = "{name} is stopped: it takes the key at its next start."
UNREAD = "{name}: whether it runs could not be read ({why}): it takes the key at its next start by Proxmox."
OTHERS = "{name}'s cloud-init keys hold {count} besides, which each start puts back too: {fingerprints}."
GUIDE = (
    "A lost computer's key among them is taken out of the VM's cloud-init keys as the lost-computer guide's section 6,"
    " The lost key out of Proxmox's copy, says."
)
INSTANCE = (
    "Each start that takes the key is a new cloud-init instance, which adds the keys Proxmox lists to the account,"
    " removing none, and runs cloud-init's user, password and package steps again. A VM whose first deploy finished"
    " keeps its SSH host keys; one that never finished it may come back with new host keys, which this computer then"
    " refuses. The password is put back to Proxmox's own, where Proxmox holds one. The package step may fail on a"
    " configured VM: the next configure says so and goes on past it."
)
THERE = "{name} has this key among its cloud-init keys already: nothing is written to it, and it is not restarted."
DECLINED = "Nothing was changed: the names typed are not the VMs'"
WRITTEN = "the key is written"
HELD = "its cloud-init keys held the key already"
RESTARTED = "{name}: {done}, and Proxmox restarted it: it holds the key once it has booted."
WRITTEN_STOPPED = "{name}: the key is written: it takes it at its next start."
CHANGED = (
    "{name}: not written - its configuration changed since it was read, so Proxmox wrote nothing: run {line} again to"
    " read it anew."
)
NOT_WRITTEN = "{name}: not written - {why}."
UNKNOWN = (
    "{name}: whether the key was written is unknown - {why}: run {line} again, which reads its keys anew and restarts"
    " it where it holds the key and runs."
)
NOT_RESTARTED = (
    "{name}: {done}, but Proxmox's restart of it failed ({why}): it takes the key at its next start, so restart it in"
    " the Proxmox web interface."
)
UNSENT = "{name}: {done}, but it was not restarted, since the run was stopped: run {line} again to restart it."
UNFOLLOWED = (
    "{name}: {done}, and Proxmox's restart of it was sent; the run stopped before it ended, so it may still be under"
    " way: it holds the key once it has booted."
)
AUTOMATION = (
    "vm_automation_user is set, so the key reaches the account {user} alone: {line} puts the keys vm_ssh_public_keys"
    " lists in vm_user's, which the alias, the editor and the sign-ins use."
)

# §16.11
TAKING = "taking_over"


@dataclasses.dataclass(frozen=True)
class Planned:
    """One VM of the run: its target, owned; its cloud-init keys as they will be written (keys, "" where this key is
    among them already); whether it runs, from its own endpoint (unread: why not read); restart, where it runs and holds
    the key that its cloud-init has not taken; and the fingerprints of the other keys its cloud-init keys hold."""

    target: fleet.Target
    keys: str
    running: bool
    unread: str = ""
    restart: bool = False
    others: tuple[str, ...] = ()

    @property
    def acts(self) -> bool:
        return bool(self.keys) or self.restart


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def _said(ctx: Context, text: str) -> None:
    ctx.emit("step", None, text)
    print(text)


def _key(text: str) -> Key:
    """The key a public key's line holds, read as sshd reads a line of authorized_keys; ValueError where none."""
    found = parsed(text)
    if found is None:
        raise ValueError("a public key is its type, then its key in base64, which names that type")
    return found


def _lines(sshkeys: str) -> list[str]:
    return [each for each in urllib.parse.unquote(sshkeys).splitlines() if each.strip()]


def keys_with(sshkeys: str, key: str) -> str:
    """The cloud-init keys Proxmox keeps (sshkeys, percent-encoded, as its configuration gives them), decoded, with key
    added as a line of its own; "" where a line, not commented out, holds key already, under any comment."""
    mine, lines = _key(key), _lines(sshkeys)
    return "" if any(parsed(each) == mine for each in lines) else "\n".join([*lines, key])


def others(sshkeys: str, key: str) -> tuple[str, ...]:
    """The fingerprints of the keys sshkeys holds but key, once each."""
    mine = _key(key)
    found = [parsed(each) for each in _lines(sshkeys)]
    return tuple(dict.fromkeys(each.fingerprint for each in found if each is not None and each != mine))


def shown(key: str) -> str:
    """key as the plan names it: its type, its SHA256 fingerprint and its comment, made one line."""
    mine = _key(key)
    comment = key.split(mine.data, 1)[1].strip()
    return one_line(f"{mine.type} {mine.fingerprint}" + (f" ({comment})" if comment else ""), None)


def question(planned: Sequence[Planned], key: str, host: str = "") -> str:
    """What the run does, said for each VM, under the block, then what to type."""
    acting = [each for each in planned if each.acts]
    names = ", ".join(one_line(each.target.name, None) for each in acting)
    on = f" on {one_line(host, None)}" if host else ""
    body = [HEAD.format(key=shown(key), names=names, on=on)]
    for each in acting:
        name = one_line(each.target.name, None)
        if each.unread:
            body.append(UNREAD.format(name=name, why=each.unread))
        elif each.restart:
            body.append(AGAIN.format(name=name))
        else:
            body.append((RUNS if each.running else STOPPED).format(name=name))
        if each.others:
            count = "one other key" if len(each.others) == 1 else f"{len(each.others)} other keys"
            body.append(OTHERS.format(name=name, count=count, fingerprints=", ".join(each.others)))
    if any(each.others for each in acting):
        body.append(GUIDE)
    body.append(INSTANCE)
    typed = "its name" if len(acting) == 1 else "their names"
    return banner(body, TITLE) + f"Type {typed} to continue:"


def taken_over(host: fleet.Host) -> bool:
    """Whether host's record's retire's list is a take-over's: control's record of its steps (paths.retire_record)
    keeps TAKING for the controller the list is of (control/take_over.py, card L25d)."""
    import json

    listing = host.fleet.retiring
    if listing is None:
        return False
    try:
        said = json.loads(paths.retire_record(host.home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("controller") == listing.controller and said.get(TAKING) is True


def planned(host: fleet.Host, names: Sequence[str], key: str) -> list[Planned]:
    """Each VM of names read as a change reads it (fleet.requested; Refused before anything is changed), one still on
    a take-over's retire's list among them (past_retire where taken_over: the key is added, none taken; card L25d),
    with its cloud-init keys, whether it runs, and, where it runs and they hold key, whether its drive holds it."""
    found = fleet.requested(host, tuple(names), change=True, addresses=False, past_retire=taken_over(host))
    each = []
    for target in adoption.kept(None, found.targets):
        config = host.client.config(target.node, target.vmid)
        sshkeys = str(config.values.get("sshkeys") or "")
        written = keys_with(sshkeys, key)
        restart = False
        if not written and target.running and not target.runs_unread:
            drive = host.client.cloudinit(target.node, target.vmid)
            taken = drive["sshkeys"].value if "sshkeys" in drive else ""
            restart = keys_with(taken, key) != ""
        each.append(Planned(target, written, target.running, target.runs_unread, restart, others(sshkeys, key)))
    return each


def _automation(host: fleet.Host) -> str:
    value = host.values.get("vm_automation_user")
    return str(value.value or "") if value is not None else ""


async def put(
    ctx: Context,
    host: fleet.Host,
    planned_ones: Sequence[Planned],
    key: str,
    again: Line,
    on: str = "",
    host_flag: str = "",
    left: list[str] | None = None,
) -> int:
    """The plan said (on: the host, where the fleet has several) and the names asked for, then each VM's keys written
    and each that runs restarted, one after another (host_flag: the --host typed), each VM not done added to left: the
    exit status (declined: refused, nothing changed; any VM not done: failed)."""
    from ..runs import ask

    missed = left if left is not None else []

    for each in planned_ones:
        if not each.acts:
            _said(ctx, THERE.format(name=one_line(each.target.name, None)))
    acting = [each for each in planned_ones if each.acts]
    if not acting:
        return EXITS["done"]
    names = [each.target.name for each in acting]
    answer = str(await ask.ask(ctx, question(planned_ones, key, on), ""))
    differs = confirm.names(answer.strip(), names) if answer.strip() else "nothing was typed"
    if differs:
        _said(ctx, f"{DECLINED}: {differs}.")
        ctx.decline(f"{DECLINED}: {differs}.")
        missed.extend(names)
        return EXITS["refused"]
    done, reached = True, list[str]()
    for index, each in enumerate(acting):
        if ctx.cancelled.is_set():
            missed.extend(names[index:])
            return EXITS["cancelled"]
        if await _one(ctx, host, each, again):
            reached.append(each.target.name)
        else:
            done = False
            missed.append(each.target.name)
    user = _automation(host)
    if user and reached:
        configure = Line("deploy", {"names": reached, "only": "configure"}, host_flag=host_flag)
        _said(ctx, said(AUTOMATION, {"user": one_line(user, None), "line": configure}))
    return EXITS["done"] if done else EXITS["failed"]


async def _one(ctx: Context, host: fleet.Host, each: Planned, again: Line) -> bool:
    """One VM's keys written with the digest of the read it was owned on, where they lack the key, then its restart
    where it runs: whether all was done, each outcome said."""
    import asyncio

    name = one_line(each.target.name, None)
    owned = each.target.owned
    assert owned is not None
    if each.keys:
        try:
            await asyncio.to_thread(host.client.write_config, owned, {"sshkeys": each.keys})
        except DigestMismatch:
            _said(ctx, said(CHANGED, {"name": name, "line": again}))
            return False
        except Unknown as error:
            _said(ctx, said(UNKNOWN, {"name": name, "why": one_line(str(error), None), "line": again}))
            return False
        except (ProxmoxError, TransportError) as error:
            _said(ctx, NOT_WRITTEN.format(name=name, why=one_line(str(error), None)))
            return False
        if not each.running:
            _said(ctx, WRITTEN_STOPPED.format(name=name))
            return not each.unread
    done = WRITTEN if each.keys else HELD
    try:
        task = await asyncio.to_thread(host.client.reboot, owned, ctx.stopping)
    except Unsent:
        _said(ctx, said(UNSENT, {"name": name, "done": done, "line": again}))
        return False
    except (ProxmoxError, TransportError) as error:
        _said(ctx, NOT_RESTARTED.format(name=name, done=done, why=one_line(str(error), None)))
        return False
    try:
        await asyncio.to_thread(host.client.follow, task, None, ctx.stopping)
    except Stopped:
        _said(ctx, UNFOLLOWED.format(name=name, done=done))
        return False
    except (ProxmoxError, TransportError) as error:
        _said(ctx, NOT_RESTARTED.format(name=name, done=done, why=one_line(str(error), None)))
        return False
    _said(ctx, RESTARTED.format(name=name, done=done))
    return True


def rekey(run: Any, **values: object) -> int:
    """init --rekey's handler: the names and this computer's key held, a listed machine refused by name, then at a
    terminal the VMs read, the plan said, the names typed and each VM's keys written, as init's run. The exit status."""
    environ = dict(os.environ)
    names = list(dict.fromkeys(part for part in str(values.get("rekey") or "").split(",") if part))
    host_flag = str(values.get("host") or "")
    if not names:
        return _refused(said(NO_NAMES, {"line": Line("init", {"rekey": str(values.get("rekey") or "")})}))
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        machines = fleet.listed_refusal("init", {"names": names, "host": host_flag}, fleet.listed(home, names))
        file = paths.user_home(environ) / ".ssh" / "id_ed25519.pub"
        mine = registry.this_computers_key(user_home=paths.user_home(environ))
    except (fleet.Refused, paths.Refused) as error:
        return _refused(str(error))
    if machines is not None:
        return _refused(machines)
    again = Line("init", {"rekey": ",".join(names), **({"host": host_flag} if host_flag else {})})
    if not mine:
        return _refused(said(NO_KEY, {"file": one_line(str(file), None), "line": again}))
    try:
        _key(mine[0])
    except ValueError:
        return _refused(NOT_A_KEY.format(file=one_line(str(file), None)))
    from .. import runs
    from ..runs import ask, locks, textlog

    if ask.terminal() is None:
        return _refused(said(NO_TERMINAL, {"line": again}))
    try:
        layout = hosts.Layout(home, environ)
        reached = hosts.reach(layout, model.Request(host=host_flag, names=tuple(names)))
        on = reached.host.name if layout.many() else ""
    except hosts.Refused as error:
        return _refused(str(error))

    async def body(ctx: Context) -> int:
        import asyncio
        import contextlib

        try:
            host = await asyncio.to_thread(fleet.open_for_run, home, reached, (), environ, aside=contextlib.nullcontext)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(str(error))
        with host:
            try:
                each = await asyncio.to_thread(planned, host, names, mine[0])
            except (fleet.Refused, ProxmoxError, TransportError) as error:
                return _refused(one_line(str(error), None))
            return await put(ctx, host, each, mine[0], again, on, host_flag)

    draft = runs.Draft(
        paths.jobs_dir(home),
        "init",
        line("init", values, refused=True),
        reached.host.name,
        [],
        {"kind": "terminal"},
        True,
        values=values,
        logs=textlog.logs(home, run),
    )
    try:
        return runs.run(draft, body)
    except locks.Held as held:
        return _refused(held.sentence)
