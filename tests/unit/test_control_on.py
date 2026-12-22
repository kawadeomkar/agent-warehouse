"""control --on <machine> refused before anything, and what every plan of control's says plainly (card L20c,
lib/claude_vm/control/on.py; docs/architecture/engine/11-control.md §16.11; N-23 section 13's points 10, 21 and 23).

Every case runs in this process against a fleet in the test's own home (conftest.py's aw_home): one host, nuc, at a
made-up name of its own, and machines.yml written by the test.

- By name: this computer (localhost, a loopback or unspecified address, its own host name), a machine machines.yml
  lists (its name or its address, in any case and with a trailing dot) and the fleet's Proxmox host (its folder's name
  or its address); a fleet with a Proxmox host is refused as not built (card L20h), nothing asked or changed; a
  control VM's option (--rebuild too) given with --on; machines.yml that cannot be read.
- The install (card L20g) on a fleet with no Proxmox host: the plan and the yes, the export, the enrolment, then
  control's half at a Where with no host; the enrolment's account made by the person's SSH and its host key pinned.
- The plan: the second copy (never beside one that runs; a rebuild's plan says its own words) and the person (a
  passkey no agent gives) always, and, where the fleet has adopted machines, what is weaker on them, never pointing a
  computer that never learnt of the controller at control (review 628); L19's plan says them after its VMs.
"""

from __future__ import annotations

import asyncio
import os
import socket
import types
from pathlib import Path

import pytest
import yaml
from harness import REPO

from claude_vm.control import bootstrap, names, on
from claude_vm.control.client import state
from claude_vm.engine import fleet as fleets
from claude_vm.engine import routes
from claude_vm.fleet import export, machines, paths, record
from claude_vm.guest import account
from claude_vm.runs import ask
from claude_vm.schema import check as checks
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys

HOST_ADDRESS = "pve-lab.example.net"
LISTED = "pi:\n  address: 192.0.2.40\n  user: me\nbuild-box:\n  address: build.example.net\n  user: dev\n"


@pytest.fixture
def home() -> paths.Home:
    where = paths.home(REPO)
    folder = paths.fleet_dir(where) / "hosts" / "nuc"
    folder.mkdir(parents=True)
    fields = {"address": HOST_ADDRESS, "token_user": "aw@pve", "token_id": "aw"}
    (folder / "host.yml").write_text(yaml.safe_dump(fields))
    (paths.fleet_dir(where) / machines.FILE).write_text(LISTED)
    return where


@pytest.mark.parametrize(
    ("given", "sentence"),
    [
        ("localhost", on.HERE.format(machine="localhost")),
        ("127.0.0.1", on.HERE.format(machine="127.0.0.1")),
        ("127.0.0.2", on.HERE.format(machine="127.0.0.2")),
        ("127.1", on.HERE.format(machine="127.1")),
        ("0.0.0.0", on.HERE.format(machine="0.0.0.0")),
        ("LocalHost.LocalDomain.", on.HERE.format(machine="LocalHost.LocalDomain.")),
        (socket.gethostname(), on.HERE.format(machine=socket.gethostname())),
        ("PI", on.MEMBER.format(machine="PI", how="the name of", name="pi")),
        ("build.example.net.", on.MEMBER.format(machine="build.example.net.", how="the address of", name="build-box")),
        ("192.0.2.40", on.MEMBER.format(machine="192.0.2.40", how="the address of", name="pi")),
        ("nuc", on.HOST.format(machine="nuc", how="the name of", host="nuc")),
        ("Pve-Lab.example.net", on.HOST.format(machine="Pve-Lab.example.net", how="the address of", host="nuc")),
        ("ctl.example.net", ""),
        ("pi.example.net", ""),
    ],
)
def test_a_controller_never_goes_on_this_computer_a_fleet_member_or_its_proxmox_host_by_name(home, given, sentence):
    assert on.refusal(home, given) == sentence


def test_control_on_is_refused_before_anything_and_says_why_first(home, capsys) -> None:
    assert checks.check("control", {"on": "ctl.example.net"}) is None
    cases = [
        ({"on": "pi"}, on.MEMBER.format(machine="pi", how="the name of", name="pi")),
        ({"on": "ctl.example.net"}, on.HOSTED),
        ({"on": "pi", "address": "192.0.2.20/24", "no_tpm": True}, on.ALONE.format(flags="--address and --no-tpm")),
        ({"on": "ctl.example.net", "rebuild": "~/controller.age"}, on.ALONE.format(flags="--rebuild")),
    ]
    for values, sentence in cases:
        assert bootstrap.control(None, **values) == bootstrap.EXITS["refused"]
        assert capsys.readouterr().err.strip() == sentence
    (paths.fleet_dir(home) / machines.FILE).write_text("pi: [\n")
    assert bootstrap.control(None, on="ctl.example.net") == bootstrap.EXITS["refused"]
    err = capsys.readouterr().err.strip()
    assert err.startswith("error: ") and err.endswith(": nothing was asked") and machines.FILE in err


