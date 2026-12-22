"""The service's side of the key holder: the device table pushed on every connection the service makes to it, a revoke
told within a bound and followed by a push where it fails, the seal and the names read, and a value the page was
posted handed on or taken out, a device's put approved, and a machine a client released unfiled
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.keys.service import (
    APPROVED,
    DEVICE_REVOKE,
    DEVICES_SET,
    HOST_KEY,
    HOST_RELEASED,
    INPUT_PUT,
    PUT,
    REKEY_APPROVED,
    REMOVE,
    STATUS,
    UNLOCK,
)
from claude_vm.control.keys.store import PASSPHRASE
from claude_vm.control.service.api import Refused

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.keys.client import Keys
    from claude_vm.control.service.store import Store

WAIT: Final = 10.0
UNFILED: Final = "host.unfiled"
DIGEST: Final = re.compile(r"[0-9a-f]{64}")
STEP: Final = 5.0


def devices(connection: sqlite3.Connection) -> list[dict[str, object]]:
    """The store's devices not revoked, as devices.set takes them: the key holder reads a device absent as revoked."""
    rows = connection.execute("SELECT name, kind FROM devices WHERE revoked_at IS NULL ORDER BY name")
    return [{"device": name, "kind": kind, "revoked": False} for name, kind in rows]


@dataclass(frozen=True)
class Names:
    """What the key holder says it keeps: each secret's name, and the names of those GitHub refused."""

    kept: frozenset[str]
    refused: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Owed:
    """The key holder's store's identity, by its SHA-256 (None where none is made), and whether the re-key a
    hand-back's release owes is owed (§16.11's rule 5)."""

    identity: str | None
    rekey: bool


