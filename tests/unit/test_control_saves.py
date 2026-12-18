"""Sessions a destroy saves at a controller (card L23, docs/architecture/engine/11-control.md §16.11): a destroy job
seals each save in its folder and says it (control/job/verbs.py's Saves), given the keys the service keeps; the service
lists them, sends one down the bridge's bulk channel with a header of its size and digest, and removes one only for the
digest of what it seals (control/service/saves.py); the client collects a save its destroy said, or every save waiting,
where it holds the key, and says the rest wait (control/client/saves.py), the bounded unpacker opening it
(guest/export.py's unseal). In this process, against a store of the service's own; a save sealed on a stand-in machine
is test_aw_export.py's, and a VM a sealed save keeps test_aw_destroy_save.py's.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import socket
import tempfile
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_aw_export import ASKED, STARTED, VM_FOLDER, _archive, _asked_archive, _member
from test_control_jobs import _service as jobs_service

from claude_vm.control import names
from claude_vm.control.client import remote, state, transport
from claude_vm.control.client import saves as collecting
from claude_vm.control.job import drawn, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs, store
from claude_vm.control.service import saves as waiting
from claude_vm.control.service.audit import ADMITTED
from claude_vm.engine import destroy
from claude_vm.fleet import paths, sealed
from claude_vm.guest import export
from claude_vm.schema.words import EXITS

JOB = "3f9a0c1e7b2d4a58"
SAVE = f"{JOB}-1"
AT = 1_797_000_000.0
FOUND = [{"folder": VM_FOLDER, "id": STARTED, "conversation": True, "dir": True, "version": "2.1.308"}]


@pytest.fixture
def keys() -> tuple[object, object, str]:
    """The computer's key and the recovery key, and both recipients as the service gives a job them."""
    age = sealed.age()
    laptop, recovery = age.x25519.Identity.generate(), age.x25519.Identity.generate()
    return laptop, recovery, f"{laptop.to_public()} {recovery.to_public()}"


def _plain(archive: bytes, most: int = export.MOST_BYTES, **head: object) -> bytes:
    """What a job seals: its first line, then the machine's archive."""
    line = {"format": export.SEALED_FORMAT, "vm": "alpha", "host": "pve", "at": AT, "most": most, **head}
    line.setdefault("sessions", FOUND)
    line.setdefault("memory", [VM_FOLDER])
    return json.dumps(line).encode() + b"\n" + archive


def _sealed(plain: bytes, recipients: str) -> bytes:
    age = sealed.age()
    return age.encrypt(plain, [age.x25519.Recipient.from_str(each) for each in recipients.split()])


def _waiting(folder: Path, data: bytes, plain: bytes, save: str = SAVE, **record: object) -> Path:
    """data waiting in its job's folder under folder as a destroy job leaves a save, with its record."""
    job, number = save.split("-")
    (folder / job).mkdir(parents=True, exist_ok=True)
    (folder / job / f"save-{number}.age").write_bytes(data)
    said = {
        "save": save, "vm": "alpha", "host": "pve", "at": AT, "size": len(data),
        "digest": hashlib.sha256(data).hexdigest(), "opened": hashlib.sha256(plain).hexdigest(), "sessions": 1,
        **record,
    }  # fmt: skip
    (folder / job / f"save-{number}.json").write_text(json.dumps(said))
    return folder / job


def _trail(rows: list[tuple[object, ...]]) -> waiting.Act:
    """The trail's act, stood in: each row as its device, method, outcome and subject."""

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        rows.append((caller.device, method, outcome, subject))

    return act


# ---------------------------------------------------------------- the job ----


OWN = ("job.json", "events.jsonl", "inputs.json", "unit.json")


class Ctx:
    """A destroy job's Context as Saves reads it, its folder a real one."""

    def __init__(self, folder: Path) -> None:
        self.id, self.folder = JOB, folder
        self.handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self._job = SimpleNamespace(folder=self.handle)

    created = job_main.Context.created
    removed = job_main.Context.removed
    write = job_main.Context.write


