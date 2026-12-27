"""The base template compared with its settings in plain code: lib/claude_vm/engine/template.py, which reads, and
lib/claude_vm/pve/template.py, which judges what was read (card E11, §16.4 and §16.5).

What a build makes is wanted(settings), 2.x's role's proxmox_template_wanted as a function: the same fields, the build's
options' rows and their defaults, held equal here, and BUILD beside it. compare reads the template through the API with
the engine's token and says what it found, by the judgement status calls too (card G16): given what status's own reads
give, with the record's fields as pve/record.py's plain parse gives them, it says what compare says, a template's record
that names no UUID and a copy of another's refused among them, and it imports nothing of the engine and not the client.

Against the fake Proxmox (tests/molecule/fake_pve_api.py), the engine's token held to its table of privileges, with
VM.Audit on /vms as init grants it under proxmox_audit_scope: node, or without it, under pool: each outcome; the fake's
own template, with this engine's record, is as this version builds it (tests/unit/test_filters.py's case on the fake's
template, carried); each difference is said with what it has and what is wanted, and the image's digest is never
compared; under proxmox_template_rebuild: false a difference is said with the deploy --only template line, and the
template is cloned from as it is, as today. Each refusal of 2.x's role's scenario (its side_effect.yml) that a
comparison makes: an ID another node holds, an ID that holds a VM no build marked as its own, a finished template of
another name, a template with no record of the build; and the engine's own beside them: a container, a guest outside the
pool, a record of another kind, one that cannot be read, a copy of another VM's, and a template's record that names no
UUID, which only a VM's first form may (a person's template with such a block pasted into its notes, and the record a
build would write before it knew the template's UUID, which it cannot make). Each leaves the template as it was. The
scenario's other refusals - a custom image with no checksum, an image of another family, a template a linked clone uses
- are the build's (card E12). Under pool an ID outside the pool reads unseen, never missing. A template of the person's
own, which proxmox_template_custom names, is only read and held to what a clone needs. A VM a build of this engine's
made at the ID and was cut short before it ended, marked by the build's record naming its own UUID and its run's job, is
told from every other VM there, in process and through the fake, by the judgement status calls too (card L18g).

The invariant with a test of its own: compare sends nothing but GETs.

build builds the base template over root SSH (card E12) on a stand-in Proxmox host of tests/unit/aw_machine.py's,
reached as root through the stand-in ssh: its qm, virt-customize and virt-cat the role's scenario's fakes, its pvesh
reading qm's state as the API would give it, its dpkg-query and apt-get the test's, its curl, sha256sum and coreutils
the system's (on macOS, GNU's mv -T and stat --format stand-ins of the test's); the image served by
tests/molecule/fake_downloads.py over HTTP for the host's curl, and its checksum list and its signature, by a key of the
test's, by another over TLS for this computer. The first build runs 2.x's steps in their order, as its role's scenario
(its verify.yml) held them, and records the image file and the template in host.yml's made; a second run reads and
changes nothing; a list that does not verify, or names no image, fetches nothing on the host; an image whose digest
differs is removed and both digests said; each command is pve/commands.py's, nothing on its standard input, under the
host's template section, with no ciupgrade; only the image tool's packages this run installed are recorded, one held is
there, and one half configured or unread stops the build; a link at the download's name, the copy's or the image's is
never written through, and an image directory another account could write in stops the build; a difference is rebuilt at
the same ID, and kept under proxmox_template_rebuild: false; a template a linked clone uses is said with the way on; a
template with no record of the build, a guest outside the pool and a template that changed after it was judged - out of
the pool, its record stripped, renamed, another guest - are never removed; an image outside the Debian family, a custom
image with no checksum of its own and a template of the person's own build nothing; every value a command takes is
held to its form; and a build that fails or is stopped after qm create removes the VM it made, while one whose VM could
not be removed leaves it to the run again, which refuses it while that run still runs and once it has ended removes it
and builds (card L18g).

ensure is deploy's template stage (card E13), and `aw deploy --only template` reaches it through G3's handler, against a
whole fleet folder and the fake, standard input /dev/null and a refusing ssh first on PATH. The invariants with tests of
their own: a run with no terminal that finds the template missing, or differing under proxmox_template_rebuild: true,
and root SSH refusing, refuses before anything is created - the report's sentence, exit 1, the fake sent no write, root
SSH asked once, in batch mode, to run nothing, the sentence the run's NEXT STEPS line, the fleet's lock held
exclusively; and no run clones from a template that differs, since ensure returns only a usable template or raises. The
same template, and a difference kept under rebuild false, are said and left, root SSH never asked; this engine's
template with no cloud-init drive is never called the same; a VM at the ID that no build marked as its own is handed on
as the run's line, never built over; any other --only value still refused by G3's sentence. In process, on the stand-in
host: with root SSH answering, a run with no terminal builds, after one connection that runs nothing; at a terminal with
root SSH refused, the sentence says what would give a standing way, and nothing is read or run on the host.

build_by_api builds it through the API with no root on the host (card E16, the add-on's, on base-next), against the
fake held to the engine's table with init's grants and the seed route's: the calls in their order, the files looked for
first, and the template compare finds the same as its settings would build it, so equal to E12's in every judged field,
status's judgement agreeing; a second build sends nothing, and a difference is not rebuilt; an image held to another
digest, fetched or uploaded, makes nothing; a build VM that never powers itself off before the deadline, or whose agent
never answered, is removed and said, never converted; and review 472's exits: a cut removes the build VM at once, a
create or a conversion whose end was not seen says what is at the ID, an agent that answers briefly is caught and a
dropped read is not yet; a cut build's VM a run left at the ID is refused on the route with the way on, nothing sent.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import imports_of, run_aw
from aw_machine import SYSTEM_PATH, Machine, filed, machine, ssh_stand_in, target
from fleet_fixture import HOST, STORAGE, Template, pinned, refusing_ssh, whole_fleet, with_port
from harness import (
    ENGINE_POOL,
    FAKES,
    _executable,
    _json_lines,
    _lines,
    _pve,
    _pve_requests,
    _start,
    _stop,
    engine_grant,
    engine_token,
    fake_fleet,
)
from pki import proxmox_pki
from signing import Signer

from claude_vm import proxmox
from claude_vm.engine import template
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, overrides, paths, registry
from claude_vm.pve import answers, commands, ownership, pin, privileges
from claude_vm.pve import record as block
from claude_vm.pve import template as judging
from claude_vm.pve.client import Proxmox, Token
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.schema.words import EXITS, Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.vendors import transport
from claude_vm.vendors.transport import Unreachable

REPO = Path(__file__).resolve().parents[2]
# The module's certificate authority, which signs the fake's certificate, the image vendor's key of the build's tests,
# and the folder of the fleet whole_fleet copies: cheap enough to make again on each worker (tests/unit/conftest.py).
EACH_WORKER = {"pki", "signer", "worker_fleet"}
# The fake's template (tests/molecule/fake_pve_api.py's VMS), as the settings' defaults name it.
TEMPLATE = 9000
NAME = "ubuntu-24.04-cloudinit"
IMAGE = "https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img"
DIGEST = "3f9a0c1e7b2d4a58" * 4
# An ID no guest of the fake has.
FREE = 9400
# Another image, Ubuntu's server image of the same release.
SERVER = IMAGE.replace("/minimal/", "/server/")


def _settings(**changes: object) -> dict[str, object]:
    """Every row's value for a run against the host lab, as fleet/overrides.py resolves them in this test's own home
    (the settings' defaults: proxmox_template_vmid 9000, proxmox_node pve and the rest), with changes over them: the
    host's settings this file's fleet is read with, the route to its VMs pinned direct first, as every fleet a test
    makes pins it (fleet_fixture.pinned). A default worked out from rows the changes give is worked out again from them,
    as the overrides work it out from a value given."""
    pinned("lab")
    resolved = overrides.resolve(paths.home(REPO), "lab")
    settings = {**{name: found.value for name, found in resolved.items()}, **changes}
    for row in registry.rows():
        given = inspect.signature(row.default).parameters if callable(row.default) else {}
        if row.name not in changes and given and set(given) & set(changes) and set(given) <= set(settings):
            settings[row.name] = row.default(**{name: settings[name] for name in given})
    return settings


def _default(name: str) -> object:
    return registry.plain(registry.row(name).default)


# --------------------------------------------------------------------------------- what a build makes ----


def test_wanted_has_today_s_fields_and_is_the_rows_under_their_defaults(home) -> None:
    settings = _settings()
    made = template.wanted(settings)
    assert tuple(made) == proxmox.TEMPLATE_FIELDS
    assert made == {
        "cpu": _default("proxmox_template_cpu_type"),
        "ostype": _default("proxmox_template_ostype"),
        "bridge": settings["proxmox_bridge"],
        "storage": settings["proxmox_storage"],
        "scsihw": "virtio-scsi-pci",
        "agent": "1",
        "serial0": "socket",
        "vga": "serial0",
        "build": str(template.BUILD),
        "image": _default("proxmox_template_image_url"),
        "packages": ",".join(_default("proxmox_template_customize_packages")),
    }


def test_the_build_s_options_are_rows_and_their_defaults_the_rows_own() -> None:
    for name, value in template.OPTIONS.items():
        assert _default(name) == registry.plain(value), name
    # The template's bridge and storage are the shared rows' at the time of use, unless their own rows name others: an
    # empty default, never one worked out once, which init's settling of the shared row would leave behind.
    for option, row in judging.FROM_ROWS.items():
        assert registry.row(option).default == ""
        assert judging.option({row: "vmbr7", option: ""}, option) == judging.option({row: "vmbr7"}, option) == "vmbr7"
        assert judging.option({row: "vmbr7", option: "vmbr9"}, option) == "vmbr9"
    assert set(template.OPTIONS) & set(judging.FROM_ROWS) == set()
    assert template.UBUNTU_LIST.pattern == registry.UBUNTU_LIST


def test_wanted_reads_the_rows_and_a_role_s_option_where_the_settings_give_one(home) -> None:
    assert template.wanted(_settings(proxmox_bridge="vmbr7", proxmox_storage="tank"))["bridge"] == "vmbr7"
    assert template.wanted(_settings(proxmox_storage="tank"))["storage"] == "tank"
    given = template.wanted(
        _settings(
            proxmox_bridge="vmbr7",
            proxmox_template_bridge="vmbr9",
            proxmox_template_cpu_type="x86-64-v3",
            proxmox_template_image_url=SERVER,
            proxmox_template_customize_packages=["qemu-guest-agent", "vim"],
        )
    )
    assert (given["bridge"], given["cpu"], given["packages"]) == ("vmbr9", "x86-64-v3", "qemu-guest-agent,vim")
    assert given["image"] == SERVER
    # No packages without the guest agent, which is what puts them there.
    assert template.wanted(_settings(proxmox_template_install_guest_agent=False))["packages"] == ""
    with pytest.raises(TypeError):
        template.wanted(_settings(proxmox_template_customize_packages="qemu-guest-agent"))


def test_the_build_is_a_whole_number_a_template_s_record_holds() -> None:
    assert isinstance(template.BUILD, int) and not isinstance(template.BUILD, bool) and template.BUILD >= 1
    made = Record(kind="template", uuid="9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3", build=template.BUILD)
    assert Record.of(block.parse(block.render("", made.fields()))).build == template.BUILD


# ------------------------------------------------------------------------------ what a person reads ----


def _compared(outcome: str, **more: object) -> template.Compared:
    """A judgement's outcome, a cut build's said with its run's job unless more names one."""
    given = {"job": CUT_JOB, **more} if outcome == judging.CUT else more
    return template.Compared(outcome, NAME, TEMPLATE, "pve", ENGINE_POOL, **given)


def test_each_outcome_is_said_in_one_sentence() -> None:
    line = Line("deploy", {"only": "template"}, host_flag="")
    assert "is not on the host" in _compared(template.MISSING).said()
    assert "as its settings would build it" in _compared(template.SAME).said()
    differs = _compared(template.DIFFERENT, differences=("bridge vmbr1 → vmbr0", "cpu kvm64 → host"), line=line)
    assert differs.said() == (
        'The base template "ubuntu-24.04-cloudinit" (9000) differs from its settings: bridge vmbr1 → vmbr0; cpu kvm64 '
        "→ host."
    )
    kept = dataclasses.replace(differs, rebuild=False)
    assert kept.said().endswith(
        "It is kept as it is, since proxmox_template_rebuild is false: with it true, aw deploy --only template "
        "rebuilds it."
    )
    other_host = dataclasses.replace(kept, line=Line("deploy", {"only": "template"}, host_flag="lab2"))
    assert "aw deploy --only template --host lab2 rebuilds it" in other_host.said()
    # What Proxmox or a record gave is never read as a field of the sentence.
    braces = dataclasses.replace(kept, differences=("image https://x.invalid/{line}.img → https://y.invalid/a.img",))
    assert "{line}.img" in braces.said()
    assert "(proxmox_audit_scope: pool)" in _compared(template.UNSEEN).said()
    # A person's own template the token may not read is granted it by init, on its own path (card E1): never moved into
    # the pool, whose role would reach it.
    granting = "grants the token VM.Audit and VM.Clone on that template alone, which stays out of the pool."
    unseen = _compared(template.UNSEEN, custom=True, line=Line("init", {}, host_flag=""))
    assert unseen.said().endswith(f"(proxmox_audit_scope: pool): aw init {granting}")
    assert "in the pool, where" not in unseen.said()
    elsewhere = dataclasses.replace(unseen, line=Line("init", {}, host_flag="lab2"))
    assert elsewhere.said().endswith(f"aw init --host lab2 {granting}")
    for line in (None, Line("deploy", {"only": "template"}, host_flag="")):
        with pytest.raises(ValueError, match="said with the init line"):
            _compared(template.UNSEEN, custom=True, line=line)
    assert _compared(template.REFUSED, why=("Why.",)).said() == "Why."
    assert "only read and cloned" in _compared(template.CUSTOM, custom=True).said()
    lacking = _compared(template.CUSTOM, custom=True, why=("it has no net0", "its guest agent is off"))
    assert "cannot be cloned: it has no net0; its guest agent is off" in lacking.said()
    with pytest.raises(ValueError):
        _compared("rebuilt")
    cut = _compared(judging.CUT)
    assert cut.said() == (
        f'ID 9000 holds the VM a build of the base template "ubuntu-24.04-cloudinit" left when it was cut short (job '
        f"{CUT_JOB}): a build over root SSH removes it first, where that run has ended."
    )
    assert not cut.usable and not cut.refused and judging.CUT in judging.BUILT_FOR
    for outcome, job in ((judging.CUT, ""), (template.REFUSED, CUT_JOB)):
        with pytest.raises(ValueError, match="job of the run that left it"):
            _compared(outcome, job=job)


def test_only_the_same_template_a_kept_difference_or_a_person_s_lacking_nothing_is_cloned_and_refusals_told() -> None:
    usable = {outcome for outcome in template.OUTCOMES if _compared(outcome).usable}
    assert usable == {template.SAME, template.CUSTOM}
    assert not _compared(template.CUSTOM, why=("it has no net0",)).usable
    # A difference kept under proxmox_template_rebuild: false is cloned from as it is, as today's deploy does.
    assert _compared(template.DIFFERENT, rebuild=False).usable
    assert not _compared(template.DIFFERENT, rebuild=False).refused
    refused = {outcome for outcome in template.OUTCOMES if _compared(outcome, why=("x",)).refused}
    assert refused == {template.REFUSED, template.CUSTOM}
    assert not any(_compared(outcome).refused for outcome in template.OUTCOMES if outcome != template.REFUSED)


# --------------------------------------------------------------------------- against the fake Proxmox ----


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@dataclasses.dataclass
class Fleet:
    """The fake at base, its state in directory, the engine's token, and the certificates it serves (pki)."""

    base: str
    directory: Path
    token: Token
    pki: dict

    def compare(self, settings: dict[str, object], host_flag: str = "") -> template.Compared:
        with Proxmox(self.base, pin.kept(self.pki["ca"]), self.token) as client:
            found = template.compare(client, settings, pool=ENGINE_POOL, host_flag=host_flag)
        assert self.methods() <= {"GET"}, "compare sent something but a GET"
        return found

    def judged(self, settings: dict[str, object]) -> template.Compared:
        """What status says (card G16), which may not import the engine: pve/template.py's judgement alone, given the
        listing and the template's configuration as read (status makes the same answers from its reads by the client,
        by pve/answers.py's parsers) and the record's fields as pve/record.py's plain parse gives them, as they are:
        never engine/record.py's read, and nothing checked of them first."""
        base = judging.Base.of(settings, pool=ENGINE_POOL, host_flag="")
        with Proxmox(self.base, pin.kept(self.pki["ca"]), self.token) as client:
            listing, config = client.resources("vm"), client.config("pve", base.template_id)
        fields = block.parse(config.description)
        return judging.judge(base, judging.at(listing, base.template_id), config, fields, judging.wanted(settings))

    def methods(self) -> set[str]:
        """The methods of every request the engine's client sent the fake."""
        return {entry["method"] for entry in self.sent()}

    def sent(self) -> list[dict]:
        return [entry for entry in _pve_requests(self.directory) if entry["agent"] == pin.USER_AGENT]

    def config(self, guest: int = TEMPLATE) -> dict:
        """A guest's configuration, as today's token reads it."""
        return _pve(self.base, "GET", f"nodes/pve/qemu/{guest}/config")["data"]

    def identity(self, guest: int = TEMPLATE) -> str:
        return proxmox.smbios_uuid(self.config(guest))

    def plant(self, guest: int = TEMPLATE, **config: object) -> None:
        """A guest's configuration changed as a person changes it in Proxmox's page."""
        _pve(self.base, "PUT", f"nodes/pve/qemu/{guest}/config", **config)

    def member(self, *guests: int) -> None:
        _pve(self.base, "PUT", "pools", poolid=ENGINE_POOL, vms=",".join(str(guest) for guest in guests))

    def built(self, guest: int = TEMPLATE, **changes: object) -> Record:
        """The template at guest given this engine's record, as its build writes it, beside the notes it had, and made a
        member of the pool: the record."""
        made = Record(
            kind="template",
            uuid=self.identity(guest),
            build=template.BUILD,
            image=DIGEST,
            image_url=IMAGE,
            packages=("qemu-guest-agent",),
        )
        made = dataclasses.replace(made, **changes)
        self.plant(guest, description=block.render(self.config(guest).get("description", ""), made.fields()))
        self.member(guest)
        return made

    def made_template(self, guest: int, name: str) -> None:
        """A template of the person's own at guest, a clone of the fake's template converted, in no pool."""
        _pve(self.base, "POST", f"nodes/pve/qemu/{TEMPLATE}/clone", newid=guest, name=name)
        _pve(self.base, "POST", f"nodes/pve/qemu/{guest}/template")


def _fleet(directory: Path, pki: dict, scope: str):
    """The fake with the engine's token held to its table, granted VM.Audit on /vms where scope is node."""
    certificate = (pki["cert"], pki["key"])
    for base in fake_fleet(directory, engine=True, certificate=certificate, enforce=True):
        if scope == "node":
            engine_grant(base, "/vms", "VM.Audit")
        token_id, secret = engine_token(directory)
        yield Fleet(base, directory, Token(token_id, Secret(secret)), pki)


@pytest.fixture
def fleet(tmp_path, pki):
    """The fake, the token reading every guest of the node: proxmox_audit_scope: node, the default."""
    yield from _fleet(tmp_path, pki, "node")


@pytest.fixture
def pooled(tmp_path, pki):
    """The fake, the token reading its pool's guests alone: proxmox_audit_scope: pool."""
    yield from _fleet(tmp_path, pki, "pool")


def test_the_fake_s_template_with_this_engine_s_record_is_as_this_version_builds_it(fleet, home) -> None:
    # Carried from tests/unit/test_filters.py: the fake's template is what a build makes by default, so a scenario's
    # deploy finds nothing to rebuild once its template carries the engine's record.
    fleet.built()
    found = fleet.compare(_settings())
    assert (found.outcome, found.differences, found.why) == (template.SAME, (), ())
    assert (found.name, found.template_id, found.node, found.pool) == (NAME, TEMPLATE, "pve", ENGINE_POOL)
    assert found.usable and not found.refused


@pytest.mark.parametrize(
    ("settings", "planted", "recorded", "said"),
    [
        ({"proxmox_bridge": "vmbr1"}, {}, {}, "bridge vmbr0 → vmbr1"),
        ({}, {"net0": "virtio=BC:24:11:00:23:28,bridge=vmbr1"}, {}, "bridge vmbr1 → vmbr0"),
        ({}, {"cpu": "x86-64-v2-AES"}, {}, "cpu x86-64-v2-AES → host"),
        ({}, {"scsi0": "nfs-vms:9000/base-9000-disk-0.qcow2,size=3584M"}, {}, "storage nfs-vms → local-lvm"),
        ({}, {"vga": "std"}, {}, "vga std → serial0"),
        ({}, {"agent": "0"}, {}, "agent 0 → 1"),
        ({}, {}, {"build": 2}, "build 2 → 1"),
        ({}, {}, {"build": None}, "build unset → 1"),
        ({}, {}, {"packages": ()}, "packages unset → qemu-guest-agent"),
        ({"proxmox_template_install_guest_agent": False}, {}, {}, "packages qemu-guest-agent → unset"),
        ({}, {}, {"image_url": SERVER}, f"image {SERVER} → {IMAGE}"),
    ],
)
def test_each_difference_is_said_with_what_it_has_and_what_is_wanted(
    fleet, home, settings: dict, planted: dict, recorded: dict, said: str
) -> None:
    if planted:
        fleet.plant(**planted)
    fleet.built(**recorded)
    found = fleet.compare(_settings(**settings))
    assert found.outcome == template.DIFFERENT and found.rebuild
    (difference,) = found.differences
    assert difference.startswith(said), difference
    assert difference in found.said() and not found.usable and not found.refused


def test_the_image_s_digest_is_kept_but_never_compared(fleet, home) -> None:
    fleet.built(image="0" * 64)
    assert fleet.compare(_settings()).outcome == template.SAME


def test_a_difference_under_rebuild_false_is_only_said_with_the_line_that_rebuilds_it(fleet, home) -> None:
    fleet.built()
    before = fleet.config()
    found = fleet.compare(_settings(proxmox_bridge="vmbr2", proxmox_template_rebuild=False), host_flag="lab2")
    assert (found.outcome, found.rebuild, found.differences) == (template.DIFFERENT, False, ("bridge vmbr0 → vmbr2",))
    assert found.line == Line("deploy", {"only": "template"}, host_flag="lab2")
    assert "kept as it is" in found.said() and "aw deploy --only template --host lab2 rebuilds it" in found.said()
    assert fleet.config() == before


def test_a_difference_kept_under_rebuild_false_is_cloned_from_as_it_is_as_today(fleet, home) -> None:
    # Today's deploy keeps such a template and clones every new VM from it; the setting's own words say it is kept.
    fleet.built()
    kept = fleet.compare(_settings(proxmox_bridge="vmbr2", proxmox_template_rebuild=False))
    assert (kept.outcome, kept.rebuild, kept.usable, kept.refused) == (template.DIFFERENT, False, True, False)
    rebuilt = fleet.compare(_settings(proxmox_bridge="vmbr2"))
    assert (rebuilt.outcome, rebuilt.rebuild) == (template.DIFFERENT, True)
    assert not rebuilt.usable and not rebuilt.refused


def test_missing_is_said_where_the_token_may_read_the_id(fleet, home) -> None:
    found = fleet.compare(_settings(proxmox_template_vmid=FREE))
    assert (found.outcome, found.template_id) == (template.MISSING, FREE)
    assert "no guest has its ID, 9400" in found.said()
    assert any(entry["path"].endswith("/access/permissions") for entry in fleet.sent())


def test_under_pool_an_id_outside_the_pool_is_unseen_never_missing(pooled, home) -> None:
    # Nothing at the ID, and the fake's template at its ID outside the pool: the token sees neither.
    assert pooled.compare(_settings(proxmox_template_vmid=FREE)).outcome == template.UNSEEN
    found = pooled.compare(_settings())
    assert (found.outcome, found.template_id) == (template.UNSEEN, TEMPLATE)
    assert "a build asks the host over root SSH first" in found.said()
    # Its own template, a member of the pool, the token reads as under node.
    pooled.built()
    assert pooled.compare(_settings()).outcome == template.SAME


def _refused(fleet: Fleet, settings: dict[str, object], *said: str, guest: int | None = TEMPLATE) -> template.Compared:
    """compare under settings, refused with a sentence that says each of said, and the guest left as it was where one
    is named: a guest the fake keeps under the node pve as a VM."""
    before = fleet.config(guest) if guest is not None else None
    found = fleet.compare(settings)
    assert found.outcome == template.REFUSED and found.refused and not found.usable, found
    (why,) = found.why
    for each in said:
        assert each in why, why
    assert found.said() == why
    if before is not None:
        assert fleet.config(guest) == before
    return found


def test_an_id_a_guest_outside_the_pool_holds_is_refused_and_left(fleet, home) -> None:
    # The fake's template as it is, in no pool: a template of someone's.
    _refused(fleet, _settings(), 'ID 9000 holds a template named "ubuntu-24.04-cloudinit"', "no member of the pool")
    # A guest on the node that is down, which the listing names without its name: side_effect.yml's ID another node
    # holds.
    _refused(fleet, _settings(proxmox_template_vmid=8000), "ID 8000 holds a guest", "aw-fleet", guest=None)


def test_an_id_a_container_holds_is_refused(fleet, home) -> None:
    _refused(fleet, _settings(proxmox_template_vmid=9003), "ID 9003 holds a container", guest=None)


def test_the_engine_s_template_on_another_node_is_refused_with_the_node_to_set(fleet, home) -> None:
    fleet.built()
    _pve(fleet.base, "PUT", "fake/vm-node", vmid=TEMPLATE, node="pve3")
    found = fleet.compare(_settings())
    assert found.outcome == template.REFUSED
    assert "is on node pve3, but proxmox_node is pve" in found.said() and "set proxmox_node to pve3" in found.said()


def test_an_id_that_holds_a_vm_no_build_marked_is_refused(fleet, home) -> None:
    # alpha, in the pool, is no template, and its record is a VM's: no build marked it as its own (card L18g).
    fleet.member(9010)
    _refused(fleet, _settings(proxmox_template_vmid=9010), "ID 9010 holds a VM", "qm destroy 9010", guest=9010)


def test_a_finished_template_of_another_name_is_refused(fleet, home) -> None:
    fleet.built()
    _refused(
        fleet,
        _settings(proxmox_template_name="other-template"),
        'holds a template named "ubuntu-24.04-cloudinit", not the finished template "other-template"',
    )


@pytest.mark.parametrize("rebuild", [True, False])
def test_a_template_with_no_record_of_this_engine_s_build_is_refused_and_never_rebuilt(fleet, home, rebuild) -> None:
    # The fake's template, made a member, with today's record line alone: a person's text to this engine. Refused
    # whatever proxmox_template_rebuild says: a VM of this engine's never stands on a template it may not rebuild.
    fleet.member(TEMPLATE)
    _refused(
        fleet,
        _settings(proxmox_template_rebuild=rebuild),
        "keeps no record of this engine's build",
        "never rebuilt",
        "proxmox_template_custom",
    )


def test_a_record_of_another_kind_is_refused(fleet, home) -> None:
    fleet.built(kind="golden")
    _refused(fleet, _settings(), "holds the record of a golden of this engine's")


def test_a_copy_of_another_vm_s_record_is_refused(fleet, home) -> None:
    # As a clone made without a description of its own carries its source's: beta's UUID in the template's record.
    fleet.built(uuid=fleet.identity(9011))
    _refused(fleet, _settings(), "never rebuilt or cloned", "written for another VM")


def test_a_record_that_cannot_be_read_is_refused(fleet, home) -> None:
    fleet.member(TEMPLATE)
    notes = fleet.config()["description"]
    fleet.plant(description=f"{notes}\n\nagent-warehouse record (format 1)\nkind: template\ncolour: blue\n{block.END}")
    _refused(fleet, _settings(), "never rebuilt or cloned", "cannot be read")


# A template's record as a block written by hand, or by a build before it knew the template's UUID: no uuid, at the
# stage cloning, which only a VM's first form may be (engine/record.py's Record).
UUIDLESS = {
    "kind": "template",
    "stage": "cloning",
    "build": str(template.BUILD),
    "image": DIGEST,
    "image_url": IMAGE,
    "packages": ("qemu-guest-agent",),
}


def test_a_person_s_template_with_a_record_naming_no_uuid_pasted_into_its_notes_is_refused(fleet, home) -> None:
    # A template of the person's own, a clone of the fake's made a template, at the ID and the name the settings give,
    # in the pool, with the block pasted into its notes: never the engine's, so never rebuilt, which would destroy it.
    fleet.made_template(FREE, NAME)
    fleet.plant(FREE, description=block.render(fleet.config(FREE).get("description", ""), UUIDLESS))
    fleet.member(FREE)
    _refused(
        fleet,
        _settings(proxmox_template_vmid=FREE, proxmox_bridge="vmbr2"),
        f'The template "{NAME}" ({FREE}) is never rebuilt or cloned',
        f"VM {FREE}'s notes cannot be read",
        "a VM's first form",
        guest=FREE,
    )


def test_a_template_s_record_written_before_its_uuid_is_known_is_refused_and_no_build_can_make_one(fleet, home) -> None:
    # A build cannot make one: a template's record names its UUID from its first write (card E12).
    with pytest.raises(ValueError, match="a VM's first form"):
        Record(**{**UUIDLESS, "build": template.BUILD})
    # And the notes a build that wrote one anyway left - stopped between qm template and writing the record again with
    # the UUID - are refused, the template never rebuilt or cloned, and left as it is.
    fleet.plant(description=block.render(fleet.config().get("description", ""), UUIDLESS))
    fleet.member(TEMPLATE)
    _refused(fleet, _settings(proxmox_bridge="vmbr2"), "never rebuilt or cloned", "a VM's first form")


# ------------------------------------------------------------------------- a template of the person's own ----


def test_a_template_of_the_person_s_own_is_only_read_and_cloned(fleet, home) -> None:
    fleet.made_template(9500, "my-template")
    before = fleet.config(9500)
    found = fleet.compare(_settings(proxmox_template_custom="my-template"))
    assert (found.outcome, found.template_id, found.why, found.custom) == (template.CUSTOM, 9500, (), True)
    assert found.usable and "only read and cloned" in found.said()
    assert fleet.config(9500) == before


def test_a_template_of_the_person_s_own_is_held_to_what_a_clone_needs(fleet, home) -> None:
    fleet.made_template(9500, "my-template")
    fleet.plant(9500, ciuser="someone")
    found = fleet.compare(_settings(proxmox_template_custom="my-template"))
    assert found.outcome == template.CUSTOM and found.refused and not found.usable
    assert any("cloud-init user" in why for why in found.why)
    assert "cannot be cloned" in found.said()
    absent = fleet.compare(_settings(proxmox_template_custom="no-such-template"))
    assert absent.outcome == template.CUSTOM and absent.template_id is None
    assert absent.why == ('there is no template named "no-such-template" on Proxmox',)


def test_a_template_of_the_person_s_own_outside_the_pool_is_unseen_under_pool(pooled, home) -> None:
    pooled.made_template(9500, "my-template")
    found = pooled.compare(_settings(proxmox_template_custom="my-template"), host_flag="lab2")
    assert (found.outcome, found.custom, found.template_id) == (template.UNSEEN, True, None)
    assert found.line == Line("init", {}, host_flag="lab2")
    assert "aw init --host lab2 grants the token VM.Audit and VM.Clone on that template alone" in found.said()
    # What init then grants (card E1: the clone role on the template's own path, for the user and the token), with the
    # template left out of the pool: it is read, and cloned from.
    engine_grant(pooled.base, "/vms/9500", "VM.Audit,VM.Clone")
    granted = pooled.compare(_settings(proxmox_template_custom="my-template"))
    assert granted.usable and (granted.outcome, granted.template_id) == (template.CUSTOM, 9500)


CUT_JOB = "c0ffee00c0ffee00"
CUT_UUID = "1b2c3d4e-5f60-4a71-8b92-a3b4c5d6e7f8"
MARKED = {"kind": "build", "uuid": CUT_UUID, "job": CUT_JOB}
ANOTHER_UUID = "9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3"


@pytest.mark.parametrize(
    ("changes", "found", "said"),
    [
        pytest.param({}, MARKED, "left when it was cut short (job c0ffee00c0ffee00)", id="marked"),
        pytest.param({}, {**MARKED, "kind": "template"}, "holds a VM, not the finished", id="template-record"),
        pytest.param({}, {**MARKED, "kind": "vm"}, "holds a VM, not the finished", id="vm-record"),
        pytest.param({}, None, "holds a VM, not the finished", id="no-record"),
        pytest.param({"name": "other"}, MARKED, "holds a VM, not the finished", id="another-name"),
        pytest.param({}, {**MARKED, "uuid": ANOTHER_UUID}, "holds a VM, not the finished", id="a-copy"),
        pytest.param({}, {"kind": "build", "uuid": CUT_UUID}, "holds a VM, not the finished", id="no-job"),
        pytest.param({}, {"kind": "build", "job": CUT_JOB}, "holds a VM, not the finished", id="no-uuid"),
        pytest.param({}, {**MARKED, "job": "not a job"}, "holds a VM, not the finished", id="a-job-of-no-form"),
        pytest.param({"template": 1}, MARKED, "holds the record of a build", id="converted"),
    ],
)
def test_only_a_vm_a_build_marked_as_its_own_is_a_cut_build_s(changes, found, said) -> None:
    """Card L18g: in the pool on the node at the template's ID, a VM named the template's name whose record is the
    build's, naming its own UUID and its run's job, is a cut build's, which a build removes; any other VM there is
    refused as ever, never removed. In process: the judgement alone."""
    settings = _settings()
    base = judging.Base.of(settings, pool=ENGINE_POOL, host_flag="")
    guest = {"name": NAME, "template": 0, **changes}
    entry = answers.resource({"type": "qemu", "vmid": TEMPLATE, "node": "pve", "pool": ENGINE_POOL, **guest})
    config = {"digest": "0" * 40, "smbios1": f"uuid={CUT_UUID}", **guest}
    read = answers.config(config, "pve", TEMPLATE, "net0")
    judged = judging.judge(base, entry, read, found, judging.wanted(settings))
    assert said in judged.said() and judged.identity == CUT_UUID
    cut = found == MARKED and not changes
    assert (judged.outcome, judged.job) == ((judging.CUT, CUT_JOB) if cut else (template.REFUSED, ""))


def test_a_cut_build_s_vm_is_judged_so_through_the_fake_by_compare_and_by_status(fleet, home) -> None:
    """Card L18g: alpha, at 9010 in the pool, named the template's name and given the build's record of a run's: compare
    and status's judgement both say it a cut build's, that run's; the job is no run of this computer's, so the build
    leaves it."""
    fleet.plant(9010, name=NAME, description=_marked(fleet.identity(9010), CUT_JOB))
    fleet.member(9010)
    settings = _settings(proxmox_template_vmid=9010)
    found = fleet.compare(settings)
    assert (found.outcome, found.job, found.identity) == (judging.CUT, CUT_JOB, fleet.identity(9010))
    assert fleet.judged(settings) == found
    here = SimpleNamespace(home=paths.home(REPO))
    with pytest.raises(template.Refused, match="since that run is no run of this computer's: where no build runs"):
        template._ended(here, found)
    # Review 593's P5: its job's folder a link, which is never followed: refused, the jobs unread.
    beside = jobs.create(paths.jobs_dir(here.home), "deploy", "deploy", "lab", [], {"kind": "terminal"}, True)
    link = paths.jobs_dir(here.home) / CUT_JOB
    link.symlink_to(beside.folder)
    try:
        with pytest.raises(template.Refused, match="since this computer's jobs could not be read .* is a link"):
            template._ended(here, found)
    finally:
        link.unlink()
        jobs.drop(beside)


def _marked(identity: str, job: str) -> str:
    """The notes a build over root SSH gives the VM its qm create makes: the build's record, naming its UUID and job."""
    return block.render("", Record(kind=ownership.BUILD, uuid=identity, job=job).fields())


# ------------------------------------------------------------------------ the judgement status calls too ----


@pytest.mark.parametrize(
    ("settings", "recorded"),
    [
        ({}, {}),
        ({"proxmox_bridge": "vmbr2"}, {}),
        ({"proxmox_bridge": "vmbr2", "proxmox_template_rebuild": False}, {}),
        ({}, {"image_url": SERVER, "build": 2}),
        ({}, {"kind": "golden"}),
        ({"proxmox_template_name": "other-template"}, {}),
    ],
)
def test_status_judges_by_the_same_function_and_says_what_compare_says(fleet, home, settings, recorded) -> None:
    fleet.built(**recorded)
    given = _settings(**settings)
    assert fleet.judged(given) == fleet.compare(given)


def test_through_the_plain_reader_a_template_s_record_naming_no_uuid_is_refused_as_compare_refuses_it(
    fleet, home
) -> None:
    # parse takes the block as a record; the judgement holds it to the template's own UUID itself, whichever reader
    # read it, so status says what deploy says, and E12's road over root SSH judges no such block a template to rebuild.
    fleet.plant(description=block.render(fleet.config().get("description", ""), UUIDLESS))
    fleet.member(TEMPLATE)
    assert block.parse(fleet.config()["description"])["kind"] == "template"
    judged = fleet.judged(_settings(proxmox_bridge="vmbr2"))
    assert (judged.outcome, judged.refused, judged.usable) == (template.REFUSED, True, False)
    assert "never rebuilt or cloned" in judged.said() and "a VM's first form" in judged.said()
    assert judged == fleet.compare(_settings(proxmox_bridge="vmbr2"))


def test_through_the_plain_reader_a_copy_of_another_vm_s_record_is_refused_as_compare_refuses_it(fleet, home) -> None:
    # beta's UUID in the template's record, as a clone made without a description of its own carries its source's:
    # parse takes it, copied would call it a copy, and the judgement asks copied itself.
    fleet.built(uuid=fleet.identity(9011))
    fields = block.parse(fleet.config()["description"])
    assert block.copied(fields, fleet.identity())
    judged = fleet.judged(_settings())
    assert (judged.outcome, judged.refused, judged.usable) == (template.REFUSED, True, False)
    assert "never rebuilt or cloned" in judged.said() and "written for another VM" in judged.said()
    assert judged == fleet.compare(_settings())


def test_the_judgement_imports_nothing_of_the_engine_nor_the_client(home) -> None:
    # So that status may import it (card G15's boundary keeps claude_vm.engine, pydantic, ansible and the MCP SDK out of
    # aw status, which reads through fleet/opened.py's client_for alone).
    module = "claude_vm.pve.template"
    added = imports_of(module=module, home=home) - imports_of(module="claude_vm", home=home)
    assert module in added, sorted(added)
    ours = sorted(name for name in added if name.split(".")[0] == "claude_vm")
    assert [name for name in ours if name == "claude_vm.engine" or name.startswith("claude_vm.engine.")] == [], ours
    assert "claude_vm.pve.client" not in ours, ours
    assert {name.split(".")[0] for name in added} & {"pydantic", "ansible", "mcp"} == set(), sorted(added)


# ---------------------------------------------------------------------------------------- the invariant ----


def test_compare_sends_nothing_but_gets(fleet, home) -> None:
    # Every outcome's road, one after another; the guests the fake holds are as they were.
    before = {guest: fleet.config(guest) for guest in (TEMPLATE, 9010, 9011)}
    seen = [fleet.compare(_settings()).outcome]
    fleet.built()
    after = fleet.config()
    seen += [
        fleet.compare(_settings()).outcome,
        fleet.compare(_settings(proxmox_bridge="vmbr2")).outcome,
        fleet.compare(_settings(proxmox_bridge="vmbr2", proxmox_template_rebuild=False)).outcome,
        fleet.compare(_settings(proxmox_template_vmid=FREE)).outcome,
        fleet.compare(_settings(proxmox_template_custom=NAME)).outcome,
    ]
    assert seen == [
        template.REFUSED,
        template.SAME,
        template.DIFFERENT,
        template.DIFFERENT,
        template.MISSING,
        template.CUSTOM,
    ]
    sent = fleet.sent()
    assert {entry["method"] for entry in sent} == {"GET"}
    asked = {entry["path"].rsplit("/api2/json", 1)[-1] for entry in sent}
    assert {"/cluster/resources", f"/nodes/pve/qemu/{TEMPLATE}/config", "/access/permissions"} <= asked
    assert fleet.config() == after and {guest: fleet.config(guest) for guest in (9010, 9011)} == {
        guest: before[guest] for guest in (9010, 9011)
    }


@pytest.mark.parametrize(("pool", "host_flag"), [("", ""), (None, ""), (ENGINE_POOL, None)])
def test_compare_is_given_the_pool_and_the_host_s_flag(fleet, home, pool, host_flag) -> None:
    with Proxmox(fleet.base, pin.kept(fleet.pki["ca"]), fleet.token) as client, pytest.raises((TypeError, ValueError)):
        template.compare(client, _settings(), pool=pool, host_flag=host_flag)
    assert fleet.sent() == []


# ---------------------------------------------------------------------------------- the build over root SSH ----

# The image the lab's mirror serves, and the name its URL and the checksum list give it.
IMAGE_FILE = "noble-minimal-cloudimg-amd64.img"
IMAGE_BYTES = b"a cloud image, as the test stands in for one\n"
IMAGE_SHA = hashlib.sha256(IMAGE_BYTES).hexdigest()
# Where the vendor's server keeps the checksum list and its signature, as Ubuntu lays them out.
LISTED_AT = "ubuntu/minimal/releases/noble/release"
FAKE_DOWNLOADS = FAKES / "fake_downloads.py"
# The host's programs a build runs, by name: nothing else, and no shell or interpreter given a script.
HOST_PROGRAMS = {
    "pvesh",
    "qm",
    "mkdir",
    "id",
    "stat",
    "sha256sum",
    "curl",
    "mv",
    "rm",
    "cp",
    "virt-cat",
    "virt-customize",
    "dpkg-query",
    "apt-get",
}

# The host's pvesh, as root reads with it: the cluster's listing and a guest's configuration, as JSON, from fake_qm.sh's
# state - each guest's configuration, its pool and its node (pve unless a file says another) - and any other guests a
# test lists in guests.json; a configuration with its digest and its notes decoded, as the API gives them. Every call
# is a JSON line of pvesh.log.
PVESH = r"""
import hashlib
import json
import os
import re
import sys
import urllib.parse

STATE = sys.argv[1]
ARGS = sys.argv[2:]
with open(os.path.join(STATE, "pvesh.log"), "a", encoding="utf-8") as log:
    log.write(json.dumps(ARGS) + "\n")


def kept(name, default=""):
    path = os.path.join(STATE, name)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def configuration(guest):
    with open(os.path.join(STATE, f"{guest}.conf"), "rb") as handle:
        data = handle.read()
    values = {}
    for line in data.decode("utf-8").splitlines():
        key, _, value = line.partition(": ")
        values[key] = urllib.parse.unquote(value) if key == "description" else value
    if "template" in values:
        values["template"] = int(values["template"])
    return values, hashlib.sha1(data).hexdigest()


if ARGS == ["get", "/cluster/resources", "--type", "vm", "--output-format", "json"]:
    listing = json.loads(kept("guests.json", "[]"))
    for name in sorted(os.listdir(STATE)):
        found = re.fullmatch(r"([0-9]+)[.]conf", name)
        if found is None:
            continue
        guest = int(found.group(1))
        values, _ = configuration(guest)
        entry = {
            "id": f"qemu/{guest}",
            "type": "qemu",
            "vmid": guest,
            "node": kept(f"{guest}.node", "pve"),
            "name": values.get("name", ""),
            "status": "stopped",
            "template": values.get("template", 0),
        }
        if kept(f"{guest}.pool"):
            entry["pool"] = kept(f"{guest}.pool")
        listing.append(entry)
    print(json.dumps(listing))
    sys.exit(0)
asked = re.fullmatch(r"/nodes/([a-z0-9-]+)/qemu/([0-9]+)/config", ARGS[1]) if len(ARGS) == 4 else None
if asked is not None and ARGS[0] == "get" and ARGS[2:] == ["--output-format", "json"]:
    if not os.path.exists(os.path.join(STATE, f"{asked.group(2)}.conf")):
        where = f"nodes/{asked.group(1)}/qemu-server/{asked.group(2)}.conf"
        sys.stderr.write(f"Configuration file '{where}' does not exist\n")
        sys.exit(2)
    values, digest = configuration(int(asked.group(2)))
    print(json.dumps({**values, "digest": digest}))
    sys.exit(0)
sys.stderr.write("stand-in pvesh: a read it does not answer\n")
sys.exit(2)
"""


# GNU's `mv -fT <from> <to>` and `stat --format=<format> <path>`, as the build runs them, where the system's are BSD's
# (macOS): the rename over whatever has the name, never into a directory, and what the name itself is, never through a
# link; anything else they are asked is refused.
GNU = r"""
import os, stat, sys

program, words = sys.argv[1], sys.argv[2:]
if program == "mv" and len(words) == 3 and words[0] == "-fT":
    try:
        os.replace(words[1], words[2])
    except OSError as error:
        sys.exit(f"mv: {error}")
elif program == "stat" and len(words) == 2 and words[0].startswith("--format="):
    try:
        found = os.lstat(words[1])
    except OSError as error:
        sys.exit(f"stat: {error}")
    kinds = {stat.S_IFDIR: "directory", stat.S_IFLNK: "symbolic link", stat.S_IFREG: "regular file"}
    kind = kinds.get(stat.S_IFMT(found.st_mode), "weird file")
    mode = format(stat.S_IMODE(found.st_mode), "o")
    print(words[0].removeprefix("--format=").replace("%u", str(found.st_uid)).replace("%a", mode).replace("%F", kind))
else:
    sys.exit(f"stand-in {program}: words it does not answer: {words}")
"""


def _dpkg_query(root: Path) -> str:
    """The host's dpkg-query for one package, as dpkg answers --show in the format asked, ${Status} as its three words
    and ${db:Status-Status} as the last: a package in root/installed is wanted and installed; one root/dpkg names, a
    line `<package> <want> <state>`, as that line says, where a state of `exit-<n>` ends the read with that status; any
    other none found."""
    return f"""#!/bin/sh
format=$2
for package in "$@"; do :; done
line=
if grep -qxF -e "$package" "{root / "installed"}"; then
  line="install installed"
elif [ -f "{root / "dpkg"}" ]; then
  line=$(awk -v p="$package" '$1 == p {{ print $2, $3 }}' "{root / "dpkg"}")
fi
if [ -z "$line" ]; then
  echo "dpkg-query: no packages found matching $package" >&2
  exit 1
fi
want=${{line% *}}
state=${{line#* }}
case "$state" in exit-*) echo "dpkg-query: the status database could not be read" >&2; exit "${{state#exit-}}" ;; esac
case "$format" in
  *'${{db:Status-Status}}'*) printf '%s\\n' "$state" ;;
  *'${{Status}}'*) printf '%s ok %s\\n' "$want" "$state" ;;
  *) echo "stand-in dpkg-query: a format it does not answer" >&2; exit 2 ;;
esac
"""


def _apt_get(root: Path) -> str:
    """The host's apt-get: each call a line of apt.log, and each package install names installed, as dpkg then says."""
    return f"""#!/bin/sh
printf '%s\\n' "$*" >> "{root / "apt.log"}"
if [ "$1" = install ]; then
  shift
  for package in "$@"; do
    case "$package" in -*) ;; *) printf '%s\\n' "$package" >> "{root / "installed"}" ;; esac
  done
fi
exit 0
"""


def _stand_ins(host: Machine, root: Path) -> None:
    """The Proxmox host's programs a build runs, in its bin/: qm, virt-customize and virt-cat the role's scenario's
    fakes (tests/molecule/), each given files of the test's own under root; pvesh, dpkg-query and apt-get the test's.
    curl, sha256sum, coreutils and env are the system's, sha256sum through shasum where the system has none."""
    qm = root / "qm"
    qm.mkdir(parents=True)
    (root / "installed").write_text("")
    (root / "pvesh.py").write_text(PVESH)
    tools = {
        "qm": f'#!/bin/sh\nFAKE_QM_STATE="{qm}" exec bash "{FAKES / "fake_qm.sh"}" "$@"\n',
        "virt-customize": (
            f'#!/bin/sh\nFAKE_VIRT_CUSTOMIZE_LOG="{root / "customize.log"}" '
            f'exec sh "{FAKES / "fake_virt_customize.sh"}" "$@"\n'
        ),
        "virt-cat": (
            f'#!/bin/sh\nFAKE_VIRT_CAT_OS_RELEASE="{root / "os-release"}" exec sh "{FAKES / "fake_virt_cat.sh"}" "$@"\n'
        ),
        "pvesh": f'#!/bin/sh\nexec "{sys.executable}" -I "{root / "pvesh.py"}" "{qm}" "$@"\n',
        "dpkg-query": _dpkg_query(root),
        "apt-get": _apt_get(root),
    }
    if shutil.which("sha256sum", path=os.pathsep.join(SYSTEM_PATH)) is None:
        tools["sha256sum"] = '#!/bin/sh\nexec shasum -a 256 "$@"\n'
    if sys.platform == "darwin":
        # BSD's mv has no -T and its stat no --format: GNU's, as a Proxmox host has them, for the build's own words.
        (root / "gnu.py").write_text(GNU)
        for name in ("mv", "stat"):
            tools[name] = f'#!/bin/sh\nexec "{sys.executable}" -I "{root / "gnu.py"}" {name} "$@"\n'
    # The machine's dpkg-query is a link to the stand-in every machine shares: taken out, never written through.
    (host.bin / "dpkg-query").unlink()
    for name, text in tools.items():
        _executable(host.bin / name, text)


@pytest.fixture(scope="module")
def signer() -> Signer:
    """The image's vendor's key, as the test stands in for it."""
    return Signer()


@dataclasses.dataclass
class Lab:
    """A Proxmox host, a stand-in machine of tests/unit/aw_machine.py's reached as root, whose programs are _stand_ins'
    over the files in root; the mirror the image is fetched from by the host's curl, over plain HTTP; the vendor's
    server, over TLS, that serves the checksum list and its signature by signer; the host lab's host.yml, which made
    is recorded in; and the run's job."""

    host: Machine
    root: Path
    mirror: str
    vendor: str
    signer: Signer
    ca: Path
    job: jobs.Job

    @property
    def images(self) -> Path:
        return self.root / "images"

    @property
    def qm(self) -> Path:
        return self.root / "qm"

    def serve(self, data: bytes = IMAGE_BYTES) -> None:
        where = self.root / "mirror" / "images" / IMAGE_FILE
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_bytes(data)

    def sums(self, listing: bytes | None = None, *, signed: bytes | None = None) -> None:
        """The checksum list, the image's line among others, and its signature of signed (the list unless given)."""
        body = listing
        if body is None:
            body = f"{'0' * 64} *{IMAGE_FILE}.manifest\n{IMAGE_SHA} *{IMAGE_FILE}\n".encode()
        folder = self.root / "vendor" / LISTED_AT
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SHA256SUMS").write_bytes(body)
        (folder / "SHA256SUMS.gpg").write_text(self.signer.sign(body if signed is None else signed))

    def settings(self, **changes: object) -> dict[str, object]:
        """The run's settings: the image the mirror serves, held to the vendor's list signed by the test's key, kept
        in images, with the vendor's CA trusted and no proxy; the image tool left as the host has it, unless changes
        say."""
        listed = f"{self.vendor}/{LISTED_AT}/SHA256SUMS"
        wired = {
            "proxmox_template_image_url": f"{self.mirror}/images/{IMAGE_FILE}",
            "proxmox_template_image_checksum": f"sha256:{listed}",
            "proxmox_template_image_signature": f"{listed}.gpg",
            "proxmox_template_image_key": self.signer.public(),
            "proxmox_template_image_fingerprint": self.signer.fingerprint,
            "proxmox_template_image_dir": str(self.images),
            "proxmox_template_manage_libguestfs": False,
            "tls_ca_file": str(self.ca),
            "network_proxy": "none",
        }
        return _settings(**{**wired, **changes})

    def build(self, settings: dict[str, object] | None = None, stopping: object = None) -> template.Compared:
        stop = threading.Event() if stopping is None else stopping
        ctx = SimpleNamespace(job=self.job, emit=self.job.emit, cancelled=asyncio.Event(), stopping=stop)
        host = SimpleNamespace(
            name="lab",
            pool=ENGINE_POOL,
            host_flag="",
            home=paths.home(REPO),
            layout=hosts.Layout(paths.home(REPO)),
            environ=dict(os.environ),
        )
        given = self.settings() if settings is None else settings
        return asyncio.run(template.build(ctx, host, given, target=target(self.host)))  # type: ignore[arg-type]

    def qm_calls(self) -> list[list[str]]:
        """Every qm call, its words as fake_qm.sh logs them, quoted as bash's %q quotes them."""
        log = self.qm / "calls.log"
        return [line.split() for line in _lines(log)]

    def conf(self, guest: int = TEMPLATE) -> list[str]:
        path = self.qm / f"{guest}.conf"
        return path.read_text().splitlines() if path.exists() else []

    def identity(self, guest: int = TEMPLATE) -> str:
        return next(line.split("uuid=", 1)[1] for line in self.conf(guest) if line.startswith("smbios1: "))

    def record(self, guest: int = TEMPLATE) -> dict:
        """The record guest's notes hold now: fake_qm.sh's set adds a line where Proxmox replaces one, so the last."""
        return self.records(guest)[-1]

    def records(self, guest: int = TEMPLATE) -> list[dict]:
        """Each record guest's notes were given, in order: qm create's first."""
        found = [line.split(": ", 1)[1] for line in self.conf(guest) if line.startswith("description: ")]
        return [block.parse(urllib.parse.unquote(notes)) for notes in found]

    def customised(self) -> list[str]:
        return _lines(self.root / "customize.log")

    def apt(self) -> list[str]:
        return _lines(self.root / "apt.log")

    def fetched(self) -> list[str]:
        """Every path the mirror was asked for: the host's curl's."""
        return _lines(self.root / "mirror" / "requests")

    def asked(self) -> list[str]:
        """Every path the vendor's server was asked for: this computer's."""
        return _lines(self.root / "vendor" / "requests")

    def reads(self) -> list[list[str]]:
        return _json_lines(self.qm / "pvesh.log")

    def made(self) -> list[tuple[str, str, str]]:
        found = hosts.Layout(paths.home(REPO)).fields("lab").made
        return [(one.what, one.id, one.by) for one in found]

    def in_images(self) -> list[str]:
        return sorted(os.listdir(self.images)) if self.images.exists() else []


@pytest.fixture
def lab(engine_guard, home, tmp_path, pki, signer):
    machines = tmp_path / "machines"
    host = machine(machines, "pve", account="root")
    filed(host)
    engine_guard.first_on_path(ssh_stand_in(machines, [host]))
    root = tmp_path / "lab"
    _stand_ins(host, root)
    for served in ("mirror", "vendor"):
        (root / served).mkdir()
    ca = root / "ca.pem"
    ca.write_text(pki["ca"])
    # host.yml of the host lab, which made is recorded in: its API is never asked anything here.
    with_port(9, "lab")
    servers = []
    job = jobs.create(paths.jobs_dir(paths.home(REPO)), "deploy", "deploy", "lab", [], {"kind": "terminal"}, True)
    try:
        mirror, mirror_port = _start(FAKE_DOWNLOADS, str(root / "mirror"))
        servers.append(mirror)
        vendor, vendor_port = _start(FAKE_DOWNLOADS, str(root / "vendor"), "--tls", str(pki["cert"]), str(pki["key"]))
        servers.append(vendor)
        made = Lab(host, root, f"http://127.0.0.1:{mirror_port}", f"https://127.0.0.1:{vendor_port}", signer, ca, job)
        made.serve()
        made.sums()
        yield made
    finally:
        jobs.drop(job)
        for server in servers:
            _stop(server)


def _stopped(lab: Lab, settings: dict[str, object] | None = None) -> str:
    with pytest.raises(template.Refused) as refused:
        lab.build(settings)
    return str(refused.value)


def test_the_first_build_runs_today_s_steps_in_their_order_and_records_what_it_made(lab) -> None:
    built = lab.build()
    identity = lab.identity()
    assert (built.outcome, built.identity, built.differences) == (template.SAME, identity, ())
    # The role's scenario's verify: the build's record its first write (qm create's notes), the template's set before
    # qm template, which is the last call; the settings the template has; what went into the image.
    calls = lab.qm_calls()
    assert calls[0][:2] == ["create", str(TEMPLATE)] and "--description" in calls[0], calls
    described = [at for at, call in enumerate(calls) if call[0] == "set" and "--description" in call]
    assert calls[-1][:2] == ["template", str(TEMPLATE)] and described and described[-1] < len(calls) - 1, calls
    copy = lab.images / f"agent-warehouse-{TEMPLATE}.img"
    settings = lab.settings()
    storage, bridge = settings["proxmox_storage"], settings["proxmox_bridge"]
    conf = lab.conf()
    for line in (
        f"name: {NAME}",
        f"net0: virtio,bridge={bridge}",
        f"scsi0: {storage}:0,import-from={copy},discard=on",
        f"ide2: {storage}:cloudinit",
        "boot: order=scsi0",
        "ipconfig0: ip=dhcp",
        "agent: enabled=1",
        "cpu: host",
        "ostype: l26",
        "cores: 2",
        "memory: 2048",
        "template: 1",
    ):
        assert line in conf, (line, conf)
    assert (lab.qm / f"{TEMPLATE}.pool").read_text().strip() == ENGINE_POOL
    assert lab.customised() == [f"--add {copy} --install qemu-guest-agent --truncate /etc/machine-id"]
    # Its first write marks it this run's build (card L18g); the template's record, naming its own UUID, the image's
    # digest and what went into it, is written over it before qm template.
    assert lab.records()[0] == {"kind": "build", "uuid": identity, "job": lab.job.id}
    assert lab.record() == {
        "kind": "template",
        "uuid": identity,
        "build": str(template.BUILD),
        "image": IMAGE_SHA,
        "image_url": f"{lab.mirror}/images/{IMAGE_FILE}",
        "packages": ("qemu-guest-agent",),
    }
    # The list and its signature read here, the image fetched on the host; the copy and the download's name gone.
    assert lab.asked() == [f"/{LISTED_AT}/SHA256SUMS", f"/{LISTED_AT}/SHA256SUMS.gpg"]
    assert lab.fetched() == [f"/images/{IMAGE_FILE}"]
    assert lab.in_images() == [IMAGE_FILE] and (lab.images / IMAGE_FILE).read_bytes() == IMAGE_BYTES
    assert lab.made() == [("file", str(lab.images / IMAGE_FILE), "engine"), ("template", str(TEMPLATE), "engine")]
    # The image tool as the host has it: nothing asked of apt.
    assert lab.apt() == []


def test_a_second_run_reads_and_changes_nothing(lab) -> None:
    lab.build()
    before = (lab.qm_calls(), lab.conf(), lab.customised(), lab.fetched(), lab.asked(), lab.made(), lab.in_images())
    reads = len(lab.reads())
    again = lab.build()
    assert again.outcome == template.SAME
    assert (lab.qm_calls(), lab.conf(), lab.customised(), lab.fetched(), lab.asked(), lab.made(), lab.in_images()) == (
        before
    )
    # Two reads of root's, the listing and the template's configuration, and nothing else on the host.
    assert [read[1] for read in lab.reads()[reads:]] == ["/cluster/resources", f"/nodes/pve/qemu/{TEMPLATE}/config"]


@pytest.mark.parametrize(
    "listing",
    [
        pytest.param("tampered", id="a list whose signature does not verify"),
        pytest.param("unlisted", id="a list that names no image"),
    ],
)
def test_a_list_that_does_not_verify_or_names_no_image_fetches_nothing_on_the_host(lab, listing) -> None:
    good = f"{IMAGE_SHA} *{IMAGE_FILE}\n".encode()
    if listing == "tampered":
        lab.sums(good.replace(IMAGE_SHA[:8].encode(), b"0" * 8), signed=good)
    else:
        lab.sums(f"{IMAGE_SHA} *other.img\n".encode())
    refused = _stopped(lab)
    assert "The image's SHA-256 was not taken, so nothing was fetched on the host" in refused, refused
    assert lab.fetched() == [] and lab.qm_calls() == [] and not lab.images.exists() and lab.made() == []
    # Before anything on the host: the listing alone, which said nothing is at the ID.
    assert [read[1] for read in lab.reads()] == ["/cluster/resources"]


def test_an_image_whose_digest_differs_is_removed_and_both_digests_are_said(lab) -> None:
    other = IMAGE_BYTES.replace(b"cloud", b"cloud-other")
    lab.serve(other)
    refused = _stopped(lab)
    assert IMAGE_SHA in refused and hashlib.sha256(other).hexdigest() in refused, refused
    assert "it was removed, and the base template was not built" in refused
    assert lab.fetched() == [f"/images/{IMAGE_FILE}"]
    assert lab.in_images() == [] and lab.qm_calls() == [] and lab.customised() == [] and lab.made() == []


def test_each_command_is_the_commands_module_s_with_nothing_on_its_standard_input_under_the_section(
    lab, monkeypatch
) -> None:
    seen: list[tuple[list[str], object, list[str]]] = []
    real = runner.run

    async def recording(job, at, command, stdin, limits, env, *more, **named):
        seen.append((list(command), stdin, sorted(locks.locks_held().values())))
        return await real(job, at, command, stdin, limits, env, *more, **named)

    monkeypatch.setattr(runner, "run", recording)
    lab.build(lab.settings(proxmox_template_manage_libguestfs=True))
    url, image = f"{lab.mirror}/images/{IMAGE_FILE}", str(lab.images / IMAGE_FILE)
    copy = str(lab.images / f"agent-warehouse-{TEMPLATE}.img")
    commands_run = [command for command, _, _ in seen]
    programs = [next(word for word in command if word != "env" and "=" not in word) for command in commands_run]
    assert programs == [
        "pvesh",
        "mkdir",
        "id",
        "stat",
        "sha256sum",
        "rm",
        "curl",
        "sha256sum",
        "mv",
        "dpkg-query",
        "dpkg-query",
        "apt-get",
        "apt-get",
        "virt-cat",
        "rm",
        "cp",
        "virt-customize",
        "qm",
        "qm",
        "qm",
        "qm",
        "qm",
        "rm",
        "pvesh",
        "pvesh",
    ]
    assert set(programs) <= HOST_PROGRAMS
    # The directory made and read as it is; the fetch: the host's curl to a name of its own cleared first, the host's
    # sha256sum, the rename; each the module's own words.
    assert commands_run[1:9] == [
        commands.folder(str(lab.images)),
        commands.account(),
        commands.kind_of(str(lab.images)),
        commands.digest_of(image),
        commands.removed(f"{image}.part"),
        commands.fetch(url, f"{image}.part"),
        commands.digest_of(f"{image}.part"),
        commands.put_in_place(f"{image}.part", image),
    ]
    assert commands_run[13:17] == [
        commands.os_release(image),
        commands.removed(copy),
        commands.copied(image, copy),
        commands.customised(copy, ("qemu-guest-agent",)),
    ]
    assert commands_run[22] == commands.removed(copy)
    # Nothing on any command's standard input, and every one under the host's template section.
    assert {stdin for _, stdin, _ in seen} == {None}
    assert all(any("template-lab" in held for held in holding) for _, _, holding in seen), seen
    # No word ciupgrade: a clone's first boot upgrades by Proxmox's default.
    assert not any("ciupgrade" in word for command in commands_run for word in command)
    # The image tool, missing on the host, installed by this run and recorded.
    assert lab.apt() == ["update", "install --yes libguestfs-tools dhcpcd-base"]
    assert [entry for entry in lab.made() if entry[0] == "package"] == [
        ("package", "libguestfs-tools", "engine"),
        ("package", "dhcpcd-base", "engine"),
    ]


def test_only_the_image_tool_s_packages_this_run_installed_are_recorded(lab) -> None:
    (lab.root / "installed").write_text("libguestfs-tools\n")
    lab.build(lab.settings(proxmox_template_manage_libguestfs=True))
    assert lab.apt() == ["update", "install --yes dhcpcd-base"]
    assert [entry for entry in lab.made() if entry[0] == "package"] == [("package", "dhcpcd-base", "engine")]
    # Once both are there, nothing more is installed or recorded.
    lab.build(lab.settings(proxmox_template_manage_libguestfs=True, proxmox_template_cpu_type="x86-64-v3"))
    assert lab.apt() == ["update", "install --yes dhcpcd-base"]
    assert [entry for entry in lab.made() if entry[0] == "package"] == [("package", "dhcpcd-base", "engine")]


def _packages(lab: Lab) -> list[tuple[str, str, str]]:
    return [entry for entry in lab.made() if entry[0] == "package"]


def test_a_package_the_administrator_holds_is_there_and_never_installed_again_or_recorded(lab) -> None:
    # dpkg wants libguestfs-tools held, and it is installed: `hold ok installed`; dhcpcd-base it has never had.
    (lab.root / "dpkg").write_text("libguestfs-tools hold installed\n")
    built = lab.build(lab.settings(proxmox_template_manage_libguestfs=True))
    assert built.outcome == template.SAME
    assert lab.apt() == ["update", "install --yes dhcpcd-base"]
    assert _packages(lab) == [("package", "dhcpcd-base", "engine")]


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("unknown not-installed", id="not installed"),
        pytest.param("deinstall config-files", id="removed, its configuration kept"),
    ],
)
def test_a_package_dpkg_says_is_not_installed_is_installed_and_recorded(lab, line) -> None:
    (lab.root / "dpkg").write_text(f"libguestfs-tools {line}\n")
    (lab.root / "installed").write_text("dhcpcd-base\n")
    built = lab.build(lab.settings(proxmox_template_manage_libguestfs=True))
    assert built.outcome == template.SAME
    assert lab.apt() == ["update", "install --yes libguestfs-tools"]
    assert _packages(lab) == [("package", "libguestfs-tools", "engine")]


