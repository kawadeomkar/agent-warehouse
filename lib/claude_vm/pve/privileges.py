"""The one table of what the engine asks of Proxmox: each API call, the privilege it needs and the kind of ACL path
Proxmox checks it on, as Proxmox checks it (docs/architecture/engine/5-pve.md §16.5).

init grants from it (needed: E1 makes the engine's role of it), the permission check names what the token lacks of it
(E6), and the fake Proxmox (tests/molecule/fake_pve_api.py) enforces it when a test turns that on (for_request), so
that a test proves what the engine's token can and cannot do from the same table init grants. Experiment 6 corrected
it on a Proxmox VE 9.2.21 host, 2026-11-22 (E14), and experiment 6a its pool read on 9.2.27, 2026-12-14 (B39). Proxmox
VE 9's names only: the engine speaks to no older host (O9).

Each row is one privilege of one call: a call that needs several has a row for each, and needs every one. A row's kind
says where Proxmox checks it:

- vm, /vms/<vmid>, which a VM that is a member of a pool also takes from the roles held on /pool/<pool>, without
  propagate and never over a role its own path sets (PVE/RPCEnvironment.pm, compile_acl_path);
- new, /vms/<newid>, the VM a clone makes, named by the clone's newid: no member of any pool until its clone's task
  ends, so no role init grants reaches it, and a row checked there names another kind first;
- pool, /pool/<pool>;
- storage, /storage/<storage>;
- bridge, /sdn/zones/localnetwork/<bridge>, a bridge of the node's own network;
- node, /nodes/<node>.

The administrator's calls (ACCESS_CALLS, card B14) are rows of their own, on kinds of their own (ACCESS_KINDS: /access,
a realm, a user, a pool by its poolid, an entry's own path), apart from CALLS: needed() reads none of them, and no row
of theirs is one init grants. The control VM's calls (CONTROL_CALLS, card L18, pve/outside.py) are the administrator's
too, on the one VM no pool holds and on the pool's mark its last step names (card L18j): rows apart from ROWS, which
needed() and the fake's enforcement never read, and which control checks the administrator holds on / before it asks
anything more (control/bootstrap.py's lacking).

Where Proxmox takes either of two privileges, or either of two paths, the row says so: its privilege, or its kind, is
then a tuple of the alternatives, any of which suffices (a node's storages take Datastore.Audit or
Datastore.AllocateSpace, a node's bridges SDN.Use or SDN.Audit, a clone's VM.Allocate the pool's path or the new
VM's). The first of them is the one init grants and the permission check asks for: needed() takes it alone, so a
second way Proxmox lets a token through widens no role.

The storage calls of the seed route (STORAGE_CALLS, card B15) are rows of their own too, apart from CALLS, so that
needed() reads none of them: the person grants them on one storage, in a line of init's plan of their own (E17):
SEED_ROUTE, by the kind of path, the storage the files go on, the node and the pool, never Datastore.Allocate; and
experiment 8 read them on Proxmox VE 9.2.27, 2026-12-14. Their one kind of their own (STORAGE_KINDS) is source, the
storage a create imports a disk from or names a CD-ROM's ISO on, which Proxmox checks apart from the storage its disk
is made on. A create's keys are checked as a configuration's write's are, below, on the pool or the new VM
(qemu-server's create_vm, read from its source; no host has shown it yet): its rows carry them, and its own
parameters, vmid, pool and tags (which Proxmox checks in the create's task, X8), are a row's of no privilege. Under
enforcement the fake holds the engine's token to ENGINE_ROWS, CALLS and these. download_url's second way through,
Sys.Audit and Sys.Modify together on /, has no row, on purpose: Sys.Modify on / reaches the whole host, and nothing of
the project's is granted on /.

A configuration's write is checked first for any of CONFIG_ANY on its VM, by a row of no keys, then key by key, each
key with the privilege of its group (qemu-server's check_vm_modify_config_perm): its other rows each carry the keys
they cover, and a row with keys is checked only for a request that sends one of them, or deletes one; a key no row of
its call covers is one the engine does not send (keys(), which the client holds every write to), and the fake refuses
it.

A row with no privilege needs none (the version, the next free VMID, the token's own tasks and permissions). Where
the call's path names the object a row is checked on, for_request gives the concrete ACL path; where it does not, the
call names it in its parameters (a pool read's poolid; a clone's pool, its new VM and its storage) or its VM's
configuration does (a clone's bridges, its source's network cards'; the storage of the disk a resize grows), or the
call lists such objects, each listed only where the row's privilege is held on it (GET /cluster/resources, a node's
storages and bridges, a storage's disks, each by its VM): Proxmox's own code says
which, and so does the fake's, which refuses a row it can place in none of these ways and records each row it decides a
request by, so that a test holds every row to a check the fake makes (tests/unit/test_aw_pve_writes.py).

No call of CALLS writes a pool, so of Pool.* the engine's rows name Pool.Audit alone: a new VM joins the fleet's pool
through its clone's pool, which needs VM.Allocate on the pool and nothing of Pool.*. A token whose role is on its pool
alone could add no guest it did not already hold, and Pool.Allocate would let it rewrite its pool's comment, the
fleet's mark, and delete the pool once empty.

Standard library only: the fake imports this module with nothing but the checkout's lib/ on its path.
"""