def test_a_destroy_job_seals_each_save_in_its_folder_records_it_and_says_it_by_name(tmp_path: Path) -> None:
    """A save is save-<n>.age in the job's folder, readable by the service's group alone; kept, its record beside it
    and a drawn.SAVED event naming the save, its size and digest; dropped, its file gone. A name off the form is
    refused, and the work removes none of the job's own files."""
    tmp_path = tmp_path / "job"
    tmp_path.mkdir()
    ctx, said = Ctx(tmp_path), []
    saves = verbs.Saves(ctx, ("age1x",), said.append)  # type: ignore[arg-type]
    try:
        name, out = saves.opened("alpha")
        with out:
            out.write(b"sealed")
        dropped, other = saves.opened("beta")
        other.close()
        saves.dropped(dropped)
        made = SimpleNamespace(name=name, vm="alpha", host="pve", at=AT, size=6, digest="d" * 64, opened="o" * 64)
        saves.kept(SimpleNamespace(**vars(made), sessions=2))
        with pytest.raises(job_main.Refused):
            ctx.created("save-1.json")
        for own in OWN:
            (tmp_path / own).write_text("{}")
            with pytest.raises(job_main.Refused, match="removes no file"):
                ctx.removed(own)
    finally:
        os.close(ctx.handle)
    assert (name, dropped) == (f"{JOB}-1", f"{JOB}-2")
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(["save-1.age", "save-1.json", *OWN])
    assert (tmp_path / "save-1.age").stat().st_mode & 0o777 == job_main.SEALED_MODE == 0o640
    record = {"save": name, **{key: value for key, value in vars(made).items() if key != "name"}, "sessions": 2}
    assert json.loads((tmp_path / "save-1.json").read_text()) == record
    [event] = said
    assert (event.kind, event.machine, event.data) == (
        drawn.SAVED,
        "alpha",
        {"save": name, "size": 6, "digest": "d" * 64},
    )


def test_the_keys_a_job_seals_to_are_one_to_four_age_recipients_and_the_service_s_never_the_client_s(keys) -> None:
    """recipients_of takes the service's SEALED whole or not at all; a destroy's ask is given the keys the store
    keeps, whatever the client sent, and none where none are kept."""
    _, _, both = keys
    one = both.split()[0]
    assert verbs.recipients_of(both) == tuple(both.split()) and verbs.recipients_of(one) == (one,)
    for given in ("", f"{one}  {one}", " ".join([one] * 5), one.upper(), f"{one[:-1]}b", None, [one]):
        assert verbs.recipients_of(given) == (), given
    from test_control_verbs import Made

    async def listed() -> list[str]:
        return ["lab"]

    for kept, expected in ((both, both), (None, None)):

        async def keeping(kept: str | None = kept) -> str | None:
            return kept

        served = api.Api("3.1.0", (verbs.operation(Made(), listed, names.DESTROY, keeping),))  # type: ignore[arg-type]
        asked = {"names": ["alpha"], verbs.SEALED: one}
        reply = asyncio.run(served.dispatch(api.Request(names.DESTROY, asked), api.Caller(frozenset({names.DESTROY}))))
        assert reply["result"].get(verbs.SEALED) == expected, reply  # type: ignore[index]


# ---------------------------------------------------------------- the service ----


@pytest.mark.anyio
async def test_the_service_keeps_the_keys_lists_the_saves_and_removes_one_only_for_what_it_seals(
    tmp_path: Path, keys
) -> None:
    """The keys kept in the store's settings, refused out of their form; the saves listed oldest first without the
    digest of what each seals; save.collected refused for a save that does not wait and for another digest, then the
    save gone. The keys kept, each refusal and the removal are one audit row each (§16.11)."""
    _, _, both = keys
    plain = _plain(_asked_archive())
    data = _sealed(plain, both)
    _waiting(tmp_path / "jobs", data, plain)
    _waiting(tmp_path / "jobs", b"older", b"o", save="0000000000000001-1", at=AT - 1)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        rows: list[tuple[object, ...]] = []
        kept = waiting.Saves(opened, _trail(rows), tmp_path / "jobs")
        assert await kept.recipients() is None
        with pytest.raises(ValueError, match="one to four age recipients"):
            await kept.keep(["age1"])
        await kept.keep(both.split())
        assert await kept.recipients() == both
        served = api.Api("3.1.0", kept.operations())
        caller = api.Caller(frozenset({waiting.LIST, waiting.COLLECTED}), device="laptop1")

        async def asked(method: str, **given: object) -> dict[str, object]:
            return await served.dispatch(api.Request(method, given), caller)  # type: ignore[return-value]

        listed = (await asked(waiting.LIST))["result"]
        assert [each["save"] for each in listed["saves"]] == ["0000000000000001-1", SAVE]  # type: ignore[index]
        assert all("opened" not in each for each in listed["saves"])  # type: ignore[index]
        refused = [
            await asked(waiting.COLLECTED, save=f"{JOB}-2", opened="0" * 64),
            await asked(waiting.COLLECTED, save=SAVE, opened="0" * 64),
        ]
        codes = [reply["error"]["data"]["code"] for reply in refused]  # type: ignore[index]
        assert codes == [waiting.UNKNOWN, waiting.UNOPENED]
        assert (tmp_path / "jobs" / JOB / "save-1.age").exists()
        removed = await asked(waiting.COLLECTED, save=SAVE, opened=hashlib.sha256(plain).hexdigest())
        assert removed["result"] == {"removed": SAVE}
    assert list((tmp_path / "jobs" / JOB).iterdir()) == []
    assert rows == [
        (None, waiting.RECIPIENTS, ADMITTED, " ".join(map(waiting.fingerprint, both.split()))),
        ("laptop1", waiting.COLLECTED, waiting.UNKNOWN, f"{JOB}-2"),
        ("laptop1", waiting.COLLECTED, waiting.UNOPENED, SAVE),
        ("laptop1", waiting.COLLECTED, ADMITTED, SAVE),
    ]


