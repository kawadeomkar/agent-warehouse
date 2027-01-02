"""The agents' server's tools that change something, over the program: each run aw <verb> --detach followed by its
job, destroy, release and settings_set once a person's dialog or page answers, and jobs, job and cancel (§16.3).

Imports nothing of engine/, pve/ or fleet/; the MCP SDK, asyncio and subprocess inside the functions that serve.
"""

import contextlib
import json
import os
import re
import signal
import threading
import time
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, TypeGuard

from claude_vm.cli import mcp_backend
from claude_vm.cli.started import held as folder_held
from claude_vm.mcp import cancels
from claude_vm.mcp.results import ERROR_ROOM, LIMIT, WARNINGS, capped, error_result, text_result
from claude_vm.runs import job as jobs
from claude_vm.schema import printer, switches
from claude_vm.schema.patterns import full
from claude_vm.schema.words import PLACEHOLDER, VERBS, Line
from claude_vm.text import visible_text, without_account

if TYPE_CHECKING:
    from mcp.server.mcpserver.tools.base import Tool

JOBS = "jobs"
SERVER = "AGENT_WAREHOUSE_MCP_SERVER"
CODE = "AGENT_WAREHOUSE_MCP_CODE"
FOLDER = "AGENT_WAREHOUSE_MCP_FOLDER"
SOURCE_TOOLS = ("deploy", "code")
RUNNING = ("running", "cancelling")
SUCCEEDED = "succeeded"
POLL = 0.5
HEARTBEAT = 60
PROGRESS_CHARACTERS = 200
RELEASE = "release.json"
MOST = 1 << 20
STARTING = 600
CANCEL_FOLLOWED = 45
RUN_TOOLS = ("deploy", "login", "code", "install", "init")
GATED_TOOLS = ("install", "init", "destroy", "release", "settings_set")
BUSY = "A run whose machines another run holds is refused at once, naming that run, which jobs lists."
# §16.3
ANOTHER_SERVER = "by another agents' server, or by this one before it restarted"
FOREIGN = (
    "This server did not start this run, so it was not handed the code: only the agents' server that started a run is."
    " The wait ends when the code expires; the user ends the run sooner at a terminal, {cancel}, and a login once it"
    " has ended gives a fresh code."
)
CAP = "agents_vm_cap"
CAP_LINE = Line("settings", {"name": CAP, "value": PLACEHOLDER})
DESCRIBED = {
    "deploy": "Minutes, longer with a template build. Say first that pages will open in the user's browser to "
    "approve. Name every VM to create: there is no default VM here. A VM for a repository X: status first, and if a "
    "VM's work lists X, code(name, project=X) alone; else name the VM after X (lowercase, - for _, no dots), "
    "deploy(names=[name], repos=X, project=X) so that it clones X alone and opens it. Size a new VM with cores, "
    "memory and disk in place of the settings - read status(only='capacity') first - and never ask for one the node "
    "lacks; a VM that exists is never resized. With more than one host, a deploy that may create a VM names one. "
    f"Past {CAP} VMs on a host that agents' runs made, a deploy that would create one more is refused. With project, "
    "a deploy or code also carries the repository of this session's own folder to the VM's checkout of it - its "
    "branches and changes not committed, never its ignored files - never over work made on the VM. set switches "
    f"settings off for this run with no dialog, each only name=false of: {', '.join(switches.NAMES)}; or vpn=none, "
    "only for a VM the run creates, which then never joins the user's tailnet and is reached on the LAN; "
    "a VM a run of yours made keeps them for its later runs, and any other VM, the user's, holds them for this run "
    "alone, its Remote Control left as it is whatever set says. For a VM with none of the user's Claude state, no "
    "sign-in and no editor, deploy with set=['deploy_sign_in=false', 'deploy_code=false', "
    f"'claude_sessions_sync=false', ...] rather than code. {BUSY}",
    "login": f"Say first that pages will open in the user's browser to approve. {BUSY}",
    "code": "With project or session it carries this session's repository there first (deploy says how); set "
    "switches deploy's list off, never vpn, for this run alone, with no dialog: only deploy makes a VM keep them. To "
    "move this conversation there: session = the ID `echo $CLAUDE_CODE_SESSION_ID` prints in Bash, then stop working "
    f"here, where it would diverge; its work need not be pushed where its repository is carried. {BUSY}",
    "install": BUSY,
    "init": "With the values given, asking nothing, and never a secret: the vault, the token's secret and the "
    f"Tailscale key stay the user's, at a terminal. {BUSY}",
    "destroy": "The user confirms twice: Claude Code's prompt, then a dialog showing what each VM holds, where they "
    f"type its code and the names; never type it for them. {BUSY}",
    "release": "Only a machine machines.yml lists, never a VM: a VM is deleted by destroy. The user confirms twice, as "
    "for destroy: Claude Code's prompt, then a dialog saying what the release ends, where they type its code and the "
    "machine's name; never type it for them. A machine whose marker names another fleet or a controller, or cannot "
    f"be read, is refused: only the user releases it, at a terminal. {BUSY}",
    "settings_set": "Only the VMs' size, the editor, which repositories are cloned, a run's switches and the VMs' "
    "tools; the user confirms twice, as for destroy. Anything else is the user's, at a terminal.",
    "jobs": "",
    "job": "",
    "cancel": "Only a run this server started: it ends as Ctrl-C ends it at a terminal.",
}
APPROVAL_READ = (
    "the user approves it on the page its link opens or refuses it, and approval_read reads it, then its job's ID"
)
# §16.11
DEVICE_DESCRIBED = {
    "destroy": "The user confirms in Claude Code's prompt; the controller then answers with an approval, which the "
    f"user gives on its page by typing the VMs' names, with their passkey: tell them; {APPROVAL_READ}. {BUSY}",
    "release": "Not asked of the fleet's controller: the user releases a machine at a terminal.",
    "settings_set": "Only the VMs' size, the editor, which repositories are cloned, a run's switches and the VMs' "
    f"tools; the user confirms in Claude Code's prompt, then a dialog. A setting the controller lists waits for them: "
    f"{APPROVAL_READ}. Anything else is the user's, at a terminal.",
    "jobs": "This computer's own runs: a job on the fleet's controller is read with logs and log.",
    "job": "This computer's own runs: a job on the fleet's controller is followed with logs and log.",
}
RELEASED = "release is not asked of the fleet's controller: the user releases the machine at a terminal: {line}"


