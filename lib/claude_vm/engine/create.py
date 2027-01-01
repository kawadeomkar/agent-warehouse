"""Making a VM on a host, `deploy --only provision` (card G3; §16.4): each VM named is
cloned into the fleet's pool, given its record and its label, its cloud-init settings and its size, started, its address
read from its guest agent, and its SSH host key taken at first use and filed under its identity; or, made by an earlier
run that stopped before it was provisioned, resumed from where that run left it.

**The steps of one VM**, each an event of the run and each safe to run again:

1. Before anything is created: a VM with no key in vm_ssh_public_keys and no console password (the vault's
   vm_password) is refused with its sentence; one with a password and no key is made. So is one whose
   common_user_passwordless_sudo is false with no vm_password, which no configure could become root on
   (guest/system.py's unserved). A node is read once a run (Rooms), and only for a VM the run sends cores or memory
   (sends_size, the parts kept_size leaves): the new VMs' up front, a lost run's clone's before it is taken up, any
   other's once its configuration is read and says the run configures it (need_configuration). Every size a
   settings call would send - the run's size or the settings', a part kept never - more than the node's CPU threads
   or memory is refused (too_large) before anything is written on that VM: a new one before its clone, a lost run's
   clone before it is taken up, any other before step 5. The disk is not compared. A node whose status cannot be read
   is said, refusing none.
2. The source is engine/template.py's comparison: this engine's base template as its settings would build it, or one
   of the person's own that proxmox_template_custom names (only read and cloned). Any other is never cloned: the
   sentence says why, and the `deploy --only template` line that builds it, or says why it cannot. Nor is one with no
   cloud-init drive, which a VM's user and keys reach it by: its configuration read once, as a custom template
   check reads one.
3. Under the short section `nextid-<host>`, the next free VMID asked and the clone sent onto it, in full, onto the
   fleet's storage, into the pool, with the record's first form as its notes; `template-<host>` held shared until its
   task has ended, so that a rebuild waits for it. A VMID taken - at the call, or in the task, by another run's clone
   that came first - is asked for again, and nothing is deleted there. A clone whose answer was lost is settled by
   reading that VMID until its clone's lock is gone, never cloned again under another before then; where the token
   cannot read it - a clone joins the pool only at its task's end, so a token that may read no VM outside the pool
   (VM.Audit on /vms) never sees it while it runs - or its configuration is refused, the VM fails (LOST), and nothing
   more is cloned. The task is followed to its end before anything is written to the new VM: the pool's token holds
   nothing on it until then. A clone cannot be undone, so from its send to its record's write (step 4) a stop waits
   for it, in the run's shield, and a second Ctrl-C still ends it.
4. The new member owned by this run's job and its own clone's task (fleet.owned), its SMBIOS UUID read - a VM with none
   is refused, naming what to set - and its record written (stage unfinished, no provisioned, its own list of
   repositories where --repos gives one, the agent's mark where an agent's run made it); then, in a call of its own,
   the label vm_label, which Proxmox refusing is said, and the VM goes on. The VM's events, named until now by the
   run's stand-in key, are joined to its identity. A VM that lacks the label is given it by a later run's converge,
   nothing else of its tags changed, and said again where refused again.
5. The settings call, through the client's edit_config, which holds the VM's UUID (settings_call); then push, where
   --push gives it, written to the record, which reads alone until then.
6. The root disk resized to its size, at the VM's create alone: a repair never resizes, since Proxmox cannot shrink a
   disk a person grew, and writes a size back in other units.
7. Its status read, and the VM started where it does not run; its network card's MAC read (a VM with none is refused
   with its sentence) and its address waited for from its guest agent, then held against every running member's
   that the fleet owns (fleet.requested); then one record write sets provisioned, and the size the run gave it.
8. The route settled once a run (engine/routes.py); the VM's Target taken from Route.targets; for a VM whose record
   says no key was filed (keyed), one connection in the runner's first-use mode, retried with the same Target while
   its sshd comes up, its key read back (hostkeys.taken) and filed under its identity (hostkeys.file, which refuses a
   second key for it), and keyed written; a keyed VM with no key filed, here or in the fleet's vault, fails, naming the
   fleet's copy (guest/layer1.py's REKEY), since no first use takes one again; then its master made sure of, and its key
   kept in the vault where that holds none (fleet_keys.keep). Every other connection is held to the key filed.

**Needs configuration.** `need_configuration(record, config, force)` is the one function that decides whether the
settings call, the start and its record write are made: a VM whose configuration has no cloud-init user, whose record
is still the first form or is not provisioned, or a repair (proxmox_vm_force_update). It reads no ownership. A
provisioned VM is otherwise left as it is: a stopped one stays stopped unless --start, and a second run sends no write.

**Rules kept.** --cores, --memory and --disk size a VM the run creates; an existing VM given another size is refused
before anything changes, unless it still needs configuration; a repair of a VM created with a size of its own sends no
part of it the run does not give. --repos gives a list to a VM the run creates, and adds to the list a VM has; a
finished VM that follows github_projects is refused it. --push on or off is kept in the record of a VM the run creates
or has, which its GitHub App token is minted by, read alone without it (§16.11). Nor is a provisioned VM resized on a
repair, so a --disk larger than its disk is refused there. A failure fails that VM alone, and the others go on. One
after the record's write (step 4) leaves a member without provisioned that the next run resumes; one before it - a clone
whose answer was lost, whose follow failed or whose record could not be written - leaves the clone, where it landed, in
its first form. This computer's next deploy of the name takes it up where the run that sent it was lost, by that run's
job record (fleet.py's _adopted, then _adopt here); a run that ended failed or stopped leaves nothing to take up, and
every later run's refusal of the clone says to delete it in Proxmox (pve/ownership.py).

Blocking calls of the client run in threads, a follow handed the run's stopping event, but the clone's, inside its
shield. asyncio is imported where it is used, as every module of the engine does.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from .. import proxmox
from ..fleet import overrides, paths
from ..fleet.opened import Differs
from ..guest import keys as ssh_keys
from ..guest import system, wiring
from ..pve import agent
from ..pve import record as block
from ..pve.answers import NodeStatus, Task, VmConfig
from ..pve.client import DEADLINES, Denied, DigestMismatch, Exists, ProxmoxError, Stopped, TaskFailed, TaskTimedOut
from ..pve.client import Locked as SourceLocked
from ..pve.client import Refused as Answered
from ..runs import lock_sets
from ..runs.stages import Declared, Stage, Step
from ..schema import patterns, printer
from ..schema.printer import said
from ..schema.words import Line
from ..secret import Secret
from ..ssh import hostkeys, runner
from ..text import one_line
from ..vendors.transport import TransportError, Unknown
from . import adoption, claims, fleet, fleet_keys, golden, record, report, routes, template
from .configure import switched_off

if TYPE_CHECKING:
    import asyncio

    from ..runs import fleet_run
    from ..runs.attached import Context

# The run's one stage and its steps, as the live view draws them: a run declares only what it runs.
STAGE = "provision"
STEPS = (
    Step("clone", "clone"),
    Step("settings", "settings"),
    Step("resize", "resize"),
    Step("start", "start"),
    Step("address", "address"),
    Step("key", "host key"),
)
DECLARED = Declared("deploy", (Stage(STAGE, "provision", steps=STEPS),))
# The VM's root disk (proxmox_vm_disk).
DISK = "scsi0"
# How many VMIDs a clone asks for before it gives up: each one taken by another's clone that came first.
ATTEMPTS = 5
# How long the first connection is tried again while the VM's sshd comes up, and the pause between tries.
SSHD = 180.0
PAUSE = 2.0
GRACE = 60.0  # §16.6
# How long a clone whose answer was lost is read for before its lock is gone, and the pause between reads.
SETTLING = 600.0
# How long VMID newid is looked for in the cluster's listing before nothing is taken to be there: the listing lags what
# a run just changed by up to ten seconds (pvestatd's poll).
LISTING_LAG = 15.0

UNREACHABLE = (
    "The VM would be unreachable: set vm_ssh_public_keys (it defaults to ~/.ssh/id_ed25519.pub) or vm_password, in the"
    " vault, for the cloud-init user."
)
SIZE_EXISTS = (
    "{name} exists, with {cores} cores, {memory} MiB of memory and a {disk} GiB disk. --cores, --memory and --disk size"
    " a VM this run creates, and change none that exists: give it the size it has, or none. To resize it, change it in"
    " Proxmox (the VM's Hardware) and restart it, or destroy it and deploy it again."
)
REPOS_FOLLOWS = (
    "{name} exists and follows the github_projects setting: --repos gives a list to a VM this run creates, or adds to"
    " the list a VM has. Add the repository to github_projects, or destroy the VM and deploy it again with --repos."
)
NO_MAC = (
    'Could not read a MAC address from {nic} of VM "{name}" (VMID {vmid}). The template may use a NIC other than {nic};'
    " set proxmox_nic."
)
NO_UUID = (
    "{vm} has no SMBIOS UUID in its configuration, which its identity is made from and its SSH host key is filed"
    " under: set an smbios1 UUID on it in Proxmox (the VM's Options), then run {line} again."
)
NO_CLOUD_INIT = (
    'The base template "{name}" ({number}) has no cloud-init drive, so a VM cloned from it would boot without its user'
    " and its keys: no VM is cloned from it. Give it one (qm set {number} --ide2 <storage>:cloudinit){rebuilt}."
)
PROVISIONED = "provisioned"
REBUILT = ", or remove it in Proxmox (qm destroy {number}) and run {line}, which builds it again"
UNUSABLE = "{found} No VM is cloned from it: {line} builds it where it is this engine's to build, or says why not."
FAILED = "failed"
CHANGED = (
    "{name}: the base template is not the one this run judged before it waited to clone from it ({why}), so nothing"
    " was cloned: run {line} again."
)
UNREAD_AGAIN = "the template on {host} could not be read again before the clone, so nothing was cloned: {why}"
NO_DRIVE = "the golden template {name} has no cloud-init drive"
UNCHOSEN = "{name} is cloned from the base template: the golden templates could not be read: {why}"
LOST = (
    "{name}: Proxmox's answer to its clone at VMID {newid} was lost, and {why}, so whether that clone is there cannot"
    " be told, and nothing more is cloned. Once any clone at VMID {newid} has ended, delete that VM in Proxmox where it"
    " is {name}, then run this again."
)
LEFT = (
    "{name}: a run of this computer's, job {job}, {ended} while it cloned {name} at VMID {vmid}, and no VM joined the"
    " pool {pool} there within its clone's deadline: nothing was changed. Once any clone at VMID {vmid} has ended,"
    " {then}"
)
LEFT_ADOPTED = "run this again: the VM it made there, in that run's first form, is taken up then."
LEFT_DELETED = "delete that VM in Proxmox where it is {name}, then run this again."
LEFT_UNBEGUN = (
    "delete that VM in Proxmox where it is {name}, then run this again; where no clone began there (one Proxmox"
    " refused with a 5xx), nothing is there to delete."
)
ENDED = {"lost": "was lost", "failed": "failed", "cancelled": "was cancelled"}
UNRECORDED = (
    "{name}: {record} could not be written ({why}), and a clone it does not record could not be found by the next run"
    " were this one to end before it: nothing was cloned."
)
OWN_RECORD = "this run's job record"
HEEDED_RECORD = "the record of the job that holds this run"
NO_UPID = (
    "{name}: the clone at VMID {vmid} was sent, and its task could not be written into this run's job record ({why}):"
    " the record keeps its VMID, which the next run finds it by were this one to end before it."
)
NO_RECORD = (
    "{name}: the clone at VMID {vmid} was sent, and this run's job record is gone ({why}): no later run can find the"
    " clone by it were this one to end before the clone's record is written on the VM."
)
LEFT_STOPPED = (
    'VM "{name}" (VMID {vmid}) already exists and is stopped. Re-running does not start a VM that was shut down, so it'
    " was left as it is, with no address. Start it in Proxmox, or run {line}, which starts it and finishes its deploy."
)
KEPT_STOPPED = (
    'VM "{name}" (VMID {vmid}) is stopped, and its deploy starts it to finish it, which a run no person approved a'
    " start of never does: it was not started. Run {line} once the controller's status read finds it stopped, and the"
    " request waits for a person's approval of the start."
)
TOO_LARGE = (
    "{name}: {node} has {cpus} CPU threads and {memory} of memory: a VM of {cores} cores and {size} could never start"
    " there, and {ending}. {line} says what it holds and what is free."
)
CREATED_NONE = "none was created"
SIZED_NONE = "it was not given that size: it stays unfinished until a run gives it one that fits"
REPAIRED_NONE = "it was not given that size, and is left as it was"
NODE_UNREAD = "{node}'s CPU threads and memory could not be read, so no size this run gives a VM is held to them: {why}"
NODE_UNSAID = "its status gave neither"
GIB = 1024**3
MIB = 1024**2
UNLABELLED = (
    "{name} is not labelled {label} in Proxmox, which refused the tag ({why}): it is the fleet's by its pool and its"
    " record all the same. Each later bare deploy or --only provision asks for the label again."
)
# §16.11
DIFFERS = (
    "{name}'s SSH host key is not the one the controller's key holder files under {identity}, and a job never puts a"
    " new key in place of a filed one: nothing was filed, and {name} was not reached. A VM's key changes when it is"
    " made again, or when something else answers at its address; nothing at the controller puts a new key in place"
    " of a filed one yet, so if you know why it changed, deploy {name} from a computer of the fleet's"
)
KEPT_HERE = (
    "{name}'s SSH host key, as this computer files it, is not in the fleet's vault, so no other computer of the fleet's"
    " takes it: {why}."
)


class Failed(Exception):
    """One VM's step failed: the sentence that says why. The VM is left as the step found it, for the next run."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


