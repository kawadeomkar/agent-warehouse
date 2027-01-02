"""The status read job, names.READ_STATUS (cards L14, L14a, L46b, L46j, L66): granted its hosts' audit tokens, facts
and password's keyed digest, the probe key and the hop's key, in an ssh-agent that is its own child; each host read by
a child (cli/status_given.py) given those, its control folder, the hop's public key and the VMs' host keys, killed by
its session at the deadline, its document or unread line written by atomic replace and said by an event; and the
service's side: its row, its operation, status's own (SHOWN, L21b) and the page's ask for a read now (REFRESH)."""

from __future__ import annotations

import dataclasses
import json
import os
import re
import signal
import stat
import sys
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.job import units
from claude_vm.control.keys import store
from claude_vm.control.service import api, jobs
from claude_vm.fleet import overrides, secrets
from claude_vm.schema import patterns
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio
    import sqlite3

    from claude_vm.control.job.main import Context
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.store import Store
    from claude_vm.secret import Secret

    Asked = tuple[Secret, dict[str, object]] | api.Refused

ROW: Final = names.READ_STATUS
PERIOD: Final = 900
WATCHED: Final = 60
RESOURCE: Final = "status"
TARGET: Final = "status"
STAGES: Final = ("read",)
LISTED: Final = overrides.ADOPTED
DEADLINE: Final = 120.0
DEADLINE_MOST: Final = 600.0
AGENT: Final = "agent"
SSH_AGENT: Final = "ssh-agent"
SSH_ADD: Final = "ssh-add"
LISTEN_STEP: Final = 0.02
LISTEN_MOST: Final = 5.0
LANDED: Final = "status.landed"
NOT_LANDED: Final = "status.unread"
UNKEYED: Final = "status.unkeyed"
FORMAT: Final = 1
SETTINGS: Final = "settings"
SETTINGS_MOST: Final = 1 << 22
DOCUMENT: Final = re.compile(r"status-([a-z0-9][a-z0-9-]{0,30})\.json")
DOCUMENT_MOST: Final = 1 << 24
REFUSED: Final = "refused"
COMMAND: Final = "command"
REFUSED_MOST: Final = 400
JOB_CONTROL: Final = "control"
SHELL: Final = units.SHELL
JOB_CONTROL_REFUSED: Final = "control_refused"
JOB_HOP_KEY: Final = "hop_key"
JOB_HOPS: Final = "hops"
HOST_KEYS: Final = "host_keys"
HELD: Final = "held"
KNOWN: Final = "known"
JOB_KNOWN: Final = "job_known_hosts"
JOB_OWN: Final = "own_keys"
OWN: Final = "own"
KNOWN_FILE: Final = "known-{host}"
KEYED: Final = "keyed"
VALUES: Final = "values"
UNWORKED: Final = "unworked"
UNGIVEN: Final = "not read: the key holder refused the read what it reads this host with ({code})"
UNKEYED_SAID: Final = "no machine's authorized keys read: the key holder gave no fleet key's line to count ({code})"
UNFACTED: Final = (
    "not read: no host's read was handed the host keys the controller's key holder files, which each listed machine's"
    " key is checked in"
)
OPTS: Final = "opts"
HOP_PUBLIC: Final = "hop.pub"
HOPS: Final = "hops"
HOP_LABEL: Final = "hop-{}"
UNREAD: Final = "unread"
PROXMOX: Final = "proxmox"
CHILD: Final = (sys.executable, "-I", "-m", "claude_vm.cli.status_given")
PLAN: Final = jobs.Plan(
    lambda _given: {RESOURCE: jobs.Mode.EXCLUSIVE}, lambda _given: STAGES, reached=lambda asked: reached(asked)
)
SHOWN: Final = "status"
LOOKBACK: Final = 8
SHOWN_MOST: Final = 1 << 19
ANSWER_MOST: Final = 1 << 20
UNSET: Final = "status.set"
SHOWN_REFUSALS: Final[Mapping[str, api.Error]] = {
    UNSET: api.Error(api.LIVE, "status at a controller is its read job's documents, which a run's --set never changes"),
}
UNSENT: Final = "not sent: its document is past the {most} bytes the controller's answer holds for a host"
REFRESH: Final = "status.refresh"
RECENT: Final = 60
JOB_ID: Final = "job_id"
UNSCHEDULED: Final = "status.unscheduled"
REFRESH_REFUSALS: Final[Mapping[str, api.Error]] = {
    UNSCHEDULED: api.Error(api.LIVE, "no status read is scheduled yet: the controller puts one once it holds a fleet"),
}
FULL: Final = (
    "not sent: the controller's answer holds {most} bytes for every host, and the hosts before this one took them"
)

