"""A job: the one process of an instance of names.JOB_UNIT. Undumpable first, it takes the service's connection as
descriptor 3 and its own folder as a descriptor handed on it, answers with its unit and invocation, redeems its grant
at the key holder itself, runs its kind's work, numbers and appends its events, ends on the one cancel ladder, closes
its own masters and writes its exit record, the base's job.json, every write through that descriptor
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Any, Final, Protocol

from claude_vm.control import layer, names
from claude_vm.control.job import (
    apikey,
    backup,
    drawn,
    github,
    github_app,
    github_manifest,
    github_repos,
    images,
    keyed,
    opening,
    prove,
    signin,
    status_read,
    tailscale,
    units,
    verbs,
)
from claude_vm.control.job import take as taking
from claude_vm.control.job.opening import Fleet
from claude_vm.control.job.reach import Machines
from claude_vm.control.service.jobs import AGENT, CLONING, EVENTS, HANDED_IN, INPUTS, MACHINES, RECORD_MOST, SENT
from claude_vm.runs import children
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.secret import Secret, struck_all
from claude_vm.text import one_line, plain_text

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.keys.client import Keys
    from claude_vm.fleet import overrides
    from claude_vm.guest.layer2.step import Context as Step

FIRST: Final = 3
LINE_MOST: Final = 4096
WHY_MOST: Final = 1024
INVOCATION_HEX: Final = 32
MODE: Final = 0o644
RESULT_MODE: Final = 0o600
HANDED: Final = 2
CONTROL_MODE: Final = 0o700
POLL: Final = 0.05
SETTLE: Final = 2
MASTER_WAIT: Final = 3
BY_MOST: Final = 64
# §16.11
UNSTARTED_SAID: Final = (
    "The controller's connection to this job broke before the job began, as it does while the controller switches to"
    " another release: nothing ran. Ask for it again in a minute, once the switch is done."
)
SSH: Final = "ssh"
HOST: Final = "master"
TAIL_MOST: Final = 1 << 20
PIPE_LINE: Final = 1 << 24
WRITTEN: Final = re.compile(r"[a-z][a-z0-9-]{0,62}\.json")
SEALED: Final = re.compile(r"save-[1-9][0-9]{0,5}\.age")
SEALED_MODE: Final = 0o640
NOT_WRITTEN: Final = "unit.json"
NOT_HANDED: Final = ("NOTIFY_SOCKET", "LISTEN_FDS", "LISTEN_PID", "LISTEN_FDNAMES", "WATCHDOG_USEC", "WATCHDOG_PID")

Work = Callable[["Context"], Awaitable[str]]


@dataclass(frozen=True)
class Approved:
    """A machine the approval that admitted a job named: its name, identity and VMID."""

    name: str
    identity: str
    vmid: int


class Refused(Exception):
    """What the job does not take, said in one sentence."""


class Longer(Refused):
    """What the job was handed is longer than it takes (Context.handed)."""


class Events:
    """A job's numbered event file, open as handle, which it takes: each event one line, numbered on from the last
    whole line there, read by a follower as soon as add returns; a torn last line is ended first, so what follows is a
    line of its own. ended keeps each machine's last end, its outcome, stage and why, for the exit record."""

    def __init__(self, handle: int) -> None:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            os.close(handle)
            raise Refused(f"The job's {EVENTS} is no file of events.")
        self.handle = handle
        self.seq, self.torn = _numbered(handle)
        self.secrets: list[Secret] = []
        self.ended: dict[str, dict[str, object]] = {}
        self.stages: dict[str, object] = {}
        self.lock = threading.Lock()

    @classmethod
    def opened(cls, folder: int) -> Events:
        """The event file in the folder open as folder, made where there is none, never through a link."""
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
        events = cls(os.open(EVENTS, flags, MODE, dir_fd=folder))
        os.fchmod(events.handle, MODE)
        return events

    def add(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        """One event written, its number given back: every string made plain and struck of the job's secrets; one writer
        at a time, whichever thread writes."""
        said = _said({"kind": kind, "machine": machine, "text": text, "data": data}, self.secrets)
        assert isinstance(said, dict)
        with self.lock:
            line = json.dumps({"seq": self.seq + 1, "time": time.time(), **said}, separators=(",", ":")) + "\n"
            left = memoryview((("\n" if self.torn else "") + line).encode())
            self.torn = True
            _put(self.handle, left)
            self.torn = False
            self.seq += 1
            if isinstance(said["machine"], str) and isinstance(said["data"], dict):
                self._noted(kind, said["machine"], str(said["text"]), said["data"])
            return self.seq

    def _noted(self, kind: str, machine: str, text: str, data: Mapping[str, object]) -> None:
        if kind == "stage":
            self.stages[machine] = text
        elif kind == "join" and text in self.stages:
            self.stages[machine] = self.stages.pop(text)
        elif kind == "end":
            stage = data.get("stage", self.stages.get(machine))
            self.ended[machine] = {"outcome": data.get("outcome"), "stage": stage, "why": one_line(text, WHY_MOST)}

    def heard(self, event: runs.Event) -> None:
        """A base run's event (runs.job.Listener), added as it was emitted."""
        self.add(event.kind, event.machine, event.text, **event.data)

    def close(self) -> None:
        os.fsync(self.handle)
        os.close(self.handle)


@dataclass
class Child:
    process: asyncio.subprocess.Process
    ansible: bool


class Context:
    """What a kind's work is handed: its job's ID, method and arguments, a stop asked (stopping, which it reads between
    steps), its events, the secrets its grant allows to get and put, its inputs, its children, the base runs it works
    under, its shared connections, and the files it writes into its folder."""

    def __init__(self, job: Job) -> None:
        self._job = job

    @property
    def id(self) -> str:
        return self._job.id

    @property
    def method(self) -> str:
        return self._job.method

    @property
    def arguments(self) -> Mapping[str, object]:
        return self._job.arguments

    @property
    def approved(self) -> tuple[str, ...]:
        """The names of the machines the approval that admitted the job named; none where no approval did."""
        return self._job.approved

    @property
    def machines(self) -> tuple[Approved, ...]:
        """The machines the approval that admitted the job named, each whole (name, identity and VMID); none where no
        approval did."""
        return self._job.machines

    @property
    def agent(self) -> bool:
        """Whether an agent's device asked for the job (the service's AGENT in its inputs)."""
        return self._job.agent

    def values(
        self, host: str | None = None, machine: str | None = None, run: Mapping[str, object] | None = None
    ) -> Mapping[str, overrides.Value]:
        """Every setting's value for a run against host (and machine), with its layer, from the fleet's layer and the
        controller's own rows the service handed the job (control/layer.py), the run's own values (run) over them;
        Refused where it handed no layer or either cannot be read."""
        if self._job.layer is None:
            raise Refused("The service handed the job no fleet's settings.")
        try:
            return layer.resolved(self._job.layer, host, machine, controller=self._job.controller, run=run)
        except layer.Unread as unread:
            raise Refused(f"{str(unread)[:1].upper()}{str(unread)[1:]}.") from None

    def layers(self, host: str | None) -> overrides.Layers:
        """The three layers a run against host reads (overrides.Layers) from the fleet's layer and the controller's own
        rows the service handed: what a run's reads of the fleet's settings files take in the job's home (paths.Handed,
        card L58); overrides.Refused where it handed no layer or either cannot be read."""
        from claude_vm.fleet import overrides as files

        if self._job.layer is None:
            raise files.Refused("The service handed the job no fleet's settings.")
        try:
            return layer.layers(self._job.layer, host, controller=self._job.controller)
        except layer.Unread as unread:
            raise files.Refused(f"{str(unread)[:1].upper()}{str(unread)[1:]}.") from None

    @property
    def files(self) -> Mapping[str, Any] | None:
        """The fleet's record and its hosts' files the service handed the job (control/layer.py's files), a host opened
        from (control/job/opening.py); None where it handed none."""
        return self._job.files

    def settings(self, host: str | None = None, machine: str | None = None) -> dict[str, object]:
        """values' values alone."""
        return {name: value.value for name, value in self.values(host, machine).items()}

    @property
    def home(self) -> str:
        """The job's own folder, made its alone before the work: every child's HOME."""
        return self._job.home

    @property
    def stopping(self) -> asyncio.Event:
        return self._job.stopping

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        return self._job.events.add(kind, machine, text, **data)

    def hold(self, value: str) -> Secret:
        """value as a Secret, struck from every event from here on."""
        return self._job.held(value)

    async def secret(self, name: str) -> Secret:
        """A secret the grant's kind allows, struck from every event from here on."""
        said = await self._job.granted().ask("secret.get", {"name": name})
        return self._job.held(said.get("value"))

    async def setting(self, name: str) -> dict[str, object]:
        """A fleet's setting the key holder keeps (setting.get), a mapping, where the grant's kind reads it, each of its
        strings with a secret's shape (service/settings.py's secret) struck from every event from here on."""
        from claude_vm.control.service.settings import secret
        from claude_vm.fleet.overrides import strings

        said = await self._job.granted().ask("setting.get", {"name": name})
        value = said.get("value")
        if not isinstance(value, dict):
            raise Refused("The key holder answered no setting.")
        for text in strings(value):
            if secret([text]):
                self._job.held(text)
        return value

    async def put(self, name: str, value: Secret) -> int:
        """value kept as name in the key holder's store, where the grant's kind allows; the version it is kept as."""
        said = await self._job.granted().ask("secret.put", {"name": name, "value": value.reveal()})
        version = said.get("version")
        if not isinstance(version, int):
            raise Refused("The key holder answered no version.")
        return version

    async def signed(self, name: str, issuer: Secret) -> Secret:
        """A JWT for issuer the key holder signs by the key name, which never leaves it; struck from every event."""
        said = await self._job.granted().ask("sign.jwt", {"name": name, "issuer": issuer.reveal()})
        return self._job.held(said.get("jwt"))

    async def file(self, host: str, key: str) -> bool:
        """key, a VM's public host key, filed under host, its identity, for the fleet key the job's ssh signs with
        through the relay, where the grant's kind may file one: whether it was filed now, not before."""
        said = await self._job.granted().ask("host.file", {"host": host, "key": key})
        return said.get("filed") is True

    async def known(self, host: str) -> str:
        """The public key filed under host, a VM's identity, for the fleet key, "<type> <base64>", where the grant's
        kind signs and names that host: refused host.unfiled where none is."""
        said = await self._job.granted().ask("host.key", {"host": host})
        return str(said.get("key"))

    async def public(self, name: str = "") -> str:
        """The fleet key's public line, "<type> <base64>", where the grant allows it (key.public, Allowed.public, card
        L81): the line a VM a kind makes takes in its first boot's keys, or the status read counts as its controller's
        own (live check F8); name's, the probe key's, where the kind writes the read job's line or reads as it (card
        L84). Refused where the key holder answers no such line."""
        from claude_vm.ssh import hostkeys

        said = await self._job.granted().ask("key.public", {"name": name} if name else {})
        key = said.get("key")
        try:
            return hostkeys.parse(key if isinstance(key, str) else "").text
        except hostkeys.Refused:
            raise Refused("The key holder answered no public key.") from None

    async def facts(self, host: str) -> Mapping[str, object]:
        """What the key holder tells a status read of the fleet's secrets for host, one of the hosts its grant was
        opened with: the names held, those held empty, the Tailscale key's kind and the identities filed for the fleet
        key (status/held.py), never a value (card L46j)."""
        return await self._job.granted().ask("status.facts", {"host": host})

    async def keyed(self, host: str) -> str:
        """The VMs' password keyed with host's own token as configure keys it, the key holder's answer to a status read
        of host, one of the hosts its grant was opened with: "" where either is not held; never the password (L46j)."""
        said = await self._job.granted().ask("status.keyed", {"host": host})
        return str(said.get("keyed") or "")

    async def unfile(self, host: str) -> bool:
        """host, a VM's identity (or a proof's own listed machine's), taken out of the hosts the fleet key signs for
        through the relay, where the grant's kind may take one out: whether it was filed."""
        said = await self._job.granted().ask("host.unfile", {"host": host})
        return said.get("unfiled") is True

    async def take(self, name: str) -> Secret:
        """An input put for this job, taken once."""
        said = await self._job.granted().ask("input.take", {"name": name})
        return self._job.held(said.get("value"))

    async def start(
        self,
        argv: Sequence[str],
        *,
        ansible: bool = False,
        env: Mapping[str, str] | None = None,
        output: bool = False,
        piped: bool = False,
    ) -> asyncio.subprocess.Process:
        """argv started in a session of its own, its standard input /dev/null, its output and error piped where output
        (with piped, its standard input and output pipes the work holds, a line PIPE_LINE at most), its HOME the job's
        home and its TMPDIR the unit's runtime directory; Refused once a stop is asked, and for ssh, whose children are
        the SSH runner's. An Ansible child is the one the ladder interrupts first."""
        import asyncio

        if self._job.stopping.is_set():
            raise Refused("A stop is asked: the job starts nothing more.")
        if not argv or os.path.basename(argv[0]) == SSH:
            raise Refused("An ssh child is the SSH runner's: a job starts none of its own.")
        given = {key: value for key, value in (os.environ if env is None else env).items() if key not in NOT_HANDED}
        given["HOME"] = self._job.home
        given["TMPDIR"] = str(self._job.runtime)
        pipe = asyncio.subprocess.PIPE
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=pipe if piped else asyncio.subprocess.DEVNULL,
            stdout=pipe if piped or output else None,
            stderr=pipe if output else None,
            env=given,
            start_new_session=True,
            limit=PIPE_LINE,
        )
        self._job.children.append(Child(process, ansible))
        return process

    @contextlib.contextmanager
    def shielded(self) -> Generator[None]:
        """A window a stop's ladder waits for, up to its grace, before it ends the work's children and the work."""
        self._job.shielded += 1
        try:
            yield
        finally:
            self._job.shielded -= 1

    @contextlib.contextmanager
    def outlasted(self, holding: Callable[[], bool]) -> Generator[None]:
        """A window past a stop's grace: while holding() says so (a base run's shield, a clone or a deletion under way),
        the ladder waits on, as a computer's grace waits for a shield; the unit's own limits bound it."""
        self._job.outlasting.append(holding)
        try:
            yield
        finally:
            self._job.outlasting.remove(holding)

    def register(self, run: runs.Job) -> None:
        """run, a base run the work's workflow runs under: its children (runs/children.py) end on the job's ladder as
        the job's own, its Ansible children's groups interrupted first; each clone it records is named in the exit
        record at once (§16.11)."""
        if run not in self._job.runs:
            self._job.runs.append(run)
            run.heed(self._job.cloned)

    async def exported(self) -> tuple[str, dict[str, str]]:
        """The key holder's store as its document, ciphertext alone, and the public host key it files under each VM's
        identity, where the grant's kind allows (store.export)."""
        return _exported(await self._job.granted().ask("store.export", {}))

    async def wrapped(self) -> tuple[str, dict[str, str], str, str]:
        """exported's document and host keys with the hand-back's wrap, the store's identity sealed to the computer the
        key holder keeps, and that computer's recipient, where the grant's kind allows (store.export, §16.11)."""
        said = await self._job.granted().ask("store.export", {})
        document, hosts = _exported(said)
        wrap, recipient = said.get("wrap"), said.get("recipient")
        if not (isinstance(wrap, str) and isinstance(recipient, str)):
            raise Refused("The key holder answered no wrap of the store's identity.")
        return document, hosts, wrap, recipient

    async def fleet_opted(self) -> bool:
        """The fleet's github_app as the service reads it now (api.FLEET_OPTED, asked on its API's socket as the job's
        account), never the layer handed at the job's start; Refused where the service does not answer it."""
        from claude_vm.control.keys.client import Keys
        from claude_vm.control.service.api import FLEET_OPTED
        from claude_vm.control.service.api import Refused as Answered

        try:
            asking = await Keys.connect(self._job.api_path)
        except (OSError, Answered) as error:
            raise Refused(f"The service is not reached for {FLEET_OPTED}: {error}.") from None
        try:
            said = await asking.ask(FLEET_OPTED, {})
        except Answered as refused:
            raise Refused(f"The service did not answer {FLEET_OPTED} ({refused.code}).") from None
        finally:
            await asking.aclose()
        return said.get("opted") is True

    def input(self, name: str) -> object:
        """The entry name of the job's inputs, as the service wrote them (jobs.Jobs.launch); None where none."""
        return self._job.inputs.get(name)

    def handed(self, most: int) -> bytes:
        """What the service handed the job in its folder (HANDED_IN): a plain file the service's, never a link, of most
        bytes at most; Refused where there is none or it is no such file, Longer by its size before a byte is read."""
        try:
            flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
            handle = os.open(HANDED_IN, flags, dir_fd=self._job.folder)
        except OSError:
            raise Refused("The service handed the job nothing.") from None
        with os.fdopen(handle, "rb") as stream:
            seen = os.fstat(handle)
            if not stat.S_ISREG(seen.st_mode) or seen.st_uid == self._job.account:
                raise Refused("What the job was handed is no file of the service's.")
            if seen.st_size > most:
                raise Longer(f"What the job was handed is longer than the {most} bytes it takes.")
            data = stream.read(most + 1)
        if len(data) > most:
            raise Longer(f"What the job was handed is longer than the {most} bytes it takes.")
        return data

    def write(self, name: str, text: str) -> None:
        """text as the file name in the job's folder, replaced whole (replace), for the service to read as it lands;
        Refused for a name off WRITTEN's pattern or one of the job's own files."""
        if not WRITTEN.fullmatch(name) or name in (runs.RECORD, EVENTS, INPUTS, NOT_WRITTEN):
            raise Refused(f"A job's work writes no file named {name}.")
        replace(self._job.folder, name, text)

    def created(self, name: str) -> IO[bytes]:
        """A new file name in the job's folder, SEALED_MODE, opened to be written: a save sealed for the service to
        hand on; Refused for a name off SEALED's pattern, FileExistsError for one there already."""
        if not SEALED.fullmatch(name):
            raise Refused(f"A job's work seals no file named {name}.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        handle = os.open(name, flags, SEALED_MODE, dir_fd=self._job.folder)
        os.fchmod(handle, SEALED_MODE)
        return os.fdopen(handle, "wb")

    def removed(self, name: str) -> None:
        """The file name the work made in the job's folder (created's or write's) removed, where it is there."""
        own = (runs.RECORD, EVENTS, INPUTS, NOT_WRITTEN)
        if not (SEALED.fullmatch(name) or WRITTEN.fullmatch(name)) or name in own:
            raise Refused(f"A job's work removes no file named {name}.")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=self._job.folder)

    @property
    def shared(self) -> str:
        """The job's own control directory (units.CONTROL), every shared connection of its runs' in it (§16.11)."""
        return self._job.control

    def control(self, account: str, port: int = units.SSH_PORT) -> str:
        """The path of the job's shared connection to a machine reached as account at port, its folder made the job's
        alone; Refused off Linux and where the path does not fit (units.fits)."""
        if sys.platform != "linux":
            raise Refused("A job's control directory is a Linux unit's.")
        control = self._job.control
        if not units.fits(account, port, control):
            raise Refused(f"A connection reached as {account} has no socket short enough in {control}.")
        _private(control)
        return units.control_path(account, port, control)


