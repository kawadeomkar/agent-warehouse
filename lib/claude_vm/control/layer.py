"""The fleet's layer a job is handed (docs/architecture/engine/11-control.md §16.11): the fleet's settings.yml with the
rows the controller keeps over it and each host's settings.yml beside it, no value that may be a secret in it; and a
job's settings worked out from it as a computer works them out from its files."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names

if TYPE_CHECKING:
    from claude_vm.fleet import overrides, paths

INPUT: Final = "layer"
MOST: Final = 1 << 18
FLEET: Final = "fleet"
MACHINES: Final = "machines"
HOSTS: Final = "hosts"
NAMED: Final = Path("the controller's fleet")


class Unread(Exception):
    """A layer that cannot be read or handed, said in one sentence."""


def of(home: paths.Home | None, kept: Mapping[str, object], environ: Mapping[str, str] = os.environ) -> dict[str, Any]:
    """The layer of the fleet at home (none: kept alone), kept read over its settings.yml, each of kept its row refuses
    left out, a host whose settings.yml cannot be read None; Unread where the fleet's cannot be, or the layer is past
    MOST as JSON."""
    from claude_vm.fleet import hosts, overrides

    fleet: Mapping[str, object] = {}
    machines: Mapping[str, Mapping[str, object]] = {}
    own: dict[str, Mapping[str, object] | None] = {}
    try:
        if home is not None:
            files = overrides.read(home, None, environ=environ).fleet
            fleet, machines = files.settings, files.machines
            own = _hosts(home, environ)
    except (overrides.Refused, hosts.Refused, OSError) as error:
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


def _hosts(home: paths.Home, environ: Mapping[str, str]) -> dict[str, Mapping[str, object] | None]:
    """Each host's settings.yml at home by its folder's name, a folder no host's name left out."""
    from claude_vm.fleet import hosts
    from claude_vm.hosts import model

    folders = [name for name in hosts.Layout(home, environ).folders() if not model.name_refusal(name)]
    return {host: _own(home, host, environ) for host in folders}


def _own(home: paths.Home, host: str, environ: Mapping[str, str]) -> dict[str, object] | None:
    from claude_vm.fleet import overrides

    try:
        found = overrides.read(home, host, environ=environ).host
    except (overrides.Refused, OSError):
        return None
    return {} if found is None else _plain(found.settings)


def text(layer: Mapping[str, object]) -> str:
    """layer as the JSON a job's inputs hold it."""
    return json.dumps(layer, sort_keys=True, separators=(",", ":"), allow_nan=False)


def layers(layer: Mapping[str, Any], host: str | None, environ: Mapping[str, str] = os.environ) -> overrides.Layers:
    """The three layers a run against host reads (overrides.Layers), from layer: no client.yml, so this computer's
    rows at their defaults; Unread where layer is not one of_ makes, or holds host's settings unread."""
    from claude_vm.fleet import overrides

    try:
        given = None if host is None else layer[HOSTS].get(host, {})
        if host is not None and given is None:
            raise Unread(f"the settings of host {host} cannot be read")
        fleet = _file(NAMED, {**layer[FLEET], MACHINES: layer[MACHINES]}, overrides.FLEET, environ)
        own = None if host is None else _file(NAMED / host, given or {}, overrides.HOST, environ)
        return overrides.Layers(fleet, own, _file(NAMED / "client", {}, overrides.CLIENT, environ))
    except (overrides.Refused, KeyError, TypeError, AttributeError, ValueError) as error:
        raise Unread(f"the fleet's settings a job was handed cannot be read ({error})") from None


def resolved(
    layer: Mapping[str, Any],
    host: str | None,
    machine: str | None = None,
    environ: Mapping[str, str] = os.environ,
) -> dict[str, overrides.Value]:
    """Every row's value for a run against host (and machine) from layer, as overrides.resolve gives it."""
    from claude_vm.fleet import overrides, paths

    home = paths.held(names.SERVICE_STATE)
    try:
        return overrides.resolve(home, host, {}, machine=machine, environ=environ, layers=layers(layer, host, environ))
    except (overrides.Refused, ValueError) as error:
        raise Unread(f"the fleet's settings a job was handed cannot be worked out ({error})") from None


def _file(path: Path, values: Mapping[str, object], kind: str, environ: Mapping[str, str]) -> overrides.File:
    from claude_vm.fleet import overrides

    return overrides._file(path, text(values).encode(), kind, environ)[0]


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
