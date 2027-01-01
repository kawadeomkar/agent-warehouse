"""The service's API: one JSON-RPC 2.0 request a line on the socket it is handed, each decoded strictly against its
operation's arguments, a verb's of the table of verbs and options held by the one check, and served by the one
`Api.dispatch` the page's handlers call too. An error is a code of the API's one table, said by the table's message for
that code and never by the input (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final, cast

from claude_vm.control.names import Role
from claude_vm.schema import check, rules
from claude_vm.schema.words import VERBOSITY_MOST, VERBS, Option, Verb, Words, fate
from claude_vm.text import without_account

if TYPE_CHECKING:
    import asyncio
    import socket

    Admit = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable["Caller | None"]]
    Bulk = Callable[["Caller", asyncio.StreamWriter], Awaitable[None]]

LINE_MOST: Final = 262_144
SCHEMA: Final = 1
EXTENSIONS: Final[tuple[str, ...]] = ("job.cancel",)
JSONRPC: Final = "2.0"
HELLO: Final = "hello"
ATTACH: Final = "bridge.attach"
FLEET_OPTED: Final = "fleet.opted"
TAKEN: Final = "taken.read"
NOT_ADMITTED: Final = "method.not_admitted"
UNNAMED: Final = "method"
SAID_EVERY: Final = 60.0
KEPT_MOST: Final = 1024

PARSE: Final = -32700
INVALID: Final = -32600
NO_METHOD: Final = -32601
ARGUMENTS: Final = -32602
INTERNAL: Final = -32603
LIVE: Final = -32001
LOCKED: Final = -32002
APPROVAL: Final = -32003
SEALED: Final = -32004

_METHOD = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*")
_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")
_ID_MOST = 2**53
_OWN = re.compile(r"[a-z][a-z0-9_]*")
_OWN_KINDS = frozenset({"value", "flag", "counted"})
_MEMBERS = frozenset({"jsonrpc", "id", "method", "params"})
_NEEDED = frozenset({"jsonrpc", "id", "method"})
_TYPES = {"value": "a string", "flag": "true or false", "repeatable": "a list of strings", "counted": "a whole number"}
DROPPED: Final = frozenset({"approve", "approved", "approval", "state"})
BUSY: Final = "controller.busy"
HELD: Final = "controller.held"
REKEYING: Final = "controller.rekey"
FULL: Final = "controller.full"
REVIEW: Final = "devices.review"


@dataclass(frozen=True)
class Error:
    """An error of the table: its JSON-RPC number, its one message, and the names of the facts its data carries beside
    the code, each a value of the service's own (a lock's holder, an approval's ID), never the input's."""

    number: int
    message: str
    facts: tuple[str, ...] = ()


ERRORS: Final[Mapping[str, Error]] = {
    "parse": Error(PARSE, "a line is not JSON"),
    "request.invalid": Error(INVALID, "a message is not a JSON-RPC 2.0 request the service takes"),
    "request.too_long": Error(INVALID, f"a line is longer than {LINE_MOST} bytes"),
    "method.unknown": Error(NO_METHOD, "no such method"),
    "method.not_admitted": Error(NO_METHOD, "a method this caller is not admitted to"),
    "lock.held": Error(LOCKED, "a lock the request takes is held by another run", ("holder", "resource", "kind")),
    "request.reused": Error(LIVE, "a request_id the service has taken already, with other arguments"),
    "approval.required": Error(
        APPROVAL,
        "the request waits for a person's approval: a person approves it on the page or at a terminal, and an agent"
        " cannot; ask approval.read with its ID for its state",
        ("approval", "link", "operation", "digest"),
    ),
    "approval.refused": Error(
        APPROVAL,
        "a person refused the approval the request waited for: nothing was started, and the request is not run",
        ("approval",),
    ),
    "agents.cap": Error(
        LIVE,
        "the VMs agents' devices made and still have, with those this request makes, pass agents_vm_cap: nothing was"
        " started, and a person may raise it at a terminal or destroy one of them; no agent may change it",
    ),
    "agents.unnamed": Error(
        ARGUMENTS,
        "deploy creates the VMs named, and none were: name them. The default VM is never implied for an agent's device:"
        " a person makes it at a terminal. Without names, only='configure' or 'ssh-config' and check reach every VM"
        " this project created, and only='template' builds the template",
    ),
    BUSY: Error(
        LIVE,
        "the controller is busy switching to another release, and starts no job until it has: nothing was started;"
        " ask again in a minute. Where it lasts, an update was cut short (health's update_pending): ask for that"
        " update again, which starts jobs again first",
    ),
    FULL: Error(
        LIVE,
        "as many deploy jobs run at the controller as it runs at once, and it starts no other until one of them has"
        " ended: nothing was started; ask again once one has ended",
    ),
    HELD: Error(
        LIVE,
        "the controller is held for its retire, and starts no job but its export and the retire's own key job, and"
        " takes no secret: nothing was started; control --retire run again at the computer that holds it finishes the"
        " retire, control --retire --give-up there gives it up, and control --lift with that computer's name, at any"
        " computer and a person's approval, lifts the hold without its word",
    ),
    REKEYING: Error(
        LIVE,
        "the controller's store was released to a computer by a retire's hand-back, so it starts no job but its"
        " export, and takes no secret, until that computer runs control rekey and a person approves the re-key:"
        " nothing was started",
    ),
    "store.sealed": Error(SEALED, "the store is sealed"),
    REVIEW: Error(
        LIVE,
        "the controller was rebuilt from an export: until the computer that rebuilt it ends the review of every device,"
        " a device is answered only for that review",
    ),
    "internal": Error(INTERNAL, "the service failed to answer"),
}


class Refused(Exception):
    """A request refused: a code of the table, with the facts its error names, each a string of the service's own."""

    def __init__(self, code: str, **facts: str) -> None:
        super().__init__(code)
        self.code = code
        self.facts = facts


