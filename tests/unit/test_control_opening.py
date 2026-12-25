"""A host opened in a job (lib/claude_vm/control/job/opening.py; card L46k, docs/architecture/engine/11-control.md
§16.11), against the fake Proxmox: from what the service hands each job beside the fleet's layer (control/layer.py's
files: the fleet's record and each host's host.yml and anchor, no secret among them), written by their own writers into
a fleet's home of the job's own, and from the key holder, never a vault: no vault.age and no vault's key is read. Its
settings are the layer's, the run's --set words over them, each held to the secrets first as at a computer; its vault's
map is the rows the kind's grant allows alone, one the key holder keeps no value of left out and one it refuses said by
its entry; a write that needs the vault's key says why in a line of its own; the host is the one the job's grant names,
any of the fleet's for a grant of every host's, and one the service handed no files of is refused. An image's build at
a controller opens its host so and judges its template against the fake. A deploy job's template stage judges the
pool's mark before its template is read (card L79).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import harness
import pytest
from aw_machine import SSH_FOLDER, Machine, offered
from fleet_fixture import Template, mark_pool
from harness import ENGINE_POOL, REPO, _pve
from test_aw_create import FIRST, SECOND, made  # noqa: F401
from test_aw_destroy import Fake
from test_control_destroy import fake, pki  # noqa: F401

from claude_vm.control import layer, names
from claude_vm.control.job import images, opening, status_read, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, attention
from claude_vm.engine import deploy, fleet, fleet_keys, golden, routes, template
from claude_vm.fleet import hosts, machines, mark, overrides, paths, record, sealed, secrets, vaultkey
from claude_vm.fleet import opened as fleet_opened
from claude_vm.guest import keylines
from claude_vm.guest import keys as ssh_keys
from claude_vm.hosts.model import Request
from claude_vm.secret import Secret

# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}
TAKEN_VM = "agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
# The control VM a hand-over names in the pool's mark, the record it imports and the ID it keeps (review 684's D1).
CONTROLLER = "c0c0c0c0-0000-4000-8000-00000000c0c0"
FLEET_ID = "f1ee7000-0000-4000-8000-0000000000f1"
REPAIR = "aw deploy --only template"
STEP = 0.02
OVERLAP = 0.5
BOOTED = 30.0


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture(autouse=True)
def temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder a job's run directory is made in (rundir.parent, the unit's runtime folder at a controller), the
    test's own: a run a test leaves is gone with it."""
    folder = tmp_path / "tmp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


TAILSCALE = frozenset({"tailscale_api_token", "tailscale_oauth_client_id", "tailscale_oauth_client_secret"})
# The fleet key the key holder keeps after the hand-over (keys.make), and its public line, which key.public answers.
FLEET_KEY = Secret(service._ed25519())
FLEET = store.public(FLEET_KEY)
# The probe key's public line, which key.public answers by its name to a kind that writes the read job's line (L84).
PROBE = store.public(Secret(service._ed25519()))


class Keys:
    """The key holder as a job's grant reaches it (keys/service.py's secret.get): a name the grant's kind does not
    allow, or a host's of another host's but for a grant of every host's, refused grant.refused; one it keeps no value
    of secret.unset; each asked kept in asked, a setting asked (setting.get, Allowed.settings) in settings; refused, the
    entries refused with their codes. host.key answers grant.refused, as for a deploy the service handed no VM (card
    L59). key.public answers FLEET to a kind that makes VMs (Allowed.public), refused[store.FLEET_KEY] where given, and
    grant.refused to another kind, each ask counted in publics (card L81); by the probe key's name, PROBE to a kind
    that writes the read job's line (Allowed.reader, card L84)."""

    def __init__(self, kind: str, target: str, kept: Mapping[str, Secret], refused: Mapping[str, str] | None = None):
        self.kind, self.target, self.kept, self.refused = kind, target, kept, dict(refused or {})
        self.asked: list[str] = []
        self.settings: list[str] = []
        self.publics = 0

    async def ask(self, verb: str, given: Mapping[str, str]) -> dict[str, object]:
        if verb == "host.key":
            raise api.Refused("grant.refused")
        if verb == "key.public":
            self.publics += 1
            if given.get("name") == store.PROBE_KEY:
                if not service.GRANTS[self.kind].reader:
                    raise api.Refused("grant.refused")
                return {"key": PROBE, "version": 1}
            if not service.GRANTS[self.kind].public:
                raise api.Refused("grant.refused")
            if store.FLEET_KEY in self.refused:
                raise api.Refused(self.refused[store.FLEET_KEY])
            return {"key": FLEET, "version": 1}
        assert verb in ("secret.get", "setting.get"), verb
        entry = given["name"]
        (self.asked if verb == "secret.get" else self.settings).append(entry)
        name, at, owner = entry.partition(secrets.AT)
        allowed = service.GRANTS[self.kind]
        if name not in (allowed.get if verb == "secret.get" else allowed.settings) or (
            at and not allowed.every_host and owner != self.target
        ):
            raise api.Refused("grant.refused")
        if entry in self.refused:
            raise api.Refused(self.refused[entry])
        if entry not in self.kept:
            raise api.Refused("secret.unset")
        value = self.kept[entry].reveal()
        return {"value": value if verb == "secret.get" else json.loads(value), "version": 1}


class Events:
    def __init__(self) -> None:
        self.said: list[dict[str, object]] = []
        self.secrets: list[Secret] = []

    def add(self, kind: str, machine: str | None, text: str, **data: object) -> int:
        self.said.append({"kind": kind, "machine": machine, "text": text, "data": data})
        return len(self.said)


def _where() -> paths.Home:
    return paths.home(REPO)


def _host() -> str:
    return hosts.reach(hosts.Layout(_where()), Request()).host.name


def _vault() -> dict[str, Secret]:
    """The fleet's vault as the computer that made it opens it: what the key holder keeps after the hand-over."""
    where = _where()
    key_file, key_command = overrides.vault_key(overrides.resolve(where, None))
    key = vaultkey.open(where, key_file=key_file, key_command=key_command)
    return {entry: value for entry, value in (sealed.read(where, key) or {}).items() if isinstance(value, Secret)}


def handed_over_at(base: str) -> None:
    """The pool's mark of the fleet at _where naming CONTROLLER, as a hand-over leaves it (review 684's D1)."""
    fleet = record.read(_where())
    assert fleet is not None
    mark_pool(base, fleet.fleet, controller=CONTROLLER)


@pytest.fixture(autouse=True)
def handed_over(request: pytest.FixtureRequest) -> None:
    """handed_over_at for a test of this file that has a fake Proxmox."""
    for name in ("fake", "made"):
        if name in request.fixturenames:
            handed_over_at(request.getfixturevalue(name).base)


def _files(environ: Mapping[str, str]) -> dict[str, Any]:
    """layer.files at the fleet's home as a control VM's service reads them after the hand-over: its record naming
    CONTROLLER, the import's, and its own ID CONTROLLER (layer.SELF)."""
    files = layer.files(_where(), environ)
    held = record.handed(files[layer.RECORD])
    named = dataclasses.replace(held, format=max(held.format, record.CONTROLLED), controller=CONTROLLER)
    return {**files, layer.RECORD: record.text(named), layer.SELF: CONTROLLER}


def _handed() -> dict[str, object]:
    """What the service hands each job beside its own (control/service/main.py's handed): the layer, the controller's
    own rows and the fleet's files, read at the fleet's home, as after the hand-over (_files)."""
    where = _where()
    return {
        layer.INPUT: layer.of(where, {}, os.environ),
        layer.OWN: layer.own(where, os.environ),
        layer.FILES: _files(os.environ),
    }


def _unvaulted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every read of the vault and its key made to fail the test."""

    def read(*given: object, **named: object) -> None:
        raise AssertionError("a job read the vault or its key")

    for module, name in ((sealed, "read"), (sealed, "host_keys"), (vaultkey, "open"), (vaultkey, "usable")):
        monkeypatch.setattr(module, name, read)


def _ctx(
    tmp_path: Path, kind: str, arguments: Mapping[str, object], keys: Keys, handed: Mapping[str, Any]
) -> tuple[job_main.Context, SimpleNamespace]:
    """A job's Context of kind over a job stood in: its home a folder of its own, its control directory in it, the
    inputs handed, keys its grant's key holder."""
    home = tmp_path / "job-home"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    events = Events()
    job = SimpleNamespace(
        id="2026122112000001", method=kind, arguments=dict(arguments), home=str(home), control=str(home / "cp"),
        layer=handed.get(layer.INPUT),
        controller=handed.get(layer.OWN) or {}, files=handed.get(layer.FILES), runs=[], events=events,
        granted=lambda: keys, cloned=lambda: None,
    )  # fmt: skip

    def held(value: object) -> Secret:
        assert isinstance(value, str)
        events.secrets.append(Secret(value))
        return Secret(value)

    job.held = held
    return job_main.Context(cast("Any", job)), job


def _unread(*given: object, **named: object) -> None:
    raise fleet.Refused("the host did not answer")


def _opened(ctx: job_main.Context, host: str, words: tuple[str, ...] = ()) -> images.Opened:
    return asyncio.run(opening.Fleet().opened(ctx, host, words))


def test_a_deploy_s_host_opens_against_the_fake_from_what_the_service_handed_and_no_vault(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, vault, handed = _host(), _vault(), _handed()
    text = layer.text(handed[layer.FILES])  # type: ignore[arg-type]
    assert all(value.reveal() not in text for value in vault.values())
    _unvaulted(monkeypatch)
    keys = Keys(names.DEPLOY, host, vault)
    ctx, job = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, keys, handed)
    opened = _opened(ctx, host)
    with opened.host as found:
        assert found.name == host and found.client.version().release
        assert fleet.requested(found, change=False, addresses=False).names
        assert paths.inside(found.home.root, job.home) and found.vault_key is None
        assert found.unvaulted == opening.UNVAULTED
        # Card L59: its key holder keeps a VM's key in the vault's place, the one key the job's known-hosts files.
        alias = "agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
        assert found.held is not None and "files 0 keys for it" in fleet_keys.keep(found, alias)
        # Review 695's M1: the run's shared connections are the job's own control directory's (units.CONTROL).
        assert found.held.control == ctx.shared == job.control
        assert found.tokens[host].reveal() == vault[secrets.entry("token", host=host)].reveal()
        assert found.taken == frozenset()
        assert not TAILSCALE & set(found.secrets) and not TAILSCALE & {entry.partition("@")[0] for entry in keys.asked}
        assert TAILSCALE <= {row.name for row in secrets.ROWS} and not TAILSCALE & service.GRANTS[names.DEPLOY].get
    allowed = service.GRANTS[names.DEPLOY].get
    assert keys.asked and all(entry.partition("@")[0] in allowed for entry in keys.asked), keys.asked
    assert opened.run.job.read()["host"] == host and opened.route is None
    # Card L59b: the run is in the job's fleet home's jobs/, beside its locks, with its run directory.
    assert Path(opened.run.job.folder).parent == paths.jobs_dir(found.home)
    assert job.runs == [] and opened.run.directory is not None and opened.run.directory.is_dir()
    again = _opened(ctx, host)
    assert again.host.home == found.home
    again.host.close()
    # Card L46q: the VMs taken the service handed are the host's, each a VM's identity; another word is left out.
    files = {**handed[layer.FILES], layer.TAKEN: [TAKEN_VM, "not-a-vm", 7]}  # type: ignore[dict-item]
    ctx, job = _ctx(tmp_path / "taken", names.DEPLOY, {verbs.HOSTED: host}, keys, {**handed, layer.FILES: files})
    with _opened(ctx, host).host as found:
        assert found.taken == frozenset({TAKEN_VM})


