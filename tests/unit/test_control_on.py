"""control --on <machine> refused before anything, and what every plan of control's says plainly (card L20c,
lib/claude_vm/control/on.py; docs/architecture/engine/11-control.md §16.11; N-23 section 13's points 10, 21 and 23).

Every case runs in this process against a fleet in the test's own home (conftest.py's aw_home): one host, nuc, at a
made-up name of its own, and machines.yml written by the test.

- By name: this computer (localhost, a loopback or unspecified address, its own host name), a machine machines.yml
  lists (its name or its address, in any case and with a trailing dot) and the fleet's Proxmox host (its folder's name
  or its address); a fleet with a Proxmox host is refused as not built (card L20h), nothing asked or changed; a
  control VM's option (--rebuild too) given with --on; machines.yml that cannot be read.
- The install (card L20g) on a fleet with no Proxmox host: the plan and the yes, the probe, the real export, the
  enrolment, then control's half at a Where with no host; the enrolment's account made by the person's SSH and its
  host key pinned; review 687's round: the probe strict against a pinned key and refusing what no enrolment passes, a
  record handing over sent again first, a second machine, an alias, an address with no name, no screen, and the
  half's words said of the machine with the account's removal.
- The plan: the second copy (never beside one that runs; a rebuild's plan says its own words) and the person (a
  passkey no agent gives) always, and, where the fleet has adopted machines, what is weaker on them, never pointing a
  computer that never learnt of the controller at control (review 628); L19's plan says them after its VMs.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import os
import socket
import struct
import types
from pathlib import Path

import pytest
import yaml
from harness import REPO

from claude_vm.control import bootstrap, names, on
from claude_vm.control.client import state
from claude_vm.engine import fleet as fleets
from claude_vm.engine import report, routes
from claude_vm.fleet import machines, paths, record, sealed, vaultkey
from claude_vm.guest import account
from claude_vm.runs import ask
from claude_vm.schema import check as checks
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner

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
REAL_HALF = bootstrap._half
AT = "192.0.2.9"


def _key(kind: str, fill: int) -> hostkeys.Key:
    blob = struct.pack(">I", len(kind)) + kind.encode() + struct.pack(">I", 32) + bytes([fill]) * 32
    return hostkeys.Key(kind, base64.b64encode(blob).decode())


def _hostless(monkeypatch, tmp_path: Path, answer: str) -> tuple[paths.Home, list[str], list[object], Path]:
    """A fleet with no Proxmox host, its record and its vault made, control --on's outside stood in: the machine
    resolved, the terminal, the passphrases, the probe, the enrolment and the half, whose answered call is kept; the
    export written by the real export.checked and export.write (review 687's C1) to the target returned."""
    where = paths.home(REPO)
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    if record.read(where) is None:
        record.write(where, record.first(record.new_id()))
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    sealed.put(where, key, "anthropic_api_key", Secret("sk-ant-api03-on"))
    asked: list[str] = []
    met: list[object] = []

    async def answered(_ctx, text, default, choices=(), hidden=False, **_kwargs):
        asked.append(text)
        return answer if text.endswith("(yes/no)") else Secret("typed")

    async def passphrase(_ctx, *_given):
        met.append(("passphrase",))
        return Secret("a long passphrase for the export")

    async def probed(_ctx, _host, plan, reached, folder):
        met.append(("probed", plan.ip, plan.port, reached, folder))
        return monkeypatch.probing

    async def enrolled(_ctx, _host, plan, reached, public, folder, reaching):
        met.append(("enrolled", plan.ip, reached, public.split()[0], folder, reaching))
        return True, ""

    def half(given):
        async def answering(way, typed, secrets, head):
            met.append(("answered", given.where.every, given.where.key().reveal(), way, typed.reveal(), secrets, head))
            given.said.extend(monkeypatch.half_said)
            return bootstrap.EXITS["failed"] if monkeypatch.half_said else bootstrap.EXITS["done"]

        return types.SimpleNamespace(answered=answering)

    program = {"ssh_executable": types.SimpleNamespace(value="/opt/ssh/bin/ssh")}
    host = _Opened(vault_key=key, values=program, environ={})

    async def resolving(_job, machine, _environ, ssh):
        met.append(("resolved", ssh))
        return on.Reached(machine, AT, "me", 2222)

    monkeypatch.probing = on.Probed(types.SimpleNamespace(first_use=False), _key("ssh-ed25519", 1))
    monkeypatch.half_said = []
    monkeypatch.setattr(on, "resolved", resolving)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "shows", lambda: True)
    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(bootstrap, "released", lambda _root: None)
    monkeypatch.setattr(bootstrap, "_passphrase", passphrase)
    monkeypatch.setattr(fleets, "open_machines", lambda *_a, **_k: host)
    monkeypatch.setattr(on, "aliased", lambda *_: "")
    monkeypatch.setattr(on, "probed", probed)
    monkeypatch.setattr(on, "enrolled", enrolled)
    monkeypatch.setattr(bootstrap, "_half", half)
    return where, asked, met, tmp_path / "fleet.age"


