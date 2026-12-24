"""The fleet's layer a job is handed (docs/architecture/engine/11-control.md §16.11): the fleet's settings.yml with the
rows the controller keeps over it and each host's settings.yml beside it, no value that may be a secret in it; the
controller's own rows a job reads beside it; the fleet's record and each host's host.yml and anchor, which a job opens a
host from (files); and a job's settings worked out from both as a computer's are."""

from __future__ import annotations

import json
import os
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names

if TYPE_CHECKING:
    from claude_vm.fleet import hosts, overrides, paths

INPUT: Final = "layer"
OWN: Final = "controller"
FILES: Final = "fleet_files"
FOLDER: Final = "fleet_folder"
UNFOLDED: Final = "fleet_unfolded"
RECORD: Final = "record"
FIELDS: Final = "fields"
ANCHOR: Final = "anchor"
LISTED: Final = "listed"
UNLISTED: Final = "unlisted"
ALIASES: Final = "aliases"
TAKEN: Final = "taken"
# §16.11
VMS: Final = "vms"
SELF: Final = "self"
HOP_KEYS: Final = "hop_keys"
OPTIONS: Final = "vm_ssh_options"
AGENT_OPTION: Final = "IdentityAgent"
ROWS: Final = ("network_proxy", "tls_ca_file", OPTIONS)
HOSTED_ROWS: Final = ("vm_ssh_route",)
MACHINE_ROWS: Final = (OPTIONS,)
MOST: Final = 1 << 18
EACH_MOST: Final = 1 << 16
FLEET: Final = "fleet"
MACHINES: Final = "machines"
HOSTS: Final = "hosts"
NAMED: Final = Path("the controller's fleet")


class Unread(Exception):
    """A layer that cannot be read or handed, said in one sentence."""


def of(
    home: paths.Home | None,
    kept: Mapping[str, object],
    environ: Mapping[str, str] = os.environ,
    hosts: Collection[str] | None = None,
) -> dict[str, Any]:
    """The layer of the fleet at home (none: kept alone), kept read over its settings.yml, each of kept its row refuses
    left out, each host's (of hosts alone where given) None where its settings.yml cannot be read; Unread where the
    fleet's cannot be, or the layer is past MOST as JSON."""
    from claude_vm.fleet import hosts as layout
    from claude_vm.fleet import overrides

    fleet: Mapping[str, object] = {}
    machines: Mapping[str, Mapping[str, object]] = {}
    own: dict[str, Mapping[str, object] | None] = {}
    try:
        if home is not None:
            files = overrides.read(home, None, environ=environ).fleet
            fleet, machines = files.settings, files.machines
            own = _hosts(home, environ, hosts)
    except (overrides.Refused, layout.Refused, OSError) as error:
        raise Unread(f"the fleet's settings cannot be read ({error})") from None
    layer = {
        FLEET: _plain({**fleet, **_taken(kept, environ)}),
        MACHINES: {key: _plain(values) for key, values in machines.items()},
        HOSTS: own,
    }
    try:
        size = len(text(layer))
    except (TypeError, ValueError) as error:
        raise Unread(f"the fleet's settings cannot be handed as JSON ({error})") from None
    if size > MOST:
        raise Unread(f"the fleet's settings are past {MOST} bytes, more than a job is handed")
    return layer


def _hosts(
    home: paths.Home, environ: Mapping[str, str], only: Collection[str] | None
) -> dict[str, Mapping[str, object] | None]:
    """Each host's settings.yml at home (of only where given) by its folder's name, a folder no host's name left out."""
    from claude_vm.fleet import hosts
    from claude_vm.hosts import model

    folders = [name for name in hosts.Layout(home, environ).folders() if not model.name_refusal(name)]
    return {host: _host(home, host, environ) for host in folders if only is None or host in only}


def _host(home: paths.Home, host: str, environ: Mapping[str, str]) -> dict[str, object] | None:
    from claude_vm.fleet import overrides

    path = overrides.files(home, host)[1]
    try:
        raw = overrides.literals(path)[0] if path is not None else {}
        return _plain(overrides.mapped(path or NAMED, raw, overrides.HOST, environ).settings)
    except (overrides.Refused, OSError):
        return None


