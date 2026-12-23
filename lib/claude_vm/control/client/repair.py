"""A deploy at a controller's client whose host's base template waits for its repair (card L82, §16.11): offered at
this computer, which runs it as `deploy --only template` runs, by the fleet's and host's settings the controller's jobs
read, over its own root SSH, the pool's mark read and the host read with the administrator's login typed here in the
vault's token's place; the deploy then asked again, the repair made or left. Where it cannot run here, its line says
why and who can, and the deploy is asked as it is; a Ctrl-C before the login's question ends the run."""

from __future__ import annotations

import functools
import io
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.client.state import Controller
    from claude_vm.fleet.hosts import Reached
    from claude_vm.fleet.opened import Host
    from claude_vm.fleet.overrides import Layers
    from claude_vm.fleet.paths import Home
    from claude_vm.runs.attached import Context

# §16.11
OFFER: Final = (
    "{text} The controller cannot make it: this computer builds the base template on {host} first, over its root SSH,"
    " with the Proxmox administrator's login, then asks the deploy. Leave the login empty to ask the deploy as it is."
)
# §16.11
UNOFFERED: Final = "{text} A computer's terminal makes it: {command}. The deploy is asked as it is."
# §16.11
SEEDED: Final = (
    "{text} A controller's client gives the seed route no grant or storage: the host's administrator makes it, at a"
    " computer that holds the host's root SSH. The deploy is asked as it is."
)
# §16.11
UNREAD: Final = (
    "{text} It is not made here: the settings the controller's jobs read, which it is built by, could not be read"
    " ({why}). The deploy is asked as it is."
)
# §16.11
UNMADE: Final = (
    "The base template on {host} was not made here, and the administrator's login was not asked: the deploy is asked"
    " as it is."
)
SAID_MOST: Final = 600
ASKED: Final = "asked"
OPENED: Final = "opened"


def offer(
    where: Home,
    controller: Controller,
    control_dir: Path,
    run: Any,
    environ: Mapping[str, str],
    facts: Mapping[str, str],
) -> int | str:
    """The repair facts name (verbs.REPAIR's host, text and command) offered at this computer, as the module says: what
    the deploy is asked again with, OFFER_MADE once the run made the template or found it usable, else OFFER_LEFT
    (remote.py's); or the exit status of a run that failed once the administrator's login was asked."""
    from claude_vm.control.client import remote
    from claude_vm.engine import deploy
    from claude_vm.engine.access import API_ROUTE
    from claude_vm.runs import ask
    from claude_vm.schema import patterns

    host, text, command = (one_line(facts.get(name, ""), SAID_MOST) for name in ("host", "text", "command"))
    if not patterns.full("current_host", host):
        return remote.OFFER_LEFT
    found = _layers(where, controller, control_dir, host, environ)
    if isinstance(found, int):
        return found
    if isinstance(found, str):
        return _left(UNREAD, text=text, why=found)
    layers, route = found
    if route == API_ROUTE:
        return _left(SEEDED, text=text)
    if getattr(run, "detach", False) or ask.terminal() is None:
        return _left(UNOFFERED, text=text, command=command)
    print(printer.said(OFFER, {"text": text, "host": host}), file=sys.stderr)
    seen: list[str] = []
    status = deploy.repaired(run, functools.partial(opened, layers, seen), layers, host=host)
    if status == EXITS["done"]:
        return remote.OFFER_MADE if OPENED in seen else remote.OFFER_LEFT
    return _left(UNMADE, host=host) if ASKED not in seen and status != EXITS["cancelled"] else status


def _left(form: str, **named: str) -> str:
    from claude_vm.control.client import remote

    print(printer.said(form, named), file=sys.stderr)
    return remote.OFFER_LEFT


def _layers(
    where: Home, controller: Controller, control_dir: Path, host: str, environ: Mapping[str, str]
) -> tuple[Layers, object] | str | int:
    """host's layers by the layer the controller's jobs read (client/settings.py's layer_of and layered) and its
    template's route by them; else why they could not be read, in a few words, or EXITS' cancelled at a Ctrl-C."""
    from claude_vm.control import layer
    from claude_vm.control.client import settings, transport
    from claude_vm.fleet import overrides, paths

    said = io.StringIO()
    command = Line("deploy", {}, host_flag="")
    found = settings.layer_of(controller, control_dir, command, transport.connect, said, host)
    if found == EXITS["cancelled"]:
        print(said.getvalue(), end="", file=sys.stderr)
        return EXITS["cancelled"]
    if not isinstance(found, Mapping):
        return one_line(said.getvalue() or str(found), SAID_MOST).removeprefix("error: ")
    try:
        layers = settings.layered(where, host, found, environ)
        route = overrides.resolve(where, host, {}, environ=environ, layers=layers)["proxmox_template_route"].value
    except (overrides.Refused, paths.Refused, layer.Unread, ValueError) as error:
        return one_line(str(error), SAID_MOST)
    return layers, route


async def opened(
    layers: Layers,
    seen: list[str],
    ctx: Context,
    home: Home,
    reached: Reached,
    words: Sequence[str],
    environ: Mapping[str, str],
) -> Host | None:
    """reached's host, its values read from layers, opened with the administrator's login asked at ctx's terminal
    (init_api.signed_in) as its client, once the pool's mark names the controller its record does (fleet.marked): the
    host, closed by its caller, whose template ensure then judges; None where the login was left. fleet.Refused,
    nothing built, where Proxmox refused the login or the mark refuses. seen gains ASKED with the login's question,
    OPENED with the host."""
    import asyncio

    from claude_vm.engine import fleet, init_api
    from claude_vm.engine import init as engine_init
    from claude_vm.fleet import opened as fleet_opened
    from claude_vm.fleet import overrides

    name = reached.host.name
    given = overrides.run_values(words, secrets=(), environ=environ)
    values = overrides.resolve(home, name, given, environ=environ, layers=layers)
    url, pinned, through = fleet_opened.reaching(reached.fields, reached.anchor, values, environ, name=name)
    seen.append(ASKED)
    try:
        login = await init_api.signed_in(engine_init._Asking(ctx), url, pinned, through, reached.fields.address)
    except engine_init.Refused as refused:
        raise fleet.Refused(refused.sentence.removeprefix("error: ")) from None
    if login is None:
        return None
    try:
        host = fleet_opened.connect(home, reached, values, environ=environ, vault={}, client=login.admin)
    except BaseException:
        login.admin.close()
        raise
    try:
        await asyncio.to_thread(fleet.marked, host, host.fleet.controller)
    except BaseException:
        host.close()
        raise
    seen.append(OPENED)
    return host
