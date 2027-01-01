"""aw code at a client of the controller (card L21g, docs/architecture/engine/11-control.md §16.11): the machine's road
asked of the controller (machine.road, for the editor device's key), then the base's window (engine/code.py's Opening)
over it: the alias and the jump's block written by jump.write, the reach, the session copy and the carry through the
jump with the editor key. The blocks this client's writer made through this controller's jump for a machine the editor
no longer holds are taken out first (departed); another controller's or fleet's, and one written by hand, never are."""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast, override

from claude_vm.control.client import jump, state, transport
from claude_vm.engine import aliases, code, fleet, report
from claude_vm.proxmox import BLOCK_RE, ORIGIN_RE
from claude_vm.schema import printer, switches
from claude_vm.schema.words import EXITS, Line

if TYPE_CHECKING:
    from claude_vm.engine import routes
    from claude_vm.fleet.paths import Home
    from claude_vm.runs.attached import Context

ROAD: Final = "machine.road"
UNKNOWN: Final = "road.unknown"
STOPPED: Final = "road.stopped"
RUNNING: Final = "running"
UNROADED: Final = (
    "error: the controller {controller} gives no road to {name}: {why}. {status} shows the machines it reads;"
    " an editor device is given a machine on the controller's page"
)
UNKEYED: Final = (
    "error: no editor device is enrolled at this computer for the controller {controller} ({key} is not read): {add}"
    " enrols one, and the controller's page gives it its machines"
)
STOPPED_SAID: Final = (
    "error: {name} is stopped, so there is nothing to connect to: {start} starts it; then run this again, {again}"
)
NO_ADDRESS: Final = (
    "error: {name} is running and reported no address, so there is nothing to connect to: {status} shows the fleet;"
    " wait for its guest agent, and run this again"
)
TAKE_OVER: Final = (
    "error: --take-over is refused at a client of the controller {controller}: a run of the controller's on a machine"
    " is not read at this computer, so there is none here to take over. Nothing was run"
)
UNASKED: Final = "error: the controller {controller} did not answer {road}: {why}"
LEFT_OUT: Final = "Not opening {name}: {why}."
PRUNED: Final = "Removed, the aliases this computer wrote for a machine its editor device no longer holds: {names}."
COUNTED_THERE: Final = (
    "GitHub left as it is: the count of GitHub's device-flow logins reads the fleet's hosts, which the controller"
    " alone reaches; {login} signs gh in there."
)
THROUGH: Final = re.compile(r"^    ProxyJump (?P<hop>\S+)$", re.M)


class Through:
    """The route the window's later steps are told of (engine/routes.py's Route in its place): through the jump."""

    through = True


@dataclasses.dataclass(frozen=True)
class Road:
    """What machine.road answered: the machine's road (jump.Machine), every machine the editor device holds, and what
    its record keeps switched off, each of the switch-off list (schema/switches.py)."""

    machine: jump.Machine
    held: tuple[str, ...]
    switched_off: tuple[str, ...] = ()


def public(controller: state.Controller) -> str:
    """The editor device's public key line, read from its private key; OSError or ValueError where it is no key."""
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_ssh_private_key(controller.editor_key.read_bytes(), None)
    line = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return " ".join(line.decode("ascii").split()[:2])


def asked(session: transport.Session, name: str, key: str) -> Road:
    """machine.road for name and the editor key: the road; transport.Answered as the controller refused it."""
    answer = session.call(ROAD, {"name": name, "key": key})
    said = answer if isinstance(answer, Mapping) else {}
    fields = [str(said.get(each) or "") for each in ("name", "address", "user", "identity", "host_key")]
    held, off = said.get("held"), said.get("switched_off")
    if fields[0] != name or not fields[3]:
        raise transport.Answered(UNKNOWN, "its answer named another machine, or none", {})
    named = [each for each in off if isinstance(each, str)] if isinstance(off, list) else []
    switched = tuple(each for each in named if each in switches.OFF)
    holds = tuple(str(each) for each in held) if isinstance(held, list) else ()
    return Road(jump.Machine(*fields), holds, switched)


def written(text: str) -> list[tuple[str, str]]:
    """Each block of the managed file's text this client's writer made, as (name, controller ID): the jump's own
    (jump.named, recording that ID) and each alias through one (its ProxyJump that jump, recording that ID)."""
    found: list[tuple[str, str]] = []
    for block in BLOCK_RE.finditer(text):
        name, body = block.group("name"), block.group("body")
        origin = ORIGIN_RE.search(body)
        through = THROUGH.search(body)
        if origin is None:
            continue
        owner = origin.group("origin")
        own = jump.named(owner)
        if name == own or (through is not None and through.group("hop") == own):
            found.append((name, owner))
    return found


def departed(text: str, controller: str, held: Sequence[str]) -> list[str]:
    """Of the blocks this client's writer made (written), its aliases through controller's jump for a machine held no
    longer names: never a block of another controller's, which another fleet here may hold (review 650's M1)."""
    own = jump.named(controller)
    return [name for name, owner in written(text) if owner == controller and name != own and name not in held]


