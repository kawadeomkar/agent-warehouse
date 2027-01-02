"""A host of the fleet, opened from the fleet's files: its client, its pool and what its runs are held to
(docs/architecture/engine/9-fleet.md §16.9).

`connect(home, reached)` opens the host a run is against (hosts.py's `reach` chose it): `fleet.json`'s record, the vault
opened with its key as vaultkey.py finds it, the host's token's secret from it, and one client (pve/client.py) pinned as
the host keeps its anchor (pve/pin.py's `kept`), through the proxy the setting `network_proxy` gives; given a client (a
controller's client's repair, the administrator's login, card L82), that one, no vault read. It sends nothing;
a `Host` closes its client. `client_for` makes a host's client the same way: status's, and another host's for a run that
asks the fleet's other hosts. Where the host's files say no client that can be made - its address, its anchor, the file
of certificates `tls_ca_file` names (vendors/trust.py's `Unusable`), its proxy - it is `Refused`, in one sentence, never
a traceback.

A `Host` keeps what the route to its machines is settled from (engine/routes.py): the fleet's home, host.yml as it was
read and the run's values, read-only. It keeps the environment its settings were read from, the fleet's hosts read from
it, and the run's values out of its repr: a proxy that needs a password is given in HTTPS_PROXY, and every secret a
person exported is in it.

Here, and not in engine/, so that status, which may not import the engine (card G15's boundary), opens a host as every
workflow does (card G16), and the two never part. It imports fleet/, pve/ for the client, vendors/ for the proxy's
check and the certificates' refusal, schema/, and of lib/claude_vm/'s own modules only hosts/ and text.py; nothing of
engine/, no pydantic, ansible or MCP SDK (tests/unit/test_aw_ownership.py).
"""

from __future__ import annotations

import dataclasses
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Any, NoReturn, override

from ..pve import pin
from ..pve.answers import ProxmoxError
from ..pve.client import Proxmox, Token
from ..schema.printer import said
from ..schema.words import Line
from ..secret import Secret
from ..text import one_line
from ..vendors import proxy
from ..vendors.trust import Unusable
from . import hosts, overrides, paths, sealed, secrets, vaultkey
from . import record as fleet_record

__all__ = ["LOCALHOST", "Host", "NoHost", "Refused", "client_for", "connect", "machines_alone", "sentence"]

# The name every computer reaches itself by: no VM takes it, as no host of the fleet's.
LOCALHOST = hosts.LOCALHOST


class Refused(Exception):
    """One sentence that says why a run reads or changes nothing here: never a secret, with no "error: " before it."""

    def __init__(self, sentence: str) -> None:
        self.sentence = sentence
        super().__init__(sentence)


class Differs(Exception):
    """The controller's key holder files another key under identity than the one a job's run took, which a job never
    puts in its place (card L59, Q6)."""

    def __init__(self, identity: str) -> None:
        self.identity = identity
        super().__init__(identity)


@dataclasses.dataclass(frozen=True)
class Held:
    """A controller's job's key holder as its run asks it from a worker thread (cards L59, L59b, §16.11): keys, the
    public keys it files of identities the grant names, by identity; file, a VM's key filed, whether filed now
    (Differs; Refused); unfile, one the job filed now or a VM it deleted taken out; hop, the hop to the VMs for a
    control directory (route.hop_settings' settings), None where it gives none; control, the job's own control
    directory, where every shared connection of its run is (units.CONTROL)."""

    keys: Callable[[Sequence[str]], Mapping[str, tuple[str, ...]]]
    file: Callable[[str, str], bool]
    unfile: Callable[[str], bool]
    hop: Callable[[str], Mapping[str, object]] | None = None
    control: str = ""


