"""The fleet's layer a job is handed (docs/architecture/engine/11-control.md §16.11): the fleet's settings.yml with the
rows the controller keeps over it and each host's settings.yml beside it, no value that may be a secret in it; the
controller's own rows a job reads beside it; and a job's settings worked out from both as a computer's are."""

from __future__ import annotations

import json
import os
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names

if TYPE_CHECKING:
    from claude_vm.fleet import overrides, paths

INPUT: Final = "layer"
OWN: Final = "controller"
ROWS: Final = ("network_proxy", "tls_ca_file")
MOST: Final = 1 << 18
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


def own(home: paths.Home | None, environ: Mapping[str, str] = os.environ) -> dict[str, object]:
    """The controller's own values of ROWS, this computer's rows a job reads beside the layer, from the client.yml at
    home (none: none); Unread where it cannot be read."""
    from claude_vm.fleet import overrides, registry

    if home is None:
        return {}
    try:
        client = overrides.read(home, None, environ=environ).client.settings
    except (overrides.Refused, OSError) as error:
        raise Unread(f"the controller's own settings cannot be read ({error})") from None
    return {name: registry.plain(client[name]) for name in ROWS if name in client}


def text(layer: Mapping[str, object]) -> str:
    """layer as the JSON a job's inputs hold it."""
    return json.dumps(layer, sort_keys=True, separators=(",", ":"), allow_nan=False)


def layers(
    layer: Mapping[str, Any],
    host: str | None,
    environ: Mapping[str, str] = os.environ,
    controller: Mapping[str, Any] | None = None,
) -> overrides.Layers:
    """The three layers a run against host reads (overrides.Layers), from layer, its client.yml controller's ROWS alone
    (own's), every other row of this computer's at its default; Unread where either is not what of_ and own make, or
    layer holds host's settings unread."""
    from claude_vm.fleet import overrides

    rows = {name: value for name, value in (controller or {}).items() if name in ROWS}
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
) -> dict[str, overrides.Value]:
    """Every row's value for a run against host (and machine) from layer and controller's ROWS, as overrides.resolve
    gives it."""
    from claude_vm.fleet import overrides, paths

    home = paths.held(names.SERVICE_STATE)
    try:
        given = layers(layer, host, environ, controller)
        return overrides.resolve(home, host, {}, machine=machine, environ=environ, layers=given)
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