class _Opened(types.SimpleNamespace):
    def __enter__(self):
        return self

    def __exit__(self, *_) -> None:
        return None


def test_control_on_says_its_plan_on_a_hostless_fleet_s_machine_and_a_no_makes_nothing(
    monkeypatch, tmp_path, capsys
) -> None:
    """Card L20g: the plan names the controller and the machine as ssh reaches it (by ssh_executable, review 687's L5),
    the account and its expiry (H2), the key pinned at first use and where, what it changes there (H6), then the yes;
    a no makes nothing, the machine not reached and no export written."""
    where, asked, met, target = _hostless(monkeypatch, tmp_path, "no")
    folder = state.folder(where)
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == bootstrap.LEFT and not (folder / bootstrap.KEY).exists()
    assert met == [("resolved", "/opt/ssh/bin/ssh")] and not target.exists()
    plan = asked[0].splitlines()
    told = {"machine": "ctl.example.net", "address": AT, "user": "me", "port": 2222, "name": "ctl"}
    assert plan[0] == on.PLANNED[0].format(**told)
    assert plan[2] == on.PLANNED[2].format(**told, known_hosts=folder / state.KNOWN_HOSTS)
    assert names.BOOTSTRAP in plan[1] and "expiry a day after it is made" in plan[1] and plan[4] == on.PLANNED[4]
    assert plan[-1] == "Install it? (yes/no)"


def test_control_on_s_yes_probes_then_runs_the_real_export_the_enrolment_and_control_s_half_at_a_where_with_no_host(
    monkeypatch, tmp_path, capsys
) -> None:
    """Card L20g: after the yes, the probe (review 687's H1 and H2), the export by the real export.checked and
    export.write (C1), the bootstrap key and its record at the machine's port (H5), the enrolment, then control's half
    at a Where with no Proxmox host and no host's secrets, the head naming no VMID (HANDED_ON)."""
    where, _, met, target = _hostless(monkeypatch, tmp_path, "yes")
    folder = state.folder(where)
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["done"], (
        capsys.readouterr().err
    )
    assert [each[0] for each in met] == ["resolved", "probed", "passphrase", "enrolled", "passphrase", "answered"]
    public = (folder / f"{bootstrap.KEY}.pub").read_text().split()[0]
    reached = on.Reached("ctl.example.net", AT, "me", 2222)
    assert met[1] == ("probed", AT, 2222, reached, folder)
    assert met[3] == ("enrolled", AT, reached, public, folder, monkeypatch.probing)
    _, every, key, way, typed, secrets, head = met[5]
    assert (every, way, secrets) == ((), routes.Way(()), {}) and typed == "a long passphrase for the export"
    assert key.startswith("AGE-SECRET-KEY-")
    assert head["vmid"] is None and head["name"] == "ctl" and head["address"] == AT
    assert head["exported"].startswith(bootstrap.EXPORTED.format(target=target)) and target.is_file()
    kept = bootstrap.recorded(folder)
    assert (kept["vmid"], kept["port"], kept["export"]) == (0, 2222, str(target))


