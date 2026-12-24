"""The golden image, a deploy's last link (card E18; docs/architecture/engine/4-engine.md §16.4): `select` chooses each
new VM's template by an equal key on its node, `build` clones the base into the pool as a build VM, bakes and
generalises it and makes it a golden, and `collect` deletes the images of this engine's that their age gives up, each
decided by the functions of lib/claude_vm/proxmox.py. An image is this engine's by its record alone. Blocking but
build, which a workflow awaits; standard library, fleet/, pve/, engine/record.py and proxmox.py at import."""

from __future__ import annotations

import dataclasses
import functools
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .. import proxmox
from ..guest import keys as ssh_keys
from ..pve.answers import ProxmoxError, Task, VmConfig
from ..pve.client import FILE, TASK_ENDED, Denied, Exists, Locked, Proxmox
from ..pve.ownership import BUILD, GOLDEN, build_notes
from ..schema.patterns import full
from ..text import one_line
from ..vendors.transport import TransportError
from . import fleet, record

if TYPE_CHECKING:
    from ..pve.template import Compared
    from ..ssh import runner
    from .routes import Route

__all__ = [
    "Built",
    "Choice",
    "Collected",
    "Wanted",
    "build",
    "collect",
    "digest",
    "leftovers",
    "on",
    "select",
    "wanted",
]

SETTING = "proxmox_template_golden"
BUILD_NUMBER = 1
MAX_AGE = 604800
COLLECT_AGE = 1209600
FRESH = 1800
BAKING = 1500
OPTIONS: Mapping[str, object] = {
    "proxmox_template_golden_disk_size": "12G",
    "proxmox_template_golden_cores": 2,
    "proxmox_template_golden_memory_mb": 4096,
}
STRIPPED = ("ciuser", "cipassword", "sshkeys", "nameserver", "searchdomain", "tags")
BOOT_DISK = "scsi0"
SHOWN = 12
ATTEMPTS = 5
SHUTDOWN = 300
STOPPED = "The golden template's build was stopped, which changes none of this deploy's VMs: a later deploy builds one."
LEFT = "The build VM, {name}, may be left."
CUT = "The build VM, {name}, is being deleted, and may be left where this run ends before it says so."
UNSHARED = (
    "its build VM can take no shared connection, which its keys' deletion needs: this computer's home has too long a"
    " path"
)
ANOTHER = "the machine at the build VM's address is not the build VM, so nothing was done to it"
UNSHOWN = "the machine at the build VM's address did not show it is the build VM, so nothing more was done to it"
PRODUCT_UUID = "/sys/class/dmi/id/product_uuid"
SUDO = "/usr/bin/sudo"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
GIB = 1024**3
LANDING = 120.0
STOPPING = 120.0


class Failed(Exception):
    """A step of a golden's build did not go well: why, one sentence."""


@dataclasses.dataclass(frozen=True)
class Choice:
    """Which template a new VM is cloned from, proxmox.golden_choice's: the golden's VMID and name (None and "" for the
    base), the key, the base's VMID and its configuration's digest, the size a golden is built at, whether one of the
    key is wanted, and why not."""

    vm: str
    node: str
    key: str = ""
    base: int | None = None
    digest: str = ""
    disk: str = ""
    golden: int | None = None
    golden_name: str = ""
    wanted: bool = False
    exists: bool = False
    said: str = ""


@dataclasses.dataclass(frozen=True)
class Wanted:
    """A golden one run builds, proxmox.golden_targets': its key, its base's VMID, the digest of that base's
    configuration and its node, its disk, its VMs."""

    key: str
    base: int
    digest: str
    node: str
    disk: str
    vms: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Collected:
    """What a look at the images found: whether another run builds the key now, the VMIDs deleted, each line said."""

    busy: bool = False
    deleted: tuple[int, ...] = ()
    said: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Built:
    """A build's end, never the run's: the golden's VMID and name where one was made (None, ""), each line said, and
    whether it failed: never where another run's build, no room or a base changed since its key was read made none."""

    made: int | None
    name: str
    said: tuple[str, ...]
    failed: bool = False


