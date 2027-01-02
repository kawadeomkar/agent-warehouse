"""The automation account aw-auto of an adopted machine, as a named opt-in (card L20d, experiment X73):
lib/claude_vm/guest/account.py and guest/helper/account.py, fleet/machines.py's automation, engine/deploy.py's
`_automated`, engine/configure.py's machine and engine/release.py's `account_dropped`;
docs/architecture/engine/10-guest.md §16.10. Root's half, the verbs on a real sshd, sudo, systemd, logind and
userdel, is the `account` scenario's (molecule/account/driver.py), X73's five items among it.

In this process: the account's one name, its rule and its comment, the same in the engine and the helper; the listed
machine's target carrying it where machines.yml opts in; the question's plan and the take-over sentence; the helper's
readers of ss's connections, of the journal's and auth.log's lines and of the shadow file and the keys asked, a
connection taken by the uid of the sshd holding it and its key by the line that sshd logged as root, one of no logged
key refusing the ending (unlogged); each login ended by its audit session id, a closing logind session's too, one that
stays said (left), one sharing its processes with another or the caller refused (shared), as one with no id (unaudited)
and an ending that cannot see sshd's processes (unseen); sessions-end (card L96) ending the caller's own account's
logins of the keys asked alone, a password's login and a desktop's session kept, none where no loginuid, a login of an
untold key named (review 741's L4); the drop's grant taken away before its processes, its logins' root processes ended
too, and its sweep before userdel; a rule visudo refuses never put in place; each answer held to its shape and said;
configure's machine reached as the account for the system layer, the keys and the marker, and as the person for layer 2,
the home and the alias; at a controller, the read job's line put on the person's account (card L84) through the
account's sudo where the run logs in as it, none at a computer. With a stand-in sshd -T: the keys made exact over every
file it names (item 1), each other in the home removed and one outside named and left, a second run changing nothing.
Against F30's stand-in machines: an opted machine's adoption makes the account through the person's sudo before its
marker, then writes the marker as it, and says the plan; a second run makes it whole as itself, through the person's
sudo again where its own is refused, and says keys outside its home; an account of that name the product did not make is
refused by name, its marker unwritten; a marker unwritten after the make says what was made; a release removes it
through the person's account before its marker (item 5), whatever failed before it, keeps the marker where any of it is
left, leaves one the product did not make, and removes one the product made on a machine no longer opted in.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import os
import pwd
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
import yaml
from aw_machine import SSH_FOLDER, also_takes
from harness import REPO
from test_aw_adopt import _adopting, _fleet_id, _listed, _marker, _planted, _reports, _stood, _three, job, made, pki
from test_aw_release_machine import _aliases, _block, _releasing, _seams
from test_aw_release_machine import _listed as _release_listed
from test_aw_release_machine import _stood as _release_stood

from claude_vm.engine import adoption, aliases, configure, fleet, release
from claude_vm.fleet import machines, overrides, paths
from claude_vm.guest import account, bundle, marker, reader, remote
from claude_vm.guest.helper import account as verb
from claude_vm.guest.layer2 import step
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner

__all__ = ["job", "made", "pki"]
EACH_WORKER = {"worker_fleet"}
PROC = Path("/proc/self/stat").exists()


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory):
    from fleet_fixture import Template

    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _key(seed: int, comment: str = "") -> str:
    blob = _string(b"ssh-ed25519") + _string(bytes((seed * 7 + at) % 256 for at in range(32)))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


def _print(seed: int) -> str:
    found = verb.parsed(_key(seed))
    assert found is not None
    return verb.fingerprint(found[0])


PERSON, CONTROLLER, OTHER = _key(1, "me@laptop"), _key(2, "controller"), _key(3, "old")

# ---------------------------------------------------------------- in this process ----


def test_the_account_is_one_name_one_rule_and_one_comment_and_its_script_carries_its_verbs_alone() -> None:
    assert machines.AUTOMATION == account.ACCOUNT == verb.ACCOUNT == "aw-auto"
    assert verb.RULE_LINE == b"aw-auto ALL=(ALL:ALL) NOPASSWD: ALL\n" and verb.RULE == "90-aw-auto"
    assert verb.COMMENT == "agent-warehouse automation" and verb.PASSWORD == "*"
    assert verb.SWEPT == ("/tmp", "/var/tmp", "/dev/shm")
    for name in (account.MAKE, account.KEYS, account.END, account.DROP, account.SESSIONS):
        packed = bundle.sources(name)
        assert "account" in packed and "ansible.module_utils.keylines_read" in packed, sorted(packed)
        assert not {"marker", "keylines", "runlock"} & set(packed), sorted(packed)
    assert verb.product_s(pwd.struct_passwd(("aw-auto", "x", 1, 1, verb.COMMENT, "/home/aw-auto", "/bin/bash")))
    assert account.BOOTSTRAP == verb.BOOTSTRAP.account == "aw-bootstrap"
    assert verb.rule_line(verb.AUTOMATION) == verb.RULE_LINE and verb.BOOTSTRAP.rule == "90-aw-bootstrap"
    assert "account" in bundle.sources(account.BOOTSTRAP_MAKE)
    assert not verb.product_s(pwd.struct_passwd(("aw-auto", "x", 1, 1, "Someone", "/home/aw-auto", "/bin/bash")))


def test_a_listed_machine_that_opts_in_carries_the_account_and_its_question_says_the_plan_and_the_take_over(
    home,
) -> None:
    where = paths.home(REPO)
    folder = paths.fleet_dir(where) / "hosts" / "nuc"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "host.yml").write_text(yaml.safe_dump({"address": "pve-lab", "token_user": "aw@pve", "token_id": "aw"}))
    text = "pi:\n  address: 192.0.2.40\n  user: me\n  automation: true\nnas:\n  address: 192.0.2.41\n  user: me\n"
    (paths.fleet_dir(where) / machines.FILE).write_text(text)
    pi, nas = fleet.listed(where)
    assert (pi.automation, nas.automation) == ("aw-auto", "")
    values = overrides.resolve(where, None, overrides.run_values((), secrets=()))
    host = SimpleNamespace(home=where, environ=os.environ, values=values)
    opted = configure.changes(host, pi, configure.SYSTEM_PARTS)  # type: ignore[arg-type]
    plain = configure.changes(host, nas, configure.SYSTEM_PARTS)  # type: ignore[arg-type]
    assert opted[: len(plain)] == plain and len(opted) == len(plain) + 2
    assert "an account aw-auto made through me's sudo, its password field *" in opted[-2]
    assert "taken over through your own account me and its sudo" in opted[-1]
    assert "only pi's console is left" in opted[-1] and "A release goes through me the same way" in opted[-1]


def _accepted(seed: int, port: int, account_: str = "aw-auto", address: str = "192.0.2.9") -> str:
    return f"Accepted publickey for {account_} from {address} port {port} ssh2: ED25519 {_print(seed)}"


def test_a_deploy_makes_the_account_s_keys_those_listed_and_the_fleet_s_controllers_never_taking_one_off(
    monkeypatch,
) -> None:
    """Review 636's L6 (card L55): deploy's make of an opted machine's account holds the keys vm_ssh_public_keys lists
    and the keys of the record's own controller and the one it hands over to, once each, so the person's next deploy
    never takes a controller's line off aw-auto; never a retired controller's, nor one neither names (review 682's
    H1)."""
    from claude_vm.engine import deploy
    from claude_vm.fleet import record

    made: list[list[str]] = []

    async def make(job, target, lines, **_):
        made.append(list(lines))
        return account.Made(False, (), 0, 0)

    async def targets(found):
        return [SimpleNamespace(account=each.user) for each in found]

    listed = SimpleNamespace(value=[PERSON, CONTROLLER])
    monkeypatch.setattr(configure, "listed_settings", lambda host, target: {"vm_ssh_public_keys": listed})
    monkeypatch.setattr(account, "make", make)
    retired, stray = _key(4, "retired"), _key(5, "stray")
    named = (
        SimpleNamespace(controller="c1", key=CONTROLLER, state=record.ACTIVE),
        SimpleNamespace(controller="c2", key=OTHER, state=record.ACTIVE),
        SimpleNamespace(controller="c1", key=retired, state=record.RETIRED),
        SimpleNamespace(controller="c3", key=stray, state=record.ACTIVE),
    )
    over = SimpleNamespace(controller="c2", machines=("pi",))
    host = SimpleNamespace(environ={}, fleet=SimpleNamespace(controller="c1", handing_over=over, controllers=named))
    target = fleet.Target("vm", "pi", "id-pi", "pve", "pve", 9001, "me", "203.0.113.20", None, True)
    ctx = SimpleNamespace(job=None)
    ran = deploy._automated(ctx, host, SimpleNamespace(targets=targets), target, None)  # type: ignore[arg-type]
    own, why = asyncio.run(ran)
    assert (getattr(own, "account", None), why) == (account.ACCOUNT, "") and made == [[PERSON, CONTROLLER, OTHER]]


def test_the_helper_takes_a_connection_by_its_sshd_s_uid_and_its_key_by_the_line_that_sshd_logged_as_root() -> None:
    ss = "\n".join(
        (
            "ESTAB 0 0 192.0.2.1:22 192.0.2.9:40000"
            ' users:(("sshd-session",pid=301,fd=4),("sshd-session",pid=300,fd=4))',
            "ESTAB 0 0 [::ffff:192.0.2.1]:22 [::ffff:192.0.2.9]:40002"
            ' users:(("sshd",pid=310,fd=4),("sshd",pid=311,fd=4))',
            'ESTAB 0 0 192.0.2.1:22 192.0.2.9:40001 users:(("sshd",pid=320,fd=4),("sshd",pid=321,fd=4))',
            'ESTAB 0 0 [2001:db8::1]:8080 [2001:db8::5]:40003 users:(("python3",pid=9,fd=4))',
            'ESTAB 0 0 192.0.2.1:22 192.0.2.9:40004 users:(("sshd",pid=330,fd=4),("sshd",pid=331,fd=4))',
            'ESTAB 0 0 192.0.2.2:22 192.0.2.9:40000 users:(("sshd",pid=350,fd=4),("sshd",pid=351,fd=4))',
            'ESTAB 0 0 127.0.0.1:41000 127.0.0.1:47000 users:(("sshd-session",pid=301,fd=9))',
            'TIME-WAIT 0 0 192.0.2.1:22 192.0.2.9:40009 users:(("sshd",pid=340,fd=4))',
        )
    )
    open_now = verb.established(ss)
    assert open_now == {
        (HERE, ("192.0.2.9", "40000")): {300, 301},
        (HERE, ("192.0.2.9", "40002")): {310, 311},
        (HERE, ("192.0.2.9", "40001")): {320, 321},
        (("2001:db8::1", "8080"), ("2001:db8::5", "40003")): set(),
        (HERE, ("192.0.2.9", "40004")): {330, 331},
        (("192.0.2.2", "22"), ("192.0.2.9", "40000")): {350, 351},
        (("127.0.0.1", "41000"), ("127.0.0.1", "47000")): {301},
    }
    # B1: the account's are those its sshd and that sshd's monitor, root's, hold; the person's (40001, from a port the
    # account's login once used; 40000 to another address, H2), another service's (40003), the caller's own (40004)
    # and a forward of the account's own login (47000, its child's alone, M1) are never taken, and fail nothing.
    uids = {300: 0, 301: 1500, 310: 0, 311: 1500, 320: 0, 321: 1000, 330: 0, 331: 1500, 350: 0, 351: 1000}
    held = verb.theirs(open_now, {331, 1}, 1500, uids.get)
    assert held == {(HERE, ("192.0.2.9", "40000")): {300, 301}, (HERE, ("192.0.2.9", "40002")): {310, 311}}
    # L1: the journal's lines are root's alone, by their trusted _UID; a held connection's key is the latest whole
    # line its own sshd logged from its peer, never another process's, a forged prefix's, or another account's.
    journal = "\n".join(
        json.dumps(entry)
        for entry in (
            {"_UID": "0", "_PID": "300", "MESSAGE": _accepted(3, 40000)},
            {"_UID": "0", "_PID": "300", "MESSAGE": _accepted(2, 40000)},
            {"_UID": "65534", "_PID": "300", "MESSAGE": _accepted(1, 40000)},
            {"_UID": "0", "_PID": "310", "MESSAGE": _accepted(1, 40002, address="::ffff:192.0.2.9")},
            {"_UID": "0", "_PID": "310", "MESSAGE": "x " + _accepted(2, 40002)},
            {"_UID": "0", "_PID": "999", "MESSAGE": _accepted(2, 40002)},
            {"_UID": "0", "_PID": "320", "MESSAGE": _accepted(1, 40001, "me")},
            {"_UID": "0", "_PID": "350", "MESSAGE": _accepted(1, 40000, "me")},
            {"_UID": "0", "_PID": "310", "MESSAGE": [65, 66]},
        )
    )
    lines = verb.journal_lines(journal + "\nnot json\n[1]")
    assert (300, _accepted(1, 40000)) not in lines and len(lines) == 7
    logins = verb.prints_of(lines, held)
    assert logins == {(HERE, ("192.0.2.9", "40000")): _print(2), (HERE, ("192.0.2.9", "40002")): _print(1)}
    auth = "\n".join(
        (
            f"2026-12-21T10:00:00 pi sshd[300]: {_accepted(2, 40000)}",
            f"2026-12-21T10:00:01 pi sshd-session[310]: {_accepted(1, 40002)}",
            f"2026-12-21T10:00:02 pi nobody: sshd[310]x {_accepted(2, 40002)}",
        )
    )
    assert verb.prints_of(verb.auth_lines(auth), held) == logins
    told: dict = {each: {key} for each, key in logins.items()}
    assert verb.chosen(told, frozenset({_print(2)}), True) == {(HERE, ("192.0.2.9", "40002"))}
    assert verb.chosen(told, frozenset({_print(2)}), False) == {(HERE, ("192.0.2.9", "40000"))}
    for odd, error in (({None}, "unlogged"), ({_print(1), _print(2)}, "shared")):
        with pytest.raises(verb.Stop) as stopped:
            verb.chosen({**told, 7: odd}, frozenset({_print(2)}), True)
        assert (stopped.value.status, stopped.value.line) == (verb.FAILED, {"error": error, "left": 1})
    assert verb.LOGGED.search(" sshd[3]: x\n") is None
    # Q3: ss puts a link-local zone on the local endpoint, sshd's line on the peer; neither keeps it.
    zoned = 'ESTAB 0 0 [fe80::1]%aw0:22 [fe80::9]:40005 users:(("sshd",pid=360,fd=4),("sshd",pid=361,fd=4))'
    assert verb.established(zoned) == {(("fe80::1", "22"), ("fe80::9", "40005")): {360, 361}}
    linked = [(360, _accepted(4, 40005, address="fe80::9%aw0"))]
    assert verb.prints_of(linked, verb.established(zoned)) == {(("fe80::1", "22"), ("fe80::9", "40005")): _print(4)}
    assert verb.leader_prints([*linked, (362, _accepted(5, 1)), (360, "x")], {360}) == {360: _print(4)}
    assert [verb.audit_of(each) for each in ("7\n", "4294967295", "", "-1")] == [7, None, None, None]
    session = "# x\nUID=1500\nUSER=aw-auto\nLEADER=300\nSTATE=closing\nCLASS=user\nSCOPE=session-c1.scope\n"
    assert verb.session_fields(session) == (1500, 300, "session-c1.scope")
    # M1: every session of the user class whatever its name, never the user manager's (manager, 26.04's c2).
    assert verb.session_fields(session.replace("CLASS=user", "CLASS=manager")) is None
    assert verb.session_fields("UID=1500\nCLASS=user\n") is None and verb.session_fields("UID=1\nLEADER=2\n") is None
    cgroups = "0::/user.slice/user-1500.slice/session-c1.scope\n1:name=systemd:/a:b/x/\n9:cpu:/\n"
    assert verb.scopes_of(cgroups) == {"session-c1.scope", "x"}
    # A session's logins are the ids its scope's processes of the account's loginuid carry (never the owner's login,
    # 11, an sshd of it serves), else its scope's name (a login with no id); one with no process left, or of another
    # uid, is none to end.
    each = [(1500, 260, "session-c1.scope"), (1500, 261, "session-c2.scope"), (1500, 262, "session-c3.scope")]
    each += [(1000, 263, "session-c4.scope"), (1500, 264, "session-c5.scope"), (1500, 265, "")]
    scoped = {10: {"session-c1.scope"}, 11: {"session-c1.scope", "x"}, 12: {"session-c3.scope"}}
    scoped |= {13: {"session-c4.scope"}, 14: {"session-c5.scope"}, 15: {"session-c5.scope"}, 16: {"session-c1.scope"}}
    audits, loginuids = {10: 7, 11: 7, 13: 8, 14: 9, 15: 10, 16: 11}, {10: 1500, 11: 1500, 13: 1000, 14: 1500, 16: 1000}
    loginuids[15] = 1500
    got = verb.sessions_of(each, scoped, audits, loginuids, 1500)
    assert got == [(7, 260), ("session-c3.scope", 262), (9, 264), (10, 264)]
    assert verb.capable("CapEff:\t000001ffffffffff\n") and not verb.capable("CapEff:\t00000000a80425fb\n")
    shadow = "root:*:1::::::\naw-auto:*:20000:0:99999:7:::\nme:$y$j9T$x:20000::::::\n"
    assert verb.password_field(shadow) == "*" and verb.password_field(shadow, "me") == "$y$j9T$x"
    assert verb.password_field("aw-autox:!:1::::::\n") is None
    assert verb.held_keys([PERSON, CONTROLLER]) == [PERSON, CONTROLLER]
    for given in ([], [PERSON, PERSON], [PERSON + "\n" + OTHER], ["# " + PERSON], "odd", [PERSON] * 65):
        assert verb.held_keys(given) is None, given
    assert verb._inside("/home/aw-auto/.ssh/authorized_keys", "/home/aw-auto") == [".ssh", "authorized_keys"]
    assert verb._inside("/home/aw-autox/keys", "/home/aw-auto") is None
    assert verb._inside("/home/aw-auto/../x", "/home/aw-auto") is None


@pytest.mark.skipif(not PROC, reason="reads /proc, which Linux alone has")
def test_the_helper_finds_its_own_ancestors_a_uid_s_processes_and_files_and_sweeps_none_past_a_link(tmp_path) -> None:
    mine = verb.ancestors(os.getpid())
    assert {os.getpid(), os.getppid()} <= mine
    assert os.getpid() in verb.processes(os.getuid()) and os.getpid() not in verb.processes(os.getuid() + 1)
    top, kept = tmp_path / "top", tmp_path / "kept"
    (top / "folder").mkdir(parents=True)
    kept.mkdir()
    (kept / "theirs").write_text("x")
    (top / "folder" / "inside").write_text("x")
    (top / "file").write_text("x")
    (top / "link").symlink_to(kept)
    found = verb.owned_files(str(top), os.getuid(), -1)
    assert found == sorted(str(top / name) for name in ("file", "folder", "link"))
    assert verb.owned_files(str(top), os.getuid() + 1, -1) == []
    assert verb.owned_files(str(top), os.getuid() + 1, os.getgid()) == found
    verb.swept(found)
    assert list(top.iterdir()) == [] and (kept / "theirs").read_text() == "x"
    # logind's folder: its session files read, never a FIFO beside them, which would wait for a writer.
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "12").write_text("UID=1500\nLEADER=260\nSTATE=closing\nCLASS=user\nSCOPE=session-12.scope\n")
    (sessions / "c3").write_text("UID=1500\nLEADER=261\nCLASS=user\nSCOPE=session-c3.scope\n")
    (sessions / "c4").write_text("UID=1500\nLEADER=262\nCLASS=manager\nSCOPE=session-c4.scope\n")
    os.mkfifo(sessions / "13")
    os.mkfifo(sessions / "12.ref")
    held = os.open(sessions / "13", os.O_RDONLY | os.O_NONBLOCK)
    writer = os.open(sessions / "13", os.O_WRONLY)
    os.write(writer, b"UID=1500\nLEADER=263\nCLASS=user\nSCOPE=session-13.scope\n")
    os.close(writer)
    try:
        assert verb._logind(str(sessions)) == [(1500, 260, "session-12.scope"), (1500, 261, "session-c3.scope")]
    finally:
        os.close(held)
    assert all(pid > 0 and aid != verb.UNSET for pid, aid in verb._audits().items())
    assert os.getpid() in verb._scoped() and verb.UNSET not in verb._loginuids().values()


HERE = ("192.0.2.1", "22")
ACCOUNT_S = (HERE, ("192.0.2.9", "40000"))
SERVED = (HERE, ("192.0.2.9", "40007"))


def _ending(monkeypatch, stubborn: set[int], name: str = "aw-auto") -> SimpleNamespace:
    """end's seams, a world of audit session ids (alive) to pids: the account's login 7 at 40000 (its sshd 300 and 301,
    root's 721 through sudo, 722, a forward of 301's) and its closing session 12 of another key, 731 and root's 732;
    a closing session 13 of the kept key (741); the person's at 40001 (8) and from 40000 to another address (10); the
    caller's own at 40004 (9); another service's; sshd's lines of the account name. Each pid ends on SIGTERM but those
    stubborn ignore, and on SIGKILL but 999; what was sent is said."""
    every = {ACCOUNT_S: {300, 301}, (HERE, ("192.0.2.9", "40001")): {320, 321}}
    every[(HERE, ("192.0.2.9", "40004"))] = {330, 331}
    every[(("2001:db8::1", "8080"), ("2001:db8::5", "40003"))] = set()
    every[(("192.0.2.2", "22"), ("192.0.2.9", "40000"))] = {350, 351}
    every[(("127.0.0.1", "41000"), ("127.0.0.1", "47000"))] = {301}
    alive: dict[int | None, set[int]] = {7: {300, 301, 721, 722, *stubborn}, 8: {320, 321}, 9: {330, 331}}
    alive.update({10: {350, 351}, 12: {731, 732}, 13: {741}})
    uids = {300: 0, 301: 1500, 320: 0, 321: 1000, 330: 0, 331: 1500, 350: 0, 351: 1000, 340: 0, 341: 1000, 342: 1500}
    uids |= {343: 1000, 344: 1000}
    sessions = [(1500, 300, "session-7.scope"), (1000, 320, "session-8.scope"), (1500, 330, "session-9.scope")]
    sessions += [(1500, 260, "session-c12.scope"), (1500, 270, "session-13.scope"), (1500, 275, "session-c16.scope")]
    lines = [(300, _accepted(1, 40000, name)), (250, _accepted(2, 40001, name)), (260, _accepted(3, 1, name))]
    lines += [(270, _accepted(2, 2, name)), (340, _accepted(2, 40007, name)), (265, _accepted(3, 3, name))]
    lines += [(266, _accepted(3, 4, name)), (275, _accepted(3, 5, name))]
    scopes: dict[str, int | set[int]] = {"session-7.scope": 7, "session-8.scope": 8, "session-9.scope": 9}
    scopes |= {"session-c12.scope": 12, "session-13.scope": 13, "session-c16.scope": set()}
    world = SimpleNamespace(sent=[], alive=alive, every=every, own={331, 330, 1}, capable=True, ssh=False)
    world.sessions, world.scopes, world.joining = sessions, scopes, set()

    def signalled(pid: int, number: int) -> None:
        world.sent.append((pid, number))
        alive[7] |= world.joining
        if pid not in (stubborn if number == verb.signal.SIGTERM else {999}):
            for each in alive.values():
                each.discard(pid)

    def scoped() -> dict[int, set[str]]:
        found: dict[int, set[str]] = {}
        for name, members in scopes.items():
            for pid in alive.get(members, set()) if isinstance(members, int) else members:
                found.setdefault(pid, set()).add(name)
        return found

    def still() -> dict:
        return {each: pids for each, pids in every.items() if not pids or pids & set().union(*alive.values())}

    monkeypatch.setattr(verb, "_owned", lambda: SimpleNamespace(pw_uid=1500))
    monkeypatch.setattr(verb, "ancestors", lambda pid: world.own)
    monkeypatch.setattr(verb, "_connections", still)
    monkeypatch.setattr(verb, "_audits", lambda: {pid: aid for aid, pids in alive.items() if aid for pid in pids})
    monkeypatch.setattr(verb, "_logind", lambda **_: sessions)
    monkeypatch.setattr(verb, "_scoped", scoped)
    loginuids = {pid: 1000 if aid in (8, 10) else 1500 for aid, pids in alive.items() if aid for pid in pids}
    world.loginuids = loginuids
    monkeypatch.setattr(verb, "_loginuids", lambda: loginuids | dict.fromkeys(world.joining | {336, 343}, 1500))
    monkeypatch.setattr(verb, "_capable", lambda: world.capable)
    monkeypatch.setattr(verb, "_over_ssh", lambda own: world.ssh)
    monkeypatch.setattr(verb, "_uid_of", uids.get)
    monkeypatch.setattr(verb, "_log", lambda pids: lines)
    monkeypatch.setattr(verb, "_signal", signalled)
    monkeypatch.setattr(verb, "SETTLE", 0.4)
    return world


@pytest.mark.parametrize(("stubborn", "found"), [({723}, {"ended": 2}), ({999}, None)])
def test_the_helper_ends_each_login_by_its_audit_session_closing_ones_too_and_says_one_that_stays(
    monkeypatch, stubborn, found
) -> None:
    world = _ending(monkeypatch, stubborn)
    if found is None:
        with pytest.raises(verb.Stop) as stopped:
            verb.end(frozenset({_print(2)}), True)
        assert (stopped.value.status, stopped.value.line) == (verb.FAILED, {"error": "left", "left": 1, "ended": 1})
    else:
        assert verb.end(frozenset({_print(2)}), True) == found
    terms = [pid for pid, number in world.sent if number == verb.signal.SIGTERM]
    assert terms == sorted({300, 301, 721, 722, 731, 732, *stubborn})
    assert (next(iter(stubborn)), verb.signal.SIGKILL) in world.sent and world.alive[7] == (stubborn & {999})
    assert world.alive[12] == set() and world.alive[13] == {741} and world.alive[9] == {330, 331}


ROADS = ["served", "kept", "caller", "unaudited", "unseen", "blind", "stubborn", "other", "joined", "session", "bare"]
ROADS += ["led", "foreign"]


@pytest.mark.parametrize("road", ROADS)
def test_the_helper_ends_nothing_of_a_login_it_cannot_tell_apart_or_see_and_kills_before_its_deadline(
    monkeypatch, road
) -> None:
    # H1: a login sharing its id with one its sshd serves (an sshd started from it, loginuid kept), another's or a kept
    # one of the account's, or with the caller, is refused whole, as one with no id; M2: no CAP_SYS_PTRACE, or no line
    # of the caller's sshd, sees nothing. Review 648: a process of another real uid in the login (P3), or one joining it
    # after its SIGTERM, refuses it before any SIGKILL; a session of the caller's id led by another (P2) is shared, and
    # one whose processes carry no id is unaudited. Review 651: a session led by a key to end whose id a held connection
    # of a kept key carries is shared (M1); a session holding only another loginuid's login is none (foreign).
    world = _ending(monkeypatch, {300} if road in ("stubborn", "joined") else set())
    if road in ("served", "kept"):
        world.every[SERVED] = {340, 341 if road == "served" else 342}
        world.alive[7] |= world.every[SERVED]
    elif road == "caller":
        world.own.add(335)
        world.alive[7].add(335)
    elif road == "unaudited":
        world.alive[7] -= {300, 301}
        world.alive[None] = {300, 301}
    elif road == "other":
        world.alive[7].add(343)
    elif road == "joined":
        world.joining.add(344)
    elif road == "session":
        world.alive[9].add(336)
        world.sessions.append((1500, 265, "session-c14.scope"))
        world.scopes["session-c14.scope"] = {336}
    elif road == "bare":
        world.alive[None] = {337}
        world.sessions.append((1500, 266, "session-c15.scope"))
        world.scopes["session-c15.scope"] = {337}
    elif road == "led":
        world.every[SERVED] = {340, 342}
        world.alive[12] |= world.every[SERVED]
    elif road == "foreign":
        world.alive[None] = {338}
        world.sessions.append((1500, 266, "session-c15.scope"))
        world.scopes["session-c15.scope"] = {338}
        world.loginuids[338] = 1000
    world.capable = road != "unseen"
    world.ssh = road == "blind"
    if road == "blind":
        del world.every[(HERE, ("192.0.2.9", "40004"))]
    clock = iter(range(0, 1000, 10))  # L: each read past SETTLE, SIGKILL is sent before the deadline is read.
    monkeypatch.setattr(verb, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda seconds: None))
    if road == "stubborn":
        assert verb.end(frozenset({_print(2)}), True) == {"ended": 2}
        assert (300, verb.signal.SIGKILL) in world.sent and world.alive[7] == set()
        return
    if road == "foreign":
        assert verb.end(frozenset({_print(2)}), True) == {"ended": 2}
        assert 338 not in {pid for pid, _ in world.sent} and world.alive[None] == {338}
        return
    with pytest.raises(verb.Stop) as stopped:
        verb.end(frozenset({_print(2)}), True)
    error = {"blind": "unseen", "bare": "unaudited", "unaudited": "unaudited", "unseen": "unseen"}.get(road, "shared")
    if road == "joined":
        assert world.sent and all(number == verb.signal.SIGTERM for _, number in world.sent) and 344 in world.alive[7]
        world.sent.clear()
    assert stopped.value.line["error"] == error and world.sent == [], stopped.value.line


def test_sessions_end_ends_the_caller_s_own_account_s_logins_of_the_keys_asked_alone_told_by_sshd_s_log(
    monkeypatch, capsys, tmp_path
) -> None:
    """Card L96: asked through main as root, on the caller's own account (me, its login's loginuid; no aw-auto there:
    review 741's K1, K2), the logins of the keys asked end, told by the lines its sshd logged; another key's login (12,
    13), a login by a password and a desktop's logind session (another SERVICE than sshd) stay, and the caller's own;
    read from logind's folder as the verb reads it. A certificate's login refuses it, named (L4); no loginuid, none."""
    real, caller = verb._logind, verb._caller
    world = _ending(monkeypatch, set(), name="me")
    password = (HERE, ("192.0.2.9", "40010"))
    world.every[password] = {380, 381}
    world.alive[14], world.alive[15] = {380, 381}, {391}
    world.loginuids |= {380: 1500, 381: 1500, 391: 1500}
    uids = {300: 0, 301: 1500, 320: 0, 321: 1000, 330: 0, 331: 1500, 350: 0, 351: 1000, 380: 0, 381: 1500, 391: 1500}
    monkeypatch.setattr(verb, "_uid_of", uids.get)
    world.scopes["session-c20.scope"] = 15
    lines = [(300, _accepted(1, 40000, "me")), (260, _accepted(3, 1, "me")), (270, _accepted(2, 2, "me"))]
    lines += [(380, "Accepted password for me from 192.0.2.9 port 40010 ssh2"), (275, _accepted(3, 5, "me"))]
    monkeypatch.setattr(verb, "_log", lambda pids: lines)
    folder = tmp_path / "sessions"
    folder.mkdir()
    services = {"session-c20.scope": "gdm-password"}
    for number, (uid, leader, scope) in enumerate([*world.sessions, (1500, 390, "session-c20.scope")]):
        service = services.get(scope, verb.SSHD_SERVICE)
        text = f"UID={uid}\nLEADER={leader}\nCLASS=user\nSCOPE={scope}\nSERVICE={service}\n"
        (folder / str(number)).write_text(text)
    monkeypatch.setattr(verb, "_logind", lambda **given: real(str(folder), **given))
    monkeypatch.setattr(verb, "_caller", lambda: (1500, "me"))

    def absent() -> None:
        raise verb.Stop(verb.IN_THE_WAY, {"error": "absent"})

    monkeypatch.setattr(verb, "_owned", absent)
    monkeypatch.setattr(verb.signal, "signal", lambda *given: None)
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    monkeypatch.setattr(verb.os, "geteuid", lambda: 0)
    assert verb.main("sessions", {"keys": [_print(1), _print(9)]}) == verb.DONE
    assert json.loads(capsys.readouterr().out) == {"ended": 1}
    assert sorted(pid for pid, _ in world.sent) == [300, 301, 721, 722], world.sent
    assert world.alive[7] == set() and world.alive[12] == {731, 732} and world.alive[13] == {741}
    assert world.alive[14] == {380, 381} and world.alive[15] == {391} and world.alive[9] == {330, 331}
    said = lines[3][1]
    assert verb.accepted(said, "me") is None and verb.accepted(said, "me", unkeyed=True) == (("192.0.2.9", "40010"), "")
    world.every[(HERE, ("192.0.2.9", "40011"))] = {382, 383}
    world.alive[16] = {382, 383}
    world.loginuids |= {382: 1500, 383: 1500}
    uids |= {382: 0, 383: 1500}
    cert = f"Accepted publickey for me from 192.0.2.9 port 40011 ssh2: ED25519-CERT {_print(1)} ID x (serial 1) CA"
    lines.append((382, f"{cert} ED25519 {_print(2)}"))
    with pytest.raises(verb.Stop) as stopped:
        verb.sessions(frozenset({_print(2)}))
    line = {"error": "unlogged", "left": 1, "logins": ["192.0.2.9 port 40011"]}
    assert (stopped.value.status, stopped.value.line) == (verb.FAILED, line) and world.alive[16] == {382, 383}
    assert verb.said_login(17, [], [(17, 390)], {390: "session-c20.scope"}) == "session-c20.scope"
    assert verb.said_login("session-c9.scope", [], [], {}) == "session-c9.scope"
    assert verb.said_login(17, [], [], {}) == "audit session 17"
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self" / "loginuid").write_text("0")
    assert caller(str(proc)) == (0, pwd.getpwuid(0).pw_name)
    (proc / "self" / "loginuid").write_text(str(verb.UNSET))
    with pytest.raises(verb.Stop) as stopped:
        caller(str(proc))
    assert (stopped.value.status, stopped.value.line) == (verb.FAILED, {"error": "unowned"})


def test_the_helper_s_drop_takes_the_grant_away_first_and_sweeps_before_userdel(monkeypatch, tmp_path) -> None:
    calls: list[object] = []
    entries = [pwd.struct_passwd(("aw-auto", "x", 1500, 1500, verb.COMMENT, str(tmp_path / "home"), "/bin/bash"))]
    ended = [False, True]

    def run(argv, seconds=verb.SECONDS):
        calls.append(" ".join(argv[:3]))
        entries[:] = [None] if argv[0] == "userdel" else entries
        return 0, b""

    monkeypatch.setattr(verb, "_entry", lambda named=verb.AUTOMATION: entries[0])
    monkeypatch.setattr(verb, "ancestors", lambda pid: {pid})
    monkeypatch.setattr(verb, "_uid_of", lambda pid: 0)
    monkeypatch.setattr(verb, "_unruled", lambda named=verb.AUTOMATION: calls.append("rule"))
    monkeypatch.setattr(verb, "exact", lambda entry, keys, sshd=verb.SSHD: calls.append(("keys", *keys)) or {})
    ended_of = verb._ended
    monkeypatch.setattr(verb, "_ended", lambda uid, aids: calls.append(("processes", *aids)) or ended.pop(0))
    audit_ids = verb._audit_ids
    monkeypatch.setattr(verb, "_audit_ids", lambda uid: {7})
    monkeypatch.setattr(verb, "processes", lambda uid: [])
    monkeypatch.setattr(verb, "owned_files", lambda top, uid, gid: calls.append(top) or [])
    monkeypatch.setattr(verb, "_group_of", lambda gid, named=verb.AUTOMATION: False)
    monkeypatch.setattr(verb, "SYSTEMD", str(tmp_path / "none"))
    monkeypatch.setattr(verb, "_run", run)
    grant = ["rule", "usermod --expiredate 1", ("keys",), ("processes", 7)]
    with pytest.raises(verb.Stop) as stopped:
        verb.drop()
    assert (stopped.value.line, calls) == ({"error": "processes", "left": 0}, grant)
    del calls[:]
    assert verb.drop() == {"dropped": True, "swept": 0}
    assert calls == [*grant, *verb.SWEPT, "userdel --remove aw-auto", *verb.SWEPT]
    # Review 648's item 5: userdel stopped by a process of the account's is said as processes.
    entry = pwd.struct_passwd(("aw-auto", "x", 1500, 1500, verb.COMMENT, str(tmp_path), "/bin/bash"))
    ended[:] = [True, True]
    monkeypatch.setattr(verb, "_entry", lambda named=verb.AUTOMATION: entry)
    monkeypatch.setattr(verb, "_run", lambda argv, seconds=verb.SECONDS: (1 if argv[0] == "userdel" else 0, b""))
    for found, stays in (({"error": "processes", "left": 1}, [5]), ({"error": "userdel"}, [])):
        monkeypatch.setattr(verb, "processes", lambda uid, stays=stays: stays)
        with pytest.raises(verb.Stop) as stopped:
            verb.drop()
        assert stopped.value.line == found
    # H1: the drop's logins are the ids a process of the account's loginuid carries (7, 12), never the caller's own
    # (16), nor the owner's login (9) that holds a process of the account's (sudo -u aw-auto) or another's (14).
    audits = {501: 7, 502: 9, 600: 7, 601: 7, 700: 9, 800: 12, 900: 14, 950: 16}
    living = set(audits)
    monkeypatch.setattr(verb, "_audits", lambda: {pid: aid for pid, aid in audits.items() if pid in living})
    loginuids = {501: 1500, 502: 1000, 600: 1500, 601: 1500, 700: 1000, 800: 1500, 900: 1000, 950: 1500}
    monkeypatch.setattr(verb, "_loginuids", lambda: loginuids)
    monkeypatch.setattr(verb, "ancestors", lambda pid: {950})
    assert audit_ids(1500) == {7, 12}
    # Even given the owner's id, the drop kills the account's processes and its logins' alone, never the owner's 700,
    # nor (review 651) the owner's 601 through an sshd without PAM, of the account's loginuid and the owner's real uid.
    monkeypatch.setattr(verb, "_uid_of", lambda pid: 1000 if pid == 601 else 0)
    killed: list[int] = []
    monkeypatch.setattr(verb, "processes", lambda uid: sorted(living & {501, 502}))
    monkeypatch.setattr(verb, "_signal", lambda pid, number: killed.append(pid) or living.discard(pid))
    monkeypatch.setattr(verb, "time", SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda seconds: None))
    assert ended_of(1500, {7, 9}) and killed == [501, 502, 600] and {601, 700} <= living


@pytest.mark.parametrize(
    ("road", "sent"),
    [
        ("own", "loginctl terminate-user aw-auto"),
        ("served", "systemctl stop user@1500.service"),
        ("bare", "systemctl stop user@1500.service"),
    ],
)
def test_the_helper_s_drop_stops_no_session_whose_scope_holds_another_s_login(
    monkeypatch, tmp_path, road, sent
) -> None:
    # Review 651's H1: terminate-user only where every process in the scopes of the account's sessions, any class, is
    # the account's (its uid, or its loginuid with its real uid or root's); the owner's login an sshd of the account's
    # serves, with PAM (served) or without (bare), keeps its session: the user manager stops and its runtime folder is
    # unmounted and removed instead, as stopping user-runtime-dir@ would stop the session's scope (systemd 259).
    calls: list[str] = []
    entries = [pwd.struct_passwd(("aw-auto", "x", 1500, 1500, verb.COMMENT, str(tmp_path / "home"), "/bin/bash"))]

    def run(argv, seconds=verb.SECONDS):
        calls.append(" ".join(argv))
        entries[:] = [None] if argv[0] == "userdel" else entries
        return 0, b""

    scopes = {501: {"session-7.scope"}, 600: {"session-7.scope"}, 800: {"user@1500.service"}, 900: {"session-9.scope"}}
    loginuids, uids = {501: 1500, 600: 1500, 900: 1000}, {501: 1500, 600: 0, 800: 1500, 900: 1000}
    if road != "own":
        scopes[700] = {"session-7.scope" if road == "served" else "session-c3.scope"}
        loginuids[700], uids[700] = (1000 if road == "served" else 1500), 1000
    sessions = [(1500, 501, "session-7.scope"), (1500, 800, "user@1500.service"), (1000, 900, "session-9.scope")]
    sessions.append((1500, 502, "session-c3.scope"))
    monkeypatch.setattr(verb, "_entry", lambda named=verb.AUTOMATION: entries[0])
    monkeypatch.setattr(verb, "ancestors", lambda pid: {pid})
    monkeypatch.setattr(verb, "_unruled", lambda named=verb.AUTOMATION: None)
    monkeypatch.setattr(verb, "exact", lambda entry, keys, sshd=verb.SSHD: {})
    monkeypatch.setattr(verb, "_audit_ids", lambda uid: {7})
    monkeypatch.setattr(verb, "_ended", lambda uid, aids: True)
    owned = [pid for pid, each in uids.items() if each == 1500]
    monkeypatch.setattr(verb, "processes", lambda uid: [] if entries[0] is None else owned)
    monkeypatch.setattr(verb, "_uid_of", uids.get)
    monkeypatch.setattr(verb, "_logind", lambda every=False: sessions if every else [])
    monkeypatch.setattr(verb, "_scoped", lambda: scopes)
    monkeypatch.setattr(verb, "_loginuids", lambda: loginuids)
    monkeypatch.setattr(verb, "owned_files", lambda top, uid, gid: [])
    monkeypatch.setattr(verb, "_group_of", lambda gid, named=verb.AUTOMATION: False)
    monkeypatch.setattr(verb, "SYSTEMD", str(tmp_path))
    monkeypatch.setattr(verb, "RUNTIME", str(tmp_path / "user"))
    (tmp_path / "user" / "1500" / "bus").mkdir(parents=True)
    monkeypatch.setattr(verb, "_run", run)
    assert verb.drop() == {"dropped": True, "swept": 0}
    unmounted = [f"umount --lazy {tmp_path}/user/1500"] if road != "own" else []
    assert [each for each in calls if each.startswith(("loginctl", "systemctl", "umount"))] == [sent, *unmounted]
    assert (tmp_path / "user" / "1500").exists() == (road == "own")


def test_a_rule_visudo_refuses_is_never_put_in_place(monkeypatch, tmp_path) -> None:
    asked: list[list[str]] = []
    folder = tmp_path / "sudoers.d"
    folder.mkdir()
    monkeypatch.setattr(verb, "SUDOERS", str(folder))
    monkeypatch.setattr(verb.os, "fchown", lambda *given: None)
    monkeypatch.setattr(verb, "_run", lambda argv, seconds=verb.SECONDS: asked.append(argv[:2]) or (1, b""))
    with pytest.raises(verb.Stop) as stopped:
        verb._rule()
    assert (stopped.value.status, stopped.value.line) == (verb.FAILED, {"error": "visudo"})
    assert asked == [["visudo", "-cf"]] and list(folder.iterdir()) == []
    monkeypatch.setattr(verb, "_run", lambda argv, seconds=verb.SECONDS: (0, b""))
    assert verb._rule() is True and (folder / verb.RULE).read_bytes() == verb.RULE_LINE
    assert verb._rule(verb.BOOTSTRAP) is True
    assert (folder / verb.BOOTSTRAP.rule).read_bytes() == b"aw-bootstrap ALL=(ALL:ALL) NOPASSWD: ALL\n"


def test_bootstrap_make_makes_control_on_s_bootstrap_account_as_make_makes_the_automation_one(
    monkeypatch, capsys
) -> None:
    """Card L20g: the helper's bootstrap verb, as root, makes aw-bootstrap by its own name, comment and rule, its expiry
    two days on, never none (review 687's H2); an account a hand-over closed, or one whose expiry passed, is refused
    with nothing run (H3), each in words of its own (review 692's L6)."""
    ran: list[list[str]] = []
    made: list[pwd.struct_passwd] = []
    comment = "agent-warehouse bootstrap"
    entry = pwd.struct_passwd(("aw-bootstrap", "x", 7, 7, comment, "/home/aw-bootstrap", "/bin/bash"))
    shadow = {1: "*", verb.EXPIRES: ""}

    def run(argv, seconds=verb.SECONDS):
        ran.append(list(argv))
        if argv[0] == "useradd":
            made.append(entry)
        if argv[:2] == ["usermod", "--expiredate"]:
            shadow[verb.EXPIRES] = argv[2]
        return 0, b"(ALL : ALL) NOPASSWD: ALL"

    def named(account_name):
        if made and account_name == "aw-bootstrap":
            return made[0]
        raise KeyError(account_name)

    rules: list[object] = []
    monkeypatch.setattr(verb.signal, "signal", lambda *given: None)
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    monkeypatch.setattr(verb.os, "geteuid", lambda: 0)
    monkeypatch.setattr(verb, "_run", run)
    monkeypatch.setattr(verb.pwd, "getpwnam", named)
    monkeypatch.setattr(verb, "_shadow_field", lambda at=1, named=verb.AUTOMATION: shadow[at])
    monkeypatch.setattr(verb, "_rule", lambda named=verb.AUTOMATION, given=b"": rules.append(named) or True)
    monkeypatch.setattr(verb, "exact", lambda found, keys, sshd=verb.SSHD: {"changed": True, "removed": 0, "left": 0})
    monkeypatch.setattr(verb.time, "time", lambda: 20000 * 86400 + 5)
    assert verb.main("bootstrap", {"keys": [PERSON]}) == verb.DONE
    line = json.loads(capsys.readouterr().out)
    useradd = ["useradd", "--create-home", "--user-group", "--shell", "/bin/bash", "--comment", comment, "aw-bootstrap"]
    expiry = ["usermod", "--expiredate", "20002", "aw-bootstrap"]
    assert ran == [useradd, expiry, ["sudo", "-n", "-l", "-U", "aw-bootstrap"]] and rules == [verb.BOOTSTRAP]
    assert line["made"] is True and line["changed"] == ["account", "expiry", "rule", "keys"]
    ran.clear()
    shadow[verb.EXPIRES] = "1"
    assert verb.main("bootstrap", {"keys": [PERSON]}) == verb.IN_THE_WAY
    assert json.loads(capsys.readouterr().out) == {"error": "closed"} and ran == [] and shadow[verb.EXPIRES] == "1"
    assert account.outcome(account.BOOTSTRAP_MAKE, _answer(4, {"error": "closed"})) == account.Refused(4, "closed")
    assert "sudo userdel" not in account.sentence(account.Refused(4, "closed"))
    shadow[verb.EXPIRES] = "19999"
    assert verb.main("bootstrap", {"keys": [PERSON]}) == verb.IN_THE_WAY
    assert json.loads(capsys.readouterr().out) == {"error": "expired"} and ran == []
    assert account.outcome(account.BOOTSTRAP_MAKE, _answer(4, {"error": "expired"})) == account.Refused(4, "expired")
    assert "sudo userdel -r aw-bootstrap" in account.sentence(account.Refused(4, "expired"))


def test_bootstrap_sends_the_helper_s_bootstrap_verb_with_the_keys_through_the_person_s_sudo(monkeypatch) -> None:
    """Review 687's M4 (fault A): account.bootstrap asks the helper's bootstrap-make, as root, with the keys given and
    the person's sudo password, never account-make."""
    sent: list[tuple[object, ...]] = []

    async def helper(job, target, name, *, asked, as_root, password, **_):
        sent.append((target, name, asked, as_root, password))
        if name == account.SESSIONS:
            return _answer(0, {"ended": 0})
        return _answer(0, {"made": True, "changed": ["account"], "removed": 0, "left": 0})

    monkeypatch.setattr(remote, "helper", helper)
    password = remote.Password(lambda: Secret("sudo"))
    found = asyncio.run(account.bootstrap(None, "target", (PERSON,), env={}, password=password))
    assert found == account.Made(True, ("account",), 0, 0)
    assert sent == [("target", account.BOOTSTRAP_MAKE, {"keys": [PERSON]}, True, password)]
    found = asyncio.run(account.sessions(None, "target", (_print(1), _print(2)), env={}, password=password))
    assert found == account.Ended(0)
    assert sent[1:] == [("target", account.SESSIONS, {"keys": [_print(1), _print(2)]}, True, password)]


def test_the_helper_s_verbs_refuse_what_they_do_not_take_and_never_run_unless_root(monkeypatch, capsys) -> None:
    monkeypatch.setattr(verb.signal, "signal", lambda *given: None)
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    monkeypatch.setattr(verb.os, "geteuid", lambda: 1000)
    assert verb.main("make", "odd") == verb.BAD and verb.main("make", {"keys": [PERSON]}) == verb.BAD
    assert capsys.readouterr().out.splitlines() == ['{"error": "bad-request"}', '{"error": "not-root"}']
    monkeypatch.setattr(verb.os, "geteuid", lambda: 0)
    for name, asked in (("make", {}), ("keys", {"keys": [PERSON, PERSON]}), ("end", {"keep": ["odd"]}), ("end", {})):
        assert verb.main(name, asked) == verb.BAD
    for name, asked in (("end", {"keep": [], "end": []}), ("drop", {"odd": 1}), ("odd", {}), ("bootstrap", {})):
        assert verb.main(name, asked) == verb.BAD
    for asked in ({"keys": ["odd"]}, {"key": _print(1)}, {"keys": _print(1)}, {"keys": [_print(1)], "end": []}, {}):
        assert verb.main("sessions", asked) == verb.BAD
    assert verb.main("sessions", {"keys": []}) == verb.BAD
    assert set(capsys.readouterr().out.splitlines()) == {'{"error": "bad-request"}'}


def _answer(status: int, *lines: object) -> remote.Answer:
    return remote.Answer(status, tuple(lines), "")


ANSWERS = [
    (account.MAKE, _answer(0, {"made": True, "changed": ["account", "rule"], "removed": 1, "left": 0}),
     account.Made(True, ("account", "rule"), 1, 0)),
    (account.KEYS, _answer(0, {"changed": False, "removed": 0, "left": 1}), account.Keyed(False, 0, 1)),
    (account.BOOTSTRAP_MAKE, _answer(0, {"made": True, "changed": ["account"], "removed": 0, "left": 0}),
     account.Made(True, ("account",), 0, 0)),
    (account.END, _answer(0, {"ended": 2}), account.Ended(2)),
    (account.SESSIONS, _answer(0, {"ended": 1}), account.Ended(1)),
    (account.SESSIONS, _answer(5, {"error": "unowned"}), account.Refused(5, "unowned")),
    (account.SESSIONS, _answer(0, {"ended": 1, "left": 0}), None),
    (account.SESSIONS, _answer(5, {"error": "unlogged", "left": 2, "logins": ["2001:db8::5 port 1", "c3.scope"]}),
     account.Refused(5, "unlogged", 2, (), ("2001:db8::5 port 1", "c3.scope"))),
    (account.END, _answer(5, {"error": "unlogged", "left": 1, "logins": ["audit session 7"]}),
     account.Refused(5, "unlogged", 1, (), ("audit session 7",))),
    (account.SESSIONS, _answer(5, {"error": "unlogged", "left": 1, "logins": ["a; rm -rf /"]}), None),
    (account.SESSIONS, _answer(5, {"error": "shared", "left": 1, "logins": ["audit session 7"]}), None),
    (account.SESSIONS, _answer(5, {"error": "unlogged", "left": 9, "logins": ["audit session 7"] * 9}), None),
    (account.SESSIONS, _answer(5, {"error": "unlogged", "left": 1, "logins": "audit session 7"}), None),
    (account.DROP, _answer(0, {"dropped": True, "swept": 3}), account.Dropped(True, 3)),
    (account.DROP, _answer(0, {"dropped": False}), account.Dropped(False)),
    (account.MAKE, _answer(4, {"error": "not-the-product-s"}), account.Refused(4, "not-the-product-s")),
    (account.END, _answer(5, {"error": "left", "left": 1, "ended": 1}), account.Refused(5, "left", 1)),
    (account.DROP, _answer(5, {"error": "left", "kinds": ["files"]}), account.Refused(5, "left", 0, ("files",))),
    (account.MAKE, _answer(5, {"error": "EACCES"}), account.Refused(5, "EACCES")),
    (account.DROP, _answer(5, {"error": "expire"}), account.Refused(5, "expire")),
    (account.MAKE, _answer(0, {"made": False, "changed": ["expiry"], "removed": 0, "left": 0}),
     account.Made(False, ("expiry",), 0, 0)),
    (account.END, _answer(5, {"error": "unmapped", "left": 1}), None),
    (account.MAKE, remote.NotRun("a password is required", sudo=True), account.SudoRefused("a password is required")),
    (account.MAKE, remote.NotAnswered("Permission denied (publickey)", False), account.NotReached(
        "Permission denied (publickey)")),
    (account.END, _answer(9), account.NotReached(account.TIMEOUT)),
    # Each answer of another shape, or a word it never says, is none to take.
    (account.MAKE, _answer(0, {"made": True, "changed": ["odd"], "removed": 0, "left": 0}), None),
    (account.MAKE, _answer(0, {"made": "yes", "changed": [], "removed": 0, "left": 0}), None),
    (account.KEYS, _answer(0, {"changed": True, "removed": -1, "left": 0}), None),
    (account.END, _answer(0, {"ended": True}), None),
    (account.END, _answer(0, {"ended": 1}, {"ended": 1}), None),
    (account.DROP, _answer(0, {"dropped": True, "swept": 1, "odd": 1}), None),
    (account.MAKE, _answer(4, {"error": "visudo"}), None),
    (account.MAKE, _answer(5, {"error": "odd"}), None),
    (account.DROP, _answer(5, {"error": "left", "kinds": ["odd"]}), None),
    (account.MAKE, _answer(7, {"error": "bad-request"}), None),
]  # fmt: skip


@pytest.mark.parametrize(("name", "answered", "found"), ANSWERS)
def test_each_answer_is_held_to_its_shape_and_its_fixed_words(name, answered, found) -> None:
    assert account.outcome(name, answered) == (found or account.NotReached(account.BAD_ANSWER))


def test_each_stop_is_said_and_what_a_verb_is_given_is_held_before_anything_starts() -> None:
    named = account.sentence(account.Refused(4, "not-the-product-s"))
    assert named == "it has an account aw-auto that agent-warehouse did not make"
    left = account.sentence(account.Refused(5, "left", 2))
    assert left == "2 of the logins it ended are not over: a connection or a process of theirs stays"
    unlogged = account.sentence(account.Refused(5, "unlogged", 1, (), ("192.0.2.9 port 40011",)))
    assert unlogged.startswith("1 of its logins have no line") and unlogged.endswith("holds): 192.0.2.9 port 40011")
    shared, unseen = (account.sentence(account.Refused(5, reason, 1)) for reason in ("shared", "unseen"))
    assert shared.startswith("1 of the logins to end share") and unseen.endswith("so it ended no session")
    kinds = account.sentence(account.Refused(5, "left", 0, ("home", "files")))
    assert kinds == "after userdel, its home, files still stand"
    assert account.sentence(account.SudoRefused("no")) == "sudo did not run it as root: no"
    errnos = set(account.errno.errorcode.values())
    assert set(account.WHY) == account.IN_THE_WAY | (account.FAILED - errnos) | account.BAD
    for given in ((), (PERSON, PERSON), ("odd",), (PERSON + "\n" + OTHER,)):
        with pytest.raises(account.runner.Refused):
            account.held_keys(given)
    own = SimpleNamespace(account="aw-auto")
    for call in (
        account.end(None, own, env={}, password=None),  # type: ignore[arg-type]
        account.end(None, own, keep=[], ending=[], env={}, password=None),  # type: ignore[arg-type]
        account.end(None, own, keep=["odd"], env={}, password=None),  # type: ignore[arg-type]
        account.drop(None, own, env={}, password=None),  # type: ignore[arg-type]
        account.sessions(None, own, ["odd"], env={}, password=None),  # type: ignore[arg-type]
        account.sessions(None, own, [], env={}, password=None),  # type: ignore[arg-type]
        account.sessions(None, own, _print(1), env={}, password=None),  # type: ignore[arg-type]
    ):
        with pytest.raises(account.runner.Refused):
            asyncio.run(call)


def test_an_opted_machine_s_configure_goes_as_the_account_for_the_system_the_keys_and_marker_as_the_person_else(
    monkeypatch,
) -> None:
    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="me")
    seen: list[tuple[str, str]] = []

    def at(name: str):
        async def recorded(self, reached, *given, **more):
            seen.append((name, reached.account))
            if name == "_layer_2" and self.as_root is not None:
                seen.append(("_layer_2 as root", self.as_root.account))
            return [] if name == "holding" else ()

        return recorded

    async def reach(self, account_: str = ""):
        return SimpleNamespace(account=account_ or self.target.user)

    async def remove_key(self, reached, *holds, person=None):
        seen.append(("remove", f"{reached.account}+{person.account if person else ''}"))

    monkeypatch.setattr(configure.Configuring, "_reach", reach)
    monkeypatch.setattr(configure.Configuring, "_remove_key", remove_key)
    for name in ("_holding", "_system", "_layer_2", "_tailscale", "_home", "_reader", "_finished", "_alias"):
        monkeypatch.setattr(configure.Configuring, name, at(name))
    for opted, person in ((dataclasses.replace(pi, automation="aw-auto"), "me"), (pi, "me")):
        made = object.__new__(configure.Configuring)
        plan = SimpleNamespace(parts=(*configure.SYSTEM_PARTS, *configure.LAYER_2), system_parts=configure.SYSTEM_PARTS)
        host = SimpleNamespace(home=SimpleNamespace(handed=None))
        given = {"target": opted, "plan": plan, "rules": object(), "late": "", "as_root": None, "host": host}
        for key, value in given.items():
            object.__setattr__(made, key, value)
        del seen[:]
        asyncio.run(made._machine())
        root = "aw-auto" if opted.automation else person
        assert ("_system", root) in seen and ("_finished", root) in seen and ("_holding", root) in seen
        assert ("remove", f"{root}+{person}") in seen, seen
        assert {who for name, who in seen if name in ("_layer_2", "_home", "_reader", "_alias")} == {person}, seen
        assert {who for name, who in seen if name == "_layer_2 as root"} == ({root} if opted.automation else set())


def test_a_taken_vm_s_configure_at_a_controller_reaches_it_once_as_the_account_and_acts_as_the_person_by_its_sudo(
    monkeypatch,
) -> None:
    """Card L43's third round (the sitting's step 6; L19c, L46s): a Proxmox VM with an automation account, configured at
    a controller, whose job holds the fleet key the hand-over put on that account alone, is reached once, as the
    account: layer 2 and the home go through its sudo as vm_user (Configuring.person, as_root), never a second reach as
    vm_user, which sshd would refuse; at a computer the person's own account is reached for them, as before."""
    vm = fleet.Target(
        kind=fleet.QEMU, name="m1", identity="u1", host="h", node="n", vmid=101, user="me", automation="aw-auto"
    )
    reached: list[str] = []
    seen: list[tuple[str, str, str, str]] = []

    def at(name: str):
        async def recorded(self, *given, **more):
            account_ = next((each.account for each in given if isinstance(each, SimpleNamespace)), "")
            root = self.as_root.account if self.as_root is not None else ""
            seen.append((name, account_, self.person, root))
            return {"_holding": [], "_left": True, "_system": ()}.get(name, ())

        return recorded

    async def reach(self, account_: str = ""):
        reached.append(account_)
        return SimpleNamespace(account=account_ or self.target.user)

    monkeypatch.setattr(configure.Configuring, "_reach", reach)
    monkeypatch.setattr(configure.Configuring, "_passed", lambda self: None)
    monkeypatch.setattr(configure.Configuring, "_automation", lambda self, found: found.automation)
    monkeypatch.setattr(configure.Configuring, "_say_late", lambda self: None)
    stood = ("_holding", "_left", "_remove_key", "_system", "_layer_2", "_tailscale", "_home", "_vm_reader", "_alias")
    for name in (*stood, "_still", "_record"):
        monkeypatch.setattr(configure.Configuring, name, at(name))
    found = SimpleNamespace(automation="aw-auto", keyed=True, joined=(), switched_off=())
    plan = SimpleNamespace(parts=configure.LAYER_2[:-1], system_parts=(), remove_key="", agent=False)
    for handed, wanted in ((SimpleNamespace(controller="c"), ["aw-auto"]), (None, ["aw-auto", ""])):
        made = object.__new__(configure.Configuring)
        host = SimpleNamespace(home=SimpleNamespace(handed=handed), environ={}, values={})
        given = {"target": dataclasses.replace(vm, running=True), "plan": plan, "rules": None, "host": host}
        for key, value in {**given, "late": "", "as_root": None, "person": ""}.items():
            object.__setattr__(made, key, value)
        del reached[:], seen[:]
        asyncio.run(made._change(found))
        assert reached == wanted, (handed, reached)
        layer = {(account_, person, root) for name, account_, person, root in seen if name == "_layer_2"}
        assert layer == ({("aw-auto", "me", "aw-auto")} if handed else {("me", "", "")}), (handed, seen)
        assert {account_ for name, account_, *_ in seen if name in ("_home", "_alias")} == {wanted[-1] or "me"}, seen


def test_remove_key_at_a_controller_takes_the_key_off_the_person_s_account_through_the_automation_account_s_sudo(
    monkeypatch,
) -> None:
    """Card L46s, review 708's H1 (its probe P2): --remove-key of an opted machine at a controller, whose job logs in as
    aw-auto alone, reads and takes the key off the person's account through aw-auto's sudo (keylines' person), and says
    the person's file; at a computer the person's account is reached as itself."""
    pi = fleet.Target(
        kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="me", automation="aw-auto"
    )
    fingerprint = "SHA256:" + "A" * 43
    file = ".ssh/authorized_keys"
    asked: list[tuple[str, str, str]] = []
    said: list[str] = []

    async def holding(job_, target, fingerprint_, *, person="", **more):
        asked.append(("holding", target.account, person))
        lines = (SimpleNamespace(fingerprint=fingerprint_),) if (person or target.account) == "me" else ()
        listed = SimpleNamespace(files=(SimpleNamespace(file=file),), lines=lines, said=lambda name: ())
        return SimpleNamespace(fingerprint=fingerprint_, listed=listed, lines=lines)

    async def remove(job_, target, *, person="", **more):
        asked.append(("remove", target.account, person))
        return SimpleNamespace(files=(SimpleNamespace(state="removed", file=file, count=1),), said=lambda name: ())

    async def reach(self, account_: str = ""):
        return SimpleNamespace(account=account_ or self.target.user)

    async def nothing(self, *given, **more):
        return None

    monkeypatch.setattr(configure.keylines, "holding", holding)
    monkeypatch.setattr(configure.keylines, "remove", remove)
    monkeypatch.setattr(configure.report, "say", lambda ctx, key, stage, text, how: said.append(text))
    monkeypatch.setattr(configure.Configuring, "_reach", reach)
    monkeypatch.setattr(configure.Configuring, "step", lambda self, *given, **more: None)
    monkeypatch.setattr(configure.Configuring, "password", lambda self: None)
    monkeypatch.setattr(configure.Configuring, "_settings", lambda self: {})
    for name in ("_system", "_layer_2", "_tailscale", "_home", "_reader", "_finished", "_alias"):
        monkeypatch.setattr(configure.Configuring, name, nothing)
    for handed, wanted in ((SimpleNamespace(controller="c"), ("aw-auto", "me")), (None, ("me", ""))):
        made = object.__new__(configure.Configuring)
        plan = SimpleNamespace(parts=(), system_parts=(), remove_key=fingerprint)
        host = SimpleNamespace(home=SimpleNamespace(handed=handed), environ={})
        given = {"target": pi, "plan": plan, "rules": object(), "late": "", "as_root": None, "host": host}
        for key, value in {**given, "ctx": SimpleNamespace(job=None)}.items():
            object.__setattr__(made, key, value)
        del asked[:], said[:]
        asyncio.run(made._machine())
        assert asked == [("holding", *wanted), ("holding", "aw-auto", ""), ("remove", *wanted)], asked
        taken = configure.KEY_TAKEN_OFF.format(name="pi", fingerprint=fingerprint, s="s", taken=f"1 line of ~me/{file}")
        assert said == [taken], said


def test_configure_at_a_controller_puts_the_read_job_s_line_on_the_person_through_the_login_and_none_at_a_computer(
    monkeypatch,
) -> None:
    """Card L84: a configure at a controller puts the read job's line (keylines.add_reader, the probe key's the host
    carries) on the person's account, through aw-auto's sudo where the run logs in as it, in the workspace, naming the
    fleet and the control VM's own ID; a copy commented out is said, and an owner's change taken out (review 718's
    L2), a line not put on fails the machine; a person or folder the gate's words refuse is said, nothing asked and
    nothing failed (H2); at a computer nothing is asked."""
    from claude_vm.guest import keylines

    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="me")
    probe = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZha2UtcmVhZGVyLWtleS1mb3ItdGhlLXRlc3Rz"
    asked: list[tuple[str, ...]] = []
    said: list[str] = []
    answers = [keylines.Added(".ssh/authorized_keys", "added", keylines.SSHD, narrowed=1),
               keylines.File("k", "declined"), keylines.NotReached("Connection closed")]  # fmt: skip

    async def add_reader(job_, target, key, *, person="", **given):
        asked.append((target.account, person, given["fleet"], given["controller"], given["folder"], key.data))
        return answers.pop(0)

    monkeypatch.setattr(configure.keylines, "add_reader", add_reader)
    monkeypatch.setattr(configure.report, "say", lambda ctx, key, stage, text, how: said.append(text))
    monkeypatch.setattr(configure.Configuring, "password", lambda self: None)
    ours, at = SimpleNamespace(controller="c"), "/home/me/projects"
    root = dataclasses.replace(pi, user="root")
    for handed, reached, target, workspace in (
        (ours, "aw-auto", pi, at), (ours, "me", pi, at), (ours, "me", pi, at), (None, "me", pi, at),
        (ours, "root", root, "/root/projects"), (ours, "me", pi, "/home/me/my work"),
    ):  # fmt: skip
        made = object.__new__(configure.Configuring)
        host = SimpleNamespace(home=SimpleNamespace(handed=handed), environ={}, reader=probe)
        host.fleet = SimpleNamespace(fleet="f")
        given = {"target": target, "host": host, "workspace": workspace, "ctx": SimpleNamespace(job=None)}
        for key, value in given.items():
            object.__setattr__(made, key, value)
        try:
            asyncio.run(made._reader(SimpleNamespace(account=reached)))
        except configure.Failed as failed:
            said.append(str(failed))
    words = ("c", "/home/me/projects", probe.split()[1])
    assert asked == [("aw-auto", "me", "f", *words), ("me", "", "f", *words), ("me", "", "f", *words)], asked
    unread = configure.UNREAD_LINE.format(name="pi", person="me", why="Connection closed")
    narrowed = configure.READ_NARROWED.format(name="pi", count=1, file=".ssh/authorized_keys", person="me")
    words = {"root": reader.unreadable("root", "/"), "me": reader.unreadable("me", "/home/me/my work")}
    untaken = [configure.READ_UNTAKEN.format(name="pi", person=one, why=why) for one, why in words.items()]
    declined = configure.READ_DECLINED.format(name="pi", file="k", person="me")
    assert all(words.values()) and said == [narrowed, declined, unread, *untaken], said