class Opening(code.Opening):
    """The base's window at a client: found by the controller's road, reached through the jump, its alias written."""

    def __init__(
        self,
        ctx: Context,
        host: fleet.Host,
        asked: code.Asked,
        key: str,
        route: routes.Route | None = None,
        *,
        road: Road,
        controller: state.Controller,
        files: aliases.Files,
    ) -> None:
        super().__init__(ctx, host, asked, key, route)
        self.road, self.controller, self.files = road, controller, files

    @override
    async def find(self) -> fleet.Target:
        """The machine as the controller gave it, the departed blocks taken out first, and what its record keeps
        switched off applied (Opening._kept)."""
        import asyncio

        machine = self.road.machine
        text = await asyncio.to_thread(aliases.read, self.files.config) or ""
        gone = departed(text, self.controller.controller, self.road.held)
        try:
            await aliases.remove(self.files, gone)
        except aliases.Refused as refused:
            raise code.Failed(refused.sentence) from None
        if gone:
            report.say(self.ctx, None, "fleet", PRUNED.format(names=", ".join(gone)), "")
        target = fleet.Target(
            fleet.MACHINE, machine.name, machine.identity, "", "", code.PLAN_VMID, machine.user, machine.address
        )
        self.target, self.machine = target, target.identity
        self._kept(self.road.switched_off)
        self.ctx.emit("stage", self.machine, code.STAGE, name=machine.name)
        self.step("find")
        self.step("find", "done")
        return target

    @override
    async def reach(self, target: fleet.Target) -> tuple[routes.Route, aliases.Rules, aliases.Alias, str, str]:
        """The alias and the jump's block written (jump.write), then the machine reached through them as its account
        with the editor key, checked under its identity in the product's known-hosts file; its home read as the base's
        reach reads it."""
        from claude_vm.engine import routes
        from claude_vm.fleet import paths
        from claude_vm.ssh import runner

        self.step("reach")
        rules = dataclasses.replace(
            aliases.Rules.of(self.host, (target.name,), through=True), origin=self.controller.controller
        )
        try:
            done = await jump.write(self.ctx.job, self.files, self.controller, [self.road.machine], rules)
        except aliases.Refused as refused:
            raise code.Failed(refused.sentence) from None
        if target.name not in done.written:
            why = next((each["why"] for each in done.left_out if each["name"] == target.name), "it was not written")
            raise code.Failed(LEFT_OUT.format(name=target.name, why=why.rstrip(".")))
        alias = jump.alias(self.road.machine, jump.hop(self.controller))
        aliases.said_written(self.ctx, done, rules, self.files, [alias])
        control = paths.control_dir(self.host.environ)
        settled: dict[str, object] = {"route": "direct", "hop": {}, "policy": runner.STRICT}
        through = {"ProxyJump": jump.hop(self.controller).name}
        try:
            self.reached = await routes.controller_target(
                self.ctx.job, target.identity, target.address, target.user, str(control),
                known_hosts=str(self.files.known_hosts), ssh=rules.ssh, settled=settled, given=through,
                environ=self.host.environ, identity_file=str(self.controller.editor_key),
            )  # fmt: skip
        except runner.Refused as refused:
            raise code.Failed(f"{target.name}: {refused}") from None
        where = target.name
        home = ""
        if not str(self.settings.get("vm_projects_dir") or "") or self.handoff.on or self.carry.on:
            read = await self.read("home", [target.user], where)
            if read.status != 0:
                raise self.ssh_failed(read, where)
            home = code.home_checked(read.lines, target.user, target.name)
        self.step("reach", "done")
        return cast("routes.Route", Through()), rules, alias, where, home

    @override
    async def alias(self, route: routes.Route, rules: aliases.Rules, target: fleet.Target, root: str) -> None:
        """Written already, by the reach (jump.write)."""
        self.step("alias")
        self.step("alias", "done")

    @override
    def notes_values(
        self, target: fleet.Target, settled: Mapping[str, Any], plan: Mapping[str, Any], through: bool, live: str
    ) -> dict[str, object]:
        """The base's values and the controller asked (code_client), so that the notes say what a client has: the
        controller's VM, the alias aw code writes again and the key the controller holds (review 650's M2)."""
        return {**super().notes_values(target, settled, plan, through, live), "code_client": self.controller.controller}

    @override
    async def github_decided(
        self, target: fleet.Target, settled: Mapping[str, Any], where: str, route: routes.Route
    ) -> None:
        """The base's step, but GitHub's device flow, whose count reads the fleet's hosts: held, with login's line."""
        from claude_vm.engine import signin_github
        from claude_vm.guest.signin import github as device

        if not (settled["terminal"] and self.editor.get("claude_terminal") == "started" and self.github_web()):
            await super().github_decided(target, settled, where, route)
            return
        assert self.reached is not None
        state = await device.held(self.ctx.job, self.reached, dict(self.host.environ))
        if state == device.SIGNED_IN:
            self.github_held, self.github_go = "", None
            return
        if state == device.TOO_OLD:
            self.github_held, self.github_go = code.GITHUB_TOO_OLD.format(old=code.github_too_old_said(True)), False
            return
        login = Line("login", {"names": [target.name], "only": signin_github.NAME}, host_flag="")
        self.github_held, self.github_go = printer.said(COUNTED_THERE, {"login": login}), False


