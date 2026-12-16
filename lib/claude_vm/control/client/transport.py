"""The client's one connection to its controller: `ssh` to the bridge with a fixed option list ahead of the person's
own config, a master opened once (`-O check`, then `ControlMaster=yes`) and lapsing a minute after its last session,
and one session a call speaking JSON-RPC a line, `hello` first, whose schema must be this release's (§16.11)."""

from __future__ import annotations

import collections
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final

from claude_vm.control.client.state import USER, Controller
from claude_vm.control.service import api

if TYPE_CHECKING:
    import subprocess

SSH: Final = "ssh"
API: Final = "api"
PERSIST: Final = 60
ALIVE: Final = 15
ALIVE_MOST: Final = 3
CONNECT: Final = 10
OPEN_MOST: Final = 30.0
LINE_MOST: Final = 1 << 21
STEP: Final = 65536
ERRORS: Final = "ssh.errors"
SAID_MOST: Final = 4096
UNREACHABLE: Final = "error: the controller {controller} cannot be reached at {address}: {why}. Nothing was asked of it"
SKEWED: Final = (
    "error: the controller {controller} runs release {release}, whose API is schema {schema}; this aw speaks schema"
    " {own}: bring the two to one release"
)

Run = Callable[..., "subprocess.CompletedProcess[bytes]"]
Start = Callable[..., "subprocess.Popen[bytes]"]


class Lost(Exception):
    """The connection ended, or never opened: why says what ssh said last."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class Answered(Exception):
    """A call refused by the controller: the error's code, its message (the API's table's) and its facts."""

    def __init__(self, code: str, message: str, facts: Mapping[str, str]) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.facts = facts


class Skewed(Exception):
    """The controller speaks a schema this release does not: the sentence says both."""


@dataclass(frozen=True)
class Hello:
    """hello's answer: the controller's release, its API's schema and the extensions it offers."""

    release: str
    schema: int
    extensions: frozenset[str]


def control_path(controller: Controller, control_dir: Path) -> str:
    """The master's socket in the shared control directory, or none where its path could not be bound."""
    from claude_vm import route

    fits = route.socket_fits(control_dir / ("0" * 40))
    return f"{control_dir}/%C" if fits else "none"


def options(controller: Controller, control_dir: Path) -> list[str]:
    """The options every ssh to the controller carries, first on its line so that no Host block loosens them."""
    pairs = {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "IdentityFile": str(controller.key),
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": str(controller.known_hosts),
        "GlobalKnownHostsFile": "none",
        "HostKeyAlias": controller.controller,
        "UpdateHostKeys": "no",
        "CheckHostIP": "no",
        "ForwardAgent": "no",
        "ForwardX11": "no",
        "ClearAllForwardings": "yes",
        "PermitLocalCommand": "no",
        "RequestTTY": "no",
        "ServerAliveInterval": str(ALIVE),
        "ServerAliveCountMax": str(ALIVE_MOST),
        "ConnectTimeout": str(CONNECT),
        "LogLevel": "INFO",
        "ControlPath": control_path(controller, control_dir),
    }
    return ["-T", *(word for name, value in pairs.items() for word in ("-o", f"{name}={value}"))]


def destination(controller: Controller) -> str:
    return f"{USER}@{controller.address}"


def master(controller: Controller, control_dir: Path, run: Run | None = None) -> None:
    """The master made sure of: none where the socket could not be bound; one found by -O check; else one opened,
    lapsing PERSIST seconds after its last session. Lost, with ssh's last line, where it could not be opened."""
    import subprocess

    run = run or subprocess.run
    words = options(controller, control_dir)
    if words[-1] == "ControlPath=none":
        return
    line = [SSH, *words]
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "process_group": 0, "timeout": OPEN_MOST}
    try:
        if run([*line, "-O", "check", destination(controller)], stderr=subprocess.DEVNULL, **quiet).returncode == 0:
            return
        with open(controller.folder / ERRORS, "wb") as errors:
            persisting = ["-o", "ControlMaster=yes", "-o", f"ControlPersist={PERSIST}", "-N", "-f"]
            opened = run([*line, *persisting, destination(controller)], stderr=errors, **quiet)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Lost(type(error).__name__) from None
    if opened.returncode != 0:
        raise Lost(said(controller.folder / ERRORS) or f"its ssh exited {opened.returncode}")


def said(path: Path) -> str:
    """The last line ssh wrote to path, one line; empty where it wrote none."""
    from claude_vm.text import one_line

    try:
        with open(path, "rb") as errors:
            errors.seek(max(0, os.fstat(errors.fileno()).st_size - SAID_MOST))
            tail = errors.read()
    except OSError:
        return ""
    lines = [line for line in tail.decode(errors="replace").splitlines() if line.strip()]
    return one_line(lines[-1], None) if lines else ""