def test_a_helper_verb_as_the_person_goes_through_the_logged_in_account_s_sudo_never_as_root(
    monkeypatch, tmp_path
) -> None:
    """Card L46s, review 708's H1: keylines' person reaches remote.helper, whose verb then runs as that account
    through the login's sudo (remote.person_command), and a verb as root and as a person at once is refused."""
    from claude_vm.guest import keylines

    ran: list[list[str]] = []
    helped: list[tuple[str, object, str]] = []

    class Stop(Exception):
        pass

    async def run(job_, target, argv, *given, **more):
        ran.append(list(argv))
        raise Stop

    async def helper(job_, target, verb_, *, asked=None, person="", **more):
        helped.append((verb_, asked, person))
        raise Stop

    me = runner.Target(
        identity="agent-warehouse-machine-pi",
        address="192.0.2.40",
        account="aw-auto",
        control_dir=tmp_path,
        known_hosts=tmp_path / "known_hosts",
    )
    monkeypatch.setattr(remote.runner, "run", run)
    with pytest.raises(Stop):
        asyncio.run(remote.helper(None, me, keylines.LIST, asked={}, as_root=False, env={}, person="me"))
    assert ran[0][:6] == [remote.SUDO, "-n", "-u", "me", "-H", "--"], ran
    with pytest.raises(runner.Refused):
        asyncio.run(remote.helper(None, me, keylines.LIST, asked={}, env={}, person="me"))
    monkeypatch.setattr(keylines.remote, "helper", helper)
    offered = SimpleNamespace(fingerprints=frozenset(), unread=())
    monkeypatch.setattr(keylines, "_offered", lambda *given: _settled(offered))
    listed = keylines.Listed(files=(keylines.File(".ssh/authorized_keys", "read"),), lines=(), source="", unread=())
    given = keylines.Given(("SHA256:" + "A" * 43,))
    with pytest.raises(Stop):
        asyncio.run(keylines.remove(None, me, name="pi", given=given, listed=listed, env={}, person="me"))
    assert [(verb_, cast("dict[str, object]", asked)["account"], person) for verb_, asked, person in helped] == [
        (keylines.REMOVE, "me", "me")
    ], helped


