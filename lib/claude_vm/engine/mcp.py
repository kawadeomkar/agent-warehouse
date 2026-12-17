"""aw mcp's handler: the agents' server, tools/mcp, registered with Claude Code through its own command line, every
value an argument of the registered command and none an environment variable (§16.4). With a controller, the client's
agents.py enrols the server's agent device first and names it here (--device), and no vault is opened here."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from claude_vm.schema import printer
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
NAME = "agent-warehouse"
OLDEST = (2, 1, 309)
SDK = "import mcp.server.mcpserver"
READS = ("status", "settings", "logs", "log", "jobs", "job", "hosts", "approval_read")
ASKED = ("deploy", "login", "code", "cancel")
BY_HAND = ("destroy", "release", "settings")
FIELDS = ("any_branch", "approve", "attended", "browser", "project_dir", "remove", "show", "vault_key_file", "extra")
UNENROLLING = (
    "error: --approve is given to an agent device this command enrols, and --remove and --show enrol none: nothing was"
    " registered or removed"
)
UNCONTROLLED = (
    "error: --approve says what an agent device at a controller's client waits for a person on, and this computer's"
    " fleet names no controller: nothing was registered"
)


class Refused(Exception):
    """A check before the registration: its one sentence, exit 1."""


@dataclass(frozen=True)
class Asked:
    """What aw mcp was given, each path with ~ taken as the home."""

    any_branch: bool = False
    attended: str = ""
    browser: str = ""
    project_dir: str = ""
    remove: bool = False
    show: bool = False
    vault_key_file: str = ""
    device: str = ""


def mcp(
    run: Any,
    *,
    any_branch: bool | None = None,
    approve: str | None = None,
    attended: str | None = None,
    browser: str | None = None,
    project_dir: str | None = None,
    remove: bool | None = None,
    show: bool | None = None,
    vault_key_file: str | None = None,
    extra: object = None,
    device: str = "",
) -> int:
    """aw mcp: the exit status; device, the agent device at a controller the server's runs ask as (client/agents.py),
    which approve is client/agents.py's alone, never beside remove or show."""
    if approve and (remove or show):
        print(UNENROLLING, file=sys.stderr)
        return EXITS["refused"]
    if approve and not device:
        print(UNCONTROLLED, file=sys.stderr)
        return EXITS["refused"]
    env = dict(os.environ)
    asked = Asked(
        bool(any_branch),
        attended or "",
        browser or "",
        _from_home(project_dir or "", env),
        bool(remove),
        bool(show),
        _from_home(vault_key_file or "", env),
        device,
    )
    try:
        return register(asked, root=PROGRAM_ROOT, python=sys.executable, environ=env)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return EXITS["refused"]


def _from_home(path: str, environ: Mapping[str, str]) -> str:
    home = environ.get("HOME", "")
    if path == "~":
        return home
    return f"{home}/{path[2:]}" if path.startswith("~/") else path


def _run(argv: list[str], cwd: Path, environ: Mapping[str, str]) -> Any:
    import subprocess

    return subprocess.run(
        argv, cwd=cwd, env=dict(environ), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
    )


