"""The client's one connection to its controller: `ssh` to the bridge reading no config (`-F none`) with a fixed option
list, a master one key's alone opened as the base opens its own (the control directory held by connections._owned, a
stale socket removed, another program's master taken) and lapsing a minute after its last session, and one session a
call speaking JSON-RPC a line, `hello` first, whose schema must be this release's (§16.11)."""

from __future__ import annotations

import collections
import hashlib
import json
import os
import signal
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Final, Protocol

from claude_vm.control.client.state import USER, Controller
from claude_vm.control.service import api
from claude_vm.schema import printer
from claude_vm.schema.words import Line

SSH: Final = "ssh"
API: Final = "api"
PERSIST: Final = 60
ALIVE: Final = 15
ALIVE_MOST: Final = 3
CONNECT: Final = 10
OPEN_MOST: Final = 30.0
END_MOST: Final = 1.0
LINE_MOST: Final = 1 << 21
STEP: Final = 65536
SAID_MOST: Final = 4096
SOCKET: Final = "c-"
TAKEN: Final = "already exists, disabling multiplexing"
UNREACHABLE: Final = "error: the controller {controller} cannot be reached at {address}: {why}. Nothing was asked of it"
REBUILDING: Final = (
    ": the controller's rebuild here has not reached its tailnet step, and this computer reaches the rebuilt"
    " controller only once that step gives it the old name and pins its host key here: run {again} again with the"
    " same export, which goes on from where it stopped"
)
REVIEWING: Final = "{message}; that computer ends it with {reviewed}"
REVIEWED: Final = Line("control", {"word": "reviewed"}, host_flag="")
SKEWED: Final = (
    "error: the controller {controller} runs release {release}, whose API is schema {schema}; this aw speaks schema"
    " {own}: bring the two to one release"
)

Run = Callable[..., Mapping[str, Any]]


class Process(Protocol):
    """What a session needs of its ssh: subprocess.Popen's."""

    pid: int
    stdin: IO[bytes] | None
    stdout: IO[bytes] | None

    def wait(self, timeout: float | None = None) -> int: ...

    def poll(self) -> int | None: ...


Start = Callable[..., Process]


class Lost(Exception):
    """The connection ended, or never opened: why says what ssh said last; refusal, the code the controller refused it
    with at hello (refused's), "" where it was never answered."""

    def __init__(self, why: str, refusal: str = "") -> None:
        super().__init__(why)
        self.why = why
        self.refusal = refusal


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


def socket(controller: Controller, control_dir: Path) -> Path | None:
    """The master's socket in the shared control directory, one key's alone: named for the controller, its address, the
    state folder's real path, the device and a digest of its key, so no other key's session rides it (a session on a
    master never authenticates). None where the key is unread or the path could not be bound or given to ssh."""
    from claude_vm import route

    try:
        key = hashlib.sha256(controller.key.read_bytes()).hexdigest()
    except OSError:
        return None
    held = (controller.controller, controller.address, os.path.realpath(controller.folder), controller.device, key)
    named = hashlib.sha256("\0".join(held).encode()).hexdigest()[:24]
    path = control_dir / f"{SOCKET}{named}"
    given = str(path)
    if "%" in given or any(ch in given for ch in '"\n\r\0'):
        return None
    return path if route.socket_fits(path) else None


def options(controller: Controller, control_dir: Path) -> list[str]:
    """The words every ssh to the controller starts with: no config of the person's or the system's read (-F none),
    then the options, each path quoted as one word."""
    from claude_vm.checks import vm_ssh_word

    shared = socket(controller, control_dir)
    pairs = {
        "BatchMode": "yes",
        "IdentitiesOnly": "yes",
        "IdentityFile": vm_ssh_word(controller.key),
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": vm_ssh_word(controller.known_hosts),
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
        "ControlPath": "none" if shared is None else vm_ssh_word(shared),
    }
    return ["-F", "none", "-T", *(word for name, value in pairs.items() for word in ("-o", f"{name}={value}"))]


def destination(controller: Controller) -> str:
    return f"{USER}@{controller.address}"


def master(controller: Controller, control_dir: Path, run: Run | None = None) -> None:
    """The master made sure of, as route.hop_held makes the hop's: none where no socket can be bound; the control
    directory made 0700 and held by connections._owned; then, under the socket's short lock in its own state folder
    (one key's socket, so two calls at once share one master, §16.11), one found by -O check, a stale socket removed,
    else one opened, lapsing PERSIST seconds after its last session. Lost with ssh's last line where none answers."""
    from claude_vm import route
    from claude_vm.runs import locks
    from claude_vm.ssh import connections

    shared = socket(controller, control_dir)
    if shared is None:
        return
    try:
        os.makedirs(control_dir, mode=0o700, exist_ok=True)
        connections._owned(control_dir)
    except connections.Unsafe as unsafe:
        raise Lost(str(unsafe)) from None
    except OSError as error:
        raise Lost(f"the control directory {control_dir}: {error.strerror or error}") from None
    with locks.short(controller.folder.parent, shared):
        own = {"process_group": connections.OWN_GROUP, "preexec_fn": connections.OWN_SIGNALS}
        _opened(controller, control_dir, shared, run or route._run, own)