from __future__ import annotations

import dataclasses

__all__ = [
    "ACCESS_CALLS",
    "ACCESS_KINDS",
    "CALLS",
    "CONFIG_ANY",
    "CONTROL_CALLS",
    "ENGINE_ROWS",
    "KINDS",
    "ROWS",
    "SEED_ROUTE",
    "STORAGE_CALLS",
    "STORAGE_KINDS",
    "Call",
    "for_request",
    "keys",
    "needed",
]

# Where a row of each kind is checked, by the name its object has in a call's route or its parameters.
KINDS = {
    "vm": ("vmid", "/vms/{vmid}"),
    "new": ("newid", "/vms/{newid}"),
    "pool": ("pool", "/pool/{pool}"),
    "storage": ("storage", "/storage/{storage}"),
    "bridge": ("bridge", "/sdn/zones/localnetwork/{bridge}"),
    "node": ("node", "/nodes/{node}"),
}
METHODS = frozenset({"GET", "POST", "PUT", "DELETE"})
# A VM's cloud-init network settings, one for each of its network cards, net0 to net31: ipconfig0 to ipconfig31.
IPCONFIGS = tuple(f"ipconfig{card}" for card in range(32))


@dataclasses.dataclass(frozen=True)
class Call:
    """One privilege of one call: the client's name for the call, its method, its route below /api2/json with each
    name in braces (/nodes/{node}/qemu/{vmid}/config), the privilege, and the kind of ACL path it is checked on; or
    no privilege and no kind, for a call that needs none. The privilege, or the kind, may be a tuple of alternatives,
    any of which suffices, the first the one init grants. keys, for a configuration's write, are the keys the row
    covers: it is checked only where a request sends one of them."""

    name: str
    method: str
    route: str
    privilege: str | tuple[str, ...] | None
    on: str | tuple[str, ...] | None
    keys: tuple[str, ...] = ()

    @property
    def privileges(self) -> tuple[str, ...]:
        """The privileges any of which the row takes, the first the one init grants; () for none."""
        return (
            () if self.privilege is None else (self.privilege,) if isinstance(self.privilege, str) else self.privilege
        )

    @property
    def kinds(self) -> tuple[str, ...]:
        """The kinds of ACL path the privilege may be held on, any of which suffices, the first the one init grants it
        on; () for none."""
        return () if self.on is None else (self.on,) if isinstance(self.on, str) else self.on