def test_holding_as_the_person_asks_sshd_for_the_person_s_files_and_lists_them_as_the_person(
    monkeypatch, tmp_path
) -> None:
    """Card L46s, review 712's M-A: keylines.holding with person, as --remove-key reads at a controller, asks sshd -T as
    root for the person's files (keylines-files) and reads them as the person through the login's sudo
    (keylines-list), the connection read as the login itself: never aw-auto's files, which hold no such key."""
    from claude_vm.guest import keylines

    helped: list[tuple[str, object, str, bool]] = []
    words = (".ssh/authorized_keys",)
    listed = keylines.Listed(files=(keylines.File(words[0], "read"),), lines=(), source="", unread=())

    async def helper(job_, target, verb_, *, asked=None, person="", as_root=True, **more):
        account_ = asked.get("account") if isinstance(asked, dict) else None
        helped.append((verb_, account_, person, as_root))
        return SimpleNamespace()

    async def nothing(*given, **more):
        return {}

    offered = SimpleNamespace(fingerprints=frozenset(), unread=())
    monkeypatch.setattr(keylines.remote, "helper", helper)
    monkeypatch.setattr(keylines, "_shown", nothing)
    monkeypatch.setattr(keylines, "_offered", lambda *given: _settled(offered))
    monkeypatch.setattr(keylines, "connection_outcome", lambda outcome: None)
    monkeypatch.setattr(keylines, "files_outcome", lambda outcome: (words, "sshd", False))
    monkeypatch.setattr(keylines, "listed_outcome", lambda *given: listed)
    me = runner.Target(
        identity="agent-warehouse-machine-pi",
        address="192.0.2.40",
        account="aw-auto",
        control_dir=tmp_path,
        known_hosts=tmp_path / "known_hosts",
    )
    held = asyncio.run(keylines.holding(None, me, "SHA256:" + "A" * 43, name="pi", env={}, person="me"))
    assert held.lines == () and helped == [
        (keylines.CONNECTION, None, "", False),
        (keylines.FILES, "me", "", True),
        (keylines.LIST, "me", "me", False),
    ], helped


