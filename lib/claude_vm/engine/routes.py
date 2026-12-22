"""How a run reaches its host's machines: the route settled once a run, the hop's login made once, and every machine's
SSH arguments made by one function (docs/architecture/engine/4-engine.md §16.4).

`settle(run, host)` works out the route to the machines of the host a run is against (engine/fleet.py's `Host`) by
route.py's rule, called through ssh/connections.py: the setting `vm_ssh_route` as this computer
keeps it for that host (client.yml's map `hosts`, never another host's, never a fleet's file), `direct` or `host` as
it says, and under `auto` `host` where every address `ssh` dials for the host is a tailnet one - the host as its own
`ssh -G` resolves it, a `HostName` of the person's among it, then that name's addresses here - worked out at each run
and never kept. The hop is the Proxmox host as `ssh` reaches it: host.yml's address, its `ssh_user` (or `jump`, another
account there) and `ssh_port`, and this computer's `ssh_identity_file` and `ssh_executable` for it; `host_target` is the
one function that makes the host's own `Target`, for the hop and for root SSH alike. Where the route goes through the
host and `vm_ssh_options` for every machine names no jump of its own, the hop's login is made there, before anything
else of the run, but where the caller says its run reaches listed machines alone (`vms=False`, J7's and J12's to
pass); otherwise it is put off to the first machine that takes the hop, and never made where none does. A hop that
cannot be used stops the run (`Unusable`, a `Refused`), with the sentence that names `vm_ssh_route`, and nothing dials
a machine: there is no fallback either way.

`Route.targets(machines)` is the one function that makes a machine's SSH arguments for a run here, a `runner.Target`
for each: its identity, its one address, the account a run logs in as and its port (a listed machine's own, from
machines.yml), this computer's `ssh_executable` and the key its `claude_ssh_identity_file` names (none where it names
none: then ssh offers what the person's agent and files hold), the person's own
`vm_ssh_options` for it (the run's; else client.yml's for that machine; else, for a VM, client.yml's for every VM: a
listed machine takes its own alone), and, where the route
goes through the host and the machine brings no jump of its own - a `ProxyJump`, a `-J` or a `ProxyCommand` other than
`none` among those options, or in what `ssh -G` resolves for its address from the person's own `~/.ssh/config` - the
hop's `ProxyCommand` to its own address (connections.py's `target_for`), which marks each `Target` with the route it was
given (`routed_as`: `direct`, `hop` or `own`) and what it was decided from (`routed_from`): the runner connects to no
machine's `Target` unmarked, nor to one marked through the hop that has lost it, nor to one whose address, account,
port, ssh program, options or hop changed since; a step that needs another takes it again from `targets`. Only a
Proxmox VM (fleet.KIND) takes the hop. Before anything connects to one, each machine's own `ssh` is asked, with its
whole line and no configuration file, which proxy it would take, and any other than the route's is refused
(connections.py's `held`): every machine first, then the hop's login, then the forward. Where any takes the hop, the
hop's login is made, once a run, and one forward of its own to the first of them by name checks that the host forwards
to the machines (route.hop_forward, a connection of its own under its hard limit): a host that refuses to forward, or
an `ssh` that cannot use it as a hop, stops the run, and every later `targets` of the run raises it again, as does one
that waited on that forward; a machine that says nothing to it, or a login for the forward that does not finish, is
said once and stops nothing, the machine failing alone when it is first reached. `controller_target` is the second
maker, for a job at a controller (control/job/reach.py, §16.11) and a client's window through its jump
(control/client/code.py): the machine's key checked under its identity in the known-hosts file given, marked by
`target_for` as these are. Nothing here dials a machine itself,
and no module of the new engine but this one and ssh/'s own makes a `Target` or the connections that give one, or
changes a `Target`'s route after it was made (tests/unit/test_aw_routes.py holds it, by a scan).

`Route.ready()` makes sure of the hop's shared connection again before a step that reaches many machines at once, and
after a wait on a person or a VM's boot, wherever the login was made: `-O check`, and an open where none answers; it
fails no machine, since a hop that is gone shows as each machine not answering. The run says once, as its report, how
the machines are reached through the host, each machine reached by a jump of its own, and each of the connections' notes
(a socket's path too long for a shared connection). Every `ssh` for the hop itself is route.py's, under its limits, in a
process group of its own and off the loop; never `-O exit`. `Route.proxy_jump` is the hop as an alias's `ProxyJump`
names it, only once its login was made: an alias gains it only through a hop that was checked.

Standard library, ssh/, fleet/, schema/ and route.py at import; asyncio inside the coroutines.
"""