def jobs_dir(server: Any) -> Path:
    """The state folder's jobs, as the registration names the state folder."""
    return Path(server.backend.registered.state) / JOBS


def mine(record: jobs.Record, own: str) -> bool:
    """Whether a job's record says this server, by its own ID, started its run."""
    return record.get("starter") == {"kind": "mcp", "server": own}


def awaited(record: jobs.Record) -> dict[str, object] | None:
    """What the run waits for the person to do, from its record: a wait with a text and no lock's section."""
    waiting = record.get("waiting")
    if isinstance(waiting, dict) and waiting.get("text") and "section" not in waiting:
        return waiting
    return None


def logged(record: jobs.Record, since: int, ended: bool = False) -> tuple[str, int]:
    """The whole lines of the record's text log from byte since, and the byte after them: none where it has no log. A
    line with no newline within MOST is cut there, and where the run has ended its last line is said without one."""
    path = record.get("log")
    if not isinstance(path, str) or not path:
        return "", since
    try:
        with open(path, "rb") as log:
            log.seek(since)
            data = log.read(MOST)
    except OSError:
        return "", since
    cut = data.rfind(b"\n") + 1
    whole = data if ended or (not cut and len(data) >= MOST) else data[:cut]
    text = whole.decode("utf-8", "replace")
    return text if text.endswith("\n") or not text else text + "\n", since + len(whole)


def handed_over(server: Any, job: jobs.Job, waiting: dict[str, object]) -> str:
    """The line with a sign-in's code job's run wrote for waiting on the descriptor this server handed it, where waiting
    says it was handed one: the newest, a run's waits coming one at a time; every line read once, an older one's wait
    over. The descriptor closed once the run has closed its end."""
    descriptor = server.backend.handed.get(job.id)
    said = b""
    while descriptor is not None:
        try:
            chunk = os.read(descriptor, MOST)
        except BlockingIOError:
            break
        if not chunk:
            dropped(server, job.id)
            break
        said += chunk
    lines = [line.strip() for line in said.decode("utf-8", "replace").splitlines() if line.strip()]
    return lines[-1] if lines and waiting.get("handed") is True else ""


def dropped(server: Any, job_id: str) -> None:
    """The descriptor this server handed job_id's run closed, whatever it still holds left unread."""
    descriptor = server.backend.handed.pop(job_id, None)
    if descriptor is not None:
        os.close(descriptor)


def swept(server: Any) -> None:
    """The descriptor this server handed each run that, as its job's state says, runs no more, closed (dropped); one
    whose state cannot be read is kept."""
    for job_id in list(server.backend.handed):
        try:
            job = jobs.find(jobs_dir(server), job_id)
            state = None if job is None else jobs.state(job)
        except OSError:
            continue
        if state not in RUNNING:
            dropped(server, job_id)


def named(record: jobs.Record, key: object) -> str:
    """A machine of the record by the name a person chose, else its key."""
    names = {}
    for field in ("making", "names"):
        kept = record.get(field)
        if isinstance(kept, dict):
            names.update(kept)
    found = names.get(key, key)
    return found if isinstance(found, str) else "a machine"


def deploy_refusal(names: list[str], only: str, check: bool, host: str, unplaced: bool) -> str:
    """Why a deploy goes no further, or "": one that would create a VM names it, and with more than one host where
    no alias places it, its host."""
    if check or only not in ("", "provision"):
        return ""
    if not names:
        made = Line("deploy", {"only": only} if only else {}, host_flag=host)
        return printer.said(
            "deploy creates the VMs named, and none were: name them. The default VM is never implied through this "
            "server: at a terminal, {made} makes it. Without names, only='configure' or 'ssh-config' and check reach "
            "every VM this project created, and only='template' builds the template.",
            {"made": made},
        )
    if unplaced and not host:
        return printer.said(
            "this fleet has more than one Proxmox host, and deploy may create a VM: name the host it goes on, "
            "host='<name>' (hosts lists them). The current host is never implied through this server: at a terminal, "
            "{made} uses it. A VM that exists is found where it is, and needs no host.",
            {"made": Line("deploy", {"names": names}, host_flag="")},
        )
    return ""


def destroy_line(named: list[str], host: str) -> Line:
    """The line that deletes named at a terminal: on host, the one given or placed, and on none where host is ""."""
    return Line("destroy", {"names": named}, host_flag=host)


def release_line(name: str) -> Line:
    """The line that releases name at a terminal, where the person is asked its name."""
    return Line("release", {"name": name}, host_flag="")


def moved(shown: str, where: str) -> str:
    """Why the right code deletes nothing: the run's host, "" where none is named, is not the one the dialog showed."""
    then, now = shown or "none named", where or "none named"
    return f"the Proxmox host changed after the dialog was shown ({then} then, {now} now)"


def setting_line(name: str, reset: bool, host: str) -> Line:
    """The line that sets name at a terminal, or with reset puts its default back: host's, where one was given."""
    asked = {"reset": True} if reset else {"value": PLACEHOLDER}
    return Line("settings", {"name": name, **asked}, host_flag=host)


def taken(names: list[str]) -> list[str]:
    """The VMs' names a deploy given names runs on, as the run takes them (cli/habits.py's names), each once."""
    from claude_vm.cli import habits

    out, _ = habits.names(VERBS["deploy"], {"names": names})
    found = out.get("names")
    return list(dict.fromkeys(found if isinstance(found, list) else []))


