"""control --retire's acts as each of the fleet's hosts' administrators (card L25b, §16.11): unnamed, the pool's mark on
every host rewritten to name no control VM (fleet/mark.py's unnamed, through pve/outside.py's pool_marked), each pool
read and compared before any is written, then each written in order, the current host's first, and read again as it
is written. A mark naming none already is left as it is, so a retire stopped between two hosts finishes run again."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Final

from claude_vm.control import retire
from claude_vm.fleet import mark as marks
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.pve.access import Administrator

UNNAMED: Final = "The pool's mark names no control VM now: {pools}."
REWRITTEN: Final = "{host}'s pool {pool}, rewritten"
LEFT_AS_IT_WAS: Final = "{host}'s pool {pool}, which named none already"
REFUSED: Final = "error: the pool {pool}'s mark on the host {host} cannot be rewritten to name no control VM ({why})"


@dataclass(frozen=True)
class Pool:
    """A host of the fleet, the pool its settings name, and its administrator, signed in."""

    host: str
    pool: str
    admin: Administrator


def unnamed(pools: Sequence[Pool], mark: marks.Mark) -> str:
    """Each of pools' marks naming mark's control VM rewritten to name none, pools in order (the current host's first),
    every one compared before the first is written: the sentence that says each. retire.Refused naming the pool, its
    host and why, where a mark is another fleet's or another control VM's, cannot be read, or Proxmox refused."""
    from claude_vm.pve import outside
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    rewrite = partial(marks.unnamed, mark)
    changed: dict[str, bool] = {}
    for write in (False, True):
        for each in pools:
            try:
                changed[each.host] = outside.pool_marked(each.admin, each.pool, rewrite, write)
            except (marks.Refused, ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
                raise retire.Refused(REFUSED.format(pool=each.pool, host=each.host, why=why)) from None
    said = [
        (REWRITTEN if changed[each.host] else LEFT_AS_IT_WAS).format(host=each.host, pool=each.pool) for each in pools
    ]
    return UNNAMED.format(pools="; ".join(said))