from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Awaitable, Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, cast

from .. import checks, route
from ..fleet import overrides, paths
from ..schema.printer import said
from ..schema.words import Line
from ..ssh import connections, runner
from ..text import one_line
from . import fleet, report

if TYPE_CHECKING:
    import asyncio
    from pathlib import Path

    from ..fleet import hosts
    from ..fleet.opened import Held
    from ..runs.job import Job

__all__ = [
    "Filing",
    "Refused",
    "Route",
    "Unusable",
    "Way",
    "controller_target",
    "host_target",
    "own_options",
    "settle",
    "way",
]

# The settings the route is made from: how this computer reaches the host's machines, and the person's own options for
# a machine's connections.
SETTING = "vm_ssh_route"
OPTIONS = "vm_ssh_options"
IDENTITY = "claude_ssh_identity_file"  # §16.6
# What one forward through the hop says of it: the host refused to forward, or ssh could not use it as a hop, stops
# the run; a machine that said nothing, or a login for the forward that did not finish, is said and stops nothing.
STOPS = ("prohibited", "failed")
SAYS = ("silent", "stalled")
# The run's one line about its route, said once where it goes through the host.
THROUGH = (
    "VMs are reached through {label}. A VM that does not answer shows as a closed connection; {status} says what the"
    " host reports for it."
)
# A machine that brings a jump of its own, said once: where the jump is, the options or the person's configuration.
OWN_JUMP = "{name} is reached by the jump it is given ({jump}), not through {label}."
CONFIGURED = "from your ssh configuration"
# Why the host refused to forward, in this engine's words: route.forward_said's names the account to use as 2.x's
# inventory does (vm_ssh_jump), where this engine keeps it in host.yml (jump).
PROHIBITED = (
    "{label} refused to forward to {machine}: {said}. Its sshd forbids it - AllowTcpForwarding, PermitOpen,"
    " DisableForwarding, or restrict on the key - or Tailscale's own SSH server answers there and its policy does: each"
    " gives the same reply. Allow forwarding to the VMs there, or name an account that may (jump, in the host's"
    " host.yml).{tail}"
)
TAIL = (
    " Where a VPN routes the VMs' network, or a jump of your own reaches them, set vm_ssh_route: direct: under auto, a"
    " host reached on a tailnet is a hop."
)
# §16.11
UNHOPPED = "the key holder gives no hop to the VMs of {host}"
HOP_WAY_OUT = "set vm_ssh_route: direct for the host in the controller's client.yml, or keep the hop's key there"
KEPT = (
    "{why}, so the host key {identity}'s first use took stays filed there though no login with it succeeded, and a"
    " later job that names that VM is handed it"
)


class Refused(Exception):
    """The run reaches none of its host's machines: one sentence that says why, and what to change. Nothing was
    dialled."""

    def __init__(self, sentence: str) -> None:
        self.sentence = sentence
        super().__init__(sentence)


class Unusable(Refused):
    """The route to the host's machines cannot be used - not settled, a hop whose login fails, a host that will not
    forward - said with the setting to change: the run stops, and nothing dials a machine."""


def host_target(
    address: str, account: str, port: int, values: Mapping[str, overrides.Value], environ: Mapping[str, str]
) -> runner.Target:
    """The Proxmox host's own Target, for the hop and for root SSH: its address, account and port (host.yml's address,
    ssh_user and ssh_port), this computer's key for it and its ssh program (ssh_identity_file and ssh_executable, the
    runner's own default where none is named), its socket in the one control directory (paths.control_dir).
    runner.Refused, as the runner says it, for a value it does not take."""
    program, identity = values["ssh_executable"].value, values["ssh_identity_file"].value
    assert (program is None or isinstance(program, str)) and (identity is None or isinstance(identity, str))
    return runner.proxmox_host(
        address,
        account,
        paths.control_dir(environ),
        port=port,
        identity_file=identity or None,
        ssh=program or runner.SSH_PROGRAM,
    )