class Session:
    """One session on the connection: requests written a line each, each answered by its ID, the notifications that
    come between kept in order for notice()."""

    def __init__(self, process: subprocess.Popen[bytes], errors: Path) -> None:
        self._process = process
        self._errors = errors
        self._buffer = bytearray()
        self._ident = 0
        self._notices: collections.deque[dict[str, Any]] = collections.deque()
        self.hello = Hello("", 0, frozenset())

    @staticmethod
    def open(controller: Controller, control_dir: Path, channel: str = API, start: Start | None = None) -> Session:
        """A session on channel, its ssh in a process group of its own; hello not yet asked."""
        import subprocess

        start = start or subprocess.Popen
        line = [SSH, *options(controller, control_dir), "-o", "ControlMaster=no", destination(controller), channel]
        errors = controller.folder / ERRORS
        try:
            with open(errors, "ab") as written:
                process = start(
                    line, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=written, process_group=0, bufsize=0
                )
        except OSError as error:
            raise Lost(type(error).__name__) from None
        return Session(process, errors)

    def greet(self, controller: Controller) -> Hello:
        """hello asked, its answer kept; Skewed where its schema is not this release's."""
        answer = self.call(api.HELLO, {})
        if not isinstance(answer, dict):
            raise Lost("hello was not answered with an object")
        release, schema, extensions = answer.get("release"), answer.get("schema"), answer.get("extensions")
        if not isinstance(release, str) or type(schema) is not int or not isinstance(extensions, list):
            raise Lost("hello was not answered as the API answers it")
        self.hello = Hello(release, schema, frozenset(item for item in extensions if isinstance(item, str)))
        if schema != api.SCHEMA:
            facts = {"controller": controller.controller, "release": release, "schema": schema, "own": api.SCHEMA}
            raise Skewed(SKEWED.format(**facts))
        return self.hello

    def call(self, method: str, params: Mapping[str, object]) -> object:
        """method's result; Answered for its error, Lost where the session ended first."""
        self._ident += 1
        ident = self._ident
        self._write({"jsonrpc": api.JSONRPC, "id": ident, "method": method, "params": dict(params)})
        while True:
            message = self._message()
            if "id" not in message:
                self._notices.append(message)
                continue
            answered = _answered(message)
            if answered is not None:
                raise answered
            if message.get("id") != ident:
                raise Lost(f"an answer came for request {message.get('id')!r}, not {ident}")
            return message.get("result")

    def notice(self) -> dict[str, Any]:
        """The next notification, in the order it came; Lost where the session ended first."""
        if self._notices:
            return self._notices.popleft()
        message = self._message()
        if "id" not in message:
            return message
        raise _answered(message) or Lost("an answer came that no request asked for")

    def close(self) -> None:
        """Standard input closed, so the session ends; ssh waited for."""
        import subprocess

        stdin = self._process.stdin
        if stdin is not None and not stdin.closed:
            try:
                stdin.close()
            except OSError:
                pass
        try:
            self._process.wait(timeout=OPEN_MOST)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()

    def _write(self, message: Mapping[str, object]) -> None:
        stdin = self._process.stdin
        line = json.dumps(message, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        try:
            assert stdin is not None
            stdin.write(line)
            stdin.flush()
        except (OSError, ValueError):
            raise self._lost() from None

    def _message(self) -> dict[str, Any]:
        while True:
            at = self._buffer.find(b"\n")
            if at >= 0:
                line = bytes(self._buffer[:at])
                del self._buffer[: at + 1]
                try:
                    message = json.loads(line)
                except (ValueError, RecursionError):
                    raise Lost("a line from the controller is not JSON") from None
                if not isinstance(message, dict):
                    raise Lost("a line from the controller is not a JSON-RPC message")
                return message
            if len(self._buffer) > LINE_MOST:
                raise Lost(f"a line from the controller is longer than {LINE_MOST} bytes")
            stdout: IO[bytes] | None = self._process.stdout
            assert stdout is not None
            chunk = os.read(stdout.fileno(), STEP)
            if not chunk:
                raise self._lost()
            self._buffer += chunk

    def _lost(self) -> Lost:
        import subprocess

        try:
            status = self._process.wait(timeout=OPEN_MOST)
        except subprocess.TimeoutExpired:
            self._process.kill()
            status = self._process.wait()
        return Lost(said(self._errors) or f"its ssh exited {status}")


def connect(controller: Controller, control_dir: Path, run: Run | None = None, start: Start | None = None) -> Session:
    """A session greeted on a master made sure of: what every call opens."""
    master(controller, control_dir, run)
    session = Session.open(controller, control_dir, start=start)
    try:
        session.greet(controller)
    except BaseException:
        session.close()
        raise
    return session


def _answered(message: Mapping[str, object]) -> Answered | None:
    error = message.get("error")
    if not isinstance(error, dict):
        return None
    data = error.get("data")
    data = data if isinstance(data, dict) else {}
    facts = {str(key): str(value) for key, value in data.items() if key != "code"}
    return Answered(str(data.get("code", "")), str(error.get("message", "")), facts)
