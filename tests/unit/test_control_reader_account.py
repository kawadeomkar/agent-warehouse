"""The read job's account aw-reader on a VM as control's hand-over makes it and the retire's step 8 removes it (card
L93, review 730's M1 and H1; docs/architecture/engine/10-guest.md §16.10, 12-handover.md §16.12): machines._reader_made
after the fleet key's line, machines.unkeyed's removal after the keys; each verb's own half is
test_aw_made_vm_read.py's, root's on a real sudo the `controller` scenario's.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from test_aw_made_vm_read import FOLDER, PROBE

from claude_vm.control import machines
from claude_vm.guest import account, reader
from claude_vm.ssh import runner


async def _none() -> tuple[str, tuple[str, ...]]:
    return "", ()


def test_step_8_removes_aw_reader_from_each_vm_after_its_keys_and_keeps_a_vm_where_it_is_not_removed(
    monkeypatch,
) -> None:
    """Review 730's H1: the retire's step 8 (machines.unkeyed, the take-over's too), once a VM's keys read back
    without the retired controller's, removes aw-reader there through the same login (account.reader_drop): removed is
    said and the VM leaves the list; none there is nothing said; one not removed keeps the VM on the list, said, as a
    file left does; one not the product's, said as that with its way out, never as the key not taken out (review
    739's L4)."""
    answers = [account.Dropped(True, 0), account.Dropped(False), account.Refused(6, "userdel")]
    answers.append(account.Refused(4, "not-the-product-s"))
    asked: list[str] = []
    done: list[str] = []

    async def settle(ctx, host):
        return SimpleNamespace()

    async def logged_in(ctx, host, route, name):
        return SimpleNamespace(account="aw-auto", name=name), SimpleNamespace(lines=())

    async def remove(job, target, keys, **given):
        return SimpleNamespace(files=(), said=lambda name: ())

    async def dropped(job, target, **given):
        asked.append(f"{target.name} {target.account} {given['become_exe']}")
        return answers.pop(0)

    monkeypatch.setattr(machines.routes, "settle", settle)
    monkeypatch.setattr(machines, "_logged_in", logged_in)
    monkeypatch.setattr(machines.keylines, "remove", remove)
    monkeypatch.setattr(account, "reader_drop", dropped)
    monkeypatch.setattr(machines, "_gh_dropped", lambda *_: _none())
    ctx = SimpleNamespace(job=None, stopping=SimpleNamespace(is_set=lambda: False))
    host = SimpleNamespace(environ={}, password=None, pool="p", name="pve")
    told = asyncio.run(machines.unkeyed(ctx, host, ("a", "b", "c", "d"), (), done.append, fleet="f", controller="c"))
    assert asked == [f"{name} aw-auto {machines.SUDO}" for name in "abcd"] and done == ["a", "b"], asked
    removed = [machines.REMOVED.format(name=name, account="aw-auto") for name in ("a", "b")]
    why = "its read job's account aw-reader was not removed: userdel did not remove the account"
    gone = machines.READER_GONE.format(account=reader.ACCOUNT)
    assert told[:3] == (f"{removed[0]} {gone}", removed[1], machines.UNREMOVED.format(name="c", why=why)), told
    assert told[3] == machines.FOREIGN_READER.format(name="d", account="aw-auto", reader="aw-reader"), told
    assert "d holds an account aw-reader that agent-warehouse did not make" in told[3]
    assert "remove or rename that account there" in told[3] and "/etc/sudoers.d/90-aw-reader" in told[3]
    assert "key was not taken out" not in told[3]


def test_the_hand_over_makes_aw_reader_on_each_vm_as_configure_does_and_stops_at_one_where_it_was_not_made(
    monkeypatch,
) -> None:
    """Review 730's M1: given the probe key's line the bootstrap keeps, the hand-over (machines._reader_made, after
    the fleet key's line) reads the VM user's home and makes aw-reader for it and the workspace configure reads
    (vm_projects_dir, else projects in that home), through the hand-over's login; a workspace the gate's words refuse is
    said, nothing made; a make refused stops the hand-over at that VM (UNREAD); no probe line, nothing asked."""
    made: list[tuple[str, ...]] = []
    answers = [account.Made(True, ("account",), 0, 0), account.Refused(4, "not-the-product-s")]

    async def run(job, target, argv, given, limits, env):
        return runner.Done(0, (f"{argv[-1]}:x:1000:1000::/home/{argv[-1]}:/bin/bash",), "")

    async def made_reader(job, target, key, person, folder, **given):
        made.append((target.account, person, folder, key.data, str(given["become_exe"])))
        return answers.pop(0)

    monkeypatch.setattr(machines.runner, "run", run)
    monkeypatch.setattr(account, "reader", made_reader)
    ctx, reached = SimpleNamespace(job=None), SimpleNamespace(account="aw-auto")

    def host(projects: object) -> SimpleNamespace:
        return SimpleNamespace(environ={}, password=None, values={"vm_projects_dir": SimpleNamespace(value=projects)})

    said = asyncio.run(machines._reader_made(ctx, host(None), reached, "dev", "alpha", PROBE))
    assert said == machines.READ_MADE.format(name="alpha", account=reader.ACCOUNT)
    assert made == [("aw-auto", "dev", FOLDER, PROBE.split()[1], machines.SUDO)], made
    untaken = asyncio.run(machines._reader_made(ctx, host("/srv/my work"), reached, "dev", "beta", PROBE))
    why = reader.unreadable("dev", "/srv/my work")
    assert untaken == machines.READ_UNTAKEN.format(person="dev", name="beta", why=why) and len(made) == 1
    with pytest.raises(machines.Refused) as refused:
        asyncio.run(machines._reader_made(ctx, host("/srv/work"), reached, "dev", "gamma", PROBE))
    why = "it has an account aw-reader that agent-warehouse did not make"
    unread = machines.UNREAD.format(name="gamma", why=why, account=reader.ACCOUNT)
    assert str(refused.value) == unread and made[-1][2] == "/srv/work"
    assert asyncio.run(machines._reader_made(ctx, host(None), reached, "dev", "delta", "")) == ""
    assert len(made) == 2
    passed: list[str] = []

    async def one(ctx_, host_, route, admin, name, key, ids, reader=""):
        passed.append(reader)
        return f"{name} handed.", f"id-{name}"

    monkeypatch.setattr(machines.routes, "settle", lambda ctx_, host_: asyncio.sleep(0, SimpleNamespace()))
    monkeypatch.setattr(machines, "_one", one)
    stopping = SimpleNamespace(stopping=SimpleNamespace(is_set=lambda: False))
    ids = {"fleet_id": "f", "controller": "c", "done": lambda *given: None}
    told = asyncio.run(machines.handed(stopping, host(None), None, ("alpha",), None, reader=PROBE, **ids))
    assert told == ("alpha handed.",) and passed == [PROBE]