async def controller_target(
    job: Job,
    identity: str,
    address: str,
    account: str,
    control: str,
    *,
    port: int = 22,
    known_hosts: str,
    ssh: str,
    settled: Mapping[str, object],
    given: Mapping[str, str],
    environ: Mapping[str, str],
    identity_file: str | None = None,
) -> runner.Target:
    """A machine's Target for a job at a controller (control/job/reach.py), or a client's window through its jump with
    the editor key, identity_file (control/client/code.py, §16.11): its key checked strictly under its identity in
    known_hosts, and marked by target_for for the route settled with the options given. runner.Refused, as the runner
    says it, for a value it does not take."""
    made = runner.machine(
        identity, address, account, control, port=port, known_hosts=known_hosts, identity_file=identity_file, ssh=ssh
    )
    return await connections.Connections(control, environ).target_for(job, made, settled, given)


def _words(options: object) -> list[str]:
    """The person's own options as ssh's words, -o Name=value each, in their order: what a jump among them is read
    from."""
    pairs = options.items() if isinstance(options, Mapping) else ()
    return [word for name, value in pairs for word in ("-o", f"{name}={value}")]


class Run(report.Run, Protocol):
    """What a route is settled for: a run that emits its report, with its job (runs/attached.py's Context)."""

    @property
    def job(self) -> Job: ...


@dataclasses.dataclass(frozen=True)
class Filing:
    """route, a Route, as a controller's job's (settle's where Host.held is given, card L59, §16.11): a first use's
    failed login whose key was taken has it filed (file), its identity kept in filed, and is made again; unless that
    login succeeds, a key not filed before is taken back out (unfile), shielded from a cancel, also where file was
    refused or cancelled: fleet.Refused, saying the key stays filed, where the take-back is refused after a login that
    failed. All else route's own."""

    route: Any
    file: Callable[[str, str], Awaitable[bool]]
    unfile: Callable[[str], Awaitable[bool]]
    filed: list[str] = dataclasses.field(default_factory=list)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.route, name)

    async def take(self, target: Any, alone: bool = False) -> Any:
        import asyncio

        from ..ssh import hostkeys

        taken = await self.route.take(target, alone)
        if taken.ok or not target.first_use or target.known_hosts is None:
            return taken
        try:
            key = hostkeys.taken(target.known_hosts, str(target.identity))
        except hostkeys.Refused:
            return taken
        identity = str(target.identity)
        filing = asyncio.ensure_future(self.file(identity, key.text))
        again = None
        try:
            await asyncio.shield(filing)
            self.filed.append(identity)
            again = await self.route.take(target, alone)
        finally:
            if again is None or not again.ok:
                await self._back(identity, filing, again is not None)
        return again

    async def _back(self, identity: str, filing: asyncio.Future[bool], failed: bool) -> None:
        """identity taken back out once filing has answered, unless it answered filed before or Differs; kept in filed
        where the take-back is refused, which raises fleet.Refused (KEPT) where failed, the login having failed."""
        import asyncio

        from ..fleet.opened import Differs, Refused

        try:
            if await asyncio.shield(filing) is False:
                return
        except Differs:
            return
        except Refused:
            pass
        try:
            await asyncio.shield(asyncio.ensure_future(self.unfile(identity)))
        except Refused as refused:
            if identity not in self.filed:
                self.filed.append(identity)
            if failed:
                raise Refused(KEPT.format(why=refused.sentence, identity=identity)) from None
            return
        if identity in self.filed:
            self.filed.remove(identity)


def _direct(setting: str) -> dict[str, object]:
    """The route of a run that reaches no Proxmox host (card J14): direct, with no hop."""
    return {"route": "direct", "setting": setting, "hop": {}, "policy": runner.STRICT, "addresses": []}


async def settle(run: Run, host: fleet.Host, *, vms: bool = True) -> Route:
    """The run's route to host's machines, settled once (see the module's docstring), a controller's job's a Filing
    (Host.held): Unusable, naming vm_ssh_route, where it cannot be settled or the hop's login at its start fails;
    Refused where the host's settings or the control directory are not what a connection is made from. Says the
    route's line once, where it goes through the host, and the connections' notes. vms False: listed machines alone,
    which never take the hop: no login at its start (card J3), nor a controller's hop asked (review 696's M-A)."""
    import asyncio

    keys = host.held
    held = _Held(host.name, host.host_flag, host.fields, host.values, host.environ, host.home, host.proxmox, keys)
    settled = await _settled(run, held, vms)
    if keys is None:
        return settled

    async def file(identity: str, key: str) -> bool:
        return await asyncio.to_thread(keys.file, identity, key)

    async def unfile(identity: str) -> bool:
        return await asyncio.to_thread(keys.unfile, identity)

    return cast("Route", Filing(settled, file, unfile))


