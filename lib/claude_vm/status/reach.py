"""How aw status reaches a VM: a connection, the probe (guest/helper/status_probe.py) on its standard input, its
answer read a line at a time.

Over OpenSSH: status's own options, the host key held to what this machine knows (cli/status_inputs.py's OWN_SSH),
then the person's vm_ssh_options, the port and the key, and BatchMode. Root through sudo (become_exe):
without a password first, and only where that is refused with the VM user's password, on standard input and never on
a command line, its line alone, the script only once Python says it runs; where sudo asks again first, that sudo is
ended by SIGKILL, its own process by the number its shell said, as the VM user, from a connection of its own, as
guest/remote.py's held session ends it, so a wrong password costs one failure where PAM counts them; a run reads a VM
once, so it is sent to that VM no more in the run. Where sudo cannot be had at all, as the VM user, Tailscale said
not to have been read.

What a VM sends is held to a size, a time and a shape, and is only ever data: its root chooses every byte.
"""

from __future__ import annotations

import json
import math
import os
import shlex
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    import subprocess

    from .model import Json, Record

REPO = Path(__file__).resolve().parents[3]
UTILS = REPO / "lib" / "claude_vm" / "guest" / "helper"
SOURCES = ("agent_warehouse", "git_checkouts", "keylines_read", "marker_read", "status_probe")
# What the probe's connection may take: a VM whose root sends more is cut off, and said as not read.
LINE_BYTES = 16 * 1024 * 1024
SECONDS = 45
CONNECT_SECONDS = 10
# How long a host may take to start the probe: a VM that takes a connection and then says nothing is not waited on.
START_SECONDS = 20
# How long end_all waits for its lock: a start under it takes a moment, and a lock a raise left held never ends the end.
TAKE_SECONDS = 2
# The script's first line. sudo -S reads the password up to its newline and leaves the rest; a sudo that asks for none
# leaves the password there too, so what starts the probe looks for this mark and drops whatever comes before it,
# never handing the password to Python, whose syntax error would say the line.
MARK = "#!status-probe"
BOOTSTRAP = f"import sys; d = sys.stdin.read(); exec(d[d.index({MARK!r}):])"
# How much of a connection's standard error is kept.
ERRORS_KEPT = 1 << 16
# What a VM's row says where sudo did not run the probe with the password (guest/remote.py's NOT_TAKEN and NOT_ENDED,
# short), before sudo's own words, so that the row's cut (model.FIELD_LIMIT) ends those alone.
NOT_TAKEN = "not sent again this run"
NOT_ENDED = "sudo not ended at its asking again, a second failure"

# The connections still open, each started and added in one step under the lock end_all takes (_attempt), as route.py
# starts its ssh (route._started), so that an end_all waiting for it (TAKE_SECONDS at most) never runs between the two;
# and _over, set by end_all: no connection is made after it.
_children = set()
_children_lock = threading.Lock()
_over = threading.Event()


def _no_number(text: str) -> NoReturn:
    raise ValueError(f"{text} is not a number")


def _finite(text: str) -> float:
    value = float(text)
    return value if math.isfinite(value) else _no_number(text)


def loads(text: str | bytes) -> Json:
    """JSON from a VM, directly or through its guest agent. Python's parser takes NaN and makes 1e999 infinity, which
    the int() of a count then raises on: a VM's root would end the whole report with one line. Neither is an answer."""
    return json.loads(text, parse_float=_finite, parse_constant=_no_number)


def end_all() -> None:
    """Every connection still open ended, and none made after: a run that is over waits for none of them. One being
    started meanwhile is waited for and ended with the rest, so that a run about to end at once (os._exit, which runs
    no thread's finally) leaves none to run on by itself. The interrupts are held off meanwhile (proc.py's hold), in
    this thread and in every thread of the probes' pools, which block them from their start (status/engine.py's _pool),
    so that a second Ctrl-C waits for the hold's end and never lands between the lock's take and the end's; and the
    lock is waited for TAKE_SECONDS at most, then the connections ended whether or not it was taken, so that a lock an
    earlier raise left held never hangs the end after it (a start slower than that is then left to its own limits)."""
    from .. import proc

    proc._held_off(_ended)


def _ended() -> list[int]:
    taken = _children_lock.acquire(timeout=TAKE_SECONDS)
    try:
        _over.set()
        return _killed(_children.copy())
    finally:
        if taken:
            _children_lock.release()


