"""The read job's child (cards L14, L14a, X32): one host's settings, or the listed machines', that host's audit token
and the job's control folder, read as one JSON document from standard input once the process is undumpable; then the
status engine with --emit, each machine reached by the read job's key (guest/reader.py), through the host where its VMs
are reached through it, by the job's own hop. No file of the fleet's is read here (§16.11).
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping
from typing import Any, Final

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, overrides, paths, sealed
from claude_vm.hosts import model
from claude_vm.schema.printer import said
from claude_vm.schema.words import Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.vendors import proxy

MAIN: Final = "claude_vm.cli.status_given"
TOKEN: Final = "token"
OPTS: Final = "opts"
CONTROL: Final = "cp"
JOB_CONTROL: Final = "control"
JOB_CONTROL_REFUSED: Final = "control_refused"
NO_CONFIG: Final = "-F none"
BASE: Final = ("proxmox_template_vmid", "proxmox_template_name", "proxmox_node", "proxmox_template_rebuild")
STDIN_MOST: Final = 1 << 22
REFUSED: Final = 3
SAID: Final = "refused"
COMMAND: Final = "command"
NO_CONTROL: Final = (
    "not read: {host}'s VMs may be reached through it (vm_ssh_route: {route}), and the read job has no control folder"
    " for the hop: {why}"
)


class Refused(Exception):
    """What the child does not take, in one sentence, with the command that reads it instead where there is one."""

    def __init__(self, text: str, command: str = "") -> None:
        super().__init__(text)
        self.command = command


def settings(fleet: paths.Home, host: str, *, environ: Mapping[str, str], key: Secret) -> dict[str, object]:
    """host's settings as a read job's arguments carry them, LISTED's the listed machines': status_inputs.load's dict
    (hostless's) as data, no secret and no function in it, desired worked out here for each VM of the host's pool and
    each with settings of its own; a name it could not list, or whose digest cannot be worked out, is left out."""
    opts = status_inputs.Opts(emit=True, json=True)
    if host == status_inputs.LISTED:
        config = status_inputs.hostless(fleet, opts, environ=environ)
        config.pop("password")
        listed = config.pop("listed")
        assert isinstance(listed, dict)
        config["listed"] = {**listed, "home": None}
        return config
    config = status_inputs.load(fleet, host, opts, environ=environ, key=key)
    config.pop("password")
    nothing_listed: dict[str, object] = {"home": None, "known_hosts": "", "machines": [], "refused": ""}
    config["listed"] = nothing_listed
    pool, per_vm = config.pop("pool"), config["per_vm"]
    assert isinstance(pool, dict) and isinstance(per_vm, dict)
    known = paths.user_home(environ) / runner.PERSONS_KNOWN_HOSTS[0].relative_to("~")
    hop = config["hop"]
    assert isinstance(hop, dict)
    config["hop"] = {**hop, "known_hosts": str(known)}
    reached = hosts.reach(hosts.Layout(fleet, environ), model.Request(host=host, names=(), read_only=True))
    fields = reached.fields
    value = {name: one.value for name, one in overrides.resolve(fleet, host, {}, environ=environ).items()}
    at = f"[{fields.address}]" if ":" in fields.address else fields.address
    url = f"https://{at}:{fields.api_port}"
    record = pool["fleet"]
    desired = pool["desired"]
    digests: dict[str, str] = {}
    for name in sorted({*per_vm, *_members(pool["client"], str(pool["pool"]))}):
        try:
            digests[name] = desired(name)
        except (ValueError, OSError):
            continue
    pool.update(
        client={
            "url": url,
            "anchor": reached.anchor,
            "fingerprint": fields.fingerprint if reached.anchor is not None else "",
            "ca_file": value["tls_ca_file"] or None,
            "token_id": f"{fields.token_user}!{fields.token_id}",
            "proxy": proxy.choose(str(value["network_proxy"]), environ, url),
        },
        base={name: value[name] for name in BASE},
        fleet=None if record is None else {"format": record.format, "fleet": record.fleet, "stores": {**record.stores}},
        vault_keys=sorted(pool["vault_keys"]),
        desired=digests,
    )
    config["pool"] = pool
    return config


def _members(client: Any, pool: str) -> set[str]:
    from claude_vm.pve.client import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    try:
        with client:
            listed = client.pool(pool)
    except (ProxmoxError, TransportError, OSError, ValueError):
        return set()
    return {member.name for member in listed.members if member.type == "qemu" and member.name}


def token(fleet: paths.Home, host: str, key: Secret) -> Secret:
    """host's token's secret from the vault key opens: what the key holder keeps as the host's audit token."""
    found = status_inputs._secrets(sealed.read(fleet, key) or {})
    secret = found.get(("token", host))
    if secret is None:
        raise Refused(f"the vault holds no token for {host}")
    return secret


def readers(config: dict[str, Any], home: str) -> None:
    """Every reach of config made the read job's: the VMs' as the reader's account to the installed helper's held probe,
    the listed machines' to their account's gate, no password, no key file, the job's own control folder and no ssh
    configuration but the job's."""
    from claude_vm.guest import reader

    control = os.path.join(home, CONTROL)

    def made(how: Mapping[str, Any], gate: bool) -> dict[str, Any]:
        own = {"reader": "gate" if gate else "installed", "key": "", "become": False, "control_dir": control}
        return {
            **how,
            **own,
            **({} if gate else {"user": reader.ACCOUNT}),
            "ssh_args": f"{NO_CONFIG} {how['ssh_args']}",
        }

    config["reach"] = made(config["reach"], gate=False)
    for one in config["per_vm"].values():
        one["reach"] = made(one["reach"], gate=False)
    for one in config["listed"]["machines"]:
        one["reach"] = made(one["reach"], gate=True)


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


def _pool(given: dict[str, Any], secret: Secret | None) -> Any:
    from claude_vm.cli import status_pool
    from claude_vm.fleet.record import FleetRecord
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
    pool["fleet"] = None if pool["fleet"] is None else FleetRecord(**pool["fleet"])
    pool["vault_keys"] = frozenset(pool["vault_keys"])
    pool["desired"] = known({str(name): str(digest) for name, digest in dict(pool["desired"]).items()})
    return status_pool.Pool(pool, listed)


def known(digests: Mapping[str, str]) -> Callable[[str], str]:
    """The digest each VM digests names converges to now; ValueError for any other, whose change status says is not
    known."""

    def desired(name: str) -> str:
        if name not in digests:
            raise ValueError(f"no digest was worked out for {name}")
        return digests[name]

    return desired


def own_hop(config: dict[str, Any], opts: status_inputs.Opts, control: str, refused: str = "") -> None:
    """config's hop made the read job's, where its host's VMs may be reached through it (vm_ssh_route host or auto) and
    the run reads them: its socket in control, the job's control folder, the host's key checked in its known-hosts file
    alone, no ssh configuration, no key file (the job's agent's); else taken out. Refused in one line (NO_CONTROL),
    refused its why, where control is "" or no known-hosts file is named."""
    from claude_vm.status import inputs, model

    hop = config.pop("hop", None) or {}
    setting = str((config.get("fleet") or {}).get("route") or "auto")
    if not hop or setting == "direct" or not model.status_needs_ssh(inputs.sections(opts.only)):
        return
    name = str(hop.get("name") or "the Proxmox host")
    if not control or not hop.get("known_hosts"):
        why = refused or ("the job gave none" if not control else "its settings name no known-hosts file for it")
        flag = str((config.get("pool") or {}).get("host_flag") or "")
        command = said("{status}", {"status": Line("status", {}, host_flag=flag)})
        raise Refused(NO_CONTROL.format(host=name, route=setting, why=why), command)
    config["hop"] = {**hop, "key": "", "control_dir": control, "known_hosts": str(hop["known_hosts"])}


def main(stdin: Any = None, environ: Mapping[str, str] = os.environ) -> int:
    """The child: undumpable first, then its one document read whole, the engine run with --emit; REFUSED, said in one
    JSON line of SAID's (with COMMAND's) and on standard error, where the document is not one or its host is not read
    (own_hop)."""
    from claude_vm.fleet import vaultkey
    from claude_vm.status.engine import run

    try:
        vaultkey.undumpable()
        given, secret = _given((stdin or sys.stdin.buffer).read(STDIN_MOST + 1))
        opts = _opts(given.pop(OPTS))
        control, refused = str(given.pop(JOB_CONTROL, "") or ""), str(given.pop(JOB_CONTROL_REFUSED, "") or "")
        readers(given, environ.get("HOME", "/nonexistent"))
        own_hop(given, opts, control, refused)
        reader = _pool(given, secret)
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
