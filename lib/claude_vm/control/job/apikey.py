"""The kind names.CHECK_API_KEY: an Anthropic API key, taken once as the job's input, asked of the Messages API once
(its token count, which costs nothing), and its answer said in one event, accepted, refused or unchecked, never the
key: the job's arguments hold none, its events strike it (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import jobs
from claude_vm.control.service.api import Refused as Answered

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context
    from claude_vm.secret import Secret
    from claude_vm.vendors.transport import Transport

API: Final = "https://api.anthropic.com"
PATH: Final = "v1/messages/count_tokens"
VERSION: Final = "2023-06-01"
MODEL: Final = "claude-opus-5-5"
USER_AGENT: Final = "agent-warehouse"
TARGET: Final = "controller"
INPUT: Final = "key"
EVENT: Final = "apikey"
STAGE: Final = "check"
NONE: Final = "input.none"
WAIT: Final = 10.0
STEP: Final = 0.1
DEADLINE: Final = 30.0
MOST: Final = 1 << 16
OK: Final = 200
REFUSING: Final = frozenset({401, 403})
ACCEPTED: Final = "accepted"
REFUSED: Final = "refused"
UNCHECKED: Final = "unchecked"
VERDICTS: Final = (ACCEPTED, REFUSED, UNCHECKED)
TYPE: Final = re.compile(r"[a-z_]{1,64}")
TOOK: Final = "The Anthropic API took the key."
REFUSED_SAID: Final = (
    "The Anthropic API refused the key ({why}), so it was not kept: check it in the Console and paste it again."
)
UNCHECKED_SAID: Final = (
    "The key could not be checked ({why}), so it was not kept: paste it again once the Anthropic API is reached."
)
UNHANDED: Final = "no key was handed to the check"
PLAN: Final = jobs.Plan(lambda arguments: {}, lambda arguments: [STAGE])

Opened = Callable[[], "Transport"]


def opened() -> Transport:
    """The Messages API's transport, verified against the computer's certificates, through the environment's proxy."""
    from claude_vm.vendors import proxy, trust
    from claude_vm.vendors.transport import Transport

    chosen = proxy.choose(proxy.ENVIRONMENT, os.environ, API)
    return Transport(API, context=trust.context(), user_agent=USER_AGENT, most=MOST, proxy=chosen)


def said(status: int, body: bytes) -> tuple[str, str]:
    """The verdict on an answer of status and body, and its sentence; the API's own words never said, only its
    error's type where it is one of TYPE's form."""
    if status == OK:
        return ACCEPTED, TOOK
    try:
        error = json.loads(body).get("error")
        kind = error.get("type") if isinstance(error, Mapping) else None
    except (ValueError, AttributeError):
        kind = None
    why = f"{status} {kind}" if isinstance(kind, str) and TYPE.fullmatch(kind) else str(status)
    if status in REFUSING:
        return REFUSED, REFUSED_SAID.format(why=why)
    return UNCHECKED, UNCHECKED_SAID.format(why=why)


def asked(opening: Opened, key: Secret) -> tuple[str, str]:
    """The verdict on key, asked once of the API on the transport opening makes; a transport not made, or failing, is
    unchecked, said by its kind."""
    from claude_vm.vendors.transport import TransportError

    body = {"model": MODEL, "messages": [{"role": "user", "content": "ping"}]}
    headers = {"x-api-key": key, "anthropic-version": VERSION, "accept": "application/json"}
    try:
        transport = opening()
    except Exception as error:
        return UNCHECKED, UNCHECKED_SAID.format(why=type(error).__name__)
    try:
        with transport:
            answer = transport.request("POST", PATH, headers=headers, json=body, deadline=DEADLINE)
    except TransportError as error:
        return UNCHECKED, UNCHECKED_SAID.format(why=type(error).__name__)
    return said(answer.status, answer.body)


@dataclass(frozen=True)
class Check:
    """The kind's work: the transport the API is asked on, and how long, in seconds, the job waits for its key, looking
    again each step."""

    transport: Opened = opened
    wait: float = WAIT
    step: float = STEP

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        key = await self.taken(ctx)
        if key is None:
            verdict, sentence = UNCHECKED, UNCHECKED_SAID.format(why=UNHANDED)
        else:
            verdict, sentence = await asyncio.to_thread(asked, self.transport, key)
        ctx.emit(EVENT, None, sentence, verdict=verdict)
        return "succeeded" if verdict == ACCEPTED else "failed"

    async def taken(self, ctx: Context) -> Secret | None:
        """The key put for this job, taken once; None where none is put within wait or a stop is asked first."""
        import asyncio

        until = time.monotonic() + self.wait
        while not ctx.stopping.is_set():
            try:
                return await ctx.take(INPUT)
            except Answered as error:
                if error.code != NONE or time.monotonic() >= until:
                    return None
            await asyncio.sleep(self.step)
        return None


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller."""
    return (names.CHECK_API_KEY, TARGET) if method == names.CHECK_API_KEY else None


work: Final = Check()