def now() -> str:
    """Now, in UTC, as the records keep a time."""
    return datetime.now(UTC).strftime(STAMP)


def _value(host: Any, name: str) -> object:
    return host.values[name].value


def on(host: Any) -> bool:
    """Whether golden images are on for host's runs: the setting proxmox_template_golden, off by default."""
    return _value(host, SETTING) is True


def option(host: Any, name: str) -> object:
    """A golden's option: the run's settings' value where they hold one, else its row's default."""
    found = host.values.get(name)
    return OPTIONS[name] if found is None else found.value


def _secrets(host: Any) -> tuple[Any, ...]:
    password = getattr(host, "password", None)
    return (*host.secrets.values(), *host.tokens.values(), *((password,) if password is not None else ()))


def digest(host: Any) -> str:
    """The image's digest for host's settings, guest/image.py's key: image.Refused, by the option's name alone, where an
    image option holds a secret of the run's."""
    from ..guest import image

    return image.key(host.values, secrets=_secrets(host))


def _label(host: Any) -> str:
    return str(_value(host, "vm_label")).lower()


def golden_name(host: Any, key: str) -> str:
    """The name a golden of key carries: the label, -golden-, the key's first digits."""
    return f"{_label(host)}-golden-{key[:SHOWN]}"


def build_name(host: Any, key: str) -> str:
    """The name a build VM of key carries: the label, -build-, the key's first digits."""
    return f"{_label(host)}-build-{key[:SHOWN]}"


def build_tag(host: Any) -> str:
    """The one tag a build VM carries, never the label: <label>-build."""
    return f"{_label(host)}-build"


def _image(config: VmConfig) -> record.Record | None:
    """The record of config's notes where it is a golden's or a build's naming its own UUID; None for any other."""
    try:
        found = record.read(config)
    except record.Unreadable:
        return None
    return found if found is not None and found.kind in record.IMAGES and found.uuid else None


def _as_proxmox_py(found: record.Record, name: str, node: str, template: bool) -> dict[str, object]:
    """found as proxmox.py's functions read an image: its config, with their record line of its kind in its notes."""
    if found.kind == GOLDEN:
        values = {"key": found.key, "build": found.build, "node": node, "built": found.built, "disk": found.disk}
        notes = proxmox.golden_record(values)
    else:
        notes = proxmox.build_record({"key": found.key, "started": found.built})
    return {"name": name, "template": int(template), "description": notes, "tags": ""}


def _size(text: str) -> str:
    """A size as a record holds one: as it is where it is whole G or T, else its bytes rounded up to whole GiB."""
    if full("disk", text):
        return text
    return f"{max(1, math.ceil(proxmox.proxmox_disk_bytes(text) / GIB))}G"