@dataclasses.dataclass(frozen=True, eq=False)
class Host:
    """The host a run is against, opened: its name, its client, its pool, the network card a VM's address is read on
    (proxmox_nic), the account a run logs in as (vm_user), the default VM's name (vm_default_name), whether the aliases
    are on (claude_ssh_config), fleet.json's record, the fleet's hosts (layout), the environment its settings were read
    from, the names a VM may not take (localhost and the fleet's hosts) and those this computer reaches a host by (with
    each host's address), and every host's token's secret the vault holds, by the host's name, which asking another host
    needs, and each secret the vault holds for the whole fleet, by its name (secrets), which layer 2's steps read.
    Beside them, what the route to its machines is settled from (engine/routes.py): the fleet's home, its host.yml as it
    was read (fields: its address, ssh_user, ssh_port and jump), and every setting's value for the run
    against it (values, overrides.resolve's, read-only), vm_ssh_route, ssh_identity_file, ssh_executable and
    vm_ssh_options among them. The environment, the layout that holds it, the run's values (a path among them is
    expanded from HOME, and vm_ssh_options is what a person wrote) and the secrets are kept out of its repr. unvaulted
    is why a write that needs the vault's key keeps nothing where none is opened: a controller's job's (§16.11), ""
    at a computer; keys the public lines a VM made on it takes in its first boot's keys besides vm_ssh_public_keys, the
    fleet key's at a controller (§16.11), none at a computer; own the settings the fleet's settings.yml sets for one
    machine alone, its map machines as it was read at the opening, by <host>/<machine>, which values, resolved for no
    machine, hold none of (engine/fleet.py's own_values). A context manager that closes the client."""

    name: str
    client: Proxmox
    pool: str
    nic: str
    user: str
    default_name: str
    aliases: bool
    fleet: fleet_record.FleetRecord
    layout: hosts.Layout = dataclasses.field(repr=False)
    environ: Mapping[str, str] = dataclasses.field(repr=False)
    hosts_named: tuple[str, ...]
    reached_by: tuple[str, ...]
    home: paths.Home
    fields: hosts.HostFile
    values: Mapping[str, overrides.Value] = dataclasses.field(repr=False)
    tokens: Mapping[str, Secret] = dataclasses.field(repr=False)
    # The VMs' console password (the vault's vm_password), None where the vault holds none: sent as cloud-init's
    # cipassword when a VM is created (card G3), never said.
    password: Secret | None = dataclasses.field(default=None, repr=False)
    secrets: Mapping[str, Secret] = dataclasses.field(
        default_factory=lambda: MappingProxyType[str, Secret]({}), repr=False
    )
    # test: tests/unit/test_aw_fleet_keys.py::test_a_host_s_repr_holds_nothing_of_the_vault_s_key
    vault_key: Secret | None = dataclasses.field(default=None, repr=False)
    # §16.9
    proxmox: bool = True
    # §16.11
    unvaulted: str = ""
    # §16.11
    taken: frozenset[str] = frozenset()
    # §16.11
    held: Held | None = dataclasses.field(default=None, repr=False)
    # §16.11
    keys: tuple[str, ...] = ()
    # §16.11
    reader: str = ""
    own: Mapping[str, Mapping[str, object]] = dataclasses.field(
        default_factory=lambda: MappingProxyType[str, Mapping[str, object]]({}), repr=False
    )

    def __enter__(self) -> Host:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    @property
    def host_flag(self) -> str:
        """The host's flag a line that names a command ends with: the host's name with more than one, "" with one, and
        "" for the fleet opened with no Proxmox host (machines_alone), whose machines no line names with --host."""
        return self.name if self.proxmox and self.layout.many() else ""


class NoHost(Proxmox):
    """The client of a run that reaches no Proxmox host (machines_alone): it sends nothing, and every request is the
    client's ProxmoxError."""

    def __init__(self) -> None:
        self._said = "Proxmox(none)"
        self._version = None
        self._lock = threading.Lock()
        self.agent_call_most = 0.0

    @override
    def close(self) -> None:
        return None

    @override
    def _request(self, method: str, path: str, *args: Any, **more: Any) -> NoReturn:
        raise ProxmoxError(f"this run reaches no Proxmox host, so nothing was sent ({method} {path})")

    @override
    def _deliver(self, method: str, path: str, *args: Any, **more: Any) -> NoReturn:
        self._request(method, path)

    @override
    def clones_running(self, node: str, source: int) -> NoReturn:
        self._request("GET", f"nodes/{node}/tasks")