async def _settled(value: object) -> object:
    return value


def test_an_automation_account_not_made_as_itself_is_tried_again_through_the_person_alone_never_itself_again(
    monkeypatch,
) -> None:
    """Card L46s, review 708's L3: _automated's second try goes through the person's account and its sudo, and where
    the run reaches the machine as aw-auto alone (a controller's job, deploy._acting) none is made."""
    from claude_vm.engine import deploy

    pi = fleet.Target(
        kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="me", automation="aw-auto"
    )
    tried: list[str] = []

    async def make(job_, target, keys, *, env, password):
        tried.append(target.account)
        return account.NotReached("it did not answer")

    async def targets(found):
        return [SimpleNamespace(account=each.user) for each in found]

    keys = {"vm_ssh_public_keys": SimpleNamespace(value=[PERSON])}
    monkeypatch.setattr(configure, "listed_settings", lambda host, target: keys)
    monkeypatch.setattr(configure, "sudo_password", lambda host, target: None)
    monkeypatch.setattr(account, "make", make)
    host, route = SimpleNamespace(environ={}), SimpleNamespace(targets=targets)
    for at, wanted in (("aw-auto", ["aw-auto"]), ("me", ["aw-auto", "me"])):
        del tried[:]
        run = SimpleNamespace(job=None)
        made_ = asyncio.run(deploy._automated(run, host, route, pi, SimpleNamespace(account=at), controllers=False))
        assert made_[0] is None and tried == wanted, (made_, tried)


