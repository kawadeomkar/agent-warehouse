"""control --on <machine> refused before anything, and what every plan of control's says plainly (card L20c,
lib/claude_vm/control/on.py; docs/architecture/engine/12-handover.md §16.12; N-23 section 13's points 10, 21 and 23).

Every case runs in this process against a fleet in the test's own home (conftest.py's aw_home): one host, nuc, at a
made-up name of its own, and machines.yml written by the test.

- By name: this computer (localhost, a loopback or unspecified address, its own host name), a machine machines.yml
  lists (its name or its address, in any case and with a trailing dot) and the fleet's Proxmox host (its folder's name
  or its address); a control VM's option (--rebuild too) given with --on; machines.yml that cannot be read. A fleet
  with a Proxmox host (card L20h) is tests/unit/test_control_bootstrap.py's, against its fake Proxmox.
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
from hypothesis import example, given
from hypothesis import strategies as st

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
        ("127.1", on.HERE.format(machine="127.1")),
        ("PI", on.MEMBER.format(machine="PI", how="the name of", name="pi")),
        ("pi.example.net", ""),
    ],
)
def test_a_controller_never_goes_on_this_computer_a_fleet_member_or_its_proxmox_host_by_name(home, given, sentence):
    assert on.refusal(home, given) == sentence


# This computer's host name in the property below, a dotted one, so its first label is a name of its own.
OWN = "box.example.lan"
# What names this computer, written out here: loopback's names, the host name whole and its first label.
HERE_NAMES = ("localhost", "localhost.localdomain", OWN, "box")
# What the fleet the home fixture writes names: its host's folder and address, each listed machine's name and address.
HOSTED = {"nuc": "the name of", HOST_ADDRESS: "the address of"}
LISTED_NAMES = {
    "pi": ("the name of", "pi"),
    "192.0.2.40": ("the address of", "pi"),
    "build-box": ("the name of", "build-box"),
    "build.example.net": ("the address of", "build-box"),
}
LOOPBACK_FORMS = ("127.0.0.1", "127.1", "127.255.0.9", "0x7f.1", "0177.0.0.1", "2130706433", "0", "0.0.0.0", "0x0")
BASES = st.sampled_from([*HERE_NAMES, *HOSTED, *LISTED_NAMES, *LOOPBACK_FORMS, "box.other", "lan"]) | st.one_of(
    st.ip_addresses(v=4).map(str),
    st.from_regex(r"[a-z0-9-]{1,12}(\.[a-z0-9-]{1,12}){0,3}", fullmatch=True),
    st.sampled_from([*HOSTED, *LISTED_NAMES]).map(lambda name: f"{name}.example.net"),
)


@st.composite
def _given_names(draw: st.DrawFn) -> str:
    """A name control --on may be given: the fleet's, this computer's, a loopback form or another, in a drawn case and
    with or without a trailing dot."""
    base = draw(BASES)
    upper = draw(st.lists(st.booleans(), min_size=len(base), max_size=len(base)))
    cased = "".join(character.upper() if up else character for character, up in zip(base, upper, strict=True))
    return cased + draw(st.sampled_from(["", "."]))


def _sentence(given: str) -> str:
    """The refusal of given, worked out from the names above: HERE for this computer, a loopback or unspecified IPv4
    form inet_aton takes; HOST for the host's folder or address; MEMBER for a listed machine's; "" for any other."""
    bare = given.casefold().removesuffix(".")
    try:
        packed = socket.inet_aton(bare)
    except OSError:
        packed = b""
    if bare in HERE_NAMES or packed[:1] == b"\x7f" or packed == bytes(4):
        return on.HERE.format(machine=given)
    if bare in HOSTED:
        return on.HOST.format(machine=given, how=HOSTED[bare], host="nuc")
    if bare in LISTED_NAMES:
        how, name = LISTED_NAMES[bare]
        return on.MEMBER.format(machine=given, how=how, name=name)
    return ""


def test_a_name_is_refused_exactly_when_it_is_this_computer_a_fleet_member_or_its_proxmox_host(
    home, monkeypatch
) -> None:
    """on.refusal(home, given) is _sentence(given), at a computer whose host name has a dot: HERE where given,
    case-folded and without a trailing dot, is a loopback or unspecified form, the host name or its first label; HOST
    or MEMBER where it names the host or a listed machine; "" for any other."""
    monkeypatch.setattr(socket, "gethostname", lambda: OWN)

    @given(name=_given_names())
    @example(name="127.0.0.2")
    @example(name="0.0.0.0")
    @example(name="LocalHost.LocalDomain.")
    @example(name="Box.Example.Lan")
    @example(name="BOX.")
    @example(name="box.other")
    @example(name="build.example.net.")
    @example(name="nuc")
    @example(name="Pve-Lab.example.net")
    @example(name="ctl.example.net")
    def refused(name: str) -> None:
        assert on.refusal(home, name) == _sentence(name), name

    refused()


def test_control_on_is_refused_before_anything_and_says_why_first(home, capsys) -> None:
    assert checks.check("control", {"on": "ctl.example.net"}) is None
    cases = [
        ({"on": "pi"}, on.MEMBER.format(machine="pi", how="the name of", name="pi")),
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
    assert on.said_plainly(["pi"], rebuilding=True) == [on.PERSON, on.WEAKER_ONE.format(names="pi"), on.REPROVED_ONE]
    assert on.said_plainly(["pi", "box"], rebuilding=True)[-1] == on.REPROVED
    for reproved in (on.REPROVED, on.REPROVED_ONE):
        assert "never learnt" not in reproved and "control reviewed, which ends the devices' review, then" in reproved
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

    async def passphrase(_ctx, *given):
        met.append(("passphrase",))
        if monkeypatch.store_untyped and given[:1] != (bootstrap.EXPORT_ASK,):
            return monkeypatch.store_untyped
        return Secret("a long passphrase for the export")

    async def probed(_ctx, _host, plan, reached, folder):
        met.append(("probed", plan.ip, plan.port, reached, folder))
        return monkeypatch.probing

    async def enrolled(_ctx, _host, plan, reached, public, folder, reaching):
        met.append(("enrolled", plan.ip, reached, public.split()[0], folder, reaching))
        return True, monkeypatch.unpinned

    def half(given):
        async def answering(way, typed, secrets, head):
            met.append(("answered", given.where.every, given.where.key().reveal(), way, typed.reveal(), secrets, head))
            met.append(("sealed", [each.reveal() for each in given.sealed_with]))
            if isinstance(monkeypatch.half_said, BaseException):
                raise monkeypatch.half_said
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
    monkeypatch.store_untyped = monkeypatch.unpinned = ""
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
    left = "Stopped before anything was made: the yes was left."
    assert capsys.readouterr().err.strip() == left and not (folder / bootstrap.KEY).exists()
    assert [each[0] for each in met] == ["resolved", "probed"] and not target.exists()
    plan = asked[0].splitlines()
    told = {"machine": "ctl.example.net", "address": AT, "user": "me", "port": 2222, "name": "ctl"}
    assert plan[0] == on.PLANNED[0].format(**told)
    assert plan[2] == on.PLANNED[2].format(**told, known_hosts=folder / state.KNOWN_HOSTS)
    assert names.BOOTSTRAP in plan[1] and "expiry a day after it is made" in plan[1]
    assert tuple(plan[4:6]) == on.PLANNED[4:6]
    assert "apt sources, each added only where the machine has none of its own" in plan[4]
    assert "your firewall, your apt's upgrade settings" in plan[5]
    assert plan[-1] == "Install it? (yes/no)"
    # test: card L86 (review 724's M1), with no host the plan names no pool's mark, Proxmox or rebuild
    assert plan[-4:-1] == [on.SECOND_ALONE, on.PERSON, bootstrap.EXPORTING_ALONE.format(target=target)], plan
    assert not [each for each in ("pool's mark", "Proxmox", "control --rebuild") if each in asked[0]], asked[0]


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
    steps = ["resolved", "probed", "passphrase", "enrolled", "passphrase", "answered", "sealed"]
    assert [each[0] for each in met] == steps
    public = (folder / f"{bootstrap.KEY}.pub").read_text().split()[0]
    reached = on.Reached("ctl.example.net", AT, "me", 2222)
    assert met[1] == ("probed", AT, 2222, reached, folder)
    assert met[3] == ("enrolled", AT, reached, public, folder, monkeypatch.probing)
    _, every, key, way, typed, secrets, head = met[5]
    assert (every, way, secrets) == ((), routes.Way(()), {}) and typed == "a long passphrase for the export"
    assert met[6] == ("sealed", ["a long passphrase for the export"])
    assert key.startswith("AGE-SECRET-KEY-")
    assert head["vmid"] is None and head["name"] == "ctl" and head["address"] == AT
    assert head["exported"].startswith(bootstrap.EXPORTED.format(target=target)) and target.is_file()
    kept = bootstrap.recorded(folder)
    assert (kept["vmid"], kept["port"], kept["export"]) == (0, 2222, str(target))
    assert bootstrap._export_stale(where, kept) == ""


def test_a_refusal_the_probe_meets_is_said_before_anything_is_asked_or_made_there(
    monkeypatch, tmp_path, capsys
) -> None:
    """Review 687's H1 and H2: a machine whose key differs, or that cannot take the controller, is refused at the probe,
    before the plan's question (review 692's H1), the export's passphrase, the export and the sudo password."""
    where, asked, met, target = _hostless(monkeypatch, tmp_path, "yes")
    monkeypatch.probing = on.LOGGED_IN.format(machine="ctl.example.net", user="me", port=2222, state="Running")
    assert bootstrap.control(None, on="ctl.example.net", export=str(target)) == bootstrap.EXITS["refused"]
    assert capsys.readouterr().err.strip() == monkeypatch.probing
    assert [each[0] for each in met] == ["resolved", "probed"] and not target.exists() and asked == []
    assert not (state.folder(where) / bootstrap.KEY).exists()


