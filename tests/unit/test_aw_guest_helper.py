"""The helper, one script sent on a machine's standard input (lib/claude_vm/guest/bundle.py and guest/helper/;
docs/architecture/engine/10-guest.md §16.10).

- Its sources: each parses as Python 3.10 and imports nothing but the standard library and the script's own modules;
  `sources()` reads the probe's five files from guest/helper/, whatever the working directory, and no function of
  lib/claude_vm/ names a module_utils folder (a scan, with its samples).
- The script: one text under 200 KB, itself Python 3.10, behind its mark's line with its length. Run by `python3 -I -B
  -c <bootstrap>` against today's stand-in VMs (tests/unit/test_status_vms.py's), it prints the bootstrap's first line,
  then byte for byte the document today's `reach.probe_script` prints for the same ask, and changes nothing there; sent
  through B3's runner to F30's stand-in machine, likewise. What comes before its mark's line is dropped and never
  executed; what comes after it is the verb's own standard input, read whole and never compiled. A verb it does not
  know, a word too many or an ask of another shape is one line and exit status 2; what cannot travel as JSON is refused
  before anything is made.
- Its floor, Python 3.10 (the owner's answer to review 25): the script run on a Python 3.10 - this computer's
  python3.10, or `python:3.10-slim` under docker where it is pulled (a lane), the test skipped and saying so where
  neither is - which parses every carried file with its own parser and finds every import in its own standard library;
  and ruff's rules that would write past 3.10 kept off the helper's folder. bundle.FLOOR is that floor, refused below
  by the script's first lines, before any source is compiled, in syntax the oldest parser ast holds takes: one
  document of the version, exit status 3, and any Python from the floor up runs on (a stand-in sys, in-process).
- The invariant with a test of its own: the rule aw status rests on holds over the whole bundle. At run time, the
  script started by a test-only bootstrap that first sets an audit hook (PEP 578) recording every program started,
  every file opened, every file-system write, every socket and every signal sent of the machine's Python: each program
  one of `ALLOWED`'s reads or git_checkouts.py's, each open without a flag that writes, no write, no socket, no signal.
  And statically, over each carried file: the functions that start a program named, with what each starts, those the
  probe never reaches among them; the functions that reach past the machine's files and programs (a socket, a signal,
  ctypes) named likewise, alive's os.kill alone, reached from running_claude alone - each call read as it is spelt and
  as what the name an import bound stands for (from os import kill as k: os.kill); today's rule over the probe's own
  literal reads; git's reads by their subcommand; and every open a read. The probe's root branch (a fork that becomes
  the machine's user) is held by the static rule alone: a test runs as no root.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import io
import json
import os
import pwd
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
import tomllib
from aw_machine import filed, machine, ssh_stand_in, target, unbounded
from harness import REPO, _executable, _json_lines
from hypothesis import example, given
from hypothesis import strategies as st
from test_status_vms import CASES, EDITORS, _calls, _files, _vms

from claude_vm.fleet import paths
from claude_vm.guest import bundle, reader
from claude_vm.guest.helper import keylines_read, marker_read
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner
from claude_vm.status import reach

LIB = REPO / "lib" / "claude_vm"
HELPER = LIB / "guest" / "helper"
PROBE = "ansible.module_utils.status_probe"
# The bound the card sets on the script's size.
MOST = 200 * 1024
# The bootstrap's first line, as a machine prints it.
STARTED = (bundle.STARTED + "\n").encode()
# Lines in front of the script, as sudo -S leaves a password's where it asks for none: the mark inside one, and carriage
# returns, which Python reads as line breaks, around a line that does not parse; the mark without its length, with
# one that is no number, behind a word; a line with no newline of its own; bytes that are no UTF-8. Executed, Python's
# SyntaxError would say one back.
BEFORE = (
    f"never said\r{bundle.MARK}\rx = (\r".encode(),
    f"{bundle.MARK}\nnever said = (\n".encode(),
    f"{bundle.MARK} 12x\nnever said = (\n".encode(),
    f"x{bundle.MARK} 12\nnever said = (\n".encode(),
    b"never said = (",
    b"never said \xff\xfe = (\n",
)
# What names a program a script's own lines or the dispatcher could start, by the dotted name a call is read as.
STARTERS = (
    "subprocess",
    "os.system",
    "os.popen",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
    "os.fork",
    "pty",
    "multiprocessing",
    "webbrowser",
    "Popen",
)
# The helper's floor: the oldest Python a machine's python3 may be (the owner's answer to review 25, F1.md 2), and where
# its interpreter is found where this computer has no python3.10 of its own: that image, already pulled, run with no
# network. On a lane: docker pull python:3.10-slim.
FLOOR = (3, 10)
IMAGE = "python:3.10-slim"
# The installed program run on the floor from its text on standard input, framed by its length, its entry after it.
LOADED = (
    "import sys; b = sys.stdin.buffer; n = int(b.readline()); "
    "exec(compile(b.read(n), 'installed', 'exec'), {'__name__': '__main__'})"
)
VERBS_SAID = (
    "the verbs are account-drop, account-end, account-keys, account-make, base-read, bootstrap-make, "
    "claude_config_carry, claude_config_info, claude_sessions_copy, claude_sessions_info, clones, export, "
    "git_checkouts_info, git_sync_apply, git_sync_info, keylines-add, keylines-connection, keylines-files, "
    "keylines-list, keylines-only, keylines-remove, marker-drop, marker-look, marker-read, marker-remove, "
    "marker-swap, marker-write, present, probe, reader-drop, reader-make, run-hold, sessions-end, signin-complete, "
    "signin-end, signin-start, signin-watch"
)
# ruff's rules that would write the helper's folder past FLOOR, which lib/**'s py313 would otherwise apply there.
PAST_THE_FLOOR = {"UP017", "B905"}

# Each function of a carried file that starts a program, by the module the script defines the file under, with what it
# starts: what the probe reaches, held at run time to ALLOWED's reads and git's (test_the_bundle_s_run_...), and what it
# never reaches, held there too, since none of it is a read either list names.
STARTING_FUNCTIONS = {
    (PROBE, "Commands.run_command"): "git's reads for git_checkouts.py, each of GIT_READS",
    (PROBE, "run"): "every read of ALLOWED but apt's, whose literal argument lists today's rule holds",
    (PROBE, "upgrades"): "apt-get's simulation, ALLOWED's first read",
    (PROBE, "probe"): "a fork of itself, as root alone, which becomes the machine's user for the user's reads:"
    " no program",
    ("ansible.module_utils.agent_warehouse", "process_argv"): "ps, one pid's argument list for the session modules:"
    " the probe never reaches it, and ps is no read of ALLOWED's",
}
# What in a carried file reaches past the machine's files and programs - a socket, a signal sent, a library loaded -
# each a module, or a name of os's, as _starts reads STARTERS but by the whole of a dotted name.
REACHERS = (
    "socket",
    "socketserver",
    "ssl",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "imaplib",
    "poplib",
    "xmlrpc",
    "asyncio",
    "selectors",
    "signal",
    "ctypes",
    "mmap",
    "os.kill",
    "os.killpg",
)
# Each function of a carried file that reaches past them, with what it reaches: none the probe reaches, which the audit
# holds at run time too.
REACHING_FUNCTIONS = {
    ("ansible.module_utils.agent_warehouse", "alive"): "os.kill(pid, 0), whether a pid lives, for running_claude alone,"
    " which the probe never reaches (NEVER_REACHED)",
}
# Functions of a carried file the probe never reaches, which start a program or run one through another, each with
# why: none of what they run is a read of ALLOWED's or GIT_READS', so a run that reached one would fail the audit.
NEVER_REACHED = {
    ("ansible.module_utils.agent_warehouse", "process_argv"): "ps, for running_claude",
    ("ansible.module_utils.agent_warehouse", "running_claude"): "whether a pid is a claude, for the session modules",
    ("ansible.module_utils.git_checkouts", "overwrites"): "git diff, for aw code's fast-forward: the probe asks no"
    " target",
}
# git's reads as git_checkouts.py makes them for the probe, by subcommand, with the words a subcommand that also writes
# must be followed by (config, stash, worktree): test_status_work.py holds the work's. diff is overwrites', never the
# probe's.
GIT_READS: dict[str, tuple[str, ...] | None] = {
    "rev-parse": None,
    "config": ("--get", "--get-all"),
    "status": None,
    "symbolic-ref": None,
    "for-each-ref": None,
    "rev-list": None,
    "stash": ("list",),
    "worktree": ("list",),
}
NOT_THE_PROBES = {"diff": "overwrites', for aw code's fast-forward"}
# The audit events the test's bootstrap records (PEP 578): each way a Python starts a program, opens a file, or writes
# to the file system.
STARTING = (
    "subprocess.Popen",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.system",
    "os.fork",
    "os.forkpty",
    "os.startfile",
)
WRITING = (
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.mkdir",
    "os.symlink",
    "os.link",
    "os.chmod",
    "os.chown",
    "os.chflags",
    "os.truncate",
    "os.utime",
    "os.mkfifo",
    "os.mknod",
    "shutil.copyfile",
    "shutil.copymode",
    "shutil.copystat",
    "shutil.copytree",
    "shutil.move",
    "shutil.rmtree",
)
# And each way it reaches past the machine's files and programs: a socket made, bound, connected or sent through, a
# name looked up, a signal sent, a library loaded.
REACHING = (
    "socket.__new__",
    "socket.bind",
    "socket.connect",
    "socket.sendto",
    "socket.sendmsg",
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
    "os.kill",
    "os.killpg",
    "signal.pthread_kill",
    "ctypes.dlopen",
)
WATCHED = ("open", *STARTING, *WRITING, *REACHING)
# The flags of an open that may write.
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
# The properties the probe reads of Remote Control's units, as status/found.py and the probe name them.
UNIT_KEYS = ("LoadState", "ActiveState", "SubState", "NRestarts", "Result", "StateChangeTimestamp")


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "status", "status alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


def _asked(home: Path, system: Path) -> dict:
    """What aw status asks a VM's probe for, in the shape cli/status_inputs.py's load gives it, for a stand-in whose
    home and system files are home and system: every read, but apt's simulation, which would run this computer's apt."""
    return {
        "user": pwd.getpwuid(os.getuid()).pw_name,
        "limit": 25,
        "system": {"root": str(system), "upgrades": False, "timeout": 5, "editors": EDITORS, "known": {}},
        "claude": {"unit": "claude-remote-control"},
        "github": {"marker": str(home / ".config" / "agent-warehouse" / "gh-login")},
        "work": {"dir": str(home / "projects")},
        "tailscale": {
            "wanted": True,
            "foreign": [str(home / "foreign" / "tailscaled")],
            "marker": str(home / "markers" / "tailscale-installed"),
            "joined": str(home / "markers" / "tailscale-joined"),
        },
    }


def _ran(argv: list[str], text: str | bytes, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    """argv run with text on its standard input, as a machine's python3 is sent a script; env, where given, its whole
    environment."""
    given = text.encode() if isinstance(text, str) else text
    return subprocess.run(argv, input=given, capture_output=True, timeout=120, check=False, env=env)


def _today(python: str) -> list[str]:
    """How status's engine runs its probe on a VM: reach.py's own words."""
    return [python, "-I", "-B", "-c", reach.BOOTSTRAP]


def _carried(text: str) -> dict[str, str]:
    """The sources a script carries, by the name it defines each under, read back out of its text."""
    loops = [
        node
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.For) and isinstance(node.target, ast.Tuple) and isinstance(node.iter, ast.Call)
    ]
    assert len(loops) == 1, ast.dump(ast.parse(text))
    (literal,) = loops[0].iter.args
    return dict(json.loads(literal.value))


def _dotted(node: ast.AST) -> str:
    """A name or an attribute as its dotted text, '' for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return f"{inner}.{node.attr}" if inner else ""
    return ""