@dataclasses.dataclass(frozen=True)
class _Held:
    """What a route is settled from: the host's name and flag, its host.yml, the run's values, environment and home,
    whether there is a Proxmox host, and a controller's job's key holder (Host.held)."""

    name: str
    flag: str
    fields: hosts.HostFile
    values: Mapping[str, overrides.Value] = dataclasses.field(repr=False)
    environ: Mapping[str, str] = dataclasses.field(repr=False)
    home: paths.Home
    proxmox: bool = True
    held: Held | None = None


async def _settled(run: Run, host: _Held, vms: bool) -> Route:
    """settle's route, for what host holds."""
    import asyncio

    setting = host.values[SETTING].value
    unmade = None
    try:
        fields = host.fields
        control = paths.control_dir(host.environ) if host.held is None else host.held.control
        made = connections.Connections(control, host.environ)
        jumped = route.ssh_jump(_words(host.values[OPTIONS].value))
        if not host.proxmox:
            settled = _direct(str(setting or "auto"))
        elif host.held is not None:
            settled, unmade = await _at_controller(str(setting or "auto"), host, made.control_dir, vms and not jumped)
        else:
            reached = host_target(fields.address, fields.ssh_user, fields.ssh_port, host.values, host.environ)
            settled = await made.route(str(setting or "auto"), reached, jump=fields.jump, name=host.name)
    except route.HopRefused as refused:
        raise Unusable(one_line(str(refused), None)) from None
    except connections.Unsafe as unsafe:
        raise Refused(one_line(str(unsafe), None)) from None
    except (runner.Refused, paths.Refused) as refused:
        raise Refused(f"{host.name} cannot be reached as its files say: {one_line(str(refused), None)}") from None
    found = Route(
        run=run,
        host=host.name,
        host_flag=host.flag,
        settled=MappingProxyType(dict(settled)),
        connections=made,
        home=host.home,
        values=host.values,
        environ=host.environ,
        lock=asyncio.Lock(),
        unmade=unmade,
    )
    found.say_notes()
    if found.through:
        found.say(said(THROUGH, {"label": found.label, "status": Line("status", {}, host_flag=host.flag)}))
        # The login at the run's start, where what every machine is given holds no jump: a hop that cannot be used then
        # stops the run before anything else of it. Otherwise the first machine that takes the hop makes it.
        if vms and not jumped:
            await found.login()
    return found


async def _at_controller(
    setting: str, host: _Held, control: Path, make: bool
) -> tuple[dict[str, object], Callable[[], Awaitable[Mapping[str, object]]] | None]:
    """The route a controller's job settles (card L59b, §16.11) by route.py's rule on the host's address as written, no
    ssh configuration read; through the host, the hop its key holder makes for control (_hop_made), made here where
    make, else left unmade with the maker returned, its hop its label alone (review 696's M-A). runner.Refused where
    the setting is none of the routes; route.HopRefused where no hop is made."""
    import asyncio

    if setting not in route.ROUTES:
        raise runner.Refused(f"vm_ssh_route is one of {', '.join(route.ROUTES)}, not {setting!r}")
    addresses: list[str] = []
    if setting == "auto":
        addresses = await asyncio.to_thread(route.addresses_of, host.fields.address, route.LIMITS["resolve"])
    found = {**_direct(setting), "addresses": addresses}
    if route.route_rule(setting, addresses) != "host" or host.held is None:
        return found, None

    async def made() -> Mapping[str, object]:
        return await _hop_made(host, control)

    if make:
        return {**found, "route": "host", "hop": dict(await made())}, None
    fields = host.fields
    user = fields.jump or fields.ssh_user
    port, ssh = fields.ssh_port, runner.SSH_PROGRAM
    at = route.hop_settings(ssh, user, fields.address, port, "", control, host.name, sized=False)
    return {**found, "route": "host", "hop": {"label": at["label"]}}, made


