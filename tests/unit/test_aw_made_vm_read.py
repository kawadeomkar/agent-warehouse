"""A VM a controller makes is read by its status (card L93, X5's find 9; docs/architecture/engine/10-guest.md §16.10):
each configure at a controller makes the read job's account aw-reader on the VM (guest/account.py's `reader`, the
helper's reader-make), its sudo rule the held probe's of the VM user and the workspace alone and its one key line the
probe key's, guest/reader.py's `sudoers` and `vm_line` word for word; status's read goes as aw-reader, and a refused
key at a controller names the account it went as and the configure that makes it, never vm_user's keys.

In this process: the helper's rule and line against guest/reader.py's, its words refused, the verb run with its
programs stood in, the engine's ask and refusals, configure's step at a controller and at a computer, and status's read
and line. The whole configure at a controller is test_aw_configure.py's; root's half on a real sshd, sudo and visudo is
the `controller` scenario's (molecule/controller/driver.py, its deployed VM read inside).
"""

from __future__ import annotations

import asyncio
import json
import pwd
from types import SimpleNamespace

import pytest

from claude_vm.cli import status_given
from claude_vm.engine import configure
from claude_vm.guest import account, bundle, reader, remote
from claude_vm.guest import keys as guest_keys
from claude_vm.guest.helper import account as verb
from claude_vm.guest.helper import main as helper_main
from claude_vm.ssh import runner
from claude_vm.status import model

PROBE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZha2UtcmVhZGVyLWtleS1mb3ItdGhlLXRlc3Rz"
FOLDER = "/home/dev/projects"
ASKED = {"key": PROBE, "account": "dev", "folder": FOLDER}


def _answer(status: int, *lines: object) -> remote.Answer:
    return remote.Answer(status, tuple(lines), "")


def test_the_helper_s_reader_rule_and_line_are_guest_reader_s_word_for_word() -> None:
    """The helper, which cannot import guest/reader.py on a VM, writes its rule and line itself: each the same text,
    by the same words; it is carried by the account script under reader-make."""
    for account_name, folder in (("dev", FOLDER), ("a_b-1", "/srv/work/x.y")):
        assert verb.reader_line(PROBE, account_name, folder) == reader.vm_line(PROBE, account_name, folder)
        assert verb.reader_rule(account_name, folder) == reader.sudoers(account_name, folder).encode()
    assert verb.SHELL_CHECK == reader.SHELL_CHECK and verb.READER.account == reader.ACCOUNT
    assert (verb.PYTHON, verb.INSTALLED) == (bundle.PYTHON, bundle.INSTALLED)
    assert [one.pattern for one in (verb.WORD, verb.FOLDER, verb.KEY)] == [
        one.pattern for one in (reader.WORD, reader.FOLDER, reader.KEY)
    ]
    assert helper_main.STEPS[account.READER_MAKE] == ("account", "reader")
    assert "account" in bundle.sources(account.READER_MAKE)
    assert verb.reader_words(dict(ASKED)) == (PROBE, "dev", FOLDER)
    for changed in (
        {"account": "root"}, {"account": "Dev"}, {"folder": "projects"}, {"folder": "/home/dev/../root"},
        {"folder": "/home/dev/my work"}, {"key": f"{PROBE} comment"}, {"key": "ssh-ed25519"}, {"account": 1},
        {"more": "x"},
    ):  # fmt: skip
        assert verb.reader_words({**ASKED, **changed}) is None, changed
    assert verb.reader_words({"key": PROBE, "account": "dev"}) is None and verb.reader_words([]) is None