def _named(source: str) -> list[str]:
    """Each name source imports, or reads as a name or attribute, dotted."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names += [node.module or "", *(f"{node.module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, (ast.Name, ast.Attribute)):
            names.append(_dotted(node))
    return names


def _starts(source: str) -> list[str]:
    """What in source names a way to start a program: an import of one, or a name or attribute read as one."""
    return [name for name in _named(source) if any(name == s or name.startswith((f"{s}.", s)) for s in STARTERS)]


def _reaches(source: str) -> list[str]:
    """What in source names a way to reach past the machine's files and programs (REACHERS): an import of one, or a
    name or attribute read as one, by the whole of its dotted name."""
    return [name for name in _named(source) if any(name == r or name.startswith(f"{r}.") for r in REACHERS)]


def _imports(source: str) -> list[tuple[int, str]]:
    """Each import of source, by its level (0, absolute) and its module's whole name."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(0, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append((node.level, node.module or ""))
    return found


def _imported(source: str) -> list[str]:
    """Each module source imports, and each name it imports from one, by its whole dotted name."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            found += [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
    return found


def _carried_probe() -> types.ModuleType:
    """The probe as the script carries it, made a module here: its imports are today's module_utils, which conftest.py
    puts on ansible.module_utils' path."""
    source = _carried(bundle.script(["probe"], {}))[PROBE]
    module = types.ModuleType("carried_status_probe")
    exec(compile(source, "carried_status_probe", "exec"), module.__dict__)
    return module


def _vm(tmp_path: Path, name: str) -> tuple[str, Path]:
    """One of today's stand-in VMs, made for the case name: its interpreter and its home."""
    hosts = _vms(tmp_path / "vms", {name: CASES[name]})
    return str(hosts[name]["ansible_python_interpreter"]), tmp_path / "vms" / name


# ---------------------------------------------------------------- its sources ----


def test_every_source_of_the_helper_is_python_3_10_and_imports_the_standard_library_alone() -> None:
    packed = bundle.sources()
    own = {*bundle.PACKAGES, *packed}
    assert list(packed) == [f"ansible.module_utils.{name}" for name in bundle.PROBE] + [bundle.DISPATCHER]
    for name, source in packed.items():
        ast.parse(source, feature_version=FLOOR)
        outside = [
            (level, module)
            for level, module in _imports(source)
            if level or (module not in own and module.split(".")[0] not in sys.stdlib_module_names)
        ]
        assert outside == [], (name, outside)
    for verb in bundle.MODULES:
        packed = bundle.sources(verb)
        own = {*bundle.PACKAGES, *packed}
        for name, source in packed.items():
            ast.parse(source, feature_version=FLOOR)
            outside = [
                (level, module)
                for level, module in _imports(source)
                if level or (module not in own and module.split(".")[0] not in sys.stdlib_module_names)
            ]
            assert outside == [], (verb, name, outside)
    # The helper's own files on disk, the package's __init__ too: none imports claude_vm, which is not on a machine.
    for path in sorted((LIB / "guest" / "helper").glob("*.py")):
        ast.parse(path.read_text(), feature_version=FLOOR)
        assert [module for _, module in _imports(path.read_text()) if module.split(".")[0] == "claude_vm"] == []


def test_the_probe_s_sources_are_today_s_files_read_where_they_are_whatever_the_working_directory(
    tmp_path, monkeypatch
) -> None:
    # The same five, in the same order, as today's bundler packs: reach.probe_script is held equal to this one.
    assert bundle.PROBE == reach.SOURCES
    monkeypatch.chdir(tmp_path)
    packed = bundle.sources()
    for name in bundle.PROBE:
        assert packed[f"ansible.module_utils.{name}"] == (HELPER / f"{name}.py").read_text(encoding="utf-8")
        assert packed[f"ansible.module_utils.{name}"] == (reach.UTILS / f"{name}.py").read_text(encoding="utf-8")
    assert packed[bundle.DISPATCHER] == (HELPER / "main.py").read_text(encoding="utf-8")
    assert bundle.HELPER == HELPER.resolve()


def _module_utils_named(source: str) -> list[str]:
    """The function (or '' outside one) of each string source builds that names the folder module_utils as a part of a
    path - alone, as one of the parts a path is joined from, or within one - never a docstring or a string standing as
    a statement, and never a module's dotted name, ansible.module_utils."""
    found: list[str] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, ast.Expr) and isinstance(node.value, (ast.Constant, ast.JoinedStr)):
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "module_utils" in node.value.replace(os.sep, "/").split("/"):
                found.append(function)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(source), "")
    return found