def _killed(processes: Iterable[subprocess.Popen[str]]) -> list[int]:
    """Each of processes still running killed: the pids. A loop of its own, never in _ended's try, whose back edge
    CPython 3.14 can leave outside the try's exception table (tests/unit/test_aw_back_edges.py)."""
    killed = []
    for process in processes:
        if process.poll() is None:
            process.kill()
            killed.append(process.pid)
    return killed


def probe_script(asked: Record) -> str:
    """The probe as one script: a Python older than the helper's floor refused as the helper's own script refuses it
    (guest/bundle.py's FLOOR_REFUSAL), each file of the helper's it needs defined in memory under its own name, then
    run."""
    sources = {name: (UTILS / f"{name}.py").read_text(encoding="utf-8") for name in SOURCES}
    from ..guest import bundle

    return (
        f"{MARK}\n"
        "import json, sys, types\n"
        f"{bundle.FLOOR_REFUSAL}"
        "def _module(name, source):\n"
        "    module = types.ModuleType(name); sys.modules[name] = module\n"
        "    exec(compile(source, name, 'exec'), module.__dict__); return module\n"
        "_module('ansible', ''); _module('ansible.module_utils', '')\n"
        f"SOURCES = json.loads({json.dumps(json.dumps(sources))})\n"
        f"for _name in {SOURCES!r}:\n"
        "    _last = _module('ansible.module_utils.' + _name, SOURCES[_name])\n"
        f"_last.main(json.loads({json.dumps(json.dumps(asked))}))\n"
    )


def held_bootstrap() -> str:
    """BOOTSTRAP after the helper's own line (guest/bundle.py's STARTED), said before it reads anything: what the
    password's attempt waits for before it sends the script, so that sudo never reads a line of it as a password."""
    from ..guest import bundle

    return f"import sys; sys.stdout.write({bundle.STARTED!r} + chr(10)); sys.stdout.flush(); {BOOTSTRAP}"


def _python(how: Record, held: bool = False) -> list[str]:
    return [how["python"], "-I", "-B", "-c", held_bootstrap() if held else BOOTSTRAP]


def _become(how: Record, password: bool) -> list[str]:
    if not how["become"]:
        return _python(how)
    if password:
        # As guest/remote.py's held session runs it: a shell that names sudo's process, sudo in the C locale.
        from ..guest import remote

        sudo = [remote.ENV, remote.LOCALE, how["become_exe"], "-S", "-p", "", "-H"]
        return [remote.SH, "-c", remote.NAMED, "sh", *sudo, *_python(how, held=True)]
    return [how["become_exe"], "-n", "-H", *_python(how)]


