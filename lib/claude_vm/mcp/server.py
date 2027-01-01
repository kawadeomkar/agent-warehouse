"""The reads aw's agents' server serves as they are (status, settings, hosts), and what its run tools share: the Server
that runs a read as a child of its own and says it, the confirmation's dialog, the client and session refusals, and the
tool annotations (cli/mcp_serve.py, cli/mcp_runs.py; docs/architecture/engine/3-cli.md §16.3).

It always starts and answers: a bad command line or a checkout without its environment is the refusal every tool
answers with, never an exit. Claude Code pins a stdio server that dies within 3 s of its start to the older protocol
revision for 7 days (2.1.318's changelog), which would outlast the fix.

A read runs with stdin /dev/null, an environment built from an allow list (environment.py), and a session of its own
with the signals at their defaults. Its command line, its environment, its name in a sentence, the vault's refusal and
each tool's schema are the backend's, which every Server is given: the program's (cli/mcp_serve.py's Program), which
tools/mcp starts; nothing here imports it.
"""

# No `from __future__ import annotations` here: the SDK reads each tool's annotations, and a Resolve(...) names a
# resolver local to tools(), which a string annotation could not be evaluated to.

import asyncio
import contextlib
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Context, ElicitationResult
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.tools.base import Tool
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from claude_vm.mcp import checkout
from claude_vm.mcp.config import Config
from claude_vm.mcp.results import Json, error_result, json_result
from claude_vm.text import without_account

NAME = "agent-warehouse"
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
CHANGES = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
DELETES = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True)
# Claude Code's prompt before every call of a tool that carries it, whatever the permission rules say; no hook of the
# calling project's answers it, and -p and dontAsk deny the tool (verified on 2.1.309 to 2.1.319).
GATED = {"anthropic/requiresUserInteraction": True}
# The one client whose prompt for GATED was seen: a gated tool refuses any other, with the command to run instead.
VERIFIED_CLIENT = ("claude-code", (2, 1, 309))
# A Claude Code session's ID, the value of --session in aw code.
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# How long a read may take: aw status reads every VM, 10 s each at most, a few at a time.
READ_TIMEOUT = 600


def default_signals() -> None:
    """In a child, before it runs: the signals a person's Ctrl-C and a closing terminal send, at their defaults,
    whatever the parent was started with - a parent that ignored them would pass the ignore down."""
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(number, signal.SIG_DFL)


