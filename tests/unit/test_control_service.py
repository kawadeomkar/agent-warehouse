"""The service's one process, lib/claude_vm/control/service/main.py, and its side of the key holder,
lib/claude_vm/control/service/holder.py (docs/architecture/engine/11-control.md §16.11).

The service takes the API's socket and the page's from systemd by their units' names, never a socket of its own (uvicorn
--uds sets one 0666), and serves the API's JSON-RPC and the page's application on one loop, leaving both sockets' paths
in place. The key holder keeps its devices in memory only, so the service gives it the device table on every connection
it makes, at its start and after the key holder restarts, and again after a revoke it could not tell.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path

import httpx2
import pytest
from harness import placed

from claude_vm.control import names
from claude_vm.control.job import status_read
from claude_vm.control.names import Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    controller,
    controls,
    credentials,
    holder,
    jobs,
    main,
    road,
    starter,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import session

ME = os.getuid()
NAME = "control.stand-in.ts.net"


@contextlib.contextmanager
def _folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="svc-", dir="/tmp") as folder:
        yield Path(folder)


def _listening(path: Path) -> socket.socket:
    made = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    made.bind(str(path))
    made.listen()
    return made


def test_the_service_takes_its_two_sockets_from_systemd_by_name_and_nothing_else() -> None:
    pid = os.getpid()
    both = f"{names.API_SOCKET_UNIT}:{names.PAGE_SOCKET_UNIT}"
    refused = {
        "another pid": {"LISTEN_PID": str(pid + 1), "LISTEN_FDS": "2", "LISTEN_FDNAMES": both},
        "a count unlike the names": {"LISTEN_PID": str(pid), "LISTEN_FDS": "3", "LISTEN_FDNAMES": both},
        "one socket": {"LISTEN_PID": str(pid), "LISTEN_FDS": "1", "LISTEN_FDNAMES": names.API_SOCKET_UNIT},
        "another name": {"LISTEN_PID": str(pid), "LISTEN_FDS": "2", "LISTEN_FDNAMES": f"{names.API_SOCKET_UNIT}:x"},
        "none": {},
    }
    with _folder() as folder:
        api_socket, page_socket = _listening(folder / "a"), _listening(folder / "p")
        dgram = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        (folder / "plain").write_text("")
        with (
            api_socket,
            page_socket,
            dgram,
            (folder / "plain").open() as plain,
            placed(made.fileno() for made in (page_socket, api_socket, dgram, plain)) as high,
        ):
            said = {}
            for why, environ in refused.items():
                with pytest.raises(main.Refused) as raised:
                    main.take(environ, pid, high)
                said[why] = str(raised.value)
            right = {"LISTEN_PID": str(pid), "LISTEN_FDS": "2"}
            odd = {}
            for first in (high + 1, high + 2, high + 3):
                with pytest.raises(main.Refused) as raised:
                    main.take({**right, "LISTEN_FDNAMES": both}, pid, first)
                odd[first - high] = str(raised.value)
            taken = main.take(
                {**right, "LISTEN_FDNAMES": f"{names.PAGE_SOCKET_UNIT}:{names.API_SOCKET_UNIT}"}, pid, high
            )
            # Detached before any assert: a socket object left to the collector would close its number again later.
            seen = {name: (handed.getsockname(), os.get_inheritable(handed.fileno())) for name, handed in taken.items()}
            for handed in taken.values():
                handed.detach()
            assert seen == {
                names.PAGE_SOCKET_UNIT: (str(folder / "p"), False),
                names.API_SOCKET_UNIT: (str(folder / "a"), False),
            }
    assert said == {
        **dict.fromkeys(["another pid", "a count unlike the names", "none"], "systemd handed the service no sockets."),
        **dict.fromkeys(
            ["one socket", "another name"],
            f"systemd hands the service {names.API_SOCKET_UNIT} and {names.PAGE_SOCKET_UNIT}, and nothing else.",
        ),
    }
    assert odd == {
        1: f"{names.PAGE_SOCKET_UNIT} is no stream socket of the file system's.",
        2: f"{names.API_SOCKET_UNIT} is no stream socket of the file system's.",
        3: f"{names.API_SOCKET_UNIT} is no stream socket of the file system's.",
    }


def test_the_entry_is_started_with_the_control_vm_s_name_and_its_release_alone(
    capsys: pytest.CaptureFixture[str],
) -> None:
    given = {
        "nothing": [],
        "no release": ["--name", NAME],
        "a name of no form": ["--name", "-x", "--release", "3.1.0"],
        "a release of no form": ["--name", NAME, "--release", "3.1.0;x"],
        "no sockets": ["--name", NAME, "--release", "3.1.0"],
    }
    said = {}
    for why, words in given.items():
        said[why] = (main.main(words, {}), capsys.readouterr().err)
    started = (
        f"{names.SERVICE}: The service is started as `--name <the control VM's full name> --release <its release>`.\n"
    )
    formed = f"{names.SERVICE}: The control VM's name or the release is not of its form.\n"
    assert said == {
        "nothing": (1, started),
        "no release": (1, started),
        "a name of no form": (1, formed),
        "a release of no form": (1, formed),
        "no sockets": (1, f"{names.SERVICE}: systemd handed the service no sockets.\n"),
    }

    async def nothing(scope: object, receive: object, send: object) -> None:
        return None

    config = main.config(nothing)
    assert (config.http, config.ws, config.lifespan, config.proxy_headers, config.uds, config.fd) == (
        "h11",
        "none",
        "off",
        False,
        None,
        None,
    )


def test_a_part_that_fails_at_start_is_said_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 495's L1: a store the service cannot use, or an account the controller's role did not make, ends the
    start with exit 1 and one line, as a refusal of its sockets does."""
    real = store.Store.open

    def missing() -> Mapping[int, Role]:
        raise KeyError("aw-bridge")

    monkeypatch.setattr(main, "take", lambda environ, pid: {})
    monkeypatch.setattr(admission, "accounts", missing)
    said = {}
    with _folder() as folder:
        (folder / "file").write_text("")
        for why, path in {"store": folder / "file" / "store.sqlite", "accounts": folder / "store.sqlite"}.items():
            monkeypatch.setattr(store.Store, "open", classmethod(lambda cls, path=path: real(path)))
            said[why] = (main.main(["--name", NAME, "--release", "3.1.0"], {}), capsys.readouterr().err)
    unusable = f"{names.SERVICE}: The service's store cannot be used: "
    assert said["store"][0] == 1 and said["store"][1].startswith(unusable)
    assert said["store"][1].count("\n") == 1
    assert said["accounts"] == (
        1,
        f"{names.SERVICE}: The service's accounts are not as the controller's role makes them: 'aw-bridge'\n",
    )