Fresh = Callable[[], Awaitable[Mapping[str, Mapping[str, object]]]]
Read = tuple[str, int, frozenset[str]]
OVER: Final[dict[str, Any]] = {}


class Refused(Exception):
    """A read job's arguments that are not what it takes, in one sentence."""


def document(host: str) -> str:
    """The name of host's document in a read job's folder."""
    return f"status-{host}.json"


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a job of method is opened (starter.Units' grants): a read job's kind, whatever its arguments."""
    return (names.READ_STATUS, TARGET) if method == names.READ_STATUS else None


def reached(asked: Mapping[str, object]) -> tuple[str, ...]:
    """The hosts a read's grant is opened with (Allowed.hosted, card L46j), by name, of its inputs' SETTINGS: the key
    holder gives it a host's own secret and facts for those alone; none where its arguments are not a read's."""
    given = asked.get("arguments")
    try:
        hosts, _ = _hosts(given if isinstance(given, Mapping) else {})
    except Refused:
        return ()
    return tuple(sorted(host for host in hosts if host != LISTED))


def arguments(hosts: Mapping[str, Mapping[str, object]], deadline: float = DEADLINE) -> dict[str, str]:
    """A read job's arguments: SETTINGS, one JSON text of each host's settings (cli/status_given.py's settings), by the
    host, and its deadline, the one argument its operation takes of its own."""
    said = {"hosts": {host: dict(given) for host, given in hosts.items()}, "deadline": deadline}
    return {SETTINGS: json.dumps(said, sort_keys=True, separators=(",", ":"), allow_nan=False)}


def operation(made: jobs.Jobs, fresh: Fresh, deadline: float = DEADLINE) -> api.Operation:
    """names.READ_STATUS as the service serves it: made's job-starting operation under PLAN, each read it starts, the
    scheduler's row's or an asker's, given SETTINGS of each host's settings as fresh works them out at that ask, never
    a row's or an asker's."""
    served = made.operation(names.READ_STATUS, None, PLAN)

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        if given.get(jobs.VALIDATE_ONLY) is True:
            return await served.handler(given, caller)
        return await served.handler({**given, **arguments(await fresh(), deadline)}, caller)

    return dataclasses.replace(served, handler=asked)


def _hosts(given: Mapping[str, object]) -> tuple[dict[str, Mapping[str, Any]], float]:
    text = given.get(SETTINGS)
    try:
        said = json.loads(text) if isinstance(text, str) and len(text) <= SETTINGS_MOST else None
    except (ValueError, RecursionError):
        said = None
    if not isinstance(said, dict):
        raise Refused("A read job is given its settings as one JSON object.")
    hosts, deadline = said.get("hosts"), said.get("deadline", DEADLINE)
    if not isinstance(hosts, dict) or not hosts:
        raise Refused("A read job is given each host's settings.")
    for host, settings in hosts.items():
        if not (host == LISTED or patterns.full("current_host", host)) or not isinstance(settings, dict):
            raise Refused("A read job's host is a host's name, its settings an object.")
    if isinstance(deadline, bool) or not isinstance(deadline, (int, float)) or not 0 < deadline <= DEADLINE_MOST:
        raise Refused(f"A read job's deadline is a number of seconds, {DEADLINE_MOST:g} at most.")
    return hosts, float(deadline)


async def _listening(path: str, agent: asyncio.subprocess.Process) -> None:
    import asyncio

    for _ in range(int(LISTEN_MOST / LISTEN_STEP)):
        if os.path.exists(path):
            return
        if agent.returncode is not None:
            break
        await asyncio.sleep(LISTEN_STEP)
    raise Refused("The read job's ssh-agent did not listen.")


def _killed(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            return


async def _ended(process: asyncio.subprocess.Process) -> None:
    _killed(process)
    await process.wait()


def unread(text: str, command: str = "") -> dict[str, object]:
    """A host's report in status --json's shape where it was not read: its one unread line about its Proxmox host, as
    status says one whose API did not answer, with command, the one that reads it instead where there is one."""
    item = {"level": UNREAD, "vm": PROXMOX, "source": "status", "subject": PROXMOX, "text": text, "command": command}
    counts = {"unread": 1, "problem": 0, "todo": 0}
    return {"exit": 2, "proxmox": {UNREAD: text}, "vms": [], "attention": [item], "counts": counts}


def _control(ctx: Context, settings: Mapping[str, Any]) -> dict[str, str]:
    """What the child is given for its host's hop, where its settings hold one: the job's control folder
    (Context.control, made the job's alone), or why it has none."""
    from claude_vm.control.job import main

    hop = settings.get("hop")
    if not isinstance(hop, Mapping) or not hop:
        return {}
    try:
        path = ctx.control(str(hop.get("user") or ""), int(hop.get("port") or units.SSH_PORT))
    except (main.Refused, TypeError, ValueError) as error:
        return {JOB_CONTROL: "", JOB_CONTROL_REFUSED: one_line(str(error), REFUSED_MOST)}
    return {JOB_CONTROL: os.path.dirname(path)}


def _hop(settings: Mapping[str, Any]) -> Mapping[str, Any] | None:
    hop = settings.get("hop")
    return hop if isinstance(hop, Mapping) and hop else None


def takes_hop(settings: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """settings' hop, where its host's VMs are reached through it (vm_ssh_route host or auto) and the read reads them,
    as status_given.own_hop judges it; else None."""
    from claude_vm.status import model

    opts, fleet = settings.get(OPTS), settings.get("fleet")
    only = str(opts.get("only") or "") if isinstance(opts, Mapping) else ""
    route = str(fleet.get("route") or "auto") if isinstance(fleet, Mapping) else "auto"
    try:
        reads = model.status_needs_ssh(model.status_sections(only or None))
    except ValueError:
        return None
    return _hop(settings) if route != "direct" and reads else None


def hop_keys(hosts: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    """Each hop's host keys, "<type> <base64>", that hosts' settings carry (HOST_KEYS, the fleet's folder's, card L46d),
    by the name ssh looks the hop up by, each a key's form: the hosts the hop's key is held to in the job's agent
    (hop_words), and what the job's file of them files under each name; never a file of a home's."""
    from claude_vm.ssh import hostkeys

    found: dict[str, list[str]] = {}
    for settings in hosts.values():
        hop = takes_hop(settings)
        lines = hop.get(HOST_KEYS) if hop is not None else None
        if hop is None or not isinstance(lines, list):
            continue
        address, port = str(hop.get("host") or ""), hop.get("port")
        name = address if port in (None, "", units.SSH_PORT, str(units.SSH_PORT)) else f"[{address}]:{port}"
        data = "".join(f"{name} {line}\n" for line in lines if isinstance(line, str) and line.isprintable())
        held = [key.text for key in hostkeys.keys_in(data.encode(), name)]
        found[name] = [*found.get(name, []), *(key for key in held if key not in found.get(name, []))]
    return {name: keys for name, keys in found.items() if keys}


def hop_words(count: int, known_hosts: str) -> list[str]:
    """ssh-add's words for the hop's key on its standard input, held to the count hosts known_hosts files, each under
    HOP_LABEL: the agent signs with it at those hosts alone, never at a VM."""
    return ["-q", *(word for n in range(count) for word in ("-h", HOP_LABEL.format(n))), "-H", known_hosts, "-"]


def _unread(ctx: Context, host: str, why: str, command: str = "") -> bool:
    body = {"format": FORMAT, "host": host, "read_at": None, "report": unread(why, command)}
    ctx.write(document(host), json.dumps(body, sort_keys=True))
    ctx.emit(NOT_LANDED, None, why, host=host, document=document(host), command=command)
    return False


async def _read(
    ctx: Context,
    child: Sequence[str],
    host: str,
    settings: Mapping[str, Any],
    token: str | None,
    deadline: float,
    hop_key: str = "",
    handed: Mapping[str, object] | None = None,
) -> bool:
    import asyncio

    said = {**settings, **({"token": token} if token is not None else {}), **_control(ctx, settings), **(handed or {})}
    hop = takes_hop(settings)
    said |= {JOB_HOP_KEY: hop_key, JOB_HOPS: os.path.join(ctx.home, HOPS)} if hop_key and hop else {}
    env = {**os.environ, "SSH_AUTH_SOCK": ctx.home + "/" + AGENT, "SHELL": SHELL}
    process = await ctx.start(list(child), piped=True, env=env)
    assert process.stdin is not None and process.stdout is not None
    stdin, stdout = process.stdin, process.stdout

    refused: list[tuple[str, str]] = []

    async def lines() -> dict[str, Any] | None:
        stdin.write(json.dumps(said).encode())
        await stdin.drain()
        stdin.close()
        end = None
        while line := await stdout.readline():
            try:
                found = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(found, dict) and isinstance(found.get("end"), dict):
                end = found["end"]
            elif isinstance(found, dict) and isinstance(found.get(REFUSED), str):
                command = found.get(COMMAND)
                named = one_line(command, REFUSED_MOST) if isinstance(command, str) else ""
                refused.append((one_line(found[REFUSED], REFUSED_MOST), named))
        await process.wait()
        return end

    try:
        end = await asyncio.wait_for(lines(), deadline)
    except (TimeoutError, OSError, ValueError, asyncio.LimitOverrunError) as error:
        await _ended(process)
        why = f"it took longer than {deadline:g} s" if isinstance(error, TimeoutError) else type(error).__name__
        return _unread(ctx, host, f"not read: {why}")
    if end is None or not isinstance(end.get("report"), dict):
        if refused:
            return _unread(ctx, host, *refused[-1])
        return _unread(ctx, host, f"not read: its read ended with exit {process.returncode} and no report")
    body = {"format": FORMAT, "host": host, "read_at": end.get("done_at"), "report": end["report"]}
    ctx.write(document(host), json.dumps(body, sort_keys=True))
    ctx.emit(LANDED, None, "", host=host, document=document(host))
    return True


def work(child: Sequence[str] = CHILD) -> Callable[[Context], Coroutine[Any, Any, str]]:
    """The read job's work, each host's read run by child: succeeded where at least one host's read landed, a host not
    read its unread line; failed where none did."""

    async def read(ctx: Context) -> str:
        import asyncio

        hosts, deadline = _hosts(ctx.arguments)
        key = await ctx.secret(store.PROBE_KEY)
        hop = await _hop_key(ctx) if any(takes_hop(settings) for settings in hosts.values()) else None
        asked = {host: await _ask(ctx, host) for host, one in hosts.items() if host != LISTED and UNWORKED not in one}
        socket = os.path.join(ctx.home, AGENT)
        agent = await ctx.start([SSH_AGENT, "-D", "-a", socket])
        try:
            await _listening(socket, agent)
            added = await ctx.start([SSH_ADD, "-q", "-"], piped=True, env={**os.environ, "SSH_AUTH_SOCK": socket})
            await asyncio.wait_for(added.communicate(key.reveal().encode()), LISTEN_MOST)
            if added.returncode != 0:
                raise Refused("The read job's ssh-agent did not take its key.")
            public = "" if hop is None else await _hop_added(ctx, hop, hosts, socket)
            known = _listed_known(asked) if LISTED in hosts else ""
            own = await _own(ctx, hosts, key)
            reads = (
                _one(
                    ctx, child, host, settings, asked.get(host), deadline, public, known if host == LISTED else "", own
                )
                for host, settings in hosts.items()
            )
            landed = await asyncio.gather(*reads)
        finally:
            await _ended(agent)
            if os.path.lexists(socket):
                os.unlink(socket)
        return "succeeded" if any(landed) else "failed"

    return read


async def _ask(ctx: Context, host: str) -> Asked:
    """host's audit token and what its read is handed beside it (_handed), or the key holder's refusal of either, which
    is that host's unread line alone (review 653's L5)."""
    try:
        return await ctx.secret(f"{store.AUDIT_TOKEN}{secrets.AT}{host}"), await _handed(ctx, host)
    except api.Refused as refused:
        return refused


async def _one(
    ctx: Context,
    child: Sequence[str],
    host: str,
    settings: Mapping[str, Any],
    asked: Asked | None,
    deadline: float,
    public: str,
    known: str | None = "",
    own: Mapping[str, str] | None = None,
) -> bool:
    if isinstance(asked, api.Refused):
        return _unread(ctx, host, UNGIVEN.format(code=asked.code))
    if known is None:
        return _unread(ctx, host, UNFACTED)
    token, handed = (None, {JOB_KNOWN: known} if known else {}) if asked is None else (asked[0].reveal(), asked[1])
    given: dict[str, object] = {**handed, **({JOB_OWN: own} if own else {})}
    return await _read(ctx, child, host, settings, token, deadline, public, given)


async def _own(ctx: Context, hosts: Mapping[str, Mapping[str, Any]], probe: Secret) -> dict[str, str] | None:
    """The controller's own keys its reads are handed (JOB_OWN), where a host's settings carry the service's mark of a
    record with no entry of it (OWN, status_given._unnamed; live check F8): the probe key's public line and the fleet
    key's, asked of the key holder (key.public), that one left out where it answers none, its code said (UNKEYED);
    None where no host's settings carry the mark."""
    from claude_vm.control.job import main

    if not any(OWN in settings for settings in hosts.values()):
        return None
    reader = store.public(probe)
    try:
        return {"key": await ctx.public(), "reader": reader}
    except (api.Refused, main.Refused) as refused:
        code = refused.code if isinstance(refused, api.Refused) else "unanswered"
        ctx.emit(UNKEYED, None, UNKEYED_SAID.format(code=code), code=code)
    return {"reader": reader}


def _listed_known(asked: Mapping[str, Asked]) -> str | None:
    """The job's file of the host keys the key holder files (KNOWN_FILE), which the listed machines' read checks each
    machine's key in: a host's, which holds every one the fleet key files (status.facts' KNOWN, the listed machines'
    with the VMs'); None where no host's read was handed one, the listed read then UNFACTED (card L46s, review 708)."""
    for one in asked.values():
        if not isinstance(one, api.Refused) and isinstance(found := one[1].get(JOB_KNOWN), str):
            return found
    return None


async def _handed(ctx: Context, host: str) -> dict[str, object]:
    """What host's read is handed beside its settings and token (status_given's handed): what the key holder tells of
    the fleet's secrets (Context.facts), every setting's value for a run against host (Context.values, none where the
    service handed no layer or it cannot be read) with the VMs the controller took (layer.TAKEN), the VMs' password's
    digest keyed as configure keys it where sudo asks for it (Context.keyed), and the job's own file of the host keys
    the key holder files (_known), where it tells them; never the vault."""
    from claude_vm.cli import status_given
    from claude_vm.control import layer
    from claude_vm.control.job import main
    from claude_vm.guest import desired

    facts = dict(await ctx.facts(host))
    said: dict[str, object] = {HELD: facts}
    if KNOWN in facts:
        said[JOB_KNOWN] = _known(ctx, host, facts.pop(KNOWN))
    try:
        values = ctx.values(host)
    except main.Refused:
        return said
    said[VALUES] = {name: [one.value, one.layer] for name, one in values.items()}
    said[status_given.TAKEN] = (ctx.files or {}).get(layer.TAKEN, [])
    if desired.asks(values):
        said[KEYED] = await ctx.keyed(host)
    return said


def _known(ctx: Context, host: str, lines: object) -> str:
    """lines, the key holder's "<identity> <type> <base64>" of each machine it files (status.facts' KNOWN), written to
    the job's own known-hosts file for host's read (KNOWN_FILE), which its child checks every VM's host key in: its
    path (card L66)."""
    held = lines if isinstance(lines, (list, tuple)) else ()
    path = os.path.join(ctx.home, KNOWN_FILE.format(host=host))
    Path(path).write_text("".join(f"{line}\n" for line in held if isinstance(line, str) and line.isprintable()))
    return path


async def _hop_key(ctx: Context) -> Secret | None:
    """The hop's key, or None where the key holder keeps none (a store made before L46b's keys.make) or refuses it:
    each host it would hop then refused in own_hop's one line, never the job."""
    try:
        return await ctx.secret(store.HOP_KEY)
    except api.Refused:
        return None


async def _hop_added(ctx: Context, hop: Secret, hosts: Mapping[str, Mapping[str, Any]], socket: str) -> str:
    """hop, the hop's key, given to the job's agent at socket held to the hosts' hops (hop_keys), where any is kept:
    the path of its public half in the job's folder, which the hop's ssh offers alone. The job's file of the hops' keys
    (HOPS) files each under its label, which the agent holds the key to, and under its hop's name, which ssh checks."""
    import asyncio

    public = os.path.join(ctx.home, HOP_PUBLIC)
    Path(public).write_text(store.public(hop) + "\n")
    named = hop_keys(hosts)
    held = list(dict.fromkeys(text for keys in named.values() for text in keys))
    if not held:
        return public
    known = os.path.join(ctx.home, HOPS)
    labelled = "".join(f"{HOP_LABEL.format(n)} {text}\n" for n, text in enumerate(held))
    Path(known).write_text(labelled + "".join(f"{name} {text}\n" for name, keys in named.items() for text in keys))
    environ = {**os.environ, "SSH_AUTH_SOCK": socket}
    added = await ctx.start([SSH_ADD, *hop_words(len(held), known)], piped=True, env=environ)
    await asyncio.wait_for(added.communicate(hop.reveal().encode()), LISTEN_MOST)
    if added.returncode != 0:
        raise Refused("The read job's ssh-agent did not take the hop's key.")
    return public


async def put(scheduler: Scheduler, now: int, period: int = PERIOD) -> bool:
    """The read job's row, of no arguments (its operation works the settings out at each run), put through the
    scheduler's keep where it is missing or its period changed, due now; else left as it is, its due run kept: whether
    it was put."""
    return await scheduler.keep(ROW, names.READ_STATUS, {}, due_at=now, period=period)


class Documents:
    """The documents a read job wrote, each read whole as it lands: status --json's report of each host, by the host
    (attention.Documents), from the job's folder under folder."""

    def __init__(self, folder: Path | str = names.JOBS_STATE) -> None:
        self.folder = Path(folder)

    async def read(self, job: str) -> Mapping[str, object]:
        import asyncio

        if not patterns.full("job_id", job):
            return {}
        found = await asyncio.to_thread(_bodies, self.folder / job)
        return {host: body["report"] for host, body in found.items()}

    async def shown(self, reads: Sequence[Read], failed: Read | None, now: float) -> dict[str, object]:
        """What SHOWN answers: of reads, the read jobs that succeeded, newest first, each host the newest was asked, its
        newest document of a job asked it that landed a read, else the newest's unread line, with that job and when it
        was read (the report's now, else the job's end); failed, a read that failed since, with its hosts' lines."""
        import asyncio

        return await asyncio.to_thread(self._shown, reads, failed, now)

    def _shown(self, reads: Sequence[Read], failed: Read | None, now: float) -> dict[str, object]:
        hosts: dict[str, dict[str, object]] = {}
        newest = reads[0][2] if reads else frozenset()
        landed: set[str] = set()
        for job, ended, asked in reads:
            for host, body in self._found(job, asked & newest - landed).items():
                read = body.get("read_at") is not None
                if host in hosts and not read:
                    continue
                at = body["report"].get("now")
                when = at if read and isinstance(at, (int, float)) and not isinstance(at, bool) else ended
                hosts[host] = {"read_job": job, "read_at": when, "report": body["report"]}
                landed |= {host} if read else set()
        left = ANSWER_MOST
        hosts, left = _sized(hosts, left)
        said: dict[str, object] | None = None
        if failed is not None:
            job, ended, asked = failed
            lines = {host: {"report": body["report"]} for host, body in self._found(job, asked).items()}
            said = {
                "read_job": job,
                "ended_at": ended,
                "hosts": {h: one["report"] for h, one in _sized(lines, left)[0].items()},
            }
        return {"now": now, "read_job": reads[0][0] if reads else None, "hosts": hosts, "failed": said}

    async def landed(self, reads: Sequence[Read], every: bool = False) -> dict[str, list[dict[str, Any]]]:
        """Of reads, newest first, each host the newest was asked (each host any was asked, where every): its reports,
        whole and newest first, of the jobs asked it that landed a read, the newest alone unless every; a host none of
        them landed left out."""
        import asyncio

        return await asyncio.to_thread(self._landed, reads, every)

    def _landed(self, reads: Sequence[Read], every: bool) -> dict[str, list[dict[str, Any]]]:
        newest = reads[0][2] if reads else frozenset()
        found: dict[str, list[dict[str, Any]]] = {}
        for job, _, asked in reads:
            wanted = asked if every else asked & newest - set(found)
            if not wanted or not patterns.full("job_id", job):
                continue
            for host, body in _bodies(self.folder / job, wanted).items():
                if body.get("read_at") is not None:
                    found.setdefault(host, []).append(body["report"])
        return found

    def _found(self, job: str, wanted: frozenset[str] | set[str]) -> dict[str, dict[str, Any]]:
        if not patterns.full("job_id", job) or not wanted:
            return {}
        return _bodies(self.folder / job, wanted, SHOWN_MOST)


def _sized(hosts: dict[str, dict[str, Any]], left: int) -> tuple[dict[str, dict[str, Any]], int]:
    """hosts, each report past SHOWN_MOST bytes, or past left of the answer's bytes, given as its unread line; and
    what is left."""
    for host in sorted(hosts):
        size = len(json.dumps(hosts[host]["report"], separators=(",", ":")))
        if size > min(SHOWN_MOST, left):
            said = UNSENT.format(most=SHOWN_MOST) if size > SHOWN_MOST else FULL.format(most=ANSWER_MOST)
            hosts[host] = {**hosts[host], "report": unread(said)}
            continue
        left -= size
    return hosts, left


def shown(opened: Store, documents: Documents, clock: Callable[[], float] = time.time) -> api.Operation:
    """SHOWN, the operation of the verb status at a controller: Documents.shown of the LOOKBACK newest read jobs that
    succeeded, read as they stand at the ask, starting no read and writing nothing; a --set refused UNSET."""

    async def answer(given: Mapping[str, object], caller: api.Caller) -> object:
        if given.get("set"):
            raise api.Refused(UNSET)
        reads, failed = await opened.read(_reads)
        return await documents.shown(reads, failed, clock())

    return api.Operation(SHOWN, "status", answer, SHOWN_REFUSALS)


def refresh(opened: Store, scheduler: Scheduler) -> api.Operation:
    """REFRESH, the page's ask for a read now: running with the open read's job, recent with the newest read's where it
    ended, whatever its end, under RECENT seconds ago by the scheduler's clock, else ROW made due through Scheduler.due
    where no start of it is open, starting nothing itself; UNSCHEDULED where the schedules hold no ROW."""

    async def answer(given: Mapping[str, object], caller: api.Caller) -> object:
        now = scheduler.clock()
        running, newest, scheduled = await opened.read(_refreshing)
        if running is not None:
            return {"state": "running", JOB_ID: running}
        if newest is not None and now - newest[1] < RECENT:
            return {"state": "recent", JOB_ID: newest[0]}
        if not scheduled:
            raise api.Refused(UNSCHEDULED)
        await scheduler.due(ROW, now, idle=True)
        return {"state": "due"}

    return api.Operation(REFRESH, None, answer, REFRESH_REFUSALS)


def _refreshing(connection: sqlite3.Connection) -> tuple[str | None, tuple[str, int] | None, bool]:
    """The open read job, the newest that ended, whatever its end, with its end, and whether the schedules hold ROW."""
    from claude_vm.control.service import schedule

    states = ", ".join("?" * len(jobs.OPEN))
    query = f"SELECT id FROM jobs WHERE kind = ? AND state IN ({states}) ORDER BY created_at DESC, id DESC LIMIT 1"
    running = connection.execute(query, (names.READ_STATUS, *jobs.OPEN)).fetchone()
    ended = "SELECT id, ended_at FROM jobs WHERE kind = ? AND ended_at IS NOT NULL ORDER BY ended_at DESC, id DESC"
    newest = connection.execute(f"{ended} LIMIT 1", (names.READ_STATUS,)).fetchone()
    return (
        None if running is None else str(running[0]),
        None if newest is None else (str(newest[0]), int(newest[1])),
        ROW in schedule.named(connection),
    )


def reads(connection: sqlite3.Connection) -> list[Read]:
    """The LOOKBACK read jobs that succeeded last, newest first, each with its hosts."""
    return _reads(connection)[0]


def _reads(connection: sqlite3.Connection) -> tuple[list[Read], Read | None]:
    """The LOOKBACK read jobs that succeeded last, and the one that failed last after them, each with its hosts."""
    from claude_vm.control.service import attention

    reads = [(job, ended, _asked(said)) for job, ended, said in attention.read_jobs(connection, most=LOOKBACK)]
    failed = attention.read_jobs(connection, "failed", 1, reads[0][1] if reads else None)
    return reads, None if not failed else (failed[0][0], failed[0][1], _asked(failed[0][2]))


def _asked(arguments: str) -> frozenset[str]:
    """The hosts a read job's arguments gave it; none where they are not a read's."""
    try:
        given = json.loads(arguments)
        said = json.loads(given[SETTINGS]) if isinstance(given, dict) and isinstance(given.get(SETTINGS), str) else {}
    except (ValueError, RecursionError):
        return frozenset()
    hosts = said.get("hosts") if isinstance(said, dict) else None
    return frozenset(host for host in hosts if isinstance(host, str)) if isinstance(hosts, dict) else frozenset()


def _bodies(
    folder: Path, wanted: frozenset[str] | set[str] | None = None, most: int = DOCUMENT_MOST
) -> dict[str, dict[str, Any]]:
    """Each whole document in folder that names its own host, by the host, of wanted's hosts where it is given; one
    past most bytes, where most is less than DOCUMENT_MOST, the host's unread line, read where it landed."""
    try:
        listed = sorted(os.listdir(folder))
    except OSError:
        return {}
    found: dict[str, dict[str, Any]] = {}
    for name in listed:
        named = DOCUMENT.fullmatch(name)
        if not named or wanted is not None and named.group(1) not in wanted:
            continue
        said = _document(folder / name, most)
        if said is OVER and most < DOCUMENT_MOST:
            found[named.group(1)] = {"host": named.group(1), "read_at": {}, "report": unread(UNSENT.format(most=most))}
        elif said is not None and said.get("host") == named.group(1):
            found[named.group(1)] = said
    return found


def _document(path: Path, most: int = DOCUMENT_MOST) -> dict[str, Any] | None:
    from claude_vm.status.reach import loads

    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    with os.fdopen(handle, "rb") as stream:
        held = os.fstat(handle)
        if not stat.S_ISREG(held.st_mode):
            return None
        if held.st_size > most:
            return OVER
        said = stream.read(most + 1)
    try:
        found = loads(said) if len(said) <= most else OVER
    except (ValueError, RecursionError):
        return None
    if found is OVER:
        return OVER
    if not isinstance(found, dict) or found.get("format") != FORMAT or not isinstance(found.get("report"), dict):
        return None
    return found