@pytest.mark.anyio
async def test_root_keeps_the_computer_s_key_with_a_recovery_key_once_and_a_run_again_changes_nothing(
    tmp_path: Path, keys
) -> None:
    """saves.keep (card L18h), root's at the hand-over: refused while this computer's recipient is not kept and no
    recovery key, or the computer's own, comes with it; kept with one, audited as root; then answered unchanged. A new
    computer's key (its saves_key removed) keeps each recovery key kept before beside the new pair (review 596's M2),
    while RECIPIENTS_MOST leaves room; then refused full at its first call, before a recovery key is made (597's M1)."""
    laptop, recovery, both = keys
    computer, kept = str(laptop.to_public()), str(recovery.to_public())
    again = [str(sealed.age().x25519.Identity.generate().to_public()) for _ in range(6)]
    root = api.Caller(frozenset({waiting.KEEP}), 0, Role.ROOT)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        rows: list[tuple[object, ...]] = []

        async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
            rows.append((caller.role, method, outcome, subject))

        held = waiting.Saves(opened, act, tmp_path / "jobs")
        served = api.Api("3.1.0", held.operations())

        async def asked(**given: object) -> dict[str, object]:
            return await served.dispatch(api.Request(waiting.KEEP, given), root)  # type: ignore[return-value]

        refused = [await asked(computer=computer), await asked(computer=computer, recovery=computer)]
        unformed = await asked(computer=computer, recovery="age1")
        made = await asked(computer=computer, recovery=kept)
        unchanged = await asked(computer=computer)
        recipients = await held.recipients()
        later = [await asked(computer=again[n], recovery=again[n + 1]) for n in (0, 2)]
        full = [await asked(computer=again[4]), await asked(computer=again[4], recovery=again[5])]
        counted = await asked(computer=again[2])
        last = await held.recipients()
    codes = [reply["error"]["data"]["code"] for reply in (*refused, unformed)]  # type: ignore[index]
    assert codes == [waiting.UNRECOVERED, waiting.UNRECOVERED, "saves.keep.recovery:value"]
    assert made["result"] == {"recipients": [computer, kept], "changed": True, "recoveries": 1} and recipients == both
    assert unchanged["result"] == {"recipients": [computer, kept], "changed": False, "recoveries": 1}
    assert [reply.get("result", {}).get("recoveries") for reply in (*later, counted)] == [2, 3, 3]
    assert [reply["error"]["data"]["code"] for reply in full] == [waiting.FULL] * 2  # type: ignore[index]
    assert last == " ".join([again[2], again[3], again[1], kept])
    named = " ".join(map(waiting.fingerprint, both.split()))
    assert rows[0] == (Role.ROOT, waiting.RECIPIENTS, ADMITTED, named) and len(rows) == 3


def test_the_hand_over_makes_this_computer_s_key_once_at_0600_and_mints_a_recovery_key_unkept(tmp_path: Path) -> None:
    """ensured and minted (card L18h): the key file made in KEY's form where none is, then read, never made again."""
    folder = tmp_path / "controller"
    folder.mkdir(mode=0o700)
    made = collecting.ensured(folder)
    data = (folder / collecting.KEY).read_bytes()
    line, recovery = collecting.minted()
    assert collecting.ensured(folder) == made and (folder / collecting.KEY).read_bytes() == data
    assert (folder / collecting.KEY).stat().st_mode & 0o777 == 0o600 and verbs.RECIPIENT.fullmatch(made)
    assert str(collecting.key_of(line.encode()).to_public()) == recovery != made  # type: ignore[attr-defined]
    assert list(folder.iterdir()) == [folder / collecting.KEY]