def under_way(records: list[jobs.Record], host: str) -> set[str]:
    """The names, exactly as given, that the running deploys agents started on host ("" any host) were asked for (the
    record's inputs) or are making."""
    named: set[str] = set()
    for record in records:
        starter = record.get("starter")
        if record.get("verb") != "deploy" or not isinstance(starter, dict) or starter.get("kind") != "mcp":
            continue
        if host and record.get("host") not in (None, host):
            continue
        made = record.get("making")
        named |= {str(name) for name in (made.values() if isinstance(made, dict) else ())}
        inputs = record.get("inputs")
        asked = inputs.get("names") if isinstance(inputs, dict) else None
        named |= {str(name) for name in (asked if isinstance(asked, list) else ())}
    return named


def cap_refusal(report: object, names: list[str], cap: int, host: str, going: Collection[str] = ()) -> str:
    """Why a deploy that may create names (as taken gives them) goes no further under the cap, or "": report is aw
    status --json --only vms of host, "" the current one, whose marked rows count one by one with going (under_way's:
    each name no row has exactly, once), and each name no row and no run under way has exactly, no name folded to lower
    case. A report with no VMs' list refuses, saying why."""
    where = f"the host {host}" if host else "the current host"
    shown = report if isinstance(report, dict) else {}
    proxmox = shown.get("proxmox")
    unread = proxmox.get("unread") if isinstance(proxmox, dict) else "no report was read"
    rows = shown.get("vms")
    if unread or not isinstance(rows, list):
        return printer.said(
            "deploy may create a VM on {where}, and {status} could not read it to count the VMs agents' runs made "
            "there ({cap}): {why}. Only a deploy that may create a VM on {where} is refused.",
            {
                "where": where,
                "status": Line("status", {"json": True, "only": "vms"}, host_flag=host),
                "cap": CAP,
                "why": unread or "it listed no VMs",
            },
        )
    rows = [row for row in rows if isinstance(row, dict)]
    there = {str(row.get("name")) for row in rows}
    coming = {name for name in going if name not in there}
    made = sum(1 for row in rows if row.get("made_by_agent") is True) + len(coming)
    new = [name for name in names if name not in there and name not in coming]
    if not new or made + len(new) <= cap:
        return ""
    return printer.said(
        "deploy would create {new} on {where}, where agents' runs made {made} of the VMs there now or are making them, "
        "and {cap} is {most}: refused, and nothing was started. A person may raise it at a terminal, {raise_it}, or "
        "destroy one of those VMs; no agent may change it.",
        {"new": ", ".join(new), "where": where, "made": made, "cap": CAP, "most": cap, "raise_it": CAP_LINE},
    )


def current_host(listed: object) -> str:
    """The current host's name in aw host --json's list, "" where it names none."""
    if not isinstance(listed, dict):
        return ""
    found = listed.get("current_host")
    hosts = listed.get("hosts") if isinstance(listed.get("hosts"), list) else []
    named = [row.get("name") for row in hosts if isinstance(row, dict) and row.get("current")]
    return found if isinstance(found, str) and found else named[0] if named and isinstance(named[0], str) else ""


def released(tree: Path) -> bool:
    """Whether tree is an installed release, by fleet/paths.py's kind's rule without its import: its RELEASE, and its
    real path <data>/releases/<tag>, <data> named agent-warehouse, whatever the server's environment names."""
    real = Path(os.path.realpath(tree))
    sits = real.parent.name == "releases" and real.parent.parent.name == "agent-warehouse"
    return sits and (real / RELEASE).is_file()


def branch_refusal(server: Any) -> str:
    """Why a run may not start from the checkout as it is, or "": the branch guard of mcp/server.py's, said with aw;
    none for a release, a clone of its tag, told as fleet/paths.py's kind tells it (§16.4)."""
    from claude_vm.mcp import checkout

    config = server.config
    env = server.env()
    if released(Path(config.checkout)):
        return ""
    at = checkout.head(config, env)
    if not checkout.run_refusal(config, at):
        return ""
    return printer.said(
        "The checkout {checkout} is {at}: these tools run only main, with no tracked change, since the program and "
        "its fleet are that checkout's. Switch it back, or run {mcp} to allow any branch.",
        {"checkout": config.checkout, "at": at.said(), "mcp": Line("mcp", {"any_branch": True})},
    )


def session_folder(tool: str, environ: Mapping[str, str]) -> str:
    """The folder tool's run carries its repository from, named to it in FOLDER: for SOURCE_TOOLS the calling
    session's folder, CLAUDE_PROJECT_DIR, where cli/started.py's held holds it; "" for every other tool and any other
    folder, whose run carries none (§16.3)."""
    folder = environ.get("CLAUDE_PROJECT_DIR", "") if tool in SOURCE_TOOLS else ""
    return folder if folder_held(folder) else ""


def install_refusal(path: str, checkout: Path, python: str) -> str:
    """Why install is refused: python3 on path, found from checkout as the launcher finds it, is a virtualenv's other
    than python's, the one this server runs on, and may be another project's (§16.3); "" otherwise, and for a release,
    whose install syncs its own .venv alone."""
    if released(checkout):
        return ""
    for entry in path.split(os.pathsep):
        found = Path(checkout, entry, "python3")
        if found.is_file() and os.access(found, os.X_OK):
            break
    else:
        return ""
    venv = found.parent.parent
    if not (venv / "pyvenv.cfg").is_file():
        return ""
    with contextlib.suppress(OSError):
        if os.path.samefile(venv, Path(python).parent.parent):
            return ""
    return printer.said(
        "error: python3 on the PATH {mcp} recorded is {venv}'s, a virtualenv other than the one this server runs on,"
        " which may be another project's, so install, which would sync it, is refused: run {install} at a terminal in"
        " {checkout}, or {mcp} again where python3 is this project's or no virtualenv",
        {"mcp": Line("mcp"), "venv": str(venv), "install": Line("install"), "checkout": str(checkout)},
    )