class Job:
    """One job on connection, the service's, as the instance unit with invocation; its folder the descriptor handed
    on the connection, runtime the unit's runtime directory (the work's temporary directory), home the job's own
    folder (HOME; by default runtime), account the job's own uid, which the folder and its inputs must not be of, keys
    the key holder's socket."""

    stopped: asyncio.Future[str]
    events: Events

    def __init__(
        self,
        connection: socket.socket,
        unit: str,
        *,
        invocation: str,
        runtime: Path,
        keys: str | Path = names.KEYS_SOCKET,
        api: str | Path = names.API_SOCKET,
        work: Mapping[str, Work] | None = None,
        grace: float = units.GRACE,
        control: str = units.CONTROL,
        home: str | None = None,
        ssh: str = SSH,
        environ: Mapping[str, str] = os.environ,
        account: int | None = None,
        signals: bool = False,
    ) -> None:
        import asyncio

        self.connection = connection
        self.unit = unit
        self.invocation = invocation
        self.runtime = Path(runtime)
        self.account = os.getuid() if account is None else account
        self.folder = -1
        self.keys_path = keys
        self.api_path = api
        self.work = WORK if work is None else work
        self.grace = grace
        self.control = control
        self.home = str(self.runtime) if home is None else home
        self.ssh = ssh
        self.environ = environ
        self.signals = signals
        self.stopping = asyncio.Event()
        self.id = ""
        self.method = ""
        self.arguments: Mapping[str, object] = {}
        self.approved: tuple[str, ...] = ()
        self.machines: tuple[Approved, ...] = ()
        self.agent = False
        self.layer: Mapping[str, object] | None = None
        self.controller: Mapping[str, object] = {}
        self.files: Mapping[str, Any] | None = None
        self.inputs: Mapping[str, object] = {}
        self.record: dict[str, object] = {}
        self.children: list[Child] = []
        self.runs: list[runs.Job] = []
        self.shielded = 0
        self.outlasting: list[Callable[[], bool]] = []
        self.fault: str | None = None
        self.keys: Keys | None = None
        self.began = False
        self.writing = threading.RLock()

    async def run(self) -> int:
        """The job, from its handshake to its exit record: 0 once the record says how it ended; Refused, with nothing
        recorded, where the handshake is not the service's."""
        import asyncio

        loop = asyncio.get_running_loop()
        self.stopped = loop.create_future()
        try:
            self._named(*await asyncio.to_thread(received, self.connection, 1))
            self.events = Events.opened(self.folder)
            result = self._result()
        except Refused:
            self.connection.close()
            if self.folder >= 0:
                os.close(self.folder)
            raise
        self.record = {"id": self.id, "verb": self.method, "pid": os.getpid(), "started": time.time(), "stop": None}
        self._write()
        watchdog = writer = None
        try:
            try:
                answer = framed({"unit": self.unit, "invocation": self.invocation})
                socket.send_fds(self.connection, [answer], [result, self.events.handle])
            finally:
                os.close(result)
            reader, writer = await asyncio.open_unix_connection(sock=self.connection, limit=LINE_MOST)
            notify("READY=1", self.environ)
            watchdog = asyncio.create_task(self._watchdog())
            self.events.add("job.started", None, "", unit=self.unit, invocation=self.invocation)
            if self.signals:
                loop.add_signal_handler(signal.SIGTERM, self.stop, "SIGTERM")
            outcome, why = await self._granted_run(reader, writer)
        except Exception as error:
            unstarted = isinstance(error, ConnectionError) and not self.began
            outcome, why = "failed", UNSTARTED_SAID if unstarted else one_line(f"{type(error).__name__}: {error}", None)
        try:
            await self._end(outcome, why)
        finally:
            if self.signals:
                loop.remove_signal_handler(signal.SIGTERM)
            if watchdog is not None:
                watchdog.cancel()
            if writer is None:
                self.connection.close()
            else:
                writer.close()
            os.close(self.folder)
        return 0

    def stop(self, by: str) -> None:
        """A stop asked by by: the ladder starts, once."""
        if not self.stopped.done():
            self.stopped.set_result(by)
            self.stopping.set()

    def granted(self) -> Keys:
        if self.keys is None:
            raise Refused("The job holds no grant: it is handed no secret.")
        return self.keys

    def held(self, value: object) -> Secret:
        if not isinstance(value, str):
            raise Refused("The key holder answered no value.")
        secret = Secret(value)
        self.events.secrets.append(secret)
        return secret

    def _named(self, asked: Mapping[str, object] | None, handed: Sequence[int]) -> None:
        if len(handed) == 1:
            self.folder = handed[0]
        else:
            close_all(handed)
        job = None if asked is None else asked.get("id")
        if not isinstance(job, str) or not patterns.full("job_id", job):
            raise Refused("The service named no job.")
        seen = os.fstat(self.folder) if self.folder >= 0 else None
        if seen is None or not stat.S_ISDIR(seen.st_mode) or seen.st_uid == self.account:
            raise Refused(f"The service handed job {job} no folder made for it.")
        inputs = document(INPUTS, self.account, self.folder, others=True)
        method, arguments = inputs.get("method"), inputs.get("arguments")
        if not isinstance(method, str) or not isinstance(arguments, dict):
            raise Refused(f"Job {job}'s inputs name no method and its arguments.")
        self.id, self.method, self.arguments, self.inputs = job, method, arguments, inputs
        machines = inputs.get(MACHINES)
        listed = machines if isinstance(machines, list) else []
        self.approved = tuple(str(one["name"]) for one in listed if isinstance(one, dict) and "name" in one)
        self.machines = _whole(listed)
        self.agent = inputs.get(AGENT) is True
        layered, own, files = inputs.get(layer.INPUT), inputs.get(layer.OWN), inputs.get(layer.FILES)
        self.layer = layered if isinstance(layered, dict) else None
        self.controller = own if isinstance(own, dict) else {}
        self.files = files if isinstance(files, dict) else None

    def _result(self) -> int:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        return os.open(self.runtime / units.RESULT, flags, RESULT_MODE)

    async def _granted_run(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> tuple[str, str]:
        import asyncio

        from claude_vm.control.keys.client import Keys
        from claude_vm.control.service.api import Refused as Answered

        handed = await self._unless_stopped(_line(reader))
        if self.stopped.done():
            return "cancelled", f"Stopped by {self.stopped.result()} before it began."
        if handed is None:
            return "failed", UNSTARTED_SAID
        grant = handed.get("grant") if isinstance(handed, dict) else None
        redeemed = False
        if isinstance(grant, str):
            try:
                self.keys = await Keys.connect(self.keys_path)
                said = await self.keys.ask("grant.redeem", {"grant": grant})
                redeemed = said.get("job_id") == self.id
            except (OSError, Answered) as error:
                self.events.add("job.redeem", None, "", refused=getattr(error, "code", type(error).__name__))
        writer.write(framed({"redeemed": redeemed}))
        await writer.drain()
        if isinstance(grant, str) and not redeemed:
            return "failed", "The key holder did not redeem the job's grant."
        watching = asyncio.create_task(self._cancels(reader))
        try:
            return await self._worked()
        finally:
            watching.cancel()

    async def _worked(self) -> tuple[str, str]:
        import asyncio

        self.began = True
        work = self.work.get(self.method)
        if work is None:
            return "failed", f"No work is done for {self.method}."
        if self.stopping.is_set():
            return "cancelled", f"Stopped by {self.stopped.result()} before it began."
        _private(self.home)
        with _temporary(self.runtime):
            task = asyncio.create_task(_outcome(work(Context(self))))
            await asyncio.wait({task, self.stopped}, return_when=asyncio.FIRST_COMPLETED)
            if task.done():
                return task.result()
            await self._ladder(task)
        if self.fault is not None:
            return "failed", self.fault
        return "cancelled", f"Stopped by {self.stopped.result()}."

    async def _ladder(self, task: asyncio.Task[tuple[str, str]]) -> None:
        import asyncio

        by = self.stopped.result()
        self.record["stop"] = {"by": by, "at": time.time()}
        self._write()
        interrupted = self._running(ansible=True)
        _signalled(interrupted, signal.SIGINT)
        self.events.add("job.stop", None, "", by=by, interrupted=len(interrupted))
        deadline = asyncio.get_running_loop().time() + self.grace
        while not task.done() and (self.shielded or set(interrupted) & set(self._running(ansible=True))):
            if asyncio.get_running_loop().time() >= deadline and not any(holds() for holds in self.outlasting):
                break
            await asyncio.wait({task}, timeout=POLL)
        _signalled(self._running(), signal.SIGTERM)
        task.cancel()
        await asyncio.wait({task}, timeout=SETTLE)

    async def _unless_stopped[T](self, asked: Awaitable[T]) -> T | None:
        import asyncio

        task = asyncio.ensure_future(asked)
        await asyncio.wait({task, self.stopped}, return_when=asyncio.FIRST_COMPLETED)
        if not task.done():
            task.cancel()
            return None
        return task.result()

    async def _cancels(self, reader: asyncio.StreamReader) -> None:
        while True:
            try:
                said = await _line(reader)
            except Refused as refused:
                self.fault = str(refused)
                self.stop("the service's connection")
                return
            if said is None:
                return
            by = said.get("cancel")
            if isinstance(by, str):
                self.stop(one_line(by, BY_MOST))

    async def _watchdog(self) -> None:
        import asyncio

        every, pid = self.environ.get("WATCHDOG_USEC", ""), self.environ.get("WATCHDOG_PID", "")
        if not every.isdigit() or int(every) == 0 or pid not in ("", str(os.getpid())):
            return
        while True:
            notify("WATCHDOG=1", self.environ)
            await asyncio.sleep(int(every) / 2e6)

    def _running(self, ansible: bool = False) -> list[int]:
        own = [
            child.process.pid
            for child in self.children
            if child.process.returncode is None and (child.ansible or not ansible)
        ]
        kind = children.ANSIBLE if ansible else None
        return own + [child.pid for run in self.runs for child in children.live(run, kind)]

    async def _settled(self) -> None:
        import asyncio

        deadline = asyncio.get_running_loop().time() + SETTLE
        while self._running() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(POLL)

    async def _masters(self) -> None:
        import asyncio

        try:
            found = [entry.path for entry in os.scandir(self.control)]
        except OSError:
            return
        sockets = [path for path in found if stat.S_ISSOCK(os.lstat(path).st_mode)]
        await asyncio.gather(*(self._exited(path) for path in sockets), return_exceptions=True)

    async def _exited(self, path: str) -> None:
        import asyncio

        process = await asyncio.create_subprocess_exec(
            self.ssh, "-F", "none", "-o", f"ControlPath={path}", "-O", "exit", "--", HOST,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )  # fmt: skip
        try:
            await asyncio.wait_for(process.wait(), MASTER_WAIT)
        except TimeoutError:
            process.kill()
            await process.wait()

    async def _end(self, outcome: str, why: str) -> None:
        _signalled(self._running(), signal.SIGTERM)
        await self._settled()
        _signalled(self._running(), signal.SIGKILL)
        await self._settled()
        await self._masters()
        _removed(self.runs)
        if self.keys is not None:
            await self.keys.aclose()
        self.record.update(outcome=outcome, exit=0, ended=time.time(), why=why)
        coded = {"code": drawn.UNSTARTED} if why == UNSTARTED_SAID else {}
        self.events.add("end", None, why, outcome=outcome, **coded)
        if self.events.ended:
            self.record.update(machine_outcomes=dict(self.events.ended))
        self._carried()
        self.events.close()
        self._write()
        notify("STOPPING=1", self.environ)

    def cloned(self) -> None:
        """The machines and clones the base runs' records name written into the exit record as they stand."""
        with self.writing:
            self._carried()
            self._write()

    def _carried(self) -> None:
        named = _runs_named(run.read() for run in self.runs)
        for field in (CLONING, SENT):
            self.record.pop(field, None)
        self.record.update(named)

    def _write(self) -> None:
        with self.writing:
            said = _said(self.record, self.events.secrets)
            replace(self.folder, runs.RECORD, json.dumps(said, indent=2) + "\n")


def _removed(made: Iterable[runs.Job]) -> None:
    """Each run directory this process made for the base runs made, removed (opening's, card L59b): one left is the
    job's runtime folder's, which systemd removes with the job."""
    from claude_vm.runs import rundir

    for run in made:
        if rundir.made(run) is not None:
            with contextlib.suppress(OSError, ValueError, RuntimeError):
                rundir.remove(run)


def _runs_named(records: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """The machines the base runs' records name, as the base's record names them, each clone they sent that no run saw
    end (cloning), by its name, and each name they sent a clone for (sent); neither of the last two where a record
    lacks either (§16.11)."""
    named: dict[str, object] = {"machines": [], "making": {}, "names": {}, CLONING: {}, SENT: []}
    whole = True
    for record in records:
        whole = whole and isinstance(record.get(CLONING), dict) and isinstance(record.get(SENT), list)
        for field, kept in named.items():
            found = record.get(field)
            if isinstance(kept, list) and isinstance(found, list):
                kept.extend(each for each in found if isinstance(each, str) and each not in kept)
            elif field == CLONING and isinstance(kept, dict) and isinstance(found, dict):
                kept.update((str(key), value) for key, value in found.items())
            elif isinstance(kept, dict) and isinstance(found, dict):
                kept.update((key, value) for key, value in found.items() if isinstance(value, str))
    return named if whole else {field: kept for field, kept in named.items() if field not in (CLONING, SENT)}


def take(environ: Mapping[str, str], pid: int, first: int = FIRST) -> socket.socket:
    """The one connection systemd handed this process (LISTEN_FDS, LISTEN_PID), as descriptor first."""
    if environ.get("LISTEN_FDS") != "1" or environ.get("LISTEN_PID") != str(pid):
        raise Refused("systemd handed the job no one connection.")
    connection = socket.socket(fileno=first)
    if connection.family != socket.AF_UNIX or connection.type != socket.SOCK_STREAM:
        connection.detach()
        raise Refused("The job's descriptor is no stream connection of the job socket.")
    return connection


def notify(message: str, environ: Mapping[str, str]) -> None:
    """message sent to systemd's notify socket, where environ names one."""
    path = environ.get("NOTIFY_SOCKET", "")
    if not path:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as sent:
        sent.connect("\0" + path[1:] if path.startswith("@") else path)
        sent.send(message.encode())


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] = os.environ,
    work: Mapping[str, Work] | None = None,
) -> int:
    """The unit's main process: `--unit <its name>`, undumpable before it takes anything, its kinds' work work; 1, said
    on standard error, where it is no job's."""
    import asyncio

    from claude_vm.fleet import vaultkey

    words = list(sys.argv[1:] if argv is None else argv)
    invocation, runtime = environ.get("INVOCATION_ID", ""), environ.get("RUNTIME_DIRECTORY", "")
    try:
        if len(words) != 2 or words[0] != "--unit":
            raise Refused("A job is started as `--unit <its unit>`.")
        if len(invocation) != INVOCATION_HEX or not os.path.isabs(runtime):
            raise Refused("A job runs in a unit of systemd's, with its invocation and runtime directory.")
        vaultkey.undumpable()
        connection = take(environ, os.getpid())
        job = Job(connection, words[1], invocation=invocation, runtime=Path(runtime), work=work, signals=True)
        return asyncio.run(job.run())
    except (Refused, vaultkey.Failed) as refused:
        print(f"{names.JOB}: {plain_text(refused)}", file=sys.stderr)
        return 1