@pytest.mark.anyio
async def test_a_bulk_channel_is_sent_its_save_s_header_then_its_bytes_and_any_other_caller_is_served_as_before(
    tmp_path: Path,
) -> None:
    """api.serve hands a caller of a bulk channel to the service's send, which writes a line of the save's name, size
    and digest, then the save; a save that does not wait whole, or whose file is not its record's size, sends
    nothing. Each is one audit row, by the caller's device."""
    data = os.urandom(300_000)
    _waiting(tmp_path / "jobs", data, b"p")
    _waiting(tmp_path / "jobs", b"cut", b"p", save=f"{JOB}-2", size=4)

    async def admit(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> api.Caller:
        save = (await reader.readline()).decode().strip()
        return api.Caller(frozenset(), None, Role.BRIDGE, "laptop1", save=save)

    rows: list[tuple[object, ...]] = []
    kept = waiting.Saves(SimpleNamespace(), _trail(rows), tmp_path / "jobs")  # type: ignore[arg-type]
    with tempfile.TemporaryDirectory(prefix="l23-", dir="/tmp") as folder:
        path = Path(folder) / "api.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(str(path))
            sock.listen()
            async with await api.serve(sock, api.Api("3.1.0"), admit, kept.send):
                got = [await _bulk(path, save) for save in (SAVE, f"{JOB}-2", f"{JOB}-9")]
    head, _, rest = got[0].partition(b"\n")
    digest = hashlib.sha256(data).hexdigest()
    assert json.loads(head) == {"save": SAVE, "size": len(data), "digest": digest} and rest == data
    assert got[1:] == [b"", b""]
    assert rows == [
        ("laptop1", waiting.SENT, ADMITTED, SAVE),
        ("laptop1", waiting.SENT, waiting.UNSENT, f"{JOB}-2"),
        ("laptop1", waiting.SENT, waiting.UNSENT, f"{JOB}-9"),
    ]


async def _bulk(path: Path, save: str) -> bytes:
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        writer.write(save.encode() + b"\n")
        await writer.drain()
        return await asyncio.wait_for(reader.read(), 10)
    finally:
        writer.close()


# ---------------------------------------------------------------- the client ----


class Process:
    """A bulk channel's ssh, stood in: its standard output what the controller sends."""

    def __init__(self, stdout: object) -> None:
        self.pid, self.stdin, self.stdout = -1, io.BytesIO(), stdout

    def wait(self, timeout: float | None = None) -> int:
        self.stdout.close()  # type: ignore[attr-defined]
        return 0

    def poll(self) -> int | None:
        return 0


def _channel(sent: bytes, tmp_path: Path) -> collecting.Opening:
    """The bulk channel's Session, sent its bytes as the service sends them."""

    def opening(save: str) -> transport.Session:
        path = tmp_path / f"sent-{save}"
        path.write_bytes(sent)
        return transport.Session(Process(open(path, "rb")), tempfile.TemporaryFile())  # type: ignore[arg-type]

    return opening


def _header(data: bytes, save: str = SAVE, **given: object) -> bytes:
    head = {"save": save, "size": len(data), "digest": hashlib.sha256(data).hexdigest(), **given}
    return json.dumps(head).encode() + b"\n" + data


@pytest.fixture
def enrolled(tmp_path: Path, keys) -> Iterator[state.Controller]:
    """A client's state folder with this computer's key to the saves."""
    laptop, _, _ = keys
    folder = tmp_path / "controller"
    folder.mkdir(mode=0o700)
    (folder / collecting.KEY).write_text(str(laptop) + "\n")
    (folder / collecting.KEY).chmod(0o600)
    yield state.Controller("ctl", "100.64.0.9", "laptop1", folder)


def test_a_save_collected_is_held_to_its_header_then_unpacked_as_a_save_here_and_its_file_removed(
    tmp_path: Path, keys, enrolled: state.Controller
) -> None:
    """A size short of its header's, more than it, or a digest that differs: nothing unpacked, the fetched file
    removed; a whole one opened with the computer's key into <vm>-<time> under the root, as a save here."""
    laptop, recovery, both = keys
    plain = _plain(_asked_archive())
    data = _sealed(plain, both)
    root = tmp_path / "sessions"
    wrong = [
        (_header(data)[:-1], "the controller sent"),
        (_header(data[:-1], size=len(data)), f"of the {len(data)} bytes its header says"),
        (_header(data, size=len(data) - 1), "the controller sent more than its header says"),
        (_header(data, digest="0" * 64), "is not what its header's digest says"),
        (_header(data, save=f"{JOB}-2"), "no header of its size and digest"),
    ]
    for sent, why in wrong:
        with pytest.raises(collecting.Failed, match=why):
            collecting.collect(SAVE, root, laptop, _channel(sent, tmp_path))
        assert list(root.iterdir()) == [], why
    unsealed = collecting.collect(SAVE, root, recovery, _channel(_header(data), tmp_path))
    [folder] = root.iterdir()
    assert folder.name.startswith("alpha-") and unsealed.saved.folder == folder
    assert unsealed.opened == hashlib.sha256(plain).hexdigest()
    found = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    assert found == ["projects/" + name for name in sorted(_files())] + ["sessions.json"]


def test_a_save_sealed_at_a_controller_holds_4g_of_files_at_most_at_the_job_and_at_the_computer(
    tmp_path: Path, keys
) -> None:
    """4G (export.MOST_BYTES), the most a computer collects: a destroy at a controller set past it is refused before
    anything is deleted; a header past the most a sealed save of it may be is refused before a byte is fetched; and a
    first line naming more is refused before anything is unpacked."""
    laptop, _, both = keys
    assert export.MOST_BYTES == 4 << 30

    def setting(size: str) -> dict[str, object]:
        given = {"destroy_sessions_max_size": size, "destroy_sessions_dir": "/saved"}
        return {name: SimpleNamespace(value=value) for name, value in given.items()}

    assert destroy._saving(setting("4G"), {}, True) == (None, 4 << 30)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="at a controller is 4G at most.*not '5G': nothing was deleted"):
        destroy._saving(setting("5G"), {}, True)  # type: ignore[arg-type]
    assert destroy._saving(setting("5G"), {}) == (Path("/saved"), 5 << 30)  # type: ignore[arg-type]
    big = json.dumps({"save": SAVE, "size": export.sealed_size() + 1, "digest": "0" * 64}).encode()
    (tmp_path / "big").write_bytes(big + b"\n")
    session = transport.Session(Process(open(tmp_path / "big", "rb")), tempfile.TemporaryFile())  # type: ignore[arg-type]
    session.take = lambda most: pytest.fail("fetched")  # type: ignore[method-assign]
    with pytest.raises(collecting.Failed, match="more than a sealed save of 4G may be"):
        collecting.collect(SAVE, tmp_path / "sessions", laptop, lambda save: session)
    assert list((tmp_path / "sessions").iterdir()) == []
    data = _sealed(_plain(_asked_archive(), most=export.MOST_BYTES + 1), both)
    with pytest.raises(export.Failed, match="its first line names no most up to the 4G a computer collects"):
        export.unseal(io.BytesIO(data), laptop, tmp_path / "sessions")
    assert list((tmp_path / "sessions").iterdir()) == []