def _child(server: Any, argv: list[str], env: dict[str, str], out: int, *, pass_fds: tuple[int, ...] = ()) -> Any:
    """argv started as one of the server's children: in the checkout, in a session of its own, standard input
    /dev/null, the signals at their defaults, its standard output and error out, and pass_fds, where given, at their
    numbers."""
    import subprocess

    from claude_vm.mcp.server import default_signals

    return subprocess.Popen(
        argv,
        cwd=server.config.checkout,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=out,
        start_new_session=True,
        preexec_fn=default_signals,
        pass_fds=pass_fds,
    )


def _signalled(process: Any, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signum)


def _decoded(process: Any, said: tuple[bytes, bytes]) -> tuple[int, str, str]:
    return process.returncode, said[0].decode(errors="replace"), said[1].decode(errors="replace")


CONTROLLED = re.compile(r"^Job [0-9a-f]{16} runs on the controller ", re.MULTILINE)


class Controlled(Exception):
    """A run asked of a controller, which said its job there (control/client/remote.py's DETACHED, CONTROLLED here)
    and ended 0, a job no folder here holds: what it said, the call's result (L30a)."""

    def __init__(self, out: str, err: str) -> None:
        super().__init__(out)
        self.out = out
        self.err = err

    def result(self, server: Any, tool: str) -> str:
        return told(text_result(f"{server.head()} · {server.backend.said(tool)}", visible_text(self.out)), self.err)


def device(server: Any) -> str:
    """The agent device the server's runs ask a controller as (mcp_serve.py's --device), "" at a computer."""
    return str(getattr(getattr(server.backend, "registered", None), "device", "") or "")


def unconfirmed(argv: list[str]) -> list[str]:
    """argv without its --confirm and the names it carries: an agent device's destroy, whose names a person types on
    the approval's page."""
    at = argv.index("--confirm")
    return [*argv[:at], *argv[at + 2 :]]


def _said_job(server: Any, rc: int, out: str) -> jobs.Job | None:
    """The job a starter said, its ID the first line of its output where it ended 0."""
    found = next((line for line in out.splitlines() if full("job_id", line)), None) if rc == 0 else None
    return jobs.find(jobs_dir(server), found) if found else None


async def asked(server: Any, argv: list[str]) -> tuple[int, str, str]:
    """A read the server asks for itself, ended with its session at any end of the call but its own."""
    import asyncio
    import subprocess

    process = _child(server, argv, server.env(), subprocess.PIPE)
    try:
        return _decoded(process, await asyncio.to_thread(process.communicate, None, STARTING))
    except BaseException:
        _signalled(process, signal.SIGTERM)
        raise


async def started(server: Any, tool: str, argv: list[str], ctx: Any) -> tuple[jobs.Job, str]:
    """The job aw <verb> --detach started, once the run holds its locks, its starter this server by its ID, handed the
    write end of a pipe whose read end this server keeps for it (handed_over). Read in a thread, which reads on past a
    call that ends: a person's stop meanwhile is the starter's Ctrl-C, which ends a run not yet under way, and aw cancel
    for one it said; any other end of the call leaves the run. The descriptors of runs that have ended are closed first
    (swept). With it, what the starter said on standard error (detached.py's session line among it), for told."""
    swept(server)
    reading, writing = os.pipe()
    try:
        try:
            job, said = await _started(server, tool, argv, ctx, pass_fds=(writing,))
        finally:
            os.close(writing)
    except BaseException:
        os.close(reading)
        raise
    os.set_blocking(reading, False)
    server.backend.handed[job.id] = reading
    return job, said


def told(result: str, said: str, limit: int = LIMIT) -> str:
    """A run tool's result with what its starter said as it started the run, made plain (visible_text), after the
    result's first line, all under limit: on Linux, that the run ends with the session it was started in."""
    plain = capped(visible_text(said).strip(), WARNINGS)
    if not plain:
        return result
    first, _, rest = result.partition("\n")
    return capped(f"{first}\n{plain}\n{rest}", limit)


async def followed(server: Any, ctx: Any, job: jobs.Job, said: str, wait_seconds: int | None) -> str:
    """follow's result, or its error, told what the starter said (told)."""
    from mcp.server.mcpserver.exceptions import ToolError

    try:
        return told(await follow(server, ctx, job, 0, wait_seconds), said)
    except ToolError as error:
        raise ToolError(told(str(error), said, LIMIT - ERROR_ROOM)) from None


async def _started(
    server: Any, tool: str, argv: list[str], ctx: Any, *, pass_fds: tuple[int, ...]
) -> tuple[jobs.Job, str]:
    import asyncio
    import subprocess

    from mcp.server.mcpserver.exceptions import ToolError

    folder = session_folder(tool, server.environ)
    given = {**server.env(), SERVER: server.backend.server_id, CODE: str(pass_fds[0])}
    given |= {FOLDER: folder} if folder else {}
    process = _child(server, argv, given, subprocess.PIPE, pass_fds=pass_fds)
    held = threading.Lock()
    kept: dict[str, Any] = {}

    def answered() -> tuple[int, str, str]:
        said = _decoded(process, process.communicate(None, STARTING))
        with held:
            kept["said"] = said
            stopping = "stopped" in kept
        if stopping:
            stopped(said)
        return said

    def stopped(said: tuple[int, str, str]) -> None:
        with contextlib.suppress(Exception):
            job = _said_job(server, said[0], said[1])
            if job is not None:
                stop(server, job)

    try:
        rc, out, err = await asyncio.to_thread(answered)
    except subprocess.TimeoutExpired as error:
        _signalled(process, signal.SIGINT)
        raise ToolError(f"{server.backend.said(tool)} said no job within {STARTING} s, and was stopped") from error
    except BaseException:
        if cancels.reason(ctx.request_id) in cancels.STOPS:
            with held:
                kept["stopped"] = True
                said = kept.get("said")
            if said is None:
                _signalled(process, signal.SIGINT)
            else:
                stopped(said)
        raise
    job = _said_job(server, rc, out)
    if job is None and rc == 0 and CONTROLLED.search(out):
        raise Controlled(out, err)
    if job is None:
        raise ToolError(error_result(f"{server.head()} · {server.backend.said(tool)}: exit {rc}, no run", err + out))
    return job, err