def test_a_step_s_acts_as_root_go_through_the_context_s_root_and_the_rest_as_its_account(monkeypatch, tmp_path) -> None:
    ran: list[tuple[str, str]] = []

    async def as_account(job_, target, *given):
        ran.append(("account", target.account))
        return "done"

    async def as_root(job_, target, *given, **more):
        ran.append(("root", target.account))
        return "done"

    monkeypatch.setattr(step.runner, "run", as_account)
    monkeypatch.setattr(step.remote, "run_as_root", as_root)
    me = runner.Target(
        identity="agent-warehouse-machine-pi",
        address="192.0.2.40",
        account="me",
        control_dir=tmp_path,
        known_hosts=tmp_path / "known_hosts",
    )
    own = dataclasses.replace(me, account="aw-auto")
    running = SimpleNamespace(is_set=lambda: False)
    for root, expected in ((own, "aw-auto"), (None, "me")):
        ctx = step.Context(object(), me, "pi", {}, {}, running, root=root)  # type: ignore[arg-type]
        del ran[:]
        for as_root_ in (False, True):
            asyncio.run(ctx.run(["id"], as_root=as_root_, limits=runner.Limits(seconds=5)))
        assert ran == [("account", "me"), ("root", expected)]


# ---------------------------------------------------------------- the keys made exact (item 1) ----