CONFIG = "/nodes/{node}/qemu/{vmid}/config"
CONTENT = "/nodes/{node}/storage/{storage}/content"
CLONE = "/nodes/{node}/qemu/{vmid}/clone"
AGENT = ("VM.GuestAgent.Audit", "VM.GuestAgent.Unrestricted")
# §16.5
CONFIG_ANY = (
    "VM.Config.Disk",
    "VM.Config.CDROM",
    "VM.Config.CPU",
    "VM.Config.Memory",
    "VM.Config.Network",
    "VM.Config.HWType",
    "VM.Config.Options",
    "VM.Config.Cloudinit",
)

# §16.5
CALLS = (
    Call("version", "GET", "/version", None, None),
    Call("resources", "GET", "/cluster/resources", "VM.Audit", "vm"),
    Call("resources", "GET", "/cluster/resources", "Datastore.Audit", "storage"),
    Call("resources", "GET", "/cluster/resources", "Pool.Audit", "pool"),
    Call("resources", "GET", "/cluster/resources", "Sys.Audit", "node"),
    # §16.5
    Call("pool", "GET", "/pools", "Pool.Audit", "pool"),
    Call("config", "GET", CONFIG, "VM.Audit", "vm"),
    Call("current", "GET", "/nodes/{node}/qemu/{vmid}/status/current", "VM.Audit", "vm"),
    Call("cloudinit", "GET", "/nodes/{node}/qemu/{vmid}/cloudinit", "VM.Audit", "vm"),
    Call("next_id", "GET", "/cluster/nextid", None, None),
    Call("node_status", "GET", "/nodes/{node}/status", "Sys.Audit", "node"),
    Call("task_status", "GET", "/nodes/{node}/tasks/{upid}/status", "Sys.Audit", "node"),
    Call("task_log", "GET", "/nodes/{node}/tasks/{upid}/log", "Sys.Audit", "node"),
    # §16.5
    Call("clones_running", "GET", "/nodes/{node}/tasks", None, None),
    Call("storages", "GET", "/nodes/{node}/storage", ("Datastore.Audit", "Datastore.AllocateSpace"), "storage"),
    Call("bridges", "GET", "/nodes/{node}/network", ("SDN.Use", "SDN.Audit"), "bridge"),
    Call("permissions", "GET", "/access/permissions", None, None),
    Call("read", "GET", "/nodes/{node}/qemu/{vmid}/rrddata", "VM.Audit", "vm"),
    Call("read", "GET", "/nodes/{node}/qemu/{vmid}/pending", "VM.Audit", "vm"),
    Call("read", "GET", "/nodes/{node}/qemu/{vmid}/agent/get-osinfo", AGENT, "vm"),
    Call("read", "GET", "/nodes/{node}/qemu/{vmid}/agent/get-fsinfo", AGENT, "vm"),
    # §16.5
    Call("read", "GET", CONTENT, "Datastore.Audit", "storage"),
    Call("read", "GET", CONTENT, "VM.Config.Disk", "vm"),
    # §16.5
    Call("clone", "POST", CLONE, "VM.Clone", "vm"),
    Call("clone", "POST", CLONE, "VM.Allocate", ("pool", "new")),
    Call("clone", "POST", CLONE, "Datastore.AllocateSpace", "storage"),
    Call("clone", "POST", CLONE, "SDN.Use", "bridge"),
    # §16.5
    Call("write_config", "PUT", CONFIG, CONFIG_ANY, "vm"),
    Call("write_config", "PUT", CONFIG, "VM.Config.Options", "vm", ("description", "tags", "name", "onboot", "agent")),
    Call(
        "write_config",
        "PUT",
        CONFIG,
        "VM.Config.Cloudinit",
        "vm",
        ("ciuser", "cipassword", "sshkeys", "ciupgrade", *IPCONFIGS),
    ),
    Call(
        "write_config",
        "PUT",
        CONFIG,
        ("VM.Config.Cloudinit", "VM.Config.Network"),
        "vm",
        ("nameserver", "searchdomain"),
    ),
    Call("write_config", "PUT", CONFIG, "VM.Config.CPU", "vm", ("cores",)),
    Call("write_config", "PUT", CONFIG, "VM.Config.Memory", "vm", ("memory", "balloon")),
    Call("resize", "PUT", "/nodes/{node}/qemu/{vmid}/resize", "VM.Config.Disk", "vm"),
    Call("resize", "PUT", "/nodes/{node}/qemu/{vmid}/resize", "Datastore.AllocateSpace", "storage"),
    Call("start", "POST", "/nodes/{node}/qemu/{vmid}/status/start", "VM.PowerMgmt", "vm"),
    Call("shutdown", "POST", "/nodes/{node}/qemu/{vmid}/status/shutdown", "VM.PowerMgmt", "vm"),
    Call("reboot", "POST", "/nodes/{node}/qemu/{vmid}/status/reboot", "VM.PowerMgmt", "vm"),
    Call("stop", "POST", "/nodes/{node}/qemu/{vmid}/status/stop", "VM.PowerMgmt", "vm"),
    Call("to_template", "POST", "/nodes/{node}/qemu/{vmid}/template", "VM.Allocate", "vm"),
    Call("delete", "DELETE", "/nodes/{node}/qemu/{vmid}", "VM.Allocate", "vm"),
    Call("agent_interfaces", "GET", "/nodes/{node}/qemu/{vmid}/agent/network-get-interfaces", AGENT, "vm"),
)