@pytest.mark.parametrize("lost", ["install", "login"])
def test_a_refusal_after_the_enrolment_names_the_machine_and_says_the_account_stays_and_how_to_remove_it(
    monkeypatch, tmp_path, capsys, lost
) -> None:
    """Review 687's L2 and H2: control's half's words said of the machine, with --on's own line to run again, the
    control VM and its name said as the controller on the machine (review 699's L1), and the bootstrap account's
    expiry and the command that removes it now."""
    _, _, _, target = _hostless(monkeypatch, tmp_path, "yes")
    sentence = {
        "install": bootstrap.INSTALL_LOST.format(why="timed out"),
        "login": bootstrap.LOGIN_LOST.format(host="pve", why="timed out", name="ctl"),
    }[lost]
    monkeypatch.half_said = [sentence]
    values = {"on": "ctl.example.net", "export": str(target)}
    assert bootstrap.control(None, **values) == bootstrap.EXITS["failed"]
    noun, line = on.spoken("ctl.example.net", values)
    again = on.printer.said("{line}", {"line": line})
    remove = on.REMOVE.format(machine="ctl.example.net", account=names.BOOTSTRAP, rule=names.BOOTSTRAP_RULE)
    said = {
        "install": f"error: {noun}'s install of the release did not answer (timed out): what was made stays, and"
        f" {again} run again goes on",
        "login": f"error: the host pve's administrator could not sign in (timed out): the controller ctl on {noun} is"
        f" made and stays, and {again} run again signs in again and finishes the hand-over",
    }[lost]
    assert capsys.readouterr().err.splitlines() == [
        said,
        on.OPEN.format(account=names.BOOTSTRAP, machine="ctl.example.net", remove=remove),
    ]
    assert again.startswith("aw control") and "--on ctl.example.net" in again