def _opened(controller: Controller, control_dir: Path, shared: Path, run: Run, own: Mapping[str, Any]) -> None:
    line = [SSH, *options(controller, control_dir)]
    check = [*line, "-O", "check", destination(controller)]
    checked = run(check, OPEN_MOST, **own)
    if checked["rc"] == 0:
        return
    if not checked["killed"] and "Connection refused" in str(checked["said"]):
        try:
            os.unlink(shared)
        except FileNotFoundError:
            pass
        except OSError as error:
            raise Lost(f"{shared}: {error.strerror or error}") from None
    persisting = ["-o", "ControlMaster=yes", "-o", f"ControlPersist={PERSIST}", "-N", "-f"]
    opened = run([*line, *persisting, destination(controller)], OPEN_MOST, until=TAKEN, **own)
    if run(check, OPEN_MOST, **own)["rc"] == 0:
        return
    timed = f"no answer within {OPEN_MOST:g} s" if opened["killed"] else f"its ssh exited {opened['rc']}"
    raise Lost(_last(str(opened["said"])) or timed)


def unreachable(controller: Controller, why: str) -> str:
    """UNREACHABLE for controller, why ssh's last words; with REBUILDING, whatever the loss, where the record here
    names a rebuild whose tailnet step was not answered (card L90)."""
    from claude_vm.control import bootstrap

    said = UNREACHABLE.format(controller=controller.controller, address=controller.address, why=why)
    try:
        kept: Mapping[str, Any] = bootstrap.recorded(controller.folder) or {}
    except bootstrap.Refused:
        kept = {}
    if not kept.get("rebuild") or bootstrap.TAILNET in kept:
        return said
    return said + printer.said(REBUILDING, {"again": Line("control", {"rebuild": printer.PLACEHOLDER}, host_flag="")})


def told(answered: Answered) -> str:
    """What the controller said in refusing, REVIEWING's where it refused for a rebuild's review owed (card L90)."""
    if answered.code != api.REVIEW:
        return answered.message
    return printer.said(REVIEWING, {"message": answered.message, "reviewed": REVIEWED})


def _last(said: str) -> str:
    """ssh's last line of said, one line; empty where it said none."""
    from claude_vm.text import one_line

    lines = [line for line in said.replace("\r", "").splitlines() if line.strip()]
    return one_line(lines[-1], None) if lines else ""


