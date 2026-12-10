"""aw status at a terminal and when its run is cut short, against the fake Proxmox on E4's fleet folder
(lib/claude_vm/cli/status.py, status/engine.py's Screen; docs/architecture/lifecycle.md §4.6).

At a pseudo-terminal of its own whose size the test sets, read back through vt.VT, a small terminal: the live report
drawn and redrawn in place, in colour at a colour terminal, then the finished one alone; a window shorter and narrower
than the report shows its top, never wraps, and says how much more there is; a resize pushes every frame into the
scrollback and the finished report is printed whole; a Ctrl-C erases the live region and ends the run; a dumb
terminal, and a pipe, are given the finished report alone. The finished report is what the run prints once it has
erased its live region for the last time: status keeps no log. Where a test acts on a frame, the fake holds the
API's answer to the first VM's history until the test releases it (harness.fake_fleet's fake/hold).

Given names, aw status reads those VMs alone; a word refused exits as a refusal before anything is sent. A Ctrl-C at the
main thread while read_fleet waits - on a VM's probe, or on the API's answers its probe waits for - ends the run
within a slice of the wait (status/engine.py's _waited), never once the awaited call returns: sent as
`_thread.interrupt_main` sends it, which wakes no wait of a lock on any system, as a signal wakes none on macOS, and
only once the main thread is seen waiting there, so that it never lands in code that runs before the wait. A run whose
reading of a VM fails part way ends its probes and exits at once. Every run here has a refusing ssh first on PATH, and
keeps nothing outside the test's own directory.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time

import live_kit as kit
import pytest
from aw_kit import aw_at_a_terminal, run_aw, run_launcher
from fleet_fixture import Template, recorded, refusing_ssh, whole_fleet
from harness import REPO, _pve, _text, fake_fleet
from pki import proxmox_pki
from test_aw_cli_imports import _checkout
from vt import VT

from claude_vm.schema.words import EXITS

# A run of aw status's handler in a Python of its own, from the fleet the test made: the call awaited by the wait named
# by argv[2] made to last ten seconds, and a Ctrl-C sent, as interrupt_main sends one, once the main thread is seen
# waiting there on a lock - read_fleet's line the same 0.3 s apart, below reach_each for an answer; for a probe, once
# fill has returned, so past the waits on the API's answers, which are each a slice long and would take the Ctrl-C
# first - and never sooner. Says how long the Ctrl-C took to land.
CTRL_C = r"""
import _thread, signal, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from claude_vm.cli import status
from claude_vm.status import engine

signal.signal(signal.SIGINT, signal.default_int_handler)
waiting = threading.Event()
past = threading.Event()
sent = []
fill = engine.Run.fill
answer = engine.Proxmox.get


def probe(self, *args, **kwargs):
    waiting.set()
    time.sleep(10)


def filled(self, *args, **kwargs):
    whole = fill(self, *args, **kwargs)
    past.set()
    return whole


def get(self, item):
    if isinstance(item, dict) and item.get("kind") == "network":
        waiting.set()
        time.sleep(10)
    return answer(self, item)


MAIN = threading.main_thread().ident
WHERE = {
    "probe": lambda names: not {"reach_each", "fill"} & names,
    "answer": lambda names: "reach_each" in names,
}


# read_fleet's line and the functions on the main thread's stack while it waits on a lock where argv[2] names; None
# while it runs, or waits anywhere else.
def blocked():
    frame = sys._current_frames().get(MAIN)
    if frame is None or not frame.f_code.co_filename.endswith("threading.py"):
        return None
    names, line = set(), None
    while frame is not None:
        names.add(frame.f_code.co_name)
        line = frame.f_lineno if frame.f_code.co_name == "read_fleet" else line
        frame = frame.f_back
    return (line, frozenset(names)) if line is not None and WHERE[sys.argv[2]](names) else None


def interrupt():
    waiting.wait(120)
    if sys.argv[2] == "probe":
        past.wait(120)
    seen, deadline = None, time.monotonic() + 60
    while time.monotonic() < deadline:
        now = blocked()
        if now is not None and now == seen:
            break
        seen = now
        time.sleep(0.3)
    sent.append(time.monotonic())
    _thread.interrupt_main()


ended = engine._end_for_an_interrupt


def landed(screen):
    print(f"landed after {time.monotonic() - sent[0]:.2f} s", file=sys.stderr, flush=True)
    ended(screen)