async def _hop_made(host: _Held, control: Path) -> Mapping[str, object]:
    """The hop host's key holder makes for control (Held.hop); route.HopRefused where it makes none."""
    import asyncio

    from ..fleet.opened import Refused as Unheld

    keys = host.held
    if keys is None or keys.hop is None:
        raise route.HopRefused(UNHOPPED.format(host=host.name), HOP_WAY_OUT)
    try:
        return await asyncio.to_thread(keys.hop, str(control))
    except Unheld as refused:
        raise route.HopRefused(one_line(refused.sentence, None), HOP_WAY_OUT) from None


@dataclasses.dataclass(frozen=True)
class Way:
    """The route's words for one ssh of its own (way): a jump of the person's own (own), which their ssh configuration
    resolves; none where it is direct; or the hop's ProxyCommand to its address, made sure of again by ready."""

    words: tuple[str, ...]
    own: bool = False
    settled_by: Route | None = dataclasses.field(default=None, compare=False, repr=False)

    async def ready(self) -> str:
        """Why the hop's shared connection cannot be made sure of again before the ssh (Route.ready), after a wait; ""
        where it can, or where no hop is taken."""
        master = None if self.own or self.settled_by is None else await self.settled_by.ready()
        return "" if master is None or master.ok else master.said


def _jump_words(jump: str) -> list[str]:
    """A jump as route.ssh_jump says it, `-J value` or `Option value`, as the words of an ssh line."""
    option, _, value = jump.partition(" ")
    return [option, value] if option == "-J" else ["-o", f"{option}={value}"]


async def way(
    run: Run,
    name: str,
    fields: hosts.HostFile,
    values: Mapping[str, overrides.Value],
    environ: Mapping[str, str],
    home: paths.Home,
    machine: tuple[str, str, str, str, int],
) -> Way:
    """The route to one machine an ssh of its own reaches outside the runner - its name as said, address, account, ssh
    program and port (control's step 4, §16.11) - settled as settle settles a run's against host name: under any route
    a jump vm_ssh_options or ssh -G for its address gives, kept; else none where direct, and through the host the hop's
    ProxyCommand to its address, after the login and the forward a run makes. Unusable or Refused as settle's."""
    said_as, address, account, program, port = machine
    found = await _settled(run, _Held(name, "", fields, values, environ, home), False)
    given = _words(values[OPTIONS].value)
    try:
        jump = route.ssh_jump(given) or await found.connections.configured(
            run.job, program, address, account, given, port
        )
    except runner.Refused as refused:
        raise Refused(f"{said_as} cannot be reached: {one_line(str(refused), None)}") from None
    if jump:
        if found.through:
            found.say(OWN_JUMP.format(name=said_as, jump=one_line(jump, 200), label=found.label))
        return Way(tuple(_jump_words(jump)), own=True)
    if not found.through:
        return Way(())
    await found.login()
    await found._forward_at(said_as, address, lambda: found.connections.forward_at(address, port, found.settled))
    return Way(tuple(shlex.split(route.vm_hop(dict(found.settled), address)["option"])), settled_by=found)


def own_options(
    home: paths.Home,
    host: str,
    values: Mapping[str, overrides.Value],
    environ: Mapping[str, str],
    machine: fleet.Target,
) -> Mapping[str, str]:
    """The person's own options for machine's connections from a run against host with values: the run's, given for
    every machine; else client.yml's for that machine (a listed machine's by machines/<its name>, and no other); else,
    for a VM, for every VM. Refused where they cannot be read."""
    if values[OPTIONS].layer == overrides.RUN:
        given = values[OPTIONS].value
    else:
        try:
            at = machine.host if machine.kind == fleet.MACHINE else host
            own = overrides.resolve(home, at, machine=machine.name, environ=environ)
        except overrides.Refused as refused:
            raise Refused(f"{machine.said}'s {OPTIONS} cannot be read: {one_line(str(refused), None)}") from None
        given = own[OPTIONS].value
    assert isinstance(given, Mapping)
    return given