@pytest.mark.parametrize(
    ("line", "words"),
    [
        pytest.param(
            "install half-configured",
            'dpkg says libguestfs-tools is "half-configured" on the Proxmox host, neither installed nor absent',
            id="half configured",
        ),
        pytest.param(
            "install exit-2",
            "Whether libguestfs-tools is installed could not be read on the Proxmox host: it ended with status 2",
            id="a read that failed",
        ),
        pytest.param(
            "install exit-255",
            "Whether libguestfs-tools is installed could not be read on the Proxmox host",
            id="a read that ended 255",
        ),
    ],
)
def test_a_package_neither_installed_nor_absent_or_unread_is_refused_and_nothing_installed(lab, line, words) -> None:
    (lab.root / "dpkg").write_text(f"libguestfs-tools {line}\n")
    refused = _stopped(lab, lab.settings(proxmox_template_manage_libguestfs=True))
    assert words in refused and "the base template was not built" in refused, refused
    assert lab.apt() == [] and _packages(lab) == []
    assert lab.qm_calls() == [] and lab.customised() == [] and lab.in_images() == [IMAGE_FILE]


VICTIM = b"a file of root's outside the image directory\n"


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{IMAGE_FILE}.part", id="at the download's name"),
        pytest.param(f"agent-warehouse-{TEMPLATE}.img", id="at the copy's name"),
    ],
)
def test_a_link_planted_at_a_name_the_build_writes_is_never_written_through(lab, name) -> None:
    victim = lab.root / "victim"
    victim.write_bytes(VICTIM)
    lab.images.mkdir(mode=0o755)
    (lab.images / name).symlink_to(victim)
    built = lab.build()
    assert built.outcome == template.SAME
    assert victim.read_bytes() == VICTIM
    image = lab.images / IMAGE_FILE
    assert not image.is_symlink() and image.read_bytes() == IMAGE_BYTES
    assert lab.in_images() == [IMAGE_FILE]
    assert lab.made() == [("file", str(image), "engine"), ("template", str(TEMPLATE), "engine")]