class Server:
    def __init__(self, config: Config | None, refusal: str, environ: dict[str, str], backend: Any):
        self.config = config
        self.refusal = refusal
        self.environ = environ
        self.backend = backend
        self.code = checkout.code(config.checkout) if config else ""

    def env(self) -> dict[str, str]:
        assert self.config is not None
        return self.backend.env(self.config, self.environ)

    def check(self, *, vault: bool, changed: bool = True) -> Config:
        """The configuration, once every refusal of the server's own that applies has been said: its command line, the
        checkout changed since its start - but for jobs, job and cancel (changed False), which follow and stop a job
        this server started, by the code that started it, so an agent can always stop a run - and for a read of the
        vault, the backend's refusal."""
        if self.config is None:
            raise ToolError(self.refusal)
        for refusal in (
            checkout.changed_refusal(self.config, self.code) if changed else "",
            self.backend.vault_refusal(self.config) if vault else "",
        ):
            if refusal:
                raise ToolError(refusal)
        return self.config

    def head(self) -> str:
        assert self.config is not None
        return checkout.head(self.config, self.env()).said()

    async def just(self, tool: str, arguments: dict[str, Any]) -> tuple[int, str, str, float]:
        """Run tool's read with arguments, the backend's command line: its exit status, standard output and error, and
        seconds. A call cancelled ends the run, and everything it started."""
        config = self.config
        assert config is not None
        try:
            argv = self.backend.command(self, tool, arguments)
        except ValueError as error:
            raise ToolError(str(error)) from error
        began = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=config.checkout,
            env=self.env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            preexec_fn=default_signals,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(), READ_TIMEOUT)
        except BaseException as error:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGTERM)
            if isinstance(error, TimeoutError):
                raise ToolError(f"{self.backend.said(tool)} took over {READ_TIMEOUT} s, and was stopped") from error
            raise
        seconds = time.monotonic() - began
        return process.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace"), seconds

    async def report(self, tool: str, arguments: dict[str, Any], ok: set[int]) -> tuple[Json, str]:
        """A read's JSON report on standard output and what it said on standard error, for an exit status in ok;
        otherwise what the run said, as the error."""
        rc, out, err, seconds = await self.just(tool, arguments)
        try:
            report = json.loads(out) if rc in ok else None
        except ValueError:
            report = None
        if not isinstance(report, dict):
            first = f"{self.head()} · {self.backend.said(tool)}: exit {rc} in {seconds:.0f} s, no report"
            raise ToolError(error_result(first, err + out))
        return report, err

    async def json_tool(self, tool: str, arguments: dict[str, Any], keep: tuple[str, ...], narrow: str, ok: set[int]):
        """A read's JSON report on standard output, with the head, the note and any warning in it."""
        report, err = await self.report(tool, arguments, ok)
        head = self.head()
        result = json_result(report, head, keep, narrow, err)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(result))], structured_content=result)

    def attended(self) -> str:
        """ATTENDED for a run: what aw mcp recorded, else someone at this machine's screen exactly when the session is
        an interactive one here - Claude Code gives its servers CLAUDE_CODE_ENTRYPOINT=cli then, sdk-cli for claude -p -
        and not over SSH, where a page would open on a screen nobody watches."""
        assert self.config is not None
        if self.config.attended:
            return self.config.attended
        if self.environ.get("SSH_CONNECTION"):
            return "0"
        return "1" if self.environ.get("CLAUDE_CODE_ENTRYPOINT") == "cli" else "0"


def handed(result: Any) -> Any:
    """A tool's result as the agent is handed it, without the tailnet's account (text.without_account): a JSON tool's
    from its structured part, which its text says again."""
    if not isinstance(result, CallToolResult):
        return result
    structured = without_account(result.structured_content)
    said = [part.text for part in result.content if isinstance(part, TextContent)]
    texts = without_account(said) if structured is None else [json.dumps(structured)]
    content = [TextContent(type="text", text=text) for text in texts]
    return result.model_copy(update={"content": content, "structured_content": structured})


# What a hosts result cut to fit keeps of aw hosts --json: keys the document promises (test_aw_mcp_server.py).
HOSTS_KEEP = ("current_host", "hosts")


def many_hosts(listed: Json) -> bool:
    """Whether aw hosts --json lists more than one host."""
    return len(listed.get("hosts") or []) > 1


def run_host(listed: Json) -> str:
    """The host a run is against, from aw hosts --json asked about it (--for, --host), where the checkout has more
    than one: the host given, else the one the VMs named are on, as their aliases record, else the current one. "" with
    one host, which nothing names, and for a run the hosts refuse, which refuses itself, saying why."""
    if not many_hosts(listed):
        return ""
    where = listed.get("where")
    if where is None:
        return listed.get("current_host") or ""
    return where.get("host") or ""


class Typed(BaseModel):
    """The one field of a confirmation's dialog."""

    confirm: str = Field(description="The code the message shows, then what it names, as it names it")


def answered(answer: ElicitationResult[Typed], typed: str) -> str:
    """Why the person's answer confirms nothing, or nothing when it is exactly typed: a decline, a cancel - every
    answer of claude -p - or other words."""
    if answer.action != "accept":
        return f"the user's answer was {answer.action}"
    given = " ".join((getattr(answer.data, "confirm", "") or "").split())
    return "" if given == typed else "what was typed was not the code and the names the dialog showed"


