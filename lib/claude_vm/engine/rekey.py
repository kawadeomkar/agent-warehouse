"""init --rekey's handler (§16.4): this computer's public key added to each VM's cloud-init keys in Proxmox (sshkeys),
written with the digest of the read the VM was owned on, and each that runs restarted by Proxmox, whose start puts it
there; one that is stopped takes it at its next start. What that does is said and the VMs' names typed at a terminal
first, as init's run under the fleet's lock. A machine machines.yml lists refuses the run by name before anything else:
its key is the person's to put there."""

from __future__ import annotations

import base64
import binascii
import dataclasses
import os
import sys
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..fleet import hosts, overrides, paths, registry, sealed
from ..hosts import model
from ..pve.client import DigestMismatch, ProxmoxError, Stopped
from ..schema.printer import line, said
from ..schema.words import EXITS, Line
from ..text import banner, one_line
from ..vendors.transport import TransportError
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
HEAD = "This adds this computer's key, {key}, to the cloud-init keys Proxmox gives {names}{on}:"
RUNS = "{name} runs: Proxmox restarts it, which ends whatever runs there now, Claude Code's work among it."
STOPPED = "{name} is stopped: it takes the key at its next start."
UNREAD = "{name}: whether it runs could not be read ({why}): it takes the key at its next start by Proxmox."
INSTANCE = (
    "Each start that takes the key is a new cloud-init instance, which runs cloud-init's user, password and package"
    " steps again; the SSH host keys are kept by the drop-in layer 1 writes at configure."
)
THERE = "{name} has this key among its cloud-init keys already: nothing is written to it, and it is not restarted."
DECLINED = "Nothing was changed: the names typed are not the VMs'"
WRITTEN_RESTARTED = "{name}: the key is written and Proxmox restarted it, which put the key there."
WRITTEN_STOPPED = "{name}: the key is written: it takes it at its next start."
CHANGED = (
    "{name}: not written - its configuration changed since it was read, so Proxmox wrote nothing: run {line} again to"
    " read it anew."
)
NOT_WRITTEN = "{name}: not written - {why}."
NOT_RESTARTED = (
    "{name}: the key is written, but Proxmox's restart of it {why}: it takes the key at its next start, so restart it"
    " in the Proxmox web interface."
)
UNFOLLOWED = "was sent and the run stopped before it ended"


@dataclasses.dataclass(frozen=True)
class Planned:
    """One VM of the run: its target, owned; its cloud-init keys as they will be written (keys, "" where this key is
    among them already); and whether it runs, from its own endpoint (unread: why that could not be read)."""

    target: fleet.Target
    keys: str
    running: bool
    unread: str = ""


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def _said(ctx: Context, text: str) -> None:
    ctx.emit("step", None, text)
    print(text)