async def _outcome(running: Awaitable[str]) -> tuple[str, str]:
    try:
        said = await running
    except Exception as error:
        return "failed", one_line(f"{type(error).__name__}: {error}", None)
    if said in runs.OUTCOMES:
        return said, f"Its work ended: {said}."
    return "failed", "The work ended with no outcome."


def received(connection: socket.socket, most: int) -> tuple[dict[str, object] | None, list[int]]:
    """One line read from connection, a blocking socket, with the descriptors handed with it, at most most of them and
    none inheritable: None where the connection ends first; Refused, each descriptor closed, where it is no line."""
    said, handed = b"", list[int]()
    try:
        while not said.endswith(b"\n") and len(said) <= LINE_MOST:
            try:
                chunk, fds, _, _ = socket.recv_fds(connection, LINE_MOST + 1 - len(said), most)
            except ConnectionResetError:
                chunk, fds = b"", list[int]()
            handed += fds
            for handle in fds:
                os.set_inheritable(handle, False)
            if not chunk:
                break
            said += chunk
        if not said:
            close_all(handed)
            return None, []
        found = json.loads(said) if said.endswith(b"\n") and len(handed) <= most else None
    except (ValueError, RecursionError):
        found = None
    except BaseException:
        close_all(handed)
        raise
    if not isinstance(found, dict):
        close_all(handed)
        raise Refused("The other end sent a line that is not one.")
    return found, handed