LISTED = "pi:\n  address: 192.0.2.40\n  user: me\n"


def _alias(name: str, origin: str) -> str:
    """The managed SSH config's block of name, recording origin as the host its VM is on."""
    return (
        f"# BEGIN agent-warehouse: {name}\n# origin: {origin}\nHost {name}\n  HostName 192.0.2.50\n"
        f"# END agent-warehouse: {name}\n"
    )


def _lined(handed: Mapping[str, Any]) -> str:
    """FLEET in the product's form, naming the handed record's fleet and controller: the line a VM a job makes takes
    in its first boot's keys, as the hand-over writes it (card L81, review 711's L2)."""
    held = record.handed(handed[layer.FILES][layer.RECORD])
    return keylines.product_line(cast("Any", ssh_keys.parsed(FLEET)), held.fleet, held.controller)


def _handed_at(person: Path) -> dict[str, object]:
    """_handed, the service's user home person, whose managed SSH config it hands."""
    return {**_handed(), layer.FILES: _files({**os.environ, "HOME": str(person)})}


def _deployed(
    folder: Path,
    host: str,
    vault: Mapping[str, Secret],
    handed: Mapping[str, Any],
    *chosen: str,
    said: list[str],
    inputs: Mapping[str, object] | None = None,
    **more: object,
) -> tuple[str, list[str]]:
    """chosen deployed by production's deploy job (job_main.works()), patched in nothing but what its caller stands in,
    asked more beside, its plan's inputs (none by default): its end and what it said, each secret it asked the key
    holder for put in said. The job's home gets no machines.yml."""
    keys = Keys(names.DEPLOY, host, vault)
    arguments = {verbs.HOSTED: host, "names": list(chosen), **more}
    ctx, job = _ctx(folder, names.DEPLOY, arguments, keys, handed)
    job.approved, job.agent, job.machines, job.shielded, job.outlasting = (), False, (), 0, []
    job.inputs = dict(inputs or {})
    job.stopping = asyncio.Event()
    end = asyncio.run(job_main.works()[names.DEPLOY](ctx))
    held = paths.held(os.path.join(job.home, opening.HOME))
    assert not (paths.fleet_dir(held) / machines.FILE).exists()
    said.extend(keys.asked)
    return end, [str(event["text"]) for event in job.events.said]


def test_a_deploy_job_at_the_controller_sees_what_a_computer_s_run_would_against_the_fake(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L58: production's deploy job opens its host as a computer's run does, and every guard reads what the
    service handed in place of the files its home lacks (paths.Handed): machines.yml's text, a listed machine not
    typed refused (one typed goes on to the walk, card L44c); the managed SSH config's, a name another host's alias
    records refused; another host, which a job cannot ask, refused by name, as is one whose files the service could not
    read; and a VM whose host key the job does not file refused by name. machines.yml is never written into the job's
    home. A name none of them refuses goes on to the route, whose ssh -G a test's stand-in refuses (the next test
    settles it direct). Nothing of the job is patched but the template's read in the repair's case, stood in unread
    (review 696's L-B)."""
    host, vault, where, person = _host(), _vault(), _where(), tmp_path / "person"
    _unvaulted(monkeypatch)
    (paths.fleet_dir(where) / machines.FILE).write_text(LISTED)
    asked: list[str] = []
    end, said = _deployed(tmp_path / "listed", host, vault, _handed_at(person), "pi", said=asked)
    assert not any("listed in machines.yml" in line for line in said) and asked, said
    asked.clear()
    # Review 670's L3: refused before the host is opened, no secret asked; and L1: handed no machines.yml, refused.
    files = {key: value for key, value in cast("dict[str, Any]", _handed()[layer.FILES]).items() if key != layer.LISTED}
    end, said = _deployed(tmp_path / "unlisted", host, vault, {**_handed(), layer.FILES: files}, "delta", said=asked)
    assert end == "failed" and f"error: {opening.UNLISTED}" in said and asked == [], said
    # Review 670's H1: a deploy naming none takes the default VM's name, held to machines.yml before the host is opened.
    default = str(overrides.resolve(where, host)["vm_default_name"].value)
    (paths.fleet_dir(where) / machines.FILE).write_text(f"{default}:\n  address: 192.0.2.43\n  user: me\n")
    end, said = _deployed(tmp_path / "default", host, vault, _handed_at(person), said=asked)
    listed = verbs._listed_said([default], None)
    assert end == "failed" and listed in said and asked == [], said
    # Review 676's H1, L1 and L2: a configure naming none, with --check or not, takes no listed machine, and a --set
    # vm_default_name of a listed machine is refused before the host is opened too, by the sentence of a typed name.
    for more in ({"only": "configure"}, {"only": "configure", "check": True}):
        end, said = _deployed(tmp_path / "configure", host, vault, _handed_at(person), said=asked, **more)
        assert end == "failed" and verbs._listed_said([default], "configure") in said and asked == [], (more, said)
    (paths.fleet_dir(where) / machines.FILE).write_text(LISTED)
    words = {"set": ["vm_default_name=pi"]}
    end, said = _deployed(tmp_path / "set", host, vault, _handed_at(person), said=asked, **words)
    assert end == "failed" and verbs._listed_said(["pi"], None) in said and asked == [], said
    (paths.fleet_dir(where) / machines.FILE).unlink()
    # Review 695's L2: the host's repair the service handed is said as the template's line with its command, the
    # template's read standing in unread (images.waiting then finds the item), before the VM is refused.
    waits = attention.line("todo", "The base template on the host waits for a computer.", REPAIR)
    with monkeypatch.context() as unread:
        unread.setattr(images, "_settings", _unread)
        repairs = {verbs.REPAIRS: [waits]}
        end, said = _deployed(tmp_path / "keyed", host, vault, _handed_at(person), "alpha", said=asked, inputs=repairs)
    unfiled = fleet.UNREAD.format(host=host, names="alpha", be="is", why="", them="it")
    assert end == "failed" and any(unfiled in line for line in said), said
    assert said.index(str(waits["text"])) + 1 == said.index(REPAIR), said
    layout = hosts.Layout(where)
    fields = dict(overrides.literals(layout.hosts_dir / host / hosts.HOST_FILE, hosts.HOST_FIELDS)[0])
    fields = {key: value for key, value in fields.items() if key not in ("trust_kind", "fingerprint")}
    hosts.write(layout, "nuc", hosts.MISSING, change=lambda held: held.update({**fields, "address": "192.0.2.30"}))
    (person / ".ssh").mkdir(parents=True)
    (person / ".ssh" / "agent-warehouse.conf").write_text(_alias("delta", "nuc"))
    end, said = _deployed(tmp_path / "aliased", host, vault, _handed_at(person), "delta", said=asked)
    assert end == "failed" and any("delta is a VM of nuc" in line for line in said), said
    asked.clear()
    end, said = _deployed(tmp_path / "unasked", host, vault, _handed_at(person), "echo", said=asked)
    unasked = fleet.UNASKED.format(hosts="nuc", names="echo")
    assert end == "failed" and any(unasked in line for line in said) and asked == [], said
    (layout.hosts_dir / "nuc" / hosts.HOST_FILE).write_text("address: [\n")
    handed = _handed_at(person)
    assert cast("dict[str, Any]", handed[layer.FILES])[layer.HOSTS]["nuc"] is None
    end, said = _deployed(tmp_path / "unread", host, vault, handed, "echo", said=asked)
    assert end == "failed" and any(unasked in line for line in said) and asked == [], said


class Holder:
    """The key holder on a socket of the test's own, as the job's real Keys client reaches it (control/keys/client.py),
    each ask answered as it comes: secret.get, setting.get, key.public and host.key as keys answers them; host.file
    kept in filed, the fleet key offered to its VM from then on (aw_machine.offered: FLEET), as the relay signs for a VM
    once its key is filed, never writing the VM's authorized_keys, which its cloud-init alone writes (booted; card
    L81), answered once that VM booted, the first only once another ask came or OVERLAP passed, so that the two VMs'
    asks overlap on the one client unless it holds each until the one before is answered (review 695's H1);
    host.unfile kept in unfiled."""

    def __init__(self, keys: Keys, machines: Sequence[Machine]) -> None:
        self.keys, self.machines = keys, {each.identity: each for each in machines}
        self.filed: list[tuple[str, str]] = []
        self.unfiled: list[str] = []
        self.arrived = self.filing = 0

    async def served(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        answering: set[asyncio.Task[None]] = set()
        while line := await reader.readline():
            self.arrived += 1
            answering.add(asyncio.create_task(self._answered(json.loads(line), writer)))
        await asyncio.gather(*answering)
        writer.close()

    async def _answered(self, asked: Mapping[str, Any], writer: asyncio.StreamWriter) -> None:
        try:
            result = await self._answer(asked["method"], asked["params"])
            said: dict[str, object] = {"result": result}
        except api.Refused as refused:
            said = {"error": {"code": -32000, "message": refused.code, "data": {"code": refused.code}}}
        writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], **said}).encode() + b"\n")
        await writer.drain()

    async def _overlapped(self) -> None:
        arrived = self.arrived
        for _ in range(int(OVERLAP / STEP)):
            if self.arrived > arrived:
                return
            await asyncio.sleep(STEP)

    async def _answer(self, verb: str, given: Mapping[str, str]) -> dict[str, object]:
        if verb == "host.file":
            self.filing += 1
            if self.filing == 1:
                await self._overlapped()
            self.filed.append((given["host"], given["key"]))
            machine = self.machines[given["host"]]
            for _ in range(int(BOOTED / STEP)):
                if (machine.home / ".ssh" / "authorized_keys").exists():
                    break
                await asyncio.sleep(STEP)
            offered(machine, FLEET)
            return {"filed": True}
        if verb == "host.unfile":
            self.unfiled.append(given["host"])
            return {"unfiled": True}
        return await self.keys.ask(verb, given)