def key_of(text: str) -> tuple[str, bytes, str]:
    """A public key's line as ssh reads one: its type, its key's bytes and its comment ("" for none); ValueError where
    text is none."""
    words = text.split()
    if len(words) < 2:
        raise ValueError("a public key is its type, then its key in base64")
    try:
        blob = base64.b64decode(words[1], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("a public key's second word is its key in base64") from None
    if not blob:
        raise ValueError("a public key's second word is its key in base64")
    return words[0], blob, " ".join(words[2:])


def keys_with(sshkeys: str, key: str) -> str:
    """The cloud-init keys Proxmox keeps (sshkeys, percent-encoded, as its configuration gives them), decoded, with key
    added as a line of its own; "" where a line holds key's base64 already."""
    lines = [each for each in urllib.parse.unquote(sshkeys).splitlines() if each.strip()]
    if any(key.split()[1] in each.split() for each in lines):
        return ""
    return "\n".join([*lines, key])


def shown(key: str) -> str:
    """key as the plan names it: its type, its SHA256 fingerprint and its comment, made one line."""
    from ..guest.keys import fingerprint_of

    kind, blob, comment = key_of(key)
    return one_line(f"{kind} {fingerprint_of(blob)}" + (f" ({comment})" if comment else ""), None)


def question(planned: Sequence[Planned], key: str, host: str = "") -> str:
    """What the run does, said for each VM, under the block, then what to type."""
    written = [each for each in planned if each.keys]
    names = ", ".join(one_line(each.target.name, None) for each in written)
    on = f" on {one_line(host, None)}" if host else ""
    body = [HEAD.format(key=shown(key), names=names, on=on)]
    for each in written:
        name = one_line(each.target.name, None)
        if each.unread:
            body.append(UNREAD.format(name=name, why=each.unread))
        else:
            body.append((RUNS if each.running else STOPPED).format(name=name))
    body.append(INSTANCE)
    typed = "its name" if len(written) == 1 else "their names"
    return banner(body, TITLE) + f"Type {typed} to continue:"


def planned(host: fleet.Host, names: Sequence[str], key: str) -> list[Planned]:
    """Each VM of names read as a change reads it (fleet.requested; Refused before anything is changed), with its
    cloud-init keys and whether it runs."""
    found = fleet.requested(host, tuple(names), change=True, addresses=False)
    each = []
    for target in adoption.kept(None, found.targets):
        config = host.client.config(target.node, target.vmid)
        keys = keys_with(str(config.values.get("sshkeys") or ""), key)
        each.append(Planned(target, keys, target.running, target.runs_unread))
    return each


async def put(
    ctx: Context, host: fleet.Host, planned_ones: Sequence[Planned], key: str, again: Line, on: str = ""
) -> int:
    """The plan said (on: the host, where the fleet has several) and the names asked for, then each VM's keys written
    and each that runs restarted, one after another: the exit status (declined: refused, nothing changed; any VM not
    done: failed)."""
    from ..runs import ask

    for each in planned_ones:
        if not each.keys:
            _said(ctx, THERE.format(name=one_line(each.target.name, None)))
    written = [each for each in planned_ones if each.keys]
    if not written:
        return EXITS["done"]
    names = [each.target.name for each in written]
    answer = str(await ask.ask(ctx, question(planned_ones, key, on), ""))
    differs = confirm.names(answer.strip(), names) if answer.strip() else "nothing was typed"
    if differs:
        _said(ctx, f"{DECLINED}: {differs}.")
        ctx.decline(f"{DECLINED}: {differs}.")
        return EXITS["refused"]
    done = True
    for each in written:
        if ctx.cancelled.is_set():
            return EXITS["cancelled"]
        done = await _one(ctx, host, each, again) and done
    return EXITS["done"] if done else EXITS["failed"]


async def _one(ctx: Context, host: fleet.Host, each: Planned, again: Line) -> bool:
    """One VM's keys written with the digest of the read it was owned on, then its restart where it runs: whether both
    were done, each outcome said."""
    import asyncio

    name = one_line(each.target.name, None)
    owned = each.target.owned
    assert owned is not None
    try:
        await asyncio.to_thread(host.client.write_config, owned, {"sshkeys": each.keys})
    except DigestMismatch:
        _said(ctx, said(CHANGED, {"name": name, "line": again}))
        return False
    except (ProxmoxError, TransportError) as error:
        _said(ctx, NOT_WRITTEN.format(name=name, why=one_line(str(error), None)))
        return False
    if not each.running:
        _said(ctx, WRITTEN_STOPPED.format(name=name))
        return not each.unread
    try:
        task = await asyncio.to_thread(host.client.reboot, owned)
        await asyncio.to_thread(host.client.follow, task, None, ctx.stopping)
    except Stopped:
        _said(ctx, NOT_RESTARTED.format(name=name, why=UNFOLLOWED))
        return False
    except (ProxmoxError, TransportError) as error:
        _said(ctx, NOT_RESTARTED.format(name=name, why=f"failed ({one_line(str(error), None)})"))
        return False
    _said(ctx, WRITTEN_RESTARTED.format(name=name))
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
        machines = fleet.listed_refusal("init", {"names": names}, fleet.listed(home, names))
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
        key_of(mine[0])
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
            return await put(ctx, host, each, mine[0], again, on)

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
