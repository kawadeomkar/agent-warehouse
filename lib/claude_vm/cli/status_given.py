"""The read job's child (cards L14, L14a, X32, L46j): one host's settings, or the listed machines', its token, control
folder, what the key holder told of the fleet's secrets, the password's keyed digest where sudo asks and the host's
values, read as one JSON document from standard input once undumpable; each VM's block filled and the digests worked
out here; then the status engine with --emit, each machine reached by the read job's key (guest/reader.py), through
the host by the job's own hop where its VMs are. No file of the fleet's is read here (§16.11)."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from claude_vm.cli import status_inputs
from claude_vm.fleet import hopkeys, hosts, overrides, paths
from claude_vm.hosts import model
from claude_vm.schema.printer import said
from claude_vm.schema.words import Line
from claude_vm.secret import Secret
from claude_vm.status import held as status_held
from claude_vm.vendors import proxy

MAIN: Final = "claude_vm.cli.status_given"
TOKEN: Final = "token"
HELD: Final = "held"
FILED: Final = "filed"
KEYED: Final = "keyed"
VALUES: Final = "values"
TAKEN: Final = "taken"
UNWORKED: Final = "unworked"
OPTS: Final = "opts"
CONTROL: Final = "cp"
JOB_CONTROL: Final = "control"
JOB_CONTROL_REFUSED: Final = "control_refused"
JOB_HOP_KEY: Final = "hop_key"
JOB_HOPS: Final = "hops"
JOB_KNOWN: Final = "job_known_hosts"
JOB_OWN: Final = "own_keys"
OWN: Final = "own"
KEY_HOLDER: Final = "key_holder"
HOST_KEYS: Final = "host_keys"
NO_CONFIG: Final = "-F none"
BASE: Final = ("proxmox_template_vmid", "proxmox_template_name", "proxmox_node", "proxmox_template_rebuild")
STDIN_MOST: Final = 1 << 22
REFUSED: Final = 3
SAID: Final = "refused"
COMMAND: Final = "command"
NO_CONTROL: Final = (
    "not read: {host}'s VMs may be reached through it (vm_ssh_route: {route}), and the read job cannot make the hop"
    " its own: {why}"
)


class Refused(Exception):
    """What the child does not take, in one sentence, with the command that reads it instead where there is one."""

    def __init__(self, text: str, command: str = "") -> None:
        super().__init__(text)
        self.command = command


def settings(
    fleet: paths.Home, host: str, *, environ: Mapping[str, str], twins: Collection[str] = ()
) -> dict[str, object]:
    """host's settings as a read job's arguments carry them, LISTED's the listed machines': status_inputs.load's dict
    (hostless's) as data, worked out with no vault (card L46j) at a controller, twins the names of host's VMs another
    host holds too, so no secret and no function in it; each VM's block unfilled, the vault's host keys none and
    desired none, which the child works out from what the job hands it, and the control VM's own ID as fleet keeps it
    (record.own_id), which the pool's mark is judged by; OWN where the record keeps no entry of it (_unnamed)."""
    from claude_vm.fleet import record as records
    from claude_vm.pve import outside

    opts = status_inputs.Opts(emit=True, json=True)
    if host == status_inputs.LISTED:
        config = status_inputs.hostless(fleet, opts, environ=environ)
        config.pop("password")
        listed = config.pop("listed")
        assert isinstance(listed, dict)
        config["listed"] = {**listed, "home": None}
        return {**config, **_unnamed(fleet)}
    config = status_inputs.load(fleet, host, opts, environ=environ, unvaulted=True, controlled=True, twins=twins)
    config.pop("password")
    nothing_listed: dict[str, object] = {"home": None, "known_hosts": "", "machines": [], "refused": ""}
    config["listed"] = nothing_listed
    pool = config.pop("pool")
    assert isinstance(pool, dict)
    hop = config["hop"]
    assert isinstance(hop, dict)
    config["hop"] = {**hop, HOST_KEYS: list(hopkeys.read(fleet, host))}
    reached = hosts.reach(hosts.Layout(fleet, environ), model.Request(host=host, names=(), read_only=True))
    fields = reached.fields
    value = {name: one.value for name, one in overrides.resolve(fleet, host, {}, environ=environ).items()}
    at = f"[{fields.address}]" if ":" in fields.address else fields.address
    url = f"https://{at}:{fields.api_port}"
    record = pool["fleet"]
    pool.update(
        client={
            "url": url,
            "anchor": reached.anchor,
            "fingerprint": fields.fingerprint if reached.anchor is not None else "",
            "ca_file": value["tls_ca_file"] or None,
            "token_id": f"{fields.token_user}!{outside.AUDIT}",
            "proxy": proxy.choose(str(value["network_proxy"]), environ, url),
        },
        base={name: value[name] for name in BASE},
        fleet=None if record is None else records.text(record),
        controller=records.own_id(fleet),
        vault_keys=[],
        desired=None,
    )
    config["pool"] = pool
    return {**config, **_unnamed(fleet)}


def _unnamed(fleet: paths.Home) -> dict[str, object]:
    """OWN, the record's fleet and its controller, where that is the control VM's own (record.own_id) and the record
    keeps no entry of it (the hand-over's import writes none: live check F8), which the read job's own keys stand in for
    (owned); {} where the record keeps one, or names another controller or none."""
    from claude_vm.fleet import record as records

    ours, own = records.read(fleet), records.own_id(fleet)
    if ours is None or not own or ours.controller != own or any(one.controller == own for one in ours.controllers):
        return {}
    return {OWN: {"fleet": ours.fleet, "controller": own}}


def owned(config: dict[str, Any], keys: object) -> None:
    """config's VM blocks given the controller's own keys where the service marked a record with no entry of it (OWN):
    the fleet key's beside the active controllers', and on a listed machine the probe key's and the controller's ID
    among the read job's (card L84), as that entry gives them (live check F8); where the job was handed no fleet key's
    line (JOB_OWN), no block asks its keys, so no line is named. OWN taken out; Refused where either is of no form."""
    own = config.pop(OWN, None)
    if own is None:
        return
    if not (isinstance(own, dict) and all(isinstance(own.get(one), str) for one in ("fleet", "controller"))):
        raise Refused("the record's own controller is its fleet's ID and its own")
    given = keys if isinstance(keys, dict) else {}
    if not all(isinstance(given.get(one, ""), str) for one in ("key", "reader")):
        raise Refused("the controller's own keys are its fleet key's and its probe key's public lines")
    hosted = [config.get("vm"), *(one.get("vm") for one in config.get("per_vm", {}).values())]
    listed = [one.get("vm") for one in (config.get("listed") or {}).get("machines", [])]
    if not given.get("key") or not given.get("reader"):
        for block in (*hosted, *listed):
            if isinstance(block, dict):
                block["asked"].pop("keys", None)
        return
    for block in (*hosted, *listed):
        asked = block["asked"]["keys"] if isinstance(block, dict) else {}
        asked["controllers"] = [*asked.get("controllers", []), given["key"]]
    for block in listed:
        asked = block["asked"]["keys"] if isinstance(block, dict) else {}
        read = asked.get("read") or {"fleet": own["fleet"], "controllers": [], "keys": []}
        ids = list(dict.fromkeys([*read["controllers"], own["controller"]]))
        asked["read"] = {**read, "controllers": ids, "keys": list(dict.fromkeys([*read["keys"], given["reader"]]))}


@dataclass(frozen=True)
class Handed:
    """What the job hands a host's read beside its settings: what the key holder told it of the fleet's secrets (None:
    nothing, as for the listed machines), the identities filed for the fleet key, the VMs' password's digest keyed as
    configure keys it where sudo asks (the key holder's status.keyed), every setting's value for a run against the
    host, as the job worked it out from the fleet's layer and the controller's own rows (None: none was handed), and
    the identities of the VMs the controller took (fleet/taken.py)."""

    held: status_held.Held | None = None
    filed: tuple[str, ...] = ()
    keyed: str | None = None
    values: Mapping[str, overrides.Value] | None = None
    taken: tuple[str, ...] = ()


def handed(given: dict[str, Any]) -> Handed:
    """HELD, KEYED, VALUES and TAKEN out of given, as the job hands them; Refused where one is of no such form."""
    said, keyed, values = given.pop(HELD, None), given.pop(KEYED, None), given.pop(VALUES, None)
    took = given.pop(TAKEN, ())
    if keyed is not None and not isinstance(keyed, str):
        raise Refused("the password's digest is text")
    if values is not None and not (
        isinstance(values, dict)
        and all(isinstance(pair, list) and len(pair) == 2 and pair[1] in overrides.LAYERS for pair in values.values())
    ):
        raise Refused("the settings' values are each a value and its layer")
    filed = said.get(FILED) if isinstance(said, dict) else ()
    if not isinstance(filed, (list, tuple)) or not all(isinstance(one, str) for one in filed):
        raise Refused("the identities filed are a list of names")
    if not isinstance(took, (list, tuple)) or not all(isinstance(one, str) for one in took):
        raise Refused("the identities taken are a list of names")
    try:
        held = None if said is None else status_held.read(said)
    except status_held.Refused as refused:
        raise Refused(str(refused)) from None
    return Handed(
        held,
        tuple(filed),
        keyed,
        None if values is None else {name: overrides.Value(name, *pair) for name, pair in values.items()},
        tuple(took),
    )


def filled(config: dict[str, Any], given: Handed) -> None:
    """config's VM blocks the service worked out with no vault filled with what the key holder told the job
    (status_inputs.filled), and the identities filed for the fleet key as the host keys kept; Refused where a block is
    unfilled and the job handed nothing of it."""
    blocks = [config.get("vm"), *(one.get("vm") for one in config.get("per_vm", {}).values())]
    unfilled = [block for block in blocks if isinstance(block, dict) and status_inputs.UNFILLED in block]
    if unfilled and given.held is None:
        raise Refused("a host's read is handed what the key holder holds of the fleet's secrets")
    for block in unfilled:
        assert given.held is not None
        status_inputs.filled(block, given.held)
    pool = config.get("pool")
    if isinstance(pool, dict) and given.held is not None:
        pool["vault_keys"] = sorted(given.filed)


def digests(client: Any, pool: Mapping[str, Any], own: Iterable[str], given: Handed) -> dict[str, str]:
    """The digest each VM of the host's pool, and each with settings of its own, converges to now, from the host's
    values the job handed (as status_inputs' _desired takes them) and, where sudo asks, the password's keyed digest:
    none where no values, or no digest where sudo asks, were handed, or the code's version cannot be read; a name whose
    digest cannot be worked out, or a pool the API did not list, left out."""
    from claude_vm.guest import desired

    values = given.values
    if values is None or (desired.asks(values) and given.keyed is None):
        return {}
    return worked({*own, *_members(client, str(pool["pool"]))}, values, given.keyed)


def worked(
    names: Collection[str], values: Mapping[str, overrides.Value], keyed: str | None, taken: bool = False
) -> dict[str, str]:
    """digests' of names, from values and keyed, the password's digest; taken, as VMs the controller took."""
    from claude_vm.guest import desired

    try:
        version = desired.version()
    except OSError:
        return {}
    found: dict[str, str] = {}
    for name in sorted(names):
        try:
            chosen = desired.Choices(name, (keyed or "") if desired.asks(values) else "")
            found[name] = desired.digest(values, chosen, version, taken=taken)
        except (ValueError, OSError):
            continue
    return found


def _members(client: Any, pool: str) -> set[str]:
    """The names of pool's VMs, as the client lists them (left open: the run closes it); none where it cannot."""
    from claude_vm.pve.client import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    try:
        listed = client.pool(pool)
    except (ProxmoxError, TransportError, OSError, ValueError):
        return set()
    return {member.name for member in listed.members if member.type == "qemu" and member.name}


def readers(config: dict[str, Any], home: str, known: str = "") -> None:
    """Every reach of config made the read job's: the VMs' as the reader's account to the installed helper's held probe,
    each host key checked in known, the job's file of those the key holder files, where given, and said as its (card
    L66), the listed machines' to their account's gate, no password, no key file, the job's own control folder, no ssh
    configuration but the job's and no alias judged, since aliases are each computer's (review 684's D3, D4); the
    listed machines' host keys checked in known too, and one it lacks said as the controller's (card L46s, D2)."""
    from claude_vm import checks
    from claude_vm.guest import reader

    control = os.path.join(home, CONTROL)
    pool = config.get("pool")
    if known and isinstance(pool, dict):
        pool["known_hosts"] = known
    fleet = config.get("fleet")
    if isinstance(fleet, dict):
        fleet["ssh_config"] = False
        fleet["settings"] = {**fleet.get("settings", {}), KEY_HOLDER: True}

    def made(how: Mapping[str, Any], gate: bool) -> dict[str, Any]:
        own = {"reader": "gate" if gate else "installed", "key": "", "become": False, "control_dir": control}
        own |= {"known_hosts": known} if known else {}
        args = str(how["ssh_args"])
        if known and gate:
            kept, job = (f"UserKnownHostsFile={checks.vm_ssh_word(each)}" for each in (how.get("known_hosts"), known))
            args = args.replace(kept, job) if kept in args else f"-o {job} {args}"
        return {
            **how,
            **own,
            **({} if gate else {"user": reader.ACCOUNT}),
            "ssh_args": f"{NO_CONFIG} {args}",
        }

    config["reach"] = made(config["reach"], gate=False)
    for one in config["per_vm"].values():
        one["reach"] = made(one["reach"], gate=False)
    listed = config["listed"]
    listed["own"] = True
    if known:
        listed["known_hosts"] = known
    for one in listed["machines"]:
        one["reach"] = made(one["reach"], gate=True)


def refused(sentence: str) -> dict[str, object]:
    """A host's settings the service could not work out, handed to its read in their place: its sentence, which the
    child refuses the host with, said as the host's one line."""
    return {UNWORKED: sentence}


def _given(text: bytes) -> tuple[dict[str, Any], Secret | None]:
    try:
        found = json.loads(text) if len(text) <= STDIN_MOST else None
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict) or not isinstance(found.get(OPTS), dict):
        raise Refused("standard input holds no one host's settings")
    said = found.pop(TOKEN, None)
    if said is not None and not isinstance(said, str):
        raise Refused("the token is text")
    return found, None if said is None else Secret(said)