async def booted(fake_at: Any, machines: Mapping[int, Machine]) -> None:
    """Each VM of machines, by VMID, given its first boot's keys as cloud-init gives them: the lines of the sshkeys its
    clone's settings call sent the fake, written into its account's authorized_keys once sent (card L81), polled each
    STEP for BOOTED at most."""
    import urllib.error
    import urllib.parse

    left = dict(machines)
    for _ in range(int(BOOTED / STEP)):
        for vmid, machine in list(left.items()):
            try:
                config = await asyncio.to_thread(fake_at.config, vmid)
            except urllib.error.URLError:
                continue
            if "sshkeys" in config:
                home = machine.home / ".ssh"
                home.mkdir(exist_ok=True)
                (home / "authorized_keys").write_text(urllib.parse.unquote(config["sshkeys"]).strip() + "\n")
                del left[vmid]
        if not left:
            return
        await asyncio.sleep(STEP)


def test_a_deploy_job_at_a_controller_makes_two_vms_through_the_real_key_holder_client_and_files_each_one_s_key(
    made: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine_guard: Any,
    temporary: Path,
) -> None:
    """Card L59b (review 683's H1 end to end): production's deploy job, nothing of it patched, makes two VMs at a
    controller: its route settled there (direct, the fake's address as host.yml writes it: no ssh -G), its shared
    connections in the job's control directory, its run in the job's fleet home with its run directory, and each VM's
    first use filed through the real Keys client, the two filings at once (Holder, review 695's H1), its login let in
    once filed, never taken back. The VMs are tests/unit/aw_machine.py's stand-ins, cloned by the fake (made); the job
    reaches each through provision's end: clone, start, address, first use and the key filed. Card L81: with no console
    password in the vault and no key of vm_ssh_public_keys' (the job's home holds none, as at a controller), each VM is
    reached by the fleet key's line alone, which its first boot's keys took from the settings call (booted) and the key
    holder (key.public) gave the job, and by nothing a stand-in wrote."""
    from claude_vm.control.keys.client import Keys as Client

    host = _host()
    vault = {entry: value for entry, value in _vault().items() if entry != "vm_password"}
    _unvaulted(monkeypatch)
    (made.home / ".ssh" / "id_ed25519.pub").unlink()
    first, second = made.stand_in("one", FIRST), made.stand_in("two", SECOND)
    unfiled = store.public(Secret(service._ed25519()))
    for each in (first, second):
        offered(each, unfiled)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    keys = Keys(names.DEPLOY, host, vault)
    holder = Holder(keys, (first, second))
    arguments = {verbs.HOSTED: host, "names": ["delta", "echo"], "only": "provision"}
    handed = _handed_at(tmp_path / "person")
    ctx, job = _ctx(tmp_path / "made", names.DEPLOY, arguments, keys, handed)
    job.approved, job.agent, job.machines, job.shielded, job.outlasting, job.inputs = (), False, (), 0, [], {}
    short = Path(tempfile.mkdtemp(prefix="held", dir="/tmp"))
    job.control = str(short / "cp")

    async def run() -> str:
        job.stopping = asyncio.Event()
        server = await asyncio.start_unix_server(holder.served, str(short / "k.sock"))
        client = await Client.connect(short / "k.sock")
        job.granted = lambda: client
        booting = asyncio.create_task(booted(made, {FIRST: first, SECOND: second}))
        try:
            return await job_main.works()[names.DEPLOY](ctx)
        finally:
            booting.cancel()
            await client.aclose()
            server.close()
            await server.wait_closed()

    try:
        end = asyncio.run(run())
    finally:
        shutil.rmtree(short)
    said = [str(event["text"]) for event in job.events.said]
    assert end == "succeeded", "\n".join(said)
    assert set(holder.filed) == {(each.identity, each.key) for each in (first, second)}, holder.filed
    assert holder.unfiled == [] and all(entry.partition("@")[0] != store.HOP_KEY for entry in keys.asked)
    assert keys.publics == 2 and secrets.entry("vm_password") not in vault
    for vmid, each in ((FIRST, first), (SECOND, second)):
        assert made.record(vmid).uuid == each.uuid and made.status(vmid) == "running"
        assert (each.home / ".ssh" / "authorized_keys").read_text().splitlines() == [_lined(handed)]
        assert "cipassword" not in made.config(vmid)
        assert [call["outcome"] for call in each.calls()][:1] == ["refused: no line of the key offered"], each.calls()
    [run_of] = job.runs
    assert Path(run_of.folder).parent.name == "jobs" and any(temporary.iterdir())


class Granted(Keys):
    """Keys whose host.key answers as the key holder does for a grant opened with hosts (Allowed.handed): the key filed
    under one of them, grant.refused for any other identity, host.unfiled for one it files none of; each asked kept."""

    def __init__(
        self, kind: str, target: str, kept: Mapping[str, Secret], hosts: Sequence[str], filed: Mapping[str, str]
    ) -> None:
        super().__init__(kind, target, kept)
        self.hosts, self.filed, self.keyed = tuple(hosts), dict(filed), []

    async def ask(self, verb: str, given: Mapping[str, str]) -> dict[str, object]:
        if verb != "host.key":
            return await super().ask(verb, given)
        self.keyed.append(given["host"])
        if given["host"] not in self.hosts:
            raise api.Refused("grant.refused")
        if given["host"] not in self.filed:
            raise api.Refused("host.unfiled")
        return {"key": self.filed[given["host"]]}


def test_a_controller_s_deploy_of_a_vm_beside_a_listed_machine_sends_the_listed_one_no_sudo_password(
    tmp_path, monkeypatch
) -> None:
    """Review 709's H1 (probe P4): in a controller's job holding vm_password for a VM beside a listed machine, the
    listed machine's sudo (configure.sudo_password, the deploy's four sites and configure's), its layer 1 become
    (and so common_user_password) and its desired choices are given no password, the VM's all three; with
    passwordless sudo off the listed machine's layer 1 is never started, said (LISTED_SUDO_OFF)."""
    from claude_vm.engine import configure, runlocks
    from claude_vm.guest import desired, system
    from claude_vm.runs import rundir
    from claude_vm.ssh import runner

    password = Secret("the fleet's VM password")
    host = SimpleNamespace(
        held=object(), password=password, environ={}, tokens={}, secrets={}, name="lab", host_flag=""
    )
    listed = SimpleNamespace(kind=fleet.MACHINE, identity=runner.listed_identity("pi"), name="pi")
    vm = SimpleNamespace(kind="vm", identity="f" * 40, name="vm1")
    sudo, document, given, steps = {}, {system.PASSWORDLESS: True}, {}, []

    async def child(job, reached, play, written, *, become, **_):
        return become

    async def proved(reached, key):
        given["proved"] = True

    def chosen(name, values, *, password, key):
        given[name] = password
        raise LookupError(name)

    monkeypatch.setattr(rundir, "path_for", lambda job, name: tmp_path / name)
    monkeypatch.setattr(system, "variables", lambda path, held, **_: path)
    monkeypatch.setattr(desired, "choices", chosen)

    def play(target) -> object:
        configuring = object.__new__(configure.Configuring)
        ctx = SimpleNamespace(job=None)
        for name, value in {"target": target, "host": host, "ctx": ctx, "route": None}.items():
            object.__setattr__(configuring, name, value)
        object.__setattr__(configuring, "_variables", lambda parts, wait: document)
        object.__setattr__(configuring, "_settings", lambda: {})
        object.__setattr__(configuring, "_proved", proved)
        object.__setattr__(configuring, "step", lambda key, outcome=None, why="": steps.append((key, outcome, why)))
        sudo[target.name] = configure.sudo_password(host, target).secret()  # type: ignore[arg-type]
        with pytest.raises(LookupError):
            configuring._wanted()
        reached = SimpleNamespace(hop=None, account="me")
        return asyncio.run(configuring._play(child, reached, ("common",), "system"))  # type: ignore[arg-type]

    assert runlocks.unsent(host, listed.identity) and not runlocks.unsent(host, vm.identity)  # type: ignore[arg-type]
    assert play(listed) is None and given == {"pi": None} and sudo["pi"] is None, given
    assert play(vm) is password and given == {"pi": None, "vm1": password, "proved": True}, given
    assert sudo["vm1"] is not None, sudo
    document[system.PASSWORDLESS] = False
    with pytest.raises(configure.Failed) as failed:
        play(listed)
    sentence = configure.LISTED_SUDO_OFF.format(name="pi", account="me")
    assert str(failed.value) == sentence and steps[-1] == ("system", "failed", sentence), steps


