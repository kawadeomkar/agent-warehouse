"""Notifications: each device's push subscription kept by push.subscribe and taken out by push.unsubscribe; a device
told, while its own answer of /setup's notifications is on and no page of its shows it, of a run it started that ends
or whose sign-in waits (an agent's sign-in, or no device's, told to every computer), and of an approval another device
asked; each push made by push.request, sent by send (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import functools
import json
import sqlite3
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api, setup
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    import asyncio

    from cryptography.hazmat.primitives.asymmetric import ec

    from claude_vm.control.service import push
    from claude_vm.control.service.store import Store

SUBSCRIBE: Final = "push.subscribe"
UNSUBSCRIBE: Final = "push.unsubscribe"
UNFIT: Final = "push.subscription"
REFUSALS: Final = {UNFIT: api.Error(api.LIVE, "a subscription that no push service this controller sends to made")}
FIELDS: Final = ("endpoint", "p256dh", "auth")
GONE: Final = frozenset({404, 410})
WAIT: Final = 30.0
DECLARATIVE: Final = 8030
LEFT_OUT: Final = frozenset({names.CHECK_API_KEY, names.LIST_GITHUB})
TITLES: Final = {
    "succeeded": "A run is done",
    "failed": "A run failed",
    "cancelled": "A run was cancelled",
    "declined": "A run was declined",
    "lost": "A run was lost",
}
ASKED: Final = "An approval waits for you"
WAITS: Final = "A sign-in waits for you"
ASKED_EVERY: Final = 60.0
OWN: Final = f"{setup.KEPT}{setup.NOTIFICATIONS}."

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]
Shown = Callable[[str, str], bool]


class Unanswered(Exception):
    """A push service's answer other than a 2xx or one of GONE."""


def subscription(endpoint: str, key: str, auth: str) -> push.Subscription:
    """The subscription a page sent, its endpoint one push.held holds, its key a point of P-256 and its secret AUTH
    octets, both base64url; push.Unfit otherwise."""
    from claude_vm.control.service import push

    push.held(endpoint)
    made = push.Subscription(endpoint, push.unb64u(key), push.unb64u(auth))
    push.point(made.key)
    if len(made.auth) != push.AUTH:
        raise push.Unfit("no authentication secret")
    return made


def message(name: str, job: str, state: str) -> dict[str, object]:
    """The declarative push of job's end in state, which opens the run's page on the control VM named name: words of
    TITLES and the job's ID alone, its tag, never a word of the run's."""
    from claude_vm.control.service.page import runs

    return _declared(name, TITLES[state], runs.path(job), job)


def asking(name: str, approval: str) -> dict[str, object]:
    """The declarative push of an approval asked, which opens its page on the control VM named name: ASKED and the
    approval's ID alone, its tag, never a word of what was asked."""
    from claude_vm.control.service.page import runs

    return _declared(name, ASKED, runs.approval_path(approval), approval)


def waits(name: str, job: str) -> dict[str, object]:
    """The declarative push of job's sign-in waiting, which opens the run's page on the control VM named name: WAITS
    and the job's ID alone, its tag, never a word of the run's."""
    from claude_vm.control.service.page import runs

    return _declared(name, WAITS, runs.path(job), job)


def _declared(name: str, title: str, path: str, tag: str) -> dict[str, object]:
    notification = {"title": title, "navigate": f"https://{name}{path}", "tag": tag, "lang": "en"}
    return {"web_push": DECLARATIVE, "notification": notification}