def test_no_function_of_the_package_names_a_module_utils_folder() -> None:
    naming: dict[str, set[str]] = {}
    for path in sorted(LIB.rglob("*.py")):
        where = path.relative_to(REPO).as_posix()
        for function in _module_utils_named(path.read_text()):
            naming.setdefault(where, set()).add(function)
    # layer1.py names Ansible's setting module_utils once, a key of its configuration's plugin folders (PLUGIN_FOLDERS),
    # which it points at an empty folder of the run's own: a key, never the folder.
    layer1 = ast.parse((LIB / "guest" / "layer1.py").read_text())
    keys = [
        node.value
        for node in ast.walk(layer1)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "module_utils" in node.value.replace(os.sep, "/").split("/")
    ]
    assert keys == ["module_utils"]
    assert naming == {"lib/claude_vm/guest/layer1.py": {""}}


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ('UTILS = ROOT / "playbooks" / "module_utils"', [""]),
        ('def f():\n    return "playbooks/module_utils/probe.py"', ["f"]),
        ('def g(top):\n    return f"{top}/module_utils/x.py"', ["g"]),
        ('class C:\n    def h(self):\n        return Path("module_utils")', ["h"]),
        ('NAME = "ansible.module_utils.status_probe"', []),
        ('def i():\n    """Reads playbooks/module_utils."""', []),
        ('"playbooks/module_utils"', []),
    ],
)
def test_the_scan_sees_each_way_to_name_the_folder(source: str, found: list[str]) -> None:
    assert _module_utils_named(source) == found


# ---------------------------------------------------------------- the script ----


def test_the_script_is_one_text_under_200_kb_behind_its_length_and_itself_python_3_10() -> None:
    text = bundle.script(["probe"], _asked(Path("/home/dev"), Path("/")))
    assert isinstance(text, str) and len(text.encode("utf-8")) < MOST, len(text.encode("utf-8"))
    # Its mark's line, after a newline, says the length of what follows it, to the byte.
    head, body = text.split("\n", 2)[1], text.split("\n", 2)[2]
    assert text.startswith("\n") and head == f"{bundle.MARK} {len(body.encode('utf-8'))}", head
    assert text.isascii() and bundle.frame(body) == text
    assert repr(bundle.LINE) in bundle.BOOTSTRAP and repr(bundle.STARTED) in bundle.BOOTSTRAP
    ast.parse(text, feature_version=FLOOR)
    ast.parse(bundle.BOOTSTRAP, feature_version=FLOOR)
    # Every source whole, as sources() read it, and nothing of the verb or the ask on the command line.
    assert list(_carried(text).items()) == list(bundle.sources().items())
    assert bundle.command() == ["/usr/bin/python3", "-I", "-B", "-c", bundle.BOOTSTRAP]
    assert "probe" not in bundle.BOOTSTRAP and "/home/dev" not in bundle.BOOTSTRAP


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_script_prints_today_s_document_on_today_s_stand_in_vms_and_changes_nothing(tmp_path, name) -> None:
    python, home = _vm(tmp_path, name)
    asked = _asked(home, home / "system")
    before = _files(tmp_path / "vms")
    new = _ran(bundle.command(python), bundle.script(["probe"], asked))
    assert (new.returncode, new.stderr) == (0, b""), new.stderr.decode()[-3000:]
    assert _files(tmp_path / "vms") == before
    old = _ran(_today(python), reach.probe_script(asked))
    assert (old.returncode, old.stderr) == (0, b""), old.stderr.decode()[-3000:]
    # The bootstrap's own line, then today's document, byte for byte.
    assert new.stdout == STARTED + old.stdout
    # A document of every read, none failed: two runs that failed alike would be equal too.
    lines = [json.loads(line) for line in new.stdout.decode().splitlines()]
    assert lines[:2] == [{"helper": "started"}, {"started": True}] and len(lines) == 3, lines
    user, root = lines[-1]["user"], lines[-1]["root"]
    assert set(user) == {"system", "claude", "github", "work"} and set(root) == {"tailscale"}, lines[-1]
    assert not [part for part in (*user.values(), *root.values()) if part.get("failed")], lines[-1]
    assert user["system"]["os"] == "Ubuntu 24.04.3 LTS" and user["system"]["unread"] == {}, user["system"]
    expected = {
        "ready": (True, "pat", f"nodekey:{CASES['ready']['marker']}", 0),
        "fresh": (False, "", "", 1),
        "down": (True, "", "", 0),
    }[name]
    found = (user["claude"]["login"], user["github"].get("kind", ""), root["tailscale"]["joined"])
    assert (*found, len(user["work"]["checkouts"])) == expected, lines[-1]
    assert user["system"]["reboot_required"] is (name == "down")


@pytest.mark.parametrize("before", BEFORE, ids=range(len(BEFORE)))
def test_what_comes_before_the_mark_s_line_is_dropped_never_executed(tmp_path, before) -> None:
    python, home = _vm(tmp_path, "ready")
    text = bundle.script(["probe"], _asked(home, home / "system")).encode()
    plain = _ran(bundle.command(python), text)
    behind = _ran(bundle.command(python), before + text)
    assert (plain.returncode, behind.returncode, behind.stderr) == (0, 0, b""), behind.stderr.decode()[-3000:]
    assert behind.stdout == plain.stdout
    assert b"never said" not in behind.stdout + behind.stderr


# A verb's body for the bootstrap alone (frame): what follows the script on standard input, written back whole.
ECHO = "import sys\nsys.stdout.flush()\nsys.stdout.buffer.write(sys.stdin.buffer.read())\n"
# What a verb may be handed after the script: any bytes, a NUL, a line that is the mark's, and a line that is no Python.
AFTER = b"\x00binary\xff\n" + f"\n{bundle.MARK} 5\nnever said = (\n".encode() + b"no newline at its end"


def test_what_follows_the_script_is_the_verb_s_own_standard_input_read_whole() -> None:
    ran = _ran(bundle.command(sys.executable), bundle.frame(ECHO).encode() + AFTER)
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr
    assert ran.stdout == STARTED + AFTER


def test_a_line_after_the_script_that_is_no_python_is_never_compiled_or_said() -> None:
    # The dispatcher's refusal, so that no probe runs: the line after the script is never Python's to say back.
    trailing = b"\nnever said carried file line = (\n"
    ran = _ran(bundle.command(sys.executable), bundle.script(["nosuch"], {}).encode() + trailing)
    assert (ran.returncode, ran.stdout) == (2, STARTED), ran
    assert ran.stderr.decode() == f'helper: no verb "nosuch": {VERBS_SAID}\n'


@pytest.mark.parametrize(
    "given",
    [
        b"",
        b"print('never said')\n",
        f"\n{bundle.MARK} 999\nprint('never said')\n".encode(),
        f"\n{bundle.MARK} 0\n".encode(),
        f"\n{bundle.MARK}\nprint('never said')\n".encode(),
    ],
    ids=["nothing", "no mark", "shorter than its length", "empty", "no length"],
)
def test_no_whole_script_is_one_line_and_exit_2_with_nothing_executed(given: bytes) -> None:
    ran = _ran(bundle.command(sys.executable), given)
    assert (ran.returncode, ran.stdout) == (2, STARTED), ran
    assert ran.stderr.decode() == "helper: no whole script on standard input\n"


@pytest.mark.parametrize(
    ("entry", "asked", "said"),
    [
        (["nosuch"], {}, f'helper: no verb "nosuch": {VERBS_SAID}'),
        (["bad\nverb"], {}, f'helper: no verb "bad\\nverb": {VERBS_SAID}'),
        (["probe", "more"], {}, "helper: probe takes no words"),
        (["probe"], ["user", "dev"], "helper: probe is asked for a JSON object"),
        (["probe"], None, "helper: probe is asked for a JSON object"),
    ],
)
def test_a_verb_it_does_not_take_is_one_line_and_exit_2_with_nothing_run(entry, asked, said) -> None:
    ran = _ran(bundle.command(sys.executable), bundle.script(entry, asked))
    assert (ran.returncode, ran.stdout, ran.stderr.decode()) == (2, STARTED, f"{said}\n")


def test_the_installed_program_is_python_3_10_holds_every_verb_and_reads_its_entry_as_the_bootstrap_reads_a_script(
    tmp_path,
) -> None:
    program = bundle.installed()
    ast.parse(program, feature_version=FLOOR)
    assert program.startswith(f"#!{bundle.PYTHON} -IB\n")
    assert bundle.INSTALLED == "/usr/local/lib/agent-warehouse/helper"
    for verb in bundle.VERBS:
        for name, source in bundle.sources(verb).items():
            assert json.dumps(json.dumps(source))[1:-1] in program, (verb, name)
    path = tmp_path / "helper"
    path.write_text(program)
    # No verb on its command line; then one it does not take, after a password's line, as sudo -S leaves one.
    alone = _ran([sys.executable, "-I", "-B", str(path)], bundle.entry([], {}))
    assert (alone.returncode, alone.stdout) == (2, STARTED), alone
    assert alone.stderr.decode() == "helper: no verb, or no whole entry on standard input\n"
    ran = _ran(bundle.command(sys.executable, str(path), "nosuch"), "a password\n" + bundle.entry([], {}))
    said = f'helper: no verb "nosuch": {VERBS_SAID}\n'
    assert (ran.returncode, ran.stdout, ran.stderr.decode()) == (2, STARTED, said), ran