class Unused:
    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        raise AssertionError("no job is started here")

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return True

    async def put(self, name: str, value: str) -> None:
        raise AssertionError("nothing is put here")

    async def input(self, job: str, name: str, value: str) -> None:
        raise AssertionError("nothing is put here")


def _unaudited(connection: sqlite3.Connection, act: jobs.Act) -> None:
    return None


@contextlib.asynccontextmanager
async def _parts(folder: Path) -> AsyncIterator[tuple[api.Api, admission.Admission, page_app.Page]]:
    async def rewrite(devices: object) -> None:
        return None

    async def whois(address: str) -> str | None:
        return "nPHONE1" if address == "100.64.0.7" else None

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        return None

    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
            )
        )
        made = jobs.Jobs(opened, Unused(), _unaudited, folder=folder)
        served = api.Api("3.1.0", (made.follower(),))
        admitted = admission.Admission(served, opened, {ME: Role.ROOT}, rewrite)
        yield served, admitted, page_app.Page(NAME, served, admitted, made, Unused(), act, whois)


@pytest.mark.anyio
async def test_one_loop_serves_the_api_on_its_socket_and_the_page_on_its_own_and_leaves_both_paths() -> None:
    ready: list[bool] = []
    with _folder() as folder:
        sockets = {names.API_SOCKET_UNIT: _listening(folder / "a"), names.PAGE_SOCKET_UNIT: _listening(folder / "p")}
        async with _parts(folder) as (served, admitted, page):
            token = await session.opened(admitted.store, "phone1", "nPHONE1")
            stop = asyncio.Event()
            running = asyncio.create_task(
                main.serve(served, admitted.admit, page, sockets, stop, lambda: ready.append(True))
            )
            while not ready and not running.done():
                await asyncio.sleep(0.02)
            reader, writer = await asyncio.open_unix_connection(str(folder / "a"))
            writer.write(b'{"jsonrpc": "2.0", "id": 1, "method": "hello"}\n')
            hello = json.loads(await reader.readline())
            writer.close()
            transport = httpx2.AsyncHTTPTransport(uds=str(folder / "p"))
            async with httpx2.AsyncClient(transport=transport, base_url=f"http://{NAME}") as client:
                refused = await client.get("/")
                headers = {
                    "x-forwarded-for": "100.64.0.7",
                    "x-forwarded-host": NAME,
                    "origin": f"https://{NAME}",
                    "sec-fetch-site": "same-origin",
                    "content-type": "application/json",
                    "cookie": f"{session.COOKIE}={token}",
                }
                served_page = await client.post("/call/hello", headers=headers, content=b"{}")
            stop.set()
            await running
        assert (folder / "a").is_socket() and (folder / "p").is_socket()
    assert ready == [True]
    assert hello == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"release": "3.1.0", "schema": 1, "extensions": ["job.cancel"]},
    }
    assert refused.status_code == 403 and refused.headers["x-content-type-options"] == "nosniff"
    assert served_page.json() == {"result": {"release": "3.1.0", "schema": 1, "extensions": ["job.cancel"]}}