def sentence(error: BaseException | str) -> str:
    """A refusal of fleet/'s, or another error, as one sentence of a Refused: one line, no "error: " before it."""
    return one_line(str(error), None).removeprefix("error: ")


def _tokens(opened: Mapping[str, Secret]) -> dict[str, Secret]:
    """Of the vault's map, each host's token's secret, by the host's name."""
    found = {}
    for entry, value in opened.items():
        try:
            row, owner = secrets.parsed(entry)
        except secrets.Refused:
            continue
        if row.name == "token" and owner is not None:
            found[owner] = value
    return found


def _fleets(opened: Mapping[str, Secret]) -> dict[str, Secret]:
    """Of the vault's map, each secret it holds for the whole fleet, by its name."""
    found = {}
    for entry, value in opened.items():
        try:
            row, owner = secrets.parsed(entry)
        except secrets.Refused:
            continue
        if owner is None and isinstance(value, Secret):
            found[row.name] = value
    return found


def client_for(
    name: str,
    fields: hosts.HostFile,
    anchor: str | None,
    values: Mapping[str, overrides.Value],
    tokens: Mapping[str, Secret],
    environ: Mapping[str, str],
) -> Proxmox:
    """The client of the host called name, as its folder keeps it: its address and port, its anchor (with its
    fingerprint beside it, where it keeps one) or the computer's certificates, its token from the vault, and the proxy
    the setting network_proxy gives for its address. It sends nothing. Refused where the vault holds no token for it,
    or its files say nothing a client can be made of: an address, an anchor or a fingerprint that is none, a file of
    certificates (tls_ca_file) that is not there, cannot be read or holds none, a proxy that is none."""
    secret = tokens.get(name)
    if secret is None:
        raise Refused(
            said(
                "the vault holds no token's secret for {name}, so nothing of it can be read: {vault} puts it",
                {"name": name, "vault": Line("vault", {"name": "token", "host": name})},
            )
        )
    url, pinned, through = reaching(fields, anchor, values, environ, name=name)
    try:
        return Proxmox(url, pinned, Token(f"{fields.token_user}!{fields.token_id}", secret), through)
    except ValueError as error:
        raise Refused(f"{name}'s API cannot be reached as its files say: {sentence(error)}") from None


def reaching(
    fields: hosts.HostFile,
    anchor: str | None,
    values: Mapping[str, overrides.Value],
    environ: Mapping[str, str],
    *,
    name: str = "",
) -> tuple[str, pin.Pin, str | None]:
    """The host's API as its folder keeps it: its URL, the pin its connections are verified by, and the proxy the
    setting network_proxy gives for it; Refused as client_for is, for the host called name."""
    # The address and port as a URL has them: an IPv6 address in brackets.
    at = f"[{fields.address}]" if ":" in fields.address else fields.address
    url = f"https://{at}:{fields.api_port}"
    ca_file, proxy_setting = values["tls_ca_file"].value, values["network_proxy"].value
    assert isinstance(ca_file, str) and isinstance(proxy_setting, str)
    try:
        pinned = pin.kept(anchor, fields.fingerprint if anchor is not None else "", ca_file or None)
        return url, pinned, proxy.choose(proxy_setting, environ, url)
    except (ValueError, OSError, Unusable) as error:
        raise Refused(f"{name or fields.address}'s API cannot be reached as its files say: {sentence(error)}") from None