# ---------------------------------------------------------------- what a run asks ----


@dataclasses.dataclass(frozen=True)
class Size:
    """The size a run gives each VM it creates (--cores, --memory, --disk), each part None or "" where not given: the
    memory and the disk in the capital form overrides.capital reads them in."""

    cores: int | None = None
    memory: str = ""
    disk: str = ""

    @classmethod
    def read(cls, cores: object = None, memory: object = None, disk: object = None) -> Size:
        """The size deploy's options give, each held by the table's pattern and read by the one reader of a size:
        ValueError, said without the value, for one that is not."""
        found_cores = None
        if cores not in (None, ""):
            if not isinstance(cores, (str, int)) or isinstance(cores, bool) or not patterns.full("cores", str(cores)):
                raise ValueError("--cores is a whole number from 1 to 999")
            found_cores = int(cores)
        return cls(
            found_cores,
            overrides.capital("memory", str(memory)) if memory not in (None, "") else "",
            overrides.capital("disk", str(disk)) if disk not in (None, "") else "",
        )

    @property
    def given(self) -> bool:
        return self.cores is not None or bool(self.memory) or bool(self.disk)

    @property
    def memory_mb(self) -> int | None:
        return overrides.mebibytes(self.memory) if self.memory else None


@dataclasses.dataclass(frozen=True)
class Plan:
    """What the run asks of each VM: its size, its own repositories, push (None: kept as it is), whether a stopped VM
    is started, whether an agent's run makes it, --take-over (claims.take), the run's options as asked, which its
    take-over line repeats (claims.again), and kept_stopped: no stopped VM the run did not create is started, a repair
    or a VM not provisioned either (KEPT_STOPPED)."""

    size: Size = Size()
    repos: tuple[str, ...] = ()
    push: bool | None = None
    start: bool = False
    made_by_agent: bool = False
    take_over: bool = False
    asked: Mapping[str, object] = dataclasses.field(default_factory=dict, compare=False)
    kept_stopped: bool = False


# ---------------------------------------------------------------- the one decision, and the settings call ----