def _files() -> list[str]:
    started = f"{VM_FOLDER}/{STARTED}"
    return [f"{started}.jsonl", f"{started}/subagents/agent-1.jsonl", f"{VM_FOLDER}/memory/MEMORY.md"]


OPENED_WRONG = [
    pytest.param(lambda plain: plain, "it could not be opened with this computer's key", id="another-key"),
    pytest.param(lambda plain: b"not a line", "its first line is not a sealed save's of format 1", id="no-first-line"),
    pytest.param(
        lambda plain: _plain(_asked_archive(), vm="../x"), "its first line names no VM", id="a-vm-out-of-form"
    ),
    pytest.param(
        lambda plain: _plain(_asked_archive(), most=10),
        "the VM sent more than the 10 bytes of files destroy_sessions_max_size allows; what arrived before is in",
        id="past-its-most",
    ),
    pytest.param(lambda plain: _plain(_asked_archive()[:2048]), "what it holds is not a whole archive", id="part-way"),
    pytest.param(lambda plain: _plain(_asked_archive(), at=1e300), "its first line says no time", id="past-the-clock"),
    pytest.param(
        lambda plain: _plain(_archive(_member(f"./{VM_FOLDER}/{STARTED}.jsonl", data=b"{}\n"))),
        f"{VM_FOLDER}/{STARTED}, {VM_FOLDER}/memory did not arrive",
        id="names-missing",
    ),
]


@pytest.mark.parametrize(("made", "why"), OPENED_WRONG)
def test_a_sealed_save_that_is_not_this_computer_s_or_not_whole_is_refused_in_its_own_words(
    tmp_path: Path, keys, monkeypatch: pytest.MonkeyPatch, made, why
) -> None:
    """unseal: sealed to another key, a first line out of its form, an archive past the most it names, cut off part
    way, a time the clock cannot say, or missing a name its list asks for: Failed, and no sessions.json says it was
    saved."""
    laptop, _, both = keys
    monkeypatch.setattr(export, "ENDED", 0.05)
    other = sealed.age().x25519.Identity.generate()
    plain = _plain(_asked_archive())
    data = _sealed(made(plain), str(other.to_public()) if why.startswith("it could not") else both)
    with pytest.raises(export.Failed, match=why.replace("(", r"\(")):
        export.unseal(io.BytesIO(data), laptop, tmp_path / "sessions")
    assert not list(tmp_path.rglob("sessions.json"))


def _api(listed: list[Mapping[str, object]], told: list[tuple[str, object]]):
    class Session:
        def call(self, method: str, params: Mapping[str, object]) -> object:
            told.append((method, dict(params)))
            if method == collecting.COLLECTED and params["save"] == f"{JOB}-3":
                raise transport.Lost("the connection ended")
            if method == collecting.COLLECTED and params["save"] == f"{JOB}-5":
                raise transport.Answered(waiting.UNKNOWN, "no save of that name waits on the controller", {})
            return {"saves": listed} if method == collecting.LIST else {"removed": params["save"]}

        def close(self) -> None:
            pass

    return lambda controller, control_dir: Session()