def test_a_link_at_the_image_s_name_to_a_directory_is_replaced_never_written_into(lab) -> None:
    elsewhere = lab.root / "elsewhere"
    elsewhere.mkdir()
    lab.images.mkdir(mode=0o755)
    (lab.images / IMAGE_FILE).symlink_to(elsewhere, target_is_directory=True)
    built = lab.build()
    assert built.outcome == template.SAME
    assert sorted(os.listdir(elsewhere)) == []
    image = lab.images / IMAGE_FILE
    assert not image.is_symlink() and image.read_bytes() == IMAGE_BYTES


def _a_link(lab: Lab) -> None:
    elsewhere = lab.root / "elsewhere"
    elsewhere.mkdir()
    lab.images.symlink_to(elsewhere, target_is_directory=True)


def _writable(lab: Lab) -> None:
    lab.images.mkdir()
    lab.images.chmod(0o775)


def _another_s(lab: Lab) -> None:
    # The account that builds is another than the one the directory belongs to: the host's id says another number.
    _executable(lab.host.bin / "id", f"#!/bin/sh\necho {os.getuid() + 1}\n")


@pytest.mark.parametrize(
    ("planted", "words"),
    [
        pytest.param(_a_link, "is a symbolic link, not a directory", id="a link"),
        pytest.param(_writable, "may be written by accounts other than root (mode 775)", id="writable by its group"),
        pytest.param(_another_s, f"belongs to the account numbered {os.getuid()}, not to root", id="another's"),
    ],
)
def test_an_image_directory_another_account_could_write_in_stops_the_build_before_anything_is_fetched(
    lab, planted, words
) -> None:
    planted(lab)
    refused = _stopped(lab)
    assert f"The image directory {lab.images} " in refused and words in refused, refused
    assert "The base template was not built." in refused
    assert lab.fetched() == [] and lab.qm_calls() == [] and lab.made() == []
    assert not (lab.root / "elsewhere").exists() or sorted(os.listdir(lab.root / "elsewhere")) == []