def command(how: Record, as_root: bool = True, password: bool = False, ending: int | None = None) -> list[str]:
    """The program that runs the probe on this host. ``as_root`` false runs it as whoever the connection is; a reader's
    key (how's reader) sends no command, its line's own the one that runs. ``ending``, a process: the words that end
    that sudo (guest/remote.py's ending) in place of the probe."""
    if ending is not None:
        from ..guest import remote

        argv = remote.ending(ending)
    else:
        argv = _become(how, password) if as_root else _python(how)
    directory = os.path.expanduser(how["control_dir"])
    os.makedirs(directory, mode=0o700, exist_ok=True)
    options = shlex.split(how["ssh_args"])
    # A VM's as every run names it (vm_control_name); ssh's own digest for any other host.
    socket = f"{directory}/{how['control_name']}-%r-%p" if how.get("control_name") else f"{directory}/%C"
    options += ["-o", f"ControlPath={socket}", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={CONNECT_SECONDS}"]
    if how.get("port"):
        options += ["-p", str(how["port"])]
    if how.get("key"):
        options += ["-i", how["key"]]
    if how.get("user"):
        options += ["-l", how["user"]]
    if how.get("reader"):
        return [how["ssh_executable"], *options, "-T", "--", how["host"]]
    return [how["ssh_executable"], *options, how["host"], shlex.join(argv)]


def _attempt(
    argv: list[str],
    stdin: str,
    early: Callable[[Record], object],
    password: str = "",
    end: Callable[[int], bool] | None = None,
    seconds: float | None = None,
) -> Record:
    """One connection: what it said, as {"started", "final", "rc", "errors", ...}. Started and recorded in one step
    under the lock end_all takes: an end_all meanwhile waits for the start, TAKE_SECONDS at most, and ends it with the
    rest, and once one has run, none is started (OSError). With ``password``, its line alone first, and ``stdin``
    only once the helper's line says Python runs ("ran"); where sudo asks again first ("again"), ``end`` is handed the
    last process the shell named, and says whether it ended it ("ended"), and nothing more is sent; "near" where what
    sudo said came near ERRORS_KEPT. ``seconds``: SECONDS."""
    import subprocess  # only where a connection is made: imported with the package, it would slow every run's start

    from .. import proc
    from ..guest import remote

    with _children_lock:
        if _over.is_set():
            raise OSError("the run ended before it was reached")
        # On a thread of the probes' pool, which holds the interrupts off: the connection takes them unblocked.
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            preexec_fn=proc.unheld,
        )
        _children.add(process)
    into, out, err = process.stdin, process.stdout, process.stderr
    assert into is not None and out is not None and err is not None
    timer = threading.Timer(SECONDS if seconds is None else seconds, process.kill)
    timer.start()
    silent = threading.Event()

    def said_nothing():
        silent.set()
        process.kill()

    start_timer = threading.Timer(START_SECONDS, said_nothing)
    start_timer.start()
    errors: list[str] = []
    # Where a password is sent: whether Python ran or sudo asked again first, and the last process the shell named,
    # one slot.
    heard = threading.Event()
    state = {"ran": False, "again": False, "ended": False}
    named: list[int] = []
    readline = err.readline

    def watch():
        kept: list[str] = []
        for line in iter(lambda: readline(ERRORS_KEPT), ""):
            if sum(map(len, kept)) < ERRORS_KEPT:
                kept.append(line)
            if not heard.is_set() and remote.asks_again(line):
                state["again"] = True
                state["ended"] = bool(named) and end is not None and end(named[-1])
                heard.set()
        errors.append("".join(kept)[:ERRORS_KEPT])

    drain = threading.Thread(target=watch if password else lambda: errors.append(err.read(ERRORS_KEPT)), daemon=True)
    drain.start()

    def send():
        try:
            if password:
                into.write(f"{password}\n")
                into.flush()
                # Neither said in time: its input's end, so that sudo says its own refusal before the start's time.
                heard.wait(max(0.0, START_SECONDS - remote.REFUSAL_GRACE))
                if not state["ran"]:
                    into.close()
                    return
            into.write(stdin)
            into.close()
        except (BrokenPipeError, OSError, ValueError):
            pass  # it ended before reading: what it said says why

    threading.Thread(target=send, daemon=True).start()
    started, final, last_early, cut = False, None, None, False
    for text in iter(lambda: out.readline(LINE_BYTES), ""):
        if not text.endswith("\n"):
            cut = True
            process.kill()
            break
        if password and not heard.is_set() and (found := remote.PROCESS_LINE.fullmatch(text[:-1])):
            named[:] = [int(found[1])]
            continue
        try:
            said = loads(text)
        except (RecursionError, ValueError):
            continue
        if not isinstance(said, dict):
            continue
        if said.get("helper") == "started":
            if password and not heard.is_set():
                state["ran"] = True
                heard.set()
            continue
        if said.get("started") is True:
            started = True
            start_timer.cancel()
        elif isinstance(said.get("early"), dict):
            last_early = said["early"]
            early(last_early)
        else:
            final = said
    heard.set()
    process.wait()
    timer.cancel()
    start_timer.cancel()
    drain.join(1)
    with _children_lock:
        _children.discard(process)
    return {
        "started": started,
        "final": final,
        "early": last_early,
        "silent": silent.is_set(),
        "rc": process.returncode,
        "errors": (errors[0] if errors else "").strip(),
        "near": len(errors[0] if errors else "") >= ERRORS_KEPT - remote.CUT_NEAR,
        "cut": cut,
        **state,
    }


def _end(how: Record, process: int) -> bool:
    """process, the sudo that asked again, ended by SIGKILL from a connection of its own, as the VM user, within
    guest/remote.py's END_SECONDS: whether the kill said it ended it (exit 0)."""
    from ..guest import remote

    try:
        done = _attempt(command(how, ending=process), "", lambda _: None, seconds=remote.END_SECONDS)
    except (OSError, ValueError):
        return False
    return done["rc"] == 0