@dataclasses.dataclass(eq=False, kw_only=True)
class Route:
    """A run's route to one host's machines, settled once (settle): the run, the host's name and flag, route.py's
    settled route (`{route, setting, hop, policy, addresses}`), the run's connections, what each machine's own options
    are read from, and a controller's hop left unmade at the settle (unmade, _hop_made). Made by settle alone."""

    run: Run
    host: str
    host_flag: str
    settled: Mapping[str, object]
    connections: connections.Connections
    home: paths.Home
    # Kept out of its repr, as the Host's are: a proxy's password in HTTPS_PROXY, or a path a run's value expanded.
    values: Mapping[str, overrides.Value] = dataclasses.field(repr=False)
    environ: Mapping[str, str] = dataclasses.field(repr=False)
    lock: asyncio.Lock
    logged_in: bool = False
    forwarded: bool = False
    # The sentence of a forward's verdict, or a hop login's, that stopped the run: every later targets raises it again.
    stopped: str = ""
    said: list[str] = dataclasses.field(default_factory=list)
    again: Mapping[str, object] | None = None
    unmade: Callable[[], Awaitable[Mapping[str, object]]] | None = dataclasses.field(default=None, repr=False)

    @property
    def through(self) -> bool:
        """Whether the machines are reached through the Proxmox host."""
        return self.settled["route"] == "host"

    @property
    def label(self) -> str:
        """The hop as a sentence names it, the host's name and how ssh reaches it; "" where the route is direct."""
        hop = self.settled.get("hop")
        return str(hop.get("label", "")) if isinstance(hop, Mapping) else ""

    @property
    def proxy_jump(self) -> str:
        """The hop as an alias's ProxyJump line names it, user@host[:port], only once its login was made: an alias gains
        it only through a hop that was checked; "" otherwise (card G8 reads it)."""
        hop = self.settled.get("hop")
        return route.jump_spec(dict(hop)) if self.through and self.logged_in and isinstance(hop, Mapping) else ""

    # ------------------------------------------------------------ what the run says ----

    def say(self, line: str) -> None:
        """line, said once a run as its report."""
        if line and line not in self.said:
            self.said.append(line)
            report.say(self.run, None, "route", line, "")

    def say_notes(self) -> None:
        """Each of the connections' notes not said yet (a socket's path too long), once a run."""
        for note in self.connections.notes:
            self.say(note)

    # ------------------------------------------------------------ the hop ----

    async def login(self) -> None:
        """The hop's login, made once a run where the route goes through the host: its shared connection made sure of
        (connections.ensure_hop, route.hop_held as it stands). Unusable, with route.login_said's sentence in this
        engine's names, where it cannot be made: kept as the run's stop (`stopped`), which no later machine tries
        again."""
        if not self.through:
            return
        async with self.lock:
            if self.logged_in:
                return
            if self.stopped:
                raise Unusable(self.stopped)
            try:
                await self.connections.ensure_hop(self.settled)
            except connections.Unusable as unusable:
                self.stopped = one_line(str(unusable), None)
                raise Unusable(self.stopped) from None
            self.logged_in = True

    async def _hop_made(self, machines: Sequence[fleet.Target]) -> None:
        """The hop left unmade at the settle (unmade), made once, where one of machines is a VM given no jump of its own
        in its options: kept as the route's hop; Unusable, kept as the run's stop, where it cannot be made."""
        if self.unmade is None or not any(
            machine.kind == fleet.KIND and not route.ssh_jump(_words(self._options(machine))) for machine in machines
        ):
            return
        async with self.lock:
            if self.stopped:
                raise Unusable(self.stopped)
            if self.unmade is None:
                return
            try:
                hop = await self.unmade()
            except route.HopRefused as refused:
                self.stopped = one_line(str(refused), None)
                raise Unusable(self.stopped) from None
            self.settled = MappingProxyType({**self.settled, "hop": dict(hop)})
            self.unmade = None

    async def _forward(self, name: str, target: runner.Target) -> None:
        """The run's one forward to target (_forward_at)."""
        await self._forward_at(name, target.address, lambda: self.connections.forward(target, self.settled))

    async def _forward_at(self, name: str, address: str, made: Callable[[], Awaitable[route.Verdict]]) -> None:
        """One forward of its own through the hop to target, the first machine by name that takes it, once a run: the
        run stops where the host refuses to forward there or ssh cannot use it as a hop, and a machine that said
        nothing, or a login for the forward that did not finish, is said. Made once a verdict came back: one a
        cancellation or a refusal cut is made again by the next targets. A verdict that stops the run is kept
        (`stopped`), and every later targets raises it again: Unusable is the run's stop, even where a caller caught
        it, and a targets that waited on the lock while another's forward was refused raises it too."""
        why = None
        verdict: Mapping[str, object] = {}
        async with self.lock:
            if not self.forwarded:
                verdict = await made()
                self.forwarded = True
                machine = f"{name} at {address}"
                why = verdict.get("why")
                if why == "prohibited":
                    self.stopped = self._prohibited(machine, verdict)
                elif why in STOPS:
                    self.stopped = one_line(route.forward_said(dict(self.settled), name, address, verdict), None)
        if self.stopped:
            raise Unusable(self.stopped)
        if why in SAYS:
            self.say(one_line(route.forward_said(dict(self.settled), name, address, verdict), None))

    def _prohibited(self, machine: str, verdict: Mapping[str, object]) -> str:
        return PROHIBITED.format(
            label=self.label,
            machine=machine,
            said=route.ssh_said(verdict.get("said")).rstrip(".") or "no reason given",
            tail=TAIL if self.settled.get("setting") == "auto" else "",
        )

    async def verdict(self, target: runner.Target) -> route.Verdict:
        """One forward of its own through the hop to target, a machine that takes it and did not answer (§16.4, a
        destroy's save): route.forward_verdict's `{usable, why, said, banner}`, nothing stopped by it."""
        return await self.connections.forward(target, self.settled)

    async def made_again(self) -> Mapping[str, object]:
        """The hop's shared connection told to take no new sessions (`-O stop`) and made sure of again, once a run, its
        result kept for every later call: `{ok, said}` (route.vm_kept_said's held)."""
        async with self.lock:
            if self.again is None:
                await self.connections.stop_hop(self.settled)
                try:
                    await self.connections.ensure_hop(self.settled)
                    self.again = {"ok": True, "said": ""}
                except connections.Unusable as unusable:
                    self.again = {"ok": False, "said": one_line(str(unusable), None)}
        return self.again

    def kept(
        self,
        name: str,
        address: str,
        verdict: Mapping[str, object],
        held: Mapping[str, object] | None = None,
        again: Mapping[str, object] | None = None,
    ) -> str:
        """Why a machine that did not answer through the hop is kept, the road still what fails (route.vm_kept_said, a
        refused forward in this engine's words); "" where the fault is the machine's own."""
        if verdict.get("why") == "prohibited":
            return self._prohibited(f"{name} at {address}", verdict).rstrip(".")
        return route.vm_kept_said(dict(self.settled), name, address, dict(verdict), held, again)

    def gone(self, via: bool, verdict: Mapping[str, object] | None = None) -> str:
        """What a machine let go unreached adds (route.vm_gone_said): through the hop, what its forward showed; under
        direct, the setting that goes through the host; "" where it brings its own jump or was not asked."""
        return route.vm_gone_said(dict(self.settled), "hop" if via else "", dict(verdict) if verdict else None)

    async def ready(self) -> connections.Master | None:
        """The hop's shared connection made sure of again, before a step that reaches many machines at once and after a
        wait on a person: None where no login was made (the route is direct, or no machine took the hop); a Master
        otherwise, its `ok` false and `said` why where none answers, which fails no machine: each then fails alone,
        not answering."""
        if not (self.through and self.logged_in):
            return None
        try:
            return await self.connections.ensure_hop(self.settled)
        except connections.Unusable as unusable:
            return connections.Master(ok=False, opened=False, said=one_line(str(unusable), None))

    # ------------------------------------------------------------ a machine's first use ----

    async def first_use(self, target: runner.Target, *, again: bool = False) -> runner.Target:
        """target, one targets made, as this run's first use of its machine where the product's known-hosts file holds
        no key under its identity, or again (connections.first_use's); target as it is where one is filed. Called once
        a machine a run, after its boot, which the hop's master may not have outlived: made sure of first (ready). The
        Target is reused for every attempt while its sshd comes up; the caller files the key taken (hostkeys.taken,
        hostkeys.file), then calls ensure."""
        if target.hop is not None:
            await self.ready()
        return connections.first_use(self.run.job, target, again=again)

    async def take(self, target: runner.Target, alone: bool = False) -> connections.Master:
        """The one login of a first use, of a machine ensure answered None for, or of any, alone (Connections.take)."""
        return await self.connections.take(self.run.job, target, alone)

    async def jumped(self, target: runner.Target) -> bool:
        """Whether target brings a jump of the person's own (Connections.jumped)."""
        return await self.connections.jumped(self.run.job, target)

    def checked(self, first: runner.Target) -> runner.Target:
        """A golden's build VM past its first use, its key checked in the run's scratch file (connections.checked)."""
        return connections.checked(first)

    def riding(self, target: runner.Target) -> runner.Target:
        """A golden's build VM reached over its shared connection alone, never by a login (connections.riding)."""
        return connections.riding(target)

    async def ensure(self, target: runner.Target, persist: str = connections.PERSIST) -> connections.Master | None:
        """target's master made sure of before anything rides it (Connections.ensure), never for a first use: once its
        key is filed. None where it takes no shared connection; a Master, its `ok` false and `said` why, where none
        answers."""
        return await self.connections.ensure(self.run.job, target, persist)

    async def let_go(self, target: runner.Target) -> None:
        """The master of a golden's build VM ended, its socket removed (Connections.let_go)."""
        await self.connections.let_go(self.run.job, target)

    def shares(self, account: str) -> bool:
        """Whether a machine reached as account, at ssh's own port, can take a shared connection here: its socket's path
        fits (runner.Target.shared), asked before there is a machine."""
        return route.socket_fits(f"{self.connections.control_dir}/{checks.vm_control_name('', '')}-{account}-22")

    # ------------------------------------------------------------ a machine's SSH arguments ----

    def _options(self, machine: fleet.Target) -> Mapping[str, str]:
        """own_options of machine, for this run."""
        return own_options(self.home, self.host, self.values, self.environ, machine)

    def _settled_for(self, machine: fleet.Target) -> Mapping[str, object]:
        """The route machine is reached by: the run's, for a Proxmox VM; straight to its address for any other kind,
        which never takes the hop."""
        if machine.kind == fleet.KIND:
            return self.settled
        return MappingProxyType({**self.settled, "route": "direct", "hop": {}})

    async def targets(self, machines: Sequence[fleet.Target]) -> tuple[runner.Target, ...]:
        """Each of machines as the runner reaches it, in their order: the one function that makes a machine's SSH
        arguments for a run here (see the module's docstring). Refused where a machine has no address, its options are
        not what a connection takes, or its own ssh would not go where the route says (nothing was dialled); Unusable
        where the hop, needed by a machine that takes it, cannot be used, and again at every later call once a forward's
        verdict stopped the run. Each machine is asked of its own ssh (held) before anything connects: the hop's login
        and the forward come after every machine is held, so a machine refused there leaves nothing reached."""
        if self.stopped:
            raise Unusable(self.stopped)
        await self._hop_made(machines)
        program, identity = self.values["ssh_executable"].value, self.values[IDENTITY].value
        assert (program is None or isinstance(program, str)) and (identity is None or isinstance(identity, str))
        made: list[runner.Target] = []
        for machine in machines:
            if not machine.address:
                raise Refused(f"{machine.said} has no address to be reached at: it does not run, or does not answer")
            try:
                base = runner.machine(
                    machine.identity,
                    machine.address,
                    machine.user,
                    self.connections.control_dir,
                    port=machine.port,
                    identity_file=identity or None,
                    ssh=program or runner.SSH_PROGRAM,
                )
                made.append(
                    await self.connections.target_for(
                        self.run.job, base, self._settled_for(machine), self._options(machine)
                    )
                )
            except runner.Refused as refused:
                raise Refused(f"{machine.said} cannot be reached: {one_line(str(refused), None)}") from None
        unheld = []
        for machine, target in zip(machines, made, strict=True):
            try:
                await self.connections.held(target, self._settled_for(machine))
            except connections.Unheld as refused:
                unheld.append(one_line(str(refused), None))
        if unheld:
            raise Refused(" ".join(unheld))
        hopped = sorted(
            ((machine.name, target) for machine, target in zip(machines, made, strict=True) if target.hop is not None),
            key=lambda pair: pair[0],
        )
        if hopped:
            await self.login()
            await self._forward(*hopped[0])
        for machine, target in zip(machines, made, strict=True):
            if self.through and machine.kind == fleet.KIND and target.hop is None:
                jump = route.ssh_jump(runner.given_words(target)) or CONFIGURED
                self.say(OWN_JUMP.format(name=machine.name, jump=one_line(jump, 200), label=self.label))
        self.say_notes()
        return tuple(made)