def test_a_deploy_job_at_a_controller_configures_a_listed_machine_handed_over_by_its_name_typed_and_its_grant(
    made: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine_guard: Any,
) -> None:
    """Card L44c (review 663's M5): production's deploy job configures pi, a machine the controller's machines.yml
    lists and a client handed over (its marker names this fleet and the control VM), by its name typed: the service
    fixes its listed identity at the ask (NAMED_MACHINES, review 703's L2), its inputs and locks read from it, the
    grant opened with it (verbs.reached), its lock the machine's own (jobs.machine); the job takes its host key from
    the key holder alone, no vm_password asked, its marker read and written by nobody, every part of layer 1 run (the
    play swapped). A grant that does not name it fails, as does a sudo that asks: none is sent (LISTED_ASKS, M2). Its
    configure puts the read job's line on pi's account (card L84: keylines.add_reader, here a recorder, the probe key's
    line the host carries, the fleet and the control VM named; test_aw_keylines.py puts one on a stand-in)."""
    import datetime
    import hashlib

    from test_aw_adopt import _listed, _marker, _planted, _stood, _writes
    from test_aw_configure import TOUCHED, Swapped

    from claude_vm.engine import configure, runlocks
    from claude_vm.guest import system
    from claude_vm.ssh import runner

    host, vault = _host(), _vault()
    _unvaulted(monkeypatch)
    machines = _listed(made, "pi", unkeyed=("pi",))
    pi, identity = machines["pi"], runner.listed_identity("pi")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    fleet_id = record.read(_where())
    assert fleet_id is not None
    today = datetime.date.today().isoformat()
    handed = f"adopted as pi on {today}\nfleet={fleet_id.fleet}\ncontroller={CONTROLLER}\nconfigured={today}\n"
    _planted(machines, pi=handed.encode())
    swapped = Swapped(monkeypatch, tmp_path / "play", True)
    swapped.machines[identity] = pi
    arguments = {verbs.HOSTED: host, "names": ["pi"], "only": "configure"}
    lined: list[tuple[str, str, str, str, str]] = []

    async def add_reader(job_: Any, target: Any, key: Any, *, fleet: str, controller: str, folder: str, **_: Any):
        lined.append((target.account, f"{key.type} {key.data}", fleet, controller, folder))
        return configure.keylines.Added(".ssh/authorized_keys", "added", configure.keylines.SSHD)

    monkeypatch.setattr(configure.keylines, "add_reader", add_reader)

    def listed(asked: str) -> Mapping[str, object] | None:
        return {"name": "pi"} if asked == identity else None

    async def vms(verb: str, given: Mapping[str, object]) -> list[Any]:
        return []

    arguments[verbs.NAMED_MACHINES] = verbs.listed_of(listed, arguments)
    inputs = asyncio.run(verbs.named(vms, None, arguments))
    assert inputs[verbs.NAMED_MACHINES] == [identity] and verbs.reached(inputs) == (identity,), inputs
    locks = verbs.plan().locks(arguments)
    assert locks[f"machine:{identity}"] is verbs.jobs.Mode.EXCLUSIVE
    assert verbs.VM.format(host=host, name="pi") not in locks
    asks = runlocks.LISTED_ASKS.split("{line}")[0].format(name="pi", account=pi.account)
    reach = verbs.reached(inputs)
    for hosts_given, end_wanted in (((), "failed"), (reach, "succeeded"), (reach, asks)):
        if end_wanted == asks:
            record_of = json.loads((pi.directory / "machine.json").read_text())
            record_of["sudo"] = hashlib.sha256(b"a password the machine asks").hexdigest()
            (pi.directory / "machine.json").write_text(json.dumps(record_of))
            monkeypatch.setattr(configure, "SUDO", "sudo")
            logs = (pi.directory / "sudo.log", pi.directory / "lock-sudo.log")
            before = [len(harness._json_lines(log)) if log.exists() else 0 for log in logs]
        keys = Granted(names.DEPLOY, host, vault, hosts_given, {identity: pi.key})
        folder = tmp_path / f"listed-{len(keys.hosts)}-{end_wanted == asks}"
        ctx, job = _ctx(folder, names.DEPLOY, arguments, keys, _handed_at(tmp_path / "me"))
        job.approved, job.agent, job.machines, job.shielded, job.outlasting = (), False, (), 0, []
        job.inputs = dict(inputs)
        short = Path(tempfile.mkdtemp(prefix="held", dir="/tmp"))
        job.control = str(short / "cp")

        async def run(ctx: job_main.Context = ctx, job: Any = job) -> str:
            job.stopping = asyncio.Event()
            return await job_main.works()[names.DEPLOY](ctx)

        try:
            end = asyncio.run(run())
        finally:
            shutil.rmtree(short)
        said = [str(event["text"]) for event in job.events.said]
        assert not any("vm_password" in entry for entry in keys.asked), keys.asked
        if end_wanted == asks:
            assert end == "failed" and any(asks in line for line in said), "\n".join(said)
            calls = [
                call
                for log, n in zip(logs, before, strict=True)
                if log.exists()
                for call in harness._json_lines(log)[n:]
            ]
            assert calls and not any(call["S"] for call in calls), calls
            continue
        assert end == end_wanted and keys.keyed == [identity], (end_wanted, keys.keyed, "\n".join(said))
        unkeyed = "pi: this control VM's key holder files no SSH host key of it"
        assert (end == "failed") == any(unkeyed in each for each in said), said
        assert not any("at a terminal, which shows the fingerprint" in each for each in said), said
        if end_wanted == "succeeded":
            ran = [part for part in system.PARTS if (pi.home / TOUCHED.format(part=part)).exists()]
            assert ran == list(configure.SYSTEM_PARTS) and _writes(pi) == 0, ran
            line = (pi.account, PROBE, fleet_id.fleet, CONTROLLER, f"{pi.home}/projects")
            assert lined == [line], lined
    assert _marker(pi).read_text() == handed


def test_a_deploy_job_of_listed_machines_alone_at_a_controller_of_a_fleet_with_no_host_configures_them_to_its_end(
    made: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine_guard: Any,
) -> None:
    """L43's fourth round (L21a's gap): production's deploy job on no Proxmox host (verbs.ALONE, the host the service
    names for listed machines alone) in a fleet the service hands no host of opens the machines alone, as
    fleet.open_machines does, and configures pi, handed over, to its end under its own lock row; its grant ALONE's
    asks the key holder no host's row (no entry with an owner) and no vm_password."""
    import datetime

    from test_aw_adopt import _listed, _marker, _planted, _stood
    from test_aw_configure import TOUCHED, Swapped

    from claude_vm.engine import configure
    from claude_vm.guest import system
    from claude_vm.ssh import runner

    vault = {entry: value for entry, value in _vault().items() if secrets.AT not in entry}
    _unvaulted(monkeypatch)
    machines = _listed(made, "pi", unkeyed=("pi",))
    pi, identity = machines["pi"], runner.listed_identity("pi")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    fleet_id = record.read(_where())
    assert fleet_id is not None
    today = datetime.date.today().isoformat()
    handed = f"adopted as pi on {today}\nfleet={fleet_id.fleet}\ncontroller={CONTROLLER}\nconfigured={today}\n"
    _planted(machines, pi=handed.encode())
    swapped = Swapped(monkeypatch, tmp_path / "play", True)
    swapped.machines[identity] = pi

    async def add_reader(job_: Any, target: Any, key: Any, **_: Any) -> Any:
        return configure.keylines.Added(".ssh/authorized_keys", "added", configure.keylines.SSHD)

    monkeypatch.setattr(configure.keylines, "add_reader", add_reader)
    arguments = {verbs.HOSTED: verbs.ALONE, "names": ["pi"], "only": "configure", verbs.NAMED_MACHINES: [identity]}
    given = _handed_at(tmp_path / "me")
    hostless = {**given, layer.FILES: {**given[layer.FILES], layer.HOSTS: {}}}  # type: ignore[dict-item]
    keys = Granted(names.DEPLOY, verbs.ALONE, vault, (identity,), {identity: pi.key})
    ctx, job = _ctx(tmp_path / "alone", names.DEPLOY, arguments, keys, hostless)
    job.approved, job.agent, job.machines, job.shielded, job.outlasting = (), False, (), 0, []
    job.inputs = {verbs.NAMED_VMS: [], verbs.REPAIRS: [], verbs.NAMED_MACHINES: [identity]}
    short = Path(tempfile.mkdtemp(prefix="held", dir="/tmp"))
    job.control = str(short / "cp")

    async def run() -> str:
        job.stopping = asyncio.Event()
        return await job_main.works()[names.DEPLOY](ctx)

    try:
        end = asyncio.run(run())
    finally:
        shutil.rmtree(short)
    said = [str(event["text"]) for event in job.events.said]
    assert end == "succeeded" and keys.keyed == [identity], "\n".join(said)
    assert not any(secrets.AT in entry or entry == "vm_password" for entry in keys.asked), keys.asked
    ran = [part for part in system.PARTS if (pi.home / TOUCHED.format(part=part)).exists()]
    assert ran == list(configure.SYSTEM_PARTS), ran
    assert _marker(pi).read_text() == handed
    assert dict(verbs.plan().locks(arguments)) == {f"machine:{identity}": verbs.jobs.Mode.EXCLUSIVE}


