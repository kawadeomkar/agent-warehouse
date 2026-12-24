"""A machine's SSH host key kept with the fleet (§16.6): the fleet's vault holds each under
its machine's identity, as this computer's known-hosts file does, so that a second computer of the fleet's checks a
machine the first one made strictly, from its first connection; a listed machine's is replaced on a person's yes."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..fleet import paths, sealed
from ..fleet.opened import Host, sentence
from ..ssh import hostkeys, runner


def _lacking(identities: Iterable[str]) -> list[str]:
    """Each of identities this computer files no key under."""
    return [identity for identity in identities if not hostkeys.kept(runner.KNOWN_HOSTS, identity)]


def taken(host: Host, identities: Iterable[str]) -> str:
    """The fleet's keys of identities filed in this computer's known-hosts file, where it files none of a machine's:
    "", or why one was not taken, which ends no run: no first use takes the key of a machine whose record is keyed."""
    if host.vault_key is None:
        return ""
    try:
        lacking = _lacking(identities)
        fleets = sealed.host_keys(host.home, host.vault_key) if lacking else {}
        for identity in lacking:
            for text in fleets.get(identity, ()):
                hostkeys.file(runner.KNOWN_HOSTS, identity, hostkeys.parse(text), paths.state(host.home))
    except (sealed.Refused, hostkeys.Refused, hostkeys.Changed, OSError) as error:
        return f"The fleet's SSH host keys were not taken from its vault: {sentence(error)}."
    return ""


def keep(host: Host, identity: str) -> str:
    """The one key this computer files under identity kept in the fleet's vault, where it holds none under it: "", or
    why it is not there. For a key a connection of the caller's run checked; none is kept with no vault's key, which a
    controller's job says (Host.unvaulted)."""
    if host.vault_key is None:
        return host.unvaulted
    try:
        here = [key.text for key in hostkeys.kept(runner.KNOWN_HOSTS, identity)]
        there = sealed.host_keys(host.home, host.vault_key).get(identity)
        if there is not None:
            return "" if set(there) & set(here) else "the vault holds another key for it"
        if len(here) != 1:
            return f"this computer files {len(here)} keys for it, and a connection checks one"
        sealed.keep_host_keys(host.home, host.vault_key, identity, here)
    except (sealed.Refused, hostkeys.Refused, OSError) as error:
        return sentence(error)
    return ""


def replace(host: Host, identity: str, old: Sequence[hostkeys.Key], new: hostkeys.Key) -> str:
    """new kept in the fleet's vault under identity, a listed machine's, in place of old, the keys this computer filed
    for it, after a person's yes to both put new in place of them here: "", or why it is not there; none is kept with
    no vault's key, which a controller's job says (Host.unvaulted)."""
    if host.vault_key is None:
        return host.unvaulted
    try:
        sealed.replace_host_keys(host.home, host.vault_key, identity, [key.text for key in old], [new.text])
    except (sealed.Refused, OSError) as error:
        return sentence(error)
    return ""