class Session:
    """One session on the connection: requests written a line each, each answered by its ID, the notifications that
    come between kept in order for notice(); an answer to a request given up on (a Ctrl-C while it waited) passed over,
    its error raised."""

    def __init__(self, process: Process, errors: IO[bytes]) -> None:
        self._process = process
        self._errors = errors
        self._buffer = bytearray()
        self._ident = 0
        self._pending: set[int] = set()
        self._notices: collections.deque[dict[str, Any]] = collections.deque()
        self.hello = Hello("", 0, frozenset())

    @staticmethod
    def open(controller: Controller, control_dir: Path, channel: str = API, start: Start | None = None) -> Session:
        """A session on channel, its ssh in a process group of its own and its standard error a file of its own; hello
        not yet asked."""
        import subprocess

        start = start or subprocess.Popen
        line = [SSH, *options(controller, control_dir), "-o", "ControlMaster=no", destination(controller), channel]
        errors = tempfile.TemporaryFile()
        try:
            piped = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE}
            process = start(line, **piped, stderr=errors, process_group=0, bufsize=0)
        except OSError as error:
            errors.close()
            raise Lost(type(error).__name__) from None
        return Session(process, errors)

    def greet(self, controller: Controller) -> Hello:
        """hello asked, its answer kept; Skewed where its schema is not this release's."""
        from claude_vm.text import one_line

        answer = self.call(api.HELLO, {})
        if not isinstance(answer, dict):
            raise Lost("hello was not answered with an object")
        release, schema, extensions = answer.get("release"), answer.get("schema"), answer.get("extensions")
        if not isinstance(release, str) or type(schema) is not int or not isinstance(extensions, list):
            raise Lost("hello was not answered as the API answers it")
        release = one_line(release, 64)
        self.hello = Hello(release, schema, frozenset(item for item in extensions if isinstance(item, str)))
        if schema != api.SCHEMA:
            facts = {"controller": controller.controller, "release": release, "schema": schema, "own": api.SCHEMA}
            raise Skewed(SKEWED.format(**facts))
        return self.hello

    def send(self, method: str, params: Mapping[str, object]) -> int:
        """method written, its ID returned once the whole line is; Lost where the session ended first."""
        self._ident += 1
        ident = self._ident
        self._pending.add(ident)
        self._write({"jsonrpc": api.JSONRPC, "id": ident, "method": method, "params": dict(params)})
        return ident

    def answer(self, ident: int) -> object:
        """The result of the request ident; Answered for its error, Lost where the session ended first."""
        while True:
            message = self._message()
            if "id" not in message:
                self._notices.append(message)
                continue
            if self._passed(message, ident):
                continue
            other = message.get("id")
            if other != ident and other is not None:
                raise Lost("an answer came that no request asked for")
            self._pending.discard(ident)
            answered = _answered(message)
            if answered is not None:
                raise answered
            if other is None:
                raise Lost("an answer came that no request asked for")
            return message.get("result")

    def call(self, method: str, params: Mapping[str, object]) -> object:
        """method's result; Answered for its error, Lost where the session ended first."""
        return self.answer(self.send(method, params))

    def head(self) -> dict[str, Any]:
        """The next line, a JSON object: a bulk channel's header; Lost where the session ended first."""
        return self._message()

    def take(self, most: int) -> bytes:
        """The next bytes of the session, at most most (STEP at most at a read); none at its end."""
        if self._buffer:
            data = bytes(self._buffer[:most])
            del self._buffer[:most]
            return data
        stdout = self._process.stdout
        assert stdout is not None
        return os.read(stdout.fileno(), min(most, STEP))

    def notice(self) -> dict[str, Any]:
        """The next notification, in the order it came; Lost where the session ended first."""
        while True:
            if self._notices:
                return self._notices.popleft()
            message = self._message()
            if "id" not in message:
                return message
            if not self._passed(message, None):
                raise _answered(message) or Lost("an answer came that no request asked for")

    def close(self) -> None:
        """Standard input closed, so the session ends; ssh waited for, ended where it outlives OPEN_MOST."""
        stdin = self._process.stdin
        if stdin is not None and not stdin.closed:
            try:
                stdin.close()
            except OSError:
                pass
        self._ended(OPEN_MOST)

    def end(self) -> None:
        """The session ended at once, its ssh's group asked to stop and killed past END_MOST: for a stop, or a drop."""
        self._signal(signal.SIGTERM)
        self._ended(END_MOST)

    def _ended(self, within: float) -> None:
        import subprocess

        try:
            self._process.wait(timeout=within)
        except subprocess.TimeoutExpired:
            self._signal(signal.SIGKILL)
            self._process.wait()
        self._errors.close()

    def _signal(self, sent: signal.Signals) -> None:
        if self._process.poll() is None:
            try:
                os.killpg(self._process.pid, sent)
            except (ProcessLookupError, PermissionError):
                pass

    def _passed(self, message: Mapping[str, object], ident: int | None) -> bool:
        """Whether message answers a request given up on, other than ident: passed over, its error raised."""
        other = message.get("id")
        if other == ident or not isinstance(other, int) or other not in self._pending:
            return False
        self._pending.discard(other)
        answered = _answered(message)
        if answered is not None:
            raise answered
        return True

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
                try:
                    message = json.loads(bytes(self._buffer[:at]))
                except (ValueError, RecursionError):
                    raise Lost("a line from the controller is not JSON") from None
                del self._buffer[: at + 1]
                if not isinstance(message, dict):
                    raise Lost("a line from the controller is not a JSON-RPC message")
                return message
            if len(self._buffer) > LINE_MOST:
                raise Lost(f"a line from the controller is longer than {LINE_MOST} bytes")
            stdout = self._process.stdout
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
            self._signal(signal.SIGKILL)
            status = self._process.wait()
        try:
            self._errors.seek(max(0, os.fstat(self._errors.fileno()).st_size - SAID_MOST))
            said = self._errors.read().decode(errors="replace")
        except (OSError, ValueError):
            said = ""
        return Lost(_last(said) or f"its ssh exited {status}")


def connect(controller: Controller, control_dir: Path, run: Run | None = None, start: Start | None = None) -> Session:
    """A session greeted on a master made sure of: what every call opens."""
    master(controller, control_dir, run)
    session = Session.open(controller, control_dir, start=start)
    try:
        session.greet(controller)
    except Answered as answered:
        session.end()
        raise refused(answered) from None
    except BaseException:
        session.end()
        raise
    return session


def refused(answered: Answered) -> Lost:
    """A connection the controller refused at hello (an error of no request's, id null: a device unknown, revoked or
    not admitted), as the connection's own end, never a verb's refusal."""
    from claude_vm.text import one_line

    code = one_line(answered.code, 64)
    return Lost(f"it refused this connection ({code}: {one_line(answered.message)})", code or "refused")


def _answered(message: Mapping[str, object]) -> Answered | None:
    error = message.get("error")
    if not isinstance(error, dict):
        return None
    data = error.get("data")
    data = data if isinstance(data, dict) else {}
    facts = {str(key): str(value) for key, value in data.items() if key != "code"}
    return Answered(str(data.get("code", "")), str(error.get("message", "")), facts)
