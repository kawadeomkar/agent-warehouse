"""The editor's road to a machine at a client, lib/claude_vm/control/client/jump.py over engine/aliases.py's hop
(docs/architecture/engine/11-control.md §16.11, card L31).

A machine with a tailnet name is reached at it, through no jump; one with none at its address, by `ProxyJump` through
the controller's jump account, whose block offers the editor device's key first, checks the controller's host key under
its ID in the client's own known-hosts file and pins every option a `Host *` of the person's could give it, read first
since the Include is the person's config's first line; the machine's key, as the controller holds it, is filed under its
identity, never an address. Every block is written under today's rules and read by ssh -G before it is written. That the
editors' own ssh reaches the machine through it, and that the jump refuses a session and any other destination, is the
controller scenario's (molecule/controller/driver.py's `jump`).
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import os
import struct
import subprocess
from pathlib import Path

import pytest
from aw_machine import ssh_stand_in
from harness import REPO

from claude_vm.control import names
from claude_vm.control.client import jump, state
from claude_vm.engine import aliases
from claude_vm.engine.aliases import Files, Hop, Rules
from claude_vm.fleet import paths
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.ssh import hostkeys


def _key(seed: int) -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([seed]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ADDRESS = "ctl.example"
IDENTITY = "agent-warehouse-4f1c0000-0000-4000-8000-000000000001"
OTHER = "agent-warehouse-4f1c0000-0000-4000-8000-000000000002"
JUMP = f"aw-jump-{CONTROLLER}"
ALPHA = jump.Machine("alpha", "192.0.2.51", "dev", IDENTITY, _key(1))
BETA = jump.Machine("beta", "192.0.2.52", "dev", OTHER, _key(2), tailnet="beta.tail0000.ts.net")
PINNED = {
    "port": "22",
    "user": names.JUMP,
    "hostkeyalias": CONTROLLER,
    "globalknownhostsfile": "none",
    "checkhostip": "no",
    "updatehostkeys": "false",
    "stricthostkeychecking": "true",
    "verifyhostkeydns": "false",
    "canonicalizehostname": "false",
    "identitiesonly": "yes",
    "identityagent": "none",
    "batchmode": "yes",
    "forwardagent": "no",
    "forwardx11": "no",
    "permitlocalcommand": "no",
    "clearallforwardings": "yes",
    "serveraliveinterval": "15",
    "serveralivecountmax": "3",
}
STAR = (
    "Host *\n    ProxyJump me@bastion.example\n    Port 2222\n    IdentityFile ~/.ssh/id_mine\n"
    "    CertificateFile ~/.ssh/id_mine-cert.pub\n    ControlMaster auto\n    ControlPath ~/.ssh/cm-%r@%h:%p\n"
    "    UserKnownHostsFile ~/.ssh/known_hosts\n    GlobalKnownHostsFile ~/.ssh/global\n"
    "    StrictHostKeyChecking accept-new\n    KnownHostsCommand /usr/bin/printf %H\n    VerifyHostKeyDNS yes\n"
    "    RemoteCommand echo hi\n    CanonicalizeHostname yes\n    PKCS11Provider /usr/lib/x.so\n"
    "    BatchMode no\n    ForwardAgent yes\n    IdentitiesOnly no\n    IdentityAgent ~/agent.sock\n"
    "    LocalForward 8080 localhost:80\n    ServerAliveInterval 300\n    HostKeyAlias mine\n"
)


@pytest.fixture
def job(home):
    folder = paths.jobs_dir(paths.home(REPO))
    made = jobs.create(folder, "deploy", "deploy alpha", "pve", [], {"kind": "terminal"}, True)
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


@pytest.fixture
def files(home) -> Files:
    return Files.of({"HOME": str(home)}, paths.state(paths.home(REPO)))


@pytest.fixture
def ssh(tmp_path) -> str:
    return str(ssh_stand_in(tmp_path, []) / "ssh")


@pytest.fixture
def controller(tmp_path) -> state.Controller:
    folder = tmp_path / "state" / state.FOLDER
    folder.mkdir(mode=0o700, parents=True)
    for name in (state.KEY, state.EDITOR_KEY, state.KNOWN_HOSTS):
        (folder / name).write_text(name)
        (folder / name).chmod(0o600)
    return state.Controller(CONTROLLER, ADDRESS, "laptop1", folder)


def _rules(ssh: str, home: Path, **given: object) -> Rules:
    values: dict = {"origin": "pve", "reached_by": ("pve", "localhost"), "include": False}
    return Rules(ssh=ssh, environ={"HOME": str(home)}, **{**values, **given})


def _write(job, files: Files, controller: state.Controller, machines, rules: Rules) -> aliases.Written:
    return asyncio.run(jump.write(job, files, controller, list(machines), rules))


def _resolve(ssh: str, home: Path, config: Path, alias: str) -> dict[str, list[str]]:
    """What the real ssh makes of alias from config, as an editor's ssh would: every value of each key, in order."""
    said = subprocess.run(
        [ssh, "-G", "-F", str(config), alias],
        env={"HOME": str(home), "PATH": os.defpath},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    found: dict[str, list[str]] = {}
    for line in said.splitlines():
        key, _, value = line.partition(" ")
        found.setdefault(key, []).append(value)
    return found


def _pinned(hop: dict[str, list[str]], controller: state.Controller, files: Files) -> None:
    assert {key: hop.get(key) for key in PINNED} == {key: [value] for key, value in PINNED.items()}
    assert (hop["hostname"], hop["userknownhostsfile"]) == ([ADDRESS], [str(controller.known_hosts)])
    assert hop["identityfile"][0] == str(controller.editor_key)
    for key in ("proxyjump", "proxycommand", "controlpath", "knownhostscommand", "remotecommand", "pkcs11provider"):
        assert hop.get(key, ["none"]) == ["none"], key
    assert "localforward" not in hop


def test_a_machine_with_no_tailnet_name_goes_through_the_jump_which_offers_the_editor_s_key_first(
    job, files, ssh, home, controller
) -> None:
    done = _write(job, files, controller, [ALPHA], _rules(ssh, home))
    assert done.written == ("alpha",)
    text = files.config.read_text()
    assert text.index(f"# BEGIN agent-warehouse: {JUMP}\n") < text.index("# BEGIN agent-warehouse: alpha\n")
    key, held = controller.editor_key, controller.known_hosts
    assert aliases.hop_body(jump.hop(controller)) == (
        f"# origin: {CONTROLLER}\nHost {JUMP}\n    HostName {ADDRESS}\n    User {names.JUMP}\n    Port 22\n"
        "    ProxyJump none\n    CanonicalizeHostname no\n"
        f'    HostKeyAlias {CONTROLLER}\n    UserKnownHostsFile "{held}"\n'
        "    GlobalKnownHostsFile none\n    CheckHostIP no\n    UpdateHostKeys no\n    StrictHostKeyChecking yes\n"
        "    KnownHostsCommand none\n    VerifyHostKeyDNS no\n"
        f'    IdentityFile "{key}"\n    IdentitiesOnly yes\n    IdentityAgent none\n    PKCS11Provider none\n'
        "    BatchMode yes\n    ControlPath none\n    ForwardAgent no\n    ForwardX11 no\n    PermitLocalCommand no\n"
        "    RemoteCommand none\n    ClearAllForwardings yes\n    ServerAliveInterval 15\n    ServerAliveCountMax 3\n"
    )
    machine = _resolve(ssh, home, files.config, "alpha")
    assert (machine["hostname"], machine["proxyjump"], machine["hostkeyalias"]) == (["192.0.2.51"], [JUMP], [IDENTITY])
    assert (machine["identityfile"], machine["userknownhostsfile"]) == ([str(key)], [str(files.known_hosts)])
    _pinned(_resolve(ssh, home, files.config, JUMP), controller, files)


def test_a_machine_with_a_tailnet_name_is_reached_at_it_through_no_jump(job, files, ssh, home, controller) -> None:
    _write(job, files, controller, [BETA], _rules(ssh, home))
    text = files.config.read_text()
    assert JUMP not in text and "ProxyJump" not in text
    said = _resolve(ssh, home, files.config, "beta")
    assert (said["hostname"], said["identityfile"]) == ([BETA.tailnet], [str(controller.editor_key)])
    _write(job, files, controller, [ALPHA, BETA], _rules(ssh, home, domain="lan"))
    beta, alpha = (_resolve(ssh, home, files.config, name) for name in ("beta", "alpha"))
    assert (beta["hostname"], beta.get("proxyjump", ["none"])) == ([BETA.tailnet], ["none"])
    assert (alpha["hostname"], alpha["proxyjump"]) == ([ALPHA.address], [JUMP])


def test_nothing_of_the_person_s_own_config_reaches_the_jump_but_their_keys_after_the_editor_s(
    job, files, ssh, home, controller
) -> None:
    files.user.parent.mkdir(parents=True, exist_ok=True)
    files.user.write_text(f"# mine\n\nInclude {files.config}\n{STAR}")
    done = _write(job, files, controller, [ALPHA], _rules(ssh, home, include=True))
    assert done.include == "there"
    hop = _resolve(ssh, home, files.user, JUMP)
    _pinned(hop, controller, files)
    assert hop["identityfile"] == [str(controller.editor_key), "~/.ssh/id_mine"]


def test_with_a_jump_an_include_after_the_person_s_own_host_lines_is_put_first(
    job, files, ssh, home, controller
) -> None:
    files.user.parent.mkdir(parents=True, exist_ok=True)
    files.user.write_text(f"{STAR}Include {files.config}\n")
    done = _write(job, files, controller, [ALPHA], _rules(ssh, home, include=True))
    assert done.include == "added"
    assert files.user.read_text() == f"Include {files.config}\n{STAR}Include {files.config}\n"
    _pinned(_resolve(ssh, home, files.user, JUMP), controller, files)


def test_each_machine_s_host_key_is_filed_under_its_identity_as_the_controller_holds_it(
    job, files, ssh, home, controller
) -> None:
    unaddressed = jump.Machine("gamma", "", "dev", "agent-warehouse-4f1c0000-0000-4000-8000-000000000003", _key(3))
    unkeyed = jump.Machine("delta", "192.0.2.54", "dev", "agent-warehouse-4f1c0000-0000-4000-8000-000000000004", "")
    done = _write(job, files, controller, [ALPHA, BETA, unaddressed, unkeyed], _rules(ssh, home))
    assert done.written == ("alpha", "beta")
    assert [(each["name"], each["why"]) for each in done.left_out] == [
        ("gamma", jump.UNADDRESSED),
        ("delta", jump.UNKNOWN_KEY),
    ]
    filed = files.known_hosts.read_text()
    assert filed == f"{IDENTITY} {ALPHA.host_key}\n{OTHER} {BETA.host_key}\n"
    assert hostkeys.kept(files.known_hosts, IDENTITY) == (hostkeys.parse(ALPHA.host_key),)
    _write(job, files, controller, [ALPHA], _rules(ssh, home))
    assert files.known_hosts.read_text() == filed


def test_a_machine_whose_filed_key_is_another_refuses_the_write_and_nothing_is_written(
    job, files, ssh, home, controller
) -> None:
    files.known_hosts.parent.mkdir(parents=True, exist_ok=True)
    files.known_hosts.write_text(f"{IDENTITY} {_key(9)}\n")
    changed = f"Not writing an alias for alpha: the ssh-ed25519 host key of {IDENTITY}"
    with pytest.raises(aliases.Refused, match=changed):
        _write(job, files, controller, [BETA, ALPHA], _rules(ssh, home))
    assert not files.config.exists()
    assert files.known_hosts.read_text() == f"{IDENTITY} {_key(9)}\n"
    with pytest.raises(aliases.Refused, match="the host key the controller gave for it is not one"):
        _write(job, files, controller, [BETA._replace(host_key="ssh-ed25519 AAAA")], _rules(ssh, home))


HOP = Hop(JUMP, ADDRESS, names.JUMP, CONTROLLER, Path("/k/known_hosts"), Path("/k/editor_key"))
REFUSED = [
    pytest.param(dataclasses.replace(HOP, name="aw jump"), "not one plain word", id="name-spaced"),
    pytest.param(dataclasses.replace(HOP, name="-oProxyCommand=x"), "not one plain word", id="name-option"),
    pytest.param(dataclasses.replace(HOP, name="jump.example.com"), "not one plain word", id="name-dotted"),
    pytest.param(dataclasses.replace(HOP, name="3232235777"), "not one plain word", id="name-an-address"),
    pytest.param(dataclasses.replace(HOP, address="ctl.example -oX=y"), "no name or IPv4", id="address-spaced"),
    pytest.param(dataclasses.replace(HOP, address="2001:db8::1"), "no name or IPv4", id="address-ipv6"),
    pytest.param(dataclasses.replace(HOP, user="aw-jump@x y"), "not one plain word", id="user-spaced"),
    pytest.param(dataclasses.replace(HOP, identity="agent-warehouse"), "not one plain word", id="identity-no-id"),
    pytest.param(dataclasses.replace(HOP, name="alpha"), "has its name", id="name-a-machine-s"),
    pytest.param(dataclasses.replace(HOP, name="mine"), "has its name", id="name-the-person-s"),
    pytest.param(dataclasses.replace(HOP, key=Path("/k/50%key")), "the jump's key file", id="key-a-token"),
    pytest.param(dataclasses.replace(HOP, key=Path("k/key")), "the jump's key file", id="key-relative"),
    pytest.param(dataclasses.replace(HOP, known_hosts=Path('/k/"x')), "known-hosts", id="known-hosts-quoted"),
]


@pytest.mark.parametrize(("hop", "said"), REFUSED)
def test_a_jump_out_of_its_form_is_refused(hop: Hop, said: str) -> None:
    with pytest.raises(aliases.Refused, match=said):
        aliases._hops_held([hop], [aliases.Alias("alpha", "192.0.2.51", "dev", IDENTITY)], "Host mine other\n")
    aliases._hops_held([HOP], [aliases.Alias("alpha", "192.0.2.51", "dev", IDENTITY)], "Host mine other\n")


def test_a_controller_at_an_ipv6_address_is_said_in_the_jump_s_own_words(job, files, ssh, home, controller) -> None:
    six = dataclasses.replace(controller, address="2001:db8::1")
    with pytest.raises(aliases.Refused, match="is an IPv6 address, and the jump's block takes the controller's name"):
        _write(job, files, six, [ALPHA], _rules(ssh, home))
    assert not files.config.exists()


def test_a_block_of_the_jump_s_name_that_records_another_host_is_kept(job, files, ssh, home, controller) -> None:
    theirs = aliases.put("", JUMP, f"# origin: otherhost\nHost {JUMP}\n    HostName 192.0.2.9\n")
    files.config.parent.mkdir(parents=True, exist_ok=True)
    files.config.write_text(theirs)
    with pytest.raises(aliases.Refused, match="block in the managed SSH config records otherhost"):
        _write(job, files, controller, [ALPHA], _rules(ssh, home, others=("otherhost",)))
    assert files.config.read_text() == theirs


def test_the_jump_s_block_is_read_by_ssh_before_it_is_written(job, files, ssh, home, controller, tmp_path) -> None:
    refusing = tmp_path / "refusing-ssh"
    refusing.write_text(
        f'#!/bin/sh\nfor each; do [ "$each" = {JUMP} ] && {{ echo "no such jump" >&2; exit 255; }}; done\n'
        f'exec "{ssh}" "$@"\n'
    )
    refusing.chmod(0o755)
    with pytest.raises(aliases.Refused, match=f"The alias of {JUMP} failed to validate"):
        _write(job, files, controller, [ALPHA], _rules(str(refusing), home))
    assert not files.config.exists()


@pytest.mark.parametrize("mode", [None, 0o640], ids=["missing", "group-readable"])
def test_no_alias_is_written_where_the_editor_s_key_is_not_this_account_s_alone(
    job, files, ssh, home, controller, mode
) -> None:
    if mode is None:
        controller.editor_key.unlink()
    else:
        controller.editor_key.chmod(mode)
    with pytest.raises(aliases.Refused, match="editor device's key"):
        _write(job, files, controller, [ALPHA, BETA], _rules(ssh, home))
    assert not files.config.exists()


def test_a_machine_named_as_the_jump_refuses_the_write_and_nothing_is_written(job, files, ssh, home, controller):
    with pytest.raises(aliases.Refused, match="has its name"):
        _write(job, files, controller, [ALPHA, ALPHA._replace(name=JUMP, identity=OTHER)], _rules(ssh, home))
    assert not files.config.exists()