def test_the_installed_program_reads_under_a_bound_and_a_limit(tmp_path) -> None:
    """Card L14 (X23b): given the sudoers rule's words, the installed program's probe is the held one, which refuses an
    input it does not take with nothing read; what comes before its mark past BEFORE_MOST is no entry, nor a frame past
    ENTRY_MOST; and held open with nothing sent it ends at its limit (1 s here, INSTALLED_SECONDS's seam)."""
    path = tmp_path / "helper"
    path.write_text(bundle.installed(seconds=1))
    program = [sys.executable, "-I", "-B", str(path), "probe"]
    held = _ran([*program, "alice", "/home/alice/projects"], bundle.entry([], {"user": "root"}))
    assert (held.returncode, held.stdout) == (2, STARTED), held
    assert held.stderr.decode() == "helper: probe: refused: it takes no user\n"
    long = _ran(program, "x" * bundle.BEFORE_MOST + "\n" + bundle.entry([], {}))
    assert (long.returncode, long.stdout) == (2, STARTED), long
    assert long.stderr.decode() == "helper: no verb, or no whole entry on standard input\n"
    held_open = subprocess.Popen(program, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert held_open.wait(10) == -signal.SIGALRM
    finally:
        held_open.kill()
        held_open.communicate()
    # A fourth start, for ENTRY_MOST alone: a frame past it is refused at once, its input still open, never read to the
    # limit's kill.
    past = subprocess.Popen(program, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert past.stdin is not None
        past.stdin.write(f"\n{bundle.MARK} {bundle.ENTRY_MOST + 1}\n".encode())
        past.stdin.flush()
        assert past.wait(10) == 2 and past.stderr is not None
        assert past.stderr.read() == b"helper: no verb, or no whole entry on standard input\n"
    finally:
        past.kill()
        past.communicate()


@pytest.mark.parametrize(
    ("entry", "asked"),
    [
        ("probe", {}),
        ([], {}),
        (["probe", 1], {}),
        (("probe", b"x"), {}),
        (["probe"], {"limit": float("nan")}),
        (["probe"], {"editors": {"a", "b"}}),
    ],
)
def test_what_cannot_travel_as_a_verb_and_json_is_refused_before_anything_is_made(entry, asked) -> None:
    with pytest.raises(ValueError, match=r"\Athe helper's entry|\Aeach word|\Awhat the helper is asked is JSON"):
        bundle.script(entry, asked)


def _over_ssh(job: jobs.Job, at: runner.Target, command: list[str], text: str) -> runner.Result:
    return asyncio.run(runner.run(job, at, command, text, runner.LIMITS, dict(os.environ)))


def test_the_script_sent_through_the_runner_prints_today_s_document(tmp_path, engine_guard, job) -> None:
    root = tmp_path / "machines"
    alpha = machine(root, "alpha", **CASES["ready"])
    filed(alpha)
    engine_guard.first_on_path(ssh_stand_in(root, [alpha]))
    asked = _asked(alpha.home, alpha.system)
    # The machine's own interpreter as today's stand-ins have it: this checkout's Python, its HOME the machine's home.
    python = str(alpha.home / "python")
    new = _over_ssh(job, target(alpha), bundle.command(python), bundle.script(["probe"], asked))
    old = _over_ssh(job, target(alpha), _today(python), reach.probe_script(asked))
    assert isinstance(new, runner.Done) and (new.status, new.said) == (0, ""), new
    assert isinstance(old, runner.Done) and new.lines == (bundle.STARTED, *old.lines), (new, old)
    document = json.loads(new.lines[-1])
    assert document["user"]["claude"]["login"] is True and document["user"]["github"]["kind"] == "pat", document
    # The verb and what it was asked travel inside the script: the line ssh was given holds the bootstrap alone.
    first = alpha.calls()[0]
    given = runner.argv(target(alpha), bundle.command(python))[1:]
    assert [*first["argv"][:-1], unbounded(first["argv"][-1])] == given
    assert not [word for word in first["argv"] if "probe" in word or str(alpha.system) in word], first["argv"]


# ---------------------------------------------------------------- the floor, run ----


def _floor_python(empty: Path) -> tuple[list[str], dict[str, str] | None]:
    """The words that start a Python of FLOOR, the rest of a command line after them, its standard input passed
    through, and the environment they are run with: IMAGE's under docker with no network, whose machine has nothing of
    this computer's; or this computer's python3.10, with a PATH of empty alone, so that the probe finds none of this
    computer's programs, nor the test's stand-ins. The test skipped, saying how to give it one, where neither is."""
    docker = shutil.which("docker")
    if docker and subprocess.run([docker, "image", "inspect", IMAGE], capture_output=True, timeout=60).returncode == 0:
        return [docker, "run", "--rm", "-i", "--network", "none", IMAGE, "python3"], None
    found = shutil.which("python3.10")
    if found:
        said = subprocess.run([found, "-I", "-c", "import sys; print(sys.version_info[:2])"], capture_output=True)
        if said.stdout.decode().strip() == str(FLOOR):
            empty.mkdir()
            return [found], {"PATH": str(empty)}
    pytest.skip(f"no Python {FLOOR[0]}.{FLOOR[1]} here: docker with {IMAGE} pulled (a lane), or python3.10 on PATH")


# Run on the floor's Python, the sources on its standard input: each compiled by that Python's own parser, and each
# module it imports, anywhere in it, either its standard library's or one the script defines. Its findings, as JSON.
FLOOR_CHECK = """
import ast, json, sys
sources = json.load(sys.stdin)
own = {"ansible", "ansible.module_utils", *sources}
found = []
for name, source in sources.items():
    tree = compile(source, name, "exec", ast.PyCF_ONLY_AST)
    compile(source, name, "exec")
    for node in ast.walk(tree):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom):
            names = [("." * node.level) + (node.module or "")]
        for module in names:
            if module not in own and module.split(".")[0] not in sys.stdlib_module_names:
                found.append([name, module])
print(json.dumps({"version": list(sys.version_info[:2]), "outside": found}))
"""


def test_the_helper_runs_on_python_3_10(tmp_path) -> None:
    floor, env = _floor_python(tmp_path / "empty")
    # Every carried file parses and compiles on the floor, and imports its standard library alone.
    for verb in ("probe", *bundle.MODULES):
        checked = _ran([*floor, "-I", "-B", "-c", FLOOR_CHECK], json.dumps(bundle.sources(verb)), env)
        assert (checked.returncode, checked.stderr) == (0, b""), (verb, checked.stderr.decode()[-3000:])
        assert json.loads(checked.stdout) == {"version": list(FLOOR), "outside": []}, verb
    on_floor = [*floor, *bundle.command("python3")[1:]]
    # Today's modules, run by their own main against basic.py's AnsibleModule: one whole document each.
    for verb, asked, key in (
        ("git_checkouts_info", {"paths": []}, "checkouts"),
        ("claude_sessions_info", {"path": "/nonexistent/.claude"}, "sessions"),
    ):
        ran = _ran(on_floor, bundle.script([verb], asked), env)
        assert (ran.returncode, ran.stderr) == (0, b""), (verb, ran.stderr.decode()[-3000:])
        lines = [json.loads(line) for line in ran.stdout.decode().splitlines()]
        assert lines[0] == {"helper": "started"} and len(lines) == 2, (verb, lines)
        assert lines[1][key] == [] and lines[1]["warnings"] == [] and "failed" not in lines[1], (verb, lines)
    # The probe, as root on a machine with nothing of the product's, its reads of what is there: one whole document.
    asked = {**_asked(Path("/nonexistent"), Path("/")), "user": "root"}
    probed = _ran(on_floor, bundle.script(["probe"], asked), env)
    assert (probed.returncode, probed.stderr) == (0, b""), probed.stderr.decode()[-3000:]
    lines = [json.loads(line) for line in probed.stdout.decode().splitlines()]
    assert lines[:2] == [{"helper": "started"}, {"started": True}] and len(lines) == 3, lines
    assert set(lines[-1]["user"]) == {"system", "claude", "github", "work"} and set(lines[-1]["root"]) == {"tailscale"}
    # What follows the script is the verb's, whole; a verb it does not know is refused in one line.
    echoed = _ran(on_floor, bundle.frame(ECHO).encode() + AFTER, env)
    assert (echoed.returncode, echoed.stdout, echoed.stderr) == (0, STARTED + AFTER, b"")
    refused = _ran(on_floor, bundle.script(["nosuch"], {}).encode() + b"\nnever said = (\n", env)
    assert (refused.returncode, refused.stdout) == (2, STARTED)
    assert refused.stderr.decode() == f'helper: no verb "nosuch": {VERBS_SAID}\n'


def test_the_held_probe_runs_on_python_3_10(tmp_path) -> None:
    """Card L14: helper/held.py, which bundle.sources leaves out, run on the floor both ways a reader's key runs it:
    the pinned script through an adopted machine's gate, and the installed program given the sudoers rule's words, its
    text sent ahead of its entry (LOADED), since no file reaches the floor's container and it is past an argument's
    length. Each takes one input whole and refuses one with nothing read: four starts, since a name past 3.10 in
    held.py's read, its refusal, the gate's frame or the installed program's held road each fails only its own."""
    floor, env = _floor_python(tmp_path / "empty")
    account = "nobody" if env is None else pwd.getpwuid(os.getuid()).pw_name
    words = [account, "/nonexistent/projects"]
    gate = [*floor, "-I", "-B", "-c", reader.code([bundle.pinned_digest()]), *words]
    program = [*floor, "-I", "-B", "-c", LOADED, "probe", *words]
    text = bundle.installed().encode()
    installed = f"{len(text)}\n".encode() + text
    taken = {"upgrades": False, "timeout": 1}
    for argv, ahead, first in ((gate, b"", []), (program, installed, [{"helper": "started"}])):
        take, refuse = (reader.sent(asked, gate=argv is gate).encode() for asked in (taken, {"user": "root"}))
        ran = _ran(argv, ahead + take, env)
        assert ran.returncode == 0, ran.stderr.decode()[-3000:]
        lines = [json.loads(line) for line in ran.stdout.decode().splitlines()]
        assert lines[: len(first) + 1] == [*first, {"started": True}] and set(lines[-1]) == {"user", "root"}, lines
        refused = _ran(argv, ahead + refuse, env)
        assert (refused.returncode, refused.stderr.decode()) == (2, "helper: probe: refused: it takes no user\n")


# The oldest Python ast.parse's feature_version holds: the script's own lines, read before any source is compiled, parse
# there, and hold no f-string, which no version gate of the parser refuses.
OLDEST = (3, 7)


def test_the_floor_is_the_python_the_helper_runs_on_and_refused_before_any_source_is_compiled() -> None:
    assert bundle.FLOOR == FLOOR and bundle.VERSION_PARTS == 3
    for text in (bundle.script(["claude_sessions_info"], {}), bundle.installed()):
        assert text.index(bundle.FLOOR_REFUSAL) < text.index("def _module("), text[:2000]
        tree = ast.parse(text, feature_version=OLDEST)
        assert not [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr)]
    assert bundle.script(["probe"], {}).split("\n", 3)[3].startswith(bundle.FLOOR_REFUSAL)


# The first Python with -I and re.fullmatch, which the bootstrap and the installed program read with.
FIRST_READ = (3, 4)


def test_what_runs_before_the_refusal_is_read_by_every_python_from_3_4() -> None:
    # Review 337, Later 4: a match indexed (3.6), an f-string (3.6) or json.loads of bytes (3.6) before the refusal
    # would end a 3.4 or 3.5 in a TypeError, never the floor's sentence.
    for text in (bundle.BOOTSTRAP, bundle.INSTALLED_RUN, bundle.FLOOR_REFUSAL):
        tree = ast.parse(text, feature_version=FIRST_READ)
        assert not [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr)], text
        assert not [
            node for node in ast.walk(tree) if isinstance(node, ast.Subscript) and _dotted(node.value) == "m"
        ], text
        loads = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and _dotted(node.func) == "json.loads"]
        assert not [node for node in loads if _dotted(node.args[0]) == "s"], text