def client_refusal(ctx: Context, tool: str, terminal: str) -> str:
    """Why a gated tool refuses this client, or nothing: only Claude Code from VERIFIED_CLIENT's version was seen to
    show requiresUserInteraction's prompt, and Claude Desktop most likely runs the tool without one."""
    params = ctx.session.client_params
    info = params.client_info if params is not None else None
    name, version = (info.name, info.version) if info is not None else ("", "")
    try:
        numbers = tuple(int(part) for part in version.split(".")[:3])
    except ValueError:
        numbers = ()
    if name == VERIFIED_CLIENT[0] and numbers >= VERIFIED_CLIENT[1]:
        return ""
    return (
        f"{tool} runs only after the user confirms it in Claude Code's own prompt, which only Claude Code "
        f"{'.'.join(map(str, VERIFIED_CLIENT[1]))} or later is known to show; this client is {name or 'unnamed'} "
        f"{version}. Ask the user to run it at a terminal: {terminal}"
    )


def session_refusal(config: Config, environ: dict[str, str], session: str) -> str:
    """Why session is not this conversation's, or nothing: a transcript in the calling project's folder of Claude Code's
    projects - under the CLAUDE_CONFIG_DIR aw mcp recorded, else its HOME's .claude, where aw code reads them -
    written in the last minute. Never the server's own CLAUDE_CODE_SESSION_ID, which /clear leaves stale."""
    if not session:
        return ""
    if not SESSION_ID.fullmatch(session):
        return f"{session!r} is not a Claude Code session ID: `echo $CLAUDE_CODE_SESSION_ID` prints this one's."
    project = environ.get("CLAUDE_PROJECT_DIR", "")
    claude = Path(config.claude_config_dir) if config.claude_config_dir else Path(config.home) / ".claude"
    transcript = claude / "projects" / re.sub(r"[^A-Za-z0-9]", "-", project) / f"{session}.jsonl"
    if not project or not transcript.is_file():
        return f"{session} is no conversation of this project's: pass the ID `echo $CLAUDE_CODE_SESSION_ID` prints."
    if time.time() - transcript.stat().st_mtime > 60:
        return f"{session} has not been written to in the last minute: pass this conversation's ID, as `echo "
        "$CLAUDE_CODE_SESSION_ID` prints it now."
    return ""


def tools(server: Server) -> list[Tool]:
    """The three reads, each with its schema and description from the backend where the server's command line could
    be read, else its function's own: a server that cannot still lists them, and each answers with why."""

    async def status(names: list[str] | None = None, only: str = "", host: str = "") -> CallToolResult:
        server.check(vault=True)
        return await server.json_tool(
            "status",
            {"names": names or [], "only": only, "host": host},
            keep=("exit", "title", "vms", "capacity", "attention", "counts"),
            narrow="give names, or only (vms, work, ...), to read the rest",
            ok={0, 1, 2},
        )

    async def settings(
        name: str = "",
        all: bool = False,
        changed: bool = False,
        host: str = "",
    ) -> CallToolResult:
        server.check(vault=bool(name or all or changed))
        return await server.json_tool(
            "settings",
            {"name": name, "all": all, "changed": changed, "host": host},
            keep=("target", "settings", "roles", "options"),
            narrow="name one role or setting to read it",
            ok={0},
        )

    async def hosts() -> CallToolResult:
        server.check(vault=False)
        return await server.json_tool(
            "hosts",
            {},
            keep=HOSTS_KEEP,
            narrow="the list is all there is",
            ok={0},
        )

    described = {
        "status": "Read-only: start here. Every VM, its checkouts (the work section), and what needs doing next. "
        "exit 1 in the report is a problem found, 2 something that could not be read.",
        "settings": "Read-only. name: a role (github_projects) or one setting (vm_cores); none says how to use this. "
        "A secret is said set or not set, never shown.",
        "hosts": "Read-only: the checkout's Proxmox hosts - each one's name, address and node, and which is the "
        "current one the terminal's commands run against. Every run tool takes host, to run against another; with more "
        "than one host, a deploy that may create a VM must name one.",
    }
    built = []
    for fn in (status, settings, hosts):
        name = fn.__name__
        description = described[name]
        tool = Tool.from_function(fn, name=name, annotations=READ_ONLY, structured_output=None)
        if server.config is not None:
            made = server.backend.parameters(server, name, description)
            if made is not None:
                parameters, description = made
                tool = tool.model_copy(update={"parameters": parameters})
        built.append(tool.model_copy(update={"description": description}))
    return built