def test_reader_make_makes_aw_reader_by_its_own_name_its_rule_the_held_probe_s_and_its_keys_the_probe_line_alone(
    monkeypatch, capsys, tmp_path
) -> None:
    """The helper's reader verb, as root, makes aw-reader as make makes aw-auto, by its own comment and rule file, the
    rule reader_rule's (written as it is, checked by visudo) and the keys exactly reader_line's; a sudo that does not
    read the installed helper's rule for it is said (rule-unread); words it does not take run nothing."""
    ran: list[list[str]] = []
    made: list[pwd.struct_passwd] = []
    entry = pwd.struct_passwd(("aw-reader", "x", 7, 7, verb.READER.comment, "/home/aw-reader", "/bin/bash"))
    listed = {"out": b"(root) NOPASSWD: " + verb.reader_run("dev", FOLDER).encode()}

    def run(argv, seconds=verb.SECONDS):
        ran.append(list(argv))
        if argv[0] == "useradd":
            made.append(entry)
        return 0, listed["out"]

    def named(account_name):
        if made and account_name == "aw-reader":
            return made[0]
        raise KeyError(account_name)

    rules: list[tuple[object, bytes]] = []
    keyed: list[list[str]] = []
    monkeypatch.setattr(verb.signal, "signal", lambda *given: None)
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    monkeypatch.setattr(verb.os, "geteuid", lambda: 0)
    monkeypatch.setattr(verb, "_run", run)
    monkeypatch.setattr(verb.pwd, "getpwnam", named)
    monkeypatch.setattr(verb, "_shadow_field", lambda at=1, named=verb.AUTOMATION: "*" if at == 1 else "")
    monkeypatch.setattr(verb, "_rule", lambda named=verb.AUTOMATION, given=b"": rules.append((named, given)) or True)
    keys = {"changed": True, "removed": 0, "left": 0}
    monkeypatch.setattr(verb, "exact", lambda found, given, sshd=verb.SSHD: keyed.append(given) or keys)
    assert verb.main("reader", dict(ASKED)) == verb.DONE
    line = json.loads(capsys.readouterr().out)
    useradd = ["useradd", "--create-home", "--user-group", "--shell", "/bin/bash", "--comment", verb.READER.comment]
    assert ran == [[*useradd, "aw-reader"], ["sudo", "-n", "-l", "-U", "aw-reader"]], ran
    assert rules == [(verb.READER, reader.sudoers("dev", FOLDER).encode())] and verb.READER.rule == "90-aw-reader"
    assert keyed == [[reader.vm_line(PROBE, "dev", FOLDER)]]
    assert line == {"made": True, "changed": ["account", "rule", "keys"], "removed": 0, "left": 0}
    whole = account.Made(True, ("account", "rule", "keys"), 0, 0)
    assert account.outcome(account.READER_MAKE, _answer(0, line)) == whole
    listed["out"] = b"(ALL : ALL) NOPASSWD: ALL"
    assert verb.main("reader", dict(ASKED)) == verb.FAILED
    assert json.loads(capsys.readouterr().out) == {"error": "rule-unread"}
    ran.clear()
    assert verb.main("reader", {**ASKED, "account": "root"}) == verb.BAD and ran == []
    assert json.loads(capsys.readouterr().out) == {"error": "bad-request"}
    folder = tmp_path / "sudoers.d"
    folder.mkdir()
    monkeypatch.undo()
    monkeypatch.setattr(verb, "SUDOERS", str(folder))
    monkeypatch.setattr(verb.os, "fchown", lambda *given: None)
    monkeypatch.setattr(verb, "_run", lambda argv, seconds=verb.SECONDS: (0, b""))
    rule = verb.reader_rule("dev", FOLDER)
    assert verb._rule(verb.READER, rule) is True and (folder / "90-aw-reader").read_bytes() == rule


def test_the_engine_asks_reader_make_as_root_and_refuses_what_the_gate_cannot_take_asking_nothing(monkeypatch) -> None:
    """guest/account.py's reader sends reader-make, as root, the probe key's type and base64 alone and the held
    probe's two words; a person or folder the gate's words refuse is refused before anything is asked; a stop is said
    naming aw-reader, never aw-auto."""
    sent: list[tuple[object, ...]] = []

    async def helper(job, target, name, *, asked, as_root, password, **_):
        sent.append((target, name, asked, as_root))
        return _answer(0, {"made": False, "changed": [], "removed": 0, "left": 0})

    monkeypatch.setattr(remote, "helper", helper)
    key = guest_keys.parsed(f"{PROBE} the probe")
    assert key is not None
    found = asyncio.run(account.reader(None, "target", key, "dev", FOLDER, env={}, password=None))
    assert found == account.Made(False, (), 0, 0) and sent == [("target", account.READER_MAKE, ASKED, True)]
    for person, folder in (("root", FOLDER), ("dev", "/home/dev/my work")):
        with pytest.raises(runner.Refused, match=reader.unreadable(person, folder)):
            asyncio.run(account.reader(None, "target", key, person, folder, env={}, password=None))
    assert len(sent) == 1
    said = account.sentence(account.Refused(4, "not-the-product-s"), reader.ACCOUNT)
    assert said == "it has an account aw-reader that agent-warehouse did not make", said