def register(
    asked: Asked,
    *,
    root: Path,
    python: str,
    environ: Mapping[str, str],
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """The registration of root's server, run with python, or its removal, or the command shown: the exit status.
    Raises Refused, saying what to do, before claude mcp add or remove runs; only an add opens the store."""
    out, err = out or sys.stdout, err or sys.stderr
    scope, where = "user", root
    if asked.project_dir:
        if not os.path.isdir(asked.project_dir):
            raise Refused(said("error: --project-dir {folder} is not a folder", {"folder": asked.project_dir}))
        top = _run(["git", "-C", asked.project_dir, "rev-parse", "--show-toplevel"], root, environ)
        where = Path(top.stdout.strip() if top.returncode == 0 else os.path.realpath(asked.project_dir))
        scope = "local"
    if asked.vault_key_file and not os.path.isfile(asked.vault_key_file):
        raise Refused(said("error: --vault-key-file {file} is not a file", {"file": asked.vault_key_file}))
    claude = shutil.which("claude", path=environ.get("PATH", ""))
    if claude is None and not asked.show:
        raise Refused(
            said("error: no claude on PATH: install Claude Code first, then run {mcp} again", {"mcp": Line("mcp")})
        )
    if asked.remove:
        assert claude is not None
        return _said(_run([claude, "mcp", "remove", "--scope", scope, NAME], where, environ), out, err)
    base, python = _named(root, python)
    _checks(asked, root, python, claude, environ)
    command = [python, "-I", str(base / "tools" / "mcp"), *_arguments(asked, root, base, python, environ)]
    if asked.show:
        _show(scope, command, out)
        return EXITS["done"]
    assert claude is not None
    shown = str(root) if base == root else f"the release {base} names, now {root}"
    return _add(claude, scope, where, shown, command, environ, out, err)


def _named(root: Path, python: str) -> tuple[Path, str]:
    """The folder a registration names for root, and its python there: for the release the link current names, that
    link, python inside root named through it too; else root and python as they are (§16.4)."""
    from claude_vm.fleet import paths

    data = paths.sitting(root)
    current = None if data is None else data / paths.CURRENT
    if current is None or not (current.is_symlink() and paths.inside(current, root) and paths.inside(root, current)):
        return root, python
    inner = Path(python)
    return current, str(current / inner.relative_to(root)) if inner.is_relative_to(root) else python


def _said(done: Any, out: TextIO, err: TextIO) -> int:
    out.write(done.stdout)
    err.write(done.stderr)
    return done.returncode


def _checks(asked: Asked, root: Path, python: str, claude: str | None, environ: Mapping[str, str]) -> None:
    if _run([python, "-I", "-c", SDK], root, environ).returncode != 0:
        from claude_vm.fleet import paths

        installed = paths.kind(root, environ) == "installed"
        again = Line("install", {"version": root.name}) if installed else Line("install")
        raise Refused(
            said(
                "error: the environment in {bin} has no MCP SDK. Run: {install}",
                {"bin": str(Path(python).parent), "install": again},
            )
        )
    if claude is not None:
        version = _version(_run([claude, "--version"], root, environ).stdout)
        if _older(version):
            raise Refused(
                f"error: Claude Code {version or 'of unknown version'} is older than"
                f" {'.'.join(map(str, OLDEST))}, the oldest this server was tried with. Run: claude update"
            )
    _branch(asked, root, environ)
    if not asked.show and not asked.device:
        _vault(asked, root, environ)


def _version(said_back: str) -> str:
    first = said_back.splitlines()[0].split() if said_back.strip() else []
    return first[0] if first else ""


def _older(version: str) -> bool:
    try:
        return tuple(int(part) for part in version.split(".")) < OLDEST
    except ValueError:
        return True


def _branch(asked: Asked, root: Path, environ: Mapping[str, str]) -> None:
    from claude_vm.fleet import paths

    if paths.kind(root, environ) != "checkout":
        if asked.any_branch:
            raise Refused(
                said(
                    "error: --any-branch lets the server run a checkout on any branch: this is a release's, which the"
                    " server runs at its tag with no branch guard. Run {mcp} without it",
                    {"mcp": Line("mcp")},
                )
            )
        return
    if asked.any_branch:
        return
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root, environ).stdout.strip()
    changed = bool(_run(["git", "status", "--porcelain", "--untracked-files=no"], root, environ).stdout.strip())
    if branch == "main" and not changed:
        return
    raise Refused(
        said(
            "error: this checkout is on {branch}{changed}: the server runs only main with no tracked change, since the"
            " settings and the vault are this checkout's. Switch back to main, or allow any branch: {any_branch}",
            {
                "branch": branch,
                "changed": ", with tracked changes" if changed else "",
                "any_branch": Line("mcp", {"any_branch": True}),
            },
        )
    )


def _without_export(asked: Asked, environ: Mapping[str, str]) -> dict[str, str]:
    from claude_vm.fleet import vaultkey

    env = {name: value for name, value in environ.items() if name != vaultkey.VARIABLE}
    if asked.vault_key_file:
        env[vaultkey.VARIABLE] = asked.vault_key_file
    return env


def _vault(asked: Asked, root: Path, environ: Mapping[str, str]) -> None:
    from claude_vm.fleet import overrides, paths, sealed, vaultkey

    env = _without_export(asked, environ)
    try:
        home = paths.home(root, env)
        values = overrides.resolve(home, None, environ=env)
        key_file, key_command = overrides.vault_key(values)
        vaultkey.open(home, key_file=key_file, key_command=key_command, environ=env, terminal=False)
    except (sealed.Refused, overrides.Refused, paths.Refused) as refused:
        why = str(refused).removeprefix("error: ")
        named = ""
        if not asked.vault_key_file:
            line = Line("mcp", {"vault_key_file": PLACEHOLDER})
            named = said(". Or name the file that holds its key: {mcp}", {"mcp": line})
        raise Refused(
            f"error: a run the server starts, with no terminal, could not open the fleet's vault: {why}{named}"
        ) from None