def test_the_keys_are_made_exact_over_every_file_sshd_names_and_one_outside_the_home_is_left(tmp_path) -> None:
    home, outside = tmp_path / "home", tmp_path / "outside"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh").chmod(0o755)
    outside.mkdir()
    (home / ".ssh" / "authorized_keys").write_text(f"{OTHER}\n{PERSON}\n")
    (home / ".ssh" / "authorized_keys2").write_text(f"{PERSON}\n")
    (outside / "aw-auto").write_text(f"{PERSON}\n")
    sshd = tmp_path / "sshd"
    words = f".ssh/authorized_keys %h/.ssh/authorized_keys2 {outside}/%u .ssh/authorized_keys"
    sshd.write_text(f"#!/bin/sh\necho 'authorizedkeysfile {words}'\n")
    sshd.chmod(0o755)
    entry = pwd.struct_passwd(("aw-auto", "x", os.getuid(), os.getgid(), verb.COMMENT, str(home), "/bin/bash"))
    assert verb.exact(entry, [CONTROLLER], str(sshd)) == {"changed": True, "removed": 1, "left": 1}
    keys = home / ".ssh" / "authorized_keys"
    assert keys.read_text() == f"{CONTROLLER}\n" and oct(keys.stat().st_mode & 0o777) == "0o600"
    assert oct((home / ".ssh").stat().st_mode & 0o777) == "0o700"
    assert not (home / ".ssh" / "authorized_keys2").exists() and (outside / "aw-auto").exists()
    assert sorted(os.listdir(home / ".ssh")) == ["authorized_keys"]
    assert verb.exact(entry, [CONTROLLER], str(sshd)) == {"changed": False, "removed": 0, "left": 1}
    sshd.write_text("#!/bin/sh\necho 'authorizedkeysfile /etc/ssh/keys/%u'\n")
    with pytest.raises(verb.Stop) as stopped:
        verb.exact(entry, [CONTROLLER], str(sshd))
    assert stopped.value.line == {"error": "first-outside-home"}