if sys.argv[2] == "probe":
    engine.Run.reach_vm = probe
    engine.Run.fill = filled
else:
    engine.Proxmox.get = get
engine._end_for_an_interrupt = landed
threading.Thread(target=interrupt, daemon=True).start()
sys.exit(status.main(SimpleNamespace(set=()), json=True))
"""


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake (alpha and beta running, gamma stopped), its route pinned direct; a refusing
    ssh first on PATH from then on."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        fleet = whole_fleet(home, base, directory, pki, template=worker_fleet)
        # The fleet's VMs are its pool's members, each with its record: what aw status reads.
        recorded(base, (9010, 9011, 9012), down=(8001,))
        engine_guard.first_on_path(refusing_ssh(home))
        yield fleet


@pytest.mark.parametrize("names", [("alpha",), ("alpha", "beta")], ids=["one", "two"])
def test_aw_status_given_names_reads_those_vms_alone(made, home, tmp_path, names) -> None:
    # The names reach the handler under the field status's row gives them (names), as dispatch passes them.
    checkout = _checkout(tmp_path / "made", {"status": "cli.status:main"})
    refusing = (refusing_ssh(home),)
    words = ("status", "--json", *names)
    ran = run_launcher(*words, home=home, launcher=checkout / "aw", first_on_path=refusing, timeout=180)
    assert ran.returncode in (0, 1, 2), ran.stderr[-2000:]
    assert "Traceback" not in ran.stderr, ran.stderr[-2000:]
    assert sorted(vm["name"] for vm in json.loads(ran.stdout)["vms"]) == sorted(names)


def test_a_word_refused_exits_as_a_refusal_before_anything_is_sent(made, home, tmp_path) -> None:
    calls = tmp_path / "fake" / "pve" / "calls.log"
    before = _text(calls)
    checkout = _checkout(tmp_path / "made", {"status": "cli.status:main"})
    words = ("status", "--set", "vm_cores=unit-test-given")
    ran = run_launcher(*words, home=home, launcher=checkout / "aw", first_on_path=(refusing_ssh(home),))
    assert ran.returncode == EXITS["refused"], ran.stderr[-2000:]
    assert ran.stderr.startswith("error: ") and "vm_cores" in ran.stderr
    assert "unit-test-given" not in ran.stderr + ran.stdout
    assert ran.stdout == ""
    assert _text(calls) == before


@pytest.mark.parametrize("wait", ["probe", "answer"])
def test_a_ctrl_c_while_read_fleet_waits_ends_the_run_within_a_slice(made, tmp_path, wait) -> None:
    # The awaited call lasts ten seconds; the Ctrl-C lands within a slice of the wait (0.1 s), not once it returns.
    done = subprocess.run(
        [sys.executable, "-I", "-c", CTRL_C, str(REPO / "lib"), wait],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 130, done.stderr[-2000:]
    assert "interrupted" in done.stderr
    [after] = re.findall(r"landed after ([0-9.]+) s", done.stderr)
    assert float(after) < 3, done.stderr[-2000:]


# Runs aw status's handler with the model's reading of a VM's Proxmox reads failing, as a bug or an answer nobody
# expected would, while every VM's probe is still being read: each a real connection, reach.read over a stand-in ssh
# (argv[2]) that writes its pid and answers nothing, with no limit of reach's own to end it, so that only the run's
# reach.end_all can. The read fails once a probe's ssh has started. The script leaves as a run does, by sys.exit, which
# waits for the probes' threads: a probe left running holds the whole process up.
FAILING = r"""
import sys, time
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from claude_vm.cli import status
from claude_vm.status import engine, model, reach

ssh, sockets, pids = sys.argv[2:5]
reach.START_SECONDS = reach.SECONDS = 600
HOW = {"become": False, "python": "python3", "host": "x", "user": "", "ssh_args": "", "ssh_executable": ssh,
       "control_dir": sockets}


def held(self, *args, **kwargs):
    reach.read(HOW, {"user": "dev"}, lambda _: None, lambda: "")


def failing(*args, **kwargs):
    for _ in range(100):
        try:
            if open(pids).read().strip():
                break
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("a read nobody expected")


