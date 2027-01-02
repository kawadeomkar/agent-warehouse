"""The status read job, lib/claude_vm/control/job/status_read.py, and its child, lib/claude_vm/cli/status_given.py
(cards L14, L14a, L46j; docs/architecture/engine/11-control.md §16.11).

The job asks the key holder for the probe key, the hop's key, each host's audit token and facts, and where sudo asks the
VMs' password's keyed digest, never a value of the fleet's secrets, puts the keys in an ssh-agent that is its own child,
the hop's held to the hops' hosts (card L46b), and gone with its socket once the job ends, and reads each host through a
child whose standard input carries the host's settings and token: the child's document is status --json's report, read
from the fake through GET alone, each VM's unapplied change and the attention list's todos as status --json says them,
since each VM of the pool is given its desired digest and one given none is not known; a host whose VMs are reached
through it is read through the job's own hop (lib/claude_vm/route.py): its control folder the job's, no ssh
configuration, the host's key checked in the job's HOPS file alone, the hop's key offered alone, every connection to a
VM a forward of it, and a hop that cannot be used one line with no VM dialled; a hop the job has no control folder for
is refused in one line; a read past its deadline is killed with its whole session, and a host refused, or read with no
report, is its document's one unread line, each said by an event; the job succeeds where one host landed a read and
fails where none did. Its work writes no file of the job's own. Each read compares against the settings as they are when
it starts: its operation works them out afresh, never from its row or its asker, and a Proxmox API that does not answer
leaves the pool's names out. The service's side: the row put only where it is missing or changed, a second read job
refused by its lock while one runs, its grant the read's kind whatever its arguments, and the documents read from the
job's folder as regular files whose host is their name's.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import pwd
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import test_control_schedule as scheduled
from aw_machine import LOOPBACK, also_takes, filed, hop, hop_modes, machine, offered, planted, ssh_stand_in
from fleet_fixture import Template, mark_pool, recorded
from harness import ENGINE_TOKEN, ENGINE_USER, REPO, _pve
from pki import proxmox_pki
from test_aw_status_pool import API_ONLY, FLEET_VMS, _aw, _made, _report

from claude_vm import route
from claude_vm.cli import status_given, status_inputs, status_pool
from claude_vm.control import handover, layer, names
from claude_vm.control.job import main, status_read, verbs
from claude_vm.control.keys import relay, store
from claude_vm.control.keys import service as keys_service
from claude_vm.control.names import Role
from claude_vm.control.service import api, attention, jobs, starter
from claude_vm.fleet import export, hopkeys, hosts, overrides, paths, record, sealed, taken, vaultkey
from claude_vm.guest import reader, system
from claude_vm.guest.helper import held as held_probe
from claude_vm.guest.helper import status_probe
from claude_vm.pve import access, outside, ownership, pin
from claude_vm.pve.client import Proxmox
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys
from claude_vm.status import held as status_held
from claude_vm.status import inputs as vm_inputs
from claude_vm.status import model
from claude_vm.vendors import transport

JOB = "0123456789abcdef"
LIB = str(REPO / "lib")
STAND_IN = "stand_in"
NOLOGIN = "/usr/sbin/nologin"
READER = api.Caller(frozenset({names.READ_STATUS}), role=Role.ROOT)
ADMIN = "admin@pve"
KEY_FILES = {store.PROBE_KEY: "probe", store.HOP_KEY: "hop", store.FLEET_KEY: "fleet"}
PASSWORD = "unit-test-administrator-password"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def held(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, the fake holding the token to the table of privileges (its decided.log)."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet, enforce=True)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the agent's socket on macOS, with the probe key's pair, the hop key's, the fleet key's
    and a stranger's made in it."""
    with tempfile.TemporaryDirectory(prefix="l14-", dir="/tmp") as folder:
        for name in ("probe", "hop", "fleet", "stranger"):
            made = subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", f"{folder}/{name}"],
                capture_output=True, timeout=30,
            )  # fmt: skip
            assert made.returncode == 0, made.stderr
        yield Path(folder)