def test_a_save_asked_from_a_second_device_waits_and_the_computer_with_the_key_collects_it_by_sync(
    tmp_path: Path, keys, enrolled: state.Controller
) -> None:
    """At a device with no key a destroy's saves are said to wait and nothing is fetched; sync at the computer that
    holds the key lists every save, collects each into the root and has it removed by the digest of what it seals,
    says one it could not have removed, takes one another collection removed first as removed, and fails for one it
    could not collect."""
    _, _, both = keys
    plain = _plain(_asked_archive())
    data = _sealed(plain, both)
    events = [{"kind": drawn.SAVED, "machine": "alpha", "data": {"save": SAVE}}]
    second = state.Controller("ctl", "100.64.0.9", "phone1", tmp_path / "elsewhere")
    err, told = io.StringIO(), []

    def unfetched(save: str) -> transport.Session:
        raise AssertionError("fetched")

    collecting.after(second, tmp_path, events, tmp_path / "sessions", err=err, bulk=unfetched, connect=_api([], told))
    assert err.getvalue().strip() == collecting.WAITS.format(vm="alpha", save=SAVE) and told == []
    assert collecting.sync(second, tmp_path, tmp_path / "sessions", err=err) == EXITS["refused"]

    listed = [
        {"save": SAVE, "vm": "alpha"}, {"save": f"{JOB}-3", "vm": "beta"}, {"save": f"{JOB}-4", "vm": "gamma"},
        {"save": f"{JOB}-5", "vm": "delta"},
    ]  # fmt: skip
    sent = {
        SAVE: _header(data), f"{JOB}-3": _header(data, save=f"{JOB}-3"), f"{JOB}-4": _header(data, digest="0" * 64),
        f"{JOB}-5": _header(data, save=f"{JOB}-5"),
    }  # fmt: skip

    def opening(save: str) -> transport.Session:
        return _channel(sent[save], tmp_path)(save)

    err = io.StringIO()
    root = tmp_path / "sessions"
    status = collecting.sync(enrolled, tmp_path, root, err=err, bulk=opening, connect=_api(listed, told))
    opened = hashlib.sha256(plain).hexdigest()
    assert status == EXITS["failed"]
    assert told == [
        (collecting.LIST, {}),
        (collecting.COLLECTED, {"save": SAVE, "opened": opened}),
        (collecting.COLLECTED, {"save": f"{JOB}-3", "opened": opened}),
        (collecting.COLLECTED, {"save": f"{JOB}-5", "opened": opened}),
    ]
    said = err.getvalue()
    assert f"alpha: collected from the controller's save {SAVE}. Claude Code sessions: 1 saved" in said, said
    assert collecting.KEPT.format(vm="beta", save=f"{JOB}-3", why="the connection ended") in said, said
    assert "gamma: its Claude Code sessions wait on the controller as save" in said and "digest" in said, said
    assert f"delta: collected from the controller's save {JOB}-5" in said and "delta: the controller still" not in said
    first, *again = sorted(path.name for path in root.iterdir())
    assert again == [f"{first}-2", f"{first}-3"]


def test_the_whole_road_a_save_sent_by_the_service_is_collected_at_the_client_and_removed_there(
    tmp_path: Path, keys, enrolled: state.Controller
) -> None:
    """The service's send on one end of a socket, the client's Session on the other: the save arrives whole, opened
    with the computer's key, and save.collected with the digest the client found removes it on the controller."""
    _, _, both = keys
    plain = _plain(_asked_archive())
    _waiting(tmp_path / "jobs", _sealed(plain, both), plain)
    ours, theirs = socket.socketpair()

    async def send() -> None:
        _, writer = await asyncio.open_connection(sock=ours)
        kept = waiting.Saves(SimpleNamespace(), _trail([]), tmp_path / "jobs")  # type: ignore[arg-type]
        await kept.send(api.Caller(frozenset(), save=SAVE), writer)
        writer.close()
        await writer.wait_closed()

    thread = threading.Thread(target=asyncio.run, args=(send(),))
    thread.start()
    with theirs.makefile("rb", buffering=0) as stdout:
        session = transport.Session(Process(stdout), tempfile.TemporaryFile())  # type: ignore[arg-type]
        unsealed = collecting.collect(SAVE, tmp_path / "sessions", collecting.identity(enrolled), lambda save: session)
    thread.join(10)
    theirs.close()
    folder = unsealed.saved.folder
    assert unsealed.saved.files == 3 and folder is not None and (folder / "projects" / ASKED[0]).is_file()

    async def collected() -> object:
        async with await store.Store.open(tmp_path / "store.sqlite") as opened:
            served = api.Api("3.1.0", waiting.Saves(opened, _trail([]), tmp_path / "jobs").operations())
            given = {"save": SAVE, "opened": unsealed.opened}
            caller = api.Caller(frozenset({waiting.COLLECTED}))
            return await served.dispatch(api.Request(waiting.COLLECTED, given), caller)

    assert asyncio.run(collected()) == {"result": {"removed": SAVE}}
    assert list((tmp_path / "jobs" / JOB).iterdir()) == []


