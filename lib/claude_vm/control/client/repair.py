"""A deploy at a controller's client whose host's base template waits for its repair (card L82, §16.11): offered at
this computer, which runs it as `deploy --only template` runs, over its own root SSH, the host read with the
administrator's login typed here in the vault's token's place; the deploy then asked again. With no terminal, a
detached run or the seed route, the repair is said with its command and the deploy asked as it is."""

from __future__ import annotations

import functools
import sys
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final

from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.fleet.hosts import Reached
    from claude_vm.fleet.opened import Host
    from claude_vm.fleet.paths import Home
    from claude_vm.runs.attached import Context

# §16.11
OFFER: Final = (
    "{text} The controller cannot make it: this computer builds the base template on {host} first, over its root SSH,"
    " with the Proxmox administrator's login, then asks the deploy. Leave the login empty to ask the deploy as it is."
)
# §16.11
UNOFFERED: Final = "{text} A computer's terminal makes it: {command}"
SAID_MOST: Final = 600


def offer(where: Home, run: Any, environ: Mapping[str, str], facts: Mapping[str, str]) -> int | None:
    """The repair facts name (verbs.REPAIR's host, text and command) offered at this computer, as the module says:
    None to ask the deploy again (built, left, or not offered here), else the exit status of the run that made it."""
    from claude_vm.control.job import images
    from claude_vm.control.service.attention import Item
    from claude_vm.engine import deploy
    from claude_vm.engine.access import API_ROUTE
    from claude_vm.fleet import overrides, paths
    from claude_vm.runs import ask
    from claude_vm.schema import patterns

    host, text, command = (one_line(facts.get(name, ""), SAID_MOST) for name in ("host", "text", "command"))
    if not patterns.full("current_host", host):
        return None
    try:
        route = overrides.resolve(where, host, {}, environ=environ)["proxmox_template_route"].value
    except (overrides.Refused, paths.Refused, ValueError):
        route = None
    if route == API_ROUTE or getattr(run, "detach", False) or ask.terminal() is None:
        print(printer.said(UNOFFERED, {"text": text, "command": command}), file=sys.stderr)
        return None
    print(printer.said(OFFER, {"text": text, "host": host}), file=sys.stderr)
    item = Item(images.REPAIR, host, {"text": text, "command": command})
    status = deploy.repaired(run, functools.partial(opened, (item,)), host=host)
    return None if status == EXITS["done"] else status


async def opened(
    items: Sequence[Any], ctx: Context, home: Home, reached: Reached, words: Sequence[str], environ: Mapping[str, str]
) -> Host | None:
    """reached's host opened with the administrator's login asked at ctx's terminal (init_api.signed_in), its client
    in the token's place, once images.offered still offers items' repair at a computer: the host, closed by its
    caller; None where the login was left; fleet.Refused, nothing built, where Proxmox refused the login or offered
    gives why."""
    from claude_vm.control.job import images
    from claude_vm.control.service.admission import Kind
    from claude_vm.engine import fleet, init_api
    from claude_vm.engine import init as engine_init
    from claude_vm.fleet import opened as fleet_opened
    from claude_vm.fleet import overrides

    name = reached.host.name
    values = overrides.resolve(home, name, overrides.run_values(words, secrets=(), environ=environ), environ=environ)
    url, pinned, through = fleet_opened.reaching(reached.fields, reached.anchor, values, environ, name=name)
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
        found = await images.offered(items, host, Kind.COMPUTER)
    except BaseException:
        host.close()
        raise
    if isinstance(found, str):
        host.close()
        raise fleet.Refused(found)
    return host
