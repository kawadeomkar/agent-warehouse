"""control's hand-over of the fleet's VMs (lib/claude_vm/control/machines.py, card L19; §16.11), against the fake
Proxmox (tests/molecule/fake_pve_api.py) with a whole fleet folder and F30's stand-in machines: the VMs the fleet owns
listed, a member with no record left out; each VM given the fleet's key in the product's form beside the person's, on
its automation account where its record names one and vm_user's otherwise, and its cloud-init keys in Proxmox set to
that same line alone as the administrator, the account's line first, so that a new cloud-init instance leaves the line
the fleet's (card L46n); a stop after a VM, a VM gone from the pool, a VM with no address; a run again held; and the
listing's refusals in process (card L19, review 611)."""

from __future__ import annotations

import asyncio
import base64
import os
import struct
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import also_takes, filed, machine, offered, planted, ssh_stand_in
from fleet_fixture import Template
from harness import REPO, _pve
from pki import proxmox_pki
from test_aw_destroy import ALPHA, BETA, GAMMA, _fleet, _record, _vm

from claude_vm.control import machines
from claude_vm.engine import fleet
from claude_vm.fleet import hosts, paths
from claude_vm.guest import keys
from claude_vm.guest.helper import keylines_read
from claude_vm.hosts.model import Request
from claude_vm.pve import access, outside, pin
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.secret import Secret

ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes it for no key.
PASSWORD = "unit-test-administrator-password"
FLEET_ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
DELTA = 9013


def _line(seed: int, comment: str = "") -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes(range(seed, seed + 32))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


FLEET_KEY, PERSON = _line(64), _line(128, "me@laptop")
PRODUCT = f"{FLEET_KEY} agent-warehouse:fleet={FLEET_ID}:controller={CONTROLLER}"
EACH_WORKER = {"worker_fleet"}


def _renewed(path: Path, sshkeys: str) -> None:
    """A new cloud-init instance's write of the keys Proxmox lists to the file at path, as cloud-init does it: each
    line of a key it lists replaced by its own line of that key, the others kept, a blank line among them, the keys it
    lists that no line holds added at the end (upstream: cloudinit/ssh_util.py's update_authorized_keys). It keeps a
    line's spacing, where cloud-init writes every key's line again in single spaces: the test's lines are single-spaced.
    """
    given = [each.strip() for each in urllib.parse.unquote(sshkeys).splitlines() if each.strip()]
    by_key = {each.split()[1]: each for each in given}
    held = path.read_text().splitlines()
    kept = [by_key.get(each.split()[1], each) if len(each.split()) > 1 else each for each in held]
    path.write_text("".join(f"{each}\n" for each in (*kept, *(each for each in given if each not in kept))))


def _login(argv: list[str]) -> str:
    """The account an ssh line logs in as (runner's -l)."""
    return argv[argv.index("-l") + 1] if "-l" in argv else ""


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def job(home) -> Iterator[jobs.Job]:
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "control", "control", "pve", [], {"kind": "terminal"}, True)
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