# §16.5
ACCESS_KINDS = {
    "access": (None, "/access"),
    "realm": ("realm", "/access/realm/{realm}"),
    "user": ("userid", "/access/users/{userid}"),
    "poolid": ("poolid", "/pool/{poolid}"),
    "acl": ("path", "{path}"),
}
TOKEN = "/access/users/{userid}/token/{tokenid}"

# §16.5
ACCESS_CALLS = (
    Call("ticket", "POST", "/access/ticket", None, None),
    Call("roles", "GET", "/access/roles", None, None),
    Call("users", "GET", "/access/users", None, None),
    Call("acl", "GET", "/access/acl", None, None),
    Call("pool_make", "POST", "/pools", "Pool.Allocate", "poolid"),
    Call("pool_comment", "PUT", "/pools", "Pool.Allocate", "poolid"),
    Call("role_make", "POST", "/access/roles", "Sys.Modify", "access"),
    Call("role_append", "PUT", "/access/roles/{roleid}", "Sys.Modify", "access"),
    Call("user_make", "POST", "/access/users", "Realm.AllocateUser", "realm"),
    Call("acl_set", "PUT", "/access/acl", "Permissions.Modify", "acl"),
    Call("acl_delete", "PUT", "/access/acl", "Permissions.Modify", "acl"),
    Call("token_make", "POST", TOKEN, "User.Modify", "user"),
    Call("token_regenerate", "PUT", TOKEN, "User.Modify", "user"),
    Call("token_delete", "DELETE", TOKEN, "User.Modify", "user"),
)

# §16.5
STORAGE_KINDS = {"source": ("source", "/storage/{source}")}
FILE = "/nodes/{node}/storage/{storage}"
CREATE = "/nodes/{node}/qemu"
MADE = ("pool", "new")