def replace(folder: int, name: str, text: str, mode: int = MODE) -> None:
    """text as the file name in the folder open as folder, written whole into a scratch file there and renamed over
    it: a link at name is replaced, never followed."""
    scratch = f".{name}.{os.urandom(8).hex()}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    handle = os.open(scratch, flags, mode, dir_fd=folder)
    try:
        try:
            os.fchmod(handle, mode)
            _put(handle, memoryview(text.encode()))
            os.fsync(handle)
        finally:
            os.close(handle)
        os.replace(scratch, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(scratch, dir_fd=folder)
        raise
    os.fsync(folder)


# §16.8
def _put(handle: int, view: memoryview) -> None:
    """view written to handle whole."""
    while view:
        view = view[os.write(handle, view) :]


def _whole(listed: Sequence[object]) -> tuple[Approved, ...]:
    """Each machine of an approval's list that is given whole: a name and an identity, strings, and a VMID, a number."""
    return tuple(
        Approved(one["name"], one["identity"], one["vmid"])
        for one in listed
        if isinstance(one, dict)
        and isinstance(one.get("name"), str)
        and isinstance(one.get("identity"), str)
        and type(one.get("vmid")) is int
    )


def close_all(handles: Iterable[int]) -> None:
    """Each of handles closed."""
    for handle in handles:
        os.close(handle)


async def _line(reader: asyncio.StreamReader) -> dict[str, object] | None:
    import asyncio

    try:
        said = json.loads(await reader.readuntil(b"\n"))
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    except (ValueError, asyncio.LimitOverrunError):
        raise Refused("The service sent a line that is not one.") from None
    if not isinstance(said, dict):
        raise Refused("The service sent a line that is not one.")
    return said


def framed(said: Mapping[str, object]) -> bytes:
    """said as one line of the job's connection."""
    return json.dumps(dict(said), separators=(",", ":")).encode() + b"\n"


def document(path: Path | str, owner: int, folder: int | None = None, *, others: bool = False) -> dict[str, object]:
    """The JSON object in the regular file at path (in the folder open as folder, where given) that owner owns (any
    owner but owner, where others), read through no link, never waiting on a FIFO, and at most RECORD_MOST bytes of
    it; {} where there is none."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
    except OSError:
        return {}
    with os.fdopen(handle, "rb") as stream:
        seen = os.fstat(handle)
        if not stat.S_ISREG(seen.st_mode) or (seen.st_uid == owner) == others:
            return {}
        try:
            said = stream.read(RECORD_MOST + 1)
        except OSError:
            return {}
    try:
        found = json.loads(said) if len(said) <= RECORD_MOST else None
    except (ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def _numbered(handle: int) -> tuple[int, bool]:
    size = os.fstat(handle).st_size
    start = max(0, size - TAIL_MOST)
    tail = os.pread(handle, size - start, start) if size else b""
    for line in reversed(tail.split(b"\n")[:-1]):
        try:
            seq = json.loads(line).get("seq")
        except (ValueError, AttributeError, RecursionError):
            continue
        if isinstance(seq, int) and not isinstance(seq, bool) and seq > 0:
            return seq, not tail.endswith(b"\n")
    return 0, bool(tail) and not tail.endswith(b"\n")


def _said(value: object, secrets: Sequence[Secret]) -> object:
    if isinstance(value, Secret):
        raise TypeError("a Secret is never written into a job's record or its events")
    if isinstance(value, str):
        return struck_all(plain_text(value), secrets)
    if isinstance(value, Mapping):
        return {_said(str(key), secrets): _said(item, secrets) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_said(item, secrets) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _said(str(value), secrets)


def _signalled(groups: Sequence[int], signum: int) -> None:
    for group in groups:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signum)


@contextlib.contextmanager
def _temporary(folder: Path) -> Generator[None]:
    """folder as tempfile's directory while the work runs, so that a base run's directory is made in it (§16.11)."""
    before, tempfile.tempdir = tempfile.tempdir, str(folder)
    try:
        yield
    finally:
        tempfile.tempdir = before


def _private(path: str) -> None:
    os.makedirs(path, CONTROL_MODE, exist_ok=True)
    found = os.lstat(path)
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
        raise Refused(f"{path} is not a folder of the job's alone.")


class Reach(Protocol):
    """One reach for every kind of job that reaches a machine or a host (§16.11): a machine by its identity at place
    (the job's own where none is given), refused where name is given and is not its, as a layer-2 step context; the
    fleet's github_app; the hosts a job of the images opens, its own (host) or every one (None); and the host a verb's
    run opens."""

    async def machine(
        self, ctx: Context, identity: str, name: str | None = None, place: Mapping[str, object] | None = None
    ) -> Step: ...

    async def opted(self, ctx: Context) -> bool: ...

    async def hosts(self, ctx: Context, host: str | None) -> Sequence[images.Opened]: ...

    def home(self, ctx: Context) -> Any:
        """The fleet's home of the job's own, whose machines.yml a deploy's names are held to before its host is opened
        (opening.home)."""
        ...

    async def opened(self, ctx: Context, host: str, words: Sequence[str]) -> images.Opened:
        """host opened for one run of a verb (control/job/verbs.py), as a computer opens it for a run with the run's
        --set words (words), its secrets the job's grant's, and the engine's run it works under, whose events the kind
        listens to itself."""
        ...


def works(reach: Reach | None = None) -> Mapping[str, Work]:
    """Each kind of job's work by its method, each reaching its machines and hosts through reach, the one reach every
    kind shares; with none, the sign-ins', the renewal's and the mint's machines reached at their places by their
    identities (reach.Machines), the mint's opt-in asked of the service again before it delivers, the images', a
    deploy's and a destroy's hosts opened from what the service handed (opening.Fleet), the deploy's opt-in asked as it
    runs (github.opted_now), and each other kind its own defaults."""
    if reach is None:
        found, fleet = Machines(), Fleet()

        async def placed(ctx: Context) -> Step:
            return await found.machine(ctx, github_app.asked(ctx.arguments))

        return MappingProxyType(
            {
                **signin.works(found.machine),
                names.RENEW_GITHUB: github.Renew(machines=github.running(found.machine)),
                names.MINT_GITHUB: github_app.Mint(machine=placed),
                names.MAKE_GITHUB_APP: github_manifest.start,
                names.COMPLETE_GITHUB_APP: github_manifest.complete,
                names.READ_STATUS: status_read.work(),
                names.CHECK_API_KEY: apikey.work,
                names.BUILD_IMAGES: images.Build(hosts=fleet.hosts),
                names.COLLECT_IMAGES: images.Collect(hosts=fleet.hosts),
                names.READ_POOLS: images.Pools(hosts=fleet.hosts),
                names.EXPORT_BACKUP: backup.work,
                names.RETIRE_HANDED: backup.handed_back,
                names.DEPLOY: verbs.Deploy(opened=fleet.opened, opted=github.opted_now, homed=opening.home),
                names.DESTROY: verbs.Destroy(opened=fleet.opened, homed=fleet.home),
                names.TAKE_MACHINE: taking.Take(machine=found.machine),
                names.RETIRE_KEYED: keyed.Keyed(machine=found.machine, opened=fleet.opened),
                names.SCAN_MACHINE: prove.scan,
                names.PROVE_MACHINE: prove.Prove(),
                names.START_TAILSCALE: tailscale.Web(machine=found.machine, opened=fleet.opened, starts=True),
                names.CHECK_TAILSCALE: tailscale.Web(machine=found.machine, opened=fleet.opened, starts=False),
                names.LIST_GITHUB: github_repos.work,
            }
        )

    async def named(ctx: Context) -> Step:
        return await reach.machine(ctx, github_app.asked(ctx.arguments))

    return MappingProxyType(
        {
            **signin.works(reach.machine),
            names.RENEW_GITHUB: github.Renew(machines=github.running(reach.machine)),
            names.MINT_GITHUB: github_app.Mint(machine=named, opted=reach.opted, again=reach.opted),
            names.MAKE_GITHUB_APP: github_manifest.start,
            names.COMPLETE_GITHUB_APP: github_manifest.complete,
            names.READ_STATUS: status_read.work(),
            names.CHECK_API_KEY: apikey.work,
            names.BUILD_IMAGES: images.Build(hosts=reach.hosts),
            names.COLLECT_IMAGES: images.Collect(hosts=reach.hosts),
            names.READ_POOLS: images.Pools(hosts=reach.hosts),
            names.EXPORT_BACKUP: backup.work,
            names.RETIRE_HANDED: backup.handed_back,
            names.DEPLOY: verbs.Deploy(opened=reach.opened, opted=reach.opted, homed=reach.home),
            names.DESTROY: verbs.Destroy(opened=reach.opened, homed=reach.home),
            names.TAKE_MACHINE: taking.Take(machine=reach.machine),
            names.RETIRE_KEYED: keyed.Keyed(machine=reach.machine, opened=reach.opened),
            names.SCAN_MACHINE: prove.scan,
            names.PROVE_MACHINE: prove.Prove(),
            names.START_TAILSCALE: tailscale.Web(machine=reach.machine, opened=reach.opened, starts=True),
            names.CHECK_TAILSCALE: tailscale.Web(machine=reach.machine, opened=reach.opened, starts=False),
            names.LIST_GITHUB: github_repos.work,
        }
    )


WORK: Final[Mapping[str, Work]] = works()


def _exported(said: Mapping[str, object]) -> tuple[str, dict[str, str]]:
    document, hosts = said.get("store"), said.get("hosts")
    if not isinstance(document, str):
        raise Refused("The key holder answered no store.")
    if not isinstance(hosts, dict) or not all(isinstance(each, str) for each in (*hosts, *hosts.values())):
        raise Refused("The key holder answered no host keys of the fleet's VMs.")
    return document, hosts


if __name__ == "__main__":
    sys.exit(main())