@pytest.mark.parametrize(
    ("version", "said"),
    [
        ((3, 9, 6, "final", 0), '{"python": [3, 9, 6]}\n'),
        ((3, 0, 0, "final", 0), '{"python": [3, 0, 0]}\n'),
        ((3, 9, 99, "final", 0), '{"python": [3, 9, 99]}\n'),
        ((3, 10, 0, "alpha", 1), ""),
        ((3, 14, 2, "final", 0), ""),
        ((4, 0, 0, "final", 0), ""),
    ],
)
def test_a_python_below_the_floor_is_one_document_of_its_version_and_exit_3_and_any_other_runs_on(version, said):
    # The refusal's own seam: it reads the sys and json its script imported, here a stand-in sys of that version.
    machine = types.SimpleNamespace(version_info=version, stdout=io.StringIO(), exit=sys.exit)
    if not said:
        exec(bundle.FLOOR_REFUSAL, {"sys": machine, "json": json})
        assert machine.stdout.getvalue() == ""
        return
    with pytest.raises(SystemExit) as ended:
        exec(bundle.FLOOR_REFUSAL, {"sys": machine, "json": json})
    assert (ended.value.code, machine.stdout.getvalue()) == (bundle.BELOW, said)


def test_ruff_keeps_the_rules_that_write_past_the_floor_off_the_helper_s_folder() -> None:
    lint = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["ruff"]["lint"]
    assert PAST_THE_FLOOR <= set(lint["per-file-ignores"]["lib/claude_vm/guest/helper/**"])
    assert {"B", "UP"} <= set(lint["select"])


# ---------------------------------------------------------------- the rule status rests on, over the whole bundle ----


def _audited(record: Path) -> str:
    """BOOTSTRAP behind a first part of the test's own: an audit hook (PEP 578) that writes each event of WATCHED, with
    what it names, as a JSON line to record, opened before the hook is set."""
    return (
        "import json, os, sys; "
        f"_fd = os.open({str(record)!r}, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600); "
        f"_watched = frozenset({list(WATCHED)!r}); "
        "sys.addaudithook(lambda event, args: event in _watched"
        " and os.write(_fd, (json.dumps([event, args], default=repr) + chr(10)).encode())); "
        f"{bundle.BOOTSTRAP}"
    )


def _a_read(argv: list) -> bool:
    """Whether argv is one of ALLOWED's reads (a None there any word) or one of git's reads as git_checkouts.py makes
    them."""
    allowed = {tuple(one) for one in _carried_probe().ALLOWED}
    sized = [one for one in allowed if len(one) == len(argv)]
    if any(all(w is None or w == a for w, a in zip(one, argv, strict=True)) for one in sized):
        return True
    if argv[:3] != ["git", "--no-optional-locks", "-C"] or len(argv) < 5 or argv[4] not in GIT_READS:
        return False
    followed = GIT_READS[argv[4]]
    return followed is None or (len(argv) > 5 and argv[5] in followed)


def _events(record: Path) -> list[list]:
    """What the audit hook wrote, an [event, arguments] pair a line."""
    return _json_lines(record)


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_bundle_s_run_starts_only_allowed_reads_and_opens_every_file_to_read(tmp_path, name) -> None:
    python, home = _vm(tmp_path, name)
    record = tmp_path / "audit.log"
    before = _files(tmp_path / "vms")
    ran = _ran([python, "-I", "-B", "-c", _audited(record)], bundle.script(["probe"], _asked(home, home / "system")))
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    assert _files(tmp_path / "vms") == before
    events = _events(record)
    programs = [list(args[1]) for event, args in events if event == "subprocess.Popen"]
    # The hook saw the run: gh's read on every VM, and the files of the VM's system read.
    assert ["gh", "auth", "status", "--hostname", "github.com", "--json", "hosts"] in programs, programs
    opened = [str(args[0]) for event, args in events if event == "open"]
    assert any(path.startswith(str(home / "system")) for path in opened), opened
    assert [argv for argv in programs if not _a_read(argv)] == []
    if name == "fresh":
        assert any(argv[:3] == ["git", "--no-optional-locks", "-C"] for argv in programs), programs
    writes = [
        (event, args)
        for event, args in events
        if event == "open" and (not isinstance(args[2], int) or args[2] & WRITE_FLAGS)
    ]
    assert writes == []
    others = [(event, args) for event, args in events if event not in ("open", "subprocess.Popen")]
    assert [one for one in others if one[0] != "os.posix_spawn" or not _a_read(list(one[1][1]))] == []