def stop(server: Any, job: jobs.Job) -> None:
    """aw cancel <job> started and left to end the run as Ctrl-C ends it, whatever becomes of the call or the server."""
    import subprocess

    argv = server.backend.command(server, "cancel", {"job": job.id})
    process = _child(server, argv, server.env(), subprocess.DEVNULL)
    threading.Thread(target=process.wait, daemon=True).start()


def _head(server: Any, record: jobs.Record) -> str:
    return f"{server.head()} · {record.get('command') or record.get('verb') or 'a run'}"


def _next_call(job: jobs.Job, since: int) -> str:
    return f'job(id="{job.id}", since={since})'


def waits(
    server: Any, job: jobs.Job, record: jobs.Record, waiting: dict[str, object], since: int, code: str = ""
) -> str:
    """A call's result at a wait for the person: what it waits for, the line with a sign-in's code the run handed this
    server for it (handed_over), or why there is none where the run handed another server its code, and how to follow
    the run past it."""
    if not code and waiting.get("handed") is True and not mine(record, server.backend.server_id):
        code = printer.said(FOREIGN, {"cancel": Line("cancel", {"job": job.id})})
    where = " in the browser" if waiting.get("page") else ""
    machine = named(record, waiting.get("machine"))
    first = f"{_head(server, record)}: waiting for the user{where} ({machine}), job {job.id}"
    said = "\n".join(part for part in (str(waiting.get("text")), code) if part)
    body = (
        f"{said}\n\nThe run goes on. Tell the user now what it waits for, then call "
        f"{_next_call(job, since)} to follow it to its next wait or its end."
    )
    return text_result(first, body)


def duration(seconds: float) -> str:
    """seconds as a run's length is said: minutes and seconds, or seconds alone under a minute."""
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def ended(server: Any, job: jobs.Job, record: jobs.Record, state: str, lines: list[str], fine: tuple[str, ...]) -> str:
    """A call's result at the run's end: what its log said in the call, each machine's outcome and NEXT STEPS; an end
    not in fine is the call's error."""
    from mcp.server.mcpserver.exceptions import ToolError

    first = f"{_head(server, record)}: {state}"
    began, end = record.get("started"), record.get("ended")
    if _seconds(began) and _seconds(end):
        first += f" in {duration(end - began)}"
    status = record.get("exit")
    if isinstance(status, int) and not isinstance(status, bool):
        first += f" (exit {status})"
    if isinstance(record.get("log"), str) and record["log"]:
        first += f", log {record['log']}"
    first += f", job {job.id}"
    outcomes = record.get("machine_outcomes")
    said = [
        f"{named(record, key)}: {each.get('outcome')}" + (f" ({each['why']})" if each.get("why") else "")
        for key, each in (outcomes.items() if isinstance(outcomes, dict) else ())
        if isinstance(each, dict)
    ]
    steps = [step["line"] for step in jobs.as_list(record.get("next")) if isinstance(step, dict) and step.get("line")]
    parts = ["\n".join(lines), "\n".join(said)]
    parts.append("NEXT STEPS\n" + "\n".join(f"  {step}" for step in steps) if steps else "")
    if state == "lost":
        parts.append(jobs.LOST.format(id=job.id))
    body = "\n\n".join(part for part in parts if part)
    if state in fine:
        return text_result(first, body)
    raise ToolError(error_result(first, body))


def _seconds(value: object) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _state(job: jobs.Job) -> str | None:
    from mcp.server.mcpserver.exceptions import ToolError

    try:
        return jobs.state(job)
    except OSError as error:
        raise ToolError(f"job {job.id}'s lock cannot be read: {error.strerror or error}") from None


async def follow(
    server: Any, ctx: Any, job: jobs.Job, since: int, wait_seconds: int | None, fine: tuple[str, ...] = (SUCCEEDED,)
) -> str:
    """job followed from byte since of its log, each line it adds sent as progress, to its first wait for the person
    this server has not said, its end, or wait_seconds. A person's stop of the call stops a run this server started;
    any other end of the call leaves it. The descriptors of runs that have ended are closed first (swept)."""
    import asyncio

    from mcp.server.mcpserver.exceptions import ToolError

    swept(server)
    began = last = time.monotonic()
    count, at = 0, since
    lines: list[str] = []
    try:
        while True:
            state = _state(job)
            record = job.read()
            text, at = logged(record, at, state not in (None, *RUNNING))
            for line in text.splitlines():
                lines.append(line)
                if line.strip():
                    count += 1
                    last = time.monotonic()
                    await ctx.report_progress(count, None, without_account(line.strip())[:PROGRESS_CHARACTERS])
            if text:
                continue
            if state is None:
                dropped(server, job.id)
                raise ToolError(f"job {job.id} is gone: its folder was removed")
            if state not in RUNNING:
                dropped(server, job.id)
                return ended(server, job, record, state, lines, fine)
            waiting = awaited(record)
            seen = server.backend.said_waits
            if waiting is not None and (job.id, waiting.get("since")) not in seen:
                seen.add((job.id, waiting.get("since")))
                return waits(server, job, record, waiting, at, handed_over(server, job, waiting))
            now = time.monotonic()
            if wait_seconds is not None and now - began >= wait_seconds:
                first = f"{_head(server, record)}: still running, job {job.id}"
                return text_result(first, f"Call {_next_call(job, at)} to follow it.")
            if now - last >= HEARTBEAT:
                last = now
                await ctx.report_progress(count, None, f"still running, {int(now - began) // 60} min in")
            await asyncio.sleep(POLL)
    except asyncio.CancelledError:
        if cancels.reason(ctx.request_id) in cancels.STOPS and mine(job.read(), server.backend.server_id):
            stop(server, job)
        raise


