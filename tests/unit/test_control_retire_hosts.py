"""control --retire's acts as each host's administrator (card L25b; docs/architecture/engine/11-control.md §16.11),
lib/claude_vm/control/retire_hosts.py: the pool's mark on every host rewritten to name no control VM, every pool
compared before the first write, the current host's first, and a retire stopped between two hosts finished run again."""

from __future__ import annotations

import dataclasses

import pytest

from claude_vm.control import retire, retire_hosts
from claude_vm.fleet import mark as marks
from claude_vm.pve.answers import ProxmoxError
from claude_vm.schema.words import EXITS

FLEET = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
CONTROLLER = "9f8e7d6c-5b4a-4c3d-9e2f-1a0b9c8d7e6f"
OTHER = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
MARK = marks.Mark(FLEET, CONTROLLER)


@dataclasses.dataclass
class Admin:
    """A host's administrator, stood in: its pool's comment, each write kept, a write refused once stopping is set, or
    of more than one line as pve/access.py's _comment refuses it, and the comment read again after a write the one lost
    holds, where it holds one."""

    comment: str
    writes: list[str] = dataclasses.field(default_factory=list)
    stopping: bool = False
    lost: str = ""

    def pool(self, pool: str) -> object:
        return dataclasses.make_dataclass("Pool", ["comment"])(self.comment)

    def pool_comment(self, pool: str, comment: str) -> None:
        if "\n" in comment:
            raise ValueError("a comment is one line of text")
        if self.stopping:
            raise ProxmoxError("the host did not answer")
        self.writes.append(comment)
        self.comment = self.lost or comment


def _pools(*admins: Admin) -> list[retire_hosts.Pool]:
    return [retire_hosts.Pool(f"pve{at}", "aw", admin) for at, admin in enumerate(admins, 1)]  # type: ignore[arg-type]


def _comment(controller: str, fleet: str = FLEET) -> str:
    return f"the person's own words {marks.Mark(fleet, controller).line} more of them"


def test_every_host_s_mark_is_rewritten_to_none_the_rest_kept_and_one_already_none_left() -> None:
    """Both pools' marks name the retired control VM: each is rewritten to none in order, the rest of the comment kept
    byte for byte; run again, both name none already and nothing is written."""
    first, second = Admin(_comment(CONTROLLER)), Admin(_comment(CONTROLLER))
    said, written = retire_hosts.unnamed(_pools(first, second), MARK)
    assert said == retire_hosts.UNNAMED.format(pools="pve1's pool aw, rewritten; pve2's pool aw, rewritten")
    assert written == marks.Mark(FLEET, marks.NONE)
    assert first.writes == second.writes == [_comment(marks.NONE)]
    again, _ = retire_hosts.unnamed(_pools(first, second), MARK)
    assert again == retire_hosts.UNNAMED.format(
        pools="pve1's pool aw, which named none already; pve2's pool aw, which named none already"
    )
    assert first.writes == second.writes == [_comment(marks.NONE)]


@pytest.mark.parametrize(
    "comment",
    [_comment(OTHER), _comment(CONTROLLER, fleet=OTHER), "no mark here"],
    ids=["another-controller", "another-fleet", "unmarked"],
)
def test_a_mark_that_is_not_the_retired_controller_s_refuses_before_any_host_is_written(comment: str) -> None:
    """The second host's mark names another control VM, another fleet or nothing: refused naming its pool and host,
    exit 2, and the first host's mark, compared already, not written."""
    first, second = Admin(_comment(CONTROLLER)), Admin(comment)
    with pytest.raises(retire.Refused) as refused:
        retire_hosts.unnamed(_pools(first, second), MARK)
    assert refused.value.status == EXITS["failed"] and first.writes == second.writes == []
    assert refused.value.sentence.startswith("error: the pool aw's mark on the host pve2 cannot be rewritten")


def test_a_retire_stopped_between_two_hosts_marks_is_finished_run_again() -> None:
    """The second host's write fails after the first's: refused, saying Proxmox's words; run again, the first named
    none already and is left, the second rewritten."""
    first, second = Admin(_comment(CONTROLLER)), Admin(_comment(CONTROLLER), stopping=True)
    with pytest.raises(retire.Refused, match="the host did not answer"):
        retire_hosts.unnamed(_pools(first, second), MARK)
    assert first.writes == [_comment(marks.NONE)] and second.writes == []
    second.stopping = False
    said, _ = retire_hosts.unnamed(_pools(first, second), MARK)
    assert said == retire_hosts.UNNAMED.format(
        pools="pve1's pool aw, which named none already; pve2's pool aw, rewritten"
    )
    assert first.writes == second.writes == [_comment(marks.NONE)]


@pytest.mark.parametrize(
    ("lost", "why"),
    [(_comment(CONTROLLER), CONTROLLER), (_comment(marks.NONE, fleet=OTHER), "another fleet's"), ("gone", "no mark")],
    ids=["unchanged", "another-fleet", "unmarked"],
)
def test_a_mark_read_again_that_does_not_name_none_refuses_and_none_is_copied(lost: str, why: str) -> None:
    """A write Proxmox took that reads again as another comment (a write lost, or another's after it): refused naming
    the pool, its host and what it holds, so the record never copies a mark the host does not hold; with none, the
    current host's mark read again is the one handed back."""
    first, second = Admin(_comment(CONTROLLER)), Admin(_comment(CONTROLLER), lost=lost)
    with pytest.raises(retire.Refused) as refused:
        retire_hosts.unnamed(_pools(first, second), MARK)
    assert refused.value.sentence.startswith("error: the pool aw's mark on the host pve2 cannot be rewritten")
    assert f"it holds {why}, not this fleet's mark naming none" in refused.value.sentence
    with pytest.raises(ValueError, match="one pool at least"):
        retire_hosts.unnamed([], MARK)


def test_a_pool_comment_of_more_than_one_line_refuses_naming_its_pool_and_host() -> None:
    """Review 673's L2: Proxmox holds a comment of several lines, which the administrator's client refuses to write
    (a ValueError): refused as the step's own sentence, naming the pool and host, with nothing written."""
    first, second = Admin(_comment(CONTROLLER)), Admin(f"the person's words\n{MARK.line}")
    with pytest.raises(retire.Refused) as refused:
        retire_hosts.unnamed(_pools(first, second), MARK)
    assert refused.value.sentence.startswith("error: the pool aw's mark on the host pve2 cannot be rewritten")
    assert "one line" in refused.value.sentence and first.writes == second.writes == [], refused.value.sentence
