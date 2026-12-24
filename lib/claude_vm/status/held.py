"""What status knows of the fleet's secrets, never a value (card L46j): which of its names are held, those held empty,
and whether the Tailscale key is an OAuth client's secret. A computer's status works it out from the vault it opened,
and a controller's key holder from its store, for a status read's grant alone (§16.11)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from claude_vm.secret import Secret

NAMES: Final = ("anthropic_api_key", "github_token", "tailscale_auth_key")
CLIENT: Final = "tskey-client-"


class Refused(Exception):
    """A key holder's answer of no such form, in one sentence."""


@dataclass(frozen=True)
class Held:
    """Of NAMES, those held and those held empty, and whether tailscale_auth_key is an OAuth client's secret."""

    names: frozenset[str] = frozenset()
    blank: frozenset[str] = frozenset()
    client: bool = False

    def said(self) -> dict[str, object]:
        """As the key holder answers it: no value in it."""
        return {"held": sorted(self.names), "blank": sorted(self.blank), "client": self.client}


def of(values: Mapping[str, Secret | None]) -> Held:
    """values' facts, each of NAMES by its value where it is held (None or missing: not held)."""
    held = {name: value for name, value in values.items() if name in NAMES and value is not None}
    key = held.get("tailscale_auth_key")
    return Held(
        frozenset(held),
        frozenset(name for name, value in held.items() if not value.reveal()),
        key is not None and key.reveal().startswith(CLIENT),
    )


def read(said: object) -> Held:
    """A key holder's answer (Held.said) read back; Refused where it is of no such form."""
    if not isinstance(said, Mapping):
        raise Refused("the key holder's facts are an object")
    names, blank, client = said.get("held"), said.get("blank"), said.get("client")
    if not (isinstance(names, list) and isinstance(blank, list) and isinstance(client, bool)):
        raise Refused("the key holder's facts are its names held, those held empty and the key's kind")
    if not all(name in NAMES for name in (*names, *blank)) or not set(blank) <= set(names):
        raise Refused("the key holder's facts name only status's names")
    return Held(frozenset(names), frozenset(blank), client)