def test_a_plan_at_a_fleet_with_no_host_names_no_pool_proxmox_or_rebuild_and_one_machine_as_one() -> None:
    """Card L86 (review 724's M1 and L3): with no Proxmox host the plan's second copy names no Proxmox and no rebuild,
    saying plainly that nothing rebuilds a lost controller there (aw init --import reads no export without a host's
    folder: fleet/importing.py's NO_HOST), and the adopted machines' way back names no pool's mark; with a host both
    stay; one machine is said as one, two as two, either way."""
    alone = on.said_plainly(["pi", "box"], hosted=False)
    assert alone == [on.SECOND_ALONE, on.PERSON, on.WEAKER.format(names="pi, box"), on.UNREACHED_ALONE]
    for each in ("pool's mark", "Proxmox", "control --rebuild", "control VM"):
        assert not [said for said in alone if each in said], (each, alone)
    assert "pool's mark" in on.UNREACHED
    assert on.said_plainly(["pi"])[2:] == [on.WEAKER_ONE.format(names="pi"), on.UNREACHED]
    assert "Proxmox" in bootstrap.EXPORTING and "Proxmox" not in bootstrap.EXPORTING_ALONE


@pytest.mark.parametrize(
    ("one", "many"),
    [
        ("HANDING_ADOPTED_ONE", "HANDING_ADOPTED"),
        ("ADOPTED_UNHANDED_ONE", "ADOPTED_UNHANDED"),
        ("UNHOSTED_LEFT_ONE", "UNHOSTED_LEFT"),
    ],
)
def test_each_sentence_of_the_adopted_machines_says_one_as_one(one, many) -> None:
    """Card L86 (review 724's L3): each sentence that names the adopted machines has a form for one, said of one."""
    filled = {"names": "pi", "why": "x", "record": "/f", "control": "aw control"}
    said = getattr(bootstrap, one).format(**filled)
    assert "pi" in said and " them" not in said and " machines " not in said, said
    assert getattr(bootstrap, many).format(**{**filled, "names": "pi, box"}) != said


