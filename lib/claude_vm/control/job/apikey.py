"""The kind names.CHECK_API_KEY: an Anthropic API key, taken once as the job's input, asked of the API once (its list
of models, which costs nothing and names none), and its answer said in one event, accepted, refused or unchecked, never
the key: the job's arguments hold none, its events strike it (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping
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
PATH: Final = "v1/models?limit=1"
VERSION: Final = "2023-06-01"
USER_AGENT: Final = "agent-warehouse"
TARGET: Final = "controller"
INPUT: Final = "key"
EVENT: Final = "apikey"
STAGE: Final = "check"
NONE: Final = "input.none"
WAIT: Final = 10.0
STEP: Final = 0.1
LONGEST: Final = 1.0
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

Opened = Callable[[Mapping[str, object]], "Transport"]
Settings = Callable[["Context"], Awaitable[Mapping[str, object]]]


async def unread(ctx: Context) -> Mapping[str, object]:
    """No settings read, so the environment's proxy and the computer's certificates: what the job's table is given
    until the fleet's settings reach a job (the wiring's)."""
    return {}


def opened(settings: Mapping[str, object], env: Mapping[str, str] | None = None) -> Transport:
    """The API's transport for settings, as a mint opens GitHub's (github_app.api): through the proxy network_proxy
    chooses from env (the process's where None), verified against the certificates and tls_ca_file's file."""
    from claude_vm.vendors import proxy, trust
    from claude_vm.vendors.transport import Transport

    tls_ca_file = settings.get("tls_ca_file") or None
    chosen = proxy.choose(
        str(settings.get("network_proxy") or proxy.ENVIRONMENT), os.environ if env is None else env, API
    )
    context = trust.context(str(tls_ca_file) if tls_ca_file else None)
    return Transport(API, context=context, user_agent=USER_AGENT, most=MOST, proxy=chosen)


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


def asked(opening: Opened, settings: Mapping[str, object], key: Secret) -> tuple[str, str]:
    """The verdict on key, asked once of the API on the transport opening makes for settings; a transport not made, or
    failing, is unchecked, said by its kind."""
    from claude_vm.vendors.transport import TransportError

    headers = {"x-api-key": key, "anthropic-version": VERSION, "accept": "application/json"}
    try:
        transport = opening(settings)
    except Exception as error:
        return UNCHECKED, UNCHECKED_SAID.format(why=type(error).__name__)
    try:
        with transport:
            answer = transport.request("GET", PATH, headers=headers, deadline=DEADLINE)
    except TransportError as error:
        return UNCHECKED, UNCHECKED_SAID.format(why=type(error).__name__)
    return said(answer.status, answer.body)


@dataclass(frozen=True)
class Check:
    """The kind's work: the fleet's settings the API's transport is opened for, that transport, and how long, in
    seconds, the job waits for its key, looking again after step, then twice as long each time, up to LONGEST."""

    settings: Settings = unread
    transport: Opened = opened
    wait: float = WAIT
    step: float = STEP

    async def __call__(self, ctx: Context) -> str:
        key = await self.taken(ctx)
        if key is None:
            verdict, sentence = UNCHECKED, UNCHECKED_SAID.format(why=UNHANDED)
        else:
            verdict, sentence = await self.checked(ctx, key)
        ctx.emit(EVENT, None, sentence, verdict=verdict)
        return "succeeded" if verdict == ACCEPTED else "failed"

    async def checked(self, ctx: Context, key: Secret) -> tuple[str, str]:
        """The verdict on key, asked on the transport for the fleet's settings; settings not read are unchecked."""
        import asyncio

        try:
            settings = await self.settings(ctx)
        except Exception as error:
            return UNCHECKED, UNCHECKED_SAID.format(why=type(error).__name__)
        return await asyncio.to_thread(asked, self.transport, settings, key)

    async def taken(self, ctx: Context) -> Secret | None:
        """The key put for this job, taken once; None where none is put within wait or a stop is asked first."""
        return await taken(ctx, INPUT, self.wait, self.step)


async def taken(ctx: Context, name: str, wait: float, step: float) -> Secret | None:
    """The input name put for ctx's job, taken once; None where none is put within wait seconds, a last look at its
    end included, or a stop is asked first. Looked for again after step, then twice as long each time, up to LONGEST."""
    import asyncio

    until = time.monotonic() + wait
    while not ctx.stopping.is_set():
        try:
            return await ctx.take(name)
        except Answered as error:
            left = until - time.monotonic()
            if error.code != NONE or left <= 0:
                return None
        await asyncio.sleep(min(step, left))
        step = min(step * 2, LONGEST)
    return None


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant the job is opened with (starter.Grants): its kind, for the controller."""
    return (names.CHECK_API_KEY, TARGET) if method == names.CHECK_API_KEY else None


work: Final = Check()