# §16.5
STORAGE_CALLS = (
    Call("download_url", "POST", f"{FILE}/download-url", "Datastore.AllocateTemplate", "storage"),
    Call("download_url", "POST", f"{FILE}/download-url", "Sys.AccessNetwork", "node"),
    Call("upload", "POST", f"{FILE}/upload", "Datastore.AllocateTemplate", "storage"),
    Call("create_from_import", "POST", CREATE, None, None, ("vmid", "pool", "tags")),
    Call("create_from_import", "POST", CREATE, "VM.Allocate", MADE),
    Call("create_from_import", "POST", CREATE, "Datastore.AllocateSpace", "storage", ("scsi0",)),
    Call(
        "create_from_import",
        "POST",
        CREATE,
        ("Datastore.AllocateSpace", "Datastore.Audit"),
        "source",
        ("scsi0", "ide2"),
    ),
    Call("create_from_import", "POST", CREATE, "SDN.Use", "bridge", ("net0",)),
    Call("create_from_import", "POST", CREATE, "VM.Config.Options", MADE, ("name", "ostype", "agent", "description")),
    Call("create_from_import", "POST", CREATE, "VM.Config.CPU", MADE, ("cores", "cpu")),
    Call("create_from_import", "POST", CREATE, "VM.Config.Memory", MADE, ("memory",)),
    Call("create_from_import", "POST", CREATE, "VM.Config.Network", MADE, ("net0",)),
    Call("create_from_import", "POST", CREATE, "VM.Config.HWType", MADE, ("scsihw", "vga", "serial0")),
    Call("create_from_import", "POST", CREATE, "VM.Config.Disk", MADE, ("boot",)),
    Call("cloud_init_drive", "PUT", CONFIG, "VM.Config.CDROM", "vm", ("ide2",)),
    Call("cloud_init_drive", "PUT", CONFIG, "VM.Config.Cloudinit", "vm", ("ide2", "ipconfig0")),
    Call("remove", "DELETE", f"{FILE}/content/{{volume}}", "Datastore.Allocate", "storage"),
)
# §16.5
SEED_ROUTE = (
    ("storage", ("Datastore.AllocateTemplate", "Datastore.Audit")),
    ("node", ("Sys.AccessNetwork",)),
    ("pool", ("VM.Config.CDROM", "VM.Config.HWType", "VM.Config.Network")),
)
# §16.5
CONTROL_CALLS = (
    Call("clone", "POST", CLONE, "VM.Clone", "vm"),
    Call("clone", "POST", CLONE, "VM.Allocate", "new"),
    Call("clone", "POST", CLONE, "Datastore.AllocateSpace", "storage"),
    Call("clone", "POST", CLONE, "SDN.Use", "bridge"),
    Call("configure", "PUT", CONFIG, CONFIG_ANY, "vm"),
    Call("configure", "PUT", CONFIG, "VM.Config.Options", "vm", ("onboot", "protection", "agent")),
    Call("configure", "PUT", CONFIG, "VM.Config.Cloudinit", "vm", ("ciuser", "sshkeys", "ipconfig0")),
    Call("configure", "PUT", CONFIG, ("VM.Config.Cloudinit", "VM.Config.Network"), "vm", ("nameserver",)),
    Call("configure", "PUT", CONFIG, "VM.Config.CPU", "vm", ("cores",)),
    Call("configure", "PUT", CONFIG, "VM.Config.Memory", "vm", ("memory",)),
    Call("configure", "PUT", CONFIG, "VM.Config.Disk", "vm", ("tpmstate0",)),
    Call("configure", "PUT", CONFIG, "Datastore.AllocateSpace", "storage", ("tpmstate0",)),
    Call("resize", "PUT", "/nodes/{node}/qemu/{vmid}/resize", "VM.Config.Disk", "vm"),
    Call("resize", "PUT", "/nodes/{node}/qemu/{vmid}/resize", "Datastore.AllocateSpace", "storage"),
    Call("start", "POST", "/nodes/{node}/qemu/{vmid}/status/start", "VM.PowerMgmt", "vm"),
    Call("stop", "POST", "/nodes/{node}/qemu/{vmid}/status/stop", "VM.PowerMgmt", "vm"),
    Call("delete", "DELETE", "/nodes/{node}/qemu/{vmid}", "VM.Allocate", "vm"),
    Call(
        "read_file",
        "GET",
        "/nodes/{node}/qemu/{vmid}/agent/file-read",
        ("VM.GuestAgent.FileRead", "VM.GuestAgent.Unrestricted"),
        "vm",
    ),
    Call("audit_token", "GET", "/access/users", None, None),
    Call("audit_token", "GET", "/access/acl", None, None),
    Call("audit_token", "POST", TOKEN, "User.Modify", "user"),
    Call("audit_token", "DELETE", TOKEN, "User.Modify", "user"),
    Call("audit_token", "PUT", "/access/acl", "Permissions.Modify", "acl"),
    Call("token_again", "PUT", TOKEN, "User.Modify", "user"),
    Call("unaudited", "GET", "/access/users", None, None),
    Call("unaudited", "GET", "/access/acl", None, None),
    Call("unaudited", "PUT", "/access/acl", "Permissions.Modify", "acl"),
    Call("unaudited", "DELETE", TOKEN, "User.Modify", "user"),
    Call("token_deleted", "GET", "/access/acl", None, None),
    Call("token_deleted", "PUT", "/access/acl", "Permissions.Modify", "acl"),
    Call("token_deleted", "DELETE", TOKEN, "User.Modify", "user"),
    Call("pool_marked", "GET", "/pools", "Pool.Audit", "pool"),
    Call("pool_marked", "PUT", "/pools", "Pool.Allocate", "pool"),
    Call("machine_keys", "GET", CONFIG, "VM.Audit", "vm"),
    Call("machine_keys", "PUT", CONFIG, "VM.Config.Cloudinit", "vm", ("sshkeys",)),
)
ENGINE_ROWS = (*CALLS, *STORAGE_CALLS)
ROWS = (*CALLS, *ACCESS_CALLS, *STORAGE_CALLS)