def select(host: Any, name: str, disk: str, base: Compared, *, key_digest: str, at: str | None = None) -> Choice:
    """The template the new VM name, of size disk, is cloned from, by proxmox.golden_choice over the base template base
    names and the goldens of this engine's on its node in the pool, by their records: GETs alone."""
    client, node = host.client, base.node
    if base.template_id is None:
        return Choice(name, node, said="the base template is not on the host")
    base_config = client.config(node, base.template_id, host.nic)
    listing: list[dict[str, object]] = [
        {"type": "qemu", "name": base_config.name, "node": node, "vmid": base.template_id, "template": 1}
    ]
    configs: dict[str, dict[str, object]] = {
        str(base.template_id): {"digest": base_config.digest, BOOT_DISK: base_config.values.get(BOOT_DISK, "")}
    }
    for entry in client.pool(host.pool).members:
        if entry.type != "qemu" or entry.vmid is None or entry.vmid == base.template_id:
            continue
        if not entry.template:
            listing.append({"type": "qemu", "name": entry.name, "node": entry.node, "vmid": entry.vmid, "template": 0})
            continue
        if entry.node != node:
            continue
        config = client.config(entry.node, entry.vmid, host.nic)
        found = _image(config)
        if found is None or found.kind != GOLDEN or not config.template:
            continue
        listing.append({"type": "qemu", "name": config.name, "node": node, "vmid": entry.vmid, "template": 1})
        configs[str(entry.vmid)] = _as_proxmox_py(found, config.name, node, True)
    made = proxmox.golden_choice(
        listing,
        configs,
        name,
        base_config.name,
        node,
        golden_name(host, ""),
        at or now(),
        MAX_AGE,
        disk,
        BOOT_DISK,
        str(option(host, "proxmox_template_golden_disk_size")),
        key_digest,
        BUILD_NUMBER,
    )
    key, size, named, sentence = made["key"], made["disk"], made["golden_name"], made["said"]
    wants, exists = made["wanted"], made["exists"]
    assert isinstance(key, str) and isinstance(size, str) and isinstance(named, str) and isinstance(sentence, str)
    assert isinstance(wants, bool) and isinstance(exists, bool)
    return Choice(
        name,
        node,
        key=key,
        base=int(made["base"]) if made["base"] else None,
        digest=base_config.digest,
        disk=_size(size) if size else "",
        golden=int(made["golden"]) if made["golden"] else None,
        golden_name=named,
        wanted=wants,
        exists=exists,
        said=sentence,
    )


def wanted(choices: Sequence[Choice]) -> Wanted | None:
    """The golden a run builds for choices, proxmox.golden_targets': the first VM that wants one names it; None."""
    found = proxmox.golden_targets({each.vm: dataclasses.asdict(each) for each in choices})
    if not found:
        return None
    key, base, disk = found["key"], found["base"], found["disk"]
    assert isinstance(key, str) and isinstance(base, int) and isinstance(disk, str)
    first = next(each for each in choices if each.key == key)
    return Wanted(key, int(base), first.digest, first.node, disk, tuple(found["vms"]))


def _delete(
    host: Any, owned: fleet.Owned, running: bool = False, again: Callable[[], fleet.Owned] | None = None
) -> None:
    """owned deleted, stopped first where it runs (running, its target's read), its stop followed for STOPPING seconds
    and sent once more where the file lock refused it, then owned again from a read after it (again): Proxmox refuses
    to delete a running VM. With no again, a golden's, which is never stopped, a running one is Failed, nothing sent."""
    client = host.client
    if running:
        if again is None:
            raise Failed("it runs, and only a build VM is stopped on the way to its deletion")
        for attempt in (1, 2):
            try:
                client.follow(client.stop(owned), STOPPING)
                break
            except Locked as locked:
                if locked.lock != FILE or attempt == 2:
                    raise
        owned = again()
    client.follow(client.delete(owned))


def _member(host: Any, task: Task) -> fleet.Target:
    """The member of host's pool that task's clone made, read now."""
    found = [each for each in fleet.members(host) if each.vmid == task.vmid and each.node == task.node]
    if not found:
        raise Failed(f"the build VM at VMID {task.vmid} is no member of the pool {host.pool}")
    return found[0]


def _images(host: Any) -> list[tuple[fleet.Target, fleet.Owned]]:
    """Each member of host's pool that is an image of this engine's by its record, with the Owned it is deleted by."""
    found = []
    for target in fleet.members(host):
        try:
            found.append((target, fleet.aged(target)))
        except fleet.NotOwned:
            continue
    return found


def _ahead(found: record.Record, at: str) -> record.Record:
    """found, its built made at where it is ahead of at by FRESH seconds or less: a build another computer's clock
    stamped, fresh, which proxmox.py's build_leftovers would take for stale."""
    try:
        ahead = (datetime.strptime(found.built, STAMP) - datetime.strptime(at, STAMP)).total_seconds()
    except ValueError:
        return found
    return dataclasses.replace(found, built=at) if 0 < ahead <= FRESH else found


