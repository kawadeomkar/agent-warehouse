"""The kind apikey.check: lib/claude_vm/control/job/apikey.py (docs/architecture/engine/11-control.md §16.11).

A pasted Anthropic API key reaches its job as the job's input alone, is asked of the API's list of models once, on a
transport opened for the fleet's settings, and its answer is said in one event: accepted (200), refused (401 or 403) or
unchecked (any other answer, a transport's failure, or no key handed in time), never the API's own words nor the key.
The API here is a stand-in on loopback over TLS, never Anthropic's. The kind is the page's method alone, its grant no
secret of the store's.
"""

from __future__ import annotations

import asyncio
import http.server
import json
import ssl
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest
from pki import proxmox_pki
from servers import ThreadingServer

from claude_vm.control import names
from claude_vm.control.job import apikey
from claude_vm.control.job import main as job
from claude_vm.control.keys import service as keys
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api
from claude_vm.secret import Secret
from claude_vm.vendors import transport as transports
from claude_vm.vendors.transport import Transport, Unknown

GOOD = "sk-ant-api03-l40a-good-0123456789"
BAD = "sk-ant-api03-l40a-bad-0123456789"
BUSY = "sk-ant-api03-l40a-busy-0123456789"


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    asked: list[dict[str, object]]

    def do_GET(self) -> None:
        key = self.headers.get("x-api-key")
        self.asked.append({"path": self.path, "key": key, "version": self.headers.get("anthropic-version")})
        status, said = {GOOD: (200, {"data": [{"type": "model", "id": "a-model"}]})}.get(str(key), (401, None))
        if key == BUSY:
            status = 529
        if said is None:
            kind = "authentication_error" if status == 401 else "overloaded_error"
            said = {"type": "error", "error": {"type": kind, "message": f"invalid x-api-key {key}"}}
        sent = json.dumps(said).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(sent)))
        self.end_headers()
        self.wfile.write(sent)

    def log_message(self, *args: object) -> None:
        return None


@dataclass
class Stand:
    """The API's stand-in at base, its CA's context, every request it was asked, and the settings each transport was
    opened for."""

    base: str
    context: ssl.SSLContext
    asked: list[dict[str, object]]
    settings: list[Mapping[str, object]] = field(default_factory=list)

    def opened(self, settings: Mapping[str, object]) -> Transport:
        self.settings.append(settings)
        return Transport(self.base, context=self.context, user_agent="l40a-test")


