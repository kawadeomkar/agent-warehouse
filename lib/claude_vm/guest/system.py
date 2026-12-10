"""The system play: `playbooks/system.yml`, layer 1's one play, which converges a machine's system layer with today's
three system roles as they stand, and Tailscale's package where it is the VPN, by its role's entry `system`
(docs/architecture/engine/10-guest.md §16.10).

`PLAY` is the play, `PARTS` its parts, each a role it runs under a tag of the role's own name, in their order (a part
asked for is a `--tags` of layer1.run's), and `NAMES` the names its variables may hold: guest/wiring.py's one list, the
play's own, each variable of its roles' table and each internal, and `HELPER`, which layer1.run holds a variables file
beside the play to (its `PLAY_NAMES`).
`variables(path, document, secrets=..., become=False)` writes the play's variables, the one road they take: through
guest/variables.py's `write` alone, held to `NAMES`, with `HELPER` the path of the helper the play installs, written
beside them (card F9), after a setting the run cannot serve (`unserved`) is refused by its
name, before anything is written and so before any child starts: `common_user_passwordless_sudo` other than a boolean,
or false where the run holds no password to become root with (`become`, the VMs' password, which layer1.run hands the
play by the run's own lookup, F24).

Standard library only, and nothing at import but what guest/bundle.py, guest/variables.py and guest/wiring.py load.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from claude_vm.guest import bundle, wiring
from claude_vm.guest import variables as play_variables
from claude_vm.secret import Secret

# The play, in this checkout or release: playbooks/ beside lib/, which holds this module.
PLAY = Path(__file__).resolve().parents[3] / "playbooks" / "system.yml"
# The roles the play runs, in its order, each under a tag of its own name: tailscale's, its entry system, the package.
PARTS = ("common", "vscode_server", "dev_tools", "tailscale")
PASSWORDLESS = "common_user_passwordless_sudo"
# §16.10
HELPER = "system_helper"
# The names the play's variables may hold, and no other: guest/wiring.py's one list, and the helper's file.
NAMES = wiring.NAMES | {HELPER}


class Refused(play_variables.Refused):
    """The play's variables hold a setting the run cannot serve, said by its name: nothing was written."""


def unserved(document: Mapping[str, object], become: bool = False) -> list[str]:
    """Each setting of document the run cannot serve, with why: a sentence each, by the setting's name."""
    if PASSWORDLESS not in document:
        return []
    value = document[PASSWORDLESS]
    if type(value) is not bool:
        return [f"{PASSWORDLESS} is true or false"]
    if not value and become is not True:
        return [
            f"{PASSWORDLESS} is false, so sudo asks the VM user's password, and the fleet's vault holds none to become"
            " root with: set vm_password there"
        ]
    return []


def variables(
    path: str | os.PathLike[str],
    document: Mapping[str, object],
    *,
    secrets: Iterable[Secret],
    become: bool = False,
    helper: bool = True,
) -> Path:
    """document written at path as the play's variables, by guest/variables.py's `write` and its rules, its names held
    to NAMES, with HELPER the path of bundle.installed() written beside it unless helper is false (an image's); refused,
    before anything is written, where it holds a setting the run cannot serve (unserved)."""
    if not isinstance(document, Mapping):
        raise Refused("a play's variables are a mapping of names to values")
    found = unserved(document, become)
    if found:
        raise Refused("; ".join(found))
    if not helper:
        return play_variables.write(path, document, secrets=secrets, names=NAMES)
    beside = Path(path).with_suffix(".helper")
    written = play_variables.write(path, {**document, HELPER: str(beside)}, secrets=secrets, names=NAMES)
    beside.write_text(bundle.installed(), encoding="utf-8")
    return written