def test_a_deploy_job_decides_as_the_control_vm_and_reaches_an_opted_machine_as_its_automation_account_alone(
    made: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine_guard: Any,
) -> None:
    """Card L46s: production's deploy job of pi, which opts in to aw-auto and was handed over (its marker names this
    fleet and the control VM), and nas, whose marker says controller none. The job decides as the control VM, its own
    ID the service handed (layer.SELF; deploy.controlled), so nas is refused in the control VM's words, never a client's
    question and hand-over. pi is reached as aw-auto alone, the account the hand-over put the controller's key line on:
    its marker read, its account made whole as itself with the controller's line kept (deploy._handing) and never
    through the person's sudo, its system layer as it, and layer 2's acts as the person through its sudo (configure's
    person). Every party decided is the control VM's, kept's too (review 708's M1); the job's asked signs nothing in,
    deploy_sign_in on or not (signing: no terminal, not attended; review 708's L1)."""
    import datetime

    from test_aw_adopt import _listed, _marker, _planted, _stood
    from test_aw_automation_account import CONTROLLER as CONTROLLER_KEY
    from test_aw_automation_account import PERSON, _opted
    from test_aw_configure import Swapped

    from claude_vm.engine import adoption, configure, login
    from claude_vm.guest import account, marker
    from claude_vm.guest.layer2 import step
    from claude_vm.ssh import runner

    host, vault = _host(), _vault()
    _unvaulted(monkeypatch)
    machines_ = _listed(made, "pi", "nas", unkeyed=("pi", "nas"))
    _opted(made, {"pi": machines_["pi"]})
    pi, nas = machines_["pi"], machines_["nas"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines_)
    kept = record.read(_where())
    assert kept is not None
    today = datetime.date.today().isoformat()
    handed = f"adopted as pi on {today}\nfleet={kept.fleet}\ncontroller={CONTROLLER}\nconfigured={today}\n"
    _planted(
        machines_, pi=handed.encode(), nas=f"adopted as nas on {today}\nfleet={kept.fleet}\ncontroller=none\n".encode()
    )
    swapped = Swapped(monkeypatch, tmp_path / "play", True)
    ids = {name: runner.listed_identity(name) for name in machines_}
    swapped.machines.update({ids[name]: one for name, one in machines_.items()})
    read_as: list[tuple[str, str]] = []
    made_as: list[tuple[str, list[str], bool]] = []
    stepped: list[tuple[str, str, list[str]]] = []
    reached: list[str] = []
    stood_read, stood_reach = marker.read, configure.Configuring._reach
    stood_party, stood_adopting = adoption.party_of, deploy.adopting
    owns: list[str | None] = []
    asked_as: list[Any] = []

    def party_of(found: Any, *, own: str | None = None) -> Any:
        owns.append(own)
        return stood_party(found, own=own)

    async def adopting(ctx_: Any, host_: Any, asked_: Any) -> Any:
        asked_as.append(asked_)
        return await stood_adopting(ctx_, host_, asked_)

    async def read(job: Any, target: Any, *args: Any, **more: Any) -> Any:
        read_as.append((str(target.identity), target.account))
        return await stood_read(job, target, *args, **more)

    async def make(job: Any, target: Any, keys: Sequence[str], *, env: Any, password: Any) -> Any:
        made_as.append((target.account, [str(each) for each in keys], password is not None))
        return account.Made(False, (), 0, 0)

    async def run_steps(context: Any, ran: Any) -> Any:
        stepped.append((context.target.account, context.account, context.command(["true"])))
        return SimpleNamespace(outcome="succeeded", why="")

    async def reach(self: Any, account_: str = "") -> Any:
        reached.append(account_)
        return await stood_reach(self, account_)

    monkeypatch.setattr(marker, "read", read)
    monkeypatch.setattr(account, "make", make)
    monkeypatch.setattr(configure, "layer_2", lambda part: (SimpleNamespace(name=part, seen={}),))
    monkeypatch.setattr(step, "run_steps", run_steps)
    monkeypatch.setattr(configure.Configuring, "_reach", reach)
    monkeypatch.setattr(adoption, "party_of", party_of)
    monkeypatch.setattr(deploy, "adopting", adopting)
    arguments = {verbs.HOSTED: host, "names": ["pi", "nas"], "only": "configure"}
    inputs = {verbs.NAMED_VMS: [], verbs.REPAIRS: [], verbs.NAMED_MACHINES: [ids["pi"], ids["nas"]]}
    line = " ".join(CONTROLLER_KEY.split()[:2])
    given = _handed_at(tmp_path / "me")
    files = cast("dict[str, Any]", given[layer.FILES])
    named = dataclasses.replace(record.handed(files[layer.RECORD]), controllers=(record.Controller(CONTROLLER, line),))
    given = {**given, layer.FILES: {**files, layer.RECORD: record.text(named)}}
    keys = Granted(names.DEPLOY, host, vault, verbs.reached(inputs), {ids["pi"]: pi.key, ids["nas"]: nas.key})
    ctx, job = _ctx(tmp_path / "opted", names.DEPLOY, arguments, keys, given)
    job.approved, job.agent, job.machines, job.shielded, job.outlasting = (), False, (), 0, []
    job.inputs = inputs
    short = Path(tempfile.mkdtemp(prefix="held", dir="/tmp"))
    job.control = str(short / "cp")

    async def run() -> str:
        job.stopping = asyncio.Event()
        return await job_main.works()[names.DEPLOY](ctx)

    try:
        end = asyncio.run(run())
    finally:
        shutil.rmtree(short)
    said = "\n".join(str(event["text"]) for event in job.events.said)
    assert end == "failed" and sorted(keys.keyed) == sorted(ids.values()), (keys.keyed, said)
    refused = f"nas: its marker says fleet {kept.fleet}, controller none: it was not handed over to this control VM"
    assert refused in said and adoption.HANDOVER.strip()[:20] not in said, said
    assert (ids["pi"], machines.AUTOMATION) in read_as and (ids["nas"], nas.account) in read_as, read_as
    assert all(account_ == machines.AUTOMATION for identity, account_ in read_as if identity == ids["pi"]), read_as
    assert [(each[0], each[2]) for each in made_as] == [(machines.AUTOMATION, False)], made_as
    assert PERSON.split()[1] in " ".join(made_as[0][1]) and line.split()[1] in " ".join(made_as[0][1]), made_as
    assert reached and set(reached) == {machines.AUTOMATION}, reached
    assert {call["target"].account for call in swapped.calls} == {machines.AUTOMATION}, swapped.calls
    assert stepped and all(each[:2] == (machines.AUTOMATION, pi.account) for each in stepped), stepped
    assert stepped[0][2][2:4] == ["-u", pi.account], stepped
    assert not [event for event in job.events.said if event["kind"] == "stage" and event["text"] == login.STAGE]
    assert len(owns) >= 2 and set(owns) == {CONTROLLER}, owns
    assert asked_as and not deploy.signing({"deploy_sign_in": True}, asked_as[0]), asked_as
    assert _marker(pi).read_text() == handed