class Audited(Refused):
    """A refusal whose audit row its handler wrote, in the transaction that refused it."""


class Notices:
    """A connection's notifications to its client, each a JSON-RPC message of no ID written whole between the replies,
    and the tasks that send them, which end with the connection; agent, whether the client is an agent's device."""

    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.agent = False
        self._writer = writer
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def send(self, method: str, params: Mapping[str, object]) -> bool:
        """Whether the notification was written whole, an agent's without the tailnet's account: False once its
        connection is closing or lost."""
        if self._writer.is_closing():
            return False
        message = {"jsonrpc": JSONRPC, "method": method, "params": without_account(params) if self.agent else params}
        said = json.dumps(message, allow_nan=False, separators=(",", ":"))
        try:
            self._writer.write(f"{said}\n".encode())
            await self._writer.drain()
        except ConnectionError:
            return False
        return True

    def running(self) -> frozenset[str]:
        """The keys of the sendings that run."""
        return frozenset(self._tasks)

    def run(self, key: str, sending: Coroutine[object, object, None]) -> None:
        """sending run under key beside the connection's requests, until it returns or the connection ends; ValueError,
        sending closed unrun, where a sending of key runs already."""
        import asyncio

        if key in self._tasks:
            sending.close()
            raise ValueError(f"a sending of {key} runs already")
        task = asyncio.create_task(sending)
        self._tasks[key] = task
        task.add_done_callback(lambda done: self._tasks.pop(key) if self._tasks.get(key) is done else None)

    def end(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()


@dataclass(frozen=True)
class Caller:
    """Who sent a request, as admission states it: the methods it is admitted to, the peer's uid and role where it came
    on the socket, the device it is where one was stated, its connection's notifications where it has one, whether
    the device is an agent's, which no option an agent's tool refuses is taken from, the save a bulk channel collects,
    which no request is admitted beside, the methods a rebuild's review owed narrows them to (§16.11), and a page
    session's expiry."""

    methods: frozenset[str]
    uid: int | None = None
    role: Role | None = None
    device: str | None = None
    notices: Notices | None = field(default=None, compare=False, repr=False)
    agent: bool = False
    save: str | None = None
    review: frozenset[str] | None = None
    expires_at: int | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Request:
    """A request, the socket's or a form's: its method, and its arguments as JSON gives them."""

    method: str
    params: object


Handler = Callable[[Mapping[str, object], Caller], Awaitable[object]]
Audit = Callable[[Caller, str, str], Awaitable[None]]


@dataclass(frozen=True)
class Own:
    """An argument an operation takes of its own, beside its verb's: a "value", a string held passes; a "flag"; or a
    "counted", a whole number from 0 below 2**53; and whether a request must give it."""

    kind: str
    held: Callable[[str], object] | None = None
    needed: bool = False


@dataclass(frozen=True)
class Operation:
    """An operation of the registry: its method; the verb of the table whose options and words are its arguments, or
    None for none; its handler, given the arguments decoded and the caller; the codes it refuses with from live state,
    each with its error; the arguments it takes of its own, by name; and the MCP tool it is, whose refusals alone an
    agent is held to (refused_to_agents), every tool of its verb's where None."""

    method: str
    verb: str | None
    handler: Handler
    refusals: Mapping[str, Error] = field(default_factory=dict[str, Error])
    own: Mapping[str, Own] = field(default_factory=dict[str, Own])
    tool: str | None = None


class Api:
    """The registry of operations, hello among them, and the table of errors made from it; audit is given each refusal
    of admission, and an agent's refusal at most once a minute for its device and method by clock. Raises ValueError
    for a method out of its form, given twice or bridge.attach, a verb the table has not got, or a refusal of a code in
    the table or of a class but live state's. Each connection's handler that serve starts is held in handling until
    it ends."""

    def __init__(
        self,
        release: str,
        operations: tuple[Operation, ...] = (),
        fault: Callable[[str, BaseException], None] | None = None,
        audit: Audit | None = None,
    ) -> None:
        self.release = release
        self.fault = fault
        self.audit = audit
        self.clock: Callable[[], float] = time.monotonic
        self.handling: set[asyncio.Task[None]] = set()
        self._said: dict[tuple[str | None, str], float] = {}
        self.operations: dict[str, Operation] = {}
        self.errors: dict[str, Error] = dict(ERRORS)
        for operation in (Operation(HELLO, None, self._hello), *operations):
            if (
                not _METHOD.fullmatch(operation.method)
                or operation.method in self.operations
                or operation.method == ATTACH
            ):
                raise ValueError(f"no method of its own: {operation.method!r}")
            if operation.verb is not None and operation.verb not in VERBS:
                raise ValueError(f"no verb of the table: {operation.verb!r}")
            if any(not _OWN.fullmatch(name) or item.kind not in _OWN_KINDS for name, item in operation.own.items()):
                raise ValueError(f"an argument of {operation.method}'s own is out of its form")
            if operation.verb is not None and operation.own.keys() & _fields(VERBS[operation.verb]).keys():
                raise ValueError(f"an argument of {operation.method}'s own is its verb's")
            if any(error.number != LIVE for error in operation.refusals.values()):
                raise ValueError(f"a refusal of {operation.method} is not live state's")
            arguments = _arguments(operation)
            own = {**arguments, **operation.refusals}
            taken = arguments.keys() | self.errors.keys()
            if taken & operation.refusals.keys() or arguments.keys() & self.errors.keys():
                raise ValueError(f"a code of {operation.method} is in the table already")
            self.operations[operation.method] = operation
            self.errors.update(own)

    async def _hello(self, arguments: Mapping[str, object], caller: Caller) -> object:
        return {"release": self.release, "schema": SCHEMA, "extensions": list(EXTENSIONS)}

    def error(self, code: str, facts: Mapping[str, str] | None = None) -> dict[str, object]:
        """The error object of a code of the table: its number, its message and its data, the code and facts."""
        known = self.errors[code]
        return {"code": known.number, "message": known.message, "data": {"code": code, **(facts or {})}}

    async def dispatch(self, request: Request, caller: Caller) -> dict[str, object]:
        """The one way a request is served, the socket's and a form's alike: {"result": ...}, or {"error": ...} with a
        code of the table; a method the caller is not admitted to, and an agent's request refused where its handler
        wrote no row, are given to audit; a refusal by a code or facts the table has not got, or any other exception or
        a handler's exit, is internal. An agent is answered without the tailnet's account (text.without_account)."""
        answer = await self._dispatched(request, caller)
        return without_account(answer) if caller.agent else answer

    async def _dispatched(self, request: Request, caller: Caller) -> dict[str, object]:
        operation = self.operations.get(request.method)
        if operation is None:
            if caller.agent:
                await self.agents_refusal(caller, UNNAMED, "method.unknown")
            return {"error": self.error("method.unknown")}
        try:
            if operation.method not in caller.methods:
                await self.not_admitted(caller, operation.method)
                return {"error": self.error("method.not_admitted")}
            if caller.review is not None and operation.method not in caller.review:
                await self.not_admitted(caller, operation.method, REVIEW)
                return {"error": self.error(REVIEW)}
            decoded = _decode(operation, request.params)
            if caller.agent:
                _agents(operation, decoded)
            return {"result": await operation.handler(decoded, caller)}
        except Refused as refused:
            known = self.errors.get(refused.code)
            if known is not None and set(refused.facts) == set(known.facts):
                if caller.agent and not isinstance(refused, Audited):
                    await self.agents_refusal(caller, operation.method, refused.code)
                return {"error": self.error(refused.code, refused.facts)}
            failed: Exception | SystemExit = refused
        except (Exception, SystemExit) as error:
            failed = error
        if self.fault is not None:
            self.fault(operation.method, failed)
        return {"error": self.error("internal")}

    def _quiet(self, caller: Caller, method: str) -> bool:
        """Whether an agent's refusal of method goes unwritten: one was written for its device and method within the
        minute, admission's and a handler's alike, or KEPT_MOST are kept; else it is taken as written now."""
        now = self.clock()
        self._said = {key: at for key, at in self._said.items() if now - at < SAID_EVERY}
        if (caller.device, method) in self._said or len(self._said) >= KEPT_MOST:
            return True
        self._said[caller.device, method] = now
        return False

    async def agents_refusal(self, caller: Caller, method: str, code: str) -> None:
        """An agent's request refused with no row its handler wrote, given to audit once a minute for its device and
        method by clock, at most KEPT_MOST kept, so its asks cannot fill the trail; a failure to write it, to fault."""
        if self.audit is None:
            return
        if self._quiet(caller, method):
            return
        try:
            await self.audit(caller, method, code)
        except Exception as error:
            if self.fault is not None:
                self.fault(method, error)

    async def not_admitted(self, caller: Caller, method: str, code: str = NOT_ADMITTED) -> None:
        """A refusal of admission's, method.not_admitted or a rebuild's review's (REVIEW), given to audit: an agent's
        once a minute for its device and method, at most KEPT_MOST kept, so its asks cannot fill the page's trail."""
        if self.audit is None:
            return
        if caller.agent and self._quiet(caller, method):
            return
        await self.audit(caller, method, code)

    async def answer(self, line: bytes, caller: Caller) -> bytes | None:
        """The line that answers one line read off the socket: its reply, with the request's ID where it has one of
        its form, else null; None, audited, for a line that names bridge.attach, whose connection is to be closed."""
        ident: int | str | None = None
        try:
            message = _parse(line)
            if _attaches(message):
                await self.not_admitted(caller, ATTACH)
                return None
            ident = _ident(message)
            request = _request(message)
        except Refused as refused:
            return _line(ident, {"error": self.error(refused.code)})
        reply = await self.dispatch(request, caller)
        try:
            return _line(ident, reply)
        except (TypeError, ValueError, RecursionError) as error:
            if self.fault is not None:
                self.fault(request.method, error)
            return _line(ident, {"error": self.error("internal")})


async def serve(sock: socket.socket, api: Api, admit: Admit, bulk: Bulk | None = None) -> asyncio.Server:
    """Serves api on sock, a listening Unix socket held to the kernel's most connections waiting, each connection's
    caller as admit states it. A connection admit refuses, or one that names bridge.attach, is answered
    method.not_admitted and closed; a line past LINE_MOST bytes is answered request.too_long and its connection closed;
    no line is answered once its connection is closing; a caller's bulk channel is given to bulk with its caller, then
    closed. The socket's path is never removed."""
    import asyncio
    import socket

    async def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        handler = cast("asyncio.Task[None]", asyncio.current_task())
        api.handling.add(handler)  # §16.11
        notices = Notices(writer)
        try:
            caller = await admit(reader, writer)
            if caller is not None and caller.save is not None:
                if bulk is not None:
                    await bulk(caller, writer)
                return
            if caller is not None:
                notices.agent = caller.agent
                caller = replace(caller, notices=notices)
            while caller is not None:
                try:
                    line = await reader.readuntil(b"\n")
                except asyncio.LimitOverrunError:
                    writer.write(_line(None, {"error": api.error("request.too_long")}))
                    await writer.drain()
                    return
                except asyncio.IncompleteReadError:
                    return
                if writer.is_closing():
                    return
                reply = await api.answer(line, caller)
                if reply is None:
                    break
                writer.write(reply)
                await writer.drain()
            writer.write(_line(None, {"error": api.error("method.not_admitted")}))
            await writer.drain()
        except ConnectionError:
            return
        finally:
            notices.end()
            writer.close()
            api.handling.discard(handler)

    return await asyncio.start_unix_server(
        connected, sock=sock, limit=LINE_MOST, backlog=socket.SOMAXCONN, cleanup_socket=False
    )


class _Twice(ValueError):
    pass


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    members = dict(pairs)
    if len(members) != len(pairs):
        raise _Twice
    return members


def _constant(name: str) -> object:
    raise ValueError


def _parse(line: bytes) -> object:
    try:
        return json.loads(line.decode(), object_pairs_hook=_pairs, parse_constant=_constant)
    except _Twice:
        raise Refused("request.invalid") from None
    except (ValueError, RecursionError):
        raise Refused("parse") from None


def _members(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    members: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            return None
        members[key] = item
    return members


def _attaches(message: object) -> bool:
    members = _members(message)
    return members is not None and members.get("method") == ATTACH


def _ident(message: object) -> int | str | None:
    members = _members(message)
    ident = None if members is None else members.get("id")
    if type(ident) is int and -_ID_MOST < ident < _ID_MOST:
        return ident
    if isinstance(ident, str) and _ID.fullmatch(ident):
        return ident
    return None


def _request(message: object) -> Request:
    members = _members(message)
    if members is None or not _NEEDED <= members.keys() <= _MEMBERS:
        raise Refused("request.invalid")
    method = members["method"]
    if members["jsonrpc"] != JSONRPC or _ident(members) is None or not isinstance(method, str):
        raise Refused("request.invalid")
    return Request(method, members.get("params", {}))


def _line(ident: int | str | None, reply: Mapping[str, object]) -> bytes:
    said = json.dumps({"jsonrpc": JSONRPC, "id": ident, **reply}, allow_nan=False, separators=(",", ":"))
    return f"{said}\n".encode()


def _fields(row: Verb) -> dict[str, Option | Words]:
    fields: dict[str, Option | Words] = {option.field: option for option in check.options_of(row)}
    if row.words is not None:
        fields[row.words.field] = row.words
    return fields


def _kind(item: Option | Words) -> str:
    if isinstance(item, Option):
        return item.kind
    return "repeatable" if item.plural else "value"


def _typed(kind: str, value: object) -> bool:
    if kind == "flag":
        return type(value) is bool
    if kind == "counted":
        return type(value) is int
    if kind == "repeatable":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return isinstance(value, str)


def _form(item: Option | Words) -> str:
    if _kind(item) == "counted":
        return f": a whole number from 0 to {VERBOSITY_MOST}"
    if item.pattern is None or (isinstance(item, Words) and item.refused):
        return ""
    return f": {check.form_of(item)}"


def _one_name(item: Option | Words, value: object) -> bool:
    if not isinstance(item, Words) or item.pattern != rules.VM_NAME:
        return True
    words = value if isinstance(value, list) else [value]
    return all(isinstance(word, str) and "," not in word for word in words)


def _arguments(operation: Operation) -> dict[str, Error]:
    method = operation.method
    codes = {
        f"{method}:object": Error(ARGUMENTS, "the arguments are not a JSON object"),
        f"{method}:unknown": Error(ARGUMENTS, "an argument the method does not take"),
    }
    for name, own in operation.own.items():
        codes[f"{method}.{name}:type"] = Error(ARGUMENTS, f"{name} is to be {_TYPES[own.kind]}")
        if own.kind != "flag":
            codes[f"{method}.{name}:value"] = Error(ARGUMENTS, f"{name} is not a value {method} takes")
    if operation.verb is None:
        return codes
    row = VERBS[operation.verb]
    for name, item in _fields(row).items():
        kind = _kind(item)
        codes[f"{method}.{name}:type"] = Error(ARGUMENTS, f"{name} is to be {_TYPES[kind]}")
        if kind != "flag":
            codes[f"{method}.{name}:value"] = Error(ARGUMENTS, f"{name} is not a value {method} takes{_form(item)}")
    for code in row.rules:
        codes[f"{method}:{code}"] = Error(ARGUMENTS, f"the arguments break {method}'s rule {code}")
    for name in sorted(refused_to_agents(row)):
        codes[f"{method}.{name}:agent"] = Error(ARGUMENTS, f"{name} is not an agent's to give")
    return codes


def refused_to_agents(row: Verb, tool: str | None = None) -> frozenset[str]:
    """The arguments of row an agent never gives: each its tool refuses (tool's alone, where given and one of row's),
    or every one where no tool runs the verb."""
    tools = row.tools if isinstance(row.tools, tuple) else ()
    tools = (tool,) if tool in tools else tools
    fields = _fields(row)
    return frozenset(
        name for name, item in fields.items() if not tools or any(fate(item.agent, t).kind == "refused" for t in tools)
    )


def _agents(operation: Operation, decoded: Mapping[str, object]) -> None:
    if operation.verb is None:
        return
    for name in sorted(refused_to_agents(VERBS[operation.verb], operation.tool)):
        if decoded.get(name):
            raise Refused(f"{operation.method}.{name}:agent")


def _decode(operation: Operation, params: object) -> dict[str, object]:
    method = operation.method
    members = _members(params)
    if members is None:
        raise Refused(f"{method}:object")
    fields: dict[str, Option | Words] = {} if operation.verb is None else _fields(VERBS[operation.verb])
    if operation.verb is not None:
        kept = fields.keys() | operation.own.keys()
        members = {name: value for name, value in members.items() if name not in DROPPED or name in kept}
    if any(name not in fields and name not in operation.own for name in members):
        raise Refused(f"{method}:unknown")
    own = _owned(operation, members)
    if operation.verb is None:
        return own
    row = VERBS[operation.verb]
    given = {name: value for name, value in members.items() if value is not None and name not in operation.own}
    if check.check(row.name, given) is None and all(_one_name(fields[name], given[name]) for name in given):
        return {**given, **own}
    raise Refused(_why(method, row, fields, given))


def _owned(operation: Operation, members: Mapping[str, object]) -> dict[str, object]:
    method = operation.method
    for name, item in operation.own.items():
        if name not in members:
            if item.needed:
                raise Refused(f"{method}.{name}:type")
            continue
        value = members[name]
        if not _typed(item.kind, value):
            raise Refused(f"{method}.{name}:type")
        if item.kind == "counted" and isinstance(value, int) and not 0 <= value < _ID_MOST:
            raise Refused(f"{method}.{name}:value")
        if isinstance(value, str) and item.held is not None and not item.held(value):
            raise Refused(f"{method}.{name}:value")
    return {name: members[name] for name in operation.own if name in members}


def _why(method: str, row: Verb, fields: Mapping[str, Option | Words], given: Mapping[str, object]) -> str:
    for name, value in given.items():
        item = fields[name]
        if not _typed(_kind(item), value):
            return f"{method}.{name}:type"
        if check.formed(row.name, {name: value}) is not None or not _one_name(item, value):
            return f"{method}.{name}:value"
    for code in row.rules:
        if rules.RULES[code].breaks(given) is not None:
            return f"{method}:{code}"
    raise RuntimeError(f"the check refused arguments of {method} that no code of the table names")
