"""The Proxmox client's storage calls (lib/claude_vm/pve/storage.py, card B15; §16.5), the seed route's, against the
fake Proxmox (tests/molecule/fake_pve_api.py) through harness.fake_fleet with the engine's token held to its table
(enforce), as experiment 8 found them on Proxmox VE 9.2.27 (X8, 2026-12-14): an upload of a file larger than one of
the transport's chunks arrives whole, its fields in pveproxy's order, and a VM is created with its disk imported from
it; a wrong digest fails the file's task once the file is whole, Mismatch, and keeps nothing; a token without the
storage's privilege is Denied, an upload too large to read first Cut, its connection closed in its body, and tags in a
create are refused in its task; a dropped upload is the transport's Unknown and is never sent again; and every value is
held to its form before anything is sent."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path

import pytest
from harness import ENGINE_POOL, FAKES, _pve, _pve_requests, engine_grant, engine_token, fake_fleet, load_module
from pki import proxmox_pki

from claude_vm.pve import answers, pin, privileges, storage
from claude_vm.pve.client import Denied, Token
from claude_vm.pve.storage import Cut, Files, Mismatch
from claude_vm.secret import Secret
from claude_vm.vendors.transport import CHUNK, Unknown

EACH_WORKER = {"pki"}
NODE, FILES, DISKS, BRIDGE = "pve", "local", "local-lvm", "vmbr0"
# What the seed route grants on the file storage and the node, beside init's (E17), each as X8 read it.
SEED_GRANTS = (
    (f"/storage/{FILES}", "Datastore.AllocateTemplate,Datastore.AllocateSpace,Datastore.Audit"),
    (f"/nodes/{NODE}", "Sys.AccessNetwork"),
)
WRONG = "0" * 64


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


def _host(directory: Path, pki: dict, grants=SEED_GRANTS):
    """The fake with the engine's token held to its table, granted init's defaults and grants; yields its URL and the
    client."""
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        engine_grant(base, "/vms", "VM.Audit")
        engine_grant(base, f"/storage/{DISKS}", ",".join(sorted(privileges.needed("storage"))))
        engine_grant(base, f"/sdn/zones/localnetwork/{BRIDGE}", ",".join(sorted(privileges.needed("bridge"))))
        for path, held in grants:
            engine_grant(base, path, held)
        token_id, secret = engine_token(directory)
        with Files(base, pin.kept(pki["ca"]), Token(token_id, Secret(secret))) as client:
            yield base, client


def _file(directory: Path, name: str, size: int) -> tuple[Path, str]:
    data = os.urandom(size)
    made = directory / name
    made.write_bytes(data)
    return made, hashlib.sha256(data).hexdigest()


def _kept(directory: Path) -> dict:
    found = directory / "pve" / "files.json"
    return json.loads(found.read_text()) if found.exists() else {}


def _sent(directory: Path, method: str, ending: str) -> list[dict]:
    return [
        entry
        for entry in _pve_requests(directory)
        if entry["agent"] == pin.USER_AGENT and entry["method"] == method and entry["path"].endswith(ending)
    ]


def test_an_upload_larger_than_a_chunk_arrives_whole_and_a_vm_is_created_from_it(tmp_path, pki) -> None:
    image, digest = _file(tmp_path, "seed.qcow2", 3 * CHUNK + 17)
    for base, client in _host(tmp_path, pki):
        task = client.upload(NODE, FILES, "import", image, digest)
        assert (task.kind, task.vmid, task.volume) == ("upload", 0, f"{FILES}:import/seed.qcow2")
        assert client.follow(task).ok
        given = {"memory": 2048, "net0": f"virtio,bridge={BRIDGE}"}
        made = client.create_from_import(NODE, 9030, ENGINE_POOL, "seed", DISKS, task.volume, config=given)
        assert client.follow(made).ok
        config = _pve(base, "GET", f"nodes/{NODE}/qemu/9030/config")["data"]
    assert (tmp_path / "pve" / "files" / FILES / "import" / "seed.qcow2").read_bytes() == image.read_bytes()
    assert _kept(tmp_path)[task.volume]["sha256"] == digest
    assert config["scsi0"].startswith(f"{DISKS}:vm-9030-disk-0,") and "tags" not in config
    assert [entry["params"].get("pool") for entry in _sent(tmp_path, "POST", f"nodes/{NODE}/qemu")] == [ENGINE_POOL]


def test_a_wrong_digest_is_a_mismatch_and_keeps_nothing(tmp_path, pki) -> None:
    image, digest = _file(tmp_path, "seed.qcow2", CHUNK + 1)
    for base, client in _host(tmp_path, pki):
        with pytest.raises(Mismatch) as uploaded:
            client.follow(client.upload(NODE, FILES, "import", image, WRONG))
        url = "https://images.example/seed.qcow2"
        _pve(base, "PUT", "fake/served", url=url, path=str(image))
        with pytest.raises(Mismatch) as fetched:
            client.follow(client.download_url(NODE, FILES, url, "seed.qcow2", WRONG))
        assert _kept(tmp_path) == {}
        assert client.follow(client.download_url(NODE, FILES, url, "seed.qcow2", digest)).ok
    for failed in (uploaded.value, fetched.value):
        assert failed.error == f"checksum mismatch: got '{digest}' != expect '{WRONG}'", failed.error
        assert f"{FILES}:import/seed.qcow2" in str(failed)
    assert list(_kept(tmp_path)) == [f"{FILES}:import/seed.qcow2"]


def test_a_token_without_the_storage_s_privilege_is_denied_and_a_large_upload_cut(tmp_path, pki) -> None:
    small, small_digest = _file(tmp_path, "seed.iso", 4096)
    large, large_digest = _file(tmp_path, "seed.qcow2", 24 * 1024 * 1024)
    grants = ((f"/storage/{FILES}", "Datastore.AllocateSpace,Datastore.Audit"), (f"/nodes/{NODE}", "Sys.AccessNetwork"))
    for _, client in _host(tmp_path, pki, grants):
        with pytest.raises(Denied) as fetched:
            client.download_url(NODE, FILES, "https://images.example/seed.qcow2", "seed.qcow2", large_digest)
        with pytest.raises(Denied) as read_first:
            client.upload(NODE, FILES, "iso", small, small_digest)
        with pytest.raises(Cut) as cut:
            client.upload(NODE, FILES, "import", large, large_digest)
        form = {"vmid": 9031, "pool": ENGINE_POOL, "tags": "aw"}
        made = client._send("POST", f"nodes/{NODE}/qemu", 9031, form=form, newid=9031)
        with pytest.raises(Denied) as tagged:
            client.follow(answers.task(made, NODE, "create", 9031))
    assert fetched.value.status == read_first.value.status == 403
    assert f"/storage/{FILES}" in str(cut.value) and "Datastore.AllocateTemplate" in str(cut.value)
    assert (tagged.value.path, tagged.value.privileges) == ("/vms/9031", "VM.Config.Options")
    assert _kept(tmp_path) == {} and len(_sent(tmp_path, "POST", "/upload")) == 2


def test_a_dropped_upload_is_unknown_and_is_not_sent_again(tmp_path, pki) -> None:
    image, digest = _file(tmp_path, "seed.qcow2", 2 * CHUNK)
    grants = (*SEED_GRANTS, (f"/storage/{FILES}", "Datastore.Allocate"))
    for base, client in _host(tmp_path, pki, grants):
        _pve(base, "PUT", "fake/drop", suffix="/upload")
        with pytest.raises(Unknown) as dropped:
            client.upload(NODE, FILES, "import", image, digest)
        assert not isinstance(dropped.value, Cut)
        volume = f"{FILES}:import/seed.qcow2"
        assert list(_kept(tmp_path)) == [volume]
        assert client.follow(client.remove(NODE, FILES, volume)).ok
    assert len(_sent(tmp_path, "POST", "/upload")) == 1 and _kept(tmp_path) == {}
    assert [entry["path"] for entry in _sent(tmp_path, "DELETE", "seed.qcow2")] == [
        f"/api2/json/nodes/{NODE}/storage/{FILES}/content/local%3Aimport%2Fseed.qcow2"
    ]


def test_each_value_is_held_to_its_form_before_anything_is_sent(tmp_path) -> None:
    image, digest = _file(tmp_path, "seed.img", 16)
    client = Files("https://127.0.0.1:9", pin.kept(None), Token("agent-warehouse@pve!aw", Secret("s")))
    disk, pool = "local:import/a.raw", ENGINE_POOL
    refused = [
        lambda: client.upload(NODE, FILES, "import", image, digest),
        lambda: client.upload(NODE, FILES, "import", image, digest.upper(), file_name="seed.qcow2"),
        lambda: client.upload(NODE, "local/../x", "import", image, digest, file_name="seed.qcow2"),
        lambda: client.download_url(NODE, FILES, "file:///etc/passwd", "seed.qcow2", digest),
        lambda: client.download_url(NODE, FILES, "https://x/seed.qcow2", "../seed.qcow2", digest),
        lambda: client.create_from_import(NODE, 9030, pool, "seed", DISKS, "local:iso/seed.iso"),
        lambda: client.create_from_import(NODE, 9030, pool, "seed", DISKS, "local:import/seed.ova"),
        lambda: client.create_from_import(NODE, 99, pool, "seed", DISKS, disk),
        lambda: client.create_from_import(NODE, 9030, pool, "seed", DISKS, disk, cdrom="x"),
        lambda: client.create_from_import(NODE, 9030, pool, "seed", DISKS, disk, config={"args": "x"}),
        lambda: client.create_from_import(NODE, 9030, pool, "seed", DISKS, disk, config={"cores": "1\n"}),
        lambda: client.remove(NODE, FILES, "local-lvm:import/seed.qcow2"),
        lambda: client._request("DELETE", f"nodes/{NODE}/storage/{FILES}/content", last="local:import/../x"),
    ]
    for call in refused:
        with pytest.raises(ValueError):
            call()
    with pytest.raises(ValueError) as tagged:
        client.create_from_import(NODE, 9030, pool, "seed", DISKS, disk, config={"tags": "aw"})
    assert str(tagged.value) == storage.TAGS_AFTER


def test_an_upload_s_body_is_its_fields_in_pveproxy_s_order_then_the_file_and_whole_once_read() -> None:
    data = os.urandom(CHUNK + 5)
    body = storage._Body("import", WRONG, "seed.qcow2", io.BytesIO(data), len(data))
    read = b""
    while piece := body.read(1000):
        read += piece
    assert body.whole and len(read) == body.length
    assert re.findall(rb'; name="([^"]+)"', read) == [b"content", b"checksum-algorithm", b"checksum", b"filename"]
    tail = f"\r\n--{body.boundary}--\r\n".encode()
    assert read.endswith(b'filename="seed.qcow2"\r\nContent-Type: application/octet-stream\r\n\r\n' + data + tail)
    short = storage._Body("import", WRONG, "seed.qcow2", io.BytesIO(data[:10]), len(data))
    assert len(short.read(-1)) < short.length and not short.whole


def test_the_storage_rows_are_the_calls_and_none_the_seed_route_asks_is_granted_by_init() -> None:
    """Both ways: each method of Files' own that sends a request is a row of STORAGE_CALLS, and each row is one of
    them; each privilege is one Proxmox VE 9 defines; a file's privileges are none of init's (needed reads CALLS
    alone); and the removal's encoded volume is one segment of its route."""
    public = {name for name, member in vars(Files).items() if callable(member) and not name.startswith("_")}
    assert {call.name for call in privileges.STORAGE_CALLS} == public - {"follow"}
    assert all(set(call.kinds) <= {*privileges.KINDS, *privileges.STORAGE_KINDS} for call in privileges.STORAGE_CALLS)
    named = {privilege for call in privileges.STORAGE_CALLS for privilege in call.privileges}
    cli = load_module(FAKES / "fake_pve_cli.py", register=False)
    assert named <= {*cli.COMMON, *cli.BY_MAJOR[9]}, named - {*cli.COMMON, *cli.BY_MAJOR[9]}
    granted = frozenset().union(*(privileges.needed(kind) for kind in privileges.KINDS))
    assert {"Datastore.AllocateTemplate", "Sys.AccessNetwork", "Datastore.Allocate"}.isdisjoint(granted)
    removal = f"/nodes/{NODE}/storage/{FILES}/content/local%3Aimport%2Fseed.qcow2"
    placed = privileges.for_request("DELETE", removal, privileges.ENGINE_ROWS)
    assert [(call.name, at) for call, at in placed] == [("remove", (f"/storage/{FILES}",))]
    assert privileges.for_request("POST", f"/nodes/{NODE}/qemu") == ()