def test_a_difference_is_rebuilt_at_the_same_id_with_a_uuid_of_its_own(lab) -> None:
    lab.build()
    first = lab.identity()
    built = lab.build(lab.settings(proxmox_template_cpu_type="x86-64-v3"))
    assert built.outcome == template.SAME and built.identity == lab.identity() != first
    once = ["create", "set", "set", "set", "template"]
    assert [call[0] for call in lab.qm_calls()] == [*once, "destroy", *once]
    assert "cpu: x86-64-v3" in lab.conf() and lab.record()["uuid"] == lab.identity()
    # The image already held to its digest is not fetched again, and the template is recorded once.
    assert lab.fetched() == [f"/images/{IMAGE_FILE}"]
    assert lab.made() == [("file", str(lab.images / IMAGE_FILE), "engine"), ("template", str(TEMPLATE), "engine")]
    assert lab.in_images() == [IMAGE_FILE]


def test_a_difference_kept_under_rebuild_false_changes_nothing(lab) -> None:
    lab.build()
    calls = lab.qm_calls()
    kept = lab.build(lab.settings(proxmox_template_cpu_type="x86-64-v3", proxmox_template_rebuild=False))
    assert kept.outcome == template.DIFFERENT and kept.usable and lab.qm_calls() == calls


def test_a_template_a_linked_clone_uses_is_said_with_the_way_on_and_the_copy_removed(lab) -> None:
    lab.build()
    conf = lab.conf()
    (lab.qm / f"{TEMPLATE}.linked").write_text("")
    refused = _stopped(lab, lab.settings(proxmox_template_cpu_type="x86-64-v3"))
    assert f"can't remove VM {TEMPLATE}" in refused and "linked clone" in refused, refused
    assert "set proxmox_template_rebuild to false" in refused
    assert lab.conf() == conf and lab.qm_calls()[-1][:2] == ["destroy", str(TEMPLATE)]
    assert lab.in_images() == [IMAGE_FILE]