class Notices:
    """The notifications of store, on the control VM named name: each subscription and its refusal one audit row
    written by act (the trail's); shown, whether a device's page shows a run; key, the signing key; send, push.sent's
    contract, one POST to the request's URL, no redirect followed, its status alone returned, waited for wait seconds;
    on only with key and send; fault is given each failure of a push, with its job (a refusal's status or words)."""

    def __init__(
        self,
        store: Store,
        act: Act,
        name: str,
        shown: Shown,
        key: ec.EllipticCurvePrivateKey | None = None,
        send: push.Send | None = None,
        clock: Callable[[], float] = time.time,
        fault: Callable[..., None] | None = None,
        wait: float = WAIT,
    ) -> None:
        self.store = store
        self.act = act
        self.name = name
        self.shown = shown
        self.key = key
        self.send = send
        self.clock = clock
        self.fault = fault
        self.wait = wait
        self.sending: set[asyncio.Task[None]] = set()
        self._asked_at: dict[str, float] = {}

    @property
    def on(self) -> bool:
        """Whether a push can be made and sent."""
        return self.key is not None and self.send is not None

    def operations(self) -> tuple[api.Operation, ...]:
        """push.subscribe: the caller's device's subscription kept in place of the one before; push.unsubscribe: the
        caller's device's own taken out."""
        own = {field: api.Own("value", needed=True) for field in FIELDS}
        subscribe = api.Operation(SUBSCRIBE, None, self._subscribed, REFUSALS, own)
        return subscribe, api.Operation(UNSUBSCRIBE, None, self._unsubscribed)

    def ended(self, job: str, state: str) -> None:
        """job's end in state told by one push where one is due, sent apart from the caller."""
        if self.on:
            self._sent(self._told(job, state))

    def asked(self, approval: str, asker: str | None) -> None:
        """A new approval told by one push to each other computer whose notifications are on, sent apart from the
        caller; none where asker's last was told less than ASKED_EVERY seconds before, by clock, an ask told to no one
        counting none."""
        now = self.clock()
        last = self._asked_at.get(asker or "")
        if not self.on or asker is None or (last is not None and now - last < ASKED_EVERY):
            return
        self._asked_at[asker] = now
        self._sent(self._told_others(approval, asker, last, now))

    def waiting(self, job: str) -> None:
        """job's sign-in waiting told, sent apart from the caller: to job's device where it is a computer, else (an
        agent's, or none) to each computer whose notifications are on; never to one whose page shows the run."""
        if self.on:
            self._sent(self._told_waits(job))

    def _sent(self, sending: Coroutine[object, object, None]) -> None:
        import asyncio

        task = asyncio.create_task(sending)
        self.sending.add(task)
        task.add_done_callback(self.sending.discard)

    async def aclose(self) -> None:
        """Every push still being sent ended."""
        import asyncio

        for task in list(self.sending):
            task.cancel()
        await asyncio.gather(*self.sending, return_exceptions=True)

    async def _subscribed(self, arguments: Mapping[str, object], caller: api.Caller) -> dict[str, object]:
        from claude_vm.control.service import push

        try:
            made = subscription(*(str(arguments[field]) for field in FIELDS))
        except push.Unfit:
            made = None
        if made is None or caller.device is None:
            await self.act(caller, SUBSCRIBE, UNFIT, None)
            raise api.Audited(UNFIT)
        await self.store.write(functools.partial(_kept, caller.device, made, int(self.clock())))
        await self.act(caller, SUBSCRIBE, ADMITTED, None)
        return {}

    async def _unsubscribed(self, arguments: Mapping[str, object], caller: api.Caller) -> dict[str, object]:
        await self.store.write(functools.partial(_dropped, caller.device))
        await self.act(caller, UNSUBSCRIBE, ADMITTED, None)
        return {}

    async def _told(self, job: str, state: str) -> None:
        try:
            due = await self.store.read(functools.partial(_due, job))
            if due is None or state not in TITLES:
                return
            device, kind, made = due
            if kind in LEFT_OUT or self.shown(device, job):
                return
        except Exception as error:
            self._failed(job, error)
            return
        await self._pushed(job, device, made, message(self.name, job, state))

    async def _told_waits(self, job: str) -> None:
        import asyncio

        try:
            due = await self.store.read(functools.partial(_waited_by, job))
        except Exception as error:
            self._failed(job, error)
            return
        said = waits(self.name, job)
        await asyncio.gather(
            *(self._pushed(job, device, made, said) for device, made in due if not self.shown(device, job))
        )

    async def _told_others(self, approval: str, asker: str, last: float | None, now: float) -> None:
        import asyncio

        others: list[tuple[str, push.Subscription]] = []
        try:
            others = await self.store.read(functools.partial(_others, asker))
        except Exception as error:
            self._failed(approval, error)
        if not others:
            if self._asked_at.get(asker) == now:
                if last is None:
                    del self._asked_at[asker]
                else:
                    self._asked_at[asker] = last
            return
        said = asking(self.name, approval)
        await asyncio.gather(*(self._pushed(approval, device, made, said) for device, made in others))

    async def _pushed(self, tag: str, device: str, made: push.Subscription, said: Mapping[str, object]) -> None:
        import asyncio

        from claude_vm.control.service import push

        try:
            if self.key is None or self.send is None:
                return
            push.held(made.endpoint)
            asked = push.request(made, said, self.key, f"https://{self.name}", int(self.clock()), tag)
            async with asyncio.timeout(self.wait):
                status = await self.send(asked)
            if status in GONE:
                await self.store.write(functools.partial(_gone, device, made.endpoint))
            elif not 200 <= status < 300:
                self._failed(tag, str(status), Unanswered())
        except push.Unfit as error:
            self._failed(tag, str(error), error)
        except Exception as error:
            self._failed(tag, error)

    def _failed(self, *given: object) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(*given)