def test_every_plan_says_the_second_copy_and_the_person_and_what_is_weaker_on_adopted_machines() -> None:
    assert on.said_plainly() == [on.SECOND, on.PERSON]
    weaker = [on.WEAKER.format(names="pi, build-box"), on.UNREACHED]
    assert on.said_plainly(["pi", "build-box"]) == [on.SECOND, on.PERSON, *weaker]
    assert "control VM on Proxmox" in on.SECOND and "at a terminal" in on.PERSON and "never learnt" in on.UNREACHED
    assert "beside one that runs" in on.SECOND and "control --rebuild" in on.SECOND and "take-over" not in on.SECOND
    assert "passkey it cannot give" in on.PERSON and "control" not in on.UNREACHED.replace("controller", "")
    assert on.said_plainly(["pi"], rebuilding=True) == [on.PERSON, on.WEAKER.format(names="pi"), weaker[1]]
    at = ("192.0.2.20/24", "192.0.2.1", "192.0.2.1")
    plan = bootstrap.Plan("nuc", "pve", 9000, "agents", "local-lvm", "scsi0", "aw-control", *at, False)
    told = bootstrap.lines(plan, 120, vms=("alpha",), adopted=("pi",))
    assert told[-5:] == [bootstrap.HANDING_VMS.format(names="alpha"), *on.said_plainly(["pi"])]
    assert bootstrap.lines(plan, 120)[-2:] == on.said_plainly()
    assert on.SECOND not in bootstrap.lines(plan, 120, rebuilding=True)


def test_the_bootstrap_account_the_helper_makes_is_the_one_the_hand_over_expires() -> None:
    """Card L20g: bootstrap-make's account (guest/account.py's) is names.BOOTSTRAP, which handover.py expires."""
    assert account.BOOTSTRAP == names.BOOTSTRAP


HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDiN4f9MRQK2rmbAW1oyWLUf6tfX5oTqwuPykg0QlybF"


def _hostless(monkeypatch, tmp_path: Path, answer: str) -> tuple[paths.Home, list[str], list[object]]:
    """A fleet with no Proxmox host, its record made, control --on's outside stood in: the machine resolved, the
    terminal, the vault, the export, the enrolment and the half, whose answered call is kept; the yes answer."""
    where = paths.home(REPO)
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    if record.read(where) is None:
        record.write(where, record.first(record.new_id()))
    asked: list[str] = []
    met: list[object] = []

    async def answered(_ctx, text, default, choices=(), hidden=False, **_kwargs):
        asked.append(text)
        return answer if text.endswith("(yes/no)") else Secret("typed")

    async def passphrase(_ctx, *_given):
        return Secret("passphrase")

    async def enrolled(_ctx, _host, plan, reached, public, folder):
        met.append(("enrolled", plan.ip, reached, public.split()[0], folder))
        return ""

    def half(given):
        async def answering(way, typed, secrets, head):
            met.append(("answered", given.where.every, given.where.key().reveal(), way, typed.reveal(), secrets, head))
            return bootstrap.EXITS["done"]

        return types.SimpleNamespace(answered=answering)

    program = {"ssh_executable": types.SimpleNamespace(value=None)}
    host = _Opened(vault_key=Secret("vault"), values=program, environ={})

    async def resolving(_job, machine, _environ):
        return on.Reached(machine, "192.0.2.9", "me", 22)

    monkeypatch.setattr(on, "resolved", resolving)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(bootstrap, "released", lambda _root: None)
    monkeypatch.setattr(bootstrap, "_passphrase", passphrase)
    monkeypatch.setattr(fleets, "open_machines", lambda *_a, **_k: host)
    monkeypatch.setattr(export, "checked", lambda *_: None)
    monkeypatch.setattr(bootstrap, "exported", lambda *_: ({}, "", []))
    monkeypatch.setattr(on, "enrolled", enrolled)
    monkeypatch.setattr(bootstrap, "_half", half)
    return where, asked, met


class _Opened(types.SimpleNamespace):
    def __enter__(self):
        return self

    def __exit__(self, *_) -> None:
        return None


def test_control_on_says_its_plan_on_a_hostless_fleet_s_machine_and_a_no_makes_nothing(
    monkeypatch, tmp_path, capsys
) -> None:
    """Card L20g: the plan names the machine as ssh reaches it, the account, the key pinned at first use and where, then
    the yes; a no makes nothing."""
    where, asked, met = _hostless(monkeypatch, tmp_path, "no")
    folder = state.folder(where)
    assert bootstrap.control(None, on="ctl.example.net") == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == bootstrap.LEFT and met == [] and not (folder / bootstrap.KEY).exists()
    plan = asked[0].splitlines()
    told = {"machine": "ctl.example.net", "address": "192.0.2.9", "user": "me", "port": 22}
    assert plan[0] == on.PLANNED[0].format(**told)
    assert plan[2] == on.PLANNED[2].format(**told, known_hosts=folder / state.KNOWN_HOSTS)
    assert names.BOOTSTRAP in plan[1] and plan[-1] == "Install it? (yes/no)"
    assert f"pinned for 192.0.2.9 in {folder / state.KNOWN_HOSTS}" in plan[2]