@pytest.mark.parametrize(
    ("planted", "words"),
    [
        pytest.param({"pool": ENGINE_POOL}, "keeps no record of this engine's build", id="no record of the build"),
        pytest.param({"pool": "someone-else"}, "is no member of the pool", id="a guest outside the pool"),
    ],
)
def test_a_template_with_no_record_or_a_guest_outside_the_pool_is_never_destroyed_or_created(
    lab, planted, words
) -> None:
    # Today's template, finished, as a person's or another program's: no record of this engine's in its notes.
    lab.qm.joinpath(f"{TEMPLATE}.conf").write_text(
        f"name: {NAME}\nsmbios1: uuid=9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3\ntemplate: 1\n"
    )
    lab.qm.joinpath(f"{TEMPLATE}.pool").write_text(planted["pool"] + "\n")
    refused = _stopped(lab)
    assert words in refused, refused
    assert lab.qm_calls() == [] and lab.fetched() == [] and lab.asked() == [] and lab.made() == []
    assert lab.conf()[0] == f"name: {NAME}"


class _Stopping:
    """A run's stop, seen once the build's qm create has made its VM: a Ctrl-C during the build's next step."""

    def __init__(self, lab: Lab) -> None:
        self.made = lab.qm / f"{TEMPLATE}.conf"

    def is_set(self) -> bool:
        return self.made.exists()


def _qm_first(lab: Lab, case: str) -> None:
    """The host's qm, which runs case, a shell case arm over its words, before fake_qm.sh: what the arm ends with is
    never logged."""
    qm = lab.host.bin / "qm"
    shebang, rest = qm.read_text().split("\n", 1)
    _executable(qm, f'{shebang}\ncase " $* " in {case} esac\n{rest}')


@pytest.mark.parametrize("road", ["failed", "stopped", "taken", "converted"])
def test_a_build_that_fails_or_is_stopped_after_qm_create_removes_the_vm_it_made_and_nothing_else(lab, road) -> None:
    """Card L18g: the VM qm create made, still no template under the UUID this build gave it, is removed where a later
    step fails, said with the failure, and where the run is stopped, the stop raised again; where qm create is refused
    since another guest took the ID meanwhile, that guest is left; where qm template converted it and then failed, the
    template made is left for a run again (review 593's L1), said as such. The customised copy is gone."""
    if road == "stopped":
        with pytest.raises(asyncio.CancelledError):
            lab.build(stopping=_Stopping(lab))
    elif road == "failed":
        _qm_first(lab, '*" --ide2 "*) echo "storage full" >&2; exit 1 ;;')
        said = _stopped(lab)
        assert f'"{NAME}" ({TEMPLATE}) could not be made on the Proxmox host: it ended with status 1' in said
        assert said.endswith(f"The base template was not built; the VM it made at VMID {TEMPLATE} was removed.")
    elif road == "converted":
        _qm_first(lab, f"*\" template \"*) echo 'template: 1' >> '{lab.qm}/{TEMPLATE}.conf'; exit 1 ;;")
        said = _stopped(lab)
        assert f'"{NAME}" ({TEMPLATE}) could not be made on the Proxmox host: it ended with status 1' in said
        assert said.endswith(f"; the template this build made is left at VMID {TEMPLATE}: a run again judges it.")
    else:
        another = f"name: other\nsmbios1: uuid={ANOTHER_UUID}\n"
        _qm_first(lab, f"*\" create \"*) printf '{another}' > '{lab.qm}/{TEMPLATE}.conf'; exit 2 ;;")
        said = _stopped(lab)
        assert f'"{NAME}" ({TEMPLATE}) could not be created on the Proxmox host' in said
        assert said.endswith(f"; VMID {TEMPLATE} holds a guest this build did not make, which is left as it is.")
    calls = [call[:2] for call in lab.qm_calls()]
    steps = {
        "failed": ["create", "set", "destroy"],
        "stopped": ["create", "destroy"],
        "taken": [],
        "converted": ["create", "set", "set", "set"],
    }[road]
    assert calls == [[step, str(TEMPLATE)] for step in steps], calls
    if road == "converted":
        assert "template: 1" in lab.conf() and lab.record()["kind"] == "template"
    else:
        assert lab.conf() == (["name: other", f"smbios1: uuid={ANOTHER_UUID}"] if road == "taken" else [])
    assert lab.in_images() == [IMAGE_FILE]