def _pool(given: dict[str, Any], secret: Secret | None, handed: Handed | None = None) -> Any:
    from claude_vm.cli import status_pool
    from claude_vm.fleet import record
    from claude_vm.pve import pin, template
    from claude_vm.pve.client import Proxmox, Token

    listed = status_pool.Listed(given.pop("listed"))
    pool = given.pop("pool", None)
    if pool is None:
        return status_pool.Hostless(listed)
    if secret is None:
        raise Refused("a host's read is handed its token")
    api = pool["client"]
    kept = pin.kept(api["anchor"], api["fingerprint"], api["ca_file"])
    pool["client"] = Proxmox(api["url"], kept, Token(api["token_id"], secret), api["proxy"])
    pool["base"] = template.Base.of(pool["base"], pool=pool["pool"], host_flag=pool["host_flag"])
    pool["fleet"] = None if pool["fleet"] is None else record.handed(pool["fleet"])
    pool["vault_keys"] = frozenset(pool["vault_keys"])
    pool["own"] = True
    unjoined: dict[str, str] = {}
    told = handed or Handed()
    pool["taken"] = frozenset(told.taken)
    if pool["desired"] is None:
        pool["desired"] = digests(pool["client"], pool, given.get("per_vm", {}), told)
        if pool["desired"] and told.values is not None:
            unjoined = worked(pool["desired"], status_inputs.unjoined(told.values), told.keyed)
    digests_of = {str(name): str(digest) for name, digest in dict(pool["desired"]).items()}
    pool["desired"] = known(digests_of, unjoined, told)
    return status_pool.Pool(pool, listed)