@pytest.mark.anyio
async def test_a_stop_ends_the_page_s_streams_and_says_stopping_before_the_page_s_server_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 495's L7: STOPPING=1 is said and every stream ended as the stop begins, so a stop with a page open
    takes no grace; the browser resumes by Last-Event-ID from the next start. The grace is two seconds here, and the
    stop is held to under one."""
    monkeypatch.setattr(main, "GRACE", 2)
    job = "3f9a0c1e7b2d4a58"
    chunks: list[str] = []
    marks: list[str] = []
    with _folder() as folder:
        sockets = {names.API_SOCKET_UNIT: _listening(folder / "a"), names.PAGE_SOCKET_UNIT: _listening(folder / "p")}
        async with _parts(folder) as (served, admitted, page):
            await admitted.store.write(
                lambda connection: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                    "VALUES (?, 'status', 'running', 'r1', '{}', 0)",
                    (job,),
                )
            )
            (folder / job).mkdir()
            (folder / job / jobs.EVENTS).write_bytes(b'{"seq": 1, "kind": "a"}\n')
            token = await session.opened(admitted.store, "phone1", "nPHONE1")
            stop = asyncio.Event()
            ready: list[bool] = []

            def stopping() -> None:
                marks.append(f"stopping, streams open {page.streams.held('phone1')}")

            running = asyncio.create_task(
                main.serve(served, admitted.admit, page, sockets, stop, lambda: ready.append(True), stopping)
            )
            while not ready and not running.done():
                await asyncio.sleep(0.02)
            transport = httpx2.AsyncHTTPTransport(uds=str(folder / "p"))
            headers = {"x-forwarded-for": "100.64.0.7", "x-forwarded-host": NAME, "cookie": f"{session.COOKIE}={token}"}
            async with httpx2.AsyncClient(transport=transport, base_url=f"http://{NAME}", timeout=10) as client:
                async with client.stream("GET", f"/jobs/{job}/events", headers=headers) as response:
                    async for chunk in response.aiter_text():
                        chunks.append(chunk)
                        if '"kind":"a"' in "".join(chunks) and not stop.is_set():
                            began = asyncio.get_running_loop().time()
                            stop.set()
                    took = asyncio.get_running_loop().time() - began
            await running
    assert marks == ["stopping, streams open 1"]
    assert took < 1
    assert "".join(chunks).endswith('event: event\ndata: {"kind":"a"}\n\n')


@pytest.mark.anyio
async def test_one_function_makes_and_joins_the_service_s_parts_on_one_store_and_starts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admission, "accounts", lambda: {})
    told: list[tuple[str, str]] = []

    async def approved(keys: holder.Holder, device: str, name: str) -> None:
        told.append((device, name))
        if name == "tailscale_auth_key":
            raise api.Refused("internal")

    monkeypatch.setattr(holder.Holder, "approved", approved)
    with _folder() as folder:
        async with await store.Store.open(folder / "store.sqlite") as opened:
            trail = await audit.Trail.open(opened, path=str(folder / "no-journal"))
            made = main.parts(opened, trail, NAME, "3.1.0")
            most = await made.jobs.cap.most() if made.jobs.cap is not None else None
            replacing = made.approvals.acts[credentials.REPLACE].run
            bridge = api.Caller(frozenset(), None, Role.BRIDGE, "laptop1")
            assert await replacing({credentials.NAME: "github_token"}, bridge) == {credentials.NAME: "github_token"}
            with pytest.raises(api.Refused) as untold:
                await replacing({credentials.NAME: "tailscale_auth_key"}, bridge)
            await trail.aclose()
    assert untold.value.code == credentials.UNTOLD
    assert told == [("laptop1", "github_token"), ("laptop1", "tailscale_auth_key")]
    assert made.page.ready is not None
    kinds = ["approval.approve", "approval.get", "approval.read", "health", "hello", "job.cancel", "job.follow"]
    kinds += ["scheduler.kick", "device.revoke", "enrol.link", "save.collected", "save.list", "setup.answer"]
    kinds += ["setup.tasks", "secret.replace", "enrol.signers", "saves.keep", "saves.kept", "saves.unkeep"]
    kinds += ["push.subscribe", "store.sweep", "fleet.opted", "retire.hold", "retire.drained"]
    kinds += ["retire.lift", "retire.told", "retire.given_up", "store.rekey"]
    kinds += [controller.UPDATE, controller.REBOOT, controller.ADD, controller.ENROL, controller.SET, controller.FIRST]
    kinds += [controls.DEVICES, controls.TRAIL, controls.RUNNING, controls.MACHINES, controls.REMOVE, controls.FREE]
    kinds += [controls.REVIEWED, controls.RELEASED, controls.LISTED]
    kinds += [*names.JOB_KINDS, status_read.SHOWN, "logs", "settings", "settings.set", "vault", "host", api.TAKEN]
    kinds += [road.ROAD, "signin.read"]
    assert sorted(made.api.operations) == sorted(kinds)
    assert isinstance(made.fleet, main.Unopened) and made.watching == set()
    assert await made.approvals.fleet() == approvals.UNREAD
    assert made.jobs.cap is not None and await made.jobs.cap.held() is None and most == 5
    assert await main.rows(made) == [] and made.fleet.address("alpha") is None
    reading = api.Caller(frozenset({names.READ_STATUS}), role=Role.SERVICE)
    read = await made.api.dispatch(api.Request(names.READ_STATUS, {jobs.REQUEST_ID: "r1"}), reading)
    assert read["error"]["data"] == {"code": main.UNOPENED}, read  # type: ignore[index]
    # test: card L67 (X25a's F9), production's destroy refused as no host is opened for it, before any typed name
    deleting = api.Caller(frozenset({names.DESTROY}), role=Role.SERVICE)
    unbuilt = await made.api.dispatch(api.Request(names.DESTROY, {"names": ["alpha"], jobs.REQUEST_ID: "d1"}), deleting)
    assert unbuilt["error"]["data"] == {"code": "destroy.unbuilt"}, unbuilt  # type: ignore[index]
    assert made.api.audit == trail.refused and made.admission.revoked == made.keys.revoked
    assert made.page.fault is not None and made.page.held == made.keys.held
    assert isinstance(made.jobs.starter, starter.Units) and made.jobs.audit == trail.job
    assert (made.page.name, made.page.api, made.page.jobs, made.page.holder) == (NAME, made.api, made.jobs, made.keys)
    assert made.scheduler.held
    assert not made.notices.on and made.page.push_key is None and made.page.streams.watched == made.notices.shown


class KeyHolder:
    """A stand-in key holder: each line answered, device.revoke refused while refuse is set, and a connection ended
    once it has answered end lines."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, Mapping[str, object]]] = []
        self.refuse = False
        self.end: int | None = None

    async def __call__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        answered = 0
        while answered != self.end and (line := await reader.readline()):
            asked = json.loads(line)
            self.asked.append((asked["method"], asked["params"]))
            if asked["method"] == "device.revoke" and self.refuse:
                reply = {"error": {"code": -32603, "message": "x", "data": {"code": "internal"}}}
            else:
                reply = {"result": {"sealed": False} if asked["method"] == "status" else {}}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": asked["id"], **reply}).encode() + b"\n")
            await writer.drain()
            answered += 1
        writer.close()


