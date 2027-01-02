"""The approvals' life (docs/architecture/engine/11-control.md §16.11): a Hypothesis state machine over the real
approvals, jobs, settings, admission and store, the tests' software passkeys signing what approval.get gives.

People's computers, agents and an editor ask for listed requests through the bridge and the page; the page gets an
approval's challenge and a passkey signs it; any seat sends approval.approve with any assertion signed so far; time
passes, the job socket stops, a device is revoked or a passkey removed, a rebuilt controller's device review opens and
ends, and approvals_cli moves between page and typed:<device> through its own approved change. Each answer is the one
the model says, and after every step the store holds what the model holds. So:
- an approval is given by one check, of the assertion as it arrived against its own stored row (the challenge of its
  nonce and operation then), by a computer's passkey not revoked, its counter rising, and that assertion never again;
- it releases only the job (or the act's one run) it was asked for: the method, arguments, device and request asked,
  on the machines named, the names typed being those machines';
- it is used at most once, and never once it expired or its typed admission was refused;
- once its asking device is revoked it is unknown to approval.get, approval.read and approval.approve, refused before
  the assertion is checked; once the passkey that approved it for its asker's repeat is removed, or that passkey's
  computer revoked, it is unknown to the repeat and the read, nothing run;
- under approvals_cli typed:<device> only that computer's own requests through its bridge are given with no passkey,
  never ALWAYS's reasons or a change of approvals_cli;
- a device that may not approve changes no approval; a person's computer reads any approval, another device its own;
- a person's computer lists the approvals that wait, and refuses one with no passkey: it is consumed, refused once with
  its audit row, never given or run, its read says refused and its asker's repeat is answered approval.refused;
- each new approval that waits is handed once, with its asker, to the push's hook (card B4), a re-ask never.
The approvals' methods a rebuilt controller's device review admits are one row, IN_REVIEW, and each method a rule: a
method the review gains (card B2's approval.list and approval.refuse) is that row and a rule, never a rewrite.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from test_control_admission import _attach, _Connection
from test_control_approvals import (
    BY_COMPUTER,
    COPY,
    NOW,
    OTHER_SCALAR,
    PLAN,
    RP,
    SETTING,
    Soft,
    Unit,
    _b64,
    _code,
    _machines,
    _reached,
)

from claude_vm.control import restore
from claude_vm.control.names import ROLE_ACCOUNTS, Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    controller,
    controls,
    credentials,
    inbox,
    jobs,
    settings,
    store,
)

# The seats are laptop1's and phone1's, agent1's and editor1's; tablet1, desk1, spare1 and agent2 are each revoked by
# one rule alone, after what it tries, and pad1 (two passkeys) loses its first passkey or is revoked by one rule.
DEVICES = {
    "laptop1": "computer",
    "phone1": "computer",
    "agent1": "agent",
    "editor1": "editor",
    "tablet1": "computer",
    "desk1": "computer",
    "spare1": "computer",
    "agent2": "agent",
    "pad1": "computer",
}
COMPUTERS = ("laptop1", "phone1")
KEYS = {
    "laptop1": Soft(),
    "phone1": Soft(OTHER_SCALAR, COPY),
    "tablet1": Soft(OTHER_SCALAR + 1, bytes(range(64, 96))),
    "desk1": Soft(OTHER_SCALAR + 2, bytes(range(96, 128))),
    "pad1": Soft(OTHER_SCALAR + 3, bytes(range(128, 160))),
}
SECOND = ("pad1", Soft(OTHER_SCALAR + 4, bytes(range(160, 192))))
PAGES = [(Role.SERVICE, name) for name in COMPUTERS]
SEATS = [*PAGES, *((Role.BRIDGE, name) for name in ("laptop1", "phone1", "agent1", "editor1"))]
TERMINALS = [(Role.BRIDGE, name) for name in COMPUTERS]
AGENT = (Role.BRIDGE, "agent1")
NAMES = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta")
DESTROY = "vm.destroy"
UNKNOWN = "approval.unknown"
GIVES = {approvals.GET, approvals.APPROVE, approvals.WAITING, approvals.REFUSE, inbox.READ}
APPROVALS = {approvals.GET, approvals.APPROVE, approvals.READ, approvals.WAITING, approvals.REFUSE, inbox.READ}
IN_REVIEW = {approvals.GET, approvals.APPROVE, approvals.WAITING, approvals.REFUSE}
ACTS = {
    controller.ADD: approvals.Reason.ENROL,
    controller.SET: approvals.Reason.DEVICE,
    credentials.REMOVE: approvals.Reason.SECRET,
}
SPENT_BY_ASKER = (settings.SET, controller.ADD, credentials.REMOVE)
DESTROYS = st.tuples(st.just(DESTROY), st.sampled_from(("alpha", "beta", "gamma")))
CHANGES = [(approvals.CLI, value) for value in ("page", "typed:laptop1", "typed:phone1", "typed:agent1")]
ACT_ASKS = st.tuples(st.sampled_from(sorted(ACTS)), st.none())
ASKS = st.one_of(
    DESTROYS,
    DESTROYS,
    st.tuples(st.just(settings.SET), st.sampled_from([*CHANGES, ("vm_user", "dev")])),
    ACT_ASKS,
)
REQUESTS = st.sampled_from(("r1", "r2", "new", "new"))
COUNTING = st.sampled_from(("rise", "rise", "same", "zero"))
PENDING, APPROVED, CONSUMED, EXPIRED = approvals.PENDING, approvals.APPROVED, approvals.CONSUMED, "expired"


@dataclass
class Asked:
    """An approval as the model holds it: who asked what, its state, until when, and how it was given."""

    id: str
    device: str
    role: Role
    method: str
    given: dict[str, object]
    request: str
    state: str
    expires: int
    passkey: bytes | None = None
    detail: str | None = None
    typed: bool = False
    job: str | None = None
    signer: str | None = None
    refuser: str | None = None


@dataclass(frozen=True)
class Signed:
    """An assertion a passkey made over one challenge approval.get gave: its signer, counter and text."""

    challenge: str
    device: str
    counter: int
    text: str


@dataclass
class Job:
    id: str
    method: str
    device: str
    request: str
    arguments: dict[str, object]
    approval: str


@dataclass
class Model:
    asked: dict[str, Asked] = field(default_factory=dict[str, Asked])
    jobs: dict[str, Job] = field(default_factory=dict[str, Job])
    set_by: list[str] = field(default_factory=list[str])
    counters: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KEYS, 0))
    revoked: set[str] = field(default_factory=set[str])
    removed: set[str] = field(default_factory=set[str])
    typed: str | None = None
    review: bool = False
    stopped: bool = False
    signed: list[Signed] = field(default_factory=list[Signed])
    told: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])


def _challenge(nonce: object, operation: object) -> str:
    """The challenge of a stored row as §16.11 states it: SHA-256(nonce || SHA-256(operation))."""
    return _b64(hashlib.sha256(bytes(nonce) + hashlib.sha256(str(operation).encode()).digest()).digest())  # type: ignore[call-overload]


def _asking(seat: tuple[Role, str], what: tuple[str, object]) -> tuple[str, dict[str, object]]:
    """An ask drawn as its method and arguments: a destroy, its names typed where a person asks; a setting; an act."""
    method, choice = what
    if method == DESTROY:
        return method, {"names": [choice], **({} if DEVICES[seat[1]] == "agent" else {"confirm": choice})}
    if method == settings.SET:
        name, value = choice  # type: ignore[misc]
        return method, {"name": name, "value": value}
    return method, {}


def _said(arguments: Mapping[str, object]) -> str:
    return json.dumps(arguments, sort_keys=True)


def _put(connection) -> None:
    for name, kind in DEVICES.items():
        node = f"n{name}" if kind == "computer" else None
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}", node),
        )
    for name in KEYS:
        connection.execute(
            "INSERT INTO sessions (digest, device, node, created_at, expires_at)"
            " VALUES (?, (SELECT id FROM devices WHERE name = ?), ?, 0, ?)",
            (name.encode(), name, f"n{name}", NOW * 2),
        )


class Life(RuleBasedStateMachine):
    """The service's approvals, admission and jobs over one store in a folder of its own, driven step by step."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.loop = asyncio.Runner()
        self.stack = contextlib.AsyncExitStack()
        self.clock = [NOW]
        self.unit = Unit()
        self.model = Model()
        self.ran: list[str] = []
        self.pushed: list[tuple[str, str | None]] = []
        self.made = 0
        self.run(self._open())

    def run(self, awaited):
        return self.loop.run(awaited)

    async def _open(self) -> None:
        (self.folder / "jobs").mkdir(parents=True)
        opened = await self.stack.enter_async_context(await store.Store.open(self.folder / "store.sqlite"))
        await opened.write(_put)
        clock = lambda: self.clock[0]  # noqa: E731
        trail = await audit.Trail.open(opened, str(self.folder / "journal"), clock, lambda fault: None)
        self.stack.push_async_callback(trail.aclose)
        made = approvals.Approvals(opened, trail.job, _machines, RP, clock, told=lambda *told: self.pushed.append(told))
        work = jobs.Jobs(opened, self.unit, trail.job, self.folder / "jobs", 0.01, clock, gate=made.gate)
        self.stack.push_async_callback(work.aclose)

        async def ran(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
            self.ran.append(str(given[approvals.APPROVAL]))
            return {}

        acts = [
            made.act(one, approvals.Act(lambda *_: None, ran, reason, True), {}, {}) for one, reason in ACTS.items()
        ]

        async def written() -> None:
            return None

        removing = controls.Controls(opened, made, trail.act, written, {}.get, clock).operations()
        operations = (
            work.operation(DESTROY, "destroy", PLAN),
            work.operation("settings", "settings", SETTING),
            settings.operations(opened, made)[1],
            *acts,
            *(one for one in removing if one.method == controls.REMOVE),
            *made.operations(work),
        )
        self.api = api.Api("3.1.0", operations, audit=trail.refused)

        async def rewrite(kept: object) -> None:
            return None

        self.admission = admission.Admission(self.api, opened, {}, rewrite, clock, audit=trail.job)
        self.store, self.approvals = opened, made
        for name, key in [*KEYS.items(), SECOND]:
            registration, options = await made.enrol(name)
            await made.enrolled(registration, key.registered(options))

    def teardown(self) -> None:
        try:
            self.run(self.stack.aclose())
        finally:
            self.loop.close()
            shutil.rmtree(self.folder, ignore_errors=True)

    async def rows(self, query: str, *values: object) -> list[tuple]:
        return await self.store.read(lambda connection: connection.execute(query, values).fetchall())

    def state(self, asked: Asked) -> str:
        """Its state now: one pending or approved past its time is expired, swept or not."""
        live = asked.state in (PENDING, APPROVED)
        return EXPIRED if live and asked.expires <= self.clock[0] else asked.state

    async def caller(self, seat: tuple[Role, str]) -> api.Caller | None:
        """The caller admission makes of seat's request now: a page session's, or the bridge's attached device's."""
        role, device = seat
        if role is Role.SERVICE:
            made = await self.admission.page(device.encode(), f"n{device}")
        else:
            made = await self.admission.attach(_attach(device), _Connection(), 1000)
        assert (made is None) == (device in self.model.revoked), (seat, made)
        assert made is None or made.review == (admission.REVIEWING if self.model.review else None), made
        if made is not None:
            gives = GIVES & made.methods
            assert gives == (GIVES if role is Role.SERVICE else set()), (seat, gives)
            assert made.review is None or made.review & APPROVALS == IN_REVIEW, made.review
        return made

    def unadmitted(self, caller: api.Caller, method: str) -> str | None:
        if method not in caller.methods:
            return api.NOT_ADMITTED
        return api.REVIEW if caller.review is not None and method not in caller.review else None

    def waiting(self, device: str, request: str) -> Asked | None:
        found = [one for one in self.model.asked.values() if (one.device, one.request) == (device, request)]
        return next((one for one in found if self.state(one) != EXPIRED), None)

    def gone(self, asked: Asked) -> bool:
        """Whether an approval marked approved for its asker's repeat lost the passkey that signed it: removed, or its
        computer revoked."""
        lost = self.model.removed | self.model.revoked
        return self.state(asked) == APPROVED and asked.signer in lost

    def computer(self, name: str | None) -> bool:
        return name is None or (DEVICES.get(name) == "computer" and name not in self.model.revoked)

    def at_once(self, seat: tuple[Role, str], method: str, given: Mapping[str, object]) -> bool:
        """Whether approvals_cli typed gives this ask with no passkey: the named computer's own, through its bridge,
        never a reason of ALWAYS nor a change of approvals_cli."""
        role, device = seat
        reason = ACTS.get(method, approvals.Reason.DESTROY if method == DESTROY else approvals.Reason.SETTING)
        if self.model.typed != device or role is not Role.BRIDGE or DEVICES[device] != "computer":
            return False
        return reason not in approvals.ALWAYS and given.get("name") != approvals.CLI

    def setting_refusal(self, device: str, given: Mapping[str, object]) -> str | None:
        refused = settings._check(given, agent=DEVICES[device] == "agent")
        named = approvals.typed_device(given.get("value")) if given.get("name") == approvals.CLI else None
        return refused or (None if self.computer(named) else settings.NO_DEVICE)

    def ran_setting(self, asked: Asked, reply: dict[str, object]) -> None:
        """The setting's run once its approval is spent: written as asked, or refused where it may no longer be."""
        refused = self.setting_refusal(asked.device, asked.given)
        assert _code(reply) == refused, (reply, refused)
        if refused is None:
            self.model.set_by.append(asked.id)
            if asked.given["name"] == approvals.CLI:
                self.model.typed = approvals.typed_device(asked.given["value"])

    async def job_made(self, asked: Asked, job: object) -> None:
        """The job an approval released, as its row and its inputs give it: the one asked for, on the machines named."""
        assert isinstance(job, str), job
        names, own = list(asked.given["names"]), dict(asked.given)  # type: ignore[call-overload]
        machines = [{"name": one.name, "identity": one.identity, "vmid": one.vmid} for one in _reached(own)]
        agent = {jobs.AGENT: True} if DEVICES[asked.device] == "agent" and not asked.typed else {}
        inputs = json.loads((self.folder / "jobs" / job / jobs.INPUTS).read_text())
        arguments = {**own, "confirm": ",".join(names)}
        said = {"method": asked.method, "arguments": arguments, "approval": asked.id, "machines": machines, **agent}
        assert inputs == said, (inputs, said)
        asked.state, asked.job = CONSUMED, job
        self.model.jobs[job] = Job(job, asked.method, asked.device, asked.request, own, asked.id)

    def locked(self, given: Mapping[str, object]) -> bool:
        return any(set(one.arguments["names"]) & set(given["names"]) for one in self.model.jobs.values())  # type: ignore[arg-type]

    @initialize(seat=st.sampled_from(SEATS) | st.sampled_from(TERMINALS), what=ASKS, request=REQUESTS)
    def first(self, seat: tuple[Role, str], what: tuple[str, object], request: str) -> None:
        self.run(self._ask(seat, *_asking(seat, what), self.request(request)))

    @initialize(
        seats=st.lists(st.sampled_from(SEATS), min_size=2, max_size=2, unique_by=lambda seat: seat[1]), what=DESTROYS
    )
    def second(self, seats: list[tuple[Role, str]], what: tuple[str, object]) -> None:
        """A destroy under r1 asked by two devices, neither of which may meet the other's ask under r1."""
        for seat in seats:
            self.run(self._ask(seat, *_asking(seat, what), "r1"))

    @rule(seat=st.sampled_from(SEATS) | st.sampled_from(TERMINALS), what=ASKS, request=REQUESTS)
    def ask(self, seat: tuple[Role, str], what: tuple[str, object], request: str) -> None:
        """A device asks for a listed request under an ID it used before or a new one: a destroy, a listed setting, or
        an act of ALWAYS's reasons."""
        self.run(self._ask(seat, *_asking(seat, what), self.request(request)))

    def request(self, drawn: str) -> str:
        """The request ID drawn, or a new one: a client makes one per run."""
        self.made += 1
        return f"n{self.made}" if drawn == "new" else drawn

    @precondition(lambda self: self.model.asked)
    @rule(data=st.data(), pending=st.booleans())
    def again(self, data: st.DataObject, pending: bool) -> None:
        """An asker sends one of its requests again, as its client does to read or spend its approval (one that waits,
        where pending)."""
        asked = self.drawn(data, pending=pending)
        self.run(self._ask((asked.role, asked.device), asked.method, asked.given, asked.request))

    @initialize(cli=st.sampled_from(("page", "laptop1", "phone1")))
    def begin(self, cli: str) -> None:
        """approvals_cli starts as page or, through its own approved change, typed:<a computer>."""
        if cli != "page":
            self.change_approvals_cli(cli, page=False)

    @rule(
        device=st.sampled_from(("laptop1", "laptop1", "phone1", "agent1")), page=st.sampled_from((False, False, True))
    )
    def change_approvals_cli(self, device: str, page: bool) -> None:
        """A person at laptop1 sets approvals_cli (page, or typed:<device>) as aw settings does, under a request of its
        own: asks, approves at the page with laptop1's passkey, and asks again to spend it."""
        seat, request = (Role.BRIDGE, "laptop1"), self.request("new")
        given = {"name": approvals.CLI, "value": "page" if page else f"typed:{device}"}
        asked = self.run(self._ask(seat, settings.SET, given, request))
        if asked is not None and self.state(asked) == PENDING:
            signed = self.run(self._sign((Role.SERVICE, "laptop1"), asked, "laptop1", "rise"))
            if signed is not None:
                self.run(self._approve((Role.SERVICE, "laptop1"), asked, signed, "none"))
                self.run(self._ask(seat, settings.SET, given, request))

    @precondition(lambda self: self.model.typed is not None)
    @rule(what=ASKS | ACT_ASKS, page=st.sampled_from((False, False, True)))
    def at_the_named_terminal(self, what: tuple[str, object], page: bool) -> None:
        """Under approvals_cli typed:<device>, that computer asks under a new request at its terminal or at its page:
        its own listed requests are given at once at the terminal alone, never ALWAYS's reasons or approvals_cli."""
        seat = (Role.SERVICE if page else Role.BRIDGE, str(self.model.typed))
        self.run(self._ask(seat, *_asking(seat, what), self.request("new")))

    @precondition(lambda self: self.model.asked)
    @rule(data=st.data(), signer=st.sampled_from(COMPUTERS))
    def late(self, data: st.DataObject, signer: str) -> None:
        """A person signs an approval at the page and sends it only once the approval has expired."""
        asked = self.drawn(data, pending=True)
        signed = self.run(self._sign((Role.SERVICE, signer), asked, signer, "rise"))
        self.clock[0] += approvals.TTL
        if signed is not None:
            self.run(self._approve((Role.SERVICE, signer), asked, signed, "fit"))

    @rule(
        askers=st.tuples(st.sampled_from(SEATS) | st.just(AGENT), st.sampled_from(SEATS)),
        names=st.permutations(NAMES),
        signer=st.sampled_from(COMPUTERS),
        counting=st.sampled_from(("rise", "rise", "rise", "same")),
        again=st.booleans(),
        expire=st.booleans(),
    )
    def two_destroys(
        self, askers: tuple, names: list[str], signer: str, counting: str, again: bool, expire: bool
    ) -> None:
        """Two seats ask for destroys of machines no job holds yet, under new requests; a computer's page approves the
        first, the names typed where an agent asked, and at times sends the same assertion again; then, at times, the
        second expires unsigned, a page asks for its challenge, and its asker sends its request again."""
        first, second = (
            self.run(self._ask(seat, *_asking(seat, (DESTROY, name)), self.request("new")))
            for seat, name in zip(askers, names, strict=False)
        )
        if first is not None and self.state(first) == PENDING:
            signed = self.run(self._sign((Role.SERVICE, signer), first, signer, counting))
            if signed is not None:
                self.run(self._approve((Role.SERVICE, signer), first, signed, "fit"))
                if again:
                    self.run(self._approve((Role.SERVICE, signer), first, signed, "fit"))
        if expire and second is not None:
            self.clock[0] += approvals.TTL
            self.run(self._sign((Role.SERVICE, signer), second, signer, "rise"))
            self.run(self._ask((second.role, second.device), second.method, second.given, second.request))

    @rule(
        seat=st.sampled_from([*PAGES, *TERMINALS, AGENT]),
        other=st.sampled_from([None, None, *PAGES, *TERMINALS, AGENT]),
        names=st.permutations(NAMES),
        signer=st.sampled_from(COMPUTERS),
    )
    def crossed(self, seat: tuple[Role, str], other: tuple[Role, str] | None, names: list[str], signer: str) -> None:
        """Two seats ask for a destroy each (the same seat where other is None), of two machines where one seat asks
        both, of one where two do; a passkey signs the first's challenge and the page sends it for the second: refused,
        both still pending."""
        seats = (seat, other or seat)
        machines = names[:2] if seats[0] == seats[1] else names[:1] * 2
        first, second = (
            self.run(self._ask(seat, *_asking(seat, (DESTROY, name)), self.request("new")))
            for seat, name in zip(seats, machines, strict=True)
        )
        if first is not None and second is not None:
            signed = self.run(self._sign((Role.SERVICE, signer), first, signer, "rise"))
            if signed is not None:
                self.run(self._approve((Role.SERVICE, signer), second, signed, "fit"))

    @precondition(lambda self: not {"spare1", "agent2"} <= self.model.revoked)
    @rule(
        asker=st.sampled_from(("spare1", "agent2")),
        what=st.sampled_from(((controller.SET, None), (controller.ADD, None), (settings.SET, ("vm_user", "dev")))),
        name=st.sampled_from(NAMES),
    )
    def asker_revoked(self, asker: str, what: tuple[str, object], name: str) -> None:
        """A device asks (spare1 at its terminal for an act or a setting, agent2 for a destroy), laptop1's page takes
        the challenge and its passkey signs, the asker is revoked, and the page reads, gets and approves it: unknown."""
        if asker in self.model.revoked:
            return
        seat = (Role.BRIDGE, asker)
        asked = self.run(
            self._ask(seat, *_asking(seat, what if asker == "spare1" else (DESTROY, name)), self.request("new"))
        )
        signed = None
        if asked is not None and self.state(asked) == PENDING:
            signed = self.run(self._sign((Role.SERVICE, "laptop1"), asked, "laptop1", "rise"))
        self.revoke(asker)
        if asked is not None:
            self.run(self._read((Role.SERVICE, "laptop1"), asked))
            self.run(self._sign((Role.SERVICE, "laptop1"), asked, "laptop1", "rise"))
        if asked is not None and signed is not None:
            self.run(self._approve((Role.SERVICE, "laptop1"), asked, signed, "fit"))

    @precondition(lambda self: not {"pad1"} & (self.model.removed | self.model.revoked))
    @rule(
        seat=st.sampled_from(TERMINALS),
        what=st.sampled_from(((controller.ADD, None), (settings.SET, ("vm_user", "dev")))),
        gone=st.sampled_from(("passkey", "revoke")),
    )
    def signer_removed(self, seat: tuple[Role, str], what: tuple[str, object], gone: str) -> None:
        """A computer asks at its terminal for an act or a setting its repeat runs; pad1's page approves it with pad1's
        first passkey; then that passkey is removed by passkey.remove (pad1's second left) or pad1 is revoked, and the
        asker reads and repeats it: unknown, nothing run."""
        method, given = _asking(seat, what)
        request = self.request("new")
        asked = self.run(self._ask(seat, method, given, request))
        if asked is None or self.state(asked) != PENDING:
            return
        signed = self.run(self._sign((Role.SERVICE, "pad1"), asked, "pad1", "rise"))
        if signed is not None:
            self.run(self._approve((Role.SERVICE, "pad1"), asked, signed, "fit"))
        if gone == "passkey":
            self.remove_passkey("pad1")
        else:
            self.revoke("pad1")
        self.run(self._read(seat, asked))
        self.run(self._ask(seat, method, given, request))

    def remove_passkey(self, device: str) -> None:
        """laptop1's page asks passkey.remove for device's first passkey, and approves it with laptop1's."""
        seat, request = (Role.SERVICE, "laptop1"), self.request("new")
        asked = self.run(self._ask(seat, controls.REMOVE, {"passkey": KEYS[device].credential.hex()}, request))
        if asked is not None and self.state(asked) == PENDING:
            signed = self.run(self._sign(seat, asked, "laptop1", "rise"))
            if signed is not None:
                self.run(self._approve(seat, asked, signed, "fit"))

    @precondition(lambda self: "desk1" not in self.model.revoked and self.model.asked)
    @rule(data=st.data())
    def approver_revoked(self, data: st.DataObject) -> None:
        """desk1's page is admitted to approve, desk1 is revoked, and the approval it sends then, signed by laptop1's
        passkey, is refused by the handler's own check."""
        asked = self.drawn(data, pending=True)
        kept = self.run(self.caller((Role.SERVICE, "desk1")))
        signed = self.run(self._sign((Role.SERVICE, "laptop1"), asked, "laptop1", "rise"))
        self.revoke("desk1")
        if signed is not None:
            self.run(self._approve((Role.SERVICE, "desk1"), asked, signed, "fit", kept))

    @precondition(lambda self: "tablet1" not in self.model.revoked and self.model.asked)
    @rule(data=st.data())
    def revoked_once_signed(self, data: st.DataObject) -> None:
        """tablet1's passkey signs an approval's challenge, tablet1 is revoked, and laptop1's page sends that
        assertion."""
        asked = self.drawn(data, pending=True)
        signed = self.run(self._sign((Role.SERVICE, "tablet1"), asked, "tablet1", "rise"))
        self.revoke("tablet1")
        if signed is not None:
            self.run(self._approve((Role.SERVICE, "laptop1"), asked, signed, "fit"))

    async def _ask(self, seat: tuple[Role, str], method: str, given: dict[str, object], request: str) -> Asked | None:
        """The ask's answer checked against the model; the approval it waits for or spent, where there is one."""
        device = seat[1]
        caller = await self.caller(seat)
        if caller is None:
            return None
        reply = await self.api.dispatch(api.Request(method, {**given, jobs.REQUEST_ID: request}), caller)
        code = self.unadmitted(caller, method) or (
            self.setting_refusal(device, given) if method == settings.SET else None
        )
        if code is not None:
            assert _code(reply) == code, (reply, code)
            return None
        done = next((one for one in self.model.jobs.values() if (one.device, one.request) == (device, request)), None)
        if done is not None:
            same = done.method == method and done.arguments == given
            if same and method == DESTROY:
                assert reply["result"]["id"] == done.id, reply  # type: ignore[index]
            else:
                assert _code(reply) == "request.reused", reply
            return None
        kept = self.waiting(device, request)
        if kept is not None and self.gone(kept):
            assert _code(reply) == UNKNOWN, reply
            await self.trailed(seat, UNKNOWN, kept.id)
            return None
        if kept is not None:
            spends = kept.state == APPROVED and method in SPENT_BY_ASKER
            if spends and (kept.method, kept.given) == (method, given):
                kept.state = CONSUMED
                self.spent(kept, reply)
            elif kept.state == PENDING and (kept.method, kept.given) == (method, given):
                assert _code(reply) == approvals.REQUIRED and reply["error"]["data"]["approval"] == kept.id, reply  # type: ignore[index]
                return kept
            elif kept.refuser is not None and (kept.method, kept.given) == (method, given):
                assert reply["error"]["data"] == {"code": approvals.REFUSED, "approval": kept.id}, reply  # type: ignore[index]
            else:
                assert _code(reply) == "request.reused", reply
            return None
        now = self.clock[0]
        if not self.at_once(seat, method, given):
            assert _code(reply) == approvals.REQUIRED, reply
            made = str(reply["error"]["data"]["approval"])  # type: ignore[index]
            assert made not in self.model.asked, made
            self.model.asked[made] = Asked(made, device, seat[0], method, given, request, PENDING, now + approvals.TTL)
            self.model.told.append((made, device))
            return self.model.asked[made]
        if method in SPENT_BY_ASKER:
            query = "SELECT approvals.id FROM approvals JOIN devices ON devices.id = device"
            query += " WHERE name = ? AND request_id = ?"
            [(made,)] = await self.rows(query, device, request)
            typed = Asked(made, device, seat[0], method, given, request, CONSUMED, now + approvals.TTL, typed=True)
            typed.detail = str(ACTS.get(method, approvals.Reason.SETTING))
            self.model.asked[made] = typed
            self.spent(typed, reply)
            return None
        if self.model.stopped or self.locked(given):
            assert _code(reply) == (api.BUSY if self.model.stopped else "lock.held"), reply
            return None
        job = reply["result"]["id"]  # type: ignore[index]
        [(made,)] = await self.rows("SELECT approval FROM jobs WHERE id = ?", job)
        typed = Asked(str(made), device, seat[0], method, given, request, PENDING, now + approvals.TTL, typed=True)
        typed.detail = str(approvals.Reason.DESTROY)
        self.model.asked[typed.id] = typed
        await self.job_made(typed, job)
        return None

    def spent(self, asked: Asked, reply: dict[str, object]) -> None:
        if asked.method == settings.SET:
            self.ran_setting(asked, reply)
        else:
            assert reply["result"] == {approvals.APPROVAL: asked.id}, reply

    def drawn(self, data: st.DataObject, pending: bool = False) -> Asked:
        """One approval of the model's; with pending, most often one that waits, where any does."""
        waits = [one for one, kept in self.model.asked.items() if self.state(kept) == PENDING]
        some = waits if pending and waits and data.draw(st.integers(0, 3)) else list(self.model.asked)
        return self.model.asked[data.draw(st.sampled_from(some))]

    @precondition(lambda self: self.model.asked)
    @rule(
        seat=st.sampled_from(PAGES) | st.sampled_from(SEATS),
        data=st.data(),
        signer=st.sampled_from(COMPUTERS),
        counting=COUNTING,
    )
    def sign(self, seat: tuple[Role, str], data: st.DataObject, signer: str, counting: str) -> None:
        """A seat gets an approval's challenge; where it is given, a passkey signs it, rising its counter or not."""
        self.run(self._sign(seat, self.drawn(data), signer, counting))

    async def _sign(self, seat: tuple[Role, str], asked: Asked, signer: str, counting: str) -> Signed | None:
        caller = await self.caller(seat)
        if caller is None:
            return None
        reply = await self.api.dispatch(api.Request(approvals.GET, {approvals.APPROVAL: asked.id}), caller)
        code = self.unadmitted(caller, approvals.GET)
        if code is None and (self.state(asked) != PENDING or asked.device in self.model.revoked):
            code = UNKNOWN
        assert _code(reply) == code, (reply, code)
        if code is not None:
            return None
        [(nonce, operation)] = await self.rows("SELECT nonce, operation FROM approvals WHERE id = ?", asked.id)
        challenge = _challenge(nonce, operation)
        assert reply["result"]["publicKey"]["challenge"] == challenge, reply  # type: ignore[index]
        stored = self.model.counters[signer]
        counter = {"rise": stored + 1, "same": stored, "zero": 0}[counting]
        signed = Signed(challenge, signer, counter, KEYS[signer].asserted(challenge, counter))
        self.model.signed = [*self.model.signed[-5:], signed]
        return signed

    @precondition(lambda self: self.model.asked)
    @rule(data=st.data())
    def approve(self, data: st.DataObject) -> None:
        """A seat sends approval.approve for any approval, with an assertion its page signs now over that approval's
        challenge or another's, or one signed before, names typed or not. Its one argument sorts it first of the rules
        of one, which Hypothesis draws most."""
        seat = data.draw(st.sampled_from(PAGES) | st.sampled_from(PAGES) | st.sampled_from(SEATS))
        typing = data.draw(st.sampled_from(("fit", "fit", "fit", "none", "names", "other")))
        signing = data.draw(st.sampled_from(("own", "own", "own", "another", "kept")))
        signer, counting = data.draw(st.sampled_from(COMPUTERS)), data.draw(COUNTING)
        target = self.drawn(data, pending=True)
        signed = None
        if signing != "kept":
            over = target if signing == "own" else self.drawn(data)
            signed = self.run(self._sign((Role.SERVICE, signer), over, signer, counting))
        if signed is None and self.model.signed:
            signed = data.draw(st.sampled_from(self.model.signed))
        if signed is not None:
            self.run(self._approve(seat, target, signed, typing))

    async def _approve(
        self, seat: tuple[Role, str], asked: Asked, signed: Signed, typing: str, kept: api.Caller | None = None
    ) -> None:
        """approval.approve from seat, or through a caller admission made before (kept), its answer the model's."""
        caller = kept or await self.caller(seat)
        if caller is None:
            return
        if typing == "fit":
            typing = "names" if asked.method == DESTROY and DEVICES[asked.device] == "agent" else "none"
        names = asked.given.get("names")
        typed = {"none": None, "names": ",".join(names) if isinstance(names, list) else "alpha", "other": "omega"}
        given = {approvals.APPROVAL: asked.id, approvals.RESPONSE: signed.text}
        given |= {} if typed[typing] is None else {approvals.CONFIRM: typed[typing]}
        before = await self.rows("SELECT nonce, operation FROM approvals WHERE id = ?", asked.id)
        reply = await self.api.dispatch(api.Request(approvals.APPROVE, given), caller)
        unadmitted = self.unadmitted(caller, approvals.APPROVE)
        if unadmitted is None:
            query = "SELECT id FROM approvals WHERE state IN (?, ?) AND expires_at <= ?"
            left = await self.rows(query, PENDING, APPROVED, self.clock[0])
            assert left == [], ("approval.approve leaves no approval past its time", left)
        expected = unadmitted or (api.NOT_ADMITTED if seat[1] in self.model.revoked else None)
        expected = expected or self.given(asked, signed, typing, before)
        if expected == "rotated" and not self.verified(signed, before):
            expected = "assertion.invalid"
        if expected == "rotated":
            after = await self.rows("SELECT nonce FROM approvals WHERE id = ?", asked.id)
            assert after[0][0] != before[0][0], "a verified assertion left its approval's nonce as it was"
            expected = self.admitted(asked, signed)
            if expected == "given":
                await self.gave(asked, signed, reply)
                return
        assert _code(reply) == expected, (reply, expected)
        if unadmitted is None:
            by_job = expected in (api.BUSY, "lock.held")
            await self.trailed((asked.role, asked.device) if by_job else seat, expected, asked.id)

    async def trailed(self, seat: tuple[Role, str], code: str | None, approval: str) -> None:
        """Each refusal of an approval is its audit row, with who sent it: a job's refused admission, its asker."""
        query = "SELECT name, account, outcome, approval FROM audit LEFT JOIN devices ON devices.id = device"
        [last] = await self.rows(f"{query} ORDER BY seq DESC LIMIT 1")
        assert last == (seat[1], ROLE_ACCOUNTS[seat[0]], code, approval), (last, seat, code)

    def given(self, asked: Asked, signed: Signed, typing: str, before: list[tuple]) -> str | None:
        """The refusal approval.approve answers before its assertion is verified, or "rotated" past that check."""
        state = self.state(asked)
        if state == EXPIRED or asked.device in self.model.revoked or self.gone(asked):
            return UNKNOWN
        if state != PENDING:
            return UNKNOWN if asked.refuser is not None else "approval.used"
        destroy, agent = asked.method == DESTROY, DEVICES[asked.device] == "agent"
        if typing != "none" and not (destroy and agent):
            return "confirm.unasked"
        if destroy and agent:
            return {"none": "confirm.needed", "other": "confirm.differs"}.get(typing, "rotated")
        return "rotated"

    def verified(self, signed: Signed, before: list[tuple]) -> bool:
        nonce, operation = before[0]
        current = _challenge(nonce, operation)
        return signed.challenge == current and signed.device not in self.model.revoked | self.model.removed

    def admitted(self, asked: Asked, signed: Signed) -> str | None:
        stored = self.model.counters[signed.device]
        if not (signed.counter == 0 and stored == 0) and signed.counter <= stored:
            return approvals.COUNTER
        self.model.counters[signed.device] = signed.counter
        if asked.method == controls.REMOVE:
            owner = next(name for name, key in KEYS.items() if key.credential.hex() == asked.given["passkey"])
            if owner in self.model.removed | self.model.revoked:
                return "passkey.unknown"
        if asked.method == DESTROY:
            if self.model.stopped or self.locked(asked.given):
                return api.BUSY if self.model.stopped else "lock.held"
        asked.detail = f"counter {stored} to {signed.counter}"
        return "given"

    async def gave(self, asked: Asked, signed: Signed, reply: dict[str, object]) -> None:
        asked.passkey, asked.signer = KEYS[signed.device].credential, signed.device
        result = reply.get("result")
        assert isinstance(result, dict) and result[approvals.APPROVAL] == asked.id, reply
        if asked.method in SPENT_BY_ASKER:
            asked.state, asked.expires = APPROVED, self.clock[0] + approvals.TTL
            assert result == {approvals.APPROVAL: asked.id, "state": APPROVED}, result
        elif asked.method == controller.SET:
            asked.state = CONSUMED
            assert result == {approvals.APPROVAL: asked.id}, result
        elif asked.method == controls.REMOVE:
            asked.state = CONSUMED
            assert result == {approvals.APPROVAL: asked.id, **asked.given, "removed": True}, result
            self.model.removed |= {name for name, key in KEYS.items() if key.credential.hex() == asked.given["passkey"]}
        else:
            await self.job_made(asked, result["id"])

    @precondition(lambda self: self.model.asked)
    @rule(data=st.data())
    def read(self, data: st.DataObject) -> None:
        """A seat reads an approval's state by approval.read: most often a person's computer reading one
        another device asked, that waits."""
        asked = self.drawn(data, pending=True)
        others = [seat for seat in (*PAGES, *TERMINALS) if seat[1] != asked.device]
        self.run(self._read(data.draw(st.sampled_from(SEATS) | st.sampled_from(others)), asked))

    @precondition(lambda self: self.model.asked and self.model.counters["laptop1"] > 0)
    @rule(data=st.data(), counting=st.sampled_from(("same", "zero")))
    def counter_kept(self, data: st.DataObject, counting: str) -> None:
        """laptop1's passkey signs a waiting approval with a counter that did not rise, and its page sends it."""
        asked = self.drawn(data, pending=True)
        signed = self.run(self._sign((Role.SERVICE, "laptop1"), asked, "laptop1", counting))
        if signed is not None:
            self.run(self._approve((Role.SERVICE, "laptop1"), asked, signed, "fit"))

    async def _read(self, seat: tuple[Role, str], asked: Asked) -> None:
        caller = await self.caller(seat)
        if caller is None:
            return
        reply = await self.api.dispatch(api.Request(approvals.READ, {approvals.APPROVAL: asked.id}), caller)
        code = self.unadmitted(caller, approvals.READ)
        state = self.state(asked)
        reads = asked.device == seat[1] or self.computer(seat[1])
        if code is None and (state == EXPIRED or not reads or asked.device in self.model.revoked or self.gone(asked)):
            code = UNKNOWN
        assert _code(reply) == code, (reply, code)
        if code is None and asked.refuser is not None:
            assert reply["result"]["state"] == approvals.REFUSED_STATE, reply  # type: ignore[index]
            assert not {approvals.JOB, "refused"} & reply["result"].keys(), reply  # type: ignore[union-attr]
        elif code is None:
            said = reply["result"]
            assert said["state"] == (PENDING if state == PENDING else APPROVED), (said, state)  # type: ignore[index]
            assert state == PENDING or said[approvals.JOB] == asked.job, (said, asked)  # type: ignore[index]

    @precondition(lambda self: self.model.asked)
    @rule(data=st.data(), seat=st.sampled_from(PAGES) | st.sampled_from(SEATS))
    def refuse(self, data: st.DataObject, seat: tuple[Role, str]) -> None:
        """A seat refuses an approval, most often one that waits: a computer's page alone, with no passkey, and only one
        that waits, or one it refused under the same request ID again; it is consumed, never given, its asker reads it
        refused, and its run, asking again, ends refused."""
        self.run(self._refuse(seat, self.drawn(data, pending=True)))

    async def _refuse(self, seat: tuple[Role, str], asked: Asked) -> None:
        caller = await self.caller(seat)
        if caller is None:
            return
        given = {approvals.APPROVAL: asked.id, jobs.REQUEST_ID: "c" * 32}
        reply = await self.api.dispatch(api.Request(approvals.REFUSE, given), caller)
        code = self.unadmitted(caller, approvals.REFUSE)
        again = asked.refuser == seat[1]
        if code is None and not again and (self.state(asked) != PENDING or asked.device in self.model.revoked):
            code = UNKNOWN
        assert _code(reply) == code, (reply, code)
        if code is None:
            assert reply["result"] == {approvals.APPROVAL: asked.id, "state": approvals.REFUSED_STATE}, reply
            asked.state, asked.refuser = CONSUMED, seat[1]
            await self._read((Role.BRIDGE, asked.device), asked)
            await self._ask((asked.role, asked.device), asked.method, asked.given, asked.request)

    @rule(seat=st.sampled_from(SEATS))
    def waiting_list(self, seat: tuple[Role, str]) -> None:
        """A seat lists the approvals that wait: a computer's page alone, given the model's, newest first."""
        self.run(self._waiting(seat))

    async def _waiting(self, seat: tuple[Role, str]) -> None:
        caller = await self.caller(seat)
        if caller is None:
            return
        reply = await self.api.dispatch(api.Request(approvals.WAITING, {}), caller)
        code = self.unadmitted(caller, approvals.WAITING)
        assert _code(reply) == code, (reply, code)
        if code is None:
            waits = [one for one in self.model.asked.values() if self.state(one) == PENDING]
            waits = [one for one in waits if one.device not in self.model.revoked]
            waits.sort(key=lambda one: (-one.expires, one.id))
            listed = [(item["approval"], item["asker"]["device"]) for item in reply["result"]["approvals"]]  # type: ignore[index]
            assert listed == [(one.id, one.device) for one in waits[: approvals.LISTED_MOST]], (listed, waits)

    @rule(seconds=st.sampled_from((1, 30, approvals.TTL // 2, approvals.TTL)))
    def wait(self, seconds: int) -> None:
        self.clock[0] += seconds

    @rule(stopped=st.sampled_from((False, False, True)))
    def stop_or_start_the_job_socket(self, stopped: bool) -> None:
        """The job socket stops (a third of the draws: it refuses every job) or starts. A rule of no argument sorts
        first, and Hypothesis draws the first rule most."""
        self.model.stopped = self.unit.stopped = stopped

    @precondition(lambda self: "editor1" not in self.model.revoked)
    @rule()
    def editor_revoked(self) -> None:
        """editor1 is revoked: of the seats, the one a revoke takes nothing from but its own hello."""
        self.revoke("editor1")

    def revoke(self, device: str) -> None:
        if device not in self.model.revoked:
            assert self.run(self.admission.revoke(device))
            self.model.revoked.add(device)

    @rule(review=st.sampled_from((False, False, True)))
    def open_or_end_the_review(self, review: bool) -> None:
        """A rebuilt controller's device review opens, as its import leaves it owed, or ends (open a third of the time:
        it refuses every ask)."""
        if review == self.model.review:
            return
        self.model.review = review
        query = (
            "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop1', 0)"
            if self.model.review
            else "DELETE FROM settings WHERE name = ?"
        )
        self.run(self.store.write(lambda connection: connection.execute(query, (restore.REVIEW,))))

    @invariant()
    def each_new_approval_that_waits_is_told_once(self) -> None:
        assert self.pushed == self.model.told, (self.pushed, self.model.told)

    @invariant()
    def the_store_holds_what_the_model_does(self) -> None:
        self.run(self._held())

    async def _held(self) -> None:
        now = self.clock[0]
        model = self.model
        rows = await self.rows("SELECT id, state, expires_at, passkey FROM approvals")
        live = {one.id: one for one in model.asked.values() if self.state(one) != EXPIRED}
        for approval, state, expires, passkey in rows:
            if state == CONSUMED or expires > now:
                kept = live.get(approval)
                assert kept is not None and kept.state == state, (approval, state, kept)
                assert (None if passkey is None else bytes(passkey)) == kept.passkey, (approval, passkey, kept)
            else:
                assert self.state(model.asked[approval]) == EXPIRED, approval
        assert set(live) <= {row[0] for row in rows}, (live, rows)
        made = await self.rows(
            "SELECT jobs.id, jobs.kind, devices.name, request_id, arguments, approval FROM jobs"
            " JOIN devices ON devices.id = jobs.device"
        )
        said = {
            (one.id, one.method, one.device, one.request, _said(one.arguments), one.approval)
            for one in model.jobs.values()
        }
        assert {(*row[:4], _said(json.loads(row[4])), row[5]) for row in made} == said, (made, said)
        ran = [one.id for one in model.asked.values() if one.method in ACTS and one.state == CONSUMED]
        ran = [one for one in ran if model.asked[one].refuser is None]
        assert sorted(self.ran) == sorted(ran), (self.ran, ran)
        set_by = await self.rows("SELECT approval FROM audit WHERE operation = ? AND outcome = ?", settings.SET, "set")
        assert sorted(row[0] for row in set_by) == sorted(model.set_by), (set_by, model.set_by)
        query = (
            "SELECT devices.name, MAX(counter) FROM passkeys JOIN devices ON devices.id = device GROUP BY devices.name"
        )
        counters = await self.rows(query)
        assert dict(counters) == model.counters, (counters, model.counters)
        query = "SELECT approval, subject, detail, job FROM audit WHERE outcome = ?"
        approved = await self.rows(query, approvals.APPROVED)
        by = {
            one.id: (approvals.BY_TYPED if one.typed else approvals.subject(one.passkey), one.detail, one.job)
            for one in model.asked.values()
            if one.typed or one.passkey is not None
        }
        assert sorted(approved) == sorted((one, *said) for one, said in by.items()), (approved, by)
        query = (
            "SELECT approval, subject, devices.name FROM audit JOIN devices ON devices.id = audit.device"
            " WHERE operation = ? AND outcome = ?"
        )
        refused = await self.rows(query, approvals.REFUSE, approvals.REFUSED)
        said = [(one.id, one.device, one.refuser) for one in model.asked.values() if one.refuser is not None]
        assert sorted(refused) == sorted(said), ("each refusal is one audit row", refused, said)
        typed = await self.rows("SELECT value FROM settings WHERE name = ?", approvals.CLI)
        assert approvals.typed_device(json.loads(typed[0][0]) if typed else None) == model.typed, typed


def test_an_approval_is_given_once_by_its_own_check_and_releases_only_what_was_asked(tmp_path: Path) -> None:
    """The approvals' life above, over the real code: each answer the model's, and the store the model's after it."""
    count = iter(range(10**6))
    run_state_machine_as_test(
        lambda: Life(tmp_path / str(next(count))),
        settings=hypothesis_settings(max_examples=40, stateful_step_count=40),
    )