def test_a_cut_build_s_vm_left_at_the_id_is_removed_by_the_run_again_once_its_run_has_ended(lab) -> None:
    """Card L18g: a build stopped after qm create, whose VM Proxmox would not remove, leaves it marked as that run's
    build; the run again refuses it, nothing run, while that run still runs, and once it has ended removes it, judged
    again just before, and builds the template at its ID."""
    (lab.qm / f"{TEMPLATE}.linked").write_text("")
    with pytest.raises(asyncio.CancelledError):
        lab.build(stopping=_Stopping(lab))
    cut, first = lab.identity(), lab.job
    assert lab.records() == [{"kind": "build", "uuid": cut, "job": first.id}]
    (lab.qm / f"{TEMPLATE}.linked").unlink()
    calls = len(lab.qm_calls())
    lab.job = jobs.create(paths.jobs_dir(paths.home(REPO)), "deploy", "deploy", "lab", [], {"kind": "terminal"}, True)
    try:
        said = _stopped(lab)
        assert f"left when it was cut short (job {first.id})" in said and "since that run still runs" in said
        assert said.endswith(f"where no build runs, remove it (qm destroy {TEMPLATE}).")
        assert len(lab.qm_calls()) == calls
        first.update(outcome="cancelled")
        built = lab.build()
    finally:
        jobs.drop(lab.job)
        lab.job = first
    assert built.outcome == template.SAME and built.identity not in ("", cut)
    assert [call[:2] for call in lab.qm_calls()[calls:]][:2] == [["destroy", str(TEMPLATE)], ["create", str(TEMPLATE)]]


def test_a_stop_asked_while_the_image_is_made_ready_removes_nothing(lab, monkeypatch) -> None:
    """Review 593's L2: a run stopped during the image's fetch or customisation, the template it would rebuild judged
    to differ: the stop is raised before its qm destroy, the template left as it is."""
    lab.build()
    calls = len(lab.qm_calls())
    stop, real = threading.Event(), template._fetched

    async def fetched(*args, **named):
        await real(*args, **named)
        stop.set()

    monkeypatch.setattr(template, "_fetched", fetched)
    with pytest.raises(asyncio.CancelledError):
        lab.build(lab.settings(proxmox_template_cpu_type="x86-64-v3"), stopping=stop)
    assert lab.qm_calls()[calls:] == [] and lab.record()["kind"] == "template"


def _out_of_the_pool(lab: Lab) -> None:
    (lab.qm / f"{TEMPLATE}.pool").unlink()


def _in_another_pool(lab: Lab) -> None:
    (lab.qm / f"{TEMPLATE}.pool").write_text("someone-else\n")


def _record_stripped(lab: Lab) -> None:
    path = lab.qm / f"{TEMPLATE}.conf"
    path.write_text("".join(line for line in path.read_text().splitlines(True) if not line.startswith("description: ")))


def _renamed(lab: Lab) -> None:
    path = lab.qm / f"{TEMPLATE}.conf"
    path.write_text(path.read_text().replace(f"name: {NAME}\n", "name: renamed-by-hand\n"))


def _another_guest(lab: Lab) -> None:
    # Another guest at the ID with the template's record copied into its notes: its own SMBIOS UUID, the record's not.
    path = lab.qm / f"{TEMPLATE}.conf"
    old = f"smbios1: uuid={lab.identity()}\n"
    path.write_text(path.read_text().replace(old, "smbios1: uuid=0f0e0d0c-0b0a-4909-8807-060504030201\n"))


def _rebuilt_elsewhere(lab: Lab) -> None:
    # Rebuilt by another run, as differing as before: another UUID, in the configuration and the record alike.
    path = lab.qm / f"{TEMPLATE}.conf"
    path.write_text(path.read_text().replace(lab.identity(), "0f0e0d0c-0b0a-4909-8807-060504030201"))


def _cut_left(lab: Lab) -> None:
    """A cut build's VM at the ID, which Proxmox would not remove in its run, that run since ended."""
    (lab.qm / f"{TEMPLATE}.linked").write_text("")
    with pytest.raises(asyncio.CancelledError):
        lab.build(stopping=_Stopping(lab))
    (lab.qm / f"{TEMPLATE}.linked").unlink()
    lab.job.update(outcome="cancelled")


CUT_ROAD = "a cut build's VM"


@pytest.mark.parametrize(
    ("change", "words", "judged"),
    [
        pytest.param(_out_of_the_pool, "is no member of the pool", "", id="taken out of the pool"),
        pytest.param(_in_another_pool, "is no member of the pool", "", id="moved to another pool"),
        pytest.param(_record_stripped, "keeps no record of this engine's build", "", id="its record stripped"),
        pytest.param(_renamed, 'holds a template named "renamed-by-hand"', "", id="renamed"),
        pytest.param(_another_guest, "is never rebuilt or cloned", "", id="another guest, the record copied"),
        pytest.param(_rebuilt_elsewhere, "differs from its settings: cpu", "", id="rebuilt under another UUID"),
        pytest.param(_rebuilt_elsewhere, "left when it was cut short", CUT_ROAD, id="cut, under another UUID"),
    ],
)
def test_a_template_that_changed_after_it_was_judged_is_never_destroyed(
    lab, monkeypatch, change, words, judged
) -> None:
    """A template judged to differ, or a cut build's VM (card L18g, review 593's M1), changed at the ID in the minutes
    the image takes: judged again just before its qm destroy, it is left as it is and nothing is built."""
    if judged:
        _cut_left(lab)
    else:
        lab.build()
    calls = len(lab.qm_calls())
    made = lab.made()
    real = template._fetched

    async def changed(*args, **named):
        await real(*args, **named)
        # Between the judgement and the removal, in the minutes the image takes: a person's change at the ID.
        change(lab)

    monkeypatch.setattr(template, "_fetched", changed)
    refused = _stopped(lab, None if judged else lab.settings(proxmox_template_cpu_type="x86-64-v3"))
    said = judged or "to differ from its settings"
    assert f"The guest at ID {TEMPLATE} changed after it was judged {said}" in refused, refused
    assert words in refused, refused
    assert lab.qm_calls()[calls:] == [] and lab.conf() and lab.made() == made
    assert lab.in_images() == [IMAGE_FILE]


def test_an_image_outside_the_debian_family_is_refused_by_name(lab) -> None:
    (lab.root / "os-release").write_text('NAME="Fedora Linux"\nID=fedora\n')
    refused = _stopped(lab)
    assert "is no Ubuntu or Debian image" in refused and "ID=fedora" in refused, refused
    assert lab.qm_calls() == [] and lab.customised() == [] and lab.in_images() == [IMAGE_FILE]


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        pytest.param(
            {"proxmox_template_image_checksum": judging.OPTIONS["proxmox_template_image_checksum"]},
            "with no proxmox_template_image_checksum of its own",
            id="a custom image with the default's checksum",
        ),
        pytest.param(
            {"proxmox_template_image_checksum": ""},
            "with no proxmox_template_image_checksum of its own",
            id="a custom image with no checksum",
        ),
        pytest.param(
            {"proxmox_template_image_checksum": f"md5:{'0' * 32}"},
            "proxmox_template_image_checksum is sha256:",
            id="a checksum of another kind",
        ),
        pytest.param(
            {"proxmox_template_image_checksum": f"sha256:{IMAGE_SHA}"},
            "so proxmox_template_image_checksum must be sha256:<the URL",
            id="a signature with no list to sign",
        ),
        pytest.param(
            {"proxmox_template_custom": "my-own-template"},
            "which is only read and cloned: no base template is built",
            id="a template of the person's own",
        ),
    ],
)
def test_what_cannot_be_built_is_refused_before_anything_is_read(lab, changes, words) -> None:
    refused = _stopped(lab, lab.settings(**changes))
    assert words in refused, refused
    assert lab.host.calls() == [] and lab.asked() == [] and lab.fetched() == []


def test_the_default_image_is_held_to_ubuntu_s_signed_list_beside_it(home) -> None:
    image = template._Image.of(_settings(), TEMPLATE)
    listed = str(template.OPTIONS["proxmox_template_image_checksum"]).removeprefix("sha256:")
    assert (image.url, image.checksum, image.signature) == (IMAGE, listed, f"{listed}.gpg")
    assert (image.directory, image.path) == (template.IMAGE_DIR, f"{template.IMAGE_DIR}/{IMAGE.rsplit('/', 1)[1]}")
    assert image.copy == f"{template.IMAGE_DIR}/agent-warehouse-{TEMPLATE}.img" and image.manage
    # A list of another server's is signed by none unless the settings name its signature, and "" turns Ubuntu's off.
    other = _settings(proxmox_template_image_url=SERVER, proxmox_template_image_checksum="sha256:https://example.org/S")
    assert template._Image.of(other, TEMPLATE).signature == ""
    assert template._Image.of(_settings(proxmox_template_image_signature=""), TEMPLATE).signature == ""
    # Without the guest agent, the download itself is imported and nothing is customised.
    plain = template._Image.of(_settings(proxmox_template_install_guest_agent=False), TEMPLATE)
    assert (plain.copy, plain.packages, plain.imported) == ("", (), plain.path)


@pytest.mark.parametrize(
    ("changes", "asked"),
    [
        pytest.param({"proxmox_template_image_signature": ""}, ["SHA256SUMS"], id="an unsigned list"),
        pytest.param(
            {"proxmox_template_image_signature": "", "proxmox_template_image_checksum": f"sha256:{IMAGE_SHA}"},
            [],
            id="the digest itself",
        ),
    ],
)
def test_an_unsigned_list_or_the_digest_itself_holds_the_image_alone(lab, changes, asked) -> None:
    built = lab.build(lab.settings(**changes))
    assert built.outcome == template.SAME and lab.record()["image"] == IMAGE_SHA
    assert lab.asked() == [f"/{LISTED_AT}/{name}" for name in asked]


CREATE = {
    "name": NAME,
    "ostype": "l26",
    "cpu": "host",
    "cores": 2,
    "memory": 2048,
    "bridge": "vmbr0",
    "uuid": "9a0e1c2d-3b4f-4a5b-8c6d-7e8f90a1b2c3",
    "notes": "agent-warehouse record (format 1)\nkind: template\nend of agent-warehouse record",
    "pool": ENGINE_POOL,
}


@pytest.mark.parametrize(
    ("made", "words"),
    [
        pytest.param(lambda: commands.create(TEMPLATE, **{**CREATE, "bridge": "vmbr0 --pool x"}), "bridge"),
        pytest.param(lambda: commands.create(TEMPLATE, **{**CREATE, "name": "-x"}), "name"),
        pytest.param(lambda: commands.create(TEMPLATE, **{**CREATE, "notes": "--delete 1"}), "notes"),
        pytest.param(lambda: commands.create(99, **CREATE), "guest's ID"),
        pytest.param(lambda: commands.import_disk(TEMPLATE, "local-lvm", "/var/../etc/img"), "absolute path"),
        pytest.param(lambda: commands.import_disk(TEMPLATE, "local-lvm", "images/x.img"), "absolute path"),
        pytest.param(lambda: commands.fetch("file:///etc/shadow", "/var/x.img"), "URL"),
        pytest.param(lambda: commands.fetch("https://a/x.img b", "/var/x.img"), "URL"),
        pytest.param(lambda: commands.removed("/var/lib/-rf"), "absolute path"),
        pytest.param(lambda: commands.install(["-y"]), "package"),
        pytest.param(lambda: commands.customised("/var/x.img", ["vim,bash"]), "package"),
        pytest.param(lambda: commands.config("pve/../x", TEMPLATE), "node"),
    ],
)
def test_each_value_a_command_takes_is_held_to_its_form(made, words) -> None:
    with pytest.raises(ValueError, match=words):
        made()


# ------------------------------------------------------------------------------------------- ensure (card E13) ----

# The run's lines, as run_aw gives them: what it says above its view and at its end.
DEPLOY_TEMPLATE = ("deploy", "--only", "template")