def tools(server: Any) -> "list[Tool]":
    """The run tools, each with the table's schema, destroy, release and settings_set behind their dialog (with an
    agent device, destroy behind its approval's page and release refused), and jobs, job and cancel."""
    import asyncio

    from mcp.server.mcpserver import Context, Elicit, ElicitationResult, Resolve
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.server.mcpserver.tools.base import Tool
    from mcp_types import CallToolResult

    from claude_vm.mcp import confirm
    from claude_vm.mcp import server as shared

    made = {tool.name: tool for tool in mcp_backend.tools()}
    cap_held = asyncio.Lock()

    def command(tool: str, arguments: dict[str, Any], given: dict[str, str] | None = None) -> list[str]:
        try:
            return server.backend.command(server, tool, arguments, given)
        except ValueError as error:
            raise ToolError(str(error)) from error

    def switched(words: list[str] | None, *, creates: bool) -> None:
        """A call's set held to the switch-off list (schema/switches.py) before anything runs: refused, naming the
        list, where an entry is not a setting of it at the value that switches it off, or is one only a run that
        creates a VM takes (creates)."""
        refusal = switches.refusal(words or [], creates=creates)
        if refusal:
            raise ToolError(f"error: {refusal}: nothing was started")

    def gated(tool: str, ctx: Context, terminal: Line | None = None) -> Any:
        config = server.check(vault=False)
        if tool in GATED_TOOLS:
            line = terminal or Line(mcp_backend.runs()[tool], host_flag="")
            refusal = shared.client_refusal(ctx, tool, printer.said("{line}", {"line": line}))
            if refusal:
                raise ToolError(refusal)
        return config

    def ready(tool: str, ctx: Context, terminal: Line | None = None) -> Any:
        config = gated(tool, ctx, terminal)
        refusal = branch_refusal(server)
        if refusal:
            raise ToolError(refusal)
        return config

    async def hosts_for(names: list[str], host: str = "") -> dict[str, object]:
        """aw host --json asked which host a run naming names, and host where given, reaches; the call's error where
        it cannot say."""
        named = ",".join(name.replace("_", "-") for name in names)
        values = {"json": True, "for_": named} | ({"host": host} if host else {})
        words = printer.argv("host", values, refused=False, host_flag="")
        rc, out, err = await asked(server, [*server.backend.registered.starts(), *words[1:]])
        try:
            listed = json.loads(out) if rc == 0 else None
        except ValueError:
            listed = None
        if not isinstance(listed, dict):
            first = f"{server.head()} · {server.backend.said('hosts')}: exit {rc}"
            raise ToolError(error_result(first, err + out))
        return listed

    async def read(verb: str, values: dict[str, Any], host_flag: str | None, exits: tuple[int, ...]) -> Any:
        """aw <verb> --json's document, run as a read of the server's; its error the call's, where it said none."""
        words = printer.argv(verb, values, refused=False, host_flag=host_flag)
        rc, out, err = await asked(server, [*server.backend.registered.starts(), *words[1:]])
        with contextlib.suppress(ValueError):
            if rc in exits:
                return json.loads(out)
        raise ToolError(error_result(f"{server.head()} · {server.backend.said(verb)}: exit {rc}", err + out))

    async def capped(names: list[str], host: str, named: str) -> str:
        """cap_refusal of a deploy that may create names on host, "" the current one, under the cap settings says;
        named, the host's name its jobs record, "" where it is not known."""
        shown = await read("settings", {"name": CAP, "json": True}, None, (0,))
        rows = shown.get("settings") if isinstance(shown, dict) else None
        cap = rows[0].get("value") if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
        if type(cap) is not int or cap < 0:
            raise ToolError(
                printer.said(
                    "error: {cap} could not be read as a whole number ({settings} says it), so no deploy that may "
                    "create a VM is started",
                    {"cap": CAP, "settings": Line("settings", {"name": CAP})},
                )
            )
        if cap == 0:
            return ""
        from claude_vm.cli.parse import Refused

        try:
            wanted = taken(names)
        except Refused as refused:
            return str(refused)
        records = [job.read() for job in jobs.listed(jobs_dir(server)) if jobs.state(job) in RUNNING]
        values = {"json": True, "only": "vms"} | ({"host": host} if host else {})
        report = await read("status", values, None if host else "", (0, 1, 2))
        return cap_refusal(report, wanted, cap, host, under_way(records, named))

    async def run(tool: str, argv: list[str], wait_seconds: int | None, ctx: Context) -> str:
        try:
            job, said = await started(server, tool, argv, ctx)
        except Controlled as controlled:
            return controlled.result(server, tool)
        return await followed(server, ctx, job, said, wait_seconds)

    async def deploy(
        ctx: Context,
        names: list[str] | None = None,
        only: str = "",
        check: bool = False,
        tags: str = "",
        start: bool = False,
        cores: str = "",
        memory: str = "",
        disk: str = "",
        repos: str = "",
        project: str = "",
        host: str = "",
        set: list[str] | None = None,
        wait_seconds: int | None = None,
    ) -> str:
        ready("deploy", ctx)
        switched(set, creates=True)
        arguments = {"names": names or [], "only": only, "check": check, "tags": tags, "start": start}
        arguments |= {"cores": cores, "memory": memory, "disk": disk, "repos": repos, "project": project, "host": host}
        arguments["set"] = set or []
        argv = command("deploy", arguments)
        unplaced, listed = False, None
        if names and not host and not check and only in ("", "provision") and not device(server):
            listed = await hosts_for(names)
            where = listed.get("where")
            unplaced = shared.many_hosts(listed) and isinstance(where, dict) and bool(where.get("unplaced"))
        refusal = deploy_refusal(names or [], only, check, host, unplaced)
        if refusal:
            raise ToolError(refusal)
        if not names or check or only not in ("", "provision"):
            return await run("deploy", argv, wait_seconds, ctx)
        on = host or (shared.run_host(listed) if listed else "")
        async with cap_held:
            refusal = await capped(names, on, on or current_host(listed))
            if refusal:
                raise ToolError(refusal)
            try:
                job, said = await started(server, "deploy", argv, ctx)
            except Controlled as controlled:
                return controlled.result(server, "deploy")
        return await followed(server, ctx, job, said, wait_seconds)

    async def login(
        ctx: Context, names: list[str] | None = None, host: str = "", only: str = "", wait_seconds: int | None = None
    ) -> str:
        ready("login", ctx)
        argv = command("login", {"names": names or [], "host": host, "only": only})
        return await run("login", argv, wait_seconds, ctx)

    async def code(
        ctx: Context,
        name: str = "",
        project: str = "",
        editor: str = "",
        host: str = "",
        session: str = "",
        set: list[str] | None = None,
        wait_seconds: int | None = None,
    ) -> str:
        config = ready("code", ctx)
        switched(set, creates=False)
        refusal = shared.session_refusal(config, server.environ, session)
        if refusal:
            raise ToolError(refusal)
        arguments: dict[str, Any] = {"name": name, "project": project, "editor": editor, "host": host}
        arguments |= {"session": session, "set": set or []}
        return await run("code", command("code", arguments), wait_seconds, ctx)

    async def install(ctx: Context, wait_seconds: int | None = None) -> str:
        config = ready("install", ctx)
        refusal = install_refusal(config.path, config.checkout, config.python)
        if refusal:
            raise ToolError(refusal)
        return await run("install", command("install", {}), wait_seconds, ctx)

    async def init(
        ctx: Context,
        address: str = "",
        host: str = "",
        token_user: str = "",
        token_id: str = "",
        github_user: str = "",
        storage: str = "",
        bridge: str = "",
        tailscale: str = "",
        certificate: str = "",
        check: bool = False,
        pool: str = "",
        machines: bool = False,
        wait_seconds: int | None = None,
    ) -> str:
        server.check(vault=False)
        arguments = {"address": address, "host": host, "token_user": token_user, "token_id": token_id}
        arguments |= {"github_user": github_user, "storage": storage, "bridge": bridge, "tailscale": tailscale}
        arguments |= {"certificate": certificate, "check": check, "pool": pool, "machines": machines}
        argv = command("init", arguments)
        ready("init", ctx, Line("init", {}, host_flag=host))
        return await run("init", argv, wait_seconds, ctx)

    async def destroyed(ctx: Context, names: list[str] | None, host: str) -> tuple[list[str], str]:
        """The VMs named, hyphenated, and the host the run reaches: once the call's words, the client and the branch
        guard pass, before anything is asked."""
        named = [name.replace("_", "-") for name in names or []]
        server.check(vault=False)
        if not named:
            raise ToolError("destroy deletes the VMs named, and none were: name them")
        command("destroy", {"names": named, "host": host}, {"confirm": ",".join(named)})
        ready("destroy", ctx, destroy_line(named, host))
        if device(server):
            return named, host
        return named, shared.run_host(await hosts_for(named, host))

    def destroy_code(named: list[str], where: str) -> str:
        return f"{confirm.code('destroy', *([where] if where else []), *named)} {' '.join(named)}"

    async def ask_destroy(
        about: Annotated[tuple[list[str], str], Resolve(destroyed)], host: str = ""
    ) -> Elicit[shared.Typed] | None:
        if device(server):
            return None
        named, where = about
        arguments = {"names": named, "only": "vms,work", "host": where or host}
        report, _ = await server.report("status", arguments, {0, 1, 2})
        return Elicit(confirm.destroy_message(named, report, destroy_code(named, where), where), shared.Typed)

    async def destroy(
        ctx: Context,
        answer: Annotated[ElicitationResult[shared.Typed], Resolve(ask_destroy)],
        about: Annotated[tuple[list[str], str], Resolve(destroyed)],
        names: list[str] | None = None,
        host: str = "",
        wait_seconds: int | None = None,
    ) -> str:
        named, where = await destroyed(ctx, names, host)
        argv = command("destroy", {"names": named, "host": where or host}, {"confirm": ",".join(named)})
        if device(server):
            return await run("destroy", unconfirmed(argv), wait_seconds, ctx)
        shown = about[1]
        refused, on = shared.answered(answer, destroy_code(named, shown)), shown
        if not refused and where != shown:
            refused, on = moved(shown, where), where
        if refused:
            said = {"why": refused, "line": destroy_line(named, on or host)}
            raise ToolError(printer.said("Nothing was deleted: {why}. At a terminal: {line}", said))
        return await run("destroy", argv, wait_seconds, ctx)

    def releasing(ctx: Context, name: str = "") -> str:
        """The machine named, once the call's words, the client and the branch guard pass, before anything is asked."""
        server.check(vault=False)
        if not name:
            raise ToolError("release lets go of the one machine named, and none was: name it")
        command("release", {"name": name}, {"confirm": name})
        ready("release", ctx, release_line(name))
        if device(server):
            raise ToolError(printer.said(RELEASED, {"line": release_line(name)}))
        return name

    def release_code(name: str) -> str:
        return f"{confirm.code('release', name)} {name}"

    async def ask_release(named: Annotated[str, Resolve(releasing)]) -> Elicit[shared.Typed]:
        return Elicit(confirm.release_message(named, release_code(named)), shared.Typed)

    async def release(
        ctx: Context,
        answer: Annotated[ElicitationResult[shared.Typed], Resolve(ask_release)],
        name: str = "",
        wait_seconds: int | None = None,
    ) -> str:
        named = releasing(ctx, name)
        refused = shared.answered(answer, release_code(named))
        if refused:
            said = {"why": refused, "line": release_line(named)}
            raise ToolError(printer.said("Nothing was released: {why}. At a terminal: {line}", said))
        argv = command("release", {"name": named}, {"confirm": named})
        return await run("release", argv, wait_seconds, ctx)

    def setting_asked(ctx: Context, name: str, value: str, reset: bool, host: str) -> Line:
        """The line that changes name at a terminal, once the call's words and the client pass."""
        server.check(vault=False)
        command("settings_set", {"name": name, "value": value, "reset": reset, "host": host})
        if not name:
            raise ToolError("settings_set changes the one setting named, and none was: name it")
        if bool(value) == bool(reset):
            raise ToolError("settings_set takes a value, or reset to put the default back: one of the two")
        terminal = setting_line(name, reset, host)
        gated("settings_set", ctx, terminal)
        return terminal

    def setting_code(name: str, value: str, reset: bool, host: str) -> str:
        return f"{confirm.code('settings_set', name, value, str(reset), *([host] if host else []))} {name}"

    async def ask_setting(
        ctx: Context, name: str = "", value: str = "", reset: bool = False, host: str = ""
    ) -> Elicit[shared.Typed]:
        terminal = setting_asked(ctx, name, value, reset, host)
        report, _ = await server.report("settings", {"name": name, "host": host}, {0})
        rows = report.get("settings")
        row = rows[0] if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) else {}
        one = (report.get("target") or {}).get("kind") == "variable" and row.get("name") == name
        agent = row.get("agent") if one else None
        if not isinstance(agent, dict):
            raise ToolError(f"settings_set changes one setting, and {name} is none: settings lists them")
        if agent.get("may") is not True:
            raise ToolError(str(agent.get("why")))
        rule = agent.get("values")
        if value and isinstance(rule, dict) and not re.fullmatch(str(rule.get("pattern")), value):
            said = {"name": name, "said": rule.get("said"), "line": terminal}
            raise ToolError(
                printer.said(
                    "{name} takes {said} from an agent: any other value is the user's to give, at a terminal: {line}",
                    said,
                )
            )
        current = json.dumps(row["value"]) if row.get("kind") == "value" and row.get("value") is not None else ""
        typed = setting_code(name, value, reset, host)
        said = confirm.setting_message(name, current, "" if reset else value, typed, str(agent.get("file")))
        return Elicit(said, shared.Typed)

    async def settings_set(
        ctx: Context,
        answer: Annotated[ElicitationResult[shared.Typed], Resolve(ask_setting)],
        name: str = "",
        value: str = "",
        reset: bool = False,
        host: str = "",
    ) -> CallToolResult:
        terminal = setting_asked(ctx, name, value, reset, host)
        refused = shared.answered(answer, setting_code(name, value, reset, host))
        if refused:
            said = {"why": refused, "line": terminal}
            raise ToolError(printer.said("Nothing was changed: {why}. At a terminal: {line}", said))
        return await server.json_tool(
            "settings_set",
            {"name": name, "value": value, "reset": reset, "host": host},
            keep=("wrote", "reset", "now"),
            narrow=printer.said("the setting was written; {line} reads it", {"line": Line("settings", {"name": name})}),
            ok={0},
        )

    async def listed(what: str) -> str:
        """aw logs's list: the program's refusal, of a jobs store newer than it reads among them, the call's error."""
        rc, out, err, _ = await server.just("logs", {})
        if rc:
            raise ToolError(error_result(f"{server.head()} · {what}", err + out))
        return out

    async def jobs_() -> str:
        server.check(vault=False, changed=False)
        out = await listed("the jobs")
        return text_result(f"{server.head()} · the jobs, newest first: follow one with job", out)

    def found(job_id: str) -> jobs.Job:
        try:
            job = jobs.find(jobs_dir(server), job_id) if full("job_id", job_id) else None
        except OSError as error:
            raise ToolError(f"job {job_id} cannot be read: {error.strerror or error}") from None
        if job is None:
            raise ToolError(f"{job_id!r} is no job of the state folder's: jobs lists them")
        return job

    async def job(ctx: Context, id: str, since: int = 0, wait_seconds: int | None = None) -> str:
        server.check(vault=False, changed=False)
        await listed(f"job {id}")
        return await follow(server, ctx, found(id), max(since, 0), wait_seconds)

    async def cancel(ctx: Context, job: str = "") -> str:
        server.check(vault=False, changed=False)
        await listed(f"job {job}")
        one = found(job)
        record = one.read()
        if not mine(record, server.backend.server_id):
            starter = record.get("starter")
            kind = starter.get("kind") if isinstance(starter, dict) else None
            by = ANOTHER_SERVER if kind == "mcp" else "at a terminal"
            raise ToolError(
                printer.said(
                    "job {job} was started {by}, and this server stops only the runs it started: the user stops it "
                    "at a terminal, {cancel}",
                    {"job": one.id, "by": by, "cancel": Line("cancel", {"job": one.id})},
                )
            )
        state = _state(one)
        if state not in RUNNING:
            return text_result(f"{_head(server, record)}, job {one.id}", f"It is not running: {state or 'gone'}.")
        _, end = logged(record, 0)
        rc, out, err, _ = await server.just("cancel", {"job": one.id})
        if rc:
            raise ToolError(error_result(f"{server.head()} · {server.backend.said('cancel')}: exit {rc}", err + out))
        return await follow(server, ctx, one, end, CANCEL_FOLLOWED, (SUCCEEDED, "cancelled"))

    built = []
    for fn, name in (
        (deploy, "deploy"),
        (login, "login"),
        (code, "code"),
        (install, "install"),
        (init, "init"),
        (destroy, "destroy"),
        (release, "release"),
        (settings_set, "settings_set"),
        (jobs_, "jobs"),
        (job, "job"),
        (cancel, "cancel"),
    ):
        annotations = shared.CHANGES if name in (*RUN_TOOLS, "cancel", "settings_set") else shared.READ_ONLY
        annotations = shared.DELETES if name in ("destroy", "release") else annotations
        meta = shared.GATED if name in GATED_TOOLS else None
        structured = None if name == "settings_set" else False
        tool = Tool.from_function(fn, name=name, annotations=annotations, meta=meta, structured_output=structured)
        extra = DEVICE_DESCRIBED.get(name, DESCRIBED[name]) if device(server) else DESCRIBED[name]
        described = f"{made[name].description.rstrip('.')}. {extra}" if extra else made[name].description
        built.append(tool.model_copy(update={"parameters": made[name].schema, "description": described}))
    return built