def _ed25519(fill: int) -> str:
    """An ed25519 public key line of the test's own, `<type> <base64>`: the type's name and 32 bytes of fill."""
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([fill]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


def _fingerprint(line: str) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(line.split()[1])).digest()).decode().rstrip("=")


LISTED, ADDED, BY_HAND = _ed25519(1), _ed25519(2), _ed25519(3)


# The keys a test's authorized_keys is made of, by number, and each way a line may name one: whether sshd lets the key
# in by it, and the key another (by its second number) it lets in where the line names two.
KEYS = [_ed25519(fill) for fill in (1, 2, 3, 4)]
LINES = {
    "plain": ("{key} dev@mac", True, False),
    "options sshd reads": ('restrict,pty,no-user-rc,from="*.example.org" {key}', True, False),
    "a command": ('no-pty,command="echo a b" {key} dev@mac', True, False),
    "not yet expired": ('expiry-time="29991231" {key} later', True, False),
    "commented out": ("# {key}", False, False),
    "cert-authority": ("cert-authority {key} ca", False, False),
    "expired": ('expiry-time="20200101" {key} old', False, False),
    "expiry in other digits": ('expiry-time="\u0662\u0660\u0662\u0660\u0660\u0661\u0660\u0661" {key}', False, False),
    "principals": ('principals="dev" {key}', False, False),
    "an unknown option": ("no-pty,bogus {key}", False, False),
    "in another key's comment": ("{other} {key}", False, True),
    "in a quoted option": ('command="echo {key}",no-pty {other} quoted', False, True),
    "after a form feed": ("{other} note\f{key}", False, True),
    "after a line separator": ("{other} note\u2028{key}", False, True),
}
_LINE = st.tuples(st.sampled_from(sorted(LINES)), st.integers(0, len(KEYS) - 1), st.integers(0, len(KEYS) - 1))


@given(
    lines=st.one_of(st.none(), st.lists(_LINE, max_size=5)),
    listed=st.lists(st.integers(0, len(KEYS) - 1), unique=True, max_size=len(KEYS)),
)
@example(lines=[("after a form feed", 0, 2)], listed=[0, 2])
@example(lines=[("after a line separator", 0, 2)], listed=[0])
@example(lines=[("expiry in other digits", 0, 0)], listed=[0])
@example(lines=None, listed=[0, 1])
@example(lines=[], listed=[])
@example(lines=[("plain", 0, 0), ("plain", 3, 3)], listed=[0, 1])
def test_the_keys_read_names_each_listed_key_the_account_lacks_by_type_and_base64(lines, listed) -> None:
    """Card G50: aw status's read of the VM user's authorized_keys, against vm_ssh_public_keys as status_inputs sends
    them (`<type> <base64>`): a listed key is lacking unless a line lets it in as sshd reads the line (review 304's
    finding 7: a commented, cert-authority, expired or principals line, an option sshd does not read, a key in a
    comment or an option; review 308's: a line ends at a newline alone), and is named by its fingerprint, in the list's
    order. No file holds none."""
    held: set[int] = set()
    with tempfile.TemporaryDirectory() as home:
        if lines is not None:
            (Path(home) / ".ssh").mkdir()
            text = ""
            for kind, key, other in lines:
                form, lets_in, lets_other_in = LINES[kind]
                text += form.format(key=KEYS[key], other=KEYS[other]) + "\n"
                held |= {key} if lets_in else {other} if lets_other_in else set()
            (Path(home) / ".ssh" / "authorized_keys").write_text(text, encoding="utf-8")
        found = _carried_probe().authorized({"listed": [KEYS[one] for one in listed]}, home)
    assert found["missing"] == [_fingerprint(KEYS[one]) for one in listed if one not in held]


def test_the_keys_read_names_each_unlisted_key_line_once_and_counts_those_past_its_most(tmp_path) -> None:
    """Card J19, review 497's L4: each key line of the two default files whose key no list names, once a file and
    fingerprint, the first UNLISTED_MOST by name and how many more; a listed key's lines none of them. Card J19a: with
    no word of sshd's, the two default files, said (defaults); with sshd's words, those files alone."""
    probe = _carried_probe()
    lines = [_ed25519(fill) for fill in range(probe.UNLISTED_MOST + 3)]
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "authorized_keys").write_text("".join(f"{line}\n{line} again\n" for line in lines))
    (tmp_path / ".ssh" / "authorized_keys2").write_text(f"{lines[0]}\n")
    (tmp_path / ".ssh" / "third").write_text(f"{lines[2]}\n")
    found = probe.authorized({"listed": [lines[1]]}, str(tmp_path))
    named = [{"file": ".ssh/authorized_keys", "fingerprint": _fingerprint(line)} for line in lines if line != lines[1]]
    named.append({"file": ".ssh/authorized_keys2", "fingerprint": _fingerprint(lines[0])})
    most = {"missing": [], "unlisted": named[: probe.UNLISTED_MOST], "unlisted_more": 3}
    assert found == {**most, "defaults": True}, found
    told = {"files": [".ssh/authorized_keys2", "%h/.ssh/third"]}
    found = probe.authorized({"listed": [lines[1]], "sshd": told}, str(tmp_path))
    third = [{"file": ".ssh/authorized_keys2", "fingerprint": _fingerprint(lines[0])}]
    third.append({"file": "%h/.ssh/third", "fingerprint": _fingerprint(lines[2])})
    assert found == {"missing": [], "unlisted": third}, found
    stopped = {"files": [".ssh/authorized_keys2"], "defaults": True, "sshd_said": "'Match LocalPort' in configuration"}
    found = probe.authorized({"listed": [lines[1]], "sshd": stopped}, str(tmp_path))
    assert found == {"missing": [], "unlisted": third[:1], "defaults": True, "sshd_said": stopped["sshd_said"]}, found