def test_configure_makes_the_vm_s_read_account_at_a_controller_alone_and_fails_the_vm_where_it_was_not_made(
    monkeypatch,
) -> None:
    """At a controller (its home handed, the probe key's line on its host), a VM's configure makes aw-reader through
    the login layer 1 took, for the VM user and the workspace; a user or folder the gate's words refuse is said, nothing
    asked; a make refused fails the VM, its own, naming aw-reader and why; at a computer nothing is asked."""
    asked: list[tuple[str, ...]] = []
    said: list[str] = []
    answers = [account.Made(True, ("account",), 0, 0), account.Refused(4, "not-the-product-s")]

    async def made_reader(job_, target, key, person, folder, **given):
        asked.append((target.account, person, folder, key.data, str(given["become_exe"])))
        return answers.pop(0)

    monkeypatch.setattr(configure.automated, "reader", made_reader)
    monkeypatch.setattr(configure.report, "say", lambda ctx, key, stage, text, how: said.append(text))
    monkeypatch.setattr(configure.Configuring, "password", lambda self: None)
    vm = SimpleNamespace(user="dev", name="delta", identity="i")
    handed = SimpleNamespace(controller="c")
    for home, workspace in (
        (handed, FOLDER), (handed, FOLDER), (None, FOLDER), (handed, "/home/dev/my work"),
    ):  # fmt: skip
        configuring = object.__new__(configure.Configuring)
        host = SimpleNamespace(home=SimpleNamespace(handed=home), environ={}, reader=PROBE)
        given = {"target": vm, "host": host, "workspace": workspace, "ctx": SimpleNamespace(job=None)}
        for name, value in given.items():
            object.__setattr__(configuring, name, value)
        try:
            asyncio.run(configuring._vm_reader(SimpleNamespace(account="aw-auto")))
        except configure.Failed as failed:
            assert failed.own
            said.append(str(failed))
    assert asked == [("aw-auto", "dev", FOLDER, PROBE.split()[1], configure.SUDO)] * 2, asked
    why = "it has an account aw-reader that agent-warehouse did not make"
    unmade = configure.UNREAD_LINE.format(name="delta", person="aw-reader", why=why)
    refused = reader.unreadable("dev", "/home/dev/my work")
    untaken = configure.READ_UNTAKEN.format(name="delta", person="dev", why=refused)
    assert said == [unmade, untaken], said


def test_status_at_a_controller_reads_a_vm_as_aw_reader_and_a_refused_key_names_it_and_the_configure() -> None:
    """The read job's settings reach each VM as aw-reader (status_given.readers); a refusal of the key there is said
    as the read job's, the account it went as and the configure that makes it, never vm_user or vm_ssh_public_keys,
    and a listed machine's as its own account and the configure that puts its line on again; at a computer, as
    before."""
    config = {
        "reach": {"ssh_args": "-o BatchMode=yes", "user": "dev"},
        "per_vm": {"delta": {"reach": {"ssh_args": "-o BatchMode=yes", "user": "dev"}}},
        "listed": {"machines": []},
        "fleet": {"settings": {}},
        "pool": {},
    }
    status_given.readers(config, "/var/lib/aw-job")
    assert config["reach"]["user"] == config["per_vm"]["delta"]["reach"]["user"] == reader.ACCOUNT, config
    assert config["fleet"]["settings"][status_given.KEY_HOLDER] is True
    denied = {"unreachable": "dev@192.0.2.7: Permission denied (publickey)."}
    vm, pi = {"name": "delta", "address": "192.0.2.7"}, {"name": "pi", "kind": "machine", "user": "me"}
    at = {"vm_user": "dev", "key_holder": True}
    text, way = model._ssh_refusal(vm, denied, at)
    assert text == "not read: it refused the controller's read job's key as aw-reader", text
    assert way.startswith("aw deploy delta --only configure makes the read job's account aw-reader on delta"), way
    assert "dev" not in f"{text} {way}" and "vm_ssh_public_keys" not in way
    text, way = model._ssh_refusal(pi, denied, at)
    assert (text, way.split(" puts ")[1]) == (model.READ_DENIED.format(account="me"), "the read job's line on me at pi"
                                              " again, as each configure there does"), (text, way)  # fmt: skip
    text, _ = model._ssh_refusal(vm, denied, {"vm_user": "dev"})
    assert text == "not read: it refused this machine's SSH key as dev", text