@dataclasses.dataclass
class Deploying:
    """A whole fleet against the fake (tests/unit/fleet_fixture.py), the engine's token held to its table with VM.Audit
    on /vms, its template the one this version builds, in the pool; and a refusing ssh first on a run's PATH, which
    answers no address and logs each call (tests/unit/aw_machine.py's unrouted.log)."""

    fleet: Fleet
    home: Path
    ssh: Path
    # The requests the fake had been sent, and the calls of the ssh, once the fleet was made: aw init's.
    since: int
    ssh_since: int

    def deploy(self, *words: str) -> subprocess.CompletedProcess[str]:
        """aw deploy <words>, standard input /dev/null: a run with no terminal, as an agent's or a script's."""
        return run_aw(*words, home=self.home, first_on_path=(self.ssh,), timeout=120)

    def sent(self) -> list[dict]:
        """Every request the engine's client sent the fake since the fleet was made."""
        return self.fleet.sent()[self.since :]

    def writes(self) -> list[dict]:
        return [entry for entry in self.sent() if entry["method"] != "GET"]

    def asked(self) -> list[list[str]]:
        """Each ssh the run started, its words."""
        return [entry["argv"] for entry in _json_lines(self.ssh / "unrouted.log")[self.ssh_since :]]

    def setting(self, name: str, value: object, *, layer: str = "fleet") -> None:
        """A setting written through its one writer into the layer its row keeps it in (the fleet's settings.yml, or
        the host's), as aw settings writes it."""
        where = paths.home(REPO)
        overrides.set(where, name, value, HOST, getattr(overrides.read(where, HOST), layer).digest)

    def record(self) -> dict:
        """The deploy's job's record."""
        found = [job.read() for job in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
        made = [record for record in found if record["verb"] == "deploy"]
        assert len(made) == 1, found
        return made[0]


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def deploying(home, tmp_path, pki, worker_fleet):
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        whole_fleet(home, base, directory, pki, template=worker_fleet)
        engine_grant(base, "/vms", "VM.Audit")
        token_id, secret = engine_token(directory)
        found = Fleet(base, directory, Token(token_id, Secret(secret)), pki)
        found.built()
        ssh = refusing_ssh(home)
        log = ssh / "unrouted.log"
        yield Deploying(found, home, ssh, len(found.sent()), len(_lines(log)))


def _ran(ran: subprocess.CompletedProcess[str], status: int) -> str:
    assert ran.returncode == status, f"exit {ran.returncode}\n--- stdout\n{ran.stdout}\n--- stderr\n{ran.stderr}"
    return ran.stdout + ran.stderr


@pytest.mark.parametrize(
    ("planted", "said"),
    [
        pytest.param(
            {"proxmox_template_vmid": FREE},
            f'The base template "{NAME}" is not on the host: no guest has its ID, {FREE}.',
        ),
        pytest.param(
            {"cpu": "kvm64"}, f'The base template "{NAME}" ({TEMPLATE}) differs from its settings: cpu kvm64 →'
        ),
    ],
    ids=["missing", "different"],
)
def test_a_run_with_no_terminal_and_no_root_ssh_refuses_before_anything_is_created(deploying, planted, said) -> None:
    if "cpu" in planted:
        deploying.fleet.plant(cpu=planted["cpu"])
    else:
        deploying.setting("proxmox_template_vmid", FREE, layer="host")
    output = _ran(deploying.deploy(*DEPLOY_TEMPLATE), EXITS["refused"])
    # The report's one sentence: what it has and what is wanted, that this run cannot build it and why, and the line.
    sentence = next(line.removeprefix("error: ") for line in output.splitlines() if line.startswith("error: "))
    assert sentence.startswith(said), sentence
    assert "This run cannot build it on pve: root SSH to the host does not answer with nobody asked (" in sentence
    assert sentence.endswith("and there is no terminal here to ask at. Run aw deploy --only template at a terminal.")
    # Nothing was created: the fake saw no write, and root SSH was asked once, in batch mode, to run nothing.
    assert deploying.writes() == [] and deploying.sent()
    asked = deploying.asked()
    assert len(asked) == 1 and asked[0][-1] == "timeout 30 true" and "BatchMode=yes" in asked[0], asked
    # NEXT STEPS' line is the command the sentence ends with, the printer's whole line (G6, review 77), and the run
    # held the fleet's lock alone, exclusively: it names no machine.
    record = deploying.record()
    assert record["next"] == [{"machine": None, "matter": "template", "line": "aw deploy --only template"}]
    assert record["locks"] == ["fleet:exclusive"]


def test_the_same_template_is_said_and_left_and_root_ssh_never_asked(deploying) -> None:
    output = " ".join(_ran(deploying.deploy(*DEPLOY_TEMPLATE), EXITS["done"]).split())
    assert f'The base template "{NAME}" ({TEMPLATE}) is as its settings would build it.' in output
    assert deploying.writes() == [] and deploying.asked() == []


def test_a_difference_kept_under_rebuild_false_is_said_not_built_and_nothing_cloned(deploying) -> None:
    deploying.fleet.plant(cpu="kvm64")
    deploying.setting("proxmox_template_rebuild", False)
    # The report as the run's summary says it, its lines wrapped.
    output = " ".join(_ran(deploying.deploy(*DEPLOY_TEMPLATE), EXITS["done"]).split())
    assert "differs from its settings: cpu kvm64 → host." in output
    assert (
        "It is kept as it is, since proxmox_template_rebuild is false: with it true, aw deploy --only template"
        in output
    )
    assert deploying.writes() == [] and deploying.asked() == []


def test_the_engine_s_template_with_no_cloud_init_drive_is_never_called_the_same(deploying) -> None:
    # A drive taken off by hand, which the judgement does not read (review 66 of G3, and E12's L4).
    deploying.fleet.plant(delete="ide2")
    output = _ran(deploying.deploy(*DEPLOY_TEMPLATE), EXITS["refused"])
    assert f'The base template "{NAME}" ({TEMPLATE}) has no cloud-init drive' in output
    assert "is as its settings would build it" not in output
    assert f"qm set {TEMPLATE} --ide2 {STORAGE}:cloudinit" in output and "run aw deploy --only template" in output
    assert deploying.writes() == [] and deploying.asked() == []


def test_a_vm_at_the_id_no_build_marked_is_handed_on_as_the_run_s_line_never_built_over(deploying) -> None:
    # alpha, in the pool, is no template, and its record is a VM's: no build marked it as its own (card L18g).
    deploying.fleet.member(9010)
    deploying.setting("proxmox_template_vmid", 9010, layer="host")
    output = _ran(deploying.deploy(*DEPLOY_TEMPLATE), EXITS["refused"])
    assert f'ID 9010 holds a VM, not the finished template "{NAME}": remove it (qm destroy 9010)' in output
    [step] = deploying.record()["next"]
    assert (step["matter"], step["line"]) == ("template", "aw deploy --only template")
    assert deploying.writes() == [] and deploying.asked() == []


class _Unlisted:
    """The engine's client where nothing is listed at the template's ID and the token may read it there: compare finds
    the template missing, by GETs alone, and nothing else is asked of it."""

    def resources(self, kind: str) -> tuple:
        return ()

    def permissions(self, path: str) -> SimpleNamespace:
        return SimpleNamespace(privileges=frozenset({judging.AUDIT}))

    def config(self, *_: object) -> None:
        raise AssertionError("nothing listed is read")


def _ensure(lab: Lab, at: runner.Target, *, terminal: bool) -> template.Compared:
    ctx = SimpleNamespace(job=lab.job, emit=lab.job.emit, cancelled=asyncio.Event(), stopping=threading.Event())
    host = SimpleNamespace(
        name="lab",
        client=_Unlisted(),
        pool=ENGINE_POOL,
        nic="net0",
        host_flag="",
        home=paths.home(REPO),
        layout=hosts.Layout(paths.home(REPO)),
        environ=dict(os.environ),
        fields=SimpleNamespace(ssh_user="root"),
    )
    ensured = template.ensure(ctx, host, lab.settings(), terminal=terminal, target=at)  # type: ignore[arg-type]
    return asyncio.run(ensured)


def test_with_root_ssh_answering_a_run_with_no_terminal_builds_it(lab, monkeypatch) -> None:
    seen: list[list[str]] = []
    real = runner.run

    async def recording(job, at, command, *more, **named):
        seen.append(list(command))
        return await real(job, at, command, *more, **named)

    monkeypatch.setattr(runner, "run", recording)
    built = _ensure(lab, target(lab.host), terminal=False)
    assert (built.outcome, built.identity) == (template.SAME, lab.identity())
    # One connection that runs nothing, then the build's own commands: the template created and converted.
    programs = [next(word for word in command if word != "env" and "=" not in word) for command in seen]
    assert programs[:2] == ["true", "pvesh"], programs
    assert [call[:2] for call in lab.qm_calls()][0] == ["create", str(TEMPLATE)]
    assert ["template", str(TEMPLATE)] in [call[:2] for call in lab.qm_calls()]
    assert lab.job.read()["next"] == []


def test_at_a_terminal_with_no_root_ssh_it_says_what_would_give_one_and_builds_nothing(lab, tmp_path) -> None:
    # An address no stand-in machine has: ssh answers "No route to host" with status 255.
    nowhere = runner.proxmox_host("203.0.113.250", "root", tmp_path / "cp")
    with pytest.raises(template.Refused) as refused:
        _ensure(lab, nowhere, terminal=True)
    sentence = str(refused.value)
    assert not isinstance(refused.value, template.Failed)
    assert sentence.startswith(f'The base template "{NAME}" is not on the host: no guest has its ID, {TEMPLATE}.')
    assert "It is not built: root SSH to lab as root does not answer with nobody asked (" in sentence
    assert "ssh-copy-id" in sentence and "ssh-agent" in sentence and "ssh_identity_file" in sentence
    assert sentence.endswith("then run aw deploy --only template again.") and "at a terminal" not in sentence
    assert lab.qm_calls() == [] and lab.reads() == [] and lab.fetched() == [] and lab.asked() == []


# ------------------------------------------------------------------------------------- the API's build ----

# The seed route's grants beside init's, as init's plan grants them (pve/privileges.py's SEED_ROUTE, card E17): the
# image and the seed on local, which takes iso and import, the disk on the fleet's storage.
SEED_PATHS = {"storage": "/storage/local", "node": "/nodes/pve", "pool": f"/pool/{ENGINE_POOL}"}
API_GRANTS = tuple((SEED_PATHS[kind], ",".join(held)) for kind, held in privileges.SEED_ROUTE)
API_IMAGE = b"the stock cloud image, as its vendor serves it\n" * 64
API_URL = "https://images.example/noble-server-cloudimg-amd64.img"
BUILD_JOB = "e16a0b1c2d3e4f50"


class _ApiRun:
    """What the API's build reads of its run: its job, what it says, its stop and its shield."""

    def __init__(self, said: list[tuple]) -> None:
        self.job = SimpleNamespace(id=BUILD_JOB)
        self.said = said
        self.cancelled = asyncio.Event()
        self.stopping = threading.Event()

    def emit(self, *line: object, **more: object) -> None:
        self.said.append(line)

    @contextlib.asynccontextmanager
    async def shield(self, reason: str):
        yield


@dataclasses.dataclass
class Api:
    """The fake, the engine's token granted init's and the seed route's privileges, served the image at API_URL; the
    host the build is sent to, its client a Files; and what the run said."""

    fleet: Fleet
    host: SimpleNamespace
    said: list[tuple]

    def settings(self, **changes: object) -> dict[str, object]:
        given = {
            "proxmox_template_vmid": FREE,
            "proxmox_template_image_url": API_URL,
            "proxmox_template_image_checksum": f"sha256:{hashlib.sha256(API_IMAGE).hexdigest()}",
            "proxmox_template_image_signature": "",
        }
        return _settings(**{**given, **changes})

    def build(self, settings: dict[str, object] | None = None, **named: object) -> template.Compared:
        given = self.settings() if settings is None else settings
        run = _ApiRun(self.said)
        return asyncio.run(template.build_by_api(run, self.host, given, **named))  # type: ignore[arg-type]

    def cut(self) -> tuple[BaseException | None, float]:
        """A build whose run is stopped as a first Ctrl-C stops it, once its build VM was started: what the build
        raised, and how long it went on after the stop."""
        run = _ApiRun(self.said)

        async def cut() -> tuple[BaseException | None, float]:
            building = template.build_by_api(run, self.host, self.settings())  # type: ignore[arg-type]
            task = asyncio.ensure_future(building)
            while not task.done() and not any(each["path"].endswith("/status/start") for each in self.fleet.sent()):
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.1)
            run.stopping.set()
            run.cancelled.set()
            stopped = time.monotonic()
            try:
                await task
            except BaseException as error:
                return error, time.monotonic() - stopped
            return None, time.monotonic() - stopped

        return asyncio.run(cut())

    def writes(self) -> list[tuple[str, str]]:
        """Every request but a GET the engine's client sent, its method and its path below /api2/json."""
        sent = self.fleet.sent()
        return [(each["method"], each["path"].removeprefix("/api2/json/")) for each in sent if each["method"] != "GET"]

    def compare(self, settings: dict[str, object]) -> template.Compared:
        """compare's judgement now, by a client of its own (Fleet.compare holds every request the fake was sent)."""
        with Proxmox(self.fleet.base, pin.kept(self.fleet.pki["ca"]), self.fleet.token) as client:
            return template.compare(client, settings, pool=ENGINE_POOL, host_flag="")

    def kept(self) -> list[str]:
        files = self.fleet.directory / "pve" / "files.json"
        return sorted(json.loads(files.read_text())) if files.exists() else []

    def guests(self) -> set[int]:
        return {entry["vmid"] for entry in _pve(self.fleet.base, "GET", "cluster/resources", type="vm")["data"]}


@pytest.fixture
def api(tmp_path, pki, home, monkeypatch, request):
    """The fake as Api gives it, the seal powering a VM booted from its seed off on its second read of its status, its
    agent answering from the first; the host lab's host.yml, which made is recorded in; the build's deadline and its
    polls short, and the host's template section a section of no lock (the lock is build's, held by E12's tests).
    Indirectly given grants, those of the seed route's alone."""
    import contextlib

    from claude_vm.pve.storage import Files

    @contextlib.asynccontextmanager
    async def section(ctx, name):
        yield

    monkeypatch.setattr(locks, "section", section)
    monkeypatch.setattr(template, "DEADLINE", 0.4)
    monkeypatch.setattr(template, "POLL", 0.05)
    monkeypatch.setattr(template, "ASK", 0.05)
    with_port(9, "lab")
    certificate = (pki["cert"], pki["key"])
    for base in fake_fleet(tmp_path, engine=True, certificate=certificate, enforce=True):
        engine_grant(base, "/vms", "VM.Audit")
        engine_grant(base, f"/storage/{STORAGE}", ",".join(sorted(privileges.needed("storage"))))
        engine_grant(base, "/sdn/zones/localnetwork/vmbr0", ",".join(sorted(privileges.needed("bridge"))))
        for path, held in getattr(request, "param", API_GRANTS):
            engine_grant(base, path, held)
        _pve(base, "PUT", "fake/agent-ready-after", polls=0)
        _pve(base, "PUT", "fake/seal", after=1)
        image = tmp_path / "image.img"
        image.write_bytes(API_IMAGE)
        _pve(base, "PUT", "fake/served", url=API_URL, path=str(image))
        token_id, secret = engine_token(tmp_path)
        token = Token(token_id, Secret(secret))
        with Files(base, pin.kept(pki["ca"]), token) as client:
            host = SimpleNamespace(
                name="lab",
                client=client,
                pool=ENGINE_POOL,
                nic="net0",
                user="dev",
                host_flag="",
                layout=hosts.Layout(paths.home(REPO)),
                environ={},
            )
            yield Api(Fleet(base, tmp_path, token, pki), host, [])


def test_the_api_s_build_makes_the_template_compare_finds_as_its_settings_would_build_it(api) -> None:
    """Card E16's sequence, against the fake held to the engine's table: the files looked for on their storage first,
    the image fetched there and the seed uploaded, the VM created from them in the pool with the run's line, given the
    build's record, started, waited on until it powered itself off, its seed swapped for a cloud-init drive, given the
    template's record and converted; then compare finds it the same as its settings would build it, every field E12's
    build is judged by among them, and status's judgement too. A second build sends nothing; one after the template
    alone was removed puts no file again; a difference is not rebuilt through the API."""
    settings = api.settings()
    built = api.build(settings)
    digest = hashlib.sha256(API_IMAGE).hexdigest()
    at = f"nodes/pve/qemu/{FREE}"
    (image,) = (name for name in api.kept() if name.startswith("local:import/"))
    (seed_volume,) = (name for name in api.kept() if name.startswith("local:iso/"))
    assert image == f"local:import/aw-image-{digest}.qcow2"
    sent = api.fleet.sent()
    writes = [i for i, each in enumerate(sent) if each["method"] != "GET"]

    def first(method: str, ending: str) -> int:
        return next(i for i, each in enumerate(sent) if each["method"] == method and each["path"].endswith(ending))

    files = [first("POST", "/storage/local/download-url"), first("POST", "/storage/local/upload")]
    swapped = next(i for i, each in enumerate(sent) if each["method"] == "PUT" and "ide2" in each["params"])
    recorded = next(
        i
        for i, each in enumerate(sent)
        if each["method"] == "PUT" and (block.parse(each["params"].get("description")) or {}).get("kind") == "template"
    )
    # The files before the create, the swap after the start, the template's record before the template's POST, last.
    assert max(files) < first("POST", "/nodes/pve/qemu") and first("POST", f"/{at}/status/start") < swapped
    assert recorded < first("POST", f"/{at}/template") == writes[-1]
    looked = next(i for i, each in enumerate(sent) if each["path"].endswith("/storage/local/content"))
    assert looked < next(i for i, each in enumerate(sent) if each["method"] == "POST")
    create = next(each["params"] for each in sent if each["path"].endswith("/nodes/pve/qemu"))
    assert create["ide2"] == f"{seed_volume},media=cdrom"
    assert create["scsi0"] == f"{STORAGE}:0,import-from={image},discard=on"
    assert "tags" not in create and create["description"] == ownership.build_notes(BUILD_JOB)
    swap = [each["params"] for each in sent if each["method"] == "PUT" and "ide2" in each["params"]]
    assert [(each["ide2"], each["ipconfig0"], bool(each["digest"])) for each in swap] == [
        (f"{STORAGE}:cloudinit", "ip=dhcp", True)
    ]
    assert (built.outcome, built.template_id, built.identity) == (template.SAME, FREE, api.fleet.identity(FREE))
    assert api.compare(settings).outcome == template.SAME and api.fleet.judged(settings).outcome == template.SAME
    config = api.fleet.config(FREE)
    assert config["ide2"] == f"{STORAGE}:vm-{FREE}-cloudinit,media=cdrom" and config["template"] == 1
    assert ",discard=on," in config["scsi0"]
    assert block.parse(config["description"]) == {
        "kind": "template",
        "uuid": api.fleet.identity(FREE),
        "job": BUILD_JOB,
        "build": str(template.BUILD),
        "image": digest,
        "image_url": API_URL,
        "packages": ("qemu-guest-agent",),
    }
    made = [(one.what, one.id) for one in hosts.Layout(paths.home(REPO)).fields("lab").made]
    assert made == [("volume", image), ("volume", seed_volume), ("template", str(FREE))]
    assert any("was built" in str(line) for line in api.said)
    before = len(api.writes())
    assert api.build(settings).outcome == template.SAME and len(api.writes()) == before
    _pve(api.fleet.base, "DELETE", f"nodes/pve/qemu/{FREE}")
    assert FREE not in api.guests() and api.build(settings).outcome == template.SAME
    again = [path for _, path in api.writes()[before:]]
    assert again and not [path for path in again if path.endswith(("/download-url", "/upload"))], again
    before = len(api.writes())
    api.fleet.plant(FREE, cpu="kvm64")
    with pytest.raises(template.Refused, match="Through the API it is not removed to be built again"):
        api.build(settings)
    assert len(api.writes()) == before