def test_the_key_files_are_sshd_s_words_for_the_account_or_the_two_default_files_said(tmp_path, monkeypatch) -> None:
    """Card J19a: the probe asks sshd -T which files it reads for the account's sessions from the loopback; where sshd
    did not answer, the two default files, defaults true, and where root asked (review 508's M1), why in whole words,
    since sshd tells root alone: sshd's last line, its reason after any warning (review 514's L2 and L5). What sshd
    said is read by keylines_read's said_files, the keylines-files verb's own reading."""
    probe = _carried_probe()
    defaults = {"files": [".ssh/authorized_keys", ".ssh/authorized_keys2"], "defaults": True}
    for text, files in (
        ("Port 22\nAuthorizedKeysFile .ssh/a %h/b\n", {"files": [".ssh/a", "%h/b"]}),
        ("authorizedkeysfile none\nauthorizedkeyscommand /bin/keys\n", {"files": [], "command": True}),
        ("port 22\n", {"error": "sshd"}),
    ):
        assert keylines_read.said_files(text) == files, text
    log, said = tmp_path / "args", tmp_path / "said"
    said.write_text("port 22\nauthorizedkeysfile .ssh/authorized_keys %h/.ssh/third\nauthorizedkeyscommand none\n")
    stopped = "'Match LocalPort' in configuration but 'lport' not in connection test specification."
    warned = "/etc/ssh/sshd_config line 1: Deprecated option UsePrivilegeSeparation"
    (tmp_path / "stopped").write_text(f"{warned}\n{stopped}\n\n")
    for answer, files in (
        (f"cat '{said}'", {"files": [".ssh/authorized_keys", "%h/.ssh/third"]}),
        (f"cat '{tmp_path / 'stopped'}' >&2; exit 255", {**defaults, "sshd_said": f"sshd -T said: {stopped}"}),
    ):
        probe.SSHD = str(_executable(tmp_path / "sshd", f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\n{answer}\n"))
        assert probe.key_files("dev", True) == files, answer
        assert log.read_text().splitlines() == ["-T", "-C", "user=dev,host=127.0.0.1,addr=127.0.0.1"]
    # Not root, sshd's refusal is the one it gives anyone else, said by the line's reason alone.
    assert probe.key_files("dev", False) == defaults
    probe.SSHD = str(tmp_path / "gone")
    assert probe.key_files("dev", False) == defaults
    assert probe.key_files("dev", True) == {**defaults, "sshd_said": f"there is no {tmp_path / 'gone'}"}
    for rc, stdout, why in (
        (0, "port 22", "sshd -T named no file"),
        (-1, "", "sshd -T took longer than 4 s"),
        (1, "", "sshd -T ended with exit 1 and said nothing"),
    ):
        monkeypatch.setattr(
            probe, "run", lambda argv, rc=rc, stdout=stdout, **_: {"rc": rc, "stdout": stdout, "stderr": ""}
        )
        assert probe.key_files("dev", True) == {**defaults, "sshd_said": why}, why


def test_the_probe_as_root_asks_sshd_in_the_parent_before_the_fork_for_the_vm_user_s_account(monkeypatch) -> None:
    """Card J19a, review 508's H1: sshd tells root alone, so the probe's root parent asks sshd -T which files sshd
    reads for the VM user's account, before it forks the child that becomes the account, and hands the child sshd's
    words. Root here, in-process: euid 0, a made-up account, sshd, the fork, the child and its end stood in for (review
    514's L1). Where root's sshd -T fails, the child is handed why, as root's (review 514's M1)."""
    probe = _carried_probe()
    entry = pwd.struct_passwd(("made-up", "x", 54321, 54321, "", "/nonexistent", "/bin/sh"))
    done: list[object] = []
    stopped = "'Match LocalPort' in configuration but 'lport' not in connection test specification."

    class Ended(Exception):
        pass

    def child(given: pwd.struct_passwd, write_end: int, asked: dict) -> None:
        os.close(write_end)
        done.append(("child", given, asked["keys"]["sshd"]))

    def ended(status: int) -> None:
        done.append(("ended", status))
        raise Ended

    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam", lambda name: entry if name == "made-up" else pytest.fail(name))
    monkeypatch.setattr(os, "fork", lambda: done.append("fork") or 0)
    monkeypatch.setattr(os, "_exit", ended)
    monkeypatch.setattr(probe, "_as_the_user", child)
    sshd = [probe.SSHD, "-T", "-C", "user=made-up,host=127.0.0.1,addr=127.0.0.1"]
    defaults = {"files": [".ssh/authorized_keys", ".ssh/authorized_keys2"], "defaults": True}
    for answer, handed in (
        ({"rc": 0, "stdout": "authorizedkeysfile .ssh/authorized_keys %h/.ssh/third", "stderr": ""}, None),
        ({"rc": 255, "stdout": "", "stderr": stopped}, {**defaults, "sshd_said": f"sshd -T said: {stopped}"}),
    ):
        done.clear()
        monkeypatch.setattr(probe, "run", lambda argv, answer=answer, **_: done.append(argv) or answer)
        with pytest.raises(Ended):
            probe.probe({"user": "made-up", "limit": 25, "keys": {"listed": []}})
        handed = handed or {"files": [".ssh/authorized_keys", "%h/.ssh/third"]}
        assert done == [sshd, "fork", ("child", entry, handed), ("ended", 0)], done


def test_the_cloud_init_read_runs_its_one_allowed_read_once_and_hands_back_what_it_said(tmp_path) -> None:
    """Card G49: the new engine's configure asks cloud-init's own word on a converged VM, never waiting on it."""
    python, home = _vm(tmp_path, "ready")
    program = tmp_path / "vms" / "bin" / "cloud-init"
    program.write_text('#!/bin/sh\nprintf \'{"errors": ["%s"]}\\n\' "$*"\nexit 1\n')
    program.chmod(0o755)
    record = tmp_path / "audit.log"
    asked = {"user": pwd.getpwuid(os.getuid()).pw_name, "limit": 25, "cloud_init": {}}
    ran = _ran([python, "-I", "-B", "-c", _audited(record)], bundle.script(["probe"], asked))
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    said = json.loads(ran.stdout.decode().splitlines()[-1])["user"]["cloud_init"]
    assert said == {"rc": 1, "stdout": '{"errors": ["status --format json"]}', "stderr": ""}, said
    programs = [list(args[1]) for event, args in _events(record) if event == "subprocess.Popen"]
    assert [argv for argv in programs if argv[0] == "cloud-init"] == [["cloud-init", "status", "--format", "json"]]
    assert [argv for argv in programs if not _a_read(argv)] == []


@pytest.mark.parametrize(
    ("argv", "read"),
    [
        (["gh", "auth", "token", "--hostname", "github.com"], True),
        (["systemctl", "show", "claude-remote-control.service", "-p", ",".join(UNIT_KEYS)], True),
        (["systemctl", "show", "claude-remote-control.service", "-p", "ActiveState"], False),
        (["systemctl", "start", "claude-remote-control.service"], False),
        (["tailscale", "up"], False),
        (["ps", "-o", "args=", "-p", "1"], False),
        (["git", "--no-optional-locks", "-C", "/p", "status", "--porcelain"], True),
        (["git", "--no-optional-locks", "-C", "/p", "config", "--get-all", "remote.origin.url"], True),
        (["git", "--no-optional-locks", "-C", "/p", "config", "user.name", "x"], False),
        (["git", "--no-optional-locks", "-C", "/p", "stash", "list"], True),
        (["git", "--no-optional-locks", "-C", "/p", "stash", "pop"], False),
        (["git", "--no-optional-locks", "-C", "/p", "worktree", "add", "x"], False),
        (["git", "--no-optional-locks", "-C", "/p", "diff", "--name-status"], False),
        (["git", "-C", "/p", "status"], False),
        (["cloud-init", "status", "--format", "json"], True),
        (["cloud-init", "status", "--wait"], False),
        (["cloud-init", "clean"], False),
    ],
)
def test_a_read_is_one_of_allowed_s_or_git_s(argv: list[str], read: bool) -> None:
    assert _a_read(argv) is read


def _qualified(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    """Each function of tree by its dotted name within the file (Class.method), with its node."""
    found: list[tuple[str, ast.AST]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append((f"{prefix}{child.name}", child))
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return found


def _aliases(tree: ast.AST) -> dict[str, str]:
    """Each name an import of tree binds to another than its own, wherever in the file it is, with the dotted name it
    stands for: from M import n (as a) binds a, or n, to M.n; import M as a binds a to M."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            found |= {alias.asname or alias.name: f"{module}.{alias.name}".lstrip(".") for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {alias.asname: alias.name for alias in node.names if alias.asname}
    return found


def _resolved(called: str, aliases: dict[str, str]) -> str:
    """called, a dotted name, its first part the name an import bound it to."""
    first, dot, rest = called.partition(".")
    return f"{aliases[first]}{dot}{rest}" if first in aliases else called


def _starting_functions(source: str, scan=_starts) -> set[str]:
    """The innermost function of source (Class.method, '' outside one) around each call that starts a program, or that
    scan finds otherwise: by the callee as it is spelt, and as the name an import bound stands for (_aliases)."""
    found: set[str] = set()
    tree = ast.parse(source)
    aliases = _aliases(tree)

    def visit(node: ast.AST, function: str, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, f"{prefix}{child.name}", f"{prefix}{child.name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, function, f"{prefix}{child.name}.")
            else:
                if isinstance(child, ast.Call):
                    called = ast.unparse(child.func)
                    if scan(called) or scan(_resolved(called, aliases)):
                        found.add(function)
                visit(child, function, prefix)

    visit(tree, "", "")
    return found


def _callers(carried: dict[str, str], module: str, function: str) -> set[tuple[str, str]]:
    """Each function of the carried files around a call of module's function: by its name in module, or imported from
    it."""
    found = set()
    for name, source in carried.items():
        tree = ast.parse(source)
        imported = name == module or any(
            isinstance(node, ast.ImportFrom)
            and node.module == module
            and any(alias.name == function for alias in node.names)
            for node in ast.walk(tree)
        )
        if imported:
            found |= {(name, where) for where in _starting_functions(source, lambda called: called == function)}
        found |= {
            (name, where) for where in _starting_functions(source, lambda called: called == f"{module}.{function}")
        }
    return found


def test_each_carried_file_starts_a_program_only_where_it_is_named() -> None:
    carried = _carried(bundle.script(["probe"], {}))
    starting = {(module, function) for module, source in carried.items() for function in _starting_functions(source)}
    assert starting == set(STARTING_FUNCTIONS)
    defined = {(module, name) for module, source in carried.items() for name, _ in _qualified(ast.parse(source))}
    assert set(NEVER_REACHED) <= defined
    # The probe names none of what it never reaches, and asks git_checkouts.read no target, which overwrites is for.
    probe = carried[PROBE]
    assert [name for _, name in NEVER_REACHED if name in probe] == []
    assert 'read_checkout(commands, path, False, "", None, "", True)' in probe


def test_each_carried_file_reaches_past_the_machine_s_files_and_programs_only_where_it_is_named() -> None:
    carried = _carried(bundle.script(["probe"], {}))
    reaching = {
        (module, function) for module, source in carried.items() for function in _starting_functions(source, _reaches)
    }
    assert reaching == set(REACHING_FUNCTIONS)
    # None imports a module of REACHERS, or a name from one (os's kill), and the one that reaches is called by what the
    # probe never reaches alone.
    imported = [(module, name) for module, source in carried.items() for name in _imported(source)]
    assert [(module, name) for module, name in imported if _reaches(f"import {name}")] == []
    for module, function in REACHING_FUNCTIONS:
        callers = _callers(carried, module, function)
        assert callers and callers <= set(NEVER_REACHED), (function, callers)


def test_today_s_rule_holds_the_probe_s_literal_reads_and_git_s_by_subcommand() -> None:
    carried = _carried(bundle.script(["probe"], {}))
    source = carried[PROBE]
    # The copy is today's file, which test_status_vms.py and test_status_work.py hold; and today's rule, run over it.
    assert source == (HELPER / "status_probe.py").read_text(encoding="utf-8")
    probe = _carried_probe()
    allowed = {tuple(one) for one in probe.ALLOWED}
    literal, built = [], []
    for node in _calls(source, "run"):
        argv = node.args[0] if node.args else None
        if isinstance(argv, ast.List) and all(isinstance(element, ast.Constant) for element in argv.elts):
            literal.append(tuple(ast.literal_eval(argv)))
        elif argv is not None:
            built.append(ast.unparse(argv))
    assert literal and set(literal) <= allowed, set(literal) - allowed
    assert set(built) == {
        "[APT_GET, '-s', '-q', '-o', 'Debug::NoLocking=1', 'dist-upgrade']",
        "['systemctl', 'show', name, '-p', ','.join(UNIT_KEYS)]",
        "[SSHD, '-T', '-C', spec_for(account, None)]",
        "args",
        "argv",
    }, built
    for argv in allowed:
        assert not {"up", "down", "set", "login", "logout", "start", "stop", "restart", "install", "remove"} & set(
            argv
        ), argv
    # git's: each subcommand git_checkouts.py writes out, with the word after it where the subcommand also writes.
    git = ast.parse(carried["ansible.module_utils.git_checkouts"])
    subcommands = {}
    for node in ast.walk(git):
        if isinstance(node, ast.Call) and _dotted(node.func) == "_git" and len(node.args) > 2:
            sub = node.args[2]
            assert isinstance(sub, ast.Constant), ast.unparse(node)
            after = node.args[3].value if len(node.args) > 3 and isinstance(node.args[3], ast.Constant) else None
            subcommands.setdefault(sub.value, set()).add(after)
    assert set(subcommands) == set(GIT_READS) | set(NOT_THE_PROBES), subcommands
    for sub, followed in GIT_READS.items():
        assert followed is None or subcommands[sub] <= set(followed), (sub, subcommands[sub])
    # The dispatcher and the script's own lines start nothing.
    assert _starts(carried[bundle.DISPATCHER]) == []
    assert _starts(bundle.script(["probe"], {})) == []


# The flags each carried file's os.open is given, by the module: the key lines' and the marker's readers', none of
# them a writer's.
OS_OPENS = {
    "ansible.module_utils.keylines_read": ("READING", "OPENING"),
    "ansible.module_utils.marker_read": ("READING",),
}


def test_each_carried_file_opens_every_file_to_read() -> None:
    for half in (keylines_read, marker_read):
        named = OS_OPENS[f"ansible.module_utils.{half.__name__.rpartition('.')[2]}"]
        assert not any(getattr(half, name) & WRITE_FLAGS for name in named)
    for module, source in _carried(bundle.script(["probe"], {})).items():
        for node in _calls(source, "open"):
            if getattr(node.func, "attr", "") == "fdopen":
                continue
            if _dotted(node.func) == "os.open":
                # §16.10
                flags = node.args[1] if len(node.args) > 1 else None
                assert isinstance(flags, ast.Name) and flags.id in OS_OPENS.get(module, ()), (module, ast.unparse(node))
                continue
            assert _dotted(node.func) == "open", (module, ast.unparse(node))
            modes = [arg.value for arg in node.args[1:2] if isinstance(arg, ast.Constant)] + [
                k.value.value for k in node.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)
            ]
            assert len(node.args) <= 2 and all(mode in ("r", "rb") for mode in modes), (module, ast.unparse(node))
            assert not [k.arg for k in node.keywords if k.arg == "mode" and not isinstance(k.value, ast.Constant)]
        writing = [
            ast.unparse(node)
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute)
            and _dotted(node)
            in {
                f"os.{name}"
                for name in (
                    "remove",
                    "unlink",
                    "rename",
                    "replace",
                    "mkdir",
                    "makedirs",
                    "rmdir",
                    "chmod",
                    "chown",
                    "truncate",
                    "utime",
                )
            }
        ]
        assert writing == [], (module, writing)


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import subprocess", ["subprocess"]),
        ("from subprocess import run", ["subprocess", "subprocess.run"]),
        ("os.system('x')", ["os.system"]),
        ("os.execvp('x', [])", ["os.execvp"]),
        ("import pty", ["pty"]),
        ("x = Popen", ["Popen"]),
        ("sys.modules['m'].main({})", []),
        ("exec(compile(s, 'n', 'exec'))", []),
    ],
)
def test_the_scan_sees_each_way_to_start_a_program(source: str, found: list[str]) -> None:
    assert sorted(set(_starts(source))) == sorted(found)


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import socket", ["socket"]),
        ("from socket import create_connection", ["socket", "socket.create_connection"]),
        ("socket.socket().connect(('127.0.0.1', 9))", ["socket", "socket.socket"]),
        ("os.kill(pid, 0)", ["os.kill"]),
        ("os.killpg(pid, 9)", ["os.killpg"]),
        ("import signal", ["signal"]),
        ("from urllib.request import urlopen", ["urllib.request", "urllib.request.urlopen"]),
        ("import ctypes", ["ctypes"]),
        ("thread.is_alive()", []),
        ("signals = 1", []),
        ("os.killed", []),
    ],
)
def test_the_scan_sees_each_way_to_reach_past_the_machine(source: str, found: list[str]) -> None:
    assert sorted(set(_reaches(source))) == sorted(found)


def test_the_callers_scan_finds_a_call_by_name_and_by_import() -> None:
    carried = {
        "m": "def alive(pid):\n    pass\ndef a():\n    alive(1)\n",
        "n": "from m import alive\ndef b():\n    alive(2)\ndef c():\n    thread.is_alive()\n",
        "o": "import m\ndef d():\n    m.alive(3)\n",
        "p": "def alive():\n    pass\ndef e():\n    alive()\n",
        "q": "from m import alive as living\ndef g():\n    living(4)\n",
    }
    assert _callers(carried, "m", "alive") == {("m", "a"), ("n", "b"), ("o", "d"), ("q", "g")}


@pytest.mark.parametrize(
    ("source", "scan", "found"),
    [
        ("from os import kill as _k\ndef f():\n    _k(1, 0)\n", _reaches, {"f"}),
        ("from os import kill\ndef f():\n    kill(1, 0)\n", _reaches, {"f"}),
        ("import os as o\ndef f():\n    o.killpg(1, 9)\n", _reaches, {"f"}),
        ("def f():\n    from signal import pthread_kill as p\n    p(1, 9)\n", _reaches, {"f"}),
        ("from socket import socket as s\nclass C:\n    def f(self):\n        s().connect(1)\n", _reaches, {"C.f"}),
        ("from subprocess import run as _r\ndef f():\n    _r(['x'])\n", _starts, {"f"}),
        ("import subprocess as sp\ndef f():\n    sp.Popen(['x'])\n", _starts, {"f"}),
        ("from os import execvp as e\ndef f():\n    e('x', [])\n", _starts, {"f"}),
        ("from os import path\ndef f():\n    path.join('a')\n", _reaches, set()),
        ("from os import path\ndef f():\n    path.join('a')\n", _starts, set()),
    ],
)
def test_the_scan_takes_a_name_an_import_bound_for_what_it_stands_for(source, scan, found) -> None:
    # Review 70's 3: from os import kill as _k, in the probe's root branch, which the static rule alone holds, passed.
    assert _starting_functions(source, scan) == found