def _arguments(asked: Asked, root: Path, base: Path, python: str, environ: Mapping[str, str]) -> list[str]:
    from claude_vm.fleet import paths

    path = environ.get("PATH", "")
    home = paths.home(root, _without_export(asked, environ))
    program = base / "tools" / "aw" if paths.kind(root, environ) == "installed" else root / "aw"
    words = [
        f"--checkout={base}",
        f"--python={python}",
        f"--path={path}",
        f"--home={environ.get('HOME', '')}",
    ]
    given = (
        ("data-home", environ.get("XDG_DATA_HOME", "")),
        ("claude-config-dir", environ.get("CLAUDE_CONFIG_DIR", "")),
        ("attended", asked.attended),
    )
    words += [f"--{name}={value}" for name, value in given if value]
    words += ["--any-branch"] if asked.any_branch else []
    words += [f"--browser={asked.browser}"] if asked.browser else []
    words += [f"--device={asked.device}"] if asked.device else []
    words += [f"--program={program}", f"--fleet-home={home.root}", f"--state={home.state}"]
    own = (("vault-key-file", asked.vault_key_file), *_folders(environ))
    return words + [f"--{name}={value}" for name, value in own if value]


def _folders(environ: Mapping[str, str]) -> list[tuple[str, str]]:
    """The terminal's config and state folders, by the folder above the program's, where they are not the defaults."""
    from claude_vm.fleet import paths

    given, default = paths.installed(environ), paths.installed({"HOME": environ.get("HOME", "")})
    named = ((0, "config-home"), (1, "state-home"))
    return [(name, str(given[at].parent)) for at, name in named if given[at] != default[at]]


def _show(scope: str, command: list[str], out: TextIO) -> None:
    quoted = " ".join(printer.quoted(word) for word in command)
    print(f"claude mcp add --scope {scope} --transport stdio {NAME} -- {quoted}", file=out)
    print("\nFor Claude Desktop, in claude_desktop_config.json (a person is at its screen, so --attended=1):", file=out)
    args = command[1:]
    args += [] if any(word.startswith("--attended=") for word in args) else ["--attended=1"]
    print(json.dumps({"mcpServers": {NAME: {"command": command[0], "args": args}}}, indent=2), file=out)


def _add(
    claude: str,
    scope: str,
    where: Path,
    shown: str,
    command: list[str],
    environ: Mapping[str, str],
    out: TextIO,
    err: TextIO,
) -> int:
    found = _run([claude, "mcp", "get", NAME], where, environ).returncode == 0
    replaced = found and _run([claude, "mcp", "remove", "--scope", scope, NAME], where, environ).returncode == 0
    added = _run([claude, "mcp", "add", "--scope", scope, "--transport", "stdio", NAME, "--", *command], where, environ)
    if added.returncode != 0:
        err.write(added.stdout + added.stderr)
        return EXITS["refused"]
    if _run([claude, "mcp", "get", NAME], where, environ).returncode != 0:
        raise Refused(
            said(
                "error: claude mcp add said it added {name}, but claude mcp get does not find it: another Claude Code"
                " session may have saved ~/.claude.json at the same moment. Run {mcp} again.",
                {"name": NAME, "mcp": Line("mcp")},
            )
        )
    instead = ", in place of the one registered before" if replaced else ""
    projects = "every project" if scope == "user" else str(where)
    print(
        f"The {NAME} MCP server runs {shown}{instead}, for {projects}. Sessions started from now on have it; /mcp in"
        " one shows it.",
        file=out,
    )
    print(_rules(), file=out)
    return EXITS["done"]


def _rules() -> str:
    reads = [f'"mcp__{NAME}__{name}"' for name in READS]
    asked = [f'"mcp__{NAME}__{name}"' for name in ASKED]
    by_hand = {verb: printer.as_aw(Line(verb, host_flag="")) for verb in BY_HAND}
    bash = [f'"Bash({by_hand[verb]}:*)"' for verb in BY_HAND]
    intro = said(
        "\nClaude Code's permission rules decide what runs unasked: without an ask rule, auto mode alone decides\n"
        "whether an agent deploys, signs in or opens a VM. These let the tools that only read run, ask before the\n"
        "rest, and ask before an agent runs {destroy}, {release} or {settings} itself through Bash; add them to"
        " ~/.claude/settings.json:\n",
        by_hand,
    )
    allow = [", ".join(reads[at : at + 3]) for at in range(0, len(reads), 3)]
    ask = [", ".join(asked[:3]), ", ".join([*asked[3:], *bash])]
    return "\n".join(
        (
            intro,
            '  "permissions": {',
            '    "allow": [' + ",\n              ".join(allow) + "],",
            '    "ask": [' + ",\n            ".join(ask) + "]",
            "  }",
        )
    )