engine.Run.reach_vm = held
model.status_vm_api = failing
sys.exit(status.main(SimpleNamespace(set=()), json=True))
"""


def test_a_run_that_fails_part_way_ends_its_probes_and_exits_at_once(made, tmp_path) -> None:
    pids = tmp_path / "probes"
    ssh = tmp_path / "held-ssh"
    ssh.write_text(f'#!/bin/sh\necho $$ >> "{pids}"\nexec sleep 60\n')
    ssh.chmod(0o755)
    argv = [sys.executable, "-I", "-c", FAILING, str(REPO / "lib"), str(ssh), str(tmp_path / "cp"), str(pids)]
    started = time.monotonic()
    try:
        done = subprocess.run(argv, cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
        took = time.monotonic() - started
        assert done.returncode == 3, done.stderr[-2000:]
        assert "aw status: the run failed: a read nobody expected" in done.stderr
        # The whole process, its probes' threads joined: a probe end_all left would hold it the stand-in's 60 s.
        assert took < 20, (took, done.stderr[-2000:])
        held = [int(pid) for pid in pids.read_text().split()]
        assert held and not [pid for pid in held if _alive(pid)], held
    finally:
        for pid in [int(pid) for pid in pids.read_text().split()] if pids.exists() else []:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# ------------------------------------------------------------------------------------------- at a terminal ----

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
# UTF-8 whatever this machine's locale: the engine draws only for a terminal that takes the spinner.
LIVE = {"PYTHONUTF8": "1"}


def _at_a_terminal(
    made, home, tmp_path, cols, rows, *, term="xterm-256color", resize=None, interrupt=False, colour=False
):
    """aw status at a pseudo-terminal of cols x rows: its rc, the VT the bytes went through, and the raw bytes. resize,
    (cols, rows), changes the size once the first frame with the VMs is drawn; interrupt sends Ctrl-C's SIGINT to the
    run's process group once the fake holds the answer to the first VM's history.

    Either has the fake hold that answer until the test releases it: a Linux pty takes the rest of the run's output
    without blocking it, so the run could end before the test reads that frame. A resize releases it once the region
    has pushed the screen up at the new size; an interrupt never does."""
    state = tmp_path / "fake" / "pve"
    if resize or interrupt:
        _pve(made.base, "PUT", "fake/hold", suffix="rrddata", methods="GET")
    env = {"TERM": term, **({} if colour else {"NO_COLOR": "1"}), **LIVE}
    screen = VT(cols, rows)
    acted: list[int] = []
    # The screen pushed up at the new size: a newline (the terminal's \r\n) for each of its rows, then up all but one.
    pushed = re.compile(rb"(\r?\n){%d}\x1b\[%dA" % (resize[1], resize[1] - 1)) if resize else None

    def act(chunk, output, master, process):
        screen.feed(chunk)
        if not acted and resize and b"VMID" in output:
            acted.append(len(output))
            kit.resize(master, screen, *resize)
            os.killpg(process.pid, signal.SIGWINCH)
        if not acted and interrupt and (state / "held").exists():
            acted.append(len(output))
            os.killpg(process.pid, signal.SIGINT)
        if pushed and acted and not (state / "release").exists() and pushed.search(output, acted[0]):
            (state / "release").touch()

    on_path = (refusing_ssh(home),)
    rc, raw = aw_at_a_terminal(
        "status", home=home, env=env, first_on_path=on_path, act=act, size=(cols, rows), timeout=180, poll=0.1
    )
    if interrupt:
        (state / "release").touch()
    return rc, screen, raw


# A control sequence (colour, synchronized output, the cursor) and the terminal's title (OSC 0).
CONTROLS = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def _report(raw: bytes) -> list[str]:
    """The finished report: what the run printed after it last erased its live region (\\r ESC [J), or all it printed
    where it drew none, its control sequences taken out. Its title first and its exit line last, and no frame's
    spinner in it."""
    tail = raw.rsplit(b"\x1b[J", 1)[-1].decode()
    lines = CONTROLS.sub("", tail).replace("\r\n", "\n").removesuffix("\n").split("\n")
    assert re.match(r"agent-warehouse  \d{4}-", lines[0]) and re.match(r"exit \d", lines[-1]), lines
    assert not any(glyph in line for line in lines for glyph in FRAMES), lines
    return lines


def _wrapped(lines: list[str], cols: int) -> list[str]:
    """lines as a terminal of cols shows them: each one longer than cols on as many rows as it takes."""
    out = []
    for line in lines:
        line = line.rstrip()
        out += [line[i : i + cols].rstrip() for i in range(0, len(line), cols)] or [""]
    return out


def _shown(vt: VT) -> list[str]:
    return [line.rstrip() for line in vt.transcript()]


def test_a_report_that_fits_is_redrawn_in_place_in_colour_and_leaves_only_the_finished_one(made, home, tmp_path):
    # At a colour terminal, as a person's is: the finished report in colour too.
    rc, vt, output = _at_a_terminal(made, home, tmp_path, 100, 60, colour=True)
    assert rc == 2, output.decode(errors="replace")
    assert output.count(b"\x1b[?2026h") >= 3, "the report was not drawn live"
    assert b"\x1b[1;36mVMS" in output.rsplit(b"\x1b[J", 1)[-1]
    report = _report(output)
    # Everything the live frames drew was erased: the screen and its scrollback hold the finished report alone.
    assert _shown(vt) == [line.rstrip() for line in report]
    assert not vt.unknown and vt.frame_wraps == 0
    assert max(vt.ups) < 60


def test_a_short_narrow_window_shows_its_top_never_wraps_and_says_how_much_more(made, home, tmp_path) -> None:
    # Shorter than the report and narrower than its lines: the frame is cut to both, and the line that says how
    # much more is left fits 60 columns.
    rc, vt, output = _at_a_terminal(made, home, tmp_path, 60, 14)
    assert rc == 2, output.decode(errors="replace")
    assert b"more lines, shown when the run ends" in output
    # Cut to the height, a frame never scrolls, and cut to the width it never wraps: nothing of it is left in the
    # scrollback.
    assert max(vt.ups) <= 13 and vt.frame_wraps == 0 and not vt.unknown
    # The finished report is printed whole, as text: the terminal wraps it, and nothing else is left.
    assert _shown(vt) == _wrapped(_report(output), 60)


@pytest.mark.parametrize(("before", "after"), [((100, 40), (70, 20)), ((70, 20), (100, 40))])
def test_a_resize_keeps_every_frame_in_the_scrollback_and_the_finished_report_whole(
    made, home, tmp_path, before, after
) -> None:
    rc, vt, output = _at_a_terminal(made, home, tmp_path, *before, resize=after)
    assert rc == 2, output.decode(errors="replace")
    report = _wrapped(_report(output), after[0])
    shown = _shown(vt)
    assert shown[-len(report) :] == report
    # The screen was pushed up rather than drawn over: what went before is whole lines, never a frame overwritten
    # part way, and the report is printed once.
    assert sum(1 for line in shown if line.startswith("agent-warehouse  ") and "·" in line) >= 2
    assert sum(1 for line in shown if re.match(r"exit \d", line)) == 1
    # A frame worked out for the old size can still be on its way when the window shrinks, and wrap: that is what
    # pushing the screen up and drawing afresh is for, so no count of wraps holds across a resize.


def test_ctrl_c_erases_the_live_region_and_ends_the_run(made, home, tmp_path) -> None:
    rc, vt, output = _at_a_terminal(made, home, tmp_path, 100, 60, interrupt=True)
    # 130, as every cancelled run (the clean slate's decision 9); 2 would be a report, which an interrupted run never
    # gives.
    assert rc == 130, output.decode(errors="replace")
    shown = "\n".join(_shown(vt))
    assert not any(glyph in shown for glyph in FRAMES), shown
    assert "interrupted" in shown.lower(), shown


def test_a_dumb_terminal_and_a_pipe_are_given_the_finished_report_only(made, home, tmp_path) -> None:
    rc, vt, output = _at_a_terminal(made, home, tmp_path, 100, 60, term="dumb")
    assert rc == 2, output.decode(errors="replace")
    assert b"\x1b" not in output
    assert _shown(vt) == [line.rstrip() for line in _report(output)]
    # No terminal at all: what is printed is the finished report, and nothing else, never on stderr.
    ran = run_aw(
        "status", home=home, first_on_path=(refusing_ssh(home),), env={"TERM": "xterm-256color", **LIVE}, timeout=180
    )
    assert ran.returncode == 2, ran.stderr[-2000:]
    assert "\x1b" not in ran.stdout and ran.stderr == ""
    assert ran.stdout.splitlines() == _report(ran.stdout.encode())