def leftovers(host: Any, key: str, *, at: str | None = None) -> Collected:
    """The build VMs this engine's runs left on host, by proxmox.build_leftovers: busy where one of key started within
    FRESH seconds, another run's; each stale one deleted, whatever its run, by its record alone."""
    when = at or now()
    images = [(target, owned) for target, owned in _images(host) if not target.template and target.record is not None]
    builds = [
        {
            "vmid": str(target.vmid),
            "config": _as_proxmox_py(_ahead(target.record, when), target.name, target.node, False),
        }
        for target, _ in images
        if target.record is not None
    ]
    found = proxmox.build_leftovers(
        builds, key, when, FRESH, build_name(host, ""), golden_name(host, ""), build_tag(host)
    )
    return _deleted(host, images, found["stale"], busy=found["busy"])


def _now(host: Any, target: fleet.Target) -> tuple[fleet.Target, fleet.Owned] | None:
    """The image of this engine's at target's place in host's pool, read now, with the Owned aged() made of it."""
    return {each.vmid: (each, made) for each, made in _images(host)}.get(target.vmid)


def _stopped(host: Any, target: fleet.Target, owned: fleet.Owned) -> fleet.Owned:
    """owned, a build VM its age deletes, aged() again from a read of the pool after its stop: Failed where that read
    finds no build VM of its UUID, its name and its record at its place."""
    read = _now(host, target)
    judged = (owned.uuid, target.name, target.record)
    if read is None or read[0].template or (read[1].uuid, read[0].name, read[0].record) != judged:
        raise Failed("it changed, or left the pool, once stopped, and is judged again before it is deleted")
    return read[1]


def _deleted(
    host: Any, images: Sequence[tuple[fleet.Target, fleet.Owned]], stale: Sequence[str], *, busy: bool = False
) -> Collected:
    deleted: list[int] = []
    said: list[str] = []
    for target, owned in images:
        if str(target.vmid) not in stale:
            continue
        try:
            read = _now(host, target)
            if read is None or (read[1].uuid, read[1].digest) != (owned.uuid, owned.digest):
                said.append(f"{target.said} was not deleted: it changed, or left the pool, since its age was judged")
                continue
            fresh, again = read
            stopped = None if fresh.template else functools.partial(_stopped, host, fresh, again)
            _delete(host, again, fresh.running, stopped)
        except (Failed, fleet.Refused, ProxmoxError, TransportError) as error:
            said.append(f"{target.said} was not deleted: {one_line(fleet.sentence(error), 300)}")
            continue
        deleted.append(target.vmid)
        said.append(f"{target.said}, an image of this fleet's past its age, is deleted")
    return Collected(busy=busy, deleted=tuple(deleted), said=tuple(said))


def collect(host: Any, *, at: str | None = None) -> Collected:
    """The goldens of this engine's on host built more than COLLECT_AGE seconds ago, by proxmox.golden_collectable,
    deleted; none a run could still select, which MAX_AGE, half of it, holds."""
    goldens: list[tuple[fleet.Target, fleet.Owned]] = []
    ages: list[dict[str, object]] = []
    for target, owned in _images(host):
        if not target.template:
            continue
        config = host.client.config(target.node, target.vmid, host.nic)
        found = _image(config)
        if found is None or config.digest != owned.digest:
            continue
        goldens.append((target, owned))
        ages.append({"vmid": str(target.vmid), "config": _as_proxmox_py(found, config.name, target.node, True)})
    return _deleted(host, goldens, proxmox.golden_collectable(ages, at or now(), COLLECT_AGE))


def _room(host: Any, node: str) -> str:
    """Why node has no room for a build VM, "" where it has or its figures cannot be read."""
    try:
        status = host.client.node_status(node)
    except (Denied, ProxmoxError, TransportError):
        return ""
    if status.memory_total is None or status.memory_used is None:
        return ""
    mebibytes = option(host, "proxmox_template_golden_memory_mb")
    assert isinstance(mebibytes, int)
    need = int(mebibytes) * 1024 * 1024
    free = status.memory_total - status.memory_used
    if free >= need:
        return ""
    return f"{node} has {free / GIB:.1f} GiB free, and a golden's build VM needs {need / GIB:.1f} GiB"