# ---------------------------------------------------------------- review 554 ----


def test_a_save_is_collected_into_this_computer_s_own_destroy_sessions_dir_and_a_ctrl_c_leaves_the_rest_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """root: client.yml's destroy_sessions_dir, held as a destroy here holds it (absolute, ~ the home, its default
    where empty, a relative one refused by name); a destroy's collection goes there, and a Ctrl-C during it says the
    saves not collected wait, never a traceback."""
    home = tmp_path / "fleet"
    home.mkdir()
    environ = {**os.environ, paths.VARIABLE: str(home), "HOME": str(tmp_path / "me")}
    held: list[object] = []
    for given in ("", "/srv/saved", "~/saved", "saved/here"):
        (home / paths.CLIENT).write_text(f"destroy_sessions_dir: {given!r}\n" if given else "")
        try:
            held.append(collecting.root(environ))
        except ValueError as error:
            held.append(str(error))
    default = destroy.sessions_root(destroy.PROGRAM_ROOT, environ)
    assert held[:3] == [default, Path("/srv/saved"), tmp_path / "me" / "saved"]
    assert "destroy_sessions_dir takes a path that starts with / or ~: a relative path is not taken" in str(held[3])
    (home / paths.CLIENT).write_text("destroy_sessions_dir: /srv/saved\n")
    monkeypatch.setenv(paths.VARIABLE, str(home))
    roots: list[Path] = []

    def after(controller: object, control_dir: Path, saved: object, root: Path, *, err: object) -> None:
        roots.append(root)
        raise KeyboardInterrupt

    monkeypatch.setattr(collecting, "after", after)
    err = io.StringIO()
    try:
        remote.collected(state.Controller("ctl", "100.64.0.9", "laptop1", tmp_path), tmp_path, [], err)
    except KeyboardInterrupt:
        pytest.fail("a Ctrl-C during the collection escaped it")
    assert roots == [Path("/srv/saved")] and err.getvalue() == collecting.STOPPED + "\n"


def test_the_saves_key_is_age_s_identity_file_of_one_key_and_one_there_but_unreadable_is_said_so(
    tmp_path: Path, keys, enrolled: state.Controller
) -> None:
    """The form controller/saves_key is written in, which L18c's writer passes: age-keygen's file, its comment and
    blank lines passed over and its one AGE-SECRET-KEY-1 line the key. Any other form, or a file not the account's
    alone, is said unreadable by after and by sync, never that the save waits for another computer, the key unsaid."""
    laptop, recovery, _ = keys
    path = enrolled.folder / collecting.KEY
    path.write_text(f"# created: 2026-12-16T10:00:00Z\n# public key: {laptop.to_public()}\n\n{laptop}\n")
    assert str(collecting.identity(enrolled).to_public()) == str(laptop.to_public())  # type: ignore[attr-defined]
    bare = collecting.key_of(str(recovery).encode())
    assert str(bare.to_public()) == str(recovery.to_public())  # type: ignore[attr-defined]
    wrong = [
        (f"{laptop}\n{recovery}\n".encode(), 0o600, "it holds 2 lines besides its comments"),
        (f"# public key: {laptop.to_public()}\n".encode(), 0o600, "it holds 0 lines besides its comments"),
        (b"AGE-SECRET-KEY-1NOTAKEY\n", 0o600, "its AGE-SECRET-KEY-1 line is no age key"),
        ("# créé\n".encode() + str(laptop).encode(), 0o600, "it is not plain text"),
        (str(laptop).encode(), 0o644, "it is no file of this account's alone"),
    ]
    events = [{"kind": drawn.SAVED, "machine": "alpha", "data": {"save": SAVE}}]

    def unfetched(save: str) -> transport.Session:
        raise AssertionError("fetched")

    for data, mode, why in wrong:
        path.write_bytes(data)
        path.chmod(mode)
        err = io.StringIO()
        collecting.after(enrolled, tmp_path, events, tmp_path / "sessions", err=err, bulk=unfetched)
        assert collecting.sync(enrolled, tmp_path, tmp_path / "sessions", err=err) == EXITS["refused"]
        said = err.getvalue()
        assert said.count(f"{path}, cannot be read: {why}") == 2, said
        assert f"alpha: its Claude Code sessions wait on the controller as save {SAVE}: they could not" in said, said
        assert "sealed to the computer that holds its key" not in said, said
        assert str(laptop) not in said and str(recovery) not in said


