"""What the status engine is given and keeps: the run's words (Opts), the files it keeps apt's answers in, and each
VM's own view of the settings aw status works out (cli/status_inputs.py's load).

A VM's settings are the fleet's with a placeholder host's name in them (PLACEHOLDER), made the VM's own as it is read:
its name, and the DNS label made from it as tailscale_hostname makes one. A VM the settings hold a view of its own for
(per_vm) is read by that view. Standard library, the model and vpn/tailscale.py's label alone.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from ..vpn.tailscale import tailscale_label
from . import model
from .model import Json, Part, Record

# The host's name the fleet's settings are worked out for, replaced by each VM's own (cli/status_inputs.py's).
PLACEHOLDER = "status_placeholder.vm"


class Opts(Protocol):
    """The run's words, as the engine reads them (cli/status_inputs.py's Opts): the VMs named, comma-joined; the
    sections; --json; whether the read is a host's, which another run draws; and the folder apt's answers are kept in,
    "" for none."""

    @property
    def names(self) -> str: ...
    @property
    def only(self) -> str: ...
    @property
    def json(self) -> bool: ...
    @property
    def emit(self) -> bool: ...
    @property
    def cache(self) -> str: ...


# Where a run's settings may say something as they are worked out, with a display's keywords.
type Say = Callable[..., None]


def write_json(path: Path, value: Json) -> None:
    """Replaced whole, only this machine's user may read it. A file that cannot be written is left unwritten."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}")
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
            handle.write(value if isinstance(value, str) else json.dumps(value))
        os.replace(temporary, path)
    except OSError:
        pass


def read_json(path: Path) -> Json:
    """The JSON at path, or None where it cannot be read or is no JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def dns_label(name: str) -> str:
    """A VM's name made one DNS label, as tailscale_hostname makes it."""
    return tailscale_label(name)


def _named(value: Json, name: str, label: str) -> Json:
    if isinstance(value, str):
        return value.replace(PLACEHOLDER, name).replace(dns_label(PLACEHOLDER), label)
    if isinstance(value, dict):
        return {key: _named(one, name, label) for key, one in value.items()}
    if isinstance(value, list):
        return [_named(one, name, label) for one in value]
    return value


def for_vm(config: Part, name: str) -> Record:
    """What is known of the VM called ``name``."""
    if name in config["per_vm"]:
        return config["per_vm"][name]["vm"]
    return _named(config["vm"], name, dns_label(name))


def reach_for(config: Part, name: str) -> Record:
    """How the VM called ``name`` is reached, but for its address."""
    if name in config["per_vm"]:
        return config["per_vm"][name]["reach"]
    return config["reach"]


def sections(only: str | Sequence[str] | None) -> list[str]:
    """The report's sections --only names, every one for none."""
    return model.status_sections(only or None)
