"""Notifications: each device's push subscription kept by push.subscribe, and a run a device started told to that
device by one push as it ends, while /setup's notifications are on and no page of that device's shows the run; the
push made by push.request and sent by send alone, which open point 17 fills (docs/architecture/engine/11-control.md
§16.11)."""

from __future__ import annotations

import contextlib
import functools
import json
import re
import sqlite3
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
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
UNFIT: Final = "push.subscription"
REFUSALS: Final = {UNFIT: api.Error(api.LIVE, "a subscription that no push service this controller sends to made")}
FIELDS: Final = ("endpoint", "p256dh", "auth")
HOSTS: Final = frozenset({"web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com"})
ENDPOINT: Final = re.compile(r"https://[a-z0-9.-]{1,253}/[!-~]{1,2000}")
GONE: Final = frozenset({404, 410})
WAIT: Final = 30.0
DECLARATIVE: Final = 8030
LEFT_OUT: Final = frozenset({names.CHECK_API_KEY})
TITLES: Final = {
    "succeeded": "A run is done",
    "failed": "A run failed",
    "cancelled": "A run was cancelled",
    "declined": "A run was declined",
    "lost": "A run was lost",
}
KEPT: Final = f"{setup.KEPT}{setup.NOTIFICATIONS}"

Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]
Shown = Callable[[str, str], bool]


class Unanswered(Exception):
    """A push service's answer other than a 2xx or one of GONE."""


def subscription(endpoint: str, key: str, auth: str) -> push.Subscription:
    """The subscription a page sent, its endpoint an https URL of a push service of HOSTS with no port or user, its
    key a point of P-256 and its secret AUTH octets, both base64url; push.Unfit otherwise."""
    from claude_vm.control.service import push

    found = urllib.parse.urlsplit(endpoint) if ENDPOINT.fullmatch(endpoint) else None
    if found is None or found.netloc not in HOSTS:
        raise push.Unfit("no push service's endpoint")
    made = push.Subscription(endpoint, push.unb64u(key), push.unb64u(auth))
    push.point(made.key)
    if len(made.auth) != push.AUTH:
        raise push.Unfit("no authentication secret")
    return made


def message(name: str, job: str, state: str) -> dict[str, object]:
    """The declarative push of job's end in state, which opens the run's page on the control VM named name: words of
    TITLES and the job's ID alone, its tag, never a word of the run's."""
    from claude_vm.control.service.page import runs

    notification = {"title": TITLES[state], "navigate": f"https://{name}{runs.path(job)}", "tag": job, "lang": "en"}
    return {"web_push": DECLARATIVE, "notification": notification}


class Notices:
    """The notifications of store, on the control VM named name: each subscription and its refusal one audit row
    written by act (the trail's); shown, whether a device's page shows a run; key, the signing key; send, open point
    17's, one POST to the request's URL, no redirect followed, its status alone returned, waited for wait seconds; on
    only with key and send; fault is given each failure of a push, with its job (and a refusal's status)."""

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

    @property
    def on(self) -> bool:
        """Whether a push can be made and sent."""
        return self.key is not None and self.send is not None

    def operations(self) -> tuple[api.Operation, ...]:
        """push.subscribe: the caller's device's subscription kept in place of the one before."""
        own = {field: api.Own("value", needed=True) for field in FIELDS}
        return (api.Operation(SUBSCRIBE, None, self._subscribed, REFUSALS, own),)

    def ended(self, job: str, state: str) -> None:
        """job's end in state told by one push where one is due, sent apart from the caller."""
        import asyncio

        if self.on:
            task = asyncio.create_task(self._told(job, state))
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

    async def _told(self, job: str, state: str) -> None:
        import asyncio

        from claude_vm.control.service import push

        try:
            due = await self.store.read(functools.partial(_due, job))
            if due is None or state not in TITLES or self.key is None or self.send is None:
                return
            device, kind, made = due
            if kind in LEFT_OUT or self.shown(device, job):
                return
            contact = f"https://{self.name}"
            asked = push.request(made, message(self.name, job, state), self.key, contact, int(self.clock()), job)
            async with asyncio.timeout(self.wait):
                status = await self.send(asked)
            if status in GONE:
                await self.store.write(functools.partial(_gone, device, made.endpoint))
            elif not 200 <= status < 300:
                self._failed(job, str(status), Unanswered())
        except Exception as error:
            self._failed(job, error)

    def _failed(self, *given: object) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(*given)


def _on(connection: sqlite3.Connection) -> bool:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (KEPT,)).fetchone()
    try:
        answers = json.loads(row[0]).get("answers") if row is not None else None
    except (ValueError, AttributeError):
        return False
    return isinstance(answers, dict) and answers.get("on") == "on"


def _due(job: str, connection: sqlite3.Connection) -> tuple[str, str, push.Subscription] | None:
    from claude_vm.control.service import push

    if not _on(connection):
        return None
    row = connection.execute(
        "SELECT devices.name, jobs.kind, held.endpoint, held.key, held.auth FROM jobs "
        "JOIN devices ON devices.id = jobs.device AND devices.revoked_at IS NULL "
        "JOIN push_subscriptions AS held ON held.device = devices.id WHERE jobs.id = ?",
        (job,),
    ).fetchone()
    return None if row is None else (str(row[0]), str(row[1]), push.Subscription(row[2], row[3], row[4]))


def _kept(device: str, made: push.Subscription, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO push_subscriptions (device, endpoint, key, auth, added_at) "
        "SELECT id, ?, ?, ?, ? FROM devices WHERE name = ? AND revoked_at IS NULL "
        "ON CONFLICT (device) DO UPDATE SET endpoint = excluded.endpoint, key = excluded.key, auth = excluded.auth, "
        "added_at = excluded.added_at",
        (made.endpoint, made.key, made.auth, now, device),
    )


def _gone(device: str, endpoint: str, connection: sqlite3.Connection) -> None:
    connection.execute(
        "DELETE FROM push_subscriptions WHERE endpoint = ? AND device = (SELECT id FROM devices WHERE name = ?)",
        (endpoint, device),
    )