def word(
    where: Home,
    controller: state.Controller,
    control_dir: Path,
    given: Any,
    values: Mapping[str, object],
    environ: Mapping[str, str],
    *,
    connect: Callable[[state.Controller, Path], transport.Session] = transport.connect,
) -> int:
    """code at a client: the road asked, then the window run as the base runs one, under the machine's run lock."""
    import sys

    from claude_vm.engine import claims
    from claude_vm.fleet import opened, overrides, paths

    words = tuple(str(each) for each in getattr(given, "set", ()) or ())
    name = str(values.get("name") or "")
    named = {"controller": controller.controller}
    if values.get("take_over") is True:
        print(TAKE_OVER.format(**named), file=sys.stderr)
        return EXITS["refused"]
    asked_for = code.Asked(name, str(values.get("project") or ""), str(values.get("editor") or ""),
                           str(values.get("session") or ""), values.get("take_over") is True,
                           claims.given({"set": list(words)}), getattr(given, "source", None))  # fmt: skip
    try:
        settings = overrides.resolve(where, fleet.LISTED, overrides.run_values(words, secrets=(), environ=environ),
                                     machine=name, environ=environ)  # fmt: skip
        code.before(asked_for, code._values(settings))
        host = opened.machines_alone(where, settings, environ=environ, vault={}, vault_key=None)
    except (overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        print(f"error: {str(error).removeprefix('error: ')}", file=sys.stderr)
        return EXITS["refused"]
    except code.Failed as failed:
        print(f"error: {failed.sentence.removeprefix('error: ')}", file=sys.stderr)
        return EXITS["refused"]
    try:
        line = public(controller)
    except (OSError, ValueError, TypeError) as error:
        add = Line("control", {"add_device": "editor"}, host_flag="")
        said = printer.said(UNKEYED, {**named, "key": controller.editor_key, "add": add})
        print(f"{said} ({error})", file=sys.stderr)
        return EXITS["refused"]
    try:
        session = connect(controller, control_dir)
        try:
            road = asked(session, name, line)
        finally:
            session.close()
    except transport.Answered as answered:
        print(unroaded(answered, name, controller.controller), file=sys.stderr)
        return EXITS["refused"]
    except (transport.Lost, transport.Skewed) as lost:
        print(UNASKED.format(road=ROAD, why=getattr(lost, "why", lost), **named), file=sys.stderr)
        return EXITS["failed"]
    files = aliases.Files.of(environ, paths.state(where))
    made = functools.partial(Opening, road=road, controller=controller, files=files)
    return _run(where, host, asked_for, settings, given, values, made, controller.controller)


def unroaded(answered: transport.Answered, name: str, controller: str) -> str:
    """What the road's refusal says: a held machine stopped, or running with no address, as the base's code says it
    (review 650's L3); any other refusal UNROADED."""
    status = Line("status", {}, host_flag="")
    if answered.code == STOPPED and answered.facts.get("state") == RUNNING:
        return printer.said(NO_ADDRESS, {"name": name, "status": status})
    if answered.code == STOPPED:
        start = Line("deploy", {"names": [name], "start": True}, host_flag="")
        again = Line("code", {"name": name}, host_flag="")
        return printer.said(STOPPED_SAID, {"name": name, "start": start, "again": again})
    filled = {"controller": controller, "name": name, "why": transport.told(answered), "status": status}
    return printer.said(UNROADED, filled)


def _run(
    where: Home,
    host: fleet.Host,
    asked_for: code.Asked,
    settings: Mapping[str, Any],
    given: Any,
    values: Mapping[str, object],
    made: Callable[..., code.Opening],
    controller: str,
) -> int:
    """The window as code.run runs one: a run of its own under the machine's run lock, said by the live view."""
    from claude_vm import runs
    from claude_vm.fleet import paths
    from claude_vm.runs import live, locks, textlog

    asked_for, starter = code.started(asked_for, given)
    verbosity = getattr(given, "verbosity", 0)
    title = printer.line("code", values, refused=True, host_flag="")

    async def body(ctx: Context) -> int:
        live.Live(ctx.job, code.DECLARED, verbosity=verbosity if isinstance(verbosity, int) else 0,
                  cancelled=ctx.cancelled, title=title, host="")  # fmt: skip
        try:
            await code.window(ctx, host, asked_for, made=made)
        except code.Failed as failed:
            if ctx.cancelled.is_set():
                return EXITS["cancelled"]
            return EXITS["refused"] if failed.refused else EXITS["failed"]
        return EXITS["done"]

    draft = runs.Draft(
        paths.jobs_dir(where), "code", title, controller, [], starter, True,
        values=values, lock_machines=[(controller, asked_for.name)],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)), logs=textlog.logs(where, given),
    )  # fmt: skip
    return runs.run(draft, body)