@dataclasses.dataclass
class _Building:
    """One build in one run: its run, host, route and what it builds; the clone's task, whether its follow ended OK
    (landed), the Owned once made, and what its looks for other builds said."""

    ctx: Any
    host: Any
    route: Route | None
    want: Wanted
    at: Callable[[], str]
    keys: tuple[str, ...] = ()
    task: Task | None = None
    landed: bool = False
    owned: fleet.Owned | None = None
    since: float = 0.0
    said: list[str] = dataclasses.field(default_factory=list)

    async def call[**P, T](self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        import asyncio

        return await asyncio.to_thread(function, *args, **kwargs)

    @property
    def client(self) -> Proxmox:
        return self.host.client

    async def _target(self) -> fleet.Target:
        assert self.task is not None
        return await self.call(_member, self.host, self.task)

    async def _own(self) -> fleet.Owned:
        assert self.task is not None
        self.owned = fleet.built(await self._target(), job=self.ctx.job.id, clone=self.task)
        return self.owned

    async def _taken(self) -> str:
        """The line said where another run builds a golden of the key now, "" where none does (leftovers)."""
        found = await self.call(leftovers, self.host, self.want.key, at=self.at())
        self.said += [each for each in found.said if each not in self.said]
        if not found.busy:
            return ""
        key, vms = self.want.key[:SHOWN], ", ".join(self.want.vms)
        cut = f"Another run is building a golden template of key {key}, or one was cut short in the last {FRESH // 60}"
        return f"{cut} minutes: {vms} cloned the base template." if vms else f"{cut} minutes."

    async def _clone(self) -> str:
        """The build VM cloned under the host's template section, shared, which a rebuild of the base holds alone: "",
        or the line said where none is, the base changed since its key was made or another run building it by then."""
        from ..runs import lock_sets, locks

        async with locks.section(self.ctx, lock_sets.section_name("template", self.host.name), shared=True):
            taken = await self._taken()
            if taken:
                return taken
            base = await self.call(self.client.config, self.want.node, self.want.base, self.host.nic)
            if base.digest != self.want.digest:
                key, vms = self.want.key[:SHOWN], ", ".join(self.want.vms)
                changed = f"No golden template of key {key} is built: the base template changed"
                return f"{changed} after {vms} cloned it." if vms else f"{changed} since its key was read."
            await self._cloned()
            return ""

    async def _cloned(self) -> None:
        name = build_name(self.host, self.want.key)
        storage = str(_value(self.host, "proxmox_storage") or "") or None
        for _ in range(ATTEMPTS):
            newid = await self.call(self.client.next_id)
            async with self.ctx.shield(f"the clone of the build VM {name}"):
                try:
                    task = await self.call(
                        self.client.clone,
                        self.want.node,
                        self.want.base,
                        newid,
                        name,
                        self.host.pool,
                        full=True,
                        storage=storage,
                        description=build_notes(self.ctx.job.id),
                    )
                    self.task = task
                    await self.call(self.client.follow, task, None, None)
                    self.landed = True
                except Exists:
                    self.task = None
                    continue
                owned = await self._own()
                job = self.ctx.job.id
                self.since = _clock()
                made = record.Record(kind=BUILD, uuid=owned.uuid, job=job, key=self.want.key, built=self.at())
                await self.call(record.image, self.client, owned, made)
            return
        raise Failed(f"each of {ATTEMPTS} free VMIDs was taken before the build VM's clone landed")

    def _settings(self) -> dict[str, object]:
        host = self.host
        cores, memory = option(host, "proxmox_template_golden_cores"), option(host, "proxmox_template_golden_memory_mb")
        assert isinstance(cores, int) and isinstance(memory, int)
        changes: dict[str, object] = {
            "cores": int(cores),
            "memory": int(memory),
            "agent": "enabled=1",
            "ciuser": str(_value(host, "vm_user")),
            "ipconfig0": "ip=dhcp",
            "tags": [build_tag(host)],
        }
        listed = _value(host, "vm_ssh_public_keys") or ()
        assert isinstance(listed, (list, tuple))
        keys = ssh_keys.besides([str(each) for each in listed], self.keys)
        if keys:
            changes["sshkeys"] = "\n".join(keys)
        servers = _value(host, "vm_nameservers") or ()
        assert isinstance(servers, (list, tuple))
        nameservers = [str(each) for each in servers]
        if nameservers:
            changes["nameserver"] = " ".join(nameservers)
        if _value(host, "vm_searchdomain"):
            changes["searchdomain"] = str(_value(host, "vm_searchdomain"))
        return changes

    async def _up(self) -> fleet.Target:
        from ..pve import agent

        owned = self.owned
        assert owned is not None
        await self.call(self.client.edit_config, owned, lambda _: self._settings(), self.ctx.stopping)
        config = await self.call(self.client.config, owned.node, owned.vmid, self.host.nic)
        has = proxmox.proxmox_disk_bytes(str(config.values.get(BOOT_DISK) or ""))
        if has < proxmox.proxmox_disk_bytes(self.want.disk):
            task = await self.call(self.client.resize, owned, BOOT_DISK, self.want.disk, self.ctx.stopping)
            await self.call(self.client.follow, task, None, self.ctx.stopping)
        await self.call(self.client.follow, await self.call(self.client.start, owned, self.ctx.stopping))
        for _ in range(ATTEMPTS):
            await agent.wait_for_address(
                self.client, owned.node, owned.vmid, config.mac, agent.DEADLINE, self.ctx.cancelled
            )
            target = await self._target()
            if address := await self.call(fleet.address, self.host, target):
                return dataclasses.replace(target, address=address)
        raise Failed("the build VM's guest agent no longer reports an address")

    async def _baked(self) -> str:
        """The build after its clone, given up past BAKING seconds from its record's stamp (§16.4): the golden's
        name."""
        import asyncio

        bound = asyncio.timeout_at(self.since + BAKING)
        try:
            async with bound:
                machine = await self._up()
                await bake(self.ctx, self.host, self.route, machine, self.want.key)
                return await self._golden()
        except TimeoutError:
            if not bound.expired():
                raise
            raise Failed(
                f"it was not made a template within {BAKING // 60} minutes of its clone, so it is given up before"
                " another run would take its build VM for one left over"
            ) from None

    async def _golden(self) -> str:
        owned = self.owned
        assert owned is not None and self.task is not None
        task = await self.call(self.client.shutdown, owned, SHUTDOWN, True)
        await self.call(self.client.follow, task)
        config = await self.call(self.client.config, owned.node, owned.vmid, self.host.nic)
        held = [key for key in STRIPPED if key in config.values]
        if held:
            await self.call(self.client.edit_config, owned, lambda _: {"delete": held})
        name = golden_name(self.host, self.want.key)
        made = record.Record(
            kind=GOLDEN,
            uuid=owned.uuid,
            job=self.ctx.job.id,
            key=self.want.key,
            built=self.at(),
            disk=self.want.disk,
            build=BUILD_NUMBER,
        )
        await self.call(record.image, self.client, owned, made, name=name)
        target = await self._target()
        back = await self.call(self.client.config, target.node, target.vmid, self.host.nic)
        kept = [key for key in STRIPPED if key in back.values]
        found = _image(back)
        if found is None or found.kind != GOLDEN or found.key != self.want.key:
            kept.append("no golden's record of its key")
        if back.description != _notes(made):
            kept.append("notes besides its record")
        if kept:
            raise Failed(
                f"the golden template {name} still holds {', '.join(kept)}, which every clone would inherit: it is not"
                " made a template"
            )
        building = fleet.building(target, job=self.ctx.job.id, clone=self.task)
        await self.call(self.client.follow, await self.call(self.client.to_template, building))
        return name

    async def _discard(self) -> str:
        """The build VM this run cloned deleted, where it is still its own and no template: what is said of it."""
        if self.task is None:
            return ""
        vmid = self.task.vmid
        if not self.landed:
            try:
                await self.call(self.client.follow, self.task, LANDING, None)
            except (ProxmoxError, TransportError) as error:
                said = one_line(fleet.sentence(error), 300)
                if isinstance(error, TASK_ENDED):
                    return f"The build VM's clone failed ({said}): nothing is deleted at VMID {vmid}."
                return (
                    f"The build VM's clone at VMID {vmid} was not seen to end ({said}): nothing is deleted. A person"
                    " looks at it in Proxmox and deletes it once its clone has ended, where it is this run's build VM."
                )
            self.landed = True
        try:
            target = await self._target()
            if target.template:
                return ""
            task = self.task
            await self.call(
                _delete,
                self.host,
                fleet.built(target, job=self.ctx.job.id, clone=task),
                target.running,
                lambda: fleet.built(_member(self.host, task), job=self.ctx.job.id, clone=task),
            )
        except (Failed, fleet.NotOwned, fleet.Refused, ProxmoxError, TransportError) as error:
            return f"The build VM (VMID {vmid}) was not deleted: {one_line(fleet.sentence(error), 300)}"
        return f"The build VM (VMID {vmid}) is deleted."

    def _say(self, text: str) -> None:
        """text, of the build VM, said at once where a clone of it was asked for."""
        from . import report

        if text and self.task is not None:
            report.say(self.ctx, None, "vm", text, "")

    def _ended(self, error: BaseException) -> str:
        """The line of a build that error ended: stopped, or why it failed."""
        if self.ctx.stopping.is_set() or not isinstance(error, Exception):
            return STOPPED
        said = fleet.sentence(error) if isinstance(error, (ProxmoxError, TransportError)) else str(error)
        why, vms = one_line(said, 600).rstrip("."), ", ".join(self.want.vms)
        ended = f"A golden template of key {self.want.key[:SHOWN]} could not be built: {why}."
        return f"{ended} {vms} cloned the base template." if vms else ended

    async def run(self) -> Built:
        import asyncio

        key, name = self.want.key[:SHOWN], build_name(self.host, self.want.key)
        try:
            unbuilt = await self._taken()
            if not unbuilt:
                alone = self.route is not None and not self.route.shares(str(_value(self.host, "vm_user")))
                room = UNSHARED if alone else await self.call(_room, self.host, self.want.node)
                unbuilt = f"No golden template of key {key} is built: {room}." if room else await self._clone()
            if unbuilt:
                return Built(None, "", (*self.said, unbuilt))
            name = await self._baked()
        except BaseException as error:
            line, cut = self._ended(error), not isinstance(error, Exception)
            if cut:
                self._say(CUT.format(name=name))
            try:
                discarded = await self._discard()
            except asyncio.CancelledError:
                if cut:
                    raise
                discarded = "" if self.task is None else LEFT.format(name=name)
            if cut:
                self._say(discarded)
                raise
            return Built(None, "", (*self.said, line, *((discarded,) if discarded else ())), failed=True)
        line = f"The golden template {name} is made: the next VMs of its key clone it, the toolchain already on it."
        return Built(self.task.vmid if self.task else None, name, (*self.said, line))


def _clock() -> float:
    """The running loop's own time, which asyncio.timeout_at reads."""
    import asyncio

    return asyncio.get_running_loop().time()


def _notes(made: record.Record) -> str:
    """The notes a golden or a build VM holds: its record alone, as engine/record.py's image writes them."""
    from ..pve import record as block

    return block.render("", made.fields())


async def build(
    ctx: Any, host: Any, route: Route | None, want: Wanted, *, at: Callable[[], str] = now, keys: Sequence[str] = ()
) -> Built:
    """The golden want names built on host and made a template, the build VM taking keys besides vm_ssh_public_keys and
    deleted where it fails: a Built that says how it ended, never a raise but the run's own cancellation. A build of the
    key another run has under way, a base changed since the key was made, and a node with no room, build none."""
    return await _Building(ctx, host, route, want, at, tuple(keys)).run()


async def bake(ctx: Any, host: Any, route: Route | None, machine: fleet.Target, key: str) -> None:
    """The image baked on the started build VM machine and made a machine of no one: guest/image.py's build steps, layer
    1's under the tag image and layer 2's, then its generalise play, each over one shared connection of route's alone,
    proved to be the build VM's (_proved) and ended with it, its host key in the run's own scratch file alone, each of
    its events the run's own (Job.apart). Failed, and nothing done, on any other machine, and where a step failed."""
    from . import create

    if route is None:
        raise Failed("no route reaches the build VM")
    [reached] = await route.targets([machine])
    first = await route.first_use(reached)
    ctx.job.apart(str(first.identity))
    if why := await create.let_in(route, first, machine.name, reached.address):
        raise Failed(why.rstrip("."))
    strict = route.checked(first)
    try:
        for part in (_steps, _scrub):
            master = await route.ensure(strict, f"{BAKING}s")
            if master is None or not master.ok:
                raise Failed(UNSHARED if master is None else f"the build VM could not be reached: {master.said}")
            rides = route.riding(strict)
            await _proved(ctx, host, rides, machine)
            await part(ctx, host, rides, machine.name, key)
    finally:
        await route.let_go(strict)


async def _proved(ctx: Any, host: Any, reached: runner.Target, machine: fleet.Target) -> None:
    """Failed unless the machine at reached shows, as root there, the SMBIOS UUID that Proxmox gives machine (§16.4)."""
    from ..guest import remote
    from ..ssh import runner

    limits, env = runner.Limits(seconds=30.0, silent=None), dict(host.environ)
    command = ["cat", PRODUCT_UUID]
    read = await remote.run_as_root(ctx.job, reached, command, None, limits, env, password=None, become_exe=SUDO)
    shown = read.lines[-1].strip().lower() if isinstance(read, runner.Done) and not read.status and read.lines else ""
    if not shown or machine.identity != f"{fleet.IDENTITY}{shown}":
        raise Failed(ANOTHER if shown else UNSHOWN)


async def _steps(ctx: Any, host: Any, reached: runner.Target, name: str, key: str) -> None:
    """The image's steps run on the build VM name at reached, its shared connection open."""
    from ..guest import image, layer1
    from ..guest.layer2 import step as layer
    from ..runs import rundir

    env = dict(host.environ)
    steps = image.build_steps()
    path = rundir.path_for(ctx.job, f"image-{key[:SHOWN]}.json")
    written = image.variables(path, host.values, secrets=_secrets(host))
    ended = await layer1.run(
        ctx.job, reached, steps.play, written, name=name, host_flag=host.host_flag, env=env, tags=steps.tags
    )
    if ended.status != 0 or ended.counts.failed or ended.counts.unreachable or not ended.counts.recap:
        why = _last(ended.said) or ("the build VM stopped answering" if ended.counts.unreachable else "it said nothing")
        raise Failed(f"its system layer did not run whole: {why}")
    values = {each: value.value for each, value in host.values.items()}
    context = layer.Context(ctx.job, reached, reached.identity or name, values, env, ctx.cancelled)
    done = await layer.run_steps(context, steps.layer2)
    if done.outcome != "succeeded":
        raise Failed(f"its install did not go well: {one_line(getattr(done, 'why', '') or done.outcome, 300)}")


async def _scrub(ctx: Any, host: Any, reached: runner.Target, name: str, key: str) -> None:
    """The generalise play run on the build VM name at reached, which deletes its logins and its keys, each deletion
    held to the SMBIOS UUID reached is known by, the one _proved read."""
    from ..guest import image

    uuid = str(reached.identity or "").removeprefix(fleet.IDENTITY)
    try:
        await image.generalize(ctx.job, reached, name=name, host_flag=host.host_flag, env=dict(host.environ), uuid=uuid)
    except image.Failed as failed:
        raise Failed(str(failed)) from None


def _last(text: str) -> str:
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return one_line(lines[-1], 300) if lines else ""