def test_a_hand_over_s_line_to_run_again_is_control_on_s_once() -> None:
    """Card L20i's run in containers: the hand-over's sentences (adopted.py's, taken.py's) name control's run again by
    its line, program first; under --on each says --on's line once, never the program twice. Card L86: one machine
    left is said as one, two as two."""
    from claude_vm.control import adopted
    from claude_vm.control.client import taken

    noun, line = on.spoken("ctl.example.net", {"on": "ctl.example.net"})
    again = on.printer.said("{line}", {"line": line})
    for left, them in ((["on-b"], "it"), (["on-b", "on-c"], "them")):
        still = adopted._still(left)
        assert still.startswith(f"Still to hand over, on this computer's record's list: {', '.join(left)}. "), still
        assert bootstrap.worded(still, noun, line).endswith(f" {again} run again goes on from {them}.")
    filled = {"names": "on-b", "vault": "/fleet/vault.age", "control": taken.Line("control", {})}
    kept = on.printer.said(taken.LEFT_TO_HAND_ONE, filled)
    assert bootstrap.worded(kept, noun, line).endswith(f"the run that hands it over: {again} goes on from it.")
    assert kept.startswith("The adopted machine on-b is still to hand over, so ")
    assert again.startswith("aw control --on ctl.example.net") and again.count("aw") == 1


@pytest.mark.parametrize("ending", ["refused", "cancelled"])
def test_a_run_whose_last_step_closed_the_bootstrap_account_never_says_it_stays(
    monkeypatch, tmp_path, capsys, ending
) -> None:
    """Card L20i's run in containers and review 722's L6: the half's last step closed the bootstrap account, its key
    file still kept, then an adopted machine was left to hand over or the run was cancelled; the run never says OPEN
    (the account stays)."""
    _, _, _, target = _hostless(monkeypatch, tmp_path, "yes")
    left = "Still to hand over, on this computer's record's list: on-b."
    monkeypatch.half_said = [left]
    faked = bootstrap._half

    def half(given):
        async def answered(*args):
            status = await faked(given).answered(*args)
            given.closed[0] = True
            assert (given.folder / bootstrap.KEY).exists()
            if ending == "cancelled":
                raise asyncio.CancelledError
            return status

        return types.SimpleNamespace(answered=answered)

    monkeypatch.setattr(bootstrap, "_half", half)
    status = bootstrap.control(None, on="ctl.example.net", export=str(target))
    err = capsys.readouterr().err
    assert status != bootstrap.EXITS["done"] and f"The account {names.BOOTSTRAP} stays" not in err, err
    assert ending == "cancelled" or (status, err.splitlines()) == (bootstrap.EXITS["failed"], [left])


@pytest.mark.parametrize("stop", ["unpinned", "store_untyped", "cancelled"])
def test_every_stop_after_the_enrolment_says_the_account_stays_and_how_to_remove_it(
    monkeypatch, tmp_path, capsys, stop
) -> None:
    """Review 692's L1 and L2: the pin's refusal, the store's passphrase not typed and a cancel in control's half each
    end the run with OPEN, the account made (faults FF and FG)."""
    _, _, _, target = _hostless(monkeypatch, tmp_path, "yes")
    sentence = "error: the stop's own words"
    if stop == "cancelled":
        monkeypatch.half_said = asyncio.CancelledError()
    else:
        setattr(monkeypatch, stop, sentence)
    status = bootstrap.control(None, on="ctl.example.net", export=str(target))
    remove = on.REMOVE.format(machine="ctl.example.net", account=names.BOOTSTRAP, rule=names.BOOTSTRAP_RULE)
    err = capsys.readouterr().err.splitlines()
    assert status != bootstrap.EXITS["done"]
    assert err[-1] == on.OPEN.format(account=names.BOOTSTRAP, machine="ctl.example.net", remove=remove), err
    assert stop == "cancelled" or err[-2] == sentence