def files(
    home: paths.Home | None,
    environ: Mapping[str, str] = os.environ,
    vms: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """The fleet's files a job opens a host from (card L46k), none a secret: its record (fleet.json, None where none or
    unread), each host's host.yml with its anchor's certificates and its hop's key lines (HOP_KEYS, L59b), by folder, a
    host unread None; machines.yml's text (LISTED, "" for none; UNLISTED why it or the SSH config is unread, each held
    to EACH_MOST), the managed SSH config's (ALIASES), the VMs taken (TAKEN), L46q and L58, the control VM's own ID
    (SELF), the names vms gives of each host's VMs (VMS, L46r); nothing at no home. Unread past MOST, TAKEN no text."""
    from claude_vm.fleet import hosts as layout
    from claude_vm.fleet import record, taken
    from claude_vm.hosts import model

    found: dict[str, Any] = {RECORD: None, HOSTS: {}, LISTED: "", UNLISTED: "", ALIASES: "", TAKEN: [], SELF: ""}
    found[VMS] = dict[str, list[str]]()
    if home is None:
        return found
    found[SELF] = record.own_id(home)
    try:
        kept = record.read(home)
        found[RECORD] = None if kept is None else record.text(kept)
    except (record.Refused, OSError):
        found[RECORD] = None
    held = layout.Layout(home, environ)
    try:
        folders = held.folders()
    except (layout.Refused, OSError):
        folders = list[str]()
    found[HOSTS] = {name: _fields(home, held, name) for name in folders if not model.name_refusal(name)}
    found[VMS] = {name: sorted(set(vms[name])) for name in found[HOSTS] if vms is not None and name in vms}
    found[LISTED], found[UNLISTED] = _listed(home)
    found[ALIASES], unaliased = _aliases(held)
    found[UNLISTED] = found[UNLISTED] or unaliased
    try:
        found[TAKEN] = sorted(taken.read(home))
    except OSError:
        found[TAKEN] = list[str]()
    except ValueError as error:
        raise Unread(f"the VMs taken cannot be read ({error})") from None
    try:
        size = len(text(found))
    except (TypeError, ValueError) as error:
        raise Unread(f"the fleet's hosts' files cannot be handed as JSON ({error})") from None
    if size > MOST:
        raise Unread(f"the fleet's hosts' files are past {MOST} bytes, more than a job is handed")
    return found


def folder(home: paths.Home | None) -> dict[str, str]:
    """The fleet's folder as the controller holds it, each file's text by the member name its export carries it under
    (fleet/export.py's folder, card L78); none at no home. Unread where it cannot be read whole, a file is no UTF-8
    text or holds a value with a secret's shape (§16.11, review 714's M3), or it is past MOST as JSON."""
    from claude_vm.fleet import export

    if home is None:
        return {}
    try:
        found = {name: data.decode("utf-8") for name, data in export.folder(home).items()}
    except export.Refused as refused:
        raise Unread(f"the fleet's folder cannot be read ({str(refused).removeprefix('error: ')})") from None
    except UnicodeDecodeError:
        raise Unread("the fleet's folder holds a file that is no UTF-8 text") from None
    for name, data in sorted(found.items()):
        shaped = _shaped(name, data)
        if shaped is not None:
            where = f", in its setting {shaped}" if shaped else ""
            said = f"the fleet's folder's {name} holds a value with a secret's shape{where}, which no job is handed"
            raise Unread(said)
    if len(text(found)) > MOST:
        raise Unread(f"the fleet's folder is past {MOST} bytes, more than a job is handed")
    return found


def _listed(home: paths.Home) -> tuple[str, str]:
    """home's machines.yml's text as its reader reads it ("" where it is not there) and "", or "" and why it cannot be
    read: past EACH_MOST, or the reader's sentence, which names the controller's file (machines.load, held to the
    file's shape here; review 676's L3)."""
    from claude_vm.fleet import machines, overrides, paths

    path = paths.fleet_dir(home) / machines.FILE
    try:
        text = overrides.text_of(path, machines.WHAT)
        if len(text.encode("utf-8")) > EACH_MOST:
            return "", f"{path} holds more than a job is handed ({EACH_MOST} bytes at most): the machines are not known"
        if text:
            machines.load(home, vms=())
    except (overrides.Refused, machines.Refused) as error:
        return "", str(error)
    except OSError as error:
        return "", f"{path} cannot be read ({error.strerror or error}): the machines are not known"
    return text, ""


def _aliases(held: hosts.Layout) -> tuple[str, str]:
    """The managed SSH config's text as Layout.origins reads it ("" where the aliases are off, it is not there or it
    cannot be read) and "", or "" and why a job is handed none: it holds more than EACH_MOST bytes (review 676's L4),
    which refuses a deploy alone."""
    from claude_vm.fleet import hosts as layout

    try:
        path = held.alias_file()
        if not path:
            return "", ""
        with path.open("rb") as file:
            data = file.read(EACH_MOST + 1)
        if len(data) > EACH_MOST:
            whole = f"{path} holds more than a job is handed ({EACH_MOST} bytes at most)"
            return "", f"{whole}: which host each VM is on is not known"
        return data.decode("utf-8"), ""
    except (layout.Refused, OSError, UnicodeDecodeError):
        return "", ""


def _fields(home: paths.Home, held: hosts.Layout, name: str) -> dict[str, object] | None:
    """name's host.yml as held reads it, its fields as the file holds them, its anchor, and its hop's key lines home
    keeps; None where either of the first cannot be read."""
    from claude_vm.fleet import hopkeys, overrides
    from claude_vm.fleet import hosts as layout

    try:
        fields = held.fields(name)
        anchor = held.anchor(name, fields)
        raw = overrides.literals(held.hosts_dir / name / layout.HOST_FILE, layout.HOST_FIELDS)[0]
    except (layout.Refused, overrides.Refused, OSError):
        return None
    hops = list(hopkeys.read(home, name))
    return {FIELDS: {str(key): value for key, value in raw.items()}, ANCHOR: anchor, HOP_KEYS: hops}


def own(home: paths.Home | None, environ: Mapping[str, str] = os.environ) -> dict[str, object]:
    """The controller's own values of ROWS, this computer's rows a job reads beside the layer, of HOSTED_ROWS for each
    host its client.yml's hosts names them for (HOSTS) and of MACHINE_ROWS for each machine its machines names them
    for (MACHINES), from the client.yml at home (none: none), OPTIONS unsigned (cards L59b, review 695's L5); Unread
    where it cannot be read."""
    from claude_vm.fleet import overrides

    if home is None:
        return {}
    try:
        client = overrides.read(home, None, environ=environ).client
    except (overrides.Refused, OSError) as error:
        raise Unread(f"the controller's own settings cannot be read ({error})") from None
    found: dict[str, object] = _rows(client.settings, ROWS)
    for key, rows, kept in ((HOSTS, HOSTED_ROWS, client.hosts), (MACHINES, MACHINE_ROWS, client.machines)):
        held = {name: each for name, values in kept.items() if (each := _rows(values, rows))}
        found.update({key: held} if held else {})
    return found


def unsigned[Value](options: Mapping[str, Value]) -> dict[str, Value]:
    """options, vm_ssh_options' value, with no AGENT_OPTION: a machine at a controller signs through the job's relay
    alone (§16.11)."""
    return {str(name): value for name, value in options.items() if str(name).lower() != AGENT_OPTION.lower()}


def _rows(values: Mapping[str, object], rows: Collection[str]) -> dict[str, object]:
    """Each of rows values holds, plain, OPTIONS unsigned."""
    from claude_vm.fleet import registry

    found = {name: registry.plain(values[name]) for name in rows if name in values}
    given = found.get(OPTIONS)
    return {**found, OPTIONS: unsigned(given)} if isinstance(given, Mapping) else found


def text(layer: Mapping[str, object]) -> str:
    """layer as the JSON a job's inputs hold it."""
    return json.dumps(layer, sort_keys=True, separators=(",", ":"), allow_nan=False)


def layers(
    layer: Mapping[str, Any],
    host: str | None,
    environ: Mapping[str, str] = os.environ,
    controller: Mapping[str, Any] | None = None,
) -> overrides.Layers:
    """The three layers a run against host reads (overrides.Layers), from layer, its client.yml controller's ROWS,
    HOSTED_ROWS and MACHINE_ROWS alone (own's), every other row of this computer's at its default; Unread where either
    is not what of_ and own make, or layer holds host's settings unread."""
    from claude_vm.fleet import overrides

    kept = controller or {}
    rows: dict[str, object] = _rows(kept, ROWS)
    for key, named in ((HOSTS, HOSTED_ROWS), (MACHINES, MACHINE_ROWS)):
        given = kept.get(key)
        if isinstance(given, Mapping):
            rows[key] = {str(name): _rows(each, named) for name, each in given.items() if isinstance(each, Mapping)}
    try:
        given = None if host is None else layer[HOSTS].get(host, {})
        if host is not None and given is None:
            raise Unread(f"the settings of host {host} cannot be read")
        fleet = _file(NAMED, {**layer[FLEET], MACHINES: layer[MACHINES]}, overrides.FLEET, environ)
        own = None if host is None else _file(NAMED / host, given or {}, overrides.HOST, environ)
        return overrides.Layers(fleet, own, _file(NAMED / "client", rows, overrides.CLIENT, environ))
    except (overrides.Refused, KeyError, TypeError, AttributeError, ValueError) as error:
        raise Unread(f"the fleet's settings a job was handed cannot be read ({error})") from None


def resolved(
    layer: Mapping[str, Any],
    host: str | None,
    machine: str | None = None,
    environ: Mapping[str, str] = os.environ,
    controller: Mapping[str, Any] | None = None,
    run: Mapping[str, object] | None = None,
) -> dict[str, overrides.Value]:
    """Every row's value for a run against host (and machine) from layer and controller's ROWS, and the run's own
    values (run: overrides.run_values', its --set words) over them, as overrides.resolve gives it."""
    from claude_vm.fleet import overrides, paths

    home = paths.held(names.SERVICE_STATE)
    try:
        given = layers(layer, host, environ, controller)
        return overrides.resolve(home, host, dict(run or {}), machine=machine, environ=environ, layers=given)
    except (overrides.Refused, ValueError) as error:
        raise Unread(f"the fleet's settings a job was handed cannot be worked out ({error})") from None


def _file(path: Path, values: Mapping[str, object], kind: str, environ: Mapping[str, str]) -> overrides.File:
    from claude_vm.fleet import overrides

    return overrides.mapped(path, dict(values), kind, environ)


def _taken(kept: Mapping[str, object], environ: Mapping[str, str]) -> dict[str, object]:
    """Each of kept as its row takes it in the fleet's file; one it refuses left out."""
    from claude_vm.fleet import overrides

    taken: dict[str, object] = {}
    for name, value in kept.items():
        try:
            taken.update(_file(NAMED, {name: value}, overrides.FLEET, environ).settings)
        except (overrides.Refused, TypeError, ValueError):
            continue
    return taken


def _shaped(name: str, text: str) -> str | None:
    """None where text, the folder's file name, holds no secret's shape (§16.11); else the setting that holds one
    where name is a settings.yml whose rows read, "" otherwise."""
    from claude_vm.control.service import settings
    from claude_vm.fleet import overrides

    if not settings.secret([text]) and not name.endswith(overrides.SETTINGS):
        return None
    try:
        rows = overrides.literals(Path(name), text=text)[0] if name.endswith(overrides.SETTINGS) else {}
    except overrides.Refused:
        rows = dict[object, object]()
    for key, value in rows.items():
        if settings.secret(overrides.strings({key: value})):
            return "" if settings.secret([str(key)]) else str(key)[:100]
    return "" if settings.secret([text]) else None


def _plain(values: Mapping[str, object]) -> dict[str, object]:
    """values but a row that may hold a secret and a value with a secret's shape (§16.11)."""
    from claude_vm.control.service import settings
    from claude_vm.fleet import overrides, registry

    kept: dict[str, object] = {}
    for name, value in values.items():
        try:
            secret = registry.row(name).secret
        except KeyError:
            secret = False
        if not secret and not settings.secret(overrides.strings(value)):
            kept[name] = registry.plain(value)
    return kept