def connect(
    home: paths.Home,
    reached: hosts.Reached,
    values: Mapping[str, overrides.Value] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    vault: Mapping[str, Secret] | None = None,
    vault_key: Secret | None = None,
    client: Proxmox | None = None,
) -> Host:
    """The host reached is, opened (the module's docstring): values every setting's value for the run (resolve's),
    vault the vault's map and vault_key its key where the caller opened it, else read here; client, at a client the
    administrator's login, in the token's place, no vault read (card L82). Refused, in one sentence, where the fleet has
    no record, the vault cannot be opened or holds no token for the host, the host names no pool, or its files say no
    API that can be reached. Sends nothing."""
    env = os.environ if environ is None else environ
    name = reached.host.name
    layout = hosts.Layout(home, env)
    try:
        if values is None:
            values = overrides.resolve(home, name, environ=env)
        own = overrides.read(home, None, environ=env).fleet.machines
        fleet = fleet_record.read(home)
        if fleet is None:
            raise Refused(
                said(
                    "the fleet has no record of its own (fleet.json) yet: {init} writes it, once it is given the API"
                    " token's secret or makes the token",
                    {"init": Line("init")},
                )
            )
        if vault is None and client is not None:
            vault = {}
        if vault is None:
            key_file, key_command = overrides.vault_key(values)
            vault_key = vaultkey.open(home, key_file=key_file, key_command=key_command, environ=env)
            vault = sealed.read(home, vault_key) or {}
        tokens = _tokens(vault)
        kept = _fleets(vault)
        password = vault.get(secrets.entry("vm_password"))
        named, reached_by = layout.named_hosts()
    except (sealed.Refused, fleet_record.Refused, overrides.Refused, paths.Refused, hosts.Refused) as error:
        raise Refused(sentence(error)) from None
    pool = values["proxmox_pool"].value
    if not pool:
        raise Refused(
            said(
                "{name} names no pool (proxmox_pool), and the fleet's VMs are its members: {init} writes it",
                {"name": name, "init": Line("init", {"host": name})},
            )
        )
    nic, user, default_name = values["proxmox_nic"].value, values["vm_user"].value, values["vm_default_name"].value
    assert isinstance(pool, str) and isinstance(nic, str) and isinstance(user, str) and isinstance(default_name, str)
    return Host(
        name=name,
        client=client if client is not None else client_for(name, reached.fields, reached.anchor, values, tokens, env),
        pool=pool,
        nic=nic,
        user=user,
        default_name=default_name,
        aliases=values["claude_ssh_config"].value is not False,
        fleet=fleet,
        layout=layout,
        environ=env,
        hosts_named=named,
        reached_by=reached_by,
        home=home,
        fields=reached.fields,
        values=MappingProxyType(dict(values)),
        tokens=MappingProxyType(tokens),
        password=password if isinstance(password, Secret) else None,
        secrets=MappingProxyType(kept),
        vault_key=vault_key,
        own=MappingProxyType(dict(own)),
    )


def machines_alone(
    home: paths.Home,
    values: Mapping[str, overrides.Value],
    *,
    environ: Mapping[str, str],
    vault: Mapping[str, Secret],
    vault_key: Secret | None,
) -> Host:
    """The fleet opened for a run whose every target is a listed machine (§16.9): fleet.json's record, the fleet's
    settings (values, resolved for overrides.ADOPTED), the vault's map and key as the caller opened them, and no Proxmox
    host, its client NoHost. Refused, in one sentence, where the fleet has no record. Sends nothing."""
    layout = hosts.Layout(home, environ)
    try:
        fleet = fleet_record.read(home)
        named, reached_by = layout.named_hosts()
    except (fleet_record.Refused, paths.Refused, hosts.Refused) as error:
        raise Refused(sentence(error)) from None
    if fleet is None:
        raise Refused(
            said("the fleet has no record of its own (fleet.json) yet: {init} writes it", {"init": Line("init")})
        )
    nic, user, default_name = values["proxmox_nic"].value, values["vm_user"].value, values["vm_default_name"].value
    assert isinstance(nic, str) and isinstance(user, str) and isinstance(default_name, str)
    password = vault.get(secrets.entry("vm_password"))
    return Host(
        name=overrides.ADOPTED,
        client=NoHost(),
        pool="",
        nic=nic,
        user=user,
        default_name=default_name,
        aliases=values["claude_ssh_config"].value is not False,
        fleet=fleet,
        layout=layout,
        environ=environ,
        hosts_named=named,
        reached_by=reached_by,
        home=home,
        fields=hosts.HostFile(address="", token_user="", token_id=""),
        values=MappingProxyType(dict(values)),
        tokens=MappingProxyType({}),
        password=password if isinstance(password, Secret) else None,
        secrets=MappingProxyType(_fleets(vault)),
        vault_key=vault_key,
        proxmox=False,
    )