class Holder:
    """The key holder at path, for store's devices: each call on a connection of its own, answered within wait seconds;
    keep holds one connection open, pushing the devices on each, and makes another step seconds after one ends; fault
    is given each exception keep or a push after a failed revoke goes on past."""

    def __init__(
        self,
        store: Store,
        path: str | Path = names.KEYS_SOCKET,
        wait: float = WAIT,
        step: float = STEP,
        fault: Callable[[BaseException], None] | None = None,
    ) -> None:
        self.store = store
        self.path = path
        self.wait = wait
        self.step = step
        self.fault = fault
        self._task: asyncio.Task[None] | None = None

    async def _ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        import asyncio

        from claude_vm.control.keys.client import Keys

        async with asyncio.timeout(self.wait):
            keys = await Keys.connect(self.path, self.wait)
            try:
                return await self._pushed(keys, method, params)
            finally:
                await keys.aclose()

    async def _pushed(self, keys: Keys, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        await keys.ask(DEVICES_SET, {"devices": await self.store.read(devices)})
        return await keys.ask(method, params) if method != DEVICES_SET else {}

    async def push(self) -> None:
        """The store's devices given to the key holder."""
        await self._ask(DEVICES_SET, {})

    async def revoked(self, device: str) -> None:
        """Admission's revoke hook: the key holder told device is revoked, within wait seconds; where that fails, the
        devices pushed again on a connection of its own, and the failure raised."""
        try:
            await self._ask(DEVICE_REVOKE, {"device": device})
        except BaseException:
            try:
                await self.push()
            except Exception as error:
                self._said(error)
            raise

    async def sealed(self) -> bool:
        """Whether the key holder's store is sealed, by its own word."""
        return (await self._ask(STATUS, {})).get("sealed") is not False

    async def held(self) -> Names | None:
        """The names of the secrets the key holder's store keeps and of those it says GitHub refused, by its own word,
        never a value; None while it is sealed; ValueError where an open store's answer lists no names."""
        said = await self._ask(STATUS, {})
        if said.get("sealed") is not False:
            return None
        secrets, refused = said.get("secrets"), said.get("refused")
        if not isinstance(secrets, Mapping) or not isinstance(refused, list):
            raise ValueError("the key holder's status lists no names")
        return Names(frozenset(str(name) for name in secrets), frozenset(str(name) for name in refused))

    async def digest(self) -> str:
        """The digest of the hand-back, the document the key holder's store would export and the host keys it files
        (keys/store.py's handed), by its own word; ValueError where it says none."""
        said = (await self._ask(STATUS, {})).get("exported")
        if not isinstance(said, str) or not DIGEST.fullmatch(said):
            raise ValueError("the key holder's status gives no digest of its store")
        return said

    async def owed(self) -> Owed:
        """The name of the key holder's store's identity and whether a hand-back released it with no re-key since
        (§16.11's rule 5), by its own word; ValueError where it says neither."""
        said = await self._ask(STATUS, {})
        named, rekey = said.get("identity"), said.get("rekey")
        if not (named is None or (isinstance(named, str) and DIGEST.fullmatch(named))) or not isinstance(rekey, bool):
            raise ValueError("the key holder's status gives no name of its store's identity")
        return Owed(named, rekey)

    async def rekey_approved(self, device: str) -> None:
        """The key holder told a person approved device's re-key, which it then takes from that device's bridge once;
        Refused with the key holder's code."""
        await self._ask(REKEY_APPROVED, {"device": device})

    async def remove(self, name: str) -> None:
        """The secret name taken out of the key holder's store; Refused with the key holder's code."""
        await self._ask(REMOVE, {"name": name})

    async def put(self, name: str, value: str) -> None:
        """A secret the page was posted, put into the key holder's store; Refused with the key holder's code."""
        await self._ask(PUT, {"name": name, "value": value})

    async def approved(self, device: str, name: str) -> None:
        """The key holder told a passkey approved device's put of the secret name, which it then takes from that
        device's bridge once; Refused with the key holder's code."""
        await self._ask(APPROVED, {"device": device, "name": name})

    async def released(self, identity: str) -> bool:
        """A listed machine's identity, which a client released, taken out of the hosts the key holder files for the
        fleet key: whether it was filed; Refused with the key holder's code."""
        return (await self._ask(HOST_RELEASED, {"host": identity})).get("unfiled") is True

    async def host_key(self, identity: str) -> str:
        """The host key the key holder files under a machine's identity for the fleet key, "" where none is filed;
        asked only for a machine an editor device holds (road.py); Refused with any other code."""
        try:
            said = await self._ask(HOST_KEY, {"host": identity})
        except Refused as refused:
            if refused.code == UNFILED:
                return ""
            raise
        key = said.get("key")
        return key if isinstance(key, str) else ""

    async def input(self, job: str, name: str, value: str) -> None:
        """An input the page was posted, put on the key holder's shelf for job; Refused with the key holder's code."""
        await self._ask(INPUT_PUT, {"job_id": job, "name": name, "value": value})

    async def unlock(self, passphrase: str) -> None:
        """The key holder's store unsealed by its passphrase slot with passphrase, which the page was posted;
        Refused with the key holder's code."""
        await self._ask(UNLOCK, {"slot": PASSPHRASE, "secret": passphrase})

    def keep(self) -> None:
        """The connection kept, the devices pushed each time one is made, from the service's start."""
        import asyncio

        if self._task is None:
            self._task = asyncio.create_task(self._kept())

    async def _kept(self) -> None:
        import asyncio

        from claude_vm.control.keys.client import Keys

        while True:
            try:
                async with asyncio.timeout(self.wait):
                    keys = await Keys.connect(self.path, self.wait)
                try:
                    async with asyncio.timeout(self.wait):
                        await self._pushed(keys, DEVICES_SET, {})
                    await keys.reader.read()
                finally:
                    await keys.aclose()
            except (OSError, Refused) as error:
                self._said(error)
            await asyncio.sleep(self.step)

    async def aclose(self) -> None:
        """keep ended."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task

    def _said(self, error: BaseException) -> None:
        if self.fault is not None:
            with contextlib.suppress(Exception):
                self.fault(error)