@pytest.mark.anyio
async def test_the_key_holder_is_given_the_devices_on_every_connection_and_again_after_a_revoke_it_was_not_told() -> (
    None
):
    stand_in = KeyHolder()
    with _folder() as folder:
        async with await store.Store.open(folder / "store.sqlite") as opened:

            def put(connection: sqlite3.Connection) -> None:
                connection.execute(
                    "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
                )
                connection.execute(
                    "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, revoked_at, enrolled_by) "
                    "VALUES ('gone1', 'agent', 'ssh-ed25519 g', 'SHA256:g', 0, 5, 1)"
                )

            await opened.write(put)
            async with await asyncio.start_unix_server(stand_in, str(folder / "k")):
                keys = holder.Holder(opened, folder / "k", wait=2, step=0.02)
                stand_in.end = 1
                keys.keep()
                while [method for method, _ in stand_in.asked].count("devices.set") < 2:
                    await asyncio.sleep(0.02)
                await keys.aclose()
                stand_in.end = None
                sealed = await keys.sealed()
                await keys.put("github_token", "v")
                await keys.unlock("canned")
                stand_in.refuse = True
                with pytest.raises(api.Refused):
                    await keys.revoked("phone1")
    devices = [{"device": "phone1", "kind": "computer", "revoked": False}]
    pushed = ("devices.set", {"devices": devices})
    assert sealed is False
    assert stand_in.asked[:2] == [pushed, pushed]
    assert stand_in.asked[-9:] == [
        pushed,
        ("status", {}),
        pushed,
        ("secret.put", {"name": "github_token", "value": "v"}),
        pushed,
        ("unlock", {"slot": "passphrase", "secret": "canned"}),
        pushed,
        ("device.revoke", {"device": "phone1"}),
        pushed,
    ]
