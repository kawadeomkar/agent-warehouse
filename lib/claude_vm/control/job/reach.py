"""A job's reach of a machine by its identity (card L46c, docs/architecture/engine/11-control.md §16.11): at the place
the service found it (its job's PLACE argument, or a renewal's facts), through its host's hop with the hop's key alone,
in an ssh-agent that is the job's own child held to the hop's host key, the machine's key checked strictly against the
one the key holder files under its identity, and the fleet key signing through the relay, as the account the key is
on; its host's settings from the fleet's layer the job was handed (card L46d)."""

from __future__ import annotations

import dataclasses
import hashlib
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import layer
from claude_vm.control.service.opened import AUTOMATION, HOP_KEYS, PUSH, REPOSITORIES
from claude_vm.control.service.signins import PLACE

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.guest.layer2.step import Context as Step
    from claude_vm.runs.job import Job
    from claude_vm.secret import Secret
    from claude_vm.ssh import runner

SSH_AGENT: Final = "ssh-agent"
SSH_ADD: Final = "ssh-add"
HOP_AGENT: Final = "hop-agent-{host}"
HOP_PUBLIC: Final = "hop-{host}.pub"
HOP_HOSTS: Final = "hop-hosts-{host}"
KNOWN: Final = "known_hosts-{identity}"
RUNS: Final = "runs"
HOST_DIGITS: Final = 12
SSH_PORT: Final = 22
LISTEN_STEP: Final = 0.02
LISTEN_MOST: Final = 5.0
RELAY: Final = "SSH_AUTH_SOCK"
AGENT_OPTION: Final = layer.AGENT_OPTION
ACCOUNT: Final = "vm_user"
UNGRANTED: Final = (
    "{account} on {name} may not become {person} through sudo -n, so no step of {person}'s runs there; the automation"
    " account card L20d makes is granted it ({sudo})"
)
# §16.11
UNREACHED: Final = "{name} was not reached as {account}, so no step of {person}'s runs there ({ssh})"
GRANT_SECONDS: Final = 30.0


@dataclasses.dataclass(frozen=True)
class Place:
    """Where the service found a machine (opened.Opened.place): its host, its name, its address and its VMID; its
    host's hop from the host's host.yml (its address, account and port) and the hop's key lines the controller keeps
    (hop_keys); the controller's own values of this computer's rows for it (opened.OWN_ROWS); and its record's
    automation account ("" for none), own repositories (None for none) and push."""

    host: str
    name: str
    address: str
    vmid: int
    hop_address: str
    hop_account: str
    hop_port: int
    route: str
    options: Mapping[str, str]
    proxy: str
    ca_file: str
    hop_keys: tuple[str, ...]
    automation: str = ""
    repositories: tuple[str, ...] | None = None
    push: bool = False


@dataclasses.dataclass(frozen=True)
class Hosted:
    """A host's settings as the reach takes them: the account it logs in as, the machine's settings, each row's value
    (the step's), the machine's port, and vm_user where that is another account (person), whom the steps act as."""

    user: str
    settings: Mapping[str, object]
    vm_port: int
    person: str = ""


Settings = Callable[["Context", Place], Awaitable[Hosted]]


async def layered(ctx: Context, place: Place) -> Hosted:
    """place's host's settings for its machine from the fleet's layer the job was handed (Context.values): the account
    the fleet key is on (control/machines.py's fleet_account: its automation account, else vm_user), its settings,
    port 22, a pool VM's, and vm_user as the person where it logs in as another; Refused where the job was handed no
    layer or it cannot be read."""
    from claude_vm.control.machines import fleet_account

    values = ctx.values(place.host, place.name)
    user = str(values[ACCOUNT].value)
    settings = {name: value.value for name, value in values.items()}
    account = fleet_account(place.automation, user)
    return Hosted(account, settings, SSH_PORT, "" if account == user else user)