# ---------------------------------------------------------------- against stand-in machines ----


def _opted(made, found: dict) -> dict:
    """found, listed stand-ins, opted in to the account in machines.yml, each taking aw-auto, and the keys the account
    is given listed in the fleet's settings."""
    where = paths.home(REPO)
    text = (paths.fleet_dir(where) / machines.FILE).read_text()
    for name in found:
        user = f"  user: {found[name].account}\n"
        text = text.replace(user, f"{user}  automation: true\n", 1)
    (paths.fleet_dir(where) / machines.FILE).write_text(text)
    settings = paths.fleet_dir(where) / "settings.yml"
    kept = settings.read_text() if settings.exists() else ""
    settings.write_text(kept + f"vm_ssh_public_keys: [{PERSON!r}]\n")
    for one in found.values():
        also_takes(made.root, one, "aw-auto", line=PERSON)
    return found


def test_an_opted_machine_s_adoption_makes_the_account_through_the_person_s_sudo_then_marks_it_as_the_account(
    made, job, engine_guard, monkeypatch
) -> None:
    machines_ = _opted(made, _listed(made, "pi"))
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines_)
    mine, owner = _fleet_id(), machines_["pi"].account
    made_calls: list[tuple[str, list[str], bool]] = []
    answers: list[object] = []
    writes: list[str] = []
    written = marker.write

    async def make(job_, target, keys, *, env, password):
        made_calls.append((target.account, list(keys), password is not None))
        return answers.pop(0)

    failing: list[object] = []

    async def write(job_, target, *given, **more):
        writes.append(target.account)
        return failing.pop() if failing else await written(job_, target, *given, **more)

    monkeypatch.setattr(account, "make", make)
    monkeypatch.setattr(marker, "write", write)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    # The first: aw-auto refuses the login, so the account is made through the person's sudo, then the marker as it.
    answers[:] = [account.NotReached("Permission denied (publickey)"), account.Made(True, ("account",), 1, 0)]
    first = _adopting(job, mine, "pi", adopt=True)
    assert [each.outcome for each in first.decisions] == [adoption.Outcome.ADOPT] and first.failed == 0
    assert made_calls == [("aw-auto", [PERSON], False), (owner, [PERSON], True)]
    assert writes == ["aw-auto"] and _marker(machines_["pi"]).read_bytes() == _three("pi", mine)
    said = " ".join(_reports(heard))
    assert "pi: the automation account aw-auto was made through" in said and "only pi's console is left" in said
    # The second: aw-auto answers and is made whole as itself; nothing is asked of the person's sudo, nothing said.
    del made_calls[:], heard[:]
    answers[:] = [account.Made(False, (), 0, 0)]
    again = _adopting(job, mine, "pi")
    assert [each.outcome for each in again.decisions] == [adoption.Outcome.CHANGE] and again.failed == 0
    assert made_calls == [("aw-auto", [PERSON], False)] and "aw-auto was made" not in " ".join(_reports(heard))
    # A lost rule: aw-auto's sudo -n refused, so it is made whole through the person's sudo again; two files of keys
    # sshd reads for it outside its home are said.
    del made_calls[:], heard[:]
    answers[:] = [account.SudoRefused("a password is required"), account.Made(False, ("rule",), 0, 2)]
    lost = _adopting(job, mine, "pi")
    assert lost.failed == 0 and made_calls == [("aw-auto", [PERSON], False), (owner, [PERSON], True)]
    outside = "opened by the keys vm_ssh_public_keys lists and by any key in the 2 file(s) its sshd also reads keys"
    assert outside in " ".join(" ".join(each.split()) for each in _reports(heard)), _reports(heard)
    # An account of that name the product did not make: refused by name, the marker left as it was.
    _planted(machines_, pi=b"")
    _marker(machines_["pi"]).unlink()
    del made_calls[:], heard[:], writes[:]
    refused = account.Refused(4, "not-the-product-s")
    answers[:] = [refused, refused]
    third = _adopting(job, mine, "pi", adopt=True)
    assert third.failed == 1 and writes == [] and not _marker(machines_["pi"]).exists()
    said = " ".join(_reports(heard))
    assert "pi: machines.yml opts it in to the automation account aw-auto, which could not be made whole" in said
    assert "it has an account aw-auto that agent-warehouse did not make" in said, said
    # Made, then the marker not written: what was made is said, and the release that removes it.
    del made_calls[:], heard[:], writes[:]
    answers[:] = [account.NotReached("Permission denied (publickey)"), account.Made(True, ("account",), 0, 1)]
    failing.append(marker.Refused(5, "EROFS"))
    fourth = _adopting(job, mine, "pi", adopt=True)
    said = " ".join(" ".join(each.split()) for each in _reports(heard))
    assert fourth.failed == 1 and writes == ["aw-auto"] and not _marker(machines_["pi"]).exists()
    assert "its marker could not be written, so it was not taken into this fleet; only the automation account" in said
    assert "and aw release pi removes it: EROFS" in said and "lists and by any key in the 1 file(s)" in said, said


