"""The automation account aw-auto of an adopted machine, as a named opt-in (card L20d, experiment X73):
lib/claude_vm/guest/account.py and guest/helper/account.py, fleet/machines.py's automation, engine/deploy.py's
`_automated`, engine/configure.py's machine and engine/release.py's `account_dropped`;
docs/architecture/engine/10-guest.md §16.10. Root's half, the verbs on a real sshd, sudo, systemd, logind and
userdel, is the `account` scenario's (molecule/account/driver.py), X73's five items among it.

In this process: the account's one name, its rule and its comment, the same in the engine and the helper; the
listed machine's target carrying it where machines.yml opts in; the question's plan and the take-over sentence; the
helper's readers of sshd's log, of ss's connections, of the shadow file and of the keys asked, a connection of no
logged key refusing the ending (unlogged); each answer held to its shape and said; configure's machine reached as the
account for the system layer, the keys and the marker, and as the person for layer 2, the home and the alias. With a
stand-in sshd -T: the keys made exact over every file it names (item 1), each other in the home removed and one
outside named and left, a second run changing nothing. Against F30's stand-in machines: an opted machine's adoption
makes the account through the person's sudo before its marker, then writes the marker as it, and says the plan; a
second run makes it whole as itself; an account of that name the product did not make is refused by name, its marker
unwritten; a release removes it through the person's account after its marker (item 5), keeps it where a step before
failed, and fails where any of it is left.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import os
import pwd
import struct
from pathlib import Path
from types import SimpleNamespace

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
from claude_vm.guest import account, bundle, marker, remote
from claude_vm.guest.helper import account as verb
from claude_vm.guest.layer2 import step
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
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
    for name in (account.MAKE, account.KEYS, account.END, account.DROP):
        packed = bundle.sources(name)
        assert "account" in packed and "ansible.module_utils.keylines_read" in packed, sorted(packed)
        assert not {"marker", "keylines", "runlock"} & set(packed), sorted(packed)
    assert verb.product_s(pwd.struct_passwd(("aw-auto", "x", 1, 1, verb.COMMENT, "/home/aw-auto", "/bin/bash")))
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


def test_the_helper_reads_sshd_s_logins_ss_s_connections_the_shadow_file_and_the_keys_asked() -> None:
    log = "\n".join(
        (
            f"Accepted publickey for aw-auto from 192.0.2.9 port 40000 ssh2: ED25519 {_print(3)}",
            f"Accepted publickey for me from 192.0.2.9 port 40001 ssh2: ED25519 {_print(1)}",
            f"Accepted publickey for aw-auto from ::ffff:192.0.2.9 port 40002 ssh2: ED25519 {_print(1)}",
            f"Accepted publickey for aw-auto from 2001:db8::5 port 40003 ssh2: ED25519 {_print(2)}",
            "Accepted password for aw-auto from 192.0.2.9 port 40004 ssh2",
            f"Accepted publickey for aw-auto from 192.0.2.9 port 40000 ssh2: ED25519 {_print(2)}",
        )
    )
    logins = verb.accepted(log)
    assert logins == {
        ("192.0.2.9", "40000"): _print(2),
        ("192.0.2.9", "40002"): _print(1),
        ("2001:db8::5", "40003"): _print(2),
    }
    ss = "\n".join(
        (
            "ESTAB 0 0 192.0.2.1:22 192.0.2.9:40000"
            ' users:(("sshd-session",pid=301,fd=4),("sshd-session",pid=300,fd=4))',
            'ESTAB 0 0 [::ffff:192.0.2.1]:22 [::ffff:192.0.2.9]:40002 users:(("sshd",pid=310,fd=4))',
            'ESTAB 0 0 [2001:db8::1]:22 [2001:db8::5]:40003 users:(("bash",pid=9,fd=4))',
            'TIME-WAIT 0 0 192.0.2.1:22 192.0.2.9:40009 users:(("sshd",pid=320,fd=4))',
        )
    )
    assert verb.established(ss) == {
        ("192.0.2.9", "40000"): {300, 301},
        ("192.0.2.9", "40002"): {310},
        ("2001:db8::5", "40003"): set(),
    }
    peers = set(logins)
    assert verb.chosen(logins, peers, frozenset({_print(2)}), True) == {("192.0.2.9", "40002")}
    ended = {("192.0.2.9", "40000"), ("2001:db8::5", "40003")}
    assert verb.chosen(logins, peers, frozenset({_print(2)}), False) == ended
    with pytest.raises(verb.Stop) as stopped:
        verb.chosen(logins, {*peers, ("192.0.2.7", "5")}, frozenset(), True)
    assert (stopped.value.status, stopped.value.line) == (verb.FAILED, {"error": "unlogged", "left": 1})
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
    verb.swept(found)
    assert list(top.iterdir()) == [] and (kept / "theirs").read_text() == "x"


def test_the_helper_s_verbs_refuse_what_they_do_not_take_and_never_run_unless_root(monkeypatch, capsys) -> None:
    monkeypatch.setattr(verb.signal, "signal", lambda *given: None)
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    monkeypatch.setattr(verb.os, "geteuid", lambda: 1000)
    assert verb.main("make", "odd") == verb.BAD and verb.main("make", {"keys": [PERSON]}) == verb.BAD
    assert capsys.readouterr().out.splitlines() == ['{"error": "bad-request"}', '{"error": "not-root"}']
    monkeypatch.setattr(verb.os, "geteuid", lambda: 0)
    for name, asked in (("make", {}), ("keys", {"keys": [PERSON, PERSON]}), ("end", {"keep": ["odd"]}), ("end", {})):
        assert verb.main(name, asked) == verb.BAD
    for name, asked in (("end", {"keep": [], "end": []}), ("drop", {"odd": 1}), ("odd", {})):
        assert verb.main(name, asked) == verb.BAD
    assert set(capsys.readouterr().out.splitlines()) == {'{"error": "bad-request"}'}


def _answer(status: int, *lines: object) -> remote.Answer:
    return remote.Answer(status, tuple(lines), "")


ANSWERS = [
    (account.MAKE, _answer(0, {"made": True, "changed": ["account", "rule"], "removed": 1, "left": 0}),
     account.Made(True, ("account", "rule"), 1, 0)),
    (account.KEYS, _answer(0, {"changed": False, "removed": 0, "left": 1}), account.Keyed(False, 0, 1)),
    (account.END, _answer(0, {"ended": 2}), account.Ended(2)),
    (account.DROP, _answer(0, {"dropped": True, "swept": 3}), account.Dropped(True, 3)),
    (account.DROP, _answer(0, {"dropped": False}), account.Dropped(False)),
    (account.MAKE, _answer(4, {"error": "not-the-product-s"}), account.Refused(4, "not-the-product-s")),
    (account.END, _answer(5, {"error": "left", "left": 1, "ended": 1}), account.Refused(5, "left", 1)),
    (account.DROP, _answer(5, {"error": "left", "kinds": ["files"]}), account.Refused(5, "left", 0, ("files",))),
    (account.MAKE, _answer(5, {"error": "EACCES"}), account.Refused(5, "EACCES")),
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
    assert account.sentence(account.Refused(5, "left", 2)) == "2 of the sessions it ended are still open"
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
    for name in ("_holding", "_system", "_layer_2", "_tailscale", "_home", "_finished", "_alias"):
        monkeypatch.setattr(configure.Configuring, name, at(name))
    for opted, person in ((dataclasses.replace(pi, automation="aw-auto"), "me"), (pi, "me")):
        made = object.__new__(configure.Configuring)
        plan = SimpleNamespace(parts=(*configure.SYSTEM_PARTS, *configure.LAYER_2), system_parts=configure.SYSTEM_PARTS)
        for key, value in {"target": opted, "plan": plan, "rules": object(), "late": "", "as_root": None}.items():
            object.__setattr__(made, key, value)
        del seen[:]
        asyncio.run(made._machine())
        root = "aw-auto" if opted.automation else person
        assert ("_system", root) in seen and ("_finished", root) in seen and ("_holding", root) in seen
        assert ("remove", f"{root}+{person}") in seen, seen
        assert {who for name, who in seen if name in ("_layer_2", "_home", "_alias")} == {person}, seen
        assert {who for name, who in seen if name == "_layer_2 as root"} == ({root} if opted.automation else set())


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
        also_takes(made.root, one, "aw-auto")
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

    async def write(job_, target, *given, **more):
        writes.append(target.account)
        return await written(job_, target, *given, **more)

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


def test_a_release_removes_the_account_through_the_person_s_account_after_its_marker_and_fails_on_what_is_left(
    made, job, engine_guard, monkeypatch
) -> None:
    machines_ = _opted(made, _release_listed(made, pi={}))
    pi = machines_["pi"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _release_stood(monkeypatch, machines_)
    _seams(monkeypatch, pi)
    dropped: list[tuple[str, bool, bool]] = []
    answers: list[object] = []

    async def drop(job_, target, *, env, password, become_exe):
        dropped.append((target.account, password is not None, _marker(pi).exists()))
        return answers.pop(0)

    monkeypatch.setattr(account, "drop", drop)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    for answer, status, clause in (
        (account.Dropped(True, 3), EXITS["done"], "removed, with its home and its sudo rule (3 of its files swept"),
        (account.Refused(5, "left", 0, ("files",)), EXITS["failed"], "not removed (after userdel, its files still"),
    ):
        _planted(machines_, pi=_three("pi", _fleet_id()))
        del dropped[:], heard[:]
        answers[:] = [answer]
        assert _releasing(job, "pi") == (status, []), " ".join(_reports(heard))[-2000:]
        assert dropped == [(pi.account, True, False)]
        said = " ".join(" ".join(each.split()) for each in _reports(heard))
        assert f"{release.AUTOMATION}: {clause}" in said, said
        steps = [each.text for each in heard if each.kind == "step" and "outcome" not in each.data]
        assert steps.index(release.ACCOUNT_STEP) == steps.index(release.UNMARK) + 1, steps
    # A step before it failed: the marker and the account are kept, and nothing is asked of userdel.
    _planted(machines_, pi=_three("pi", _fleet_id()))
    del dropped[:], heard[:]

    async def refused(*given) -> None:
        raise OSError("Read-only file system")

    monkeypatch.setattr(aliases, "_cut_ours", refused)
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("pi", _fleet_id()))
    assert _releasing(job, "pi")[0] == EXITS["failed"]
    said = " ".join(" ".join(each.split()) for each in _reports(heard))
    assert dropped == [] and f"{release.AUTOMATION}: {release.ACCOUNT_KEPT}" in said, said