def test_control_on_s_yes_runs_the_export_the_enrolment_and_control_s_half_at_a_where_with_no_host(
    monkeypatch, tmp_path, capsys
) -> None:
    """Card L20g: after the yes, the bootstrap key and its record, the enrolment, then control's half at a Where with no
    Proxmox host and no host's secrets, the head naming no VMID (HANDED_ON)."""
    where, _, met = _hostless(monkeypatch, tmp_path, "yes")
    folder = state.folder(where)
    assert bootstrap.control(None, on="ctl.example.net") == bootstrap.EXITS["done"], capsys.readouterr().err
    public = (folder / f"{bootstrap.KEY}.pub").read_text().split()[0]
    reached = on.Reached("ctl.example.net", "192.0.2.9", "me", 22)
    assert met[0] == ("enrolled", "192.0.2.9", reached, public, folder)
    _, every, key, way, typed, secrets, head = met[1]
    assert (every, key, way, typed, secrets) == ((), "vault", routes.Way(()), "passphrase", {})
    assert head["vmid"] is None and head["name"] == "ctl" and head["address"] == "192.0.2.9"
    assert bootstrap.recorded(folder)["vmid"] == 0


def test_the_enrolment_makes_the_bootstrap_account_by_the_person_s_ssh_and_pins_its_host_key(
    monkeypatch, tmp_path
) -> None:
    """Card L20g: the machine reached as the person's ssh resolves it, a first use; the account made with the bootstrap
    key alone and the sudo password typed; the key the first use took pinned for its address. One not made is said."""
    given: list[object] = []

    class Route:
        async def targets(self, found):
            given.append(found[0])
            return (types.SimpleNamespace(known_hosts=tmp_path / "known", identity="x"),)

        async def first_use(self, at):
            return types.SimpleNamespace(known_hosts=tmp_path / "scratch", first_use=True)

    async def settle(_ctx, _host, vms=True):
        return Route()

    async def made(job, target, keys, *, env, password):
        given.append((keys, password._source()))
        return outcome

    async def typed(*_a, **_k):
        return Secret("sudo")

    monkeypatch.setattr(routes, "settle", settle)
    monkeypatch.setattr(account, "bootstrap", made)
    monkeypatch.setattr(ask, "ask", typed)
    monkeypatch.setattr(hostkeys, "taken", lambda _path, _identity: hostkeys.Key(*HOST_KEY.split()))
    plan = bootstrap.Plan("", "", 0, "", "", "", "ctl", "192.0.2.9/32", "", "", False)
    reached = on.Reached("ctl", "192.0.2.9", "me", 2222)
    host = types.SimpleNamespace(environ={})
    outcome = account.Made(True, (), 0, 0)
    folder = tmp_path / "state"
    folder.mkdir()
    ctx = types.SimpleNamespace(job=None)
    assert asyncio.run(on.enrolled(ctx, host, plan, reached, "ssh-ed25519 AAAA bootstrap", folder)) == ""
    assert (given[0].address, given[0].user, given[0].port) == ("192.0.2.9", "me", 2222)
    assert given[1][0] == ("ssh-ed25519 AAAA bootstrap",) and given[1][1].reveal() == "sudo"
    assert (folder / state.KNOWN_HOSTS).read_text() == f"192.0.2.9 {HOST_KEY}\n"
    outcome = account.NotReached("refused")
    said = asyncio.run(on.enrolled(ctx, host, plan, reached, "ssh-ed25519 AAAA bootstrap", folder))
    assert said == on.UNENROLLED.format(machine="ctl", account=names.BOOTSTRAP, why="refused")


def test_the_machine_is_reached_as_the_person_s_ssh_resolves_it(tmp_path, monkeypatch) -> None:
    """Card L20g: ssh -G (ssh/resolved.py) of the person's own ~/.ssh/config, where there is one: its host name's
    IPv4 address, account and port; ssh's refusal is a ValueError saying why."""
    from claude_vm.ssh import resolved as resolving

    given: list[tuple[str, ...]] = []

    async def answered(_job, program, config, _environ, *destination):
        given.append((program, str(config), *destination))
        if destination == ("lost",):
            return False, "", "no such host"
        return True, "user me\nhostname 127.0.0.1\nport 2222\n", ""

    monkeypatch.setattr(resolving, "resolved", answered)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "config").write_text("Host ctl\n")
    reached = asyncio.run(on.resolved(None, "ctl", {"HOME": str(tmp_path)}))
    assert reached == on.Reached("ctl", "127.0.0.1", "me", 2222)
    assert given == [("", str(tmp_path / ".ssh" / "config"), "ctl")]
    with pytest.raises(ValueError, match="no such host"):
        asyncio.run(on.resolved(None, "lost", {"HOME": str(tmp_path / "none")}))
    assert given[-1][1] == os.devnull