def known(
    digests: Mapping[str, str], unjoined: Mapping[str, str] = MappingProxyType({}), told: Handed | None = None
) -> Callable[..., str]:
    """The digest each VM digests names converges to now, unjoined's for one whose record keeps vpn=none (joins false),
    and for one the controller took (taken) told's values', as its configure there records it; ValueError for any
    other, whose change status says is not known."""
    from claude_vm.guest import desired as guest

    def desired(name: str, joins: bool = True, taken: bool = False) -> str:
        held = digests if joins else unjoined
        if taken and told is not None and told.values is not None:
            if guest.asks(told.values) and told.keyed is None:
                raise ValueError("sudo asks for a password whose digest was not handed")
            held = worked([name], told.values if joins else status_inputs.unjoined(told.values), told.keyed, True)
        if name not in held:
            raise ValueError(f"no digest was worked out for {name}")
        return held[name]

    return desired


def own_hop(
    config: dict[str, Any], opts: status_inputs.Opts, control: str, refused: str = "", key: str = "", known: str = ""
) -> None:
    """config's hop made the read job's, where its host's VMs may be reached through it (vm_ssh_route host or auto) and
    the run reads them: its socket in control, its host's key checked in known alone, the job's file of the host keys
    the settings carry (HOST_KEYS, card L46d's), no ssh configuration, and the hop's key alone; else taken out, as where
    control, key, known or a host key is missing and auto settles direct (route_rule); else Refused (NO_CONTROL)."""
    from claude_vm import route
    from claude_vm.status import inputs, model

    hop = config.pop("hop", None) or {}
    setting = str((config.get("fleet") or {}).get("route") or "auto")
    if not hop or setting == "direct" or not model.status_needs_ssh(inputs.sections(opts.only)):
        return
    name = str(hop.get("name") or "the Proxmox host")
    if not control or not hop.get(HOST_KEYS) or not known or not key:
        if setting == "auto" and route.route_rule(setting, route.resolved(hop.get("host"))) == "direct":
            return
        why = refused or (
            "no control folder was given"
            if not control
            else "it holds no key for the hop"
            if not key
            else "no host key of its hop is kept on the controller"
        )
        flag = str((config.get("pool") or {}).get("host_flag") or "")
        command = said("{status}", {"status": Line("status", {}, host_flag=flag)})
        raise Refused(NO_CONTROL.format(host=name, route=setting, why=why), command)
    kept = {each: value for each, value in hop.items() if each != HOST_KEYS}
    config["hop"] = {**kept, "key": key, "control_dir": control, "known_hosts": known}