def need_configuration(found: record.Record | None, config: VmConfig, force: bool = False) -> bool:
    """Whether the VM still needs its settings call, its start and the record write after it: its
    configuration has no cloud-init user, which only the settings call writes; its
    record is none, or still the first form; it is not provisioned; or the run repairs it (force,
    proxmox_vm_force_update). Never the stage beyond the first form, and never the ownership: what decides is the record
    and the configuration read."""
    if not isinstance(config, VmConfig):
        raise TypeError("need_configuration reads a VM's configuration as the client read it")
    if found is not None and not isinstance(found, record.Record):
        raise TypeError("need_configuration reads a VM's record, or none")
    return (
        force is True
        or not str(config.values.get("ciuser") or "")
        or found is None
        or found.stage == "cloning"
        or not found.provisioned
    )


def kept_size(found: record.Record | None, size: Size) -> tuple[str, ...]:
    """The parts of its size a VM created with a size of its own keeps on a repair, each one the run does not give
    (proxmox_vm_kept_size): cores, memory (and its minimum) and disk."""
    if found is None or not found.sized:
        return ()
    given = {"cores": size.cores is not None, "memory": bool(size.memory), "disk": bool(size.disk)}
    return tuple(part for part, here in given.items() if not here)


def sends_size(found: record.Record | None, size: Size) -> bool:
    """Whether a settings call of the VM of record found sends it cores or memory: a part kept_size does not keep. Each
    read of a node asks it, so that a VM sent no size is never read for."""
    return bool({"cores", "memory"} - set(kept_size(found, size)))


def settings_call(
    values: Mapping[str, object],
    size: Size,
    password: Secret | None,
    kept: Sequence[str] = (),
    keys: Sequence[str] = (),
) -> dict[str, object]:
    """The settings call's changes, every one before the first start: the cloud-init user (vm_automation_user where
    set, else vm_user), its keys (vm_ssh_public_keys', then keys' it lacks by fingerprint: Host.keys) and its console
    password where the vault holds one (the automation account's, then), its network (DHCP unless a person set an
    address), the nameservers and the search domain where set, the start at boot, the guest agent, the cores, the memory
    and its minimum (the balloon) but the parts kept, and ciupgrade=0 only where vm_first_boot_upgrade is false."""
    listed = values["vm_ssh_public_keys"] or ()
    assert isinstance(listed, (list, tuple))
    taken = ssh_keys.besides([str(key) for key in listed], keys)
    changes: dict[str, object] = {
        "onboot": 1,
        "agent": "enabled=1",
        "ciuser": str(values.get("vm_automation_user") or values["vm_user"]),
        "ipconfig0": str(values["vm_ipconfig"]),
    }
    if taken:
        changes["sshkeys"] = "\n".join(taken)
    if password is not None:
        if not isinstance(password, Secret):
            raise TypeError("the console password is a Secret")
        changes["cipassword"] = password
    servers = values["vm_nameservers"] or ()
    assert isinstance(servers, (list, tuple))
    nameservers = [str(each) for each in servers]
    if nameservers:
        changes["nameserver"] = " ".join(nameservers)
    if values["vm_searchdomain"]:
        changes["searchdomain"] = str(values["vm_searchdomain"])
    if values["vm_first_boot_upgrade"] is False:
        changes["ciupgrade"] = 0
    if "cores" not in kept:
        cores = values["vm_cores"]
        assert isinstance(cores, int)
        changes["cores"] = size.cores if size.cores is not None else int(cores)
    if "memory" not in kept:
        mebibytes, smallest = values["vm_memory_mb"], values["vm_memory_min_mb"]
        assert isinstance(mebibytes, int) and isinstance(smallest, int)
        setting, least = int(mebibytes), int(smallest)
        memory = size.memory_mb
        if memory is None:
            changes["memory"], changes["balloon"] = setting, least
        else:
            changes["memory"] = memory
            changes["balloon"] = min(least, memory) if least < setting else memory
    return changes


def too_large(
    name: str,
    size: Size,
    values: Mapping[str, object],
    node: NodeStatus,
    line: Line,
    ending: str = CREATED_NONE,
    kept: Sequence[str] = (),
    has: Mapping[str, object] | None = None,
) -> str:
    """The refusal of the VM name sized by size, the settings' vm_cores and vm_memory_mb where it gives none, on node,
    whose CPU threads and memory are both known, naming line and ending with ending: "" where it fits. A part kept
    (kept_size) is not compared, and said as has (the VM's configuration) gives it; nor is the disk. The memories are
    in GiB, in MiB where those would read the same."""
    assert node.cpus is not None and node.memory_total is not None
    cores = size.cores if size.cores is not None else int(str(values["vm_cores"]))
    memory = size.memory_mb if size.memory_mb is not None else int(str(values["vm_memory_mb"]))
    cores = int(str((has or {}).get("cores", cores))) if "cores" in kept else cores
    memory = int(str((has or {}).get("memory", memory))) if "memory" in kept else memory
    if ("cores" in kept or cores <= node.cpus) and ("memory" in kept or memory * MIB <= node.memory_total):
        return ""
    holds, wants = f"{node.memory_total / GIB:.1f} GiB", f"{memory / 1024:.1f} GiB"
    if holds == wants:
        holds, wants = f"{node.memory_total // MIB} MiB", f"{memory} MiB"
    filled = {"name": name, "node": node.node, "cpus": node.cpus, "memory": holds, "size": wants}
    return said(TOO_LARGE, {**filled, "cores": cores, "ending": ending, "line": line})


def node_room(host: fleet.Host, node: str) -> tuple[NodeStatus | None, str]:
    """node's status, read once, which each size a run gives a VM on it is held to; or None and the sentence that says
    why it is not, where it cannot be read or gives no CPU threads or memory."""
    try:
        found = host.client.node_status(node)
    except (ProxmoxError, TransportError) as error:
        return None, NODE_UNREAD.format(node=node, why=fleet.sentence(error))
    if found.cpus is None or found.memory_total is None:
        return None, NODE_UNREAD.format(node=node, why=NODE_UNSAID)
    return found, ""


# ---------------------------------------------------------------- one VM ----


def _gib(config: VmConfig) -> str:
    found = proxmox.proxmox_disk_bytes(str(config.values.get(DISK) or ""))
    return f"{round(found / 1024**3, 1):g}"


def _differs(config: VmConfig, size: Size) -> bool:
    """Whether a VM that exists has another size than the run gives: cores or memory not equal, or a disk smaller."""
    values = config.values
    if size.cores is not None and int(values.get("cores") or 0) != size.cores:
        return True
    if size.memory_mb is not None and int(values.get("memory") or 0) != size.memory_mb:
        return True
    return _short(config, size)


def _short(config: VmConfig, size: Size) -> bool:
    """Whether the run gives a --disk larger than the VM's root disk."""
    if not size.disk:
        return False
    return proxmox.proxmox_disk_bytes(str(config.values.get(DISK) or "")) < proxmox.proxmox_disk_bytes(size.disk)