def _not_taken(done: Record, secret: str) -> str:
    """What a VM's row says where sudo did not run the probe with the password: NOT_TAKEN, NOT_ENDED where it asked
    again and was not ended, then sudo's words as guest/remote.py's sudo_said says them, every form of the password
    struck, an end that begins one too where they came near ERRORS_KEPT."""
    from ..guest import remote
    from ..secret import Secret

    again, ended = done["again"], done["ended"]
    said = remote.sudo_said(done["errors"], remote.forms_of(Secret(secret)), done["near"], again and ended)
    why = "; ".join([NOT_TAKEN, *([NOT_ENDED] if again and not ended else [])])
    return f"sudo refused the password ({why})" + (f": {said}" if said else "")


def read(how: Record, asked: Record, early: Callable[[Record], object], password: Callable[[], object]) -> Record:
    """What this host's probe found: {"user": ..., "root": ...}, or {"unreachable": True, "msg": ssh's words}, or
    {"failed": True, "msg": why}. ``early`` is told the reads but apt's the moment only that is left; ``password`` is
    called for the VM user's password only where sudo asks for one. A reader's key is sent what its line takes alone
    (guest/reader.py), and is never asked again with a password or as the VM user."""
    if how.get("reader"):
        return _held(how, asked, early)
    script = probe_script(asked)
    try:
        done = _attempt(command(how), script, early)
    except (OSError, ValueError) as error:
        return {"failed": True, "msg": str(error)}
    if done["silent"]:
        said = f"it took the connection and said nothing for {START_SECONDS} s: timed out"
        return {"unreachable": True, "msg": said}
    if done["rc"] == 255:
        return {"unreachable": True, "msg": done["errors"]}
    if how["become"] and not done["started"] and done["rc"] != -9:
        # sudo said no before Python started: with the password, then as the VM user alone, Tailscale's reads left out.
        refused = f"sudo refused: {done['errors']}"
        secret = password()
        if secret:
            given = str(secret)
            done = _attempt(command(how, password=True), script, early, given, lambda process: _end(how, process))
            if not done["ran"]:
                refused = _not_taken(done, given)
        if not done["started"]:
            alone = _attempt(
                command(how, as_root=False), probe_script({k: v for k, v in asked.items() if k != "tailscale"}), early
            )
            if below := _below(alone):
                return below
            if alone["final"] is not None:
                return {**_theirs(alone["final"]), "root": {"failed": True, "msg": refused}}
            done = alone
    if below := _below(done):
        return below
    if done["final"] is not None:
        return _theirs(done["final"])
    why = _why(done)
    if done["early"] is not None:
        # All but apt's simulation had landed: the rest of what it read stands.
        kept = done["early"]
        system = kept["user"].get("system") if isinstance(kept.get("user"), dict) else None
        if isinstance(system, dict):
            system.pop("upgrades_pending", None)
            unread = system.get("unread")
            system["unread"] = {**(unread if isinstance(unread, dict) else {}), "upgrades": why}
        return kept
    return {"failed": True, "msg": why}


def _theirs(final: Record) -> Record:
    """The probe's final document as the machine sent it, less a refusal's kind, which _below alone gives."""
    return {key: value for key, value in final.items() if key != "refusal"}


def _below(done: Record) -> Record | None:
    """The probe's refusal of a Python older than the helper's floor (guest/remote.py's below), as a read that says it
    with its refusal, "floor", which no run of aw's passes; None for any other end."""
    from ..guest import remote

    refused = remote.below(done["rc"], (done["final"],)) if done["final"] is not None else None
    return {"unreachable": True, "refusal": "floor", "msg": refused.said} if refused is not None else None


def _held(how: Record, asked: Record, early: Callable[[Record], object]) -> Record:
    from ..guest import reader

    sent = reader.sent(reader.held(asked), gate=how["reader"] == "gate")
    try:
        done = _attempt(command(how), sent, early)
    except (OSError, ValueError) as error:
        return {"failed": True, "msg": str(error)}
    if done["silent"]:
        return {"unreachable": True, "msg": f"it took the connection and said nothing for {START_SECONDS} s: timed out"}
    if done["rc"] == 255 or reader.unpinned(done["errors"]):
        return {"unreachable": True, "msg": done["errors"]}
    if done["final"] is not None:
        return _theirs(done["final"])
    return {"failed": True, "msg": _why(done)}


def _why(done: Record) -> str:
    if done["cut"]:
        return "it sent more than it may"
    if done["rc"] == -9:
        return f"it took longer than {SECONDS} s"
    return done["errors"] or f"exit {done['rc']}"
