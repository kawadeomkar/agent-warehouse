"""A machine's SSH host key kept with the fleet (docs/architecture/engine.md §16.6): the fleet's vault holds each under
its machine's identity, as this computer's known-hosts file does, so that a second computer of the fleet's checks a
machine the first one made strictly, from its first connection."""

from __future__ import annotations

from collections.abc import Iterable

from ..fleet import paths, sealed
from ..fleet.opened import Host, Refused, sentence
from ..ssh import hostkeys, runner


def taken(host: Host, identities: Iterable[str]) -> None:
    """The fleet's keys of identities filed in this computer's known-hosts file, where it files none of a machine's.
    Refused where the vault cannot be read, so that no first use takes a key the fleet may hold."""
    lacking = [identity for identity in identities if not hostkeys.kept(runner.KNOWN_HOSTS, identity)]
    if host.vault_key is None or not lacking:
        return
    try:
        fleets = sealed.host_keys(host.home, host.vault_key)
        for identity in lacking:
            for text in fleets.get(identity, ()):
                hostkeys.file(runner.KNOWN_HOSTS, identity, hostkeys.parse(text), paths.state(host.home))
    except (sealed.Refused, hostkeys.Refused, hostkeys.Changed, OSError) as error:
        raise Refused(f"the fleet's SSH host keys could not be taken from its vault: {sentence(error)}") from None


def keep(host: Host, identity: str) -> str:
    """The keys this computer files under identity kept in the fleet's vault, where it holds none under it: "", or why
    they are not there. A host opened without the vault's key keeps none."""
    if host.vault_key is None:
        return ""
    try:
        if identity in sealed.host_keys(host.home, host.vault_key):
            return ""
        here = [key.text for key in hostkeys.kept(runner.KNOWN_HOSTS, identity)]
        sealed.keep_host_keys(host.home, host.vault_key, identity, here)
    except (sealed.Refused, hostkeys.Refused, OSError) as error:
        return sentence(error)
    return ""