def test_a_refusal_the_probe_meets_is_said_before_anything_is_asked_or_made_there(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's H1 and H2: a machine whose key differs, or that cannot take the controller, is refused at the probe,
    before the export's passphrase, the export and the sudo password."""
    where, _, met, target = _hostless(monkeypatch, tmp_path, "yes")
    monkeypatch.probing = on.NFTABLES.format(machine="ctl.example.net")
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == monkeypatch.probing
    assert [each[0] for each in met] == ["resolved", "probed"] and not target.exists()
    assert not (state.folder(where) / bootstrap.KEY).exists()


def test_a_refusal_after_the_enrolment_names_the_machine_and_says_the_account_stays_and_how_to_remove_it(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's L2 and H2: control's half's words said of the machine, with --on's own line to run again, and the
    bootstrap account's expiry and the command that removes it now."""
    _, _, _, target = _hostless(monkeypatch, tmp_path, "yes")
    lost = bootstrap.INSTALL_LOST.format(why="timed out")
    monkeypatch.half_said = [lost]
    values = {"on": "ctl.example.net", "export": str(target)}
    assert bootstrap.control(None, **values) == bootstrap.EXITS["failed"]
    noun, line = on.spoken("ctl.example.net", values)
    again = on.printer.said("{line}", {"line": line})
    remove = on.REMOVE.format(machine="ctl.example.net", account=names.BOOTSTRAP, rule=names.BOOTSTRAP_RULE)
    assert capsys.readouterr().err.splitlines() == [
        f"error: {noun}'s install of the release did not answer (timed out): what was made stays, and {again} run"
        " again goes on",
        on.OPEN.format(account=names.BOOTSTRAP, machine="ctl.example.net", remove=remove),
    ]
    assert again.startswith("aw control") and "--on ctl.example.net" in again


def test_a_record_handing_over_sends_the_last_step_again_before_anything_is_asked(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's H4: a fleet's record handing over to a controller goes to control's half's rehanded, no plan asked
    nor anything made; a name it hands over that machines.yml does not list is refused there (UNHOSTED_LEFT)."""
    where, asked, met, target = _hostless(monkeypatch, tmp_path, "yes")
    monkeypatch.setattr(bootstrap, "_half", REAL_HALF)
    controller = record.new_id()
    handing = record.HandingOver(controller, ("vm-gone",))
    record.write(where, dataclasses.replace(record.read(where), handing_over=handing))
    folder = state.folder(where)
    plan = bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False, 2222)
    assert bootstrap.prepared(folder, plan) is None
    bootstrap._record(folder, plan, 0)
    kept = json.loads((folder / bootstrap.RECORD).read_text())
    (folder / bootstrap.RECORD).write_text(json.dumps({**kept, "fleet_key": HOST_KEY}))
    monkeypatch.setattr(bootstrap, "client_kept", lambda _: (controller, "ctl.example.ts.net"))
    monkeypatch.setattr(bootstrap, "client_name", lambda _: "ctl.example.ts.net")
    monkeypatch.setattr(bootstrap, "held_key", lambda _: None)
    monkeypatch.setattr(report, "say", lambda *_: None)
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["failed"]
    said = bootstrap.UNHOSTED_LEFT.format(record=record.path(where), names="vm-gone")
    assert capsys.readouterr().err.strip() == said and asked == [] and not target.exists()
    assert [each[0] for each in met] == ["resolved"]


def test_a_second_machine_s_plan_is_refused_before_the_yes_with_control_on_s_own_line(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's M3: a record of control --on's plan for another machine refuses this one before anything is asked,
    naming the line that runs it as planned and how to put the controller elsewhere."""
    where, asked, _, target = _hostless(monkeypatch, tmp_path, "yes")
    folder = state.folder(where)
    other = bootstrap.Plan("", "", 0, "", "", "", "other", "192.0.2.77/32", "", "", False)
    assert bootstrap.prepared(folder, other) is None
    bootstrap._record(folder, other, 0)
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["refused"]
    err = capsys.readouterr().err.strip()
    assert err.startswith(f"error: {folder / bootstrap.RECORD} keeps control --on's plan for the controller other on")
    again = on.line("control", {"on": "192.0.2.77", "name": "other"}, refused=False, host_flag="")
    assert f"({again})" in err and "sudo userdel -r aw-bootstrap" in err and asked == []


def test_control_on_with_no_screen_or_an_address_and_no_name_or_an_odd_name_is_refused_plainly_before_anything(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's M1 and L3: no screen for the passkey's link (NO_SCREEN); an address, which names no controller,
    with no --name; a name no controller takes, said in a sentence; --name given with --on names it."""
    _, asked, _, target = _hostless(monkeypatch, tmp_path, "no")
    monkeypatch.setattr(ask, "shows", lambda: False)
    assert bootstrap.control(None, on="ctl.example.net") == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == bootstrap.NO_SCREEN
    monkeypatch.setattr(ask, "shows", lambda: True)
    assert bootstrap.control(None, on=AT, export=str(target)) == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip().startswith(f"error: {AT} is an address, which names no controller")
    assert bootstrap.control(None, on="under_score.example.net") == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == on.UNNAMED.format(name="under_score") and asked == []
    assert bootstrap.control(None, on=AT, name="ctl", export=str(target)) == bootstrap.EXITS["refused"]
    assert asked[0].startswith(f"The controller ctl goes on {AT}")
    assert on.named("Ctl.Example.Net.", {}) == ("ctl", "") and on.named(AT, {"name": "ctl"}) == ("ctl", "")
    assert on.named("x", {"name": "-ctl"}) == ("", on.UNNAMED.format(name="-ctl"))


def test_a_machine_ssh_resolves_to_a_listed_machine_s_address_or_this_computer_s_is_refused(home, monkeypatch) -> None:
    """Review 687's M2: the name as ssh resolves it, an alias, refused where its address is a listed machine's, however
    that one is named, or this computer's."""
    found = {"build.example.net": "192.0.2.41", socket.gethostname(): "192.0.2.50"}

    def resolving(name, *_):
        if name.startswith("192.0.2."):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (name, 0))]
        if name not in found:
            raise socket.gaierror(socket.EAI_NONAME, "unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (found[name], 0))]

    monkeypatch.setattr(on.socket, "getaddrinfo", resolving)
    built = on.MEMBER.format(machine="b", how="by your ssh at 192.0.2.41, an alias of", name="build-box")
    assert on.aliased(home, on.Reached("b", "192.0.2.41", "me", 22)) == built
    pi = on.MEMBER.format(machine="p", how="by your ssh at 192.0.2.40, an alias of", name="pi")
    assert on.aliased(home, on.Reached("p", "192.0.2.40", "me", 22)) == pi
    for address in ("192.0.2.50", "127.0.1.1"):
        assert on.aliased(home, on.Reached("me", address, "me", 22)) == on.HERE.format(machine="me")
    assert on.aliased(home, on.Reached("ctl", AT, "me", 22)) == ""


class _Route:
    """routes.settle's route for probed: the machine's Target, its first use's scratch file fresh in folder, and the
    Target past it, which checks the key filed there."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    async def targets(self, found):
        return (types.SimpleNamespace(identity=found[0].identity),)

    async def first_use(self, at, *, again=False):
        assert again
        self.folder.mkdir()
        scratch = hostkeys.fresh(self.folder, at.identity)
        return types.SimpleNamespace(known_hosts=scratch, first_use=True, identity=at.identity)

    def checked(self, first):
        return types.SimpleNamespace(**{**vars(first), "first_use": False})


def test_the_probe_is_strict_against_a_pinned_key_and_refuses_another_kind_of_key_or_nftables_before_any_question(
    monkeypatch, tmp_path
) -> None:
    """Review 687's H1, H2 and L5: the probe takes the key at a first use, or checks the one pinned for the address
    strictly; a key that differs, one that is no ed25519 key and nftables.service enabled are refused, each a sentence
    of its own; the Target past the probe checks the key it took."""
    plan = bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False, 2222)
    reached = on.Reached("ctl", AT, "me", 2222)
    ed, other, ecdsa = _key("ssh-ed25519", 1), _key("ssh-ed25519", 2), _key("ecdsa-sha2-nistp256", 3)
    ran: list[tuple[bool, tuple[str, ...]]] = []
    host = types.SimpleNamespace(environ={})
    ctx = types.SimpleNamespace(job=None)
    folder = tmp_path / "state"
    folder.mkdir()

    async def run(job, target, command, stdin, limits, env):
        ran.append((target.first_use, tuple(command)))
        if target.first_use:
            target.known_hosts.write_text(f"{target.identity} {monkeypatch.offered.text}\n")
        elif monkeypatch.offered not in hostkeys.kept(target.known_hosts, target.identity):
            return runner.Unreachable("@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@")
        return runner.Done(0, (monkeypatch.state,), "")

    def probe(offered: hostkeys.Key, state_: str, case: str) -> object:
        monkeypatch.offered, monkeypatch.state = offered, state_
        monkeypatch.setattr(routes, "settle", lambda *_a, **_k: asyncio.sleep(0, _Route(tmp_path / case)))
        return asyncio.run(on.probed(ctx, host, plan, reached, folder))

    monkeypatch.setattr(runner, "run", run)
    told = {"machine": "ctl", "user": "me", "port": 2222}
    first = probe(ed, "disabled", "first")
    assert isinstance(first, on.Probed) and first.key == ed and first.target.first_use is False
    assert ran == [(True, on.PROBE)]
    assert probe(ecdsa, "disabled", "ecdsa") == on.NOT_ED25519.format(**told, kind="ecdsa-sha2-nistp256")
    assert probe(ed, "enabled", "enabled") == on.NFTABLES.format(**told)
    (folder / state.KNOWN_HOSTS).write_text(f"{AT} {ed.text}\n")
    ran.clear()
    differs = probe(other, "disabled", "differs")
    assert differs.startswith("error: ctl's host key is not the one") and f"ssh-keygen -R {AT}" in differs
    assert ran == [(False, on.PROBE)]
    pinned = probe(ed, "disabled", "pinned")
    assert isinstance(pinned, on.Probed) and pinned.key == ed and ran[-1] == (False, on.PROBE)


def test_the_enrolment_makes_the_bootstrap_account_on_the_probed_target_and_pins_the_key_it_took(
    monkeypatch, tmp_path
) -> None:
    """Card L20g: the account made with the bootstrap key alone and the sudo password typed, on the Target past the
    probe; the key it took pinned for the address, and a key filed for it already the same kept as it is, another
    refused (review 687's M4, fault B). One not made is said, and said as not made."""
    given: list[object] = []

    async def made(job, target, keys, *, env, password):
        given.append((target, keys, password._source().reveal()))
        return outcome

    async def typed(*_a, **_k):
        return Secret("sudo")

    monkeypatch.setattr(account, "bootstrap", made)
    monkeypatch.setattr(ask, "ask", typed)
    plan = bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False)
    reached = on.Reached("ctl", AT, "me", 2222)
    host, ctx = types.SimpleNamespace(environ={}), types.SimpleNamespace(job=None)
    key = hostkeys.Key(*HOST_KEY.split())
    reaching = on.Probed("past the probe", key)
    outcome = account.Made(True, (), 0, 0)
    folder = tmp_path / "state"
    folder.mkdir()
    public = "ssh-ed25519 AAAA bootstrap"
    assert asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, reaching)) == (True, "")
    assert given == [("past the probe", (public,), "sudo")]
    assert (folder / state.KNOWN_HOSTS).read_text() == f"{AT} {HOST_KEY}\n"
    assert asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, reaching)) == (True, "")
    assert (folder / state.KNOWN_HOSTS).read_text() == f"{AT} {HOST_KEY}\n"
    another = on.Probed("past the probe", _key("ssh-ed25519", 2))
    made_, said = asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, another))
    assert made_ is True and said.startswith("error: the control VM's host key") and "is not the one" in said
    outcome = account.NotReached("refused")
    said = asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, reaching))
    assert said == (False, on.UNENROLLED.format(machine="ctl", account=names.BOOTSTRAP, why="refused"))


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