def placed(given: object) -> Place:
    """The place given, a job's PLACE argument or a renewal's handed one, as the reach takes it; Refused where it is
    none of its form."""
    from claude_vm import route
    from claude_vm.control.job.main import Refused
    from claude_vm.schema import patterns

    held = given if isinstance(given, Mapping) else {}
    words = [held.get(each) for each in ("host", "name", "address", "hop_address", "hop_account")]
    numbers = [held.get(each) for each in ("vmid", "hop_port")]
    own = [held.get(each) for each in ("vm_ssh_route", "network_proxy", "tls_ca_file")]
    options, keys, automation = held.get("vm_ssh_options"), held.get(HOP_KEYS), held.get(AUTOMATION, "")
    repositories, push = held.get(REPOSITORIES), held.get(PUSH, False)
    if (
        not all(isinstance(each, str) and each for each in words)
        or not all(type(each) is int for each in numbers)
        or not all(isinstance(each, str) for each in own)
        or own[0] not in route.ROUTES
        or not isinstance(options, Mapping)
        or not all(isinstance(each, str) for pair in options.items() for each in pair)
        or not isinstance(keys, list)
        or not all(isinstance(each, str) for each in keys)
        or not isinstance(automation, str)
        or (automation and not patterns.full("account", automation))
        or (repositories is not None and not isinstance(repositories, list))
        or not all(isinstance(each, str) for each in repositories or ())
        or not isinstance(push, bool)
    ):
        raise Refused("The job was given no place for its machine: the service found none.")
    host, name, address, hop_address, hop_account = map(str, words)
    vmid, hop_port = (int(str(each)) for each in numbers)
    way, proxy, ca_file = map(str, own)
    held_options = {str(key): str(value) for key, value in options.items()}
    listed = None if repositories is None else tuple(map(str, repositories))
    return Place(
        host, name, address, vmid, hop_address, hop_account, hop_port, way, held_options, proxy, ca_file, tuple(keys),
        automation, listed, push,
    )  # fmt: skip


@dataclasses.dataclass(frozen=True)
class Machines:
    """The reach of a machine by its identity (main.Reach.machine), its host's settings through settings."""

    settings: Settings = layered

    async def machine(
        self, ctx: Context, identity: str, name: str | None = None, place: Mapping[str, object] | None = None
    ) -> Step:
        """identity's machine, at place (the job's PLACE argument where none is given), as a layer-2 step context and a
        base run of its own; Refused where name is given and is not its, where no key is filed for it, and where its
        host's settings or hop fail."""
        import asyncio

        from claude_vm import route
        from claude_vm.control.job import status_read
        from claude_vm.control.job.main import Refused
        from claude_vm.control.keys import store
        from claude_vm.control.service.api import Refused as Answered
        from claude_vm.engine import routes
        from claude_vm.guest import remote
        from claude_vm.guest.layer2 import step
        from claude_vm.ssh import runner

        where = placed(ctx.arguments.get(PLACE) if place is None else place)
        if name is not None and name != where.name:
            raise Refused(f"{identity} is {where.name} where the service found it, not {name}.")
        relay = os.environ.get(RELAY, "")
        if not relay:
            raise Refused("The job's unit names no relay for the fleet key (SSH_AUTH_SOCK).")
        try:
            key = await ctx.known(identity)
        except Answered as refused:
            raise Refused(f"No host key of {where.name}'s is filed for the fleet key ({refused.code}).") from None
        hosted = await self.settings(ctx, where)
        known = os.path.join(ctx.home, KNOWN.format(identity=identity))
        Path(known).write_text(f"{identity} {key}\n")
        control = os.path.dirname(ctx.control(hosted.user, hosted.vm_port))
        settled: dict[str, object] = {"route": "direct", "hop": {}, "policy": "yes"}
        env = {**os.environ, "SHELL": status_read.SHELL}
        dialled = await asyncio.to_thread(route.addresses_of, where.hop_address, LISTEN_MOST)
        if route.route_rule(where.route, dialled) == "host":
            hop, _ = await _hopped(ctx, await ctx.secret(store.HOP_KEY), where, control)
            settled = {**settled, "route": "host", "hop": hop}
        run = run_of(ctx, identity, where.name, where.host)
        given = {**layer.unsigned(where.options), AGENT_OPTION: relay}
        target = await routes.controller_target(
            run, identity, where.address, hosted.user, control, port=hosted.vm_port, known_hosts=known,
            ssh=runner.SSH_PROGRAM, settled=settled, given=given, environ=env,
        )  # fmt: skip
        if hosted.person and hosted.person != hosted.user:
            await _granted(run, target, env, hosted, where.name)
        settings = step_settings(hosted, where)
        return step.Context(
            run, target, identity, settings, env, ctx.stopping, None, remote.SUDO, None, person=hosted.person
        )


def step_settings(hosted: Hosted, where: Place) -> dict[str, object]:
    """The settings a step on where's machine reads: its host's for it (hosted's), its proxy and CA file as the service
    found them, and what a run sets for itself as a configure does (card L21l; configure.settings_of): vm_name its
    name, host_flag none, the controller's lines naming no host, and vm_repos and vm_push its record's, which its GitHub
    App token is minted by."""
    return {
        **hosted.settings, "network_proxy": where.proxy, "tls_ca_file": where.ca_file, "vm_name": where.name,
        "host_flag": "", "vm_repos": where.repositories, "vm_push": where.push,
    }  # fmt: skip