def test_a_record_of_another_port_is_another_plan_and_its_own_port_is_this_one(tmp_path) -> None:
    """Review 692's L5 (fault FD): a record of control --on's plan at port 2222 refuses the same machine's plan at 22,
    whose kept fields alone are the same, and takes the plan at 2222."""
    folder = tmp_path / "state"
    folder.mkdir()
    at_2222 = bootstrap.Plan("", "", 0, "", "", "", "ctl", f"{AT}/32", "", "", False, 2222)
    bootstrap._record(folder, at_2222, 0)
    at_22 = dataclasses.replace(at_2222, port=22)
    assert "port" not in at_22.kept and at_2222.kept == {**at_22.kept, "port": 2222}
    assert on.second(folder, at_2222, "ctl") == ""
    assert on.second(folder, at_22, "ctl").startswith(f"error: {folder / bootstrap.RECORD} keeps control --on's plan")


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
    said = bootstrap.UNHOSTED_LEFT_ONE.format(record=record.path(where), names="vm-gone")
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
    that one is named, or this computer's, told by a bind there (review 692's L3)."""
    found = {"build.example.net": "192.0.2.41"}

    def resolving(name, *_):
        if name.startswith("192.0.2."):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (name, 0))]
        if name not in found:
            raise socket.gaierror(socket.EAI_NONAME, "unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (found[name], 0))]

    monkeypatch.setattr(on.socket, "getaddrinfo", resolving)
    monkeypatch.setattr(on, "local", lambda address: address == "192.0.2.50")
    built = on.MEMBER.format(machine="b", how="by your ssh at 192.0.2.41, an alias of", name="build-box")
    assert on.aliased(home, on.Reached("b", "192.0.2.41", "me", 22)) == built
    pi = on.MEMBER.format(machine="p", how="by your ssh at 192.0.2.40, an alias of", name="pi")
    assert on.aliased(home, on.Reached("p", "192.0.2.40", "me", 22)) == pi
    for address in ("192.0.2.50", "127.0.1.1"):
        assert on.aliased(home, on.Reached("me", address, "me", 22)) == on.HERE.format(machine="me")
    assert on.aliased(home, on.Reached("ctl", AT, "me", 22)) == ""


def test_this_computer_s_own_address_binds_and_another_does_not() -> None:
    assert on.local("127.0.0.1") and not on.local("192.0.2.77")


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


def test_the_probe_is_strict_against_a_pinned_key_and_refuses_what_would_fail_or_change_the_machine_after_the_yes(
    monkeypatch, tmp_path
) -> None:
    """Review 687's H1, H2 and L5, review 692's H1 and M1: the probe takes the key at a first use, or checks the one
    pinned for the address strictly; a key that differs, one that is no ed25519 key, a Tailscale with a login (but one
    an earlier run's record accounts for) or unread, and no one interface holding the address are refused, each a
    sentence of its own; the Target past the probe checks the key it took."""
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
        return runner.Done(0, monkeypatch.state, "")

    def probe(offered: hostkeys.Key, said: tuple[str, ...], case: str) -> object:
        monkeypatch.offered, monkeypatch.state = offered, said
        monkeypatch.setattr(routes, "settle", lambda *_a, **_k: asyncio.sleep(0, _Route(tmp_path / case)))
        return asyncio.run(on.probed(ctx, host, plan, reached, folder))

    monkeypatch.setattr(runner, "run", run)
    told = {"machine": "ctl", "user": "me", "port": 2222}
    held = f"interface eth0 {AT}"
    first = probe(ed, ("tailscale none", held), "first")
    assert isinstance(first, on.Probed) and first.key == ed and first.target.first_use is False
    assert ran == [(True, (*on.PROBE, AT))]
    assert probe(ecdsa, ("tailscale none", held), "ecdsa") == on.NOT_ED25519.format(**told, kind="ecdsa-sha2-nistp256")
    for state_ in ("Running", "Stopped", "NeedsMachineAuth"):
        logged = on.LOGGED_IN.format(**told, state=state_)
        assert probe(ed, (f"tailscale {state_}", held), f"in-{state_}") == logged
    assert isinstance(probe(ed, ("tailscale NeedsLogin", held), "out"), on.Probed)
    assert probe(ed, ("tailscale unread", held), "unread") == on.TAILNET_UNREAD.format(**told)
    unheld = on.UNHELD.format(**told, address=AT)
    assert probe(ed, ("tailscale none",), "nat") == unheld
    assert probe(ed, ("tailscale none", "interface unread"), "no-ip") == unheld
    assert probe(ed, ("tailscale none", held, f"interface wlan0 {AT}"), "two") == unheld
    (folder / state.KNOWN_HOSTS).write_text(f"{AT} {ed.text}\n")
    ran.clear()
    differs = probe(other, ("tailscale none", held), "differs")
    assert differs.startswith("error: ctl's host key is not the one") and f"ssh-keygen -R {AT}" in differs
    assert ran == [(False, (*on.PROBE, AT))]
    pinned = probe(ed, ("tailscale none", held), "pinned")
    assert isinstance(pinned, on.Probed) and pinned.key == ed and ran[-1] == (False, (*on.PROBE, AT))
    bootstrap._record(folder, plan, 0)
    assert isinstance(probe(ed, ("tailscale Running", held), "again"), on.Probed)


STATUS = '{\n  "Version": "1.80.0",\n  "BackendState": "Running",\n  "Self": {}\n}'


@pytest.mark.parametrize(
    ("tailscale", "ip", "said"),
    [
        (None, "eth0", ["tailscale none", f"interface eth0 {AT}"]),
        (STATUS, "eth0@if5", ["tailscale Running", f"interface eth0 {AT}"]),
        ("", None, ["tailscale unread", "interface unread"]),
    ],
)
def test_the_probe_s_own_script_says_tailscale_s_state_and_each_interface_that_holds_the_address(
    tmp_path, tailscale, ip, said
) -> None:
    """Review 692's H1 and M1: PROBE run by sh, as ssh runs it there, with a tailscale and an ip of the test's own (or
    none): Tailscale's BackendState, none where it is not there and unread where it says none; each interface holding
    the address, its peer cut off."""
    import shutil
    import subprocess

    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "sed").symlink_to(shutil.which("sed"))
    if tailscale is not None:
        (folder / "tailscale").write_text(f"#!/bin/sh\nprintf '%s\\n' '{tailscale}'\n")
    if ip is not None:
        line = f"2: {ip}    inet {AT}/24 brd 192.0.2.255 scope global {ip}\\       valid_lft forever"
        (folder / "ip").write_text(f'#!/bin/sh\n[ "$*" = "-o -4 address show to {AT}/32" ] && echo \'{line}\'\n')
    for each in folder.iterdir():
        if not each.is_symlink():
            each.chmod(0o755)
    env = {"PATH": str(folder), "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run([shutil.which("sh"), *on.PROBE[1:], AT], env=env, capture_output=True)
    assert done.stdout.decode().splitlines() == said and done.returncode == 0, done


def test_the_enrolment_makes_the_bootstrap_account_on_the_probed_target_and_pins_the_key_it_took(
    monkeypatch, tmp_path
) -> None:
    """Card L20g: the account made with the bootstrap key alone and the sudo password typed, on the Target past the
    probe; the key it took pinned for the address, and a key filed for it already the same kept as it is, another
    refused (review 687's M4, fault B). One not made is said as not made, one the machine stopped answering in as
    made perhaps, and a pin that cannot be written as made (review 692's L1)."""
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
    assert said == (True, on.UNSURE.format(machine="ctl", account=names.BOOTSTRAP, why="refused"))
    outcome = account.Refused(4, "expired")
    made_, said = asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, reaching))
    assert made_ is False and said.startswith(f"error: {names.BOOTSTRAP} was not made on ctl: ")
    outcome = account.Made(True, (), 0, 0)

    def unwritten(*_given):
        raise PermissionError(13, "Permission denied", str(folder / state.KNOWN_HOSTS))

    monkeypatch.setattr(bootstrap, "pinned", unwritten)
    made_, said = asyncio.run(on.enrolled(ctx, host, plan, reached, public, folder, reaching))
    unpinned = f"error: {folder / state.KNOWN_HOSTS}: Permission denied: the host key was not pinned"
    assert made_ is True and said == unpinned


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
