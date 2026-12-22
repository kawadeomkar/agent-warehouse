"""control --retire's acts as each of the fleet's hosts' administrators (card L25b, §16.11): unnamed, the pool's mark on
every host rewritten to name no control VM (fleet/mark.py's unnamed, through pve/outside.py's pool_marked), each pool
read and compared before any is written, then each written in order, the current host's first, and every one read
again once all are. A mark naming none already is left, so a retire stopped between two hosts finishes run again."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import retire
from claude_vm.fleet import mark as marks
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.pve.access import Administrator

UNNAMED: Final = "The pool's mark names no control VM now: {pools}."
REWRITTEN: Final = "{host}'s pool {pool}, rewritten"
LEFT_AS_IT_WAS: Final = "{host}'s pool {pool}, which named none already"
STILL: Final = "read again, it holds {found}, not this fleet's mark naming none"
REFUSED: Final = "error: the pool {pool}'s mark on the host {host} cannot be rewritten to name no control VM ({why})"


@dataclass(frozen=True)
class Pool:
    """A host of the fleet, the pool its settings name, and its administrator, signed in."""

    host: str
    pool: str
    admin: Administrator


def unnamed(pools: Sequence[Pool], mark: marks.Mark) -> tuple[str, marks.Mark]:
    """Each of pools' marks naming mark's control VM rewritten to name none, pools in order (the current host's first),
    every one compared before the first is written, then each read again: the sentence that says each, and the mark as
    the current host's pool reads now, for the record's copy (init.mark_copied). retire.Refused naming the pool, its
    host and why, where a mark is another fleet's or another control VM's, cannot be read, does not name none read
    again, or Proxmox refused."""
    from claude_vm.pve import access, outside
    from claude_vm.pve.answers import ProxmoxError
    from claude_vm.vendors.transport import TransportError

    if not pools:
        raise ValueError("a retire rewrites the mark of one pool at least, the current host's")

    def rewrite(comment: str) -> str:
        after = marks.unnamed(mark, comment)
        if after != comment and not access.COMMENT.fullmatch(after):
            raise ValueError("a comment is one line of text, and Proxmox holds this one on more")
        return after

    changed: dict[str, bool] = {}
    read: list[marks.Mark] = []
    for step in ("compared", "written", "read"):
        for each in pools:
            try:
                if step == "read":
                    read.append(_none(each.admin.pool(each.pool).comment, mark))
                else:
                    changed[each.host] = outside.pool_marked(each.admin, each.pool, rewrite, step == "written")
            except (ValueError, ProxmoxError, TransportError) as error:
                why = one_line(str(error), 300).removeprefix("error: ").rstrip(".")
                raise retire.Refused(REFUSED.format(pool=each.pool, host=each.host, why=why)) from None
    said = [
        (REWRITTEN if changed[each.host] else LEFT_AS_IT_WAS).format(host=each.host, pool=each.pool) for each in pools
    ]
    return UNNAMED.format(pools="; ".join(said)), read[0]


def _none(comment: str, mark: marks.Mark) -> marks.Mark:
    """The mark comment holds, read again after its write: mark's fleet naming no control VM, else marks.Refused."""
    found = marks.parse(comment)
    if found != marks.Mark(mark.fleet, marks.NONE):
        held = "no mark" if found is None else "another fleet's" if found.fleet != mark.fleet else found.controller
        raise marks.Refused(STILL.format(found=held))
    return found