def test_a_save_s_name_from_the_controller_is_held_to_its_form_before_a_path_is_made_of_it(
    tmp_path: Path, keys, enrolled: state.Controller
) -> None:
    """Review 554's P1: a list or an event naming the save /../victim, its VM's name holding an escape: passed over in
    plain words, nothing fetched and the file beside the root left whole; and a file there before a collection, where
    it would put its own, is never removed by it."""
    laptop, _, both = keys
    data = _sealed(_plain(_asked_archive()), both)
    root = tmp_path / "sessions"
    root.mkdir()
    victim = tmp_path / "victim.sealed"
    victim.write_bytes(b"theirs")
    fetched: list[str] = []

    def opening(save: str) -> transport.Session:
        fetched.append(save)
        return _channel(_header(data, save=save), tmp_path)("p1")

    planted = [{"save": "/../victim", "vm": "\x1b[31mred\x1b[0m"}]
    events = [{"kind": drawn.SAVED, "machine": "\x1b[31mred\x1b[0m", "data": {"save": "/../victim"}}]
    err, told = io.StringIO(), []
    status = collecting.sync(enrolled, tmp_path, root, err=err, bulk=opening, connect=_api(planted, told))
    assert status == EXITS["failed"]
    collecting.after(enrolled, tmp_path, events, root, err=err, bulk=opening, connect=_api([], told))
    with pytest.raises(collecting.Failed, match="no save of a save's form"):
        collecting.collect("/../victim", root, laptop, opening)
    unnamed = collecting.UNNAMED.format(vm="red", save="/../victim")
    assert err.getvalue() == f"{unnamed}\n{unnamed}\n" and fetched == [] and told == [(collecting.LIST, {})]
    assert victim.read_bytes() == b"theirs" and list(root.iterdir()) == []
    part = root / collecting.PART.format(save=SAVE)
    part.write_bytes(b"theirs")
    with pytest.raises(collecting.Failed, match="could not be made"):
        collecting.collect(SAVE, root, laptop, opening)
    assert part.read_bytes() == b"theirs"


@pytest.mark.anyio
async def test_a_sealed_save_its_job_left_with_no_record_is_removed_when_the_job_is_settled(tmp_path: Path) -> None:
    """A job ended mid-save (its unit killed) leaves save-<n>.age with no save-<n>.json, which nothing lists, sends or
    removes: its job settled, it is gone, and a save recorded beside it still waits; so is what the service handed it
    (jobs.HANDED_IN, card L24)."""
    async with jobs_service(tmp_path) as service:
        job = await service.started(request_id="r1", names=["alpha"])
        for name in ("save-1.age", "save-2.age", "save-2.json", jobs.HANDED_IN):
            (service.folder / job / name).write_bytes(b"x")
        service.unit.end(job, "succeeded")
        await service.until(job, "succeeded")
        left = sorted(path.name for path in (service.folder / job).glob("[sh]a*"))
    assert left == ["save-2.age", "save-2.json"]


def test_control_sync_at_a_client_collects_into_this_computer_s_root_and_says_a_root_it_cannot_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enrolled: state.Controller
) -> None:
    """Card L18j: `aw control sync` reaches sync with this computer's root and the run's control folder, gives its
    status, says a stop as STOPPED (130), and refuses a root that cannot be held, nothing fetched."""
    from claude_vm.cli import parse
    from claude_vm.control.client import control as later

    values = parse.read(["control", "sync"]).values
    given: list[tuple[object, ...]] = []
    monkeypatch.setattr(collecting, "root", lambda: tmp_path / "sessions")
    monkeypatch.setattr(collecting, "sync", lambda *args, err: given.append(args) or EXITS["failed"])
    err = io.StringIO()
    assert later.asked(enrolled, tmp_path / "control", values, err=err) == EXITS["failed"]
    assert given == [(enrolled, tmp_path / "control", tmp_path / "sessions")] and err.getvalue() == ""

    def stopped(*_args: object, err: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(collecting, "sync", stopped)
    assert later.asked(enrolled, tmp_path / "control", values, err=err) == EXITS["cancelled"]
    assert err.getvalue().strip() == collecting.STOPPED

    def unheld() -> Path:
        raise ValueError("destroy_sessions_dir is not an absolute path")

    monkeypatch.setattr(collecting, "root", unheld)
    monkeypatch.setattr(collecting, "sync", lambda *args, err: pytest.fail("fetched"))
    err = io.StringIO()
    assert later.asked(enrolled, tmp_path / "control", values, err=err) == EXITS["refused"]
    said = "error: destroy_sessions_dir is not an absolute path: the saves wait on the controller"
    assert err.getvalue().strip() == said
