"""One connection to the key holder, asked one request a line and answered in turn, as its socket frames them
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service.api import JSONRPC, LINE_MOST, Refused

if TYPE_CHECKING:
    import asyncio

WAIT: Final = 10


class Keys:
    """A connection to the key holder: ask sends a request and gives its result, Refused with the code it answers;
    each call answered within wait seconds, one at a time, however many tasks ask at once (review 683's H1)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, wait: float = WAIT) -> None:
        self.reader = reader
        self.writer = writer
        self.wait = wait
        self.asked = 0
        self._one: asyncio.Lock | None = None

    @classmethod
    async def connect(cls, path: str | Path = names.KEYS_SOCKET, wait: float = WAIT) -> Keys:
        import asyncio

        try:
            reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path), limit=LINE_MOST), wait)
        except TimeoutError:
            raise Refused("internal") from None
        return cls(reader, writer, wait)

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        """The result of method with params, asked once the ask before it is answered; Refused with the code answered,
        or "internal" where the connection ends first, the answer is not one, or none comes within wait seconds: the
        connection then closed, so that a late answer is never taken for a later call's, and each later call refused."""
        import asyncio

        if self._one is None:
            self._one = asyncio.Lock()
        async with self._one:
            return await self._asked(method, params)

    async def _asked(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        import asyncio

        if self.writer.is_closing():
            raise Refused("internal")
        self.asked += 1
        request = {"jsonrpc": JSONRPC, "id": self.asked, "method": method, "params": dict(params)}
        self.writer.write(json.dumps(request).encode() + b"\n")
        try:
            answer = json.loads(await asyncio.wait_for(self._answer(), self.wait))
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            self.writer.close()
            raise Refused("internal") from None
        if not isinstance(answer, dict) or answer.get("id") != self.asked:
            self.writer.close()
            raise Refused("internal")
        result, error = answer.get("result"), answer.get("error")
        if isinstance(result, dict):
            return result
        data = error.get("data") if isinstance(error, dict) else None
        code = data.get("code") if isinstance(data, dict) else None
        raise Refused(code if isinstance(code, str) else "internal")

    async def _answer(self) -> bytes:
        await self.writer.drain()
        return await self.reader.readuntil(b"\n")

    async def aclose(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except OSError:
            return
