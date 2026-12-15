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

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, audit, holder, jobs, main, starter, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import session

ME = os.getuid()
NAME = "control.stand-in.ts.net"
HIGH = 240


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
        with api_socket, page_socket, dgram:
            for offset, made in enumerate((page_socket, api_socket, dgram)):
                os.dup2(made.fileno(), HIGH + offset)
            said = {}
            for why, environ in refused.items():
                with pytest.raises(main.Refused) as raised:
                    main.take(environ, pid, HIGH)
                said[why] = str(raised.value)
            right = {"LISTEN_PID": str(pid), "LISTEN_FDS": "2"}
            odd = {}
            for first in (HIGH + 1, HIGH + 2):
                with pytest.raises(main.Refused) as raised:
                    main.take({**right, "LISTEN_FDNAMES": both}, pid, first)
                odd[first - HIGH] = str(raised.value)
            taken = main.take(
                {**right, "LISTEN_FDNAMES": f"{names.PAGE_SOCKET_UNIT}:{names.API_SOCKET_UNIT}"}, pid, HIGH
            )
            assert {name: handed.getsockname() for name, handed in taken.items()} == {
                names.PAGE_SOCKET_UNIT: str(folder / "p"),
                names.API_SOCKET_UNIT: str(folder / "a"),
            }
            assert not any(os.get_inheritable(handed.fileno()) for handed in taken.values())
            for handed in taken.values():
                handed.close()
            os.close(HIGH + 2)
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


class Unused:
    async def start(self, job: str, folder: Path, method: str, arguments: Mapping[str, object]) -> None:
        raise AssertionError("no job is started here")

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
                main.serve(
                    served, admitted.admit, page_app.application(page), sockets, stop, lambda: ready.append(True)
                )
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
    assert hello == {"jsonrpc": "2.0", "id": 1, "result": {"release": "3.1.0", "schema": 1, "extensions": []}}
    assert refused.status_code == 403 and refused.headers["x-content-type-options"] == "nosniff"
    assert served_page.json() == {"result": {"release": "3.1.0", "schema": 1, "extensions": []}}


@pytest.mark.anyio
async def test_one_function_makes_and_joins_the_service_s_parts_on_one_store_and_starts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admission, "accounts", lambda: {})
    with _folder() as folder:
        async with await store.Store.open(folder / "store.sqlite") as opened:
            trail = await audit.Trail.open(opened, path=str(folder / "no-journal"))
            made = main.parts(opened, trail, NAME, "3.1.0")
            await trail.aclose()
    assert sorted(made.api.operations) == ["health", "hello", "job.follow", "scheduler.kick"]
    assert made.api.audit == trail.refused and made.admission.revoked == made.keys.revoked
    assert isinstance(made.jobs.starter, starter.Units) and made.jobs.audit == trail.job
    assert (made.page.name, made.page.api, made.page.jobs, made.page.holder) == (NAME, made.api, made.jobs, made.keys)
    assert made.scheduler.held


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
                    "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, revoked_at) "
                    "VALUES ('gone1', 'agent', 'ssh-ed25519 g', 'SHA256:g', 0, 5)"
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
                stand_in.refuse = True
                with pytest.raises(api.Refused):
                    await keys.revoked("phone1")
    devices = [
        {"device": "gone1", "kind": "agent", "revoked": True},
        {"device": "phone1", "kind": "computer", "revoked": False},
    ]
    pushed = ("devices.set", {"devices": devices})
    assert sealed is False
    assert stand_in.asked[:2] == [pushed, pushed]
    assert stand_in.asked[-7:] == [
        pushed,
        ("status", {}),
        pushed,
        ("secret.put", {"name": "github_token", "value": "v"}),
        pushed,
        ("device.revoke", {"device": "phone1"}),
        pushed,
    ]