def _on(value: object) -> bool:
    try:
        answers = json.loads(str(value)).get("answers")
    except (ValueError, AttributeError):
        return False
    return isinstance(answers, dict) and answers.get("on") == "on"


def _due(job: str, connection: sqlite3.Connection) -> tuple[str, str, push.Subscription] | None:
    from claude_vm.control.service import push

    row = connection.execute(
        "SELECT devices.name, jobs.kind, held.endpoint, held.key, held.auth, own.value FROM jobs "
        "JOIN devices ON devices.id = jobs.device AND devices.revoked_at IS NULL "
        "JOIN push_subscriptions AS held ON held.device = devices.id "
        "JOIN settings AS own ON own.name = ? || devices.id WHERE jobs.id = ?",
        (OWN, job),
    ).fetchone()
    if row is None or not _on(row[5]):
        return None
    return str(row[0]), str(row[1]), push.Subscription(row[2], row[3], row[4])


def _waited_by(job: str, connection: sqlite3.Connection) -> list[tuple[str, push.Subscription]]:
    from claude_vm.control.service.approvals import APPROVER

    row = connection.execute(
        "SELECT devices.kind FROM jobs LEFT JOIN devices ON devices.id = jobs.device WHERE jobs.id = ?", (job,)
    ).fetchone()
    if row is None:
        return []
    if row[0] != APPROVER:
        return _others("", connection)
    due = _due(job, connection)
    return [] if due is None else [(due[0], due[2])]


def _others(asker: str, connection: sqlite3.Connection) -> list[tuple[str, push.Subscription]]:
    from claude_vm.control.service import push
    from claude_vm.control.service.approvals import APPROVER

    rows = connection.execute(
        "SELECT devices.name, held.endpoint, held.key, held.auth, own.value FROM devices "
        "JOIN push_subscriptions AS held ON held.device = devices.id "
        "JOIN settings AS own ON own.name = ? || devices.id "
        "WHERE devices.revoked_at IS NULL AND devices.kind = ? AND devices.name != ? ORDER BY devices.id",
        (OWN, APPROVER, asker),
    )
    return [(str(row[0]), push.Subscription(row[1], row[2], row[3])) for row in rows if _on(row[4])]


def _kept(device: str, made: push.Subscription, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO push_subscriptions (device, endpoint, key, auth, added_at) "
        "SELECT id, ?, ?, ?, ? FROM devices WHERE name = ? AND revoked_at IS NULL "
        "ON CONFLICT (device) DO UPDATE SET endpoint = excluded.endpoint, key = excluded.key, auth = excluded.auth, "
        "added_at = excluded.added_at",
        (made.endpoint, made.key, made.auth, now, device),
    )


def _dropped(device: str | None, connection: sqlite3.Connection) -> None:
    connection.execute(
        "DELETE FROM push_subscriptions WHERE device IN (SELECT id FROM devices WHERE name = ? AND revoked_at IS NULL)",
        (device,),
    )


def _gone(device: str, endpoint: str, connection: sqlite3.Connection) -> None:
    connection.execute(
        "DELETE FROM push_subscriptions WHERE endpoint = ? AND device = (SELECT id FROM devices WHERE name = ?)",
        (endpoint, device),
    )