def test_a_deploy_check_at_a_controller_of_a_machine_its_key_holder_files_no_key_of_makes_no_first_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L46s, ruling (5): deploy --check of a listed machine the controller's key holder files no key of makes no
    first use (deploy._checked's, which at a computer shows the question a terminal would ask) and says the control VM's
    way, a hand-over at a computer of the fleet; at a computer the same machine is a first use, the route's. One whose
    key is filed and whose marker names no controller is refused as the control VM refuses it (review 708's L2), and
    one whose key changed is said with a release and a hand-over again from a computer (review 708's M2)."""
    from test_aw_automation_account import PERSON

    from claude_vm.engine import adoption
    from claude_vm.guest import marker
    from claude_vm.ssh import runner

    known = tmp_path / "known_hosts"
    known.write_text("")
    identity = runner.listed_identity("pi")
    target, at = SimpleNamespace(name="pi", identity=identity), SimpleNamespace(known_hosts=known, identity=identity)
    asked = deploy.Asked(stage=None, chosen=("pi",), plan=cast("Any", None), configuring=cast("Any", None))
    first: list[object] = []

    async def first_use(at_: Any, again: bool = False) -> Any:
        first.append(at_)
        raise RuntimeError("first used")

    route = SimpleNamespace(first_use=first_use)
    for controller in (CONTROLLER, None):
        home = SimpleNamespace(handed=None if controller is None else SimpleNamespace(controller=controller))
        host = SimpleNamespace(environ={}, fleet=SimpleNamespace(fleet=TAKEN_VM, controller=CONTROLLER), home=home)
        checked = deploy._checked(cast("Any", None), cast("Any", host), cast("Any", route), (target, at), asked, {})
        if controller is None:
            with pytest.raises(RuntimeError):
                asyncio.run(checked)
            continue
        text, read = asyncio.run(checked)
        assert text.startswith("pi: this control VM's key holder files no SSH host key of it") and not read, text
        assert "aw deploy pi" in text and "aw control" in text and "at a terminal" not in text and first == [], text
    assert first == [at]
    known.write_text(f"{identity} {' '.join(PERSON.split()[:2])}\n")
    unhanded = marker.parse(f"adopted as pi on 2026-12-01\nfleet={FLEET_ID}\ncontroller=none\n".encode())

    async def read(*given: Any, **more: Any) -> Any:
        return unhanded

    monkeypatch.setattr(deploy.marker, "read", read)
    named = SimpleNamespace(
        format=adoption.CONTROLLED, fleet=FLEET_ID, controller=CONTROLLER, handing_over=None, retiring=None
    )
    home = SimpleNamespace(handed=SimpleNamespace(controller=CONTROLLER))
    host = SimpleNamespace(environ={}, fleet=named, home=home)
    checking = SimpleNamespace(job=None)
    checked = deploy._checked(cast("Any", checking), cast("Any", host), cast("Any", route), (target, at), asked, {})
    text, read_ = asyncio.run(checked)
    assert read_ and "controller none: it was not handed over to this control VM" in text, text
    changed = "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nHost key verification failed."
    for controller in (True, False):
        text = deploy.unreached("pi", cast("Any", at), changed, strict=True, controller=controller)
        assert ("aw release pi" in text and "at a terminal" not in text) == controller, text


def test_a_job_whose_own_id_is_not_its_record_s_controller_refuses_in_the_control_vm_s_words(tmp_path: Path) -> None:
    """Card L46s, review 708's L5 and 712's L-A: a deploy job handed no own ID, or one its record does not name, decides
    nothing in its walk (_adopted) or its --check (_checked) and says so as the control VM (deploy._owned's UNOWNED,
    fleet.Refused, which the walk says as its refusal) before any party is decided or marker read, never fleet.json's
    fault to restore; at a computer the same record is a client's party."""
    from test_aw_automation_account import PERSON

    from claude_vm.engine import adoption
    from claude_vm.ssh import runner

    named = SimpleNamespace(
        format=adoption.CONTROLLED, fleet=FLEET_ID, controller=CONTROLLER, handing_over=None, retiring=None
    )
    identity = runner.listed_identity("pi")
    known = tmp_path / "known_hosts"
    known.write_text(f"{identity} {' '.join(PERSON.split()[:2])}\n")
    target, at = SimpleNamespace(name="pi", identity=identity), SimpleNamespace(known_hosts=known, identity=identity)
    asked = deploy.Asked(stage=None, chosen=("pi",), plan=cast("Any", None), configuring=cast("Any", None))
    unread = SimpleNamespace()
    nothing: tuple[Any, ...] = (None, {}, {}, [])
    for own in ("", "d0d0d0d0-0000-4000-8000-00000000d0d0"):
        host = SimpleNamespace(environ={}, fleet=named, home=SimpleNamespace(handed=SimpleNamespace(controller=own)))
        with pytest.raises(fleet.Refused) as owned:
            deploy._owned(cast("Any", host))
        with pytest.raises(fleet.Refused) as walked:
            asyncio.run(
                deploy._adopted(cast("Any", unread), cast("Any", host), asked, cast("Any", (None, (), ())), *nothing)
            )
        with pytest.raises(fleet.Refused) as checked:
            asyncio.run(
                deploy._checked(cast("Any", unread), cast("Any", host), cast("Any", None), (target, at), asked, {})
            )
        for name, refused in (("_owned", owned), ("_adopted", walked), ("_checked", checked)):
            sentence = refused.value.sentence
            assert sentence.startswith("this control VM's copy of the fleet's record"), (name, sentence)
            assert "aw control" in sentence, (name, sentence)
    computer = SimpleNamespace(fleet=named, home=SimpleNamespace(handed=None))
    deploy._owned(cast("Any", computer))
    assert adoption.party_of(cast("Any", named)).kind is adoption.Kind.CLIENT


def test_a_configure_at_a_controller_of_a_machine_whose_key_changed_says_the_control_vm_s_way(tmp_path: Path) -> None:
    """Card L46s, review 708's M2 and 712's L-B: configure's reach of a listed machine whose host key changed says, at a
    controller, a release and a hand-over again from a computer of the fleet (configure.REKEY_AT_CONTROLLER), never a
    deploy at a terminal; at a computer, the terminal's way (configure.rekey_way)."""
    from claude_vm.engine import configure
    from claude_vm.ssh import runner

    known = tmp_path / "known_hosts"
    known.write_text("")
    identity = runner.listed_identity("pi")
    pi = fleet.Target(
        kind=fleet.MACHINE,
        name="pi",
        identity=identity,
        host=fleet.LISTED,
        node="",
        vmid=0,
        user="me",
        address="192.0.2.40",
    )
    reached = SimpleNamespace(hop=None, known_hosts=known)
    changed = "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nHost key verification failed."

    async def targets(found: Any) -> Any:
        return [reached]

    async def ensure(reached_: Any) -> Any:
        return SimpleNamespace(ok=False, said=changed)

    for handed, wanted in ((SimpleNamespace(controller=CONTROLLER), "aw release pi"), (None, "at a terminal")):
        reaching = object.__new__(configure.Configuring)
        given = {
            "target": pi,
            "host": SimpleNamespace(home=SimpleNamespace(handed=handed), environ={}),
            "route": SimpleNamespace(targets=targets, ensure=ensure),
            "ctx": SimpleNamespace(job=None),
        }
        for key, value in given.items():
            object.__setattr__(reaching, key, value)
        object.__setattr__(reaching, "step", lambda *given_, **more: None)
        with pytest.raises(configure.Failed) as failed:
            asyncio.run(reaching._reach())
        assert wanted in str(failed.value), str(failed.value)


def test_a_deploy_s_hop_is_made_from_the_hop_key_the_key_holder_keeps_asked_then_alone_and_once(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L59b, Q7: a deploy's host asks the key holder for the hop's key (store.HOP_KEY) only once a route goes
    through it (Held.hop), once a control directory: at host.yml's address, jump (else ssh_user) and port, its host's
    keys the lines the service handed (layer.HOP_KEYS), the key in the job's own agent (reach.hopped, its ssh-agent and
    ssh-add stood in), which every line of the hop's names. Refused where the key holder keeps no hop's key, and where
    the service handed no host key of the hop's."""
    from test_control_reach import Child

    from claude_vm.control.job import reach
    from claude_vm.fleet.opened import Refused

    host, handed = _host(), _handed()
    vault = {**_vault(), store.HOP_KEY: Secret(service._ed25519())}
    line = store.public(Secret(service._ed25519()))
    files = cast("dict[str, Any]", handed[layer.FILES])
    hosted = {**files[layer.HOSTS], host: {**files[layer.HOSTS][host], layer.HOP_KEYS: [line]}}
    started: list[list[str]] = []

    async def start(self: object, argv: list[str], **given: object) -> Child:
        started.append(list(argv))
        if argv[0] == reach.SSH_AGENT:
            Path(argv[-1]).touch()
        return Child(None if argv[0] == reach.SSH_AGENT else 0)

    monkeypatch.setattr(job_main.Context, "start", start)
    keys = Keys(names.DEPLOY, host, vault)
    given = {**handed, layer.FILES: {**files, layer.HOSTS: hosted}}
    ctx, _ = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, keys, given)
    unkept = Keys(names.DEPLOY, host, vault, refused={store.HOP_KEY: "secret.unset"})
    refusing, _ = _ctx(tmp_path / "unkept", names.DEPLOY, {verbs.HOSTED: host}, unkept, given)
    bare, _ = _ctx(tmp_path / "bare", names.DEPLOY, {verbs.HOSTED: host}, keys, handed)

    async def body() -> tuple[list[str], list[Mapping[str, object]], hosts.HostFile]:
        opened = await opening.Fleet().opened(ctx, host, ())
        with opened.host as found:
            assert found.held is not None and found.held.hop is not None
            before = list(keys.asked)
            made = [await asyncio.to_thread(found.held.hop, "/tmp/cp") for _ in range(2)]
            unhopped, unkept = opening.UNHOPPED.format(code="secret.unset", host=host), opening.UNKEPT.format(host=host)
            for each, said in ((refusing, unhopped), (bare, unkept)):
                with pytest.raises(Refused, match=f"^{re.escape(said)}"):
                    await opening._hop(each, host, found.fields, "/tmp/cp")
            return before, made, found.fields

    before, (one, two), fields = asyncio.run(body())
    assert store.HOP_KEY not in before and keys.asked.count(store.HOP_KEY) == 1 and one is two, keys.asked
    agent = reach.hop_file(ctx.home, reach.HOP_AGENT, host)
    assert (one["host"], one["user"], one["port"]) == (fields.address, fields.jump or fields.ssh_user, fields.ssh_port)
    assert one["agent"] == agent and one["pinned"] is True
    assert Path(str(one["known_hosts"])).read_text().endswith(line + "\n")
    assert [argv[0] for argv in started] == [reach.SSH_AGENT, reach.SSH_ADD] and started[0][-1] == agent


def test_a_home_handed_nothing_reads_its_files_and_one_handed_reads_what_was_handed_in_their_place(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Card L58: at a computer (no paths.Handed) machines.yml, the managed SSH config and the settings files are read
    from the files as ever; a home handed reads the text and the layers handed in their place, and no file."""
    host, where, person = _host(), _where(), tmp_path / "person"
    environ = {**os.environ, "HOME": str(person)}
    (paths.fleet_dir(where) / machines.FILE).write_text(LISTED)
    (person / ".ssh").mkdir(parents=True)
    (person / ".ssh" / "agent-warehouse.conf").write_text(_alias("delta", host))
    assert where.handed is None and [each.name for each in machines.load(where, vms=())] == ["pi"]
    assert hosts.Layout(where, environ).origins(["delta", "echo"]) == {"delta": host}
    read = overrides.read(where, host)
    layers = overrides.read(where, None)
    nas = "nas:\n  address: 192.0.2.41\n  user: me\n"
    handed = dataclasses.replace(where, handed=paths.Handed(nas, "", _alias("echo", host), lambda name: layers))
    assert [each.name for each in machines.load(handed, vms=())] == ["nas"]
    assert hosts.Layout(handed, environ).origins(["delta", "echo"]) == {"echo": host}
    assert overrides.read(handed, host) is layers and overrides.read(where, host) == read
    unread = paths.Handed("", "machines.yml cannot be read", "", lambda name: layers)
    unlisted = dataclasses.replace(handed, handed=unread)
    with pytest.raises(machines.Refused, match="machines.yml cannot be read"):
        machines.load(unlisted, vms=())


def test_a_set_word_is_held_to_the_granted_secrets_first_and_its_value_is_the_run_s(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    ctx, _ = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, Keys(names.DEPLOY, host, vault), handed)
    with _opened(ctx, host, ("vm_cores=3",)).host as found:
        assert (found.values["vm_cores"].value, found.values["vm_cores"].layer) == (3, overrides.RUN)
    token = vault[secrets.entry("token", host=host)].reveal()
    with pytest.raises(fleet.Refused) as refused:
        _opened(ctx, host, (f"git_user_name={token}",))
    assert token not in str(refused.value) and "secret" in str(refused.value), refused.value


def test_a_deploy_that_reaches_no_vm_it_names_never_asks_the_vms_password(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L59 (the coordinator's ruling on item 6): vm_password, one fleet secret, is asked of the key holder only by
    a deploy that reaches VMs it names, whose configure's sudo and create's cloud-init take it, --check's reads of them
    among them (review 683's M2); a template's or aliases' stage never asks it, and its host holds none."""
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    password = secrets.entry("vm_password")
    cases = (
        ({}, True), ({"names": ["alpha"]}, True), ({"only": "provision"}, True), ({"only": "template"}, False),
        ({"only": deploy.ALIASES}, False), ({"check": True}, True), ({"check": True, "only": "template"}, False),
    )  # fmt: skip
    for n, (arguments, asks) in enumerate(cases):
        keys = Keys(names.DEPLOY, host, vault)
        ctx, _ = _ctx(tmp_path / str(n), names.DEPLOY, {verbs.HOSTED: host, **arguments}, keys, handed)
        with _opened(ctx, host).host as found:
            assert (password in keys.asked) == asks, arguments
            assert found.held is not None and (asks or found.password is None)


def test_the_key_holder_is_asked_from_a_worker_thread_its_refusals_read_as_the_engine_reads_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L59: the job's key holder as its run asks it (opening._held, fleet.opened.Held), from a worker thread: the
    keys of the VMs its grant names, one unfiled or not named left out and any other refusal fleet.Refused; a key
    filed, or Differs where it files another (Q6); an ask unanswered within HELD_SECONDS fleet.Refused and cancelled
    on the job's loop, never left to reach the key holder later (review 686's M-B); asked on the job's own loop,
    fleet.Refused, never a wait on itself."""
    from claude_vm.fleet.opened import Differs

    answers = {"a": "ssh-ed25519 AAAA", "b": "host.unfiled", "c": "grant.refused", "d": "store.sealed"}
    filed: list[tuple[str, str]] = []
    cancelled: list[str] = []

    class Ctx:
        async def known(self, host: str) -> str:
            answer = answers[host]
            if "." in answer:
                raise api.Refused(answer)
            return answer

        async def file(self, host: str, key: str) -> bool:
            if host == "x":
                raise api.Refused("host.differs")
            if host == "y":
                raise api.Refused("store.sealed")
            if host == "z":
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.append(host)
                    raise
            filed.append((host, key))
            return True

    async def run() -> None:
        held = opening._held(cast("Any", Ctx()), asyncio.get_running_loop())
        assert await asyncio.to_thread(held.keys, ["a", "b", "c", "a"]) == {"a": ("ssh-ed25519 AAAA",)}
        with pytest.raises(fleet.Refused, match="did not answer host.key for d \\(store.sealed\\)"):
            await asyncio.to_thread(held.keys, ["d"])
        assert await asyncio.to_thread(held.file, "a", "ssh-ed25519 AAAA") is True
        assert filed == [("a", "ssh-ed25519 AAAA")]
        with pytest.raises(Differs):
            await asyncio.to_thread(held.file, "x", "ssh-ed25519 BBBB")
        with pytest.raises(fleet.Refused, match="host.file for y"):
            await asyncio.to_thread(held.file, "y", "ssh-ed25519 BBBB")
        monkeypatch.setattr(opening, "HELD_SECONDS", 0.05)
        with pytest.raises(fleet.Refused, match="did not answer within 0.05 seconds"):
            await asyncio.to_thread(held.file, "z", "ssh-ed25519 BBBB")
        for _ in range(100):
            if cancelled:
                break
            await asyncio.sleep(0.01)
        assert cancelled == ["z"] and filed == [("a", "ssh-ed25519 AAAA")]
        with pytest.raises(fleet.Refused, match=opening.ON_LOOP):
            held.keys(["a"])

    asyncio.run(run())


def test_a_first_use_s_key_is_taken_back_through_the_key_holder_unless_its_login_succeeds_a_stop_among_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 686's M-A and M-B: a controller's job's route (routes.settle's Filing over production's opening._held of a
    key holder stand-in) files a first use's key and, unless the login made again succeeds, takes it back (host.unfile)
    where that login fails, the filing is refused (its load failed: P2) or a stop comes during the login (P1) or the
    filing, once the filing answered; never one filed before or Differs. A refused take-back is fleet.Refused saying
    the key stays filed; one asked outlives a cancel."""
    from test_aw_hostkeys import IDENTITY, ONE

    from claude_vm.fleet.opened import Differs

    scratch = tmp_path / "first"
    scratch.write_text(f"{IDENTITY} {ONE.text}\n")
    first = SimpleNamespace(first_use=True, known_hosts=scratch, identity=IDENTITY)
    file, back = ("host.file", IDENTITY), ("host.unfile", IDENTITY)

    class Route:
        def __init__(self, second: bool | None) -> None:
            self.second, self.taken, self.waiting = second, 0, asyncio.Event()

        async def take(self, target: object, alone: bool = False) -> SimpleNamespace:
            self.taken += 1
            if self.taken > 1 and self.second is None:
                self.waiting.set()
                await asyncio.Event().wait()
            return SimpleNamespace(ok=self.taken > 1 and bool(self.second), said="")

    class Ctx:
        def __init__(self, answer: str = "now", unfiles: bool = True) -> None:
            self.answer, self.unfiles, self.asked = answer, unfiles, list[tuple[str, str]]()
            self.filing, self.answering = asyncio.Event(), asyncio.Event()

        async def file(self, host: str, key: str) -> bool:
            self.asked.append(("host.file", host))
            self.filing.set()
            if self.answer == "late":
                await self.answering.wait()
            if "." in self.answer:
                raise api.Refused(self.answer)
            return self.answer != "before"

        async def unfile(self, host: str) -> bool:
            self.asked.append(("host.unfile", host))
            if not self.unfiles:
                raise api.Refused("internal")
            return True

    async def opened(ctx: Ctx, second: bool | None) -> tuple[routes.Filing, Route]:
        settled = Route(second)

        async def _settled(*_args: object) -> Route:
            return settled

        monkeypatch.setattr(routes, "_settled", _settled)
        held = opening._held(cast("Any", ctx), asyncio.get_running_loop())
        fields = dict(name="pve", host_flag="", fields=None, values={}, environ={}, home=None, proxmox=True)
        route = await routes.settle(cast("Any", None), cast("Any", SimpleNamespace(**fields, held=held)))
        assert isinstance(route, routes.Filing) and route.route is settled
        return route, settled

    async def run() -> None:
        for answer, second, asked, kept in (
            ("now", False, [file, back], []),
            ("now", True, [file], [IDENTITY]),
            ("before", False, [file], [IDENTITY]),
        ):
            ctx = Ctx(answer)
            route, _ = await opened(ctx, second)
            assert (await route.take(first)).ok is second
            assert (ctx.asked, route.filed) == (asked, kept), answer
        ctx = Ctx("host.differs")
        route, _ = await opened(ctx, False)
        with pytest.raises(Differs):
            await route.take(first)
        assert (ctx.asked, route.filed) == ([file], [])
        ctx = Ctx("agent.unloaded")
        route, _ = await opened(ctx, False)
        with pytest.raises(fleet.Refused, match=f"host.file for {IDENTITY} \\(agent.unloaded\\)$"):
            await route.take(first)
        assert (ctx.asked, route.filed) == ([file, back], [])
        ctx = Ctx(unfiles=False)
        route, _ = await opened(ctx, False)
        kept = f"host.unfile for {IDENTITY} \\(internal\\), so the host key {IDENTITY}'s first use took stays filed"
        with pytest.raises(fleet.Refused, match=kept):
            await route.take(first)
        assert (ctx.asked, route.filed) == ([file, back], [IDENTITY])
        ctx = Ctx()
        route, settled = await opened(ctx, None)
        stopped = asyncio.create_task(route.take(first))
        await settled.waiting.wait()
        stopped.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopped
        assert (ctx.asked, route.filed) == ([file, back], [])
        ctx = Ctx("late")
        route, _ = await opened(ctx, False)
        stopped = asyncio.create_task(route.take(first))
        await ctx.filing.wait()
        stopped.cancel()
        await asyncio.sleep(0.05)
        assert ctx.asked == [file] and not stopped.done()
        ctx.answering.set()
        with pytest.raises(asyncio.CancelledError):
            await stopped
        assert (ctx.asked, route.filed) == ([file, back], [])
        unfiled, asking, let = list[str](), asyncio.Event(), asyncio.Event()

        async def filed(identity: str, key: str) -> bool:
            return True

        async def unfile(identity: str) -> bool:
            asking.set()
            await let.wait()
            unfiled.append(identity)
            return True

        stopped = asyncio.create_task(routes.Filing(Route(False), filed, unfile).take(first))
        await asking.wait()
        stopped.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopped
        let.set()
        for _ in range(100):
            if unfiled:
                break
            await asyncio.sleep(0.01)
        assert unfiled == [IDENTITY]

    asyncio.run(run())


def test_worker_threads_ask_the_key_holder_at_once_through_the_real_client_and_each_is_answered_its_own() -> None:
    """Review 683's H1: the job's worker threads ask the key holder at once (a controller's VMs made side by side) over
    the job's one connection, through production's Context and Keys client; each ask is sent once the one before it
    is answered, each read its own answer, and the connection stays open for the next ask."""
    import json
    import shutil
    import tempfile

    from claude_vm.control.keys.client import Keys as Client

    read: list[dict[str, Any]] = []

    async def served(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            asked = json.loads(line)
            read.append(asked)
            await asyncio.sleep(0.05)
            params = asked["params"]
            result = {"key": f"ssh-ed25519 {params['host']}"} if asked["method"] == "host.key" else {"filed": True}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": result}).encode() + b"\n")
            await writer.drain()
        writer.close()

    short = Path(tempfile.mkdtemp(prefix="held", dir="/tmp"))

    async def run() -> list[object]:
        server = await asyncio.start_unix_server(served, str(short / "k.sock"))
        client = await Client.connect(short / "k.sock")
        try:
            ctx = job_main.Context(cast("Any", SimpleNamespace(granted=lambda: client)))
            held = opening._held(ctx, asyncio.get_running_loop())
            both = await asyncio.gather(
                asyncio.to_thread(held.keys, ["vm-a"]),
                asyncio.to_thread(held.file, "vm-b", "ssh-ed25519 B"),
                asyncio.to_thread(held.keys, ["vm-c"]),
            )
            after = await asyncio.to_thread(held.keys, ["vm-d"])
            return [*both, after]
        finally:
            await client.aclose()
            server.close()
            await server.wait_closed()

    try:
        answers = asyncio.run(run())
    finally:
        shutil.rmtree(short)
    assert answers == [
        {"vm-a": ("ssh-ed25519 vm-a",)},
        True,
        {"vm-c": ("ssh-ed25519 vm-c",)},
        {"vm-d": ("ssh-ed25519 vm-d",)},
    ]
    assert [asked["id"] for asked in read] == [1, 2, 3, 4]
    assert sorted(asked["params"]["host"] for asked in read) == ["vm-a", "vm-b", "vm-c", "vm-d"]


def test_the_map_holds_the_grant_s_rows_alone_and_a_refused_one_is_said_by_its_entry(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    for kind in (names.DESTROY, names.COLLECT_IMAGES):
        keys = Keys(kind, host, vault)
        ctx, _ = _ctx(tmp_path, kind, {verbs.HOSTED: host}, keys, handed)
        asked = asyncio.run(opening.vaulted(ctx, host))
        allowed = service.GRANTS[kind].get
        assert set(keys.asked) == {
            secrets.entry(row.name, host=host if row.scope == "host" else None)
            for row in secrets.ROWS
            if row.name in allowed
        }, keys.asked
        assert set(asked) == set(keys.asked) & set(vault)
    password = secrets.entry("vm_password")
    keys = Keys(names.DESTROY, host, vault, {password: "grant.refused"})
    ctx, _ = _ctx(tmp_path, names.DESTROY, {verbs.HOSTED: host}, keys, handed)
    with pytest.raises(fleet.Refused, match=f"the key holder gave the job no {password} \\(grant.refused\\)"):
        _opened(ctx, host)


MANAGED = {"env": {"ANTHROPIC_API_KEY": "sk-ant-" + "l59c" * 6}, "theme": "dark"}


def test_a_deploy_s_host_carries_the_claude_code_settings_the_key_holder_keeps_and_no_other_kind_asks_them(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L59c (review 630's M2): a deploy's host carries the fleet's claude_code_settings as the key holder keeps
    them (setting.get), as the fleet's file would set them, never the default in their place; none kept is the default;
    a refusal other than unset refuses the host by the setting's name; a string of a secret's shape in them is struck
    from the job's events; a kind that writes none (a destroy) never asks."""
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    kept = {**vault, "claude_code_settings": Secret(json.dumps(MANAGED))}
    found = []
    for given in (kept, vault):
        ctx, job = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, Keys(names.DEPLOY, host, given), handed)
        with _opened(ctx, host).host as opened:
            value = opened.values["claude_code_settings"]
            found.append((value.value, value.layer, [secret.reveal() for secret in job.events.secrets]))
    struck = MANAGED["env"]["ANTHROPIC_API_KEY"]
    assert found[0][:2] == (MANAGED, overrides.FLEET) and struck in found[0][2] and "dark" not in found[0][2]
    assert (dict(found[1][0]), found[1][1], struck in found[1][2]) == ({}, overrides.DEFAULT, False)
    keys = Keys(names.DEPLOY, host, kept, {"claude_code_settings": "store.sealed"})
    ctx, _ = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, keys, handed)
    with pytest.raises(fleet.Refused, match="the key holder gave the job no claude_code_settings \\(store.sealed\\)"):
        _opened(ctx, host)
    keys = Keys(names.DESTROY, host, kept)
    ctx, _ = _ctx(tmp_path, names.DESTROY, {verbs.HOSTED: host}, keys, handed)
    with _opened(ctx, host).host as opened:
        assert dict(opened.values["claude_code_settings"].value) == {} and keys.settings == []


def test_a_vm_making_kind_s_host_takes_the_fleet_key_s_public_line_from_the_key_holder_and_no_other_kind_asks_it(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L81: a deploy's host carries the fleet key's public line the key holder answers (key.public) in
    images.Opened.keys and fleet.Host.keys, which create's settings call puts in a new VM's first boot's keys; a destroy
    carries none and never asks; a refusal refuses the host naming the line and its code, before any connection (review
    711's L4); the Context takes an answer's key alone, no comment, and refuses one that is no key line. Card L84: a
    deploy's host carries the probe key's public line too (fleet.Host.reader), a destroy's none."""
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    keys = Keys(names.DEPLOY, host, vault)
    ctx, _ = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, keys, handed)
    opened = _opened(ctx, host)
    with opened.host as found:
        assert opened.keys == found.keys == (_lined(handed),) and keys.publics == 2 and found.reader == PROBE
    lined = _lined(handed)
    assert lined.startswith(f"{FLEET} agent-warehouse:fleet=") and lined.endswith(f":controller={CONTROLLER}"), lined
    keys = Keys(names.DESTROY, host, vault)
    ctx, _ = _ctx(tmp_path / "destroy", names.DESTROY, {verbs.HOSTED: host}, keys, handed)
    opened = _opened(ctx, host)
    with opened.host as found:
        assert opened.keys == found.keys == () and keys.publics == 0 and found.reader == ""
    keys = Keys(names.DEPLOY, host, vault, {store.FLEET_KEY: "store.sealed"})
    ctx, _ = _ctx(tmp_path / "sealed", names.DEPLOY, {verbs.HOSTED: host}, keys, handed)
    said = opening.UNGIVEN.format(entry=opening.PUBLIC, code="store.sealed", host=host)
    connected: list[object] = []
    connect = fleet_opened.connect

    def counted(*given: Any, **named: Any) -> Any:
        connected.append(given)
        return connect(*given, **named)

    monkeypatch.setattr(fleet_opened, "connect", counted)
    with pytest.raises(fleet.Refused, match=f"^{re.escape(said)}"):
        _opened(ctx, host)
    assert connected == []

    class Answering:
        def __init__(self, key: str) -> None:
            self.key = key

        async def ask(self, verb: str, given: Mapping[str, str]) -> dict[str, object]:
            return {"key": self.key, "version": 1}

    ctx, _ = _ctx(tmp_path / "answered", names.DEPLOY, {}, cast("Keys", Answering(f"{FLEET} a comment")), handed)
    assert asyncio.run(ctx.public()) == FLEET
    ctx, _ = _ctx(tmp_path / "unkeyed", names.DEPLOY, {}, cast("Keys", Answering("ssh-ed25519 not-base64")), handed)
    with pytest.raises(job_main.Refused, match="answered no public key"):
        asyncio.run(ctx.public())


def test_a_host_the_grant_does_not_name_or_the_service_did_not_hand_is_refused(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    keys = Keys(names.DEPLOY, host, vault)
    ctx, _ = _ctx(tmp_path, names.DEPLOY, {verbs.HOSTED: host}, keys, handed)
    with pytest.raises(fleet.Refused, match=f"nuc is not the host the job's grant names \\({host}\\)"):
        _opened(ctx, "nuc")
    assert keys.asked == []
    ctx, _ = _ctx(tmp_path, names.COLLECT_IMAGES, {}, Keys(names.COLLECT_IMAGES, host, vault), handed)
    with pytest.raises(images.Failed, match="nuc was not opened: nuc's host.yml was not handed to the job"):
        asyncio.run(opening.Fleet().hosts(ctx, "nuc"))
    for files in (None, {layer.RECORD: None, layer.HOSTS: {}}):
        unhanded = {**handed, layer.FILES: files}
        ctx, _ = _ctx(tmp_path / str(files is None), names.DEPLOY, {verbs.HOSTED: host}, keys, unhanded)
        with pytest.raises(fleet.Refused, match="handed the job no fleet's record"):
            _opened(ctx, host)


@pytest.mark.parametrize("kind", sorted(opening.hosted_plans()))
def test_a_hosted_kind_opens_the_host_its_plan_s_reached_names_as_its_grant_does(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    """Card L68b, found live at L43's sitting: a retire's keyed job, its place on a Proxmox host, was refused that host,
    "pve is not the host the job's grant names ()", since the job read its host only for Tailscale's kinds while the
    key holder's grant reads it by the kind's plan (keyed.PLAN's reached). Each kind whose grant is opened with its
    plan's hosts (Allowed.hosted) takes the host the same way: retire.keyed with a place on host opens host, through
    the real check, and refuses another; every such kind's hosts are its plan's reached's."""
    from claude_vm.control.service.signins import PLACE

    host, vault, handed = _host(), _vault(), _handed()
    hosted = {each for each, allowed in service.GRANTS.items() if allowed.hosted}
    assert set(opening.hosted_plans()) == hosted
    settings = json.dumps({"hosts": {host: {}, "far": {}}})
    arguments = {status_read.SETTINGS: settings} if kind == names.READ_STATUS else {PLACE: {"host": host}}
    plan = opening.hosted_plans()[kind]
    assert plan.reached is not None and host in plan.reached({"arguments": arguments})
    ctx, _ = _ctx(tmp_path, kind, arguments, Keys(kind, host, vault), handed)
    assert opening._target(ctx) == plan.reached({"arguments": arguments})
    if kind != names.RETIRE_KEYED:
        return
    _unvaulted(monkeypatch)
    with _opened(ctx, host).host as found:
        assert found.name == host
    with pytest.raises(fleet.Refused, match=f"^nuc is not the host the job's grant names \\({host}\\)"):
        _opened(ctx, "nuc")


def test_a_deploy_job_s_template_stage_judges_the_pool_s_mark_before_the_template_is_read_or_built(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L79's reviews 702 (H1) and 705 (L2, L3): production's deploy job with --only template, which walks to
    template.ensure with no requested, judges the pool's mark first (fleet.marked, by the own ID the service hands), a
    repair of the template handed: another control VM's mark, a mark of none and no mark each refuse it in the mark's
    words, the template neither read nor built, and a bare deploy under another control VM's mark reads it not and says
    no repair line; the hand-over's mark lets --only template on to ensure."""
    host, vault, handed = _host(), _vault(), _handed()
    _unvaulted(monkeypatch)
    reached: list[str] = []

    def judged(*given: object, **named: object) -> None:
        raise AssertionError("the template was read before the mark was judged")

    async def ensure(ctx: object, opened: Any, *given: object, **named: object) -> None:
        reached.append(opened.name)

    monkeypatch.setattr(template, "judged", judged)
    monkeypatch.setattr(template, "ensure", ensure)
    found = record.read(_where())
    assert found is not None
    other = "0be70000-0000-4000-8000-0000000000be"
    refused = (
        (mark.Mark(found.fleet, other).line, "which holds the pool: change the fleet at that control VM"),
        (mark.Mark(found.fleet, mark.NONE).line, "names no control VM: the hand-over to it"),
        ("", "the pool's comment carries no mark of a fleet"),
    )
    asked: list[str] = []
    waits = attention.line("todo", "The base template on the host waits for a computer.", REPAIR)
    repairs = {verbs.REPAIRS: [waits]}
    for n, (comment, words) in enumerate(refused):
        _pve(fake.base, "PUT", "pools", poolid=ENGINE_POOL, comment=comment)
        end, said = _deployed(tmp_path / str(n), host, vault, handed, said=asked, inputs=repairs, only="template")
        assert end == "failed" and any(words in line for line in said) and reached == [], (words, said)
    mark_pool(fake.base, found.fleet, controller=other)
    end, said = _deployed(tmp_path / "bare", host, vault, handed, "alpha", said=asked, inputs=repairs)
    assert end == "failed" and any(refused[0][1] in line for line in said) and reached == [], said
    assert str(waits["text"]) not in said and REPAIR not in said, said
    handed_over_at(fake.base)
    end, said = _deployed(tmp_path / "own", host, vault, handed, said=asked, only="template")
    assert end == "succeeded" and reached == [host], said


def test_an_image_build_at_a_controller_opens_its_host_and_judges_its_template_against_the_fake(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, vault, handed = _host(), _vault(), _handed()
    given = cast("dict[str, Any]", handed[layer.INPUT])
    given[layer.FLEET] = {**given[layer.FLEET], golden.SETTING: False}
    _unvaulted(monkeypatch)
    keys = Keys(names.BUILD_IMAGES, host, vault)
    ctx, job = _ctx(tmp_path, names.BUILD_IMAGES, {images.HOST: host}, keys, handed)
    assert asyncio.run(images.Build(hosts=opening.Fleet().hosts)(ctx)) == images.SUCCEEDED, job.events.said
    assert keys.asked == [secrets.entry("token", host=host)] and len(job.runs) == 1 and keys.publics == 1
    said = [event["text"] for event in job.events.said]
    assert images.OFF in said or any("template" in str(text) for text in said), said
    ctx, _ = _ctx(tmp_path / "collect", names.COLLECT_IMAGES, {}, Keys(names.COLLECT_IMAGES, host, vault), handed)
    collected = asyncio.run(opening.Fleet().hosts(ctx, None))
    assert [cast("images.Opened", each).host.name for each in collected] == [host]
    for each in collected:
        cast("images.Opened", each).host.close()


def test_a_host_a_collection_cannot_open_is_its_own_line_and_one_that_raises_closes_those_opened(
    fake: Fake,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 661's M2: a collection opens every host the service handed; one it cannot open (its files unread, here)
    is that host's line, the others collected and the job failed at its end (§16.11); an opening that raises closes
    the hosts already opened."""
    host, vault, handed = _host(), _vault(), _handed()
    files = cast("dict[str, Any]", handed[layer.FILES])
    handed = {**handed, layer.FILES: {**files, layer.HOSTS: {**files[layer.HOSTS], "zz": None}}}
    _unvaulted(monkeypatch)
    worked: list[str] = []

    async def collected(ctx: object, each: images.Opened) -> bool:
        worked.append(each.host.name)
        return True

    monkeypatch.setattr(images, "collected", collected)
    ctx, job = _ctx(tmp_path, names.COLLECT_IMAGES, {}, Keys(names.COLLECT_IMAGES, host, vault), handed)
    assert asyncio.run(images.Collect(hosts=opening.Fleet().hosts)(ctx)) == images.FAILED
    assert worked == [host]
    said = [(event["machine"], event["text"]) for event in job.events.said]
    unread = opening.UNREAD.format(host="zz")
    assert ("zz", images.UNTENDED.format(why=f"zz was not opened: {unread}.")) in said, said
    closed: list[str] = []
    monkeypatch.setattr(fleet.Host, "close", lambda self: closed.append(self.name))

    class Raising(opening.Fleet):
        async def opened(self, ctx: job_main.Context, host: str, words: Any) -> images.Opened:
            if host == "zz":
                raise OSError("the job's home is full")
            return await super().opened(ctx, host, words)

    ctx, _ = _ctx(tmp_path / "raising", names.COLLECT_IMAGES, {}, Keys(names.COLLECT_IMAGES, host, vault), handed)
    with pytest.raises(OSError, match="home is full"):
        asyncio.run(Raising().hosts(ctx, None))
    assert closed == [host]