def test_each_vm_takes_the_fleet_s_key_beside_the_person_s_and_proxmox_s_keys_are_the_fleet_s_alone(
    home, tmp_path: Path, pki, worker_fleet, job, monkeypatch, engine_guard
) -> None:
    """alpha's record names the automation account aw, beta's none; gamma is stopped, so the listing refuses it;
    delta is a member of the pool with no record. A stop after alpha leaves beta as it was; then beta takes the line as
    vm_user, ghost (no VM of the pool) is GONE and gamma, with no address, is refused. Each keeps the person's line,
    takes the product's line before Proxmox's keys, the person's (alpha's the product's line then the fleet's key bare,
    review 668's L4), become that line alone, beta's from the person's line and the product's (review 656's L2); a new
    cloud-init instance then leaves it the fleet's. A run again is held, and, given the probe key's line, makes the
    read job's account aw-reader through the same login for vm_user (review 730's M1)."""
    monkeypatch.setattr(machines, "PYTHON", "python3")
    monkeypatch.setattr(machines, "SUDO", "sudo")
    root = tmp_path / "machines"
    for fake, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        _vm(fake, DELTA, "delta")
        _pve(fake.base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        made = {}
        for vmid, name, automation in ((ALPHA, "alpha", "aw"), (BETA, "beta", "")):
            made[name] = machine(root, name)
            planted(fake.base, vmid, made[name])
            _record(fake, vmid, name=name, automation=automation)
            given = urllib.parse.quote(f"{PRODUCT}\n{FLEET_KEY}\n" if automation else f"{PERSON}\n{PRODUCT}\n", safe="")
            _pve(fake.base, "PUT", f"nodes/pve/qemu/{vmid}/config", sshkeys=given)
            filed(made[name], Path(os.environ["HOME"]) / ".ssh" / "agent-warehouse.known_hosts")
            (made[name].home / ".ssh").mkdir(mode=0o700, exist_ok=True)
            (made[name].home / ".ssh" / "authorized_keys").write_text(f"{PERSON}\n")
        also_takes(root, made["alpha"], "aw", line=PERSON)
        for each in made.values():
            offered(each, PERSON)
        engine_guard.first_on_path(ssh_stand_in(root, list(made.values())))
        keys_of = {ALPHA: made["alpha"], BETA: made["beta"]}
        first: list[bool] = []
        written = outside.machine_keys

        def ordered(admin, vm, line: str, first=first, keys_of=keys_of, written=written) -> bool:
            first.append(PRODUCT in (keys_of[vm.vmid].home / ".ssh" / "authorized_keys").read_text())
            return written(admin, vm, line)

        monkeypatch.setattr(outside, "machine_keys", ordered)
        done: list[tuple[str, str]] = []
        ctx = SimpleNamespace(job=job, emit=job.emit, stopping=threading.Event())

        def stop_after_alpha(name: str, identity: str, done=done, ctx=ctx) -> None:
            done.append((name, identity))
            if name == "alpha":
                ctx.stopping.set()

        key = keys.parsed(FLEET_KEY)
        assert key is not None
        where, gamma = paths.home(REPO), fake.config(GAMMA).get("sshkeys")
        with (
            fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host,
            access.login(fake.base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD)) as admin,
        ):
            with pytest.raises(machines.Refused) as refused:
                machines.every([host])
            assert str(refused.value) == machines.STILL.format(names="gamma", tail=machines.STAYS)
            stopped = {each.identity for each in fleet.members(host) if each.name == "gamma"}
            assert [each.name for each in machines.owned(host, handed=stopped)] == ["alpha", "beta", "gamma"]
            ids = {"fleet_id": FLEET_ID, "controller": CONTROLLER}
            with pytest.raises(machines.Refused) as refused:
                asyncio.run(machines.handed(ctx, host, admin, ("alpha", "beta"), key, done=stop_after_alpha, **ids))
            assert str(refused.value) == machines.STOPPED and [name for name, _ in done] == ["alpha"]
            assert (made["beta"].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n"
            assert urllib.parse.unquote(fake.config(BETA)["sshkeys"]).strip() == f"{PERSON}\n{PRODUCT}"
            ctx.stopping.clear()
            rest = ("beta", "ghost", "gamma")
            with pytest.raises(machines.Refused) as refused:
                asyncio.run(machines.handed(ctx, host, admin, rest, key, done=stop_after_alpha, **ids))
            assert str(refused.value) == machines.UNADDRESSED.format(name="gamma")
            assert [name for name, _ in done] == ["alpha", "beta", "ghost"] and done[2][1] == ""
            assert first == [True, True]
            assert all(identity.startswith("agent-warehouse-") for _, identity in done[:2])
            for name in ("alpha", "beta"):
                assert (made[name].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n{PRODUCT}\n"
            for name, account in (("alpha", "aw"), ("beta", "dev")):
                logins = {_login(each["argv"]) for each in made[name].calls()} - {""}
                assert logins == {account}, (name, logins)
            for vmid, name, account in ((ALPHA, "alpha", "aw"), (BETA, "beta", "dev")):
                assert urllib.parse.unquote(fake.config(vmid)["sshkeys"]).strip() == PRODUCT
                _renewed(made[name].home / ".ssh" / "authorized_keys", fake.config(vmid)["sshkeys"])
                read = keylines_read.listed(".ssh/authorized_keys", str(made[name].home), account)["lines"]
                assert isinstance(read, list) and [(each["fleet"], each["controller"]) for each in read] == [
                    (None, None),
                    (FLEET_ID, CONTROLLER),
                ]
            assert fake.config(GAMMA).get("sshkeys") == gamma
            writes = len(fake.writes())
            readers: list[tuple[str, ...]] = []

            async def reader_made(_ctx, _host, reached, person, name, line, readers=readers) -> str:
                readers.append((name, reached.account, person, line))
                return machines.READ_MADE.format(name=name, account="aw-reader")

            monkeypatch.setattr(machines, "_reader_made", reader_made)
            probe = _line(200)
            told = {"done": lambda *_: None, "reader": probe}
            again = asyncio.run(machines.handed(ctx, host, admin, ("alpha",), key, **told, **ids))
            keyed = machines.KEYED.format(name="alpha", account="aw", file=".ssh/authorized_keys")
            unsaid = machines.UNSAID.format(name="alpha", file=".ssh/authorized_keys")
            read = machines.READ_MADE.format(name="alpha", account="aw-reader")
            assert again == (f"{machines.ELSEWHERE.format(keyed=keyed, sources=unsaid)} {read}",), again
            assert readers == [("alpha", "aw", "dev", probe)], readers  # test: review 730's M1, after the keys
            assert len(fake.writes()) == writes
            assert (made["alpha"].home / ".ssh" / "authorized_keys").read_text() == f"{PERSON}\n{PRODUCT}\n"


@pytest.mark.parametrize(
    "line", [FLEET_KEY, f"{PRODUCT}\n{PERSON}", f"{PRODUCT} more", f" {PRODUCT}", PRODUCT.replace(" agent", "\nagent")]
)
def test_proxmox_s_keys_are_one_key_s_line_with_its_comment_or_nothing_is_read(line: str) -> None:
    """Card L46n: machine_keys takes the fleet key's one line with its comment, as the account's; a bare key, a second
    line or word, or a line spaced otherwise is refused before the configuration is read."""
    with pytest.raises(ValueError):
        outside.machine_keys(SimpleNamespace(), SimpleNamespace(), line)


def _target(name: str, **fields: object) -> SimpleNamespace:
    given = {"name": name, "vmid": 9100, "identity": f"id-{name}", "unread": "", "running": True}
    return SimpleNamespace(**(given | fields))


@pytest.mark.parametrize(
    ("found", "said"),
    [
        (
            (_target("alpha"), _target("beta", unread="beta's configuration could not be read")),
            machines.UNLISTED.format(why="beta's configuration could not be read", tail=machines.STAYS),
        ),
        ((_target("dev-2.lab"),), "error: the fleet's VM dev-2.lab cannot be on the hand-over's list, since a machine"),
        ((_target("alpha"), _target("Alpha")), machines.TWICE.format(name="Alpha", tail=machines.STAYS)),
        ((_target("alpha", running=False),), machines.STILL.format(names="alpha", tail=machines.STAYS)),
    ],
)
def test_the_listing_refuses_an_unread_member_a_name_the_record_cannot_hold_and_a_vm_not_running(
    monkeypatch, found, said
) -> None:
    monkeypatch.setattr(fleet, "members", lambda _host: found)
    monkeypatch.setattr(fleet, "refusal", lambda _target: "")
    with pytest.raises(machines.Refused) as refused:
        machines.every([SimpleNamespace()])
    assert str(refused.value).startswith(said)


def test_every_host_s_vms_are_one_list_split_by_host_and_a_name_on_two_hosts_refused(monkeypatch) -> None:
    """Card L19b: every lists each host's VMs in the hosts' order, refusing TWICE a name two hosts each have (the
    record's list holds names); split gives each host its own of a list, a name on no host to the first."""
    on = {"pve": (_target("alpha"),), "pve-two": (_target("delta"), _target("epsilon"))}
    monkeypatch.setattr(fleet, "members", lambda host: on[host.name])
    monkeypatch.setattr(fleet, "refusal", lambda _target: "")
    hosts = [SimpleNamespace(name="pve"), SimpleNamespace(name="pve-two")]
    found = machines.every(hosts)
    assert [[each.name for each in one] for one in found] == [["alpha"], ["delta", "epsilon"]]
    assert machines.split(found, ("epsilon", "ghost", "alpha")) == (("ghost", "alpha"), ("epsilon",))
    on["pve-two"] = (_target("ALPHA"),)
    with pytest.raises(machines.Refused) as refused:
        machines.every(hosts)
    assert str(refused.value) == machines.TWICE.format(name="ALPHA", tail=machines.STAYS)


def test_what_is_missing_is_each_vm_neither_listed_nor_handed_over_by_its_identity() -> None:
    found = (_target("alpha"), _target("beta"), _target("gamma"), _target("delta", identity="id-new"))
    assert machines.missing(found, {"id-alpha", "id-delta"}, ("Beta",)) == ("gamma", "delta")


def test_listed_names_each_vm_of_the_pool_one_made_since_among_them_and_an_unread_member_refuses(
    home, tmp_path: Path, pki, worker_fleet
) -> None:
    """machines.listed, control --retire's listing once the hold has drained (review 717's M2): each VM the pool owns
    now, one made since the first read among them; a member the token may not read refuses RELISTED, naming it, so a
    VM made since the plan is never passed over."""
    from test_aw_destroy import TOKEN

    for fake, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
            first = machines.listed(host)
            _vm(fake, DELTA, "delta")
            _record(fake, DELTA, name="delta")
            since = machines.listed(host)
            _pve(fake.base, "PUT", "access/acl", path=f"/vms/{BETA}", roles="NoAccess", tokens=TOKEN)
            with pytest.raises(machines.Refused) as refused:
                machines.listed(host)
    assert {"alpha", "beta"} <= set(first) and "delta" not in first, first
    assert set(since) == {*first, "delta"}, since
    said = str(refused.value)
    assert said.endswith(machines.RELISTED.format(why="").removeprefix("error: ")) and "beta" in said, said
