"""One connection to the key holder, asked one request a line and answered in turn, as its socket frames them
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from claude_vm.control import names
from claude_vm.control.service.api import JSONRPC, LINE_MOST, Refused

if TYPE_CHECKING:
    import asyncio


class Keys:
    """A connection to the key holder: ask sends a request and gives its result, Refused with the code it answers."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.asked = 0

    @classmethod
    async def connect(cls, path: str | Path = names.KEYS_SOCKET) -> Keys:
        import asyncio

        reader, writer = await asyncio.open_unix_connection(str(path), limit=LINE_MOST)
        return cls(reader, writer)

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        """The result of method with params; Refused with the code of the error answered, or "internal" where the
        connection ends first or the answer is not one."""
        import asyncio

        self.asked += 1
        request = {"jsonrpc": JSONRPC, "id": self.asked, "method": method, "params": dict(params)}
        self.writer.write(json.dumps(request).encode() + b"\n")
        try:
            await self.writer.drain()
            answer = json.loads(await self.reader.readuntil(b"\n"))
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            raise Refused("internal") from None
        if not isinstance(answer, dict) or answer.get("id") != self.asked:
            raise Refused("internal")
        result, error = answer.get("result"), answer.get("error")
        if isinstance(result, dict):
            return result
        data = error.get("data") if isinstance(error, dict) else None
        code = data.get("code") if isinstance(data, dict) else None
        raise Refused(code if isinstance(code, str) else "internal")

    async def aclose(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except OSError:
            return