@dataclasses.dataclass(eq=False)
class Making:
    """One VM's provision in one run: the run's context, the host and the route, what the run asks, the template it
    clones from where it creates, the VM's name, the key its events name it by (a stand-in until its identity is
    known), and the run's line on it (claims.this), which its first form carries."""

    ctx: Context
    host: fleet.Host
    route: routes.Route
    plan: Plan
    source: template.Compared | None
    name: str
    key: str
    target: fleet.Target | None = None
    owned: fleet.Owned | None = None
    created: bool = False
    # What the machine's end says where it went well.
    ended_as: str = PROVISIONED
    mine: claims.Claim | None = None
    claimed: bool = False
    image: str = ""
    choice: golden.Choice | None = None
    room: NodeStatus | None = None
    rooms: Rooms | None = None
    label_asked: bool = False

    # ------------------------------------------------------------ saying it ----

    def emit(self, kind: str, text: str, **data: object) -> None:
        self.ctx.emit(kind, self.key, text, **data)

    def step(self, key: str, outcome: str | None = None, why: str = "") -> None:
        extra: dict[str, object] = {"stage": STAGE}
        if outcome is not None:
            extra["outcome"] = outcome
        if why:
            extra["why"] = why
        self.emit("step", key, **extra)

    @property
    def values(self) -> Mapping[str, object]:
        return {name: value.value for name, value in self.host.values.items()}

    def line(self) -> Line:
        """The run's own line on this VM (claims.rerun), --only provision's where the run's options are not known."""
        return claims.rerun("deploy", self.plan.asked or {"only": STAGE}, self.host.host_flag, names=[self.name])

    def again(self, sentence: str, fields: Mapping[str, object]) -> str:
        """sentence filled, which names line(), with the --set values that line leaves out (claims.given_again)."""
        return claims.given_again(said(sentence, fields), self.plan.asked or {})

    def takes_over(self) -> Line:
        return claims.again("deploy", self.plan.asked, self.host.host_flag, names=[self.name])

    async def call[**P, T](self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        import asyncio

        return await asyncio.to_thread(function, *args, **kwargs)

    # ------------------------------------------------------------ the whole ----

    async def run(self) -> str:
        """The VM made or resumed, and said, as runs/fleet_run.py's body: what its end says where it went well
        (provisioned, or left stopped, as asked); Failed where a step failed, said. A stop that ends a wait of the
        run's own or a step (the guest agent's, a shield not begun, the client's Stopped) raises
        asyncio.CancelledError: the VM ended stopped, its stage kept, and left for the next run."""
        import asyncio

        from ..runs import fleet_run

        self.emit("stage", STAGE, name=self.name)
        try:
            await self._run()
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if not self.ctx.cancelled.is_set() or (task is not None and task.cancelling()):
                raise
            raise asyncio.CancelledError(fleet_run.STOPPED) from None
        except Failed as failed:
            if self.ctx.cancelled.is_set():
                raise asyncio.CancelledError(fleet_run.STOPPED) from None
            self.emit("stage", STAGE, outcome="failed", why=one_line(failed.sentence, None))
            raise
        self.emit("stage", STAGE, outcome="done")
        return self.ended_as

    async def _run(self) -> None:
        import asyncio

        cut = False
        try:
            await self._made()
        except asyncio.CancelledError:
            cut = True
            raise
        finally:
            if not cut:
                await self._give_back()

    async def _made(self) -> None:
        if self.route.stopped:
            raise Failed(f"{self.name}: {self.route.stopped}")
        try:
            if self.target is None:
                self._fits(CREATED_NONE)
                await self._clone()
                if self.ctx.cancelled.is_set():
                    # A stop the clone's shield held off: the VM, owned and recorded, is left for the next run.
                    raise Failed(f"{self.name}: stopped once its clone was recorded")
            else:
                self.step("clone", "skipped")
                if self.target.record is not None and self.target.record.stage == "cloning":
                    self._fits(SIZED_NONE, await self._room(self.target.record))
                    await self._adopt()
            await self._converge()
        except routes.Refused as refused:
            raise Failed(f"{self.name}: {refused.sentence}") from None
        except DigestMismatch as error:
            filled = {"name": self.name, "why": fleet.sentence(error), "line": self.line()}
            raise Failed(self.again(claims.CONTESTED, filled)) from None
        except (ProxmoxError, TransportError, fleet.Refused, record.Unreadable, record.TooLong) as error:
            raise Failed(f"{self.name}: {fleet.sentence(error)}") from None
        except ValueError as error:
            raise Failed(f"{self.name}: {one_line(str(error), None)}") from None

    async def _room(self, found: record.Record | None) -> tuple[str, ...]:
        """The parts of its size the VM keeps (kept_size), its node read first (Rooms.of) where the run sends it cores
        or memory (sends_size) and none was read for it."""
        if self.room is None and self.rooms is not None and self.target is not None:
            if sends_size(found, self.plan.size):
                self.room = await self.rooms.of(self.target.node)
        return kept_size(found, self.plan.size)

    def _fits(self, ending: str, kept: Sequence[str] = (), has: Mapping[str, object] | None = None) -> None:
        """Failed, ending with ending, where the size this run sends the VM, kept's parts never, is larger than its
        node (too_large); not where none was read."""
        if self.room is None:
            return
        capacity = Line("status", {"only": "capacity"}, host_flag=self.host.host_flag)
        refused = too_large(self.name, self.plan.size, self.values, self.room, capacity, ending, kept, has)
        if refused:
            raise Failed(refused)

    # ------------------------------------------------------------ steps 3 and 4: the clone ----

    async def _clone(self) -> None:
        source = self.source
        assert source is not None and source.template_id is not None
        client, mine, template_id, node = self.host.client, self.mine, source.template_id, source.node
        assert mine is not None
        first = record.Record(kind=fleet.KIND, name=self.name, stage="cloning", job=mine.line())
        notes = block.render("", first.fields())
        storage = str(self.values["proxmox_storage"] or "") or None
        nextid = lock_sets.section_name(lock_sets.NEXTID, self.host.name)
        held = lock_sets.section_name(lock_sets.TEMPLATE, self.host.name)
        from ..runs import job as jobs
        from ..runs import locks

        self.step("clone")
        for _ in range(ATTEMPTS):
            async with contextlib.AsyncExitStack() as shared:
                async with locks.section(self.ctx, nextid, machine=self.key):
                    await shared.enter_async_context(locks.section(self.ctx, held, shared=True, machine=self.key))
                    template_id = await self._chosen(source)
                    changed = await self.call(judged_again, self.host, source)
                    if changed is not None:
                        raise Failed(self.again(CHANGED, {"name": self.name, "why": changed, "line": self.line()}))
                    stopped = self.route.stopped
                    if stopped:
                        raise Failed(f"{self.name}: {stopped}")
                    newid = await self.call(client.next_id)
                    # Sent, a clone cannot be undone: a stop waits for its task's end and its record's write, or it
                    # would land in its first form, which no later run takes up after a stop. Entered once both
                    # sections are held, and never once the run is stopping, when nothing is sent.
                    await shared.enter_async_context(self.ctx.shield(f"the clone of {self.name}"))
                    try:
                        await self.call(self.ctx.job.cloning, self.name, vmid=newid, node=node, source=template_id)
                    except (OSError, jobs.Gone) as error:
                        if isinstance(error, jobs.Unheard):
                            await self._uncloned(newid)
                        unwritten = HEEDED_RECORD if isinstance(error, jobs.Unheard) else OWN_RECORD
                        why = one_line(str(error), 200)
                        raise Failed(said(UNRECORDED, {"name": self.name, "record": unwritten, "why": why})) from None
                    if self.route.stopped:
                        await self._uncloned(newid)
                        raise Failed(f"{self.name}: {self.route.stopped}")
                    try:
                        task = await self.call(
                            client.clone,
                            source.node,
                            template_id,
                            newid,
                            self.name,
                            self.host.pool,
                            full=True,
                            storage=storage,
                            description=notes,
                        )
                    except Exists:
                        await self._uncloned(newid)
                        continue
                    except Unknown:
                        await self._settle(newid)
                        await self._uncloned(newid, sent=True)
                        continue
                    except (Denied, Answered) as refused:
                        if not isinstance(refused, Answered) or refused.status < 500:
                            await self._uncloned(newid)
                        raise
                    try:
                        upid = task.upid
                        await self.call(
                            self.ctx.job.cloning, self.name, vmid=newid, node=node, source=template_id, upid=upid
                        )
                    except (OSError, jobs.Gone) as error:
                        filled = {"name": self.name, "vmid": newid, "why": one_line(str(error), 200)}
                        gone = isinstance(error, jobs.Gone)
                        report.say(self.ctx, self.key, "vm", said(NO_RECORD if gone else NO_UPID, filled), "")
                # The VMID is taken on the node from the call on: the next run's clone asks for another. Followed with
                # no stop, inside the shield, as a deletion already sent is.
                try:
                    status = await self.call(client.follow, task, None, None)
                except Exists:
                    await self._uncloned(newid, sent=True)
                    continue
                except (TaskFailed, SourceLocked):
                    await self._uncloned(newid, sent=True)
                    raise
                self._warned(status)
                await self._own(task)
                await self._uncloned(newid, sent=True)
            break
        else:
            raise Failed(f"{self.name} was not cloned: each of {ATTEMPTS} free VMIDs was taken before its clone landed")
        self.step("clone", "done")

    async def _chosen(self, source: template.Compared) -> int:
        """The template the VM is cloned from: golden.select's golden of its key on source's node where it has a
        cloud-init drive, else source's own, which a read that failed leaves it too, said (§16.4)."""
        base = source.template_id
        assert base is not None
        if not self.image:
            return base
        disk = self.plan.size.disk or overrides.capital("disk", str(self.values["vm_disk_size"]))
        try:
            choice = await self.call(golden.select, self.host, self.name, disk, source, key_digest=self.image)
            made = choice.golden
            if made is not None:
                found = dataclasses.replace(source, template_id=made)
                if not await self.call(_has_cloud_init, self.host, found):
                    said_why = NO_DRIVE.format(name=choice.golden_name)
                    choice = dataclasses.replace(choice, golden=None, wanted=True, said=said_why)
        except (ProxmoxError, TransportError, fleet.Refused) as error:
            report.say(self.ctx, self.key, "vm", UNCHOSEN.format(name=self.name, why=fleet.sentence(error)), "")
            return base
        self.choice = choice
        if choice.said:
            report.say(self.ctx, self.key, "vm", f"{self.name} is cloned from the base template: {choice.said}", "")
        return base if choice.golden is None else choice.golden

    async def _settle(self, newid: int) -> None:
        """A clone whose answer was lost, settled before anything else is cloned. A clone joins the pool only once its
        task ends, so only a token that may read every VM (VM.Audit on /vms) sees VMID newid while it runs: without it,
        or where newid's configuration cannot be read, the VM fails (LOST), never cloned again. Otherwise newid is read
        until no clone's lock holds it: where a VM is there with this run's first form, its clone landed with no task
        this run can own it by, Failed, saying so; where nothing is there once the listing's lag is past, nothing of
        this run's is, and a VMID is asked for again."""
        import asyncio
        import time

        client = self.host.client
        held: Mapping[str, bool]
        try:
            held = (await self.call(client.permissions, fleet.EVERY_VM)).privileges
        except (ProxmoxError, TransportError):
            held = {}
        if not held.get(fleet.AUDIT):
            why = (
                f"the token may not read a VM outside the pool {self.host.pool} ({fleet.AUDIT} on {fleet.EVERY_VM},"
                " proxmox_audit_scope: pool), which a clone is until its task ends"
            )
            raise Failed(LOST.format(name=self.name, newid=newid, why=why))
        began = time.monotonic()
        end = began + SETTLING
        while True:
            found = [entry for entry in await self.call(client.resources, "vm") if entry.vmid == newid]
            if not found:
                if time.monotonic() - began > LISTING_LAG:
                    return
                await asyncio.sleep(PAUSE)
                continue
            try:
                config = await self.call(client.config, found[0].node, newid, self.host.nic)
            except (ProxmoxError, TransportError) as error:
                why = f"its configuration could not be read ({fleet.sentence(error)})"
                raise Failed(LOST.format(name=self.name, newid=newid, why=why)) from None
            if config.lock != fleet.CLONING:
                break
            if time.monotonic() > end or self.ctx.cancelled.is_set():
                raise Failed(f"{self.name}: VMID {newid} is still being cloned, and its clone's answer was lost")
            await asyncio.sleep(PAUSE)
        fields = block.parse(config.description) or {}
        if block.job_of(fields.get("job")) == self.ctx.job.id and block.first_form(fields):
            raise Failed(
                f"{self.name}'s clone landed at VMID {newid}, but Proxmox's answer to it was lost, so this run has no"
                " task to own it by: delete that VM in Proxmox, then run this again"
            )

    def _warned(self, status: object) -> None:
        warnings = getattr(status, "warnings", 0)
        if warnings:
            lines = " | ".join(getattr(status, "lines", ()) or ())
            ended = f"{self.name}: Proxmox's task ended with {warnings} warning(s)"
            report.say(self.ctx, self.key, "vm", ended + (f": {lines}" if lines else ""), "")

    async def _own(self, task: Task) -> None:
        """Step 4: the new member owned by this run's job and its own clone's task, its record and its label written,
        and its events joined to its identity."""
        members = await self.call(fleet.members, self.host)
        found = [member for member in members if member.vmid == task.vmid and member.node == task.node]
        if not found:
            raise Failed(
                f"{self.name} was cloned at VMID {task.vmid}, but is not a member of the pool {self.host.pool}"
            )
        target = found[0]
        if not target.identity:
            raise Failed(self.again(NO_UUID, {"vm": target.said, "line": self.line()}))
        owned = fleet.owned(target, job=self.ctx.job.id, clone=task)
        await self._recorded(owned, self.plan.made_by_agent)
        self.ctx.emit("join", owned.identity, self.key)
        self.key, self.owned, self.created = owned.identity, owned, True
        self.target = await self._read()

    async def _uncloned(self, newid: int, *, sent: bool = False) -> None:
        """The clone onto newid taken out of this run's job record, where Proxmox refused it, or this run saw its end
        (and recorded the VM it made) or settled its lost answer, its name then kept as one a clone was sent for; an
        error writing it said."""
        from ..runs import job as jobs

        try:
            await self.call(self.ctx.job.uncloned, self.name, newid, sent=sent)
        except (OSError, jobs.Gone) as error:
            report.say(self.ctx, self.key, "vm", one_line(str(error), 200), "")

    async def _adopt(self) -> None:
        """A clone a lost run of this computer's left in its first form, owned by that run's job and its clone as its
        job record keeps them (fleet.requested): step 4's record and label written on it, an agent's only where both
        runs were (_an_agent_s), its SMBIOS UUID read, and the create goes on from step 5 (§16.4)."""
        target = self.target
        owned = target.owned if target is not None else None
        assert target is not None and owned is not None
        if not target.identity:
            raise Failed(self.again(NO_UUID, {"vm": target.said, "line": self.line()}))
        report.say(self.ctx, self.key, "vm", f"{target.said} was left in its first form by a run that was lost", "")
        await self._recorded(owned, self.plan.made_by_agent and await self.call(self._an_agent_s, target))
        self.owned, self.created = owned, True
        self.target = await self._read()

    def _an_agent_s(self, target: fleet.Target) -> bool:
        """Whether the lost run that sent target's clone was an agent's, by its own job's starter; not where that job
        cannot be read, so a clone of no known starter is the person's."""
        from ..runs import job as jobs

        lost = block.job_of(target.record.job) if target.record is not None else ""
        try:
            job = jobs.find(paths.jobs_dir(self.host.home), lost)
        except OSError:
            return False
        starter = job.read().get("starter") if job is not None else None
        return isinstance(starter, Mapping) and starter.get("kind") == "mcp"

    def _kept_stopped(self) -> bool:
        return self.plan.kept_stopped and not self.created

    def _unstarted(self, target: fleet.Target) -> Failed:
        start = Line("deploy", {"names": [self.name], "start": True}, host_flag=self.host.host_flag)
        return Failed(self.again(KEPT_STOPPED, {"name": self.name, "vmid": target.vmid, "line": start}))

    def _automation(self) -> str:
        """The automation account the VM is made with, as vm_automation_user names it: "" for none."""
        return str(self.values.get("vm_automation_user") or "")

    async def _recorded(self, owned: fleet.Owned, agents: bool) -> None:
        """Step 4's writes on owned: its record at the stage unfinished, an agent's VM or not (agents), with what the
        run switched off but an agent's run's on a VM no agent made, then its label."""
        mine = self.mine
        assert mine is not None
        made = record.Record(
            kind=fleet.KIND,
            uuid=owned.uuid,
            name=self.name,
            stage="unfinished",
            automation=self._automation(),
            repositories=self.plan.repos or None,
            made_by_agent=agents,
            switched_off=() if self.plan.made_by_agent and not agents else switched_off(self.host.values, creates=True),
            job=mine.line(),
        )
        await self.call(record.write, self.host.client, owned, lambda _: made)
        self.claimed = True
        await self._labelled(owned, str(self.values["vm_label"]))

    async def _labelled(self, owned: fleet.Owned, label: str) -> None:
        """label given to owned, which lacks it (record.label), once a run; said where Proxmox refuses it, and the VM
        goes on."""
        self.label_asked = True
        try:
            await self.call(record.label, self.host.client, owned, label)
        except (Denied, Answered) as refused:
            text = UNLABELLED.format(name=self.name, label=label, why=fleet.sentence(refused))
            report.say(self.ctx, self.key, "vm", text, "")

    def _identity(self) -> tuple[str, ...]:
        """The identity of the VM this run made (step 4), whose host key its step 8 takes: none for one it did not."""
        return (self.owned.identity,) if self.created and self.owned is not None else ()

    async def _read(self) -> fleet.Target:
        """The VM read again, as a changing read gives it: the target with its Owned, and its address where it runs."""
        requested = await self.call(fleet.requested, self.host, (self.name,), change=True, made=self._identity())
        [target] = adoption.kept(None, requested.targets)
        return target

    # ------------------------------------------------------------ steps 5 to 8 ----

    async def _converge(self) -> None:
        target = self.target
        assert target is not None
        client = self.host.client
        config = await self.call(configuration, self.host, target)
        found = target.record
        moved = wiring.moved(self.name, found.automation, self._automation()) if found is not None else ""
        if moved:
            raise Failed(moved)
        force = self.values["proxmox_vm_force_update"] is True
        needs = need_configuration(found, config, force)
        if needs and self._kept_stopped():
            if (await self.call(client.current, target.node, target.vmid)).status != "running":
                raise self._unstarted(target)
        if not needs:
            self.step("settings", "skipped")
            self.step("resize", "skipped")
        size = self.plan.size
        # A provisioned VM's disk is never grown, on a repair either: a --disk larger than its disk is refused there as
        # any other size is where nothing needs configuring, or its record would hold a disk the VM does not have.
        grows = found is not None and found.provisioned and _short(config, size)
        if (not needs and size.given and _differs(config, size)) or (needs and grows):
            raise Failed(
                SIZE_EXISTS.format(
                    name=self.name,
                    cores=config.values.get("cores", "?"),
                    memory=config.values.get("memory", "?"),
                    disk=_gib(config),
                )
            )
        repos = self.plan.repos
        if repos and found is not None and found.provisioned and found.repositories is None:
            # A VM provisioned to follow the setting keeps following it: a repair (needs) gives it no list either.
            raise Failed(REPOS_FOLLOWS.format(name=self.name))
        if needs:
            kept = await self._room(found)
            ending = REPAIRED_NONE if found is not None and found.provisioned else SIZED_NONE
            self._fits(ending, kept, config.values)
        owned = target.owned
        assert owned is not None
        self.owned = owned
        label = str(self.values["vm_label"])
        if label not in config.tags and not self.label_asked:
            await self._claim()
            await self._labelled(owned, label)
        if needs:
            await self._claim()
            await self._configure(owned, found, size, config)
        elif found is not None and _with(found, repos, self.plan.push) is not None:
            await self._claim()
            await self.call(record.write, client, owned, lambda now: _with(now, repos, self.plan.push))
        running = (await self.call(client.current, target.node, target.vmid)).status == "running"
        if not running and not needs and not self.plan.start:
            start = Line("deploy", {"names": [self.name], "start": True}, host_flag=self.host.host_flag)
            filled = {"name": self.name, "vmid": target.vmid, "line": start}
            left = printer.line(start.verb, start.values, refused=False, host_flag=start.host_flag)
            report.say(self.ctx, self.key, "vm", said(LEFT_STOPPED, filled), left)
            self.ended_as = "left stopped"
            return
        if not running and self._kept_stopped():
            raise self._unstarted(target)
        if not running:
            await self._claim()
            await self._start(owned)
        else:
            self.step("start", "skipped")
        address = await self._address()
        if needs:
            # Once its address is read (step 7): a start whose VM never answered is resumed by the next run.
            await self._provisioned(size)
        await self._key(address)

    async def _configure(self, owned: fleet.Owned, found: record.Record | None, size: Size, config: VmConfig) -> None:
        """Steps 5 and 6: the settings call, then the resize at the VM's create alone - a create resumed included -
        and only where its disk is smaller than asked, since Proxmox refuses to shrink one a person grew meanwhile."""
        client = self.host.client
        kept = kept_size(found, size)
        changes = settings_call(self.values, size, self.host.password, kept, self.host.keys)
        repos = self.plan.repos
        self.step("settings")
        await self.call(client.edit_config, owned, lambda _: changes, self.ctx.stopping)
        if self.ctx.cancelled.is_set():
            # A stop that came while the settings call's answer was outstanding: nothing more is written, the
            # repositories and the resize left to the next run, which resumes a VM not yet provisioned from here.
            raise Failed(f"{self.name}: stopped once its settings were sent")
        if repos or self.plan.push is not None:
            await self.call(record.write, client, owned, lambda now: _with(now, repos, self.plan.push))
        self.step("settings", "done")
        disk = size.disk or overrides.capital("disk", str(self.values["vm_disk_size"]))
        has = proxmox.proxmox_disk_bytes(str(config.values.get(DISK) or ""))
        if (found is None or not found.provisioned) and "disk" not in kept and has < proxmox.proxmox_disk_bytes(disk):
            self.step("resize")
            task = await self.call(client.resize, owned, DISK, disk, self.ctx.stopping)
            self._warned(await self.call(client.follow, task, None, self.ctx.stopping))
            self.step("resize", "done")
        else:
            self.step("resize", "skipped")

    async def _start(self, owned: fleet.Owned) -> None:
        """Step 7's start: sent and followed to its end."""
        client = self.host.client
        self.step("start")
        task = await self.call(client.start, owned, self.ctx.stopping)
        self._warned(await self.call(client.follow, task, None, self.ctx.stopping))
        self.step("start", "done")

    async def _provisioned(self, size: Size) -> None:
        """Step 7's record write, once the VM started and its address was read: provisioned, and the size the run
        gave."""
        owned = self.owned
        assert owned is not None

        def change(now: record.Record | None) -> record.Record | None:
            if now is None:
                return None
            return dataclasses.replace(
                now,
                provisioned=True,
                cores=size.cores if size.cores is not None else now.cores,
                memory=size.memory or now.memory,
                disk=size.disk or now.disk,
            )

        await self.call(record.write, self.host.client, owned, change)

    async def _address(self) -> str:
        """Step 7's address: waited for from the guest agent on the VM's own card, then held against every running
        member's the fleet owns."""
        target = self.target
        assert target is not None
        if not target.mac:
            raise Failed(NO_MAC.format(nic=self.host.nic, name=self.name, vmid=target.vmid))
        self.step("address")
        await agent.wait_for_address(
            self.host.client, target.node, target.vmid, target.mac, agent.DEADLINE, self.ctx.cancelled
        )
        requested = await self.call(fleet.requested, self.host, (self.name,), change=False, made=self._identity())
        [read] = requested.targets
        if not read.address:
            raise Failed(" ".join(requested.said) or f"{self.name} reported no address")
        self.target = read
        self.step("address", "done")
        report.say(self.ctx, self.key, "vm", f"{self.name} is up at {read.address}", "")
        return read.address

    async def _key(self, address: str) -> None:
        """Step 8: the key taken at first use and filed under the identity where the record says none was filed
        (keyed), and keyed written once one is filed; a keyed VM with none filed fails (layer1.REKEY), and so does one
        whose sshd took no key offered it for GRACE seconds from its first refusal (runner.key_refused). Then its master
        made sure of, or one login where it takes none, and its key kept in the fleet's vault."""
        from ..guest import layer1

        target = self.target
        assert target is not None
        account = self._automation()
        [base] = await self.route.targets([dataclasses.replace(target, user=account) if account else target])
        keyed, checked = target.record is not None and target.record.keyed, False
        self.step("key")
        if keyed:
            try:
                layer1.key_filed(base.known_hosts, target.identity, self.name, self.host.host_flag, keyed=True)
            except layer1.Refused as refused:
                raise Failed(one_line(str(refused), None)) from None
        else:
            first = await self.route.first_use(base)
            if first.first_use:
                try:
                    why = await let_in(self.route, first, self.name, address)
                except Differs:
                    raise Failed(said(DIFFERS, {"name": self.name, "identity": target.identity})) from None
                if why:
                    raise Failed(why)
                assert first.known_hosts is not None and base.known_hosts is not None
                try:
                    key = hostkeys.taken(first.known_hosts, target.identity)
                    hostkeys.file(base.known_hosts, target.identity, key, paths.state(self.host.home))
                except (hostkeys.Refused, hostkeys.Changed) as refused:
                    raise Failed(f"{self.name}'s SSH host key was not filed: {one_line(str(refused), None)}") from None
                checked = True
            await self._keyed()
        master = await self.route.ensure(base)
        if master is None and not checked:
            master = await self.route.take(base)
        if master is not None and not master.ok:
            told = runner.ended_at_once(self.name, address, master.said)
            raise Failed(told + "." if told else f"{self.name} at {address} could not be reached: {master.said}")
        try:
            why = await self.call(fleet_keys.keep, self.host, target.identity)
        except Differs:
            raise Failed(said(DIFFERS, {"name": self.name, "identity": target.identity})) from None
        if why:
            report.say(self.ctx, self.key, "vm", said(KEPT_HERE, {"name": self.name, "why": why}), "")
        self.step("key", "done")

    async def _keyed(self) -> None:
        owned = self.owned
        assert owned is not None

        def change(now: record.Record | None) -> record.Record | None:
            return None if now is None or now.keyed else dataclasses.replace(now, keyed=True)

        await self._claim()
        await self.call(record.write, self.host.client, owned, change)

    async def _claim(self) -> None:
        """The run's line written on the VM, once, before the first change of a VM this run did not clone, by
        machine_claims' rule (claims.take), and another computer's line met said; Failed where the rule stands it
        back."""
        owned, mine = self.owned, self.mine
        assert owned is not None and mine is not None
        if self.claimed:
            return
        rule, over = str(self.values["machine_claims"]), self.plan.take_over
        try:
            met = await self.call(claims.take, self.host.client, owned, mine, rule, over)
        except claims.Claimed as claimed:
            settings = claims.given(self.plan.asked)
            sentence = claims.said(self.name, claimed.met, rule, over, self.takes_over(), settings=settings)
            raise Failed(sentence) from None
        self.claimed = met is None or over
        if met is not None:
            report.say(self.ctx, self.key, "vm", claims.said(self.name, met, rule, over, self.takes_over()), "")

    async def _give_back(self) -> None:
        """The run's line cleared from the VM (claims.give_back), but after a stop, which sends nothing more."""
        owned, mine = self.owned, self.mine
        if not self.claimed or self.ctx.cancelled.is_set() or owned is None or mine is None:
            return
        try:
            await self.call(claims.give_back, self.host.client, owned, mine)
        except (ProxmoxError, TransportError, record.Unreadable, record.TooLong, ValueError) as error:
            text = f"{self.name}: this run's line was left in its record: {fleet.sentence(error)}"
            report.say(self.ctx, self.key, "vm", text, "")


async def let_in(route: routes.Route, first: runner.Target, name: str, address: str) -> str:
    """A first use's one login made, its scratch file then holding the machine's key: "", or why none was within SSHD
    seconds, GRACE from the first refusal where the machine's sshd took no key offered it."""
    import asyncio
    import time

    end, refused = time.monotonic() + SSHD, None
    while True:
        taken = await route.take(first)
        if taken.ok:
            return ""
        why, now = taken.said, time.monotonic()
        told = runner.ended_at_once(name, address, why)
        if told:
            refused = now if refused is None else refused
            if not runner.key_refused(why) or now > min(refused + GRACE, end):
                return told + "."
        elif now > end:
            return f"{name} did not let this run take its SSH host key: {one_line(why, 300)}"
        await asyncio.sleep(PAUSE)


def _with(now: record.Record | None, repos: Sequence[str], push: bool | None) -> record.Record | None:
    """now with repos added to its own list, each once, in the order given after those it has, and push where it is
    given; None for no change."""
    if now is None:
        return None
    have = tuple(now.repositories or ())
    merged = tuple(dict.fromkeys([*have, *repos])) if repos or now.repositories is not None else None
    changed = dataclasses.replace(now, repositories=merged, push=now.push if push is None else push)
    return None if changed == now else changed


def _has_cloud_init(host: fleet.Host, source: template.Compared) -> bool:
    """Whether the template a VM is cloned from has a cloud-init drive, which the settings call's user and keys reach a
    VM by: read once, before anything is cloned (the judgement does not hold it, E12's L4)."""
    assert source.template_id is not None
    try:
        config = host.client.config(source.node, source.template_id, host.nic)
    except (ProxmoxError, TransportError) as error:
        raise fleet.Refused(f"the template on {host.name} could not be read: {fleet.sentence(error)}") from None
    return template.cloud_init(config)


def judged_again(host: fleet.Host, source: template.Compared) -> str | None:
    """The source judged again under the shared template section, which a rebuild holds alone (§16.4): None where it
    is still the usable template judged before, with its cloud-init drive; else why not, in a few words. A read that
    failed is fleet.Refused (UNREAD_AGAIN), never a change."""
    values = {name: value.value for name, value in host.values.items()}
    try:
        again = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
    except (ProxmoxError, TransportError) as error:
        raise fleet.Refused(UNREAD_AGAIN.format(host=host.name, why=fleet.sentence(error))) from None
    if not again.usable or (again.template_id, again.node) != (source.template_id, source.node):
        return one_line(again.said(), 200)
    return None if _has_cloud_init(host, again) else "it has no cloud-init drive"


# ---------------------------------------------------------------- the run ----


async def _waited(ctx: Context, host: fleet.Host, lost: fleet.Lost) -> None:
    """A clone sent by a run of this computer's that no longer runs, waited for within its deadline (§16.4): its task
    followed to its end where its UPID was recorded, else its VMID read until it joins the pool, or, where the token
    reads every VM, until nothing is listed there; past the deadline, its task read once, or with no UPID, this token's
    clones of its source running since. A clone that ended failed left nothing; fleet.Refused (LEFT) at the deadline,
    or where it still runs past it; asyncio.CancelledError at a stop."""
    import asyncio
    import time

    client = host.client
    vm = f"{lost.name} (VMID {lost.vmid})"
    ended = ENDED.get(lost.state, ENDED["lost"])
    report.say(ctx, None, "fleet", f"{vm}: waiting for the clone job {lost.job} sent, whose run {ended}", "")
    left = lost.at + DEADLINES["clone"] - time.time()
    then = LEFT_ADOPTED if lost.state == "lost" else LEFT_DELETED if lost.upid else LEFT_UNBEGUN
    filled = {"name": lost.name, "job": lost.job, "ended": ended, "vmid": lost.vmid, "pool": host.pool}
    refused = fleet.Refused(LEFT.format(**filled, then=then.format(name=lost.name)))
    if not lost.upid and left <= 0:
        try:
            found = await asyncio.to_thread(client.clones_running, lost.node, lost.source)
        except (ProxmoxError, TransportError) as error:
            why = f"{vm}: the clones running on {lost.node} could not be listed ({fleet.sentence(error)})"
            raise fleet.Refused(why) from None
        if any(each.starttime >= lost.at - fleet.SKEW for each in found):
            raise refused
        return
    if lost.upid and left <= 0:
        try:
            ran = (await asyncio.to_thread(client.task_status, lost.node, lost.upid)).running
        except (ProxmoxError, TransportError) as error:
            why = f"{vm}: the clone job {lost.job} sent could not be read ({fleet.sentence(error)})"
            raise fleet.Refused(why) from None
        if ran:
            raise refused
        return
    if lost.upid:
        try:
            await asyncio.to_thread(client.follow, lost.task, max(left, 0.001), ctx.stopping)
        except Stopped:
            raise asyncio.CancelledError(f"the run is stopping: {vm} is left as it is") from None
        except (TaskFailed, Exists, SourceLocked):
            return
        except TaskTimedOut:
            raise refused from None
        except (ProxmoxError, TransportError) as error:
            why = f"{vm}: the clone job {lost.job} sent could not be followed ({fleet.sentence(error)})"
            raise fleet.Refused(why) from None
        return
    try:
        every = bool((await asyncio.to_thread(client.permissions, fleet.EVERY_VM)).privileges.get(fleet.AUDIT))
    except (ProxmoxError, TransportError):
        every = False
    began = time.monotonic()
    while True:
        try:
            pool = await asyncio.to_thread(client.pool, host.pool)
            if any(entry.vmid == lost.vmid for entry in pool.members):
                return
            if every and time.monotonic() - began > LISTING_LAG:
                listed = await asyncio.to_thread(client.resources, "vm")
                if not any(entry.vmid == lost.vmid for entry in listed):
                    return
        except (ProxmoxError, TransportError) as error:
            raise fleet.Refused(f"{host.name} could not be read: {fleet.sentence(error)}") from None
        if time.monotonic() - began > left:
            raise refused
        if ctx.cancelled.is_set():
            raise asyncio.CancelledError(f"the run is stopping: {vm} is left as it is")
        await asyncio.sleep(PAUSE)


def reachable(host: fleet.Host) -> None:
    """fleet.Refused where a VM made on host would be reached by nothing (no key of vm_ssh_public_keys' or the host's
    own, fleet.Host.keys, and no console password), or its sudo would ask what no run holds."""
    if not host.values["vm_ssh_public_keys"].value and not host.keys and host.password is None:
        raise fleet.Refused(UNREACHABLE)
    passwordless = host.values.get(system.PASSWORDLESS)
    if passwordless is not None and passwordless.value is False and host.password is None:
        raise fleet.Refused("; ".join(system.unserved({system.PASSWORDLESS: False})))
    account = host.values.get("vm_automation_user")
    if account is not None and account.value:
        sudo = passwordless.value if passwordless is not None else None
        try:
            wiring.automation(account.value, host.values["vm_user"].value, sudo)
        except wiring.Refused as refused:
            raise fleet.Refused(str(refused)) from None


def source_of(host: fleet.Host) -> template.Compared:
    """The base template a new VM on host is cloned from, by GETs alone; fleet.Refused where none may be."""
    values = {name: value.value for name, value in host.values.items()}
    try:
        source = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
    except (ProxmoxError, TransportError) as error:
        raise fleet.Refused(f"the template on {host.name} could not be read: {fleet.sentence(error)}") from None
    built = Line("deploy", {"only": template.STAGE}, host_flag=host.host_flag)
    if not source.usable:
        raise fleet.Refused(said(UNUSABLE, {"found": source.said(), "line": built}))
    if not _has_cloud_init(host, source):
        number = source.template_id
        rebuilt = "" if source.custom else said(REBUILT, {"number": number, "line": built})
        raise fleet.Refused(NO_CLOUD_INIT.format(name=source.name, number=number, rebuilt=rebuilt))
    return source


async def provision(ctx: Context, host: fleet.Host, names: Sequence[str], plan: Plan) -> bool:
    """`deploy --only provision` on host: True where every VM of names was provisioned (or left stopped, as asked);
    False where one failed, the others gone on (provisioned)."""
    return FAILED not in (await provisioned(ctx, host, names, plan)).values()


async def provisioned(
    ctx: Context,
    host: fleet.Host,
    names: Sequence[str],
    plan: Plan,
    *,
    route: routes.Route | None = None,
    choices: list[golden.Choice] | None = None,
) -> dict[str, str]:
    """Each VM of names made or resumed on host, side by side on runs/fleet_run.py's runner at most run_forks at once,
    every one said, over route (settled here where None): how each ended, by name (provisioned, left stopped or
    FAILED), and choices given the template each VM made was cloned from. Refused (the route's, the fleet's) for the
    whole run, before anything is created."""
    import asyncio

    from ..guest import image
    from ..runs import fleet_run
    from ..runs import job as jobs

    requested = await asyncio.to_thread(fleet.requested, host, tuple(names), create=True, change=True)
    targets = adoption.kept(None, requested.targets)
    if requested.lost:
        for lost in requested.lost:
            await _waited(ctx, host, lost)
        requested = await asyncio.to_thread(fleet.requested, host, tuple(names), create=True, change=True)
        targets = adoption.kept(None, requested.targets)
    for line in requested.said:
        report.say(ctx, None, "fleet", line, "")
    route = route if route is not None else await routes.settle(ctx, host)
    source, key = None, ""
    if requested.new:
        reachable(host)
        source = await asyncio.to_thread(source_of, host)
    had = await rooms(ctx, host, source.node if source is not None else "")
    if requested.new:
        if golden.on(host):
            try:
                key = await asyncio.to_thread(golden.digest, host)
            except image.Refused as refused:
                report.say(ctx, None, "vm", f"No golden template is used: {one_line(str(refused), None)}", "")
    mine = await asyncio.to_thread(claims.this, ctx.job)
    old = [
        Making(ctx, host, route, plan, None, at.name, at.identity, target=at, mine=mine, rooms=had) for at in targets
    ]
    room = had.read.get(source.node) if source is not None else None
    new = [
        Making(ctx, host, route, plan, source, name, jobs.stand_in(), mine=mine, image=key, room=room, rooms=had)
        for name in requested.new
    ]
    makings = old + new
    keyed = {making.key: making for making in makings}
    named = {making.key: making.name for making in makings}
    ended = await fleet_run.each(ctx, list(keyed), lambda key: keyed[key].run(), fleet.forks(host), names=named)
    if choices is not None:
        choices.extend(making.choice for making in makings if making.choice is not None and making.created)
    return {making.name: _ended(making, ended) for making in makings}


def configuration(host: fleet.Host, target: fleet.Target) -> VmConfig:
    """The configuration of a VM a run is asked for, as its provision reads it."""
    return host.client.config(target.node, target.vmid, host.nic)


def configures(found: record.Record | None, values: Mapping[str, object]) -> bool:
    """Whether a run's provision configures the VM of record found whatever its configuration says: none yet, not
    provisioned, or a repair (proxmox_vm_force_update); need_configuration where it is read."""
    return values.get("proxmox_vm_force_update") is True or found is None or not found.provisioned


@dataclasses.dataclass(eq=False)
class Rooms:
    """The nodes' statuses a run read (node_room), by node, each read once a run and its unread said once: up front
    for the new VMs (rooms), and for each other VM where its size is decided (of, asked only where sends_size)."""

    ctx: Context
    host: fleet.Host
    read: dict[str, NodeStatus | None] = dataclasses.field(default_factory=dict)
    lock: asyncio.Lock | None = None

    async def of(self, node: str) -> NodeStatus | None:
        import asyncio

        if self.lock is None:
            self.lock = asyncio.Lock()
        async with self.lock:
            if node not in self.read:
                self.read[node], unread = await asyncio.to_thread(node_room, self.host, node)
                if unread:
                    report.say(self.ctx, None, "vm", unread, "")
        return self.read[node]


async def rooms(ctx: Context, host: fleet.Host, new: str) -> Rooms:
    """The run's Rooms, the new names' node (new, "" for none) read in it up front: each other VM's is read where its
    size is decided (Making._room, check mode's _oversized)."""
    found = Rooms(ctx, host)
    if new:
        await found.of(new)
    return found


def _ended(making: Making, ended: Mapping[str, fleet_run.Ended]) -> str:
    """How making ended, by the runner's end of it under the key its events name it by at its end."""
    found = ended.get(making.key)
    return making.ended_as if found is not None and found.outcome == "succeeded" else FAILED