@pytest.fixture
def stand(tmp_path: Path) -> Iterator[Stand]:
    pki = proxmox_pki(tmp_path, key_usage=True)
    asked: list[dict[str, object]] = []
    handler = type("Handler", (_Handler,), {"asked": asked})
    server = ThreadingServer(("127.0.0.1", 0), handler)
    served = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    served.load_cert_chain(pki["cert"], pki["key"])
    server.socket = served.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    ca = tmp_path / "ca.pem"
    ca.write_text(pki["ca"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=ca)
    try:
        yield Stand(f"https://127.0.0.1:{server.server_address[1]}", context, asked)
    finally:
        server.shutdown()
        server.server_close()


@dataclass
class Context:
    """What the kind's work reads of a job's context: its inputs, taken in order (an exception raised as it is), how
    often one was asked, its events, and a stop."""

    given: list[str | Exception]
    events: list[dict[str, object]] = field(default_factory=list)
    stopping: asyncio.Event = field(default_factory=asyncio.Event)
    asked: int = 0

    async def take(self, name: str) -> Secret:
        assert name == apikey.INPUT
        self.asked += 1
        said = self.given.pop(0) if self.given else api.Refused(apikey.NONE)
        if isinstance(said, Exception):
            raise said
        return Secret(said)

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append({"kind": kind, "machine": machine, "text": text, "data": data})
        return len(self.events)


async def _run(work: apikey.Check, ctx: Context) -> str:
    return await work(cast(job.Context, ctx))


@pytest.mark.anyio
async def test_a_key_is_asked_of_the_messages_api_once_and_said_accepted_refused_or_unchecked(stand: Stand) -> None:
    fleet = {"network_proxy": "none"}

    async def read(ctx: object) -> Mapping[str, object]:
        return fleet

    work = apikey.Check(settings=read, transport=stand.opened, step=0.01)
    late = Context([api.Refused(apikey.NONE), GOOD])
    refused, busy = Context([BAD]), Context([BUSY])
    outcomes = [await _run(work, ctx) for ctx in (late, refused, busy)]
    assert outcomes == ["succeeded", "failed", "failed"]
    said = [(ctx.events[0]["data"], ctx.events[0]["text"]) for ctx in (late, refused, busy)]
    assert said == [
        ({"verdict": apikey.ACCEPTED}, apikey.TOOK),
        ({"verdict": apikey.REFUSED}, apikey.REFUSED_SAID.format(why="401 authentication_error")),
        ({"verdict": apikey.UNCHECKED}, apikey.UNCHECKED_SAID.format(why="529 overloaded_error")),
    ]
    assert stand.asked == [
        {"path": "/v1/models?limit=1", "key": key, "version": apikey.VERSION} for key in (GOOD, BAD, BUSY)
    ]
    assert stand.settings == [fleet] * 3
    for ctx in (late, refused, busy):
        assert len(ctx.events) == 1 and not any(key in json.dumps(ctx.events) for key in (GOOD, BAD, BUSY))


class _Failing:
    def __enter__(self) -> _Failing:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def request(self, *args: object, **kwargs: object) -> object:
        raise Unknown("the answer never came")


def _unmade(settings: Mapping[str, object]) -> Transport:
    raise ValueError("network_proxy is not a URL")


async def _unread(ctx: object) -> Mapping[str, object]:
    raise OSError("the fleet's settings are not read")


@pytest.mark.anyio
async def test_each_answer_and_failure_is_said_by_its_status_and_type_alone_and_no_key_handed_is_unchecked() -> None:
    """A table held in the test's own process: the API's words, which may echo the key, are never said."""
    echo = json.dumps({"error": {"type": "authentication_error", "message": f"no {GOOD}"}}).encode()
    rows = [
        ((200, b"{}"), (apikey.ACCEPTED, apikey.TOOK)),
        ((401, echo), (apikey.REFUSED, apikey.REFUSED_SAID.format(why="401 authentication_error"))),
        ((403, b'{"error": {"type": "permission_error"}}'), (apikey.REFUSED, "403 permission_error")),
        ((404, b'{"error": {"type": "not_found_error"}}'), (apikey.UNCHECKED, "404 not_found_error")),
        ((429, b"not json"), (apikey.UNCHECKED, "(429)")),
        ((500, b'{"error": {"type": "Odd Type!"}}'), (apikey.UNCHECKED, "(500)")),
        ((401, b'{"error": "flat"}'), (apikey.REFUSED, "(401)")),
    ]
    for (status, body), (verdict, words) in rows:
        found = apikey.said(status, body)
        assert found[0] == verdict and words in found[1] and GOOD not in found[1]
    key = Secret(GOOD)
    unmade = apikey.asked(_unmade, {}, key)
    failing = apikey.asked(lambda settings: cast(Transport, _Failing()), {}, key)
    unread = await apikey.Check(settings=_unread, transport=_unmade).checked(cast(job.Context, Context([])), key)
    assert unmade == (apikey.UNCHECKED, apikey.UNCHECKED_SAID.format(why="ValueError"))
    assert failing == (apikey.UNCHECKED, apikey.UNCHECKED_SAID.format(why="Unknown"))
    assert unread == (apikey.UNCHECKED, apikey.UNCHECKED_SAID.format(why="OSError"))
    waited, backed = Context([]), Context([])
    other = Context([api.Refused("internal")])
    stopped = Context([GOOD])
    stopped.stopping.set()
    work = apikey.Check(transport=_unmade, wait=0.02, step=0.01)
    assert [await _run(work, ctx) for ctx in (waited, other, stopped)] == ["failed"] * 3
    unhanded = apikey.UNCHECKED_SAID.format(why=apikey.UNHANDED)
    assert [ctx.events[0]["text"] for ctx in (waited, other, stopped)] == [unhanded] * 3
    assert stopped.given == [GOOD]
    assert await _run(apikey.Check(transport=_unmade, wait=0.15, step=0.01), backed) == "failed"
    assert 2 <= backed.asked <= 6


def test_the_kind_is_the_page_s_alone_its_grant_holds_no_secret_and_its_plan_no_lock() -> None:
    assert names.CHECK_API_KEY in names.JOB_KINDS and job.WORK[names.CHECK_API_KEY] is apikey.work
    assert apikey.grant(names.CHECK_API_KEY, {}) == (names.CHECK_API_KEY, apikey.TARGET)
    assert apikey.grant(names.READ_STATUS, {}) is None
    assert keys.GRANTS[names.CHECK_API_KEY] == keys.Allowed(frozenset())
    assert (apikey.PLAN.locks({}), list(apikey.PLAN.stages({}))) == ({}, [apikey.STAGE])
    assert names.CHECK_API_KEY in admission.PAGE.own
    assert names.CHECK_API_KEY not in admission.ROLES[Role.BRIDGE].own
    assert all(names.CHECK_API_KEY not in methods.own for methods in admission.KINDS.values())


def test_the_api_is_opened_at_anthropic_through_the_proxy_and_certificates_of_the_fleet_s_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a mint opens GitHub's API: network_proxy chooses the proxy from the environment given, tls_ca_file's
    certificates join the computer's, and the context checks the server's name and certificate."""
    ca = tmp_path / "ca.pem"
    ca.write_text(proxmox_pki(tmp_path)["ca"])
    made: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(transports, "Transport", lambda base, **given: made.append((base, given)))
    env = {"HTTPS_PROXY": "http://env.test:8080"}
    apikey.opened({"network_proxy": "http://proxy.test:3128", "tls_ca_file": str(ca)}, env)
    apikey.opened({}, env)
    apikey.opened({"network_proxy": "none"}, env)
    assert apikey.API == "https://api.anthropic.com" and [base for base, _ in made] == [apikey.API] * 3
    assert [given["proxy"] for _, given in made] == ["http://proxy.test:3128", "http://env.test:8080", None]
    contexts = [cast(ssl.SSLContext, given["context"]) for _, given in made]
    assert all(one.verify_mode == ssl.CERT_REQUIRED and one.check_hostname for one in contexts)
    assert len(contexts[0].get_ca_certs()) == len(contexts[2].get_ca_certs()) + 1
