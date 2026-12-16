"""The editor's road to a machine at a client, lib/claude_vm/control/client/jump.py over engine/aliases.py's hop
(docs/architecture/engine/11-control.md §16.11, card L31).

A machine with a tailnet name is reached at it, through no jump; one with none at its address, by `ProxyJump` through
the controller's jump account, whose block in the managed SSH config offers the editor device's key alone, checks the
controller's host key under its ID in the client's own known-hosts file, and takes none of the person's own options,
a `Host *` of theirs included. Every block is written under today's rules (refused where a name, account, address or ID
is not one plain word, where a machine or a Host entry of the person's has the jump's name, and where the editor's key
is not this account's alone), and read by ssh -G before it is written. That the editors' own ssh reaches the machine
through it, and that the jump refuses a session and any other destination, is the controller scenario's
(molecule/controller/driver.py's `jump`).
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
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

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ADDRESS = "ctl.example"
IDENTITY = "agent-warehouse-4f1c0000-0000-4000-8000-000000000001"
OTHER = "agent-warehouse-4f1c0000-0000-4000-8000-000000000002"
JUMP = f"aw-jump-{CONTROLLER}"
ALPHA = jump.Machine("alpha", "192.0.2.51", "dev", IDENTITY)
BETA = jump.Machine("beta", "192.0.2.52", "dev", OTHER, tailnet="beta.tail0000.ts.net")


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


def _resolve(ssh: str, home: Path, config: Path, alias: str) -> dict[str, str]:
    """What the real ssh makes of alias from config, as an editor's ssh would: each key's first value."""
    said = subprocess.run(
        [ssh, "-G", "-F", str(config), alias],
        env={"HOME": str(home), "PATH": os.defpath},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    found: dict[str, str] = {}
    for line in said.splitlines():
        key, _, value = line.partition(" ")
        found.setdefault(key, value)
    return found


def test_a_machine_with_no_tailnet_name_goes_through_the_jump_which_offers_the_editor_s_key_alone(
    job, files, ssh, home, controller
) -> None:
    done = _write(job, files, controller, [ALPHA], _rules(ssh, home))
    assert done.written == ("alpha",)
    text = files.config.read_text()
    assert text.index(f"# BEGIN agent-warehouse: {JUMP}\n") < text.index("# BEGIN agent-warehouse: alpha\n")
    key, held = controller.editor_key, controller.known_hosts
    assert aliases.hop_body(jump.hop(controller)) == (
        f"# origin: {CONTROLLER}\nHost {JUMP}\n    HostName {ADDRESS}\n    User {names.JUMP}\n    Port 22\n"
        f'    ProxyJump none\n    HostKeyAlias {CONTROLLER}\n    UserKnownHostsFile "{held}"\n'
        "    GlobalKnownHostsFile none\n    CheckHostIP no\n    UpdateHostKeys no\n    StrictHostKeyChecking yes\n"
        f'    IdentityFile "{key}"\n    IdentitiesOnly yes\n    IdentityAgent none\n    BatchMode yes\n'
        "    ControlPath none\n    ForwardAgent no\n    ForwardX11 no\n    PermitLocalCommand no\n"
        "    ClearAllForwardings yes\n    ServerAliveInterval 15\n    ServerAliveCountMax 3\n"
    )
    machine = _resolve(ssh, home, files.config, "alpha")
    assert (machine["hostname"], machine["proxyjump"], machine["hostkeyalias"]) == ("192.0.2.51", JUMP, IDENTITY)
    assert (machine["identityfile"], machine["userknownhostsfile"]) == (str(key), str(files.known_hosts))
    hop = _resolve(ssh, home, files.config, JUMP)
    assert (hop["hostname"], hop["user"], hop["port"], hop["hostkeyalias"]) == (ADDRESS, names.JUMP, "22", CONTROLLER)
    assert (hop["identityfile"], hop["userknownhostsfile"]) == (str(key), str(held))
    assert (hop["identitiesonly"], hop["batchmode"], hop.get("controlpath", "none")) == ("yes", "yes", "none")
    assert (hop["stricthostkeychecking"], hop["forwardagent"], hop.get("proxyjump", "none")) == ("true", "no", "none")


def test_a_machine_with_a_tailnet_name_is_reached_at_it_through_no_jump(job, files, ssh, home, controller) -> None:
    _write(job, files, controller, [BETA], _rules(ssh, home))
    text = files.config.read_text()
    assert JUMP not in text and "ProxyJump" not in text
    said = _resolve(ssh, home, files.config, "beta")
    assert (said["hostname"], said["identityfile"]) == (BETA.tailnet, str(controller.editor_key))
    _write(job, files, controller, [ALPHA, BETA], _rules(ssh, home, domain="lan"))
    assert _resolve(ssh, home, files.config, "beta").get("proxyjump", "none") == "none"
    assert _resolve(ssh, home, files.config, "alpha")["proxyjump"] == JUMP


def test_nothing_of_the_person_s_own_config_reaches_the_jump(job, files, ssh, home, controller) -> None:
    star = (
        "Host *\n    ProxyJump me@bastion.example\n    Port 2222\n    IdentityFile ~/.ssh/id_mine\n"
        "    ControlMaster auto\n    ControlPath ~/.ssh/cm-%r@%h:%p\n    UserKnownHostsFile ~/.ssh/known_hosts\n"
        "    BatchMode no\n    ForwardAgent yes\n    IdentitiesOnly no\n    LocalForward 8080 localhost:80\n"
    )
    files.user.parent.mkdir(parents=True, exist_ok=True)
    files.user.write_text(f"Include {files.config}\n{star}")
    _write(job, files, controller, [ALPHA], _rules(ssh, home))
    hop = _resolve(ssh, home, files.user, JUMP)
    assert (hop["port"], hop["identityfile"]) == ("22", str(controller.editor_key))
    assert hop.get("controlpath", "none") == "none"
    assert hop["userknownhostsfile"] == str(controller.known_hosts)
    assert (hop["batchmode"], hop["forwardagent"]) == ("yes", "no")
    assert (hop["identitiesonly"], hop["clearallforwardings"], hop.get("proxyjump", "none")) == ("yes", "yes", "none")


HOP = Hop(JUMP, ADDRESS, names.JUMP, CONTROLLER, Path("/k/known_hosts"), Path("/k/editor_key"))
REFUSED = [
    pytest.param(dataclasses.replace(HOP, name="aw jump"), "not one plain word", id="name-spaced"),
    pytest.param(dataclasses.replace(HOP, name="-oProxyCommand=x"), "not one plain word", id="name-option"),
    pytest.param(dataclasses.replace(HOP, name="jump.example.com"), "not one plain word", id="name-dotted"),
    pytest.param(dataclasses.replace(HOP, name="3232235777"), "not one plain word", id="name-an-address"),
    pytest.param(dataclasses.replace(HOP, address="ctl.example -oX=y"), "not one plain word", id="address-spaced"),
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