def _audited(held: Any, pki: Mapping[str, Any]) -> Secret:
    """The host's audit token as control makes it, as the administrator (pve/outside.py's audit_token): its secret."""
    _pve(held.base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
    with access.login(held.base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None) as admin:
        return outside.audit_token(admin, ENGINE_USER, ENGINE_TOKEN)


NOTHING_HELD: Mapping[str, object] = {"held": [], "blank": [], "client": False, "filed": []}


class Holder:
    """The key holder as the job's grant reaches it: each name asked kept, answered from values or a token, a name
    unset refused as a store that keeps none; each host told about kept in told, answered facts, and the VMs' password
    keyed as keyed says it (card L46j); a method asked for a host, both of refused, is refused (card L51); a key's
    public line as the store's key gives it (key.public), refused as the key holder refuses it where the read's grant
    does not allow that key (Allowed.public for the fleet key's, Allowed.reader for the probe key's: live check F8)."""

    def __init__(
        self,
        values: Mapping[str, str],
        unset: frozenset[str] = frozenset(),
        facts: Mapping[str, object] = NOTHING_HELD,
        keyed: str = "",
        refused: frozenset[tuple[str, str]] = frozenset(),
    ) -> None:
        self.values, self.unset, self.facts, self.keyed, self.refused = values, unset, facts, keyed, refused
        self.asked: list[str] = []
        self.told: list[str] = []

    async def ask(self, method: str, params: Mapping[str, object]) -> dict[str, object]:
        if (method, params.get("host")) in self.refused:
            raise api.Refused("grant.refused")
        if method == keys_service.STATUS_FACTS:
            self.told.append(str(params["host"]))
            return dict(self.facts)
        if method == keys_service.STATUS_KEYED:
            self.told.append(f"keyed {params['host']}")
            return {"keyed": self.keyed}
        if method == keys_service.KEY_PUBLIC:
            name, grant = str(params.get("name", store.FLEET_KEY)), keys_service.GRANTS[names.READ_STATUS]
            if not (grant.public if name == store.FLEET_KEY else name == store.PROBE_KEY and grant.reader):
                raise api.Refused("grant.refused")
            return {"key": store.public(Secret(self.values[name])), "version": 1}
        assert method == "secret.get"
        self.asked.append(str(params["name"]))
        if params["name"] in self.unset:
            raise api.Refused("secret.unset")
        return {"value": self.values.get(str(params["name"]), "a-token-of-the-test")}


def _holder(short: Path, host: str, token: Secret) -> Holder:
    """The key holder as a read of host reaches it: the probe key, the hop's key, host's audit token, what it tells of
    the fleet's secrets and the VMs' password keyed with host's own token, each as the vault of the fleet at REPO holds
    it, as a hand-over puts it in the store (card L19c)."""
    from claude_vm.guest import desired

    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    found = status_inputs._secrets(sealed.read(where, key) or {})
    facts = {**status_inputs._held(found).said(), "filed": sorted(sealed.host_keys(where, key))}
    keys = {name: (short / file).read_text() for name, file in KEY_FILES.items()}
    keyed = desired.keyed(found.get(("vm_password", None)), found.get(("token", host)))
    return Holder({**keys, f"audit_token@{host}": token.reveal()}, frozenset(), facts, keyed)


def _layered(where: paths.Home) -> dict[str, object]:
    """The fleet's layer, the controller's own rows and the files of the fleet at where, as the service hands them."""
    own = layer.own(where, os.environ)
    return {"layer": layer.of(where, {}, os.environ), "controller": own, "files": layer.files(where, os.environ)}


def _context(
    jobs_folder: Path,
    home: Path,
    arguments: Mapping[str, object],
    holder: Holder,
    control: str = "c",
    layered: Mapping[str, object] | None = None,
) -> tuple[Any, Any]:
    """main.Context over a stand-in of what it reads of its main.Job: the job's folder open, its events kept, its
    control folder control under home, and the fleet's layer and files the service handed (_layered; none: none)."""
    (jobs_folder / JOB).mkdir(parents=True)
    said: list[tuple[str, str, dict[str, object]]] = []

    def add(kind: str, machine: str | None, text: str, **data: object) -> int:
        said.append((kind, text, data))
        return len(said)

    job = SimpleNamespace(
        id=JOB, method=names.READ_STATUS, arguments=arguments, home=str(home), stopping=asyncio.Event(), children=[],
        runs=[], folder=os.open(jobs_folder / JOB, os.O_RDONLY | os.O_DIRECTORY), events=SimpleNamespace(add=add),
        said=said, granted=lambda: holder, held=Secret, control=str(home / control), runtime=home,
        layer=None if layered is None else layered["layer"],
        controller={} if layered is None else layered["controller"],
        files=None if layered is None else layered["files"],
    )  # fmt: skip
    return job, main.Context(cast("main.Job", job))


def _child(short: Path) -> list[str]:
    """The child as the job starts it, lib/ put on its path first, as no test installs the package; with stand_in in
    its settings it hangs, a sleeper in its session, or ends with no report; else it notes the agent's keys first."""
    code = (
        "import io, json, subprocess, sys, time\n"
        f"sys.path.insert(0, {LIB!r})\n"
        "given = json.loads(sys.stdin.buffer.read())\n"
        f"said = given.pop({STAND_IN!r}, None)\n"
        "if said == 'hang':\n"
        "    sleeper = subprocess.Popen(['sleep', '60'])\n"
        "    open(sys.argv[1] + '.sleeper', 'w').write(str(sleeper.pid))\n"
        "    time.sleep(60)\n"
        "if said == 'mute':\n"
        "    sys.exit(4)\n"
        "open(sys.argv[1], 'wb').write(subprocess.run(['ssh-add', '-L'], capture_output=True).stdout)\n"
        "from claude_vm.cli import status_given\n"
        "sys.exit(status_given.main(stdin=io.BytesIO(json.dumps(given).encode())))\n"
    )
    return [sys.executable, "-c", code, str(short / "seen")]


def _code(reply: Mapping[str, object], key: str = "code") -> object:
    error = reply.get("error")
    return error["data"].get(key) if isinstance(error, dict) else None


def _ended(job: Any, short: Path) -> None:
    assert not os.path.lexists(short / status_read.AGENT)
    assert job.children and all(child.process.returncode is not None for child in job.children)
    os.close(job.folder)


def _todos(report: Mapping[str, Any]) -> list[tuple[str, str, list[str]]]:
    return [(item["vm"], item["text"], item["command"].split()[1:]) for item in report["attention"]
            if item["level"] == "todo"]  # fmt: skip


@pytest.mark.anyio
async def test_a_host_s_read_lands_status_json_s_report_through_get_alone_and_leaves_no_agent(
    held, home, tmp_path, short, pki
) -> None:
    """The settings name the audit token control makes, and its secret alone is read under it."""
    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    # alpha converged to what its settings make now, beta to another digest, gamma to none: no, yes and not known.
    opts = status_inputs.Opts(emit=True, json=True)
    converged = status_inputs.load(where, held.host, opts, environ=os.environ, key=key)["pool"]["desired"]("alpha")
    alpha, beta, _ = FLEET_VMS
    recorded(held.base, [alpha], converged=converged)
    recorded(held.base, [beta], converged="b" * 64)
    settings = status_given.settings(where, held.host, environ=os.environ)
    json.dumps(settings)
    assert settings["pool"]["client"]["token_id"] == f"{ENGINE_USER}!{outside.AUDIT}"
    assert settings["pool"]["desired"] is None and status_inputs.UNFILLED in settings["vm"]
    settings["opts"] = status_given.opts(str(tmp_path / "cache"), only=API_ONLY)
    # A second host whose settings the child does not take: refused in its own line, the first read all the same.
    routed = json.loads(json.dumps(settings))
    routed["opts"] = {"names": 1}
    token = _audited(held, pki)
    log = tmp_path / "fake" / "pve" / "decided.log"
    made = len(log.read_text().splitlines())
    holder = _holder(short, held.host, token)
    given = status_read.arguments({held.host: settings, "routed": routed})
    job, ctx = _context(tmp_path / "jobs", short, given, holder, layered=_layered(where))
    assert await status_read.work(_child(short))(ctx) == "succeeded"
    _ended(job, short)
    # Both hosts' routes are direct (the fleet fixture's): the hop's key is never asked (review 623's M1).
    asked = [store.PROBE_KEY, f"audit_token@{held.host}", "audit_token@routed"]
    assert sorted(holder.asked) == sorted(asked)
    assert sorted(name for name in holder.told if not name.startswith("keyed ")) == sorted([held.host, "routed"])
    refusal = status_given.Refused("its options are the run's names, only and cache, each text")
    assert sorted((kind, text, data["host"], data.get("command")) for kind, text, data in job.said) == [
        (status_read.LANDED, "", held.host, None),
        (status_read.NOT_LANDED, str(refusal), "routed", refusal.command),
    ]
    documents = await status_read.Documents(tmp_path / "jobs").read(JOB)
    assert documents["routed"] == status_read.unread(str(refusal), refusal.command)
    [item] = attention.documented({"routed": documents["routed"]})
    assert (item.line["level"], item.line["text"], item.line["command"]) == ("unread", str(refusal), refusal.command)
    assert (short / "seen").read_text().split()[:2] == (short / "probe.pub").read_text().split()[:2]
    decided = [json.loads(line) for line in log.read_text().splitlines()[made:]]
    assert decided and {entry["method"] for entry in decided} == {"GET"}
    document = documents[held.host]
    assert isinstance(document, dict)
    report = _report(_aw(held, home, tmp_path, "--json", "--only", API_ONLY))
    assert set(document) == set(report)
    assert [vm["unapplied"] for vm in report["vms"]] == ["no", "yes", status_pool.NOT_KNOWN]
    # Review 684's D3: aliases are each computer's, so the controller's read judges none.
    assert all(vm["alias"] is None for vm in document["vms"]), document["vms"]
    assert document["vms"] == [{**vm, "alias": None} for vm in report["vms"]]
    assert _todos(document) == [todo for todo in _todos(report) if todo[1] != "it has no SSH alias"]
    changed = [vm for vm, text, _ in _todos(report) if text == status_pool.CHANGED_SINCE.format(name=vm)]
    assert changed == ["beta"]


def _options(argv: list[str]) -> list[str]:
    return [argv[at + 1] for at, word in enumerate(argv) if word == "-o"]


def _login(argv: list[str]) -> str:
    """The account a stand-in machine's call logged in as: its -l."""
    return next((argv[at + 1] for at, word in enumerate(argv) if word == "-l"), "")


@pytest.mark.skipif(sys.platform != "linux", reason="a job's control folder is a Linux unit's (Context.control)")
@pytest.mark.anyio
async def test_a_fleet_routed_through_its_host_is_read_by_the_job_s_own_hop_and_one_it_cannot_use_is_one_line(
    held, home, tmp_path, short, engine_guard, pki
) -> None:
    where = paths.home(REPO)
    _pve(held.base, "PUT", "fake/agent-ready-after", polls=0)
    pve = hop(tmp_path / "machines", address=LOOPBACK)
    alpha = machine(tmp_path / "machines", "alpha")
    also_takes(tmp_path / "machines", alpha, reader.ACCOUNT)
    planted(held.base, 9010, alpha)
    filed(alpha, home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    recorded(held.base, [9010])
    # The hop's host key from the fleet's folder (card L46d's hopkeys), never the home's known_hosts, which is empty.
    assert REPO not in hopkeys.path(where).parents
    hopkeys.keep(where, held.host, [hostkeys.parse(pve.key)])
    engine_guard.first_on_path(ssh_stand_in(tmp_path / "ssh", [pve, alpha]))
    # The job's account's login shell, as its unit hands it on (User=): ssh starts a ProxyCommand with $SHELL.
    assert os.access(NOLOGIN, os.X_OK)
    engine_guard.patch.setenv("SHELL", NOLOGIN)
    settings = status_given.settings(where, held.host, environ=os.environ)
    settings["fleet"]["route"] = "host"
    settings["opts"] = status_given.opts(str(tmp_path / "cache"), only="sign-ins,system", names="alpha")
    token = _audited(held, pki)
    holder = _holder(short, held.host, token)
    # The hop opens: alpha is reached by a forward of the job's own hop, and by nothing else.
    given = status_read.arguments({held.host: settings})
    job, ctx = _context(tmp_path / "jobs", short, given, holder, "o", _layered(where))
    assert await status_read.work(_child(short))(ctx) == "succeeded"
    _ended(job, short)
    assert [(kind, data["host"]) for kind, _, data in job.said] == [(status_read.LANDED, held.host)]
    report = (await status_read.Documents(tmp_path / "jobs").read(JOB))[held.host]
    assert isinstance(report, dict)
    outcomes = [call["outcome"] for call in pve.calls()]
    assert f"forward {alpha.address}:22" in outcomes, json.dumps([outcomes, report["attention"]])
    # The hop signs with the hop's key alone (L46b), held to the host's key in the job's agent.
    public = short / status_read.HOP_PUBLIC
    assert public.read_text().split()[:2] == (short / "hop.pub").read_text().split()[:2]
    known = short / status_read.HOPS
    assert known.read_text() == f"hop-0 {pve.key}\n{LOOPBACK} {pve.key}\n"
    for call in pve.calls():
        argv, options = call["argv"], _options(call["argv"])
        assert argv[:2] == ["-F", "none"] and argv[argv.index("-i") + 1] == str(public), argv
        assert "IdentitiesOnly=yes" in options, argv
        assert f"UserKnownHostsFile={known}" in options and "GlobalKnownHostsFile=none" in options, argv
        assert any(option.startswith(f"ControlPath={short / 'o'}/awh-") for option in options), argv
    assert alpha.calls(), job.said
    for call in alpha.calls():
        [proxy] = [option for option in _options(call["argv"]) if option.startswith("ProxyCommand=")]
        assert proxy.startswith("ProxyCommand=ssh -F none ") and f" -W {alpha.address}:%p " in proxy, call
    # alpha's sshd answered through the hop, its host key checked, the reader's account taken: the stand-in runs no
    # reader's forced command, so it refuses the session that sends none.
    [vm] = [vm for vm in report["vms"] if vm["name"] == "alpha"]
    assert vm["ssh"]["via"] == f"-J root@{LOOPBACK}", json.dumps([vm["ssh"], report["attention"]])
    assert vm["ssh"]["unreachable"].startswith("stand-in ssh: no command given"), vm["ssh"]
    # The hop refuses the login: its one line under PROXMOX, alpha unread for it, and alpha never dialled.
    hop_modes(pve, login="refused")
    dialled = len(alpha.calls())
    job, ctx = _context(
        tmp_path / "refused", short, status_read.arguments({held.host: settings}), holder, "r", _layered(where)
    )
    assert await status_read.work(_child(short))(ctx) == "succeeded"
    _ended(job, short)
    report = (await status_read.Documents(tmp_path / "refused").read(JOB))[held.host]
    assert isinstance(report, dict)
    [line] = [item for item in report["attention"] if item["vm"] == "proxmox"]
    assert line["level"] == "problem" and "the VMs' hop" in line["text"], report["attention"]
    # The job's hop's own hint: its known-hosts file and its key, never a person's ssh to try by hand.
    assert str(known) in line["command"] and "ssh root@" not in line["command"], line
    [unread] = [item for item in report["attention"] if item["vm"] == "alpha" and item["level"] == "unread"]
    assert "(said under PROXMOX)" in unread["text"], report["attention"]
    assert len(alpha.calls()) == dialled


CONTROLLER = "c0c0c0c0-0000-4000-8000-00000000c0c0"
EXPORT_PASSPHRASE = "unit-test-export-passphrase-0"


@pytest.mark.skipif(sys.platform != "linux", reason="a job's control folder is a Linux unit's (Context.control)")
@pytest.mark.anyio
async def test_after_a_hand_over_the_controller_s_read_reads_each_vm_its_import_filed_and_its_record_is_the_mark_s(
    held, home, tmp_path, short, engine_guard, pki, monkeypatch
) -> None:
    """Card L66 (X25a's F7, F8) and review 684's D1, D3, D4, D7: the export imported as the hand-over imports it, the
    VMs' host keys filed by the key holder, the record and the controller's own ID naming the control VM, the mark too;
    the read dials alpha and beta by the keys the key holder files (beta's filed key another's), says no line of the
    mark and no alias, beta's changed key as the key holder's, and gamma, running and filed nowhere, never dialled;
    every line with no command or one the controller takes. Card L46s (review 684's D2): pi and nas, machines its
    machines.yml lists, read beside them (LISTED), pi's key filed by the key holder, nas's nowhere: pi dialled by that
    file alone, the job's own (status_read._listed_known), nas never, said as the key holder's (status_pool.UNFILED),
    with no deploy line. Card L84: pi, which opts in to aw-auto, holds the read job's line the hand-over writes on its
    person's account (reader.adopted_line), and the read logs in as that account with no command, its line's gate run
    alone, and reads it: never as aw-auto, and never naming that line as one no list names (review 718's and 727's
    H1). pc, which does not opt in, holds the controller's fleet key line on its person's account beside it, named by
    neither (review 727's H2), a stranger's line beside them named alone: the import's record keeps no entry of its
    controller, so the read counts that controller's own keys, the key holder's (live check F8): on a hosted VM too,
    alpha's ask as the child gives it and the held probe hands it on naming the stranger's line beside the fleet key's
    alone, and where the key holder refuses the fleet key's line, the refusal said and no VM's keys asked, so that no
    line is named with --remove-key. rt, listed as root,
    whom no gate reads, is said as handed over unread and never dialled, its key filed all the same (review 727's L2).
    Each VM is read as aw-reader, which the hand-over's own step made there (review 730's M1, _handed_readers)."""
    from claude_vm.ssh import runner

    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    made = {vmid: machine(tmp_path / "machines", name) for vmid, name in FLEET_VMS.items()}
    listed = {name: machine(tmp_path / "machines", name) for name in ("pi", "nas", "pc", "rt")}
    _pve(held.base, "PUT", "fake/agent-ready-after", polls=0)
    _pve(held.base, "POST", "nodes/pve/qemu/9012/status/start")
    probe = " ".join((short / "probe.pub").read_text().split()[:2])
    await _handed_readers(tmp_path / "machines", list(made.values()), probe, monkeypatch)
    for vmid, vm in made.items():
        planted(held.base, vmid, vm)
    sealed.keep_host_keys(where, key, made[9010].identity, [made[9010].key])
    sealed.keep_host_keys(where, key, made[9011].identity, [made[9012].key])
    recorded(held.base, list(made))
    engine_guard.first_on_path(ssh_stand_in(tmp_path / "ssh", [*made.values(), *listed.values()]))
    target = tmp_path / "fleet.age"
    export.write(where, key, target, passphrase=Secret(EXPORT_PASSPHRASE), environ={"HOME": str(home)})
    data = target.read_bytes()
    known = tmp_path / "keys" / "known_hosts"
    known.parent.mkdir()

    def ask(method: str, params: Mapping[str, str]) -> object:
        return {"filed": relay.file(known, params["host"], params["key"])} if method == "host.file" else {}

    digest = _digest(data)
    request = {"digest": digest, "export": len(data), "passphrase": EXPORT_PASSPHRASE, "controller": CONTROLLER}
    (tmp_path / "service").mkdir()
    (tmp_path / "marks").mkdir()
    handover.imported(request, data, ask, tmp_path / "service", tmp_path / "marks", None)
    ours = paths.held(tmp_path / "service")
    named = record.read(ours)
    assert named is not None and named.controller == CONTROLLER and named.handing_over is None
    assert record.own_id(ours) == CONTROLLER
    users = {name: "root" if name == "rt" else one.account for name, one in listed.items()}
    lines = "".join(f"{one.name}:\n  address: {one.address}\n  user: {users[one.name]}\n" for one in listed.values())
    (paths.fleet_dir(ours) / "machines.yml").write_text(lines.replace("\nnas:", "\n  automation: true\nnas:", 1))
    also_takes(tmp_path / "machines", listed["pi"], "aw-auto")
    fleet_key, stranger = (" ".join((short / f"{name}.pub").read_text().split()[:2]) for name in ("fleet", "stranger"))
    product = f"agent-warehouse:fleet={named.fleet}:controller={CONTROLLER}"
    me = pwd.getpwuid(os.getuid()).pw_name
    for name, before in (("pi", ""), ("pc", f"{fleet_key} {product}\n{stranger} someone\n")):
        line = reader.adopted_line(probe, me, f"{listed[name].home}/projects", comment=product)
        (listed[name].home / ".ssh").mkdir(mode=0o700, exist_ok=True)
        (listed[name].home / ".ssh" / "authorized_keys").write_text(f"{before}{line}\n")
        offered(listed[name], probe)
        assert relay.file(known, runner.listed_identity(name), listed[name].key)
    assert relay.file(known, runner.listed_identity("rt"), listed["rt"].key)
    mark_pool(held.base, named.fleet, controller=CONTROLLER)
    settings = status_given.settings(ours, held.host, environ=os.environ)
    fresh = json.dumps(settings)
    settings["fleet"]["route"] = "direct"
    settings["opts"] = status_given.opts(str(tmp_path / "cache"), only="vms,system")
    holder = _holder(short, held.host, _audited(held, pki))
    holder.facts = {**holder.facts, "filed": list(relay.filed(known)), "known": list(relay.known(known))}
    adopted = status_given.settings(ours, status_read.LISTED, environ=os.environ)
    adopted["opts"] = status_given.opts(str(tmp_path / "cache"), only="vms,system,access")
    given = status_read.arguments({held.host: settings, status_read.LISTED: adopted})
    job, ctx = _context(tmp_path / "jobs", short, given, holder, "o", _layered(ours))
    assert await status_read.work(_child(short))(ctx) == "succeeded"
    _ended(job, short)
    documents = await status_read.Documents(tmp_path / "jobs").read(JOB)
    report, machines_read = documents[held.host], documents[status_read.LISTED]
    assert isinstance(report, dict) and isinstance(machines_read, dict), machines_read
    nas = [(item["text"], item["command"]) for item in machines_read["attention"] if item["vm"] == "nas"]
    assert (f"not read: {status_pool.UNFILED.format(name='nas')}", "") in nas and not listed["nas"].calls(), nas
    assert all(_taken(command) for _, command in nas), nas
    checked = {option for call in listed["pi"].calls() for option in _options(call["argv"]) if "KnownHosts" in option}
    assert checked == {f'UserKnownHostsFile="{short / f"known-{held.host}"}"'}, (checked, machines_read["attention"])
    for name, strangers in (("pi", []), ("pc", [stranger])):
        said = [(item["text"], item["command"]) for item in machines_read["attention"] if item["vm"] == name]
        assert not [text for text, _ in said if text.startswith("not read")], said
        unlisted = " ".join(text for text, _ in said if "no list names" in text)
        named = [key for key in (fleet_key, probe, stranger) if hostkeys.parse(key).fingerprint in unlisted]
        assert named == strangers and listed[name].calls(), (name, said)
    rt = [(item["text"], item["command"]) for item in machines_read["attention"] if item["vm"] == "rt"]
    why = reader.unreadable("root", "/")
    assert rt == [(f"not read: {status_pool.UNREADER.format(user='root', name='rt', why=why)}", "")], rt
    assert not listed["rt"].calls(), rt
    logins = [(_login(call["argv"]), call.get("outcome")) for call in listed["pi"].calls()]
    assert {each for each, _ in logins} == {listed["pi"].account} and ("forced" in [each for _, each in logins]), logins
    said = [(item["vm"], item["text"], item["command"]) for item in report["attention"]]
    assert [vm.name for vm in made.values() if vm.calls()] == ["alpha", "beta"], said
    assert not [item for item in said if item[0] == "proxmox" and "control VM" in item[1]], said
    assert not [item for item in said if "alias" in item[1]], said
    beta = model.FILED_CHANGED.format(address=made[9011].address, name="beta", alias=made[9011].identity)
    assert [item for item in said if "SSH host key at" in item[1]] == [("beta", beta, "")], said
    gamma = [item for item in said if item[0] == "gamma"]
    assert ("gamma", f"not read: {status_pool.UNFILED.format(name='gamma')}", "") in gamma, gamma
    assert all(_taken(command) for _, _, command in said), said
    for vm in (made[9010], made[9011]):
        checked = {option for call in vm.calls() for option in _options(call["argv"]) if "KnownHosts" in option}
        assert checked == {f'UserKnownHostsFile="{short / f"known-{held.host}"}"'}, checked
    account = tmp_path / "alpha-account"
    (account / ".ssh").mkdir(parents=True)
    (account / ".ssh" / "authorized_keys").write_text(f"{fleet_key} {product}\n{stranger} someone\n")
    for refused, unlisted in ((frozenset(), [stranger]), (frozenset({(keys_service.KEY_PUBLIC, None)}), None)):
        holder.refused, hosted, reads = refused, json.loads(fresh), Secret((short / "probe").read_text())
        status_given.owned(hosted, await status_read._own(ctx, {held.host: hosted}, reads))
        found = reader.held(vm_inputs.for_vm(hosted, "alpha")["asked"])
        asked = held_probe.hold(found, ["aw-reader", "/srv/projects"]).get("keys")
        read = None if asked is None else status_probe.authorized(asked, str(account))
        printed = None if read is None else [each["fingerprint"] for each in read["unlisted"]]
        assert printed == (unlisted and [hostkeys.parse(key).fingerprint for key in unlisted]), (refused, read)
    assert [data for kind, _, data in job.said if kind == status_read.UNKEYED] == [{"code": "grant.refused"}]


async def _handed_readers(root: Path, made: list[Any], probe: str, monkeypatch) -> None:
    """Review 730's M1: each made VM given the read job's account by the hand-over's own step (machines._reader_made,
    with the probe key's line), its getent answered with the VM's home and its root verb by a stand-in whose VM's ssh
    then takes the account the helper names (its READER), as reader-make makes it there."""
    from claude_vm.control import machines
    from claude_vm.guest import account, remote
    from claude_vm.guest.helper import account as verb
    from claude_vm.ssh import runner

    by = {vm.address: vm for vm in made}

    async def run(job, target, argv, given, limits, env):
        return runner.Done(0, (f"{argv[-1]}:x:1:1::{by[target.address].home}:/bin/bash",), "")

    async def helper(job, target, name, *, asked, as_root, **_):
        assert name == account.READER_MAKE and as_root and verb.reader_words(asked), (name, asked)
        also_takes(root, by[target.address], verb.READER.account)
        return remote.Answer(0, ({"made": True, "changed": ["account"], "removed": 0, "left": 0},), "")

    with monkeypatch.context() as patched:
        patched.setattr(runner, "run", run)
        patched.setattr(remote, "helper", helper)
        host = SimpleNamespace(environ={}, password=None, values={})
        for vm in made:
            reached = SimpleNamespace(address=vm.address, account=vm.account)
            said = await machines._reader_made(SimpleNamespace(job=None), host, reached, vm.account, vm.name, probe)
            assert said == machines.READ_MADE.format(name=vm.name, account=verb.READER.account), said


def test_with_no_host_s_facts_the_listed_machines_read_is_unread_for_that_cause_never_each_unfiled() -> None:
    """Card L46s, review 708's L4: where no host's read was handed the key holder's host keys (each refused, or none
    asked), the listed machines' read is unread, saying so (status_read.UNFACTED), never each machine UNFILED by a file
    of none; a host's facts are the file it is handed."""
    written: list[dict[str, Any]] = []
    ctx = SimpleNamespace(write=lambda name, text: written.append(json.loads(text)), emit=lambda *given, **more: None)
    assert status_read._listed_known({"pve": api.Refused("grant.refused")}) is None
    assert status_read._listed_known({}) is None
    handed = {status_read.JOB_KNOWN: "/run/known-pve"}
    assert status_read._listed_known({"pve": (cast("Any", None), handed)}) == "/run/known-pve"
    unread = status_read._one(cast("Any", ctx), (), status_read.LISTED, {}, None, 0.0, "", None)
    assert asyncio.run(unread) is False
    assert [each["host"] for each in written] == [status_read.LISTED], written
    assert status_read.UNFACTED in json.dumps(written[0]["report"]), written


def _taken(command: str) -> bool:
    """Whether a read's command is none, or a verb the controller runs that its job takes: no deploy --only ssh-config
    (verbs.ALIASES), no --adopt (verbs.ADOPTING), no --set a job refuses (verbs.SETTABLE) and no listed machine
    (verbs.LISTED: the fleet lists none here)."""
    words = shlex.split(command)
    if not words:
        return True
    settable = verbs.SETTABLE.get(words[1], frozenset())
    named = [word.partition("=")[0] for at, word in enumerate(words) if at and words[at - 1] == "--set"]
    return bool(settable) and set(named) <= settable and "ssh-config" not in words and "--adopt" not in words


def _digest(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


@pytest.mark.anyio
async def test_each_read_compares_against_the_settings_as_they_are_when_it_starts_never_its_row_s(
    held, home, tmp_path, short, pki
) -> None:
    """The row is put once, and alpha's inputs change after it: the scheduler's next read says alpha changed since it
    converged, and the read after its deploy says no; each job's settings are worked out as it starts, with no digest
    in them (each worked out in the child from the layer handed at its start, card L46j), the row holds none, and no
    job's arguments hold the token. Where the API does not answer, the pool's names are left out of the digests."""
    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    alpha, _, _ = FLEET_VMS
    token = _audited(held, pki)
    holder = _holder(short, held.host, token)

    def settings() -> dict[str, Any]:
        return status_given.settings(where, held.host, environ=os.environ)

    def converges() -> str:
        opts = status_inputs.Opts(emit=True, json=True)
        return str(status_inputs.load(where, held.host, opts, environ=os.environ, key=key)["pool"]["desired"]("alpha"))

    async def fresh() -> Mapping[str, Mapping[str, object]]:
        return {held.host: {**settings(), "opts": status_given.opts(str(tmp_path / "cache"), only=API_ONLY)}}

    async def started(service: Any, at: int) -> tuple[str, dict[str, Any]]:
        service.clock.at = at
        assert await service.scheduler.tick(service.api) == [status_read.ROW]
        [(job, said)] = await service.rows("SELECT id, arguments FROM jobs ORDER BY created_at DESC LIMIT 1")
        assert token.reveal() not in str(said)
        return str(job), json.loads(str(said))

    async def read(service: Any, at: int) -> str:
        job, given = await started(service, at)
        folder = tmp_path / f"read-{at}"
        ran, ctx = _context(folder, short, given, holder, layered=_layered(where))
        assert await status_read.work(_child(short))(ctx) == "succeeded"
        _ended(ran, short)
        service.units.end(job, "succeeded")
        await service.until(job, "succeeded")
        report = (await status_read.Documents(folder).read(JOB))[held.host]
        assert isinstance(report, dict)
        changed = [vm for vm, text, _ in _todos(report) if text == status_pool.CHANGED_SINCE.format(name=vm)]
        [vm] = [vm for vm in report["vms"] if vm["name"] == "alpha"]
        return f"{vm['unapplied']} {changed}"

    before = converges()
    recorded(held.base, [alpha], converged=before)
    async with scheduled._service(tmp_path) as service:
        service.api = api.Api("3.1.0", (status_read.operation(service.jobs, fresh), service.scheduler.operation()))
        assert await status_read.put(service.scheduler, now=1000)
        [(row,)] = await service.rows("SELECT arguments FROM schedules WHERE name = ?", status_read.ROW)
        assert row == "{}"
        first, given = await started(service, 1000)
        assert json.loads(given[status_read.SETTINGS])["hosts"][held.host]["pool"]["desired"] is None
        service.units.end(first, "succeeded")
        await service.until(first, "succeeded")
        digest = overrides.read(where, None).fleet.digest
        overrides.set(where, "vm_extra_packages", ["ripgrep"], None, digest)
        after = converges()
        assert after != before
        assert await read(service, 1000 + status_read.PERIOD) == "yes ['alpha']"
        recorded(held.base, [alpha], converged=after)
        assert await read(service, 1000 + 2 * status_read.PERIOD) == "no []"

    def unanswered(self: Proxmox, pool: str) -> object:
        raise transport.Unreachable("the API did not answer")

    layered = _layered(where)
    given, own = (cast("Mapping[str, Any]", layered[each]) for each in ("layer", "controller"))
    told = status_given.Handed(values=layer.resolved(given, held.host, controller=own))
    client = SimpleNamespace(pool=lambda pool: unanswered(cast("Proxmox", None), pool))
    digests = status_given.digests(client, {"host": held.host, "pool": "p"}, ["alpha"], told)
    assert set(digests) == {"alpha"}


@pytest.mark.anyio
async def test_a_vm_the_controller_took_has_a_change_only_once_the_settings_change(
    held, home, tmp_path, short, pki
) -> None:
    """With an automation account, a VM the controller took (fleet/taken.py) has nothing to apply while its record holds
    the digest of the computer's configure before the take, or of the controller's after it, its tailnet kept off by its
    record or not, and has a change once the settings change, sudo asking a password or not; one not taken reads as
    before."""
    from claude_vm.engine import configure, fleet

    where = paths.home(REPO)
    alpha, beta, gamma = FLEET_VMS
    uuids = recorded(held.base, FLEET_VMS)
    key = vaultkey.open(where, key_file="", key_command=())
    sealed.put(where, key, "vm_password", Secret("a-Password-0"))
    vault = status_inputs._secrets(sealed.read(where, key) or {})
    token = _audited(held, pki)
    holder = _holder(short, held.host, token)

    def configured(*vmids: int) -> None:
        """Each VM's record as a configure now leaves it: the computer's before any take, the controller's after."""
        for vmid in vmids:
            _configured(vmid, ("vpn",) if vmid == gamma else ())

    def _configured(vmid: int, off: tuple[str, ...]) -> None:
        handed = cast("Any", _layered(where))
        values = layer.resolved(handed["layer"], held.host, controller=handed["controller"])
        host = SimpleNamespace(
            home=where, environ=os.environ, values=values, own={}, name=held.host, held=object(),
            tokens={held.host: vault.get(("token", held.host))}, password=vault.get(("vm_password", None)),
            taken=frozenset(handed["files"][layer.TAKEN]),
        )  # fmt: skip
        made = object.__new__(configure.Configuring)
        object.__setattr__(made, "host", host)
        target = fleet.Target(
            kind=fleet.KIND, name=FLEET_VMS[vmid], identity=f"{ownership.IDENTITY}{uuids[vmid]}", host=held.host,
            node="pve", vmid=vmid, user="dev", record=cast("Any", SimpleNamespace(switched_off=off)),
        )  # fmt: skip
        object.__setattr__(made, "target", target)
        recorded(held.base, [vmid], converged=made._wanted(), switched_off=off)

    async def read(name: str) -> tuple[list[str], list[str]]:
        settings = status_given.settings(where, held.host, environ=os.environ)
        settings["opts"] = status_given.opts(str(tmp_path / "cache"), only=API_ONLY)
        given = status_read.arguments({held.host: settings})
        ran, ctx = _context(tmp_path / name, short, given, holder, layered=_layered(where))
        assert await status_read.work(_child(short))(ctx) == "succeeded"
        _ended(ran, short)
        report = cast("Any", (await status_read.Documents(tmp_path / name).read(JOB))[held.host])
        changed = [vm for vm, text, _ in _todos(report) if text == status_pool.CHANGED_SINCE.format(name=vm)]
        return [vm["unapplied"] for vm in report["vms"]], changed

    def setting(name: str, value: object) -> None:
        overrides.set(where, name, value, None, overrides.read(where, None).fleet.digest)

    setting("vpn", "tailscale")
    setting("vm_automation_user", "aw-auto")
    configured(alpha, beta, gamma)
    for vmid in (alpha, gamma):
        taken.keep(where, f"{ownership.IDENTITY}{uuids[vmid]}")
    found = [await read("just-taken")]
    setting("vm_extra_packages", ["ripgrep"])
    found.append(await read("changed"))
    configured(alpha, beta, gamma)
    found.append(await read("configured"))
    setting(system.PASSWORDLESS, False)
    found.append(await read("sudo-changed"))
    configured(alpha, gamma)
    found.append(await read("sudo-configured"))
    # beta's configure is refused while sudo asks, its account's keys a person's: whether it has a change is not known.
    unknown = status_pool.NOT_KNOWN
    assert found == [
        (["no", "no", "no"], []),
        (["yes", "yes", "yes"], ["alpha", "beta", "gamma"]),
        (["no", "no", "no"], []),
        (["yes", unknown, "yes"], ["alpha", "gamma"]),
        (["no", unknown, "no"], []),
    ]


def test_the_child_makes_the_hop_its_job_s_own_and_says_a_vm_given_no_digest_is_not_known(
    monkeypatch, tmp_path, short
) -> None:
    every = status_inputs.Opts(emit=True, json=True)
    api_only = status_inputs.Opts(only=API_ONLY, emit=True, json=True)
    lines = {status_given.HOST_KEYS: ["ssh-ed25519 AAAA"]}
    monkeypatch.setattr(route, "resolved", lambda name: [str(name)])
    given = {"name": "lab", "host": "192.0.2.10", "key": "/k", "control_dir": "/s", "pinned": True, **lines}
    for setting in ("host", "auto"):
        config = {"fleet": {"route": setting}, "hop": dict(given)}
        # The job asks the hop's key for the hops its child takes alone (review 623's M1).
        assert status_read.takes_hop({**config, "opts": status_given.opts("/c")}) == given
        status_given.own_hop(config, every, "/tmp/cp", key="/j/hop.pub", known="/j/hops")
        mine = {"key": "/j/hop.pub", "control_dir": "/tmp/cp", "known_hosts": "/j/hops"}
        assert config["hop"] == {**{k: v for k, v in given.items() if k != status_given.HOST_KEYS}, **mine}
        # Each reason in one sentence that fits it: no control folder, no hop's host key kept, or no hop's key (L46b).
        unkept = "no host key of its hop is kept on the controller"
        for control, handed_hop, why, key, known, words in [
            ("", given, "off Linux", "/j/hop.pub", "/j/hops", "off Linux"),
            ("", given, "", "/j/hop.pub", "/j/hops", "no control folder was given"),
            ("/tmp/cp", {**given, status_given.HOST_KEYS: []}, "", "/j/hop.pub", "/j/hops", unkept),
            ("/tmp/cp", given, "", "/j/hop.pub", "", unkept),
            ("/tmp/cp", given, "", "", "/j/hops", "it holds no key for the hop"),
        ]:
            tailnet = {"host": "100.100.0.10"} if setting == "auto" else {}
            config = {"fleet": {"route": setting}, "hop": {**handed_hop, **tailnet}}
            with pytest.raises(status_given.Refused) as refused:
                status_given.own_hop(config, every, control, why, key, known)
            said = (
                f"not read: lab's VMs may be reached through it (vm_ssh_route: {setting}), and the read job cannot make"
                f" the hop its own: {words}"
            )
            assert (str(refused.value), refused.value.command) == (said, "aw status")
    # Under auto, a host the engine reads directly (no tailnet address) is read with no hop, never refused (review 653's
    # M2); one at a tailnet address is refused above.
    for handed_hop in (given, {**given, status_given.HOST_KEYS: []}):
        config = {"fleet": {"route": "auto"}, "hop": dict(handed_hop)}
        status_given.own_hop(config, every, "/tmp/cp")
        assert config == {"fleet": {"route": "auto"}}
    for setting, opts in [("direct", every), ("host", api_only)]:
        config = {"fleet": {"route": setting}, "hop": dict(given)}
        assert status_read.takes_hop({**config, "opts": status_given.opts("/c", only=opts.only or "")}) is None
        status_given.own_hop(config, opts, "")
        assert config == {"fleet": {"route": setting}}
    # The job's hop reads no ssh configuration, checks the host's key in its own file alone and offers its key alone, in
    # every line of its; a person's hop given a key file offers the agent's keys too, as before.
    made = route.hop_settings(host="192.0.2.10", key="/j/hop.pub", control_dir="/tmp/cp", pinned=True, known_hosts="/h")
    own = ["-o", "UserKnownHostsFile=/h", "-o", "GlobalKnownHostsFile=none"]
    alone = ["-i", "/j/hop.pub", "-o", "IdentitiesOnly=yes"]
    for argv in (route.hop_argv(made, "192.0.2.20", "yes"), route.hop_open_argv(made, "yes")):
        assert argv[1:3] == ["-F", "none"] and " ".join(own) in " ".join(argv), argv
        assert " ".join(alone) in " ".join(argv), argv
    plain = route.hop_settings(host="192.0.2.10", key="/j/hop", control_dir="/tmp/cp", pinned=True)
    plainly = route.hop_argv(plain, "192.0.2.20", "yes")
    assert "known_hosts" not in plain and "-F" not in plainly and "IdentitiesOnly=yes" not in plainly
    # The hop's key is held in the job's agent to each hop's host keys its settings carry (card L46d's, from the fleet's
    # folder), by the name ssh looks that host up by (a port of its own in brackets), each key once; a line that is no
    # key's is dropped, and a hop that carries none holds it to none.
    first, second = (" ".join((short / name).read_text().split()[:2]) for name in ("probe.pub", "hop.pub"))
    keys = status_given.HOST_KEYS
    hops = {
        "a": {"hop": {"host": "192.0.2.10", "port": None, keys: [first]}},
        "b": {"hop": {"host": "192.0.2.11", "port": 2222, keys: [second]}},
        "c": {"hop": {"host": "192.0.2.10", "port": 22, keys: [first, "not a key", f"{first}\n{second}"]}},
        "d": {"hop": {"host": "192.0.2.12"}},
        "e": {"hop": {"host": "192.0.2.12", keys: ["x y"]}},
        "f": {"hop": {}},
    }
    assert status_read.hop_keys(hops) == {"192.0.2.10": [first], "[192.0.2.11]:2222": [second]}
    assert status_read.hop_words(2, "/x") == ["-q", "-h", "hop-0", "-h", "hop-1", "-H", "/x", "-"]
    with pytest.raises(route.HopRefused, match="known-hosts file"):
        route.hop_settings(host="192.0.2.10", known_hosts="/a b")
    asked: list[list[str]] = []

    def unrun(argv: list[str], *_args: object, **_kwargs: object) -> None:
        asked.append(argv)
        raise OSError("not run")

    monkeypatch.setattr(route, "_asked", unrun)
    route.route_settle("auto", route.hop_settings(host=LOOPBACK, control_dir="/tmp/cp", known_hosts="/h"))
    assert asked == [["ssh", "-F", "none", "-G", LOOPBACK]]
    pool = status_pool.Pool.__new__(status_pool.Pool)
    pool.said, pool.host_flag, pool.desired = [], "", status_given.known({"alpha": "a" * 64})
    assert pool._unapplied("alpha", "a" * 64) == "no"
    assert pool._unapplied("delta", "b" * 64) == status_pool.NOT_KNOWN and pool.said == []
    assert (status_read.REFUSED, status_read.COMMAND) == (status_given.SAID, status_given.COMMAND)
    assert (status_read.JOB_CONTROL, status_read.JOB_CONTROL_REFUSED, status_read.JOB_HOP_KEY) == (
        status_given.JOB_CONTROL,
        status_given.JOB_CONTROL_REFUSED,
        status_given.JOB_HOP_KEY,
    )
    assert (status_read.JOB_HOPS, status_read.HOST_KEYS) == (status_given.JOB_HOPS, status_given.HOST_KEYS)
    # A host not read is one unread line, as status says a Proxmox host whose API did not answer.
    said = status_read.unread("not read: why", "aw status")
    assert said["attention"] == [model._item("unread", "proxmox", "not read: why", "aw status")]
    assert said["proxmox"] == {"unread": "not read: why"} and said["exit"] == 2


@pytest.mark.anyio
async def test_a_read_past_its_deadline_is_killed_with_its_session_a_host_not_read_is_its_line_and_none_read_fails(
    tmp_path, short
) -> None:
    # mute's route is direct: its hop is never taken, so the hop's key is never asked (review 623's M1).
    direct = {"fleet": {"route": "direct"}, "hop": {"name": "lab", "host": "192.0.2.10", "host_keys": []}}
    hosts = {"hung": {"opts": {}, STAND_IN: "hang"}, "mute": {"opts": {}, STAND_IN: "mute", **direct}}
    holder = Holder({store.PROBE_KEY: (short / "probe").read_text(), store.HOP_KEY: (short / "hop").read_text()})
    job, ctx = _context(tmp_path / "jobs", short, status_read.arguments(hosts, deadline=1), holder)
    started = time.monotonic()
    assert await status_read.work(_child(short))(ctx) == "failed"
    assert time.monotonic() - started < 10
    _ended(job, short)
    assert holder.asked == [store.PROBE_KEY, "audit_token@hung", "audit_token@mute"]
    assert sorted((kind, data["host"], text) for kind, text, data in job.said) == [
        (status_read.NOT_LANDED, "hung", "not read: it took longer than 1 s"),
        (status_read.NOT_LANDED, "mute", "not read: its read ended with exit 4 and no report"),
    ]
    assert sorted(child.process.returncode for child in job.children)[0] == -signal.SIGKILL
    sleeper = int((short / "seen.sleeper").read_text())
    for _ in range(200):
        try:
            os.kill(sleeper, 0)
        except ProcessLookupError:
            break
        time.sleep(0.01)
    else:
        pytest.fail("the hung read's sleeper outlived its session's kill")
    documents = sorted(status_read.document(host) for host in hosts)
    assert sorted(os.listdir(tmp_path / "jobs" / JOB)) == documents
    found = await status_read.Documents(tmp_path / "jobs").read(JOB)
    assert found["hung"] == status_read.unread("not read: it took longer than 1 s")
    assert main.NOT_WRITTEN == starter.UNIT
    job.folder = os.open(tmp_path / "jobs" / JOB, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in (runs.RECORD, main.EVENTS, main.INPUTS, main.NOT_WRITTEN, "../status-a.json", "status-a.txt"):
            with pytest.raises(main.Refused):
                ctx.write(name, "{}")
        ctx.write("status-a.json", "{}")
    finally:
        os.close(job.folder)
    assert sorted(os.listdir(tmp_path / "jobs" / JOB)) == sorted([*documents, "status-a.json"])
    # Every host refused, at the default deadline, which its child's start never meets: failed, its line its document.
    # Its hop given no control folder (Context.control refused): one line, nothing dialled. A store that keeps no hop's
    # key (one made before L46b) refuses its get: that host's line, never the job's end.
    routed = {
        "opts": {},
        "reach": {"ssh_args": ""},
        "per_vm": {},
        "listed": {"machines": []},
        "fleet": {"route": "host"},
        "hop": {"name": "lab", "host": "192.0.2.10", "host_keys": []},
    }
    refusal = status_given.Refused(
        status_given.NO_CONTROL.format(host="lab", route="host", why="no folder here."), "aw status"
    )
    unset = Holder(holder.values, frozenset({store.HOP_KEY}))
    job, ctx = _context(tmp_path / "refused", short, status_read.arguments({"routed": routed}), unset)

    def refused(account: str, port: int = 22) -> str:
        raise main.Refused("no folder here.")

    ctx.control = refused
    assert await status_read.work(_child(short))(ctx) == "failed"
    _ended(job, short)
    assert unset.asked == [store.PROBE_KEY, store.HOP_KEY, "audit_token@routed"]
    assert [(kind, data["host"], text) for kind, text, data in job.said] == [
        (status_read.NOT_LANDED, "routed", str(refusal))
    ]
    found = await status_read.Documents(tmp_path / "refused").read(JOB)
    assert found == {"routed": status_read.unread(str(refusal), refusal.command)}
    # No hop's host key kept: the hop's key's public half written, the key never given the agent, held to nothing.
    started: list[list[str]] = []

    async def start(argv: list[str], **_kwargs: object) -> None:
        started.append(argv)
        raise AssertionError("the hop's key is given the agent held to no host")

    ctx.start = start
    hop_key = Secret((short / "hop").read_text())
    assert await status_read._hop_added(ctx, hop_key, {"routed": routed}, "/s") == str(short / status_read.HOP_PUBLIC)
    assert started == [] and not (short / status_read.HOPS).exists()


@pytest.mark.anyio
async def test_a_store_keeping_no_hop_key_is_said_so_and_a_host_whose_token_is_refused_is_that_host_s_line_alone(
    tmp_path, short, monkeypatch
) -> None:
    """Review 653's M1 and L5: a routed host whose settings carry its hop's host keys, read where the store keeps no
    hop's key, is said to hold no key for the hop, never to keep no host key, on every system (Context.control's Linux
    road, its refusal elsewhere test_control_job's); a host whose audit token the key holder refuses is that host's
    unread line, the job reading the others all the same, and so is a host whose facts it refuses (review 654's L3); an
    unworked host is asked nothing."""
    routed = {
        "opts": {},
        "reach": {"ssh_args": ""},
        "per_vm": {},
        "listed": {"machines": []},
        "fleet": {"route": "host"},
        "hop": {"name": "lab", "host": "192.0.2.10", "host_keys": ["ssh-ed25519 AAAA"]},
    }
    unset = frozenset({store.HOP_KEY, "audit_token@far"})
    refused = frozenset({(keys_service.STATUS_FACTS, "near")})
    holder = Holder({store.PROBE_KEY: (short / "probe").read_text()}, unset, refused=refused)
    unworked = {status_read.UNWORKED: "its settings could not be worked out", "opts": {}}
    given = status_read.arguments({"routed": routed, "far": routed, "near": routed, "unworked": unworked})
    job, ctx = _context(tmp_path / "jobs", short, given, holder)
    linux = ctx.control

    def control(account: str, port: int = 22) -> str:
        with monkeypatch.context() as on:
            on.setattr(sys, "platform", "linux")
            return linux(account, port)

    ctx.control = control
    assert await status_read.work(_child(short))(ctx) == "failed"
    _ended(job, short)
    tokens = ["audit_token@routed", "audit_token@far", "audit_token@near"]
    assert sorted(holder.asked) == sorted([store.PROBE_KEY, store.HOP_KEY, *tokens])
    said = {data["host"]: text for _kind, text, data in job.said}
    assert said["routed"].endswith("cannot make the hop its own: it holds no key for the hop"), said
    assert said["far"] == status_read.UNGIVEN.format(code="secret.unset")
    assert said["near"] == status_read.UNGIVEN.format(code="grant.refused")
    assert said["unworked"] == "not read: its settings could not be worked out"
    assert holder.told == ["routed"]


@pytest.mark.anyio
async def test_where_sudo_asks_a_password_the_child_s_digest_is_the_vaulted_read_s(
    held, home, tmp_path, short, pki
) -> None:
    """Review 653's H1: with sudo asking the VMs' password, the password's digest keyed with the host's own token (the
    key holder's status.keyed, as configure's _wanted keys it) gives the child the digest the vaulted read works out;
    one keyed with the audit token does not, and with no keyed digest handed the child works none out. A host whose
    digest alone the key holder refuses is its unread line, the other read all the same (review 668's L1)."""
    from claude_vm.guest import desired

    where = paths.home(REPO)
    key = vaultkey.open(where, key_file="", key_command=())
    sealed.put(where, key, "vm_password", Secret("a-Password-0"))
    overrides.set(where, system.PASSWORDLESS, False, None, overrides.read(where, None).fleet.digest)
    opts = status_inputs.Opts(emit=True, json=True)
    vaulted = status_inputs.load(where, held.host, opts, environ=os.environ, key=key)["pool"]["desired"]("alpha")
    layered = _layered(where)
    given, own = (cast("Mapping[str, Any]", layered[each]) for each in ("layer", "controller"))
    values = layer.resolved(given, held.host, controller=own)
    holder = _holder(short, held.host, _audited(held, pki))
    client, pool = SimpleNamespace(pool=lambda name: SimpleNamespace(members=[])), {"host": held.host, "pool": "p"}

    def digests(keyed: str | None) -> dict[str, str]:
        return status_given.digests(client, pool, ["alpha"], status_given.Handed(values=values, keyed=keyed))

    assert desired.asks(values) and holder.keyed and digests(holder.keyed) == {"alpha": vaulted}
    audit = desired.keyed(Secret("a-Password-0"), Secret(holder.values[f"audit_token@{held.host}"]))
    assert digests(audit) != {"alpha": vaulted} and digests(None) == {}
    # test: card L13, a VM whose record keeps vpn=none, on a fleet that joins Tailscale
    joins = {**values, "vpn": dataclasses.replace(values["vpn"], value="tailscale")}
    unjoined = status_given.worked(["alpha"], status_inputs.unjoined(joins), holder.keyed)
    assert unjoined == {"alpha": vaulted} != status_given.worked(["alpha"], joins, holder.keyed)
    settings = status_given.settings(where, held.host, environ=os.environ)
    settings["opts"] = status_given.opts(str(tmp_path / "cache"), only=API_ONLY)
    holder.refused = frozenset({(keys_service.STATUS_KEYED, "near")})
    given = status_read.arguments({held.host: settings, "near": settings})
    job, ctx = _context(tmp_path / "jobs", short, given, holder, layered=layered)
    assert await status_read.work(_child(short))(ctx) == "succeeded"
    _ended(job, short)
    assert sorted(holder.told) == sorted([held.host, f"keyed {held.host}", "near"])
    said = {data["host"]: (kind, text) for kind, text, data in job.said}
    assert said == {
        held.host: (status_read.LANDED, ""),
        "near": (status_read.NOT_LANDED, status_read.UNGIVEN.format(code="grant.refused")),
    }


@pytest.mark.anyio
async def test_the_row_is_put_where_changed_a_second_read_is_refused_by_the_lock_and_only_whole_documents_are_read(
    tmp_path,
) -> None:
    hosts = {"lab": {"opts": {}}}
    worked: list[int] = []

    async def fresh() -> Mapping[str, Mapping[str, object]]:
        worked.append(len(worked))
        return hosts

    async with scheduled._service(tmp_path) as service:
        service.api = api.Api("3.1.0", (status_read.operation(service.jobs, fresh), service.scheduler.operation()))
        asked = {**status_read.arguments({"../x": {}}), "request_id": "r0"}
        refused = await service.api.dispatch(api.Request(names.READ_STATUS, asked), READER)
        checked = {"request_id": "r1", jobs.VALIDATE_ONLY: True}
        validated = await service.api.dispatch(api.Request(names.READ_STATUS, checked), READER)
        put = [
            await status_read.put(service.scheduler, now=1000),
            await status_read.put(service.scheduler, now=1000),
            await status_read.put(service.scheduler, now=1000, period=status_read.WATCHED),
        ]
        assert await service.scheduler.tick(service.api) == [status_read.ROW]
        [(first, arguments)] = [(str(row[0]), row[1]) for row in await service.rows("SELECT id, arguments FROM jobs")]
        [(row,)] = await service.rows("SELECT arguments FROM schedules WHERE name = ?", status_read.ROW)
        second = await service.api.dispatch(api.Request(names.READ_STATUS, {"request_id": "r2"}), READER)
        folder = service.units.folders[first]
    assert put == [True, False, True] and row == "{}"
    assert _code(refused) == f"{names.READ_STATUS}:unknown" and "error" not in validated
    assert json.loads(str(arguments)) == status_read.arguments(hosts) and worked == [0, 1]
    assert (_code(second), _code(second, "holder")) == ("lock.held", first)
    assert status_read.grant(names.READ_STATUS, {"anything": 1}) == (names.READ_STATUS, status_read.TARGET)
    assert status_read.grant("deploy", {}) is None and patterns.full("vm_name", status_read.TARGET)
    assert keys_service.GRANTS[names.READ_STATUS].get == {
        store.AUDIT_TOKEN,
        store.PROBE_KEY,
        store.HOP_KEY,
    }
    # The read's plan opens its grant with the hosts its settings name (review 653's L6).
    asked = {"arguments": status_read.arguments({"lab": {}, status_read.LISTED: {}, "far": {}})}
    assert status_read.PLAN.reached is not None and status_read.PLAN.reached(asked) == ("far", "lab")
    assert status_read.UNWORKED == status_given.UNWORKED
    assert status_read.reached(
        {"arguments": status_read.arguments({"lab": {}, status_read.LISTED: {}, "far": {}})}
    ) == (
        "far",
        "lab",
    )
    assert status_read.reached({"arguments": {status_read.SETTINGS: "[]"}}) == ()
    report = {"vms": [], "exit": 0}
    body = {"format": status_read.FORMAT, "host": "lab", "report": report}
    (folder / status_read.document("lab")).write_text(json.dumps(body))
    (folder / status_read.document("other")).write_text(json.dumps(body))
    (folder / "elsewhere.json").write_text(json.dumps({**body, "host": "linked"}))
    (folder / status_read.document("linked")).symlink_to(folder / "elsewhere.json")
    os.mkfifo(folder / status_read.document("fifo"))
    fifo = os.open(folder / status_read.document("fifo"), os.O_RDWR | os.O_NONBLOCK)
    os.write(fifo, json.dumps({**body, "host": "fifo"}).encode())
    (folder / status_read.document("torn")).write_text(json.dumps({**body, "host": "torn"})[:-3])
    try:
        found = await status_read.Documents(folder.parent).read(first)
    finally:
        os.close(fifo)
    assert found == {"lab": report}
    assert await status_read.Documents(folder.parent).read("../" + first) == {}


@pytest.mark.anyio
async def test_the_page_s_ask_for_a_read_answers_running_recent_or_due_and_only_hastens_the_scheduler_s_row(
    tmp_path,
) -> None:
    """status.refresh (card B1): refused with no row, the open read while one runs, the newest read's job for RECENT
    seconds after its end whatever its end, then the row made due at the scheduler's clock and nothing started; a row
    due already is left as it is, and so is one whose read a tick starts while the ask runs (review B1-1's 1 and 2).
    The window is crossed by moving the test's clock, never waited for."""
    page = api.Caller(frozenset({status_read.REFRESH}), role=Role.SERVICE)
    async with scheduled._service(tmp_path) as service:
        pressed = api.Api("3.1.0", (status_read.refresh(service.store, service.scheduler),))

        async def press() -> object:
            reply = await pressed.dispatch(api.Request(status_read.REFRESH, {}), page)
            return reply.get("result") or _code(reply)

        async def ended(at: int, outcome: str) -> tuple[str, int]:
            assert await service.scheduler.tick(service.api) == [status_read.ROW]
            [(job,)] = await service.rows("SELECT id FROM jobs WHERE ended_at IS NULL")
            service.clock.at = at
            service.units.end(str(job), outcome)
            await service.until(str(job), outcome)
            [(end,)] = await service.rows("SELECT ended_at FROM jobs WHERE id = ?", job)
            return str(job), int(cast("int", end))

        said = [await press()]
        assert await status_read.put(service.scheduler, now=1000)
        assert await service.scheduler.tick(service.api) == [status_read.ROW]
        [(job,)] = await service.rows("SELECT id FROM jobs")
        said.append(await press())
        service.clock.at = 1100
        service.units.end(str(job), "succeeded")
        await service.until(str(job), "succeeded")
        [(end,)] = await service.rows("SELECT ended_at FROM jobs WHERE id = ?", job)
        pressed_at = [int(cast("int", end)), int(cast("int", end)) + status_read.RECENT - 1]
        pressed_at += [pressed_at[1] + 1, pressed_at[1] + 2]
        for at in pressed_at:
            service.clock.at = at
            said.append(await press())
        due_at = (await service.row(status_read.ROW))[4]
        # A read that failed holds the window as one that succeeded does (review B1-1's 1).
        failed, failed_at = await ended(pressed_at[3] + 10, "failed")
        service.clock.at = failed_at + 1
        said.append(await press())
        # An ask whose store read comes before the tick's start, and its due after it, leaves the row where the start
        # put it (review B1-1's 2): the tick holds the scheduler's lock from its start to the row's record.
        service.clock.at = failed_at + status_read.RECENT
        said.append(await press())
        service.clock.at += 1
        raced, started = await asyncio.gather(press(), service.scheduler.tick(service.api))
        said.append(raced)
        after = (await service.row(status_read.ROW))[4]
        jobs_made = await service.rows("SELECT id FROM jobs WHERE id NOT IN (?, ?)", job, failed)
    recent = {"state": "recent", status_read.JOB_ID: job}
    assert said == [
        status_read.UNSCHEDULED,
        {"state": "running", status_read.JOB_ID: job},
        recent,
        recent,
        {"state": "due"},
        {"state": "due"},
        {"state": "recent", status_read.JOB_ID: failed},
        {"state": "due"},
        {"state": "due"},
    ]
    assert due_at == pressed_at[2] and started == [status_read.ROW] and len(jobs_made) == 1
    assert isinstance(after, int) and after > service.clock.at, (after, service.clock.at)


def test_a_host_the_service_could_not_work_out_and_one_handed_nothing_held_are_each_refused_in_one_line() -> None:
    """Card L46j: a host whose settings the service could not work out is handed its refusal (status_given.refused),
    which its child says as its one line, nothing read; a VM's block left unfilled with nothing of the key holder's
    handed is refused, never read as if no secret were held; one with nothing unfilled needs none."""
    refused = status_given.refused("its settings.yml cannot be read")
    given = {**refused, status_given.OPTS: status_given.opts("")}
    code = (
        f"import sys\nsys.path.insert(0, {LIB!r})\n"
        + "from claude_vm.cli import status_given\nsys.exit(status_given.main())"
    )
    ran = subprocess.run([sys.executable, "-I", "-c", code], input=json.dumps(given).encode(), capture_output=True)
    said = json.loads(ran.stdout.decode().splitlines()[-1])
    assert (
        ran.returncode == status_given.REFUSED
        and said[status_given.SAID] == "not read: its settings.yml cannot be read"
    )
    with pytest.raises(status_given.Refused, match="handed what the key holder holds of the fleet's secrets"):
        status_given.filled({"vm": {status_inputs.UNFILLED: {}}, "per_vm": {}}, status_given.Handed())
    whole = {"vm": {"claude": {}}, "per_vm": {"alpha": {"vm": {"claude": {}}}}}
    status_given.filled(whole, status_given.Handed())
    assert whole == {"vm": {"claude": {}}, "per_vm": {"alpha": {"vm": {"claude": {}}}}}
    # Handed what is held, each unfilled block, the machine's own too, is filled from it and its inputs taken out.
    inputs = {
        "claude_code_remote_control": True,
        "github_auth_method": "auto",
        "tailscale_auth_method": "web",
        "tags": [],
    }
    told = status_held.read({"held": ["github_token"], "blank": [], "client": False})
    unfilled = {status_inputs.UNFILLED: inputs, "claude": {"installed": None}, "github": {}, "tailscale": {}}
    config = {"vm": dict(unfilled), "per_vm": {"alpha": {"vm": dict(unfilled)}}, "pool": {}}
    status_given.filled(config, status_given.Handed(told, ("agent-warehouse-x",)))
    for block in (config["vm"], config["per_vm"]["alpha"]["vm"]):
        assert status_inputs.UNFILLED not in block
        assert block["claude"] == {"installed": None, "api_key": False, "remote_control_wanted": True}, block
        assert block["github"] == {"token_wanted": True, "token_set": True}, block
    assert config["pool"] == {"vault_keys": ["agent-warehouse-x"]}


@pytest.mark.anyio
async def test_a_host_s_read_is_handed_the_vm_password_s_keyed_digest_where_its_sudo_asks_for_one_alone() -> None:
    """Card L46j, review 653's H1: what the job hands a host's read beside its settings: the key holder's facts always;
    the host's values from the layer where the service handed one; the VMs' password's digest keyed as configure keys
    it, the key holder's, only where the host's settings say sudo asks for one (system.PASSWORDLESS false), never the
    password, which the read's grant no longer allows."""
    facts = {"held": [], "blank": [], "client": False, "filed": []}
    asked: list[str] = []

    async def told(host: str) -> Mapping[str, object]:
        return facts

    async def keyed(host: str) -> str:
        asked.append(host)
        return "d" * 64

    def values(given: Mapping[str, overrides.Value] | None) -> Any:
        def found(host: str) -> Mapping[str, overrides.Value]:
            if given is None:
                raise main.Refused("The service handed the job no fleet's settings.")
            return given

        return found

    said = []
    for passwordless in (False, True, None):
        row = {} if passwordless is None else {system.PASSWORDLESS: overrides.Value("x", passwordless, "fleet")}
        ctx = SimpleNamespace(facts=told, values=values(row), keyed=keyed, files=None)
        said.append(await status_read._handed(cast("main.Context", ctx), "lab"))
    unlayered = await status_read._handed(cast("main.Context", SimpleNamespace(facts=told, values=values(None))), "lab")
    assert [one.get(status_read.KEYED) for one in said] == ["d" * 64, None, None]
    assert asked == ["lab"] and all(one[status_read.HELD] == facts for one in said)
    assert keys_service.PASSWORD not in keys_service.GRANTS[names.READ_STATUS].get
    assert said[0][status_read.VALUES] == {system.PASSWORDLESS: [False, "fleet"]}
    assert unlayered == {status_read.HELD: facts}