def _parts(route: str) -> list[str]:
    return route.strip("/").split("/")


def _placeholder(part: str) -> str:
    """The name in a route's part, {node}, or "" for a part that is literal."""
    return part[1:-1] if part.startswith("{") and part.endswith("}") and len(part) > 2 else ""


def _matches(route: str, path: str) -> dict[str, str] | None:
    """The names path gives each of route's placeholders, or None where it is not route's: each placeholder one part,
    never empty, never . or .., and every other part the route's own."""
    want, got = _parts(route), _parts(path)
    if len(want) != len(got):
        return None
    named = {}
    for part, given in zip(want, got, strict=True):
        name = _placeholder(part)
        if name and given not in ("", ".", ".."):
            named[name] = given
        elif name or part != given:
            return None
    return named


def for_request(
    method: str, path: str, rows: tuple[Call, ...] = CALLS
) -> tuple[tuple[Call, tuple[str | None, ...]], ...]:
    """The rows of the call a request is, each with, for each kind of ACL path it may be checked on (its kinds, in
    order), the concrete path the request's own path names, else None (the call names it in its parameters, or lists
    such objects); () where no row names the call. path is below /api2/json, with no query; rows ROWS, or ENGINE_ROWS,
    for the fake."""
    found = []
    for call in rows:
        if call.method != method:
            continue
        named = _matches(call.route, path)
        if named is None:
            continue
        paths = []
        for kind in call.kinds:
            key, template = {**KINDS, **ACCESS_KINDS, **STORAGE_KINDS}[kind]
            paths.append(template if key is None else template.format(**{key: named[key]}) if key in named else None)
        found.append((call, tuple(paths)))
    return tuple(found)


def needed(on: str) -> frozenset[str]:
    """The privileges the table needs on one kind of path: what init grants there (E1) and the permission check reads
    the token's permissions there against (E6), each row's first privilege on its first kind, never an alternative. On
    a pool, also every privilege checked on a VM: a VM of the pool takes the pool's roles, so the role on the pool is
    what gives them to its members."""
    if on not in KINDS:
        raise ValueError(f"a kind of ACL path is one of {', '.join(KINDS)}")
    kinds = {on, "vm"} if on == "pool" else {on}
    return frozenset(call.privileges[0] for call in CALLS if call.kinds and call.kinds[0] in kinds)


def keys(name: str, rows: tuple[Call, ...] = CALLS) -> frozenset[str]:
    """The configuration keys the rows of the call name cover, which are the keys its requests may send: a key outside
    them has no row, so init would grant nothing for it, and the client refuses it before anything is sent."""
    return frozenset(key for call in rows if call.name == name for key in call.keys)