def test_a_release_removes_the_account_before_its_marker_whatever_failed_and_an_unopted_one_the_product_made(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    machines_ = _opted(made, _release_listed(made, pi={}))
    pi = machines_["pi"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _release_stood(monkeypatch, machines_)
    _seams(monkeypatch, pi)
    passwd = tmp_path / "passwd"
    monkeypatch.setattr(release, "PASSWD", str(passwd))
    dropped: list[tuple[str, bool, bool]] = []
    answers: list[object] = []

    async def drop(job_, target, *, env, password, become_exe):
        dropped.append((target.account, password is not None, _marker(pi).exists()))
        return answers.pop(0)

    monkeypatch.setattr(account, "drop", drop)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    asked: list[str] = []

    async def answered(ctx, question, default, *rest, machine=None, **more):
        asked.append(" ".join(question.split()))
        return "pi"

    monkeypatch.setattr(ask, "ask", answered)

    def released(answer: object, status: int, clause: str, terminal: bool = False) -> list[str]:
        _planted(machines_, pi=_three("pi", _fleet_id()))
        del dropped[:], heard[:], asked[:]
        answers[:] = [answer] if answer else []
        assert _releasing(job, "pi", terminal=terminal) == (status, []), " ".join(_reports(heard))[-2000:]
        said = " ".join(" ".join(each.split()) for each in _reports(heard))
        assert clause in said and _marker(pi).exists() == (status != EXITS["done"]), said
        return [each.text for each in heard if each.kind == "step" and "outcome" not in each.data]

    removed = f"{release.AUTOMATION}: removed, with its home and its sudo rule"
    for answer, status, clause, terminal in (
        (account.Dropped(True, 3), EXITS["done"], f"{removed} (3 of its files swept", True),
        (account.Refused(5, "left", 0, ("files",)), EXITS["failed"], "not removed (after userdel, its files", False),
        (account.Refused(4, "not-the-product-s"), EXITS["done"], f"{release.AUTOMATION}: {release.NOT_OURS}", False),
    ):
        steps = released(answer, status, clause, terminal)
        assert dropped == [(pi.account, True, True)]
        assert not terminal or "the automation account aw-auto: its sudo" in asked[0], asked
        assert steps.index(release.UNMARK) == steps.index(release.ACCOUNT_STEP) + 1, steps
    # No longer opted in: its passwd line, read as the person, decides; one the product did not make is left without a
    # word, its question never naming the account, and an unread file (M2) removes it as the product's.
    listed = paths.fleet_dir(paths.home(REPO)) / machines.FILE
    listed.write_text(listed.read_text().replace("  automation: true\n", ""))
    passwd.write_text("root:x:0:0:root:/root:/bin/bash\naw-auto:x:1500:1500:Someone:/home/aw-auto:/bin/bash\n")
    steps = released(None, EXITS["done"], "", True)
    assert dropped == [] and release.ACCOUNT_STEP not in steps and "aw-auto" not in asked[0], (steps, asked)
    passwd.unlink()
    released(account.Dropped(True, 0), EXITS["done"], f"{removed} (0 of its files swept", True)
    assert dropped == [(pi.account, True, True)] and f"aw-auto{release.WHERE_MADE}:" in asked[0], asked

    # The product's, and a step before it failed: the account is removed all the same, and the marker kept.
    async def refused(*given) -> None:
        raise OSError("Read-only file system")

    monkeypatch.setattr(aliases, "_cut_ours", refused)
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("pi", _fleet_id()))
    passwd.write_text(f"aw-auto:x:1500:1500:{account.COMMENT}:/home/aw-auto:/bin/bash\n")
    released(account.Dropped(True, 1), EXITS["failed"], f"{removed} (1 of its files swept")
    assert dropped == [(pi.account, True, True)]