def main(stdin: Any = None, environ: Mapping[str, str] = os.environ) -> int:
    """The child: undumpable first, then its one document read whole, the engine run with --emit; REFUSED, said in one
    JSON line of SAID's (with COMMAND's) and on standard error, where the document is not one or its host is not read
    (own_hop)."""
    from claude_vm.fleet import vaultkey
    from claude_vm.status.engine import run

    try:
        vaultkey.undumpable()
        given, secret = _given((stdin or sys.stdin.buffer).read(STDIN_MOST + 1))
        if UNWORKED in given:
            raise Refused(f"not read: {given[UNWORKED]}")
        opts = _opts(given.pop(OPTS))
        control, refused = str(given.pop(JOB_CONTROL, "") or ""), str(given.pop(JOB_CONTROL_REFUSED, "") or "")
        readers(given, environ.get("HOME", "/nonexistent"), str(given.pop(JOB_KNOWN, "") or ""))
        owned(given, given.pop(JOB_OWN, None))
        key, known = (str(given.pop(each, "") or "") for each in (JOB_HOP_KEY, JOB_HOPS))
        own_hop(given, opts, control, refused, key, known)
        held = handed(given)
        filled(given, held)
        reader = _pool(given, secret, held)
    except (Refused, vaultkey.Failed, KeyError, TypeError, ValueError) as error:
        print(json.dumps({SAID: str(error), COMMAND: getattr(error, "command", "")}), flush=True)
        print(f"{MAIN}: {error}", file=sys.stderr)
        return REFUSED
    config = {**given, "password": lambda _machine="": ""}
    client = getattr(reader, "client", None)
    if client is None:
        return run(opts, loader=lambda _opts, _say=None: config, reader=reader, program=status_inputs.PROGRAM)
    with client:
        return run(opts, loader=lambda _opts, _say=None: config, reader=reader, program=status_inputs.PROGRAM)


def opts(cache: str, only: str = "", names: str = "") -> dict[str, str]:
    """The child's options as its document carries them: the run's sections, VMs and the folder apt's answers are kept
    in."""
    return {"names": names, "only": only, "cache": cache}


def _opts(given: Mapping[str, object]) -> status_inputs.Opts:
    words = {name: given.get(name, "") for name in ("names", "only", "cache")}
    if set(given) - set(words) or not all(isinstance(word, str) for word in words.values()):
        raise Refused("its options are the run's names, only and cache, each text")
    return status_inputs.Opts(
        names=str(words["names"]), only=str(words["only"]), cache=str(words["cache"]), emit=True, json=True
    )


if __name__ == "__main__":
    sys.exit(main())