async def _granted(run: Job, target: runner.Target, env: Mapping[str, str], hosted: Hosted, name: str) -> None:
    """That the account the reach logs in as may act as the person through sudo -n (remote.person_command), asked of
    the machine once, before any step: Refused, naming what is missing, where it may not (sudo refused it: UNGRANTED),
    or where ssh did not reach it (UNREACHED, ssh's words)."""
    from claude_vm.control.job.main import Refused
    from claude_vm.guest import remote
    from claude_vm.ssh import runner
    from claude_vm.text import one_line

    words = remote.person_command(["true"], hosted.person)
    found = await runner.run(run, target, words, b"", runner.Limits(seconds=GRANT_SECONDS), dict(env))
    if isinstance(found, runner.Done) and found.status == 0:
        return
    why = one_line(getattr(found, "said", "") or getattr(found, "why", "") or type(found).__name__, 300)
    said = UNGRANTED if isinstance(found, runner.Done) else UNREACHED
    raise Refused(said.format(account=hosted.user, name=name, person=hosted.person, sudo=why, ssh=why) + ".")


def hop_file(home: str, name: str, host: str) -> str:
    """name, one of the hop's files, for host in a job's home: one a host, its name a digest of the host's, short for
    a socket's path."""
    return os.path.join(home, name.format(host=hashlib.sha256(host.encode()).hexdigest()[:HOST_DIGITS]))


def run_of(ctx: Context, identity: str, name: str, host: str) -> Job:
    """A base run of the job's own for the machine identity, called name, of host, in the job's home."""
    from claude_vm.runs import job as base

    folder = os.path.join(ctx.home, RUNS)
    made = base.create(
        folder, "login", f"{ctx.method} {name}", host, [identity], {"kind": "detach"}, False, names={identity: name}
    )
    ctx.register(made)
    return made


async def _hopped(ctx: Context, hop: Secret, place: Place, control: str) -> tuple[dict[str, object], str]:
    """hopped for place's host, its hop and the hop's key lines the place carries."""
    hop_at = (place.hop_address, place.hop_account, place.hop_port)
    return await hopped(ctx, hop, place.host, hop_at, place.hop_keys, control)


async def hopped(
    ctx: Context,
    hop: Secret,
    host: str,
    hop_at: tuple[str, str, int],
    hop_keys: Sequence[str],
    control: str,
) -> tuple[dict[str, object], str]:
    """The hop's settings for host (route.hop_settings), reached at hop_at (its address, account and port), its key's
    public half offered alone, its host's keys hop_keys' lines alone, written in the job's own file, and the socket of
    the job's own ssh-agent for that host, given the private half held to the hop's host key, once a job, named in
    every line of the hop's (IdentityAgent; review 696's L-A): Refused where hop_keys holds none, and where the agent
    did not take the key; that agent, or one whose ask was cancelled first, ended and its socket gone, never reused."""
    import asyncio
    import contextlib

    from claude_vm import route
    from claude_vm.control.job.main import Refused
    from claude_vm.control.job.status_read import HOP_LABEL, hop_words
    from claude_vm.control.keys import store
    from claude_vm.ssh import hostkeys, runner

    address, account, port = hop_at
    name = address if port == SSH_PORT else f"[{address}]:{port}"
    lines = "".join(f"{name} {text}\n" for text in hop_keys if text.isprintable())
    held = hostkeys.keys_in(lines.encode(), name)
    if not held:
        raise Refused(f"No host key of {host}'s is kept for its hop, so no machine on it is reached.")
    public, socket, hosts = (hop_file(ctx.home, each, host) for each in (HOP_PUBLIC, HOP_AGENT, HOP_HOSTS))
    settings = route.hop_settings(
        runner.SSH_PROGRAM, account, address, port, public, control, host, pinned=True, known_hosts=hosts,
        agent=socket,
    )  # fmt: skip
    if os.path.exists(socket):
        return dict(settings), socket
    Path(public).write_text(store.public(hop) + "\n")
    labelled = "".join(f"{HOP_LABEL.format(n)} {key.text}\n" for n, key in enumerate(held))
    Path(hosts).write_text(labelled + "".join(f"{name} {key.text}\n" for key in held))
    agent = await ctx.start([SSH_AGENT, "-D", "-a", socket])
    started = [agent]
    try:
        for _ in range(int(LISTEN_MOST / LISTEN_STEP)):
            if os.path.exists(socket) or agent.returncode is not None:
                break
            await asyncio.sleep(LISTEN_STEP)
        if not os.path.exists(socket):
            raise Refused("The job's ssh-agent for the hop did not listen.")
        words = [SSH_ADD, *hop_words(len(held), hosts)]
        started.append(await ctx.start(words, piped=True, env={**os.environ, RELAY: socket}))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(started[-1].communicate(hop.reveal().encode()), LISTEN_MOST)
        if started[-1].returncode == 0:
            return dict(settings), socket
        raise Refused("The job's ssh-agent for the hop did not take the hop's key.")
    except BaseException:
        for child in started:
            with contextlib.suppress(ProcessLookupError):
                child.kill()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(socket)
        for child in started:
            await child.wait()
        raise