@pytest.mark.parametrize("route", ["download", "upload"])
def test_through_the_api_an_image_not_the_one_its_checksum_names_is_refused_and_nothing_made(
    api, tmp_path, route
) -> None:
    """Proxmox holds the image to the digest the computer worked out, fetched or uploaded: one that differs is kept
    nowhere, no VM is made, and the sentence names the digest."""
    wrong = "0" * 64
    named = {} if route == "download" else {"image_file": str(tmp_path / "image.img")}
    with pytest.raises(template.Refused) as refused:
        api.build(api.settings(proxmox_template_image_checksum=f"sha256:{wrong}"), **named)
    assert not isinstance(refused.value, template.Failed)
    assert f"is not the file its SHA-256 names ({wrong})" in str(refused.value), refused.value
    assert api.kept() == [] and FREE not in api.guests()
    assert ("POST", "nodes/pve/qemu") not in api.writes()


@pytest.mark.parametrize(
    ("seal", "agent", "says"),
    [
        (-1, 0, "did not power itself off within 0.00666667 minutes"),
        (1, 1000, "it powered itself off, but its guest agent never answered"),
    ],
)
def test_through_the_api_a_build_vm_that_never_stops_or_whose_agent_never_answered_is_removed(
    api, seal, agent, says
) -> None:
    """Past the deadline, or stopped with no answer from its agent, the build VM is never made a template: it is
    removed, and the run says what to look at; the files stay on their storage for the next build."""
    _pve(api.fleet.base, "PUT", "fake/seal", after=seal)
    _pve(api.fleet.base, "PUT", "fake/agent-ready-after", polls=agent)
    with pytest.raises(template.Failed) as failed:
        api.build()
    said = str(failed.value)
    assert says in said and f"the build VM (VMID {FREE}) was removed." in said, said
    assert FREE not in api.guests() and len(api.kept()) == 2
    assert ("POST", f"nodes/pve/qemu/{FREE}/template") not in api.writes()


def test_through_the_api_an_agent_that_answers_briefly_before_the_stop_is_caught_and_a_dropped_read_is_not_yet(
    api, monkeypatch
) -> None:
    """Review 472, 3 and 7: until it answers, the agent is asked again without waiting POLL, so an agent that answers
    for a moment between two of POLL's turns, as X8's did before the seal's stop, is caught; and a status read or an
    agent call whose connection was dropped on each of the transport's tries is not yet, never the build's end."""
    monkeypatch.setattr(template, "DEADLINE", 10.0)
    monkeypatch.setattr(template, "POLL", 0.9)
    monkeypatch.setattr(transport, "PAUSES", (0.01,))
    _pve(api.fleet.base, "PUT", "fake/seal", after=0, ready=0.3, until=0.8, off=1.0)
    from claude_vm.pve.storage import Files

    start = Files.start

    def started(self, vm, stop=None):
        task = start(self, vm, stop)
        for suffix in ("status/current", "network-get-interfaces"):
            for _ in range(transport.ATTEMPTS):
                _pve(api.fleet.base, "PUT", "fake/drop", suffix=suffix, methods="GET")
        return task

    monkeypatch.setattr(Files, "start", started)
    assert api.build().outcome == template.SAME
    assert ("POST", f"nodes/pve/qemu/{FREE}/template") in api.writes()


@pytest.mark.parametrize("kind", ["create", "template"])
def test_through_the_api_a_create_or_a_conversion_whose_end_was_not_seen_says_what_is_at_its_id(
    api, monkeypatch, kind
) -> None:
    """Review 472, 2 and 6: a create's task answered is in made at once, and where its follow fails, its VM is removed,
    never "Nothing was built"; a conversion whose follow fails leaves the template, said, never "removed"."""
    from claude_vm.pve.storage import Files

    real = Files.follow

    def follow(self, task, deadline=None, stop=None):
        status = real(self, task, deadline, stop)
        if task.kind == kind:
            raise Unreachable("the connection was dropped while its task was followed")
        return status

    monkeypatch.setattr(Files, "follow", follow)
    with pytest.raises(template.Failed) as failed:
        api.build()
    said = str(failed.value)
    made = [(one.what, one.id) for one in hosts.Layout(paths.home(REPO)).fields("lab").made]
    assert "Nothing was built" not in said and ("template", str(FREE)) in made, said
    if kind == "create":
        assert f"the build VM (VMID {FREE}) was removed." in said and FREE not in api.guests(), said
    else:
        assert f"VMID {FREE} holds a template now: " in said and "removed" not in said and FREE in api.guests(), said


def test_through_the_api_a_run_stopped_while_its_build_vm_runs_removes_it_at_once(api, monkeypatch) -> None:
    """Review 472, 1: a first Ctrl-C during the wait acts at once, not at the deadline: the build VM is said to be
    removed, removed, and the cut raised again; the files stay."""
    monkeypatch.setattr(template, "DEADLINE", 5.0)
    _pve(api.fleet.base, "PUT", "fake/seal", after=-1)
    error, after = api.cut()
    assert isinstance(error, asyncio.CancelledError), error
    assert after < 4.0 and FREE not in api.guests() and len(api.kept()) == 2
    lines = [str(line) for line in api.said]
    assert any(template.CUT.format(vmid=FREE) in line for line in lines), lines
    assert any(f"The build VM (VMID {FREE}) was removed." in line for line in lines), lines


# ------------------------------------------------------------------------------------------ the seed route ----


def _seed_route(api: Api, *, terminal: bool, **changes: object) -> template.Compared:
    """ensure on the seed route (card E17), its files on local, as deploy's template stage runs it."""
    settings = api.settings(**{"proxmox_template_route": "api", "proxmox_template_file_storage": "local", **changes})
    ensured = template.ensure(_ApiRun(api.said), api.host, settings, terminal=terminal)  # type: ignore[arg-type]
    return asyncio.run(ensured)


# The seed route's grant but VM.Config.Network on the pool, review 479's P4.
PARTIAL = tuple((path, held.replace(",VM.Config.Network", "")) for path, held in API_GRANTS)
AUDIT_ALONE = (("/storage/local", "Datastore.Audit"),)


def test_on_the_seed_route_a_run_with_no_terminal_and_the_grant_builds_it_and_rebuilds_a_difference(
    api, monkeypatch
) -> None:
    """With nobody there and the grant, a missing template is built; a difference is then rebuilt at the same ID, the
    old template removed by ownership.replaced inside the host's template section held exclusively, let go before the
    build takes it; the seed the new one was not built from left on the storage and said by its volume ID. A run that
    judged before that rebuild finds it inside the section, and removes nothing (review 485, 3)."""
    built = _seed_route(api, terminal=False)
    assert (built.outcome, built.template_id) == (template.SAME, FREE)
    (first_seed,) = (name for name in api.kept() if name.startswith("local:iso/"))
    order: list[tuple[str, ...]] = []

    @contextlib.asynccontextmanager
    async def section(ctx, name, *, shared=False):
        order.append(("enter", name, str(shared)))
        yield
        order.append(("leave", name))

    def delete(original):
        def recorded(*given, **named):
            order.append(("DELETE",))
            return original(*given, **named)

        return recorded

    monkeypatch.setattr(locks, "section", section)
    monkeypatch.setattr(Proxmox, "delete", delete(Proxmox.delete))
    jq = ("qemu-guest-agent", "jq")
    seeded = {"proxmox_template_route": "api", "proxmox_template_file_storage": "local"}
    stale = api.compare(api.settings(proxmox_template_customize_packages=jq))
    again = _seed_route(api, terminal=False, proxmox_template_customize_packages=jq)
    assert again.outcome == template.SAME and again.identity != built.identity
    held = [("enter", "template-lab", "False"), ("DELETE",), ("leave", "template-lab")]
    assert order == [*held, ("enter", "template-lab", "False"), ("leave", "template-lab")], order
    given = api.settings(**seeded, proxmox_template_customize_packages=jq)
    late = template._by_api(_ApiRun(api.said), api.host, given, stale, "local")  # type: ignore[arg-type]
    assert asyncio.run(late).identity == again.identity and order.count(("DELETE",)) == 1, order
    assert api.fleet.config(FREE)["template"] == 1 and len(api.kept()) == 3
    said = " ".join(str(line) for line in api.said)
    assert f"stay where they are, since the token may not delete what it put there: {first_seed}." in said, said
    assert "It was removed, to be built again at the same ID." in said, said


def test_on_the_seed_route_a_rebuild_that_would_refuse_or_a_template_changed_since_keeps_the_old_one(api) -> None:
    """Review 479, 2 and 7, and 485, 3: packages without the agent, or a checksum list that cannot be fetched, refuse
    with the old template kept, nothing uploaded; and a template judged by another UUID than the one at its ID now is
    not removed."""
    built = _seed_route(api, terminal=False)
    kept = api.kept()
    with pytest.raises(template.Refused) as refused:
        _seed_route(api, terminal=False, proxmox_template_install_guest_agent=False)
    assert str(refused.value) == template.NO_AGENT and api.kept() == kept and FREE in api.guests()
    jq, unfetched = ("qemu-guest-agent", "jq"), "sha256:https://127.0.0.1:9/SHA256SUMS"
    with pytest.raises(template.Refused) as refused:
        _seed_route(
            api, terminal=False, proxmox_template_customize_packages=jq, proxmox_template_image_checksum=unfetched
        )
    assert not isinstance(refused.value, template.Failed), refused.value
    assert api.kept() == kept and FREE in api.guests()
    settings = api.settings(proxmox_template_customize_packages=jq)
    found = dataclasses.replace(api.compare(settings), identity="00000000-0000-4000-8000-000000000000")
    base = judging.Base.of(settings, pool=ENGINE_POOL, host_flag="")
    with pytest.raises(template.Refused, match="is another than the one judged"):
        template._replace(api.host, base, found)  # type: ignore[arg-type]
    assert not [each for each in api.writes() if each[0] == "DELETE"], api.writes()
    assert api.compare(settings).identity == built.identity


@pytest.mark.parametrize(
    ("api", "terminal", "named"),
    [((), True, "local"), (PARTIAL, False, "local"), (AUDIT_ALONE, False, "")],
    ids=["terminal", "nobody, partly granted", "no storage named"],
    indirect=["api"],
)
def test_on_the_seed_route_without_the_grant_nothing_is_created_and_the_sentence_names_what_builds_it(
    api, terminal, named
) -> None:
    """Every privilege the token lacks named with its path, and nothing else of the grant; init the line that gives it,
    at a terminal or with nobody there (review 479, 4 and 5); with no storage named, the setting to set first, since
    init grants on the one it names alone (review 485, 2)."""
    with pytest.raises(template.Refused) as refused:
        _seed_route(api, terminal=terminal, proxmox_template_file_storage=named)
    said = str(refused.value)
    wanted = [f"{name} on {SEED_PATHS[kind]}" for kind, held in privileges.SEED_ROUTE for name in held]
    lacking = wanted if terminal else [f"VM.Config.Network on /pool/{ENGINE_POOL}"]
    if named:
        assert [each for each in wanted if each in said] == lacking, said
    else:
        assert "proxmox_template_file_storage names no storage" in said and "aw settings" in said, said
        assert "The token would put them on local, where it lacks the seed route's grant" in said, said
    assert ("aw init offers it" if terminal else "aw init") in said, said
    assert ("next", None, "aw init") in api.said and ("deploy --only template" in said) == terminal, api.said
    assert api.writes() == [] and api.kept() == [] and FREE not in api.guests()


def test_on_the_seed_route_an_unnamed_storage_is_never_the_one_for_vm_disks(api) -> None:
    """Review 485, 2: with the grant on local and local the disks' storage, nothing is built there: the setting is
    asked for."""
    with pytest.raises(template.Refused) as refused:
        _seed_route(api, terminal=False, proxmox_template_file_storage="", proxmox_storage="local")
    said = str(refused.value)
    assert "is local, the one for VM disks (proxmox_storage)" in said and "aw settings" in said, said
    assert api.writes() == [] and api.kept() == [] and FREE not in api.guests()


def test_on_the_seed_route_a_refusal_once_the_build_began_is_a_failure(api, monkeypatch) -> None:
    """Review 485, 1: build_by_api's refusal once its work began, a put refused here, is Failed, with no NEXT STEPS
    line of a run that made nothing."""

    def refused(*given: object, **named: object) -> None:
        raise template.Refused("the put was refused")

    monkeypatch.setattr(template, "_put", refused)
    with pytest.raises(template.Failed, match="the put was refused"):
        _seed_route(api, terminal=False)
    assert not [each for each in api.said if each[0] == "next"], api.said


def test_a_cut_build_s_vm_whose_run_still_runs_is_refused_by_foreseen_before_anything_is_asked(
    api, monkeypatch
) -> None:
    """Review 593's FE: on the SSH route, what control asks its yes by (foreseen) refuses a cut build's VM whose run
    still runs, as the build would, before root SSH is tried or anything asked."""
    running = jobs.create(paths.jobs_dir(paths.home(REPO)), "deploy", "deploy", "lab", [], {"kind": "terminal"}, True)
    api.fleet.plant(9010, name=NAME, description=_marked(api.fleet.identity(9010), running.id))
    api.fleet.member(9010)
    host = SimpleNamespace(**vars(api.host), home=paths.home(REPO))

    async def standing(*args: object) -> None:
        raise AssertionError("root SSH was tried")

    monkeypatch.setattr(template, "_standing", standing)
    try:
        with pytest.raises(template.Refused, match="since that run still runs: where no build runs, remove it"):
            asyncio.run(template.foreseen(_ApiRun([]), host, api.settings(proxmox_template_vmid=9010), terminal=True))
    finally:
        jobs.drop(running)
    assert api.writes() == []


def test_on_the_seed_route_a_cut_build_s_vm_is_refused_with_the_way_on_and_nothing_sent(api) -> None:
    """Card L18g: the VM a cut build left at the ID, marked as a run's build, is not removed through the API: the run
    refuses before anything is sent, naming qm destroy and the SSH route."""
    api.fleet.plant(9010, name=NAME, description=_marked(api.fleet.identity(9010), BUILD_JOB))
    api.fleet.member(9010)
    with pytest.raises(template.Refused) as refused:
        _seed_route(api, terminal=False, proxmox_template_vmid=9010)
    said = str(refused.value)
    assert not isinstance(refused.value, template.Failed) and "left when it was cut short" in said
    assert said.endswith("remove it (qm destroy 9010), or set proxmox_template_route to ssh. Nothing was built.")
    assert api.writes() == []
