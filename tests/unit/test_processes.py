"""lib/claude_vm/proc.py, and what ends a run's whole tree: the harness's _end, and a pytest process ended by
SIGTERM or SIGHUP (tests/unit/interrupts.py).

ansible-core's task worker detaches into a session of its own (WorkerProcess._detach: setsid, stdio on /dev/null), so
a kill of a playbook's process group ended the playbook and left the task in flight behind, reparented to PID 1 and
idle for good - 46 of them after a suite that hung (2026-10-27). A kill must find the tree before it signals anything.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from harness import ANSIBLE_PLAYBOOK, REPO, _default_signals, _end, _env, _inventory, _processes, execed, pytest_command

processes = _processes()

# A child in a group of its own, with a grandchild in a session of its own: the shape of a playbook and its task worker.
# Each pid to the file named, then both wait.
HOLDS = (
    "import os, subprocess, sys, time\n"
    "grandchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True)\n"
    "open(sys.argv[1], 'w').write(f'{os.getpid()} {grandchild.pid}')\n"
    "time.sleep(120)\n"
)
# A playbook with a task in flight: a mark that it got there, then a pause - the task whose worker a kill must reach.
WAITS = """- hosts: all
  gather_facts: false
  tasks:
    - name: mark the start
      ansible.builtin.file:
        path: {marker}
        state: touch
    - name: a task in flight when the run is killed
      ansible.builtin.pause:
        seconds: 120
"""

# The starts test_a_child_is_read_once_its_exec_has_set_its_words makes, each one chance at exec's window.
STARTS = 200
# macOS's ps -E, stood in for where Linux's /proc gives the environments: each process's command, then its environment
# as at its exec, word after word and unquoted; every other call of ps is the real one's.
MACOS_PS = """import os, subprocess, sys
real, args = {real!r}, sys.argv[1:]
if not any(arg.startswith("-") and "E" in arg for arg in args):
    os.execv(real, [real, *args])
shown = subprocess.run([real, "-axww", "-o", "pid=,args="], capture_output=True, text=True, errors="replace").stdout
for line in shown.splitlines():
    pid = line.split(None, 1)[0]
    try:
        with open(f"/proc/{{pid}}/environ", "rb") as environ:
            words = [word.decode(errors="replace") for word in environ.read().split(bytes(1)) if word]
    except OSError:
        words = []
    print(" ".join([line.rstrip(), *words]))
"""


def macos_ps(folder: Path) -> Path:
    """folder, holding a ps that answers -E as macOS's does (MACOS_PS), to put first on PATH: proc.carrying's macOS
    road, held on Linux."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "ps"
    script.write_text(f"#!{sys.executable} -I\n" + MACOS_PS.format(real=shutil.which("ps")))
    script.chmod(0o755)
    return folder


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _until(condition, what: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"not within {timeout} s: {what}")
        time.sleep(0.1)


def _child_and_grandchild(tmp_path: Path) -> tuple[subprocess.Popen, int]:
    pids = tmp_path / "pids"
    child = subprocess.Popen([sys.executable, "-c", HOLDS, str(pids)], process_group=0)
    _until(lambda: pids.exists() and len(pids.read_text().split()) == 2, "the grandchild's pid written")
    return child, int(pids.read_text().split()[1])


def _leads(pid: int) -> bool:
    """Whether pid leads a session of its own, as a detached worker does; False once gone, as the first task's is."""
    try:
        return os.getpgid(pid) == pid
    except ProcessLookupError:
        return False


def _in_flight(playbook: int, marker: Path) -> int:
    """The pause's worker, once the playbook has marked its start: the process under it that leads a session, and
    still does a moment later - the mark's own worker ends within that moment, the pause's waits."""
    _until(marker.exists, "the playbook's first task done")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        leaders = [pid for pid in processes.descendants(playbook) if _leads(pid)]
        time.sleep(0.3)
        if leaders and _leads(leaders[-1]):
            return leaders[-1]
    pytest.fail("the task's worker never forked")


def _by_argv(word: str) -> list[int]:
    """The pids of every process whose command line holds word, this one and ps aside. ww: Linux's ps cut each line
    at 80 columns under pytest, before a playbook's file name, while macOS's prints it whole."""
    table = subprocess.run(["ps", "-axwwo", "pid=,command="], capture_output=True, text=True).stdout
    found = []
    for line in table.splitlines():
        pid, _, command = line.strip().partition(" ")
        if word in command and int(pid) != os.getpid() and not command.startswith("ps "):
            found.append(int(pid))
    return found


def test_descendants_lists_a_grandchild_in_a_session_of_its_own_and_end_ends_it_with_its_parent(tmp_path):
    child, grandchild = _child_and_grandchild(tmp_path)
    try:
        assert processes.descendants(child.pid) == [grandchild]
        assert os.getpgid(grandchild) == grandchild != os.getpgid(child.pid)
    finally:
        signalled = processes.end(child.pid)
        child.wait()
    # The tree ended whole, where a kill of the child's group leaves the grandchild (the next test): nothing of it is
    # left.
    assert signalled == [child.pid, grandchild]
    _until(lambda: not _alive(grandchild), "the grandchild gone with the child")


def test_a_kill_of_the_group_leaves_the_grandchild_behind(tmp_path):
    # What the harness did: the child's group ends, the grandchild lives on under PID 1.
    child, grandchild = _child_and_grandchild(tmp_path)
    os.killpg(child.pid, signal.SIGKILL)
    assert child.wait() == -signal.SIGKILL
    try:
        time.sleep(0.5)
        assert _alive(grandchild)
        # Reparented: to PID 1, or to a subreaper where one stands between (systemd --user); the child no more.
        parent = subprocess.run(["ps", "-o", "ppid=", "-p", str(grandchild)], capture_output=True, text=True).stdout
        assert parent.strip() not in ("", str(child.pid)), parent
    finally:
        processes.end(grandchild)
    _until(lambda: not _alive(grandchild), "the grandchild gone")


def test_end_signals_a_child_of_this_group_alone_and_never_the_group(tmp_path):
    # A fake started as _start starts one, in this process's own group: ending it must not end this process.
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    assert os.getpgid(child.pid) == os.getpgrp()
    assert processes.end(child.pid) == [child.pid]
    assert child.wait() == -signal.SIGKILL


def test_end_of_a_process_that_is_gone_signals_nothing_and_raises_nothing(tmp_path):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert processes.end(child.pid) == [child.pid]


def test_the_harness_end_leaves_no_task_worker_of_a_killed_playbook_behind(tmp_path):
    (tmp_path / "waits.yml").write_text(WAITS.format(marker=tmp_path / "started"))
    inventory = _inventory(tmp_path, {"alpha": {"ansible_connection": "local"}}, False)
    process = subprocess.Popen(
        [str(ANSIBLE_PLAYBOOK), "-i", str(inventory), str(tmp_path / "waits.yml")],
        cwd=tmp_path,
        env=_env(tmp_path),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        process_group=0,
    )
    try:
        # The task's worker, forked and detached into a session of its own: the shape a kill of the group misses.
        worker = _in_flight(process.pid, tmp_path / "started")
        assert os.getpgid(worker) != process.pid
    finally:
        _end(process)
    assert process.returncode == -signal.SIGKILL
    _until(lambda: not _alive(worker), "the task's worker gone with the playbook")
    assert not _by_argv(str(tmp_path / "waits.yml"))


def test_install_takes_a_signal_as_a_ctrl_c_but_leaves_one_ignored_on_the_way_in(tmp_path):
    # nohup's SIGHUP: a suite started under it must still survive its terminal closing.
    import interrupts

    before = {signum: signal.getsignal(signum) for signum in interrupts.ENDINGS}
    try:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        interrupts.install()
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
        assert signal.getsignal(signal.SIGTERM) is interrupts._as_a_ctrl_c
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)


def test_a_remembered_pid_is_signalled_only_while_the_process_of_that_start_is_at_it(tmp_path):
    # What a part remembered of its child's tree, by each process's start: the grandchild, orphaned since, is ended;
    # a pid another process has by now - this process's own child standing in for a reused one - is left alone.
    child, grandchild = _child_and_grandchild(tmp_path)
    remembered = processes.snapshot(child.pid)
    assert set(remembered) == {grandchild}
    os.killpg(child.pid, signal.SIGKILL)
    child.wait()
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        remembered[bystander.pid] = "Thu Jan  1 00:00:00 1970"
        signalled = processes.end(child.pid, remembered=remembered)
        assert grandchild in signalled and bystander.pid not in signalled
        _until(lambda: not _alive(grandchild), "the orphaned grandchild gone")
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


@pytest.mark.parametrize("road", ["/proc", "ps -E"])
def test_carrying_finds_a_mark_as_each_system_shows_it_a_whole_word_each_with_its_start(tmp_path, monkeypatch, road):
    # Review 262's finding 1 and 265's 6: a decoy whose value or name holds the mark's text is never taken for it.
    if not os.path.isfile(processes.ENVIRON.format(pid="self")):
        pytest.skip("the stand-in ps reads Linux's /proc; here the real ps -E is the road the layer-1 case takes")
    name, value = "AGENT_WAREHOUSE_LAYER1", os.urandom(8).hex()
    if road == "ps -E":
        monkeypatch.setattr(processes, "ENVIRON", str(tmp_path / "none" / "{pid}"))
        monkeypatch.setenv("PATH", f"{macos_ps(tmp_path / 'bin')}{os.pathsep}{os.environ['PATH']}")
    sleeping = [sys.executable, "-c", "import time; time.sleep(120)"]
    given = ({name: value}, {name: value + "0"}, {"X" + name: value})
    started = [subprocess.Popen(sleeping, env={**os.environ, **each}) for each in given]
    try:
        for each in started:
            execed(each.pid, lambda words: words == sleeping)
        found = processes.carrying(name, value)
        table = processes._table()
        assert found == {started[0].pid: table[started[0].pid][1]}, found
    finally:
        for each in started:
            each.kill()
            each.wait()


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="no /proc: macOS reads a process's words through ps")
def test_a_child_is_read_once_its_exec_has_set_its_words():
    """execve closes the descriptors marked close-on-exec, the pipe Popen waits on among them, before it sets where the
    new argv and environment lie: /proc/<pid>/cmdline and environ read empty meanwhile, so a child read the moment Popen
    returned had now and then no words and no variable (A61, A62). Repeated, since each start is one chance at that
    window."""
    words = ["a62-stand-in", "600"]
    for _ in range(STARTS):
        child = subprocess.Popen(words, executable="/bin/sleep", env={"A62": "stand-in"})
        try:
            assert execed(child.pid, lambda read: read == words) == (b"a62-stand-in\x00600\x00", b"A62=stand-in\x00")
        finally:
            child.kill()
            child.wait()


@pytest.mark.skipif(sys.platform != "linux", reason="macOS's ps takes -E")
def test_carrying_says_none_where_no_proc_and_no_ps_shows_an_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(processes, "ENVIRON", str(tmp_path / "none" / "{pid}"))
    assert processes.carrying("AGENT_WAREHOUSE_LAYER1", "0") is None


def test_what_a_root_long_gone_left_is_ended_by_its_starts_and_never_by_its_pid(tmp_path):
    # An MCP job's stop ends its tree 30 s after the SIGINT, by when the run may have ended and its pid be another
    # process's: only what was remembered, each still the process of its start, is ended - the orphaned grandchild, and
    # never a bystander at a pid remembered with another start.
    child, grandchild = _child_and_grandchild(tmp_path)
    remembered = processes.snapshot(child.pid)
    os.killpg(child.pid, signal.SIGKILL)
    child.wait()
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], process_group=0)
    try:
        remembered[bystander.pid] = "Thu Jan  1 00:00:00 1970"
        assert processes.end_left(remembered) == [grandchild]
        _until(lambda: not _alive(grandchild), "the orphaned grandchild gone")
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


LEAVES = (  # a child that starts a grandchild in its own group and exits, leaving it there
    "import os, subprocess, sys\n"
    "kept = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "open(sys.argv[1], 'w').write(str(kept.pid))\n"
)


def _child_that_left(tmp_path: Path) -> tuple[subprocess.Popen, int]:
    pids = tmp_path / "pids"
    child = subprocess.Popen([sys.executable, "-c", LEAVES, str(pids)], process_group=0)
    _until(lambda: pids.exists() and pids.read_text().isdigit(), "the grandchild's pid written")
    kept = int(pids.read_text())
    # Exited, and not reaped: a part's child between its exit and the part's wait for it.
    _until(lambda: os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT) is not None, "the child exited")
    assert child.returncode is None and _alive(kept) and os.getpgid(kept) == child.pid
    return child, kept


@pytest.mark.parametrize("reaped", [False, True], ids=["a zombie", "reaped"])
def test_a_root_that_exited_still_has_its_group_ended(tmp_path, reaped):
    # A child gone at the first Ctrl-C, and what it started after the snapshot still in its group. Its children moved
    # on to PID 1 or a subreaper the moment it exited, reaped or not, so no walk finds them under it, and a zombie no
    # longer answers for its group on macOS: the group is signalled all the same, unasked, as it was before this module.
    child, kept = _child_that_left(tmp_path)
    if reaped:
        child.wait()
        time.sleep(0.3)
    assert processes.end(child.pid) == [child.pid]
    child.wait()
    _until(lambda: not _alive(kept), "the grandchild in the exited child's group gone")


def test_a_table_that_cannot_be_read_is_said_and_the_group_still_ended(tmp_path, monkeypatch):
    child, grandchild = _child_and_grandchild(tmp_path)
    said = []
    try:
        monkeypatch.setattr(processes.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no ps")))
        assert processes.end(child.pid, blind=said.append) == [child.pid]
        assert len(said) == 1 and "no ps" in said[0] and "the group ended" in said[0], said
        assert child.wait() == -signal.SIGKILL
    finally:
        monkeypatch.undo()
        processes.end(grandchild)
    _until(lambda: not _alive(grandchild), "the grandchild gone")


# A process with no child of its own reads the tree under it: the ps that read the table is the one process it could
# list, and never does; the table holds every other process, this one's parent among them.
OWN_TABLE = (
    "import json, os, sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from claude_vm import proc\n"
    "found = [proc.descendants(os.getpid()) for _ in range(20)]\n"
    "table = proc._table()\n"
    "print(json.dumps({'found': found, 'parent': os.getppid() in table, 'own': os.getpid() in table}))\n"
)


def test_descendants_never_lists_the_ps_that_read_the_table(tmp_path):
    # C16's trials found it under a run's own tree, which then ended by a pid another process might have had by then.
    out = subprocess.run(
        [sys.executable, "-I", "-c", OWN_TABLE, str(REPO / "lib")], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == f'{{"found": {[[]] * 20}, "parent": true, "own": true}}', out


def test_the_handler_raises_once_and_lets_a_second_signal_go(tmp_path):
    import interrupts

    before = list(interrupts.TAKEN)
    interrupts.TAKEN.clear()
    try:
        with pytest.raises(KeyboardInterrupt):
            interrupts._as_a_ctrl_c(signal.SIGTERM, None)
        assert interrupts._as_a_ctrl_c(signal.SIGHUP, None) is None
        assert interrupts.TAKEN == [signal.SIGTERM]
    finally:
        interrupts.TAKEN[:] = before


SUITE_CONFTEST = "import interrupts\n\n\ndef pytest_configure(config):\n    interrupts.install()\n"
SUITE_TEST = """from pathlib import Path

import pytest
from harness import _run


@pytest.mark.parametrize("n", [1, 2])
def test_waits(tmp_path, n):
    _run(tmp_path, Path(__file__).with_name(f"waits{n}.yml"), {"alpha": {"ansible_connection": "local"}}, timeout=120)
"""


@pytest.mark.parametrize("workers", [0, 2], ids=["one process", "xdist, two workers"])
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP], ids=["SIGTERM", "SIGHUP"])
def test_a_pytest_process_ended_by_a_kill_or_a_hangup_ends_its_run_whole(tmp_path, signum, workers):
    # pytest with a conftest that takes the signal as interrupts.install() has it, sent to its whole group as
    # tools/live sends it: each test's playbook, mid-task, and that task's detached worker are gone once pytest has
    # ended, as interrupted - one process running the tests, or a controller and two workers each holding one.
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "conftest.py").write_text(SUITE_CONFTEST)
    (suite / "test_waits.py").write_text(SUITE_TEST)
    for n in (1, 2):
        (suite / f"waits{n}.yml").write_text(WAITS.format(marker=suite / f"started{n}"))
    env = dict(os.environ, PYTHONPATH=str(REPO / "tests" / "unit"))
    process = subprocess.Popen(
        [
            *pytest_command(tmp_path, "-c", str(REPO / "pyproject.toml"), "--rootdir", str(REPO), "-q"),
            *(["-n", str(workers)] if workers else []),
            str(suite),
        ],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        preexec_fn=_default_signals,  # only signal, safe beside xdist's thread
    )
    held = []
    try:
        # Both playbooks mid-task under xdist, where each worker holds one; the first alone in one process.
        for n in (1, 2) if workers else (1,):
            name = str(suite / f"waits{n}.yml")
            _until(lambda name=name: _by_argv(name), f"playbook {n} started")
            playbook = _by_argv(name)[0]
            held += [playbook, _in_flight(playbook, suite / f"started{n}")]
        os.killpg(process.pid, signum)
        output, _ = process.communicate(timeout=90)
    finally:
        if process.poll() is None:
            processes.end(process.pid)
            process.wait()
    text = output.decode(errors="replace")
    assert process.returncode == 2 and "KeyboardInterrupt" in text, text
    _until(lambda: not any(_alive(pid) for pid in held), "every playbook and its task's worker gone")
    assert not _by_argv(str(suite / "waits"))


# A child that forks, as fast as it can, a grandchild that leads a session of its own and waits, as ansible-core's task
# worker does, keeping the last twenty: the folder it is given is in every one's command line.
FORKS = (
    "import os, signal, sys, time\n"
    "kept = []\n"
    "open(os.path.join(sys.argv[1], 'forking'), 'w').close()\n"
    "while True:\n"
    "    pid = os.fork()\n"
    "    if pid == 0:\n"
    "        os.setsid()\n"
    "        time.sleep(120)\n"
    "        os._exit(0)\n"
    "    kept.append(pid)\n"
    "    if len(kept) > 20:\n"
    "        os.kill(kept[0], signal.SIGKILL)\n"
    "        os.waitpid(kept.pop(0), 0)\n"
)
# A run's root: it forks a child that forks a worker leading a session of its own and exits at once, so the worker is
# PID 1's before any end reads the table; the worker starts a program in a session of its own again, without the
# worker's environment, which writes `unmarked`; then each waits. The folder it is given is in every one's command line.
DETACHES = (
    "import os, sys, time\n"
    "child = os.fork()\n"
    "if child == 0:\n"
    "    if os.fork() == 0:\n"
    "        os.setsid()\n"
    "        if os.fork() == 0:\n"
    "            os.setsid()\n"
    '            waits = \'import sys, time; open(sys.argv[1] + "/unmarked", "w").close(); time.sleep(120)\'\n'
    "            os.execve(sys.executable, [sys.executable, '-c', waits, sys.argv[1]], {})\n"
    "        time.sleep(120)\n"
    "    os._exit(0)\n"
    "os.waitpid(child, 0)\n"
    "open(os.path.join(sys.argv[1], 'detached'), 'w').close()\n"
    "time.sleep(120)\n"
)


def _left_running(folder: Path, but: int | None = None) -> list[int]:
    """Every process whose command line names folder and that has not ended (a zombie has), but one."""
    found = []
    for pid in _by_argv(str(folder)):
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if pid != but and state and not state.startswith("Z"):
            found.append(pid)
    return found


def _stopped(folder: Path) -> list[int]:
    """Every process whose command line names folder that a stop still holds (state T) a moment after an end, which a
    kill it was sent wakes to die."""
    deadline = time.monotonic() + 1
    while True:
        found = []
        for pid in _by_argv(str(folder)):
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
            if state.strip().startswith("T"):
                found.append(pid)
        if not found or time.monotonic() > deadline:
            return found
        time.sleep(0.1)


def _gone(folder: Path, but: int | None = None) -> list[int]:
    """What _left_running finds still running a moment after an end: none, where the end reached all of it."""
    deadline = time.monotonic() + 3
    while (found := _left_running(folder, but)) and time.monotonic() < deadline:
        time.sleep(0.1)
    for pid in found:
        processes.end(pid)
    return found


def test_a_kill_stops_the_tree_first_so_a_worker_forked_meanwhile_is_ended_too(tmp_path):
    """review/code/A54-380.md L5: an end read the table, then signalled, so a worker forked between the two into a
    session of its own was PID 1's by the kill and lived on. A kill stops what it found first, reads again until a read
    finds nothing new, then kills."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        time.sleep(0.1)
        processes.end(child.pid)
    finally:
        child.kill()
        child.wait()
    assert _gone(tmp_path) == []


def test_a_kill_under_a_run_ends_a_worker_its_parent_left_by_the_mark_it_carries(tmp_path):
    """review/code/A54-380.md L5: a worker whose parent exited before the end is PID 1's, under no process the end
    reads; it carries the run's mark (runs/children.py's MARKER), and the end finds it by that, with what is under it:
    a program it started without the mark, in a group of its own. The mark's value is this run's own, as a job's id
    is: another session's end at once ends none of this one's."""
    mark = os.urandom(8).hex()
    env = {**os.environ, "A55_MARK": mark}
    root = subprocess.Popen([sys.executable, "-c", DETACHES, str(tmp_path)], process_group=0, env=env)
    try:
        _until(lambda: (tmp_path / "detached").exists(), "the worker detached")
        _until(lambda: (tmp_path / "unmarked").exists(), "the worker's program started")
        processes.end_under(root.pid, signum=signal.SIGKILL, marked=("A55_MARK", mark))
        assert root.poll() is None
    finally:
        root.kill()
        root.wait()
    assert _gone(tmp_path, root.pid) == []


def test_a_sigterm_end_stops_nothing_and_reads_the_table_once(tmp_path, monkeypatch):
    """The stop is for SIGKILL alone: a SIGTERM or a SIGHUP end gives the tree its grace, which a stopped process could
    not take, and what ignores it is killed by a later end that stops first."""
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal, sys, time\n"
            "signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.2), sys.exit(3)))\n"
            "print('ready', flush=True)\n"
            "time.sleep(120)\n",
        ],
        process_group=0,
        stdout=subprocess.PIPE,
    )
    reads = []
    table = processes._table
    monkeypatch.setattr(processes, "_table", lambda: reads.append("ps") or table())
    try:
        assert child.stdout is not None and child.stdout.readline() == b"ready\n"
        processes.end(child.pid, signum=signal.SIGTERM)
        assert child.wait(timeout=10) == 3
        assert reads == ["ps"]
    finally:
        child.kill()
        child.wait()


def _kills(monkeypatch, stops: list[str] | None = None) -> list[str]:
    """The thread each of an end's SIGKILLs goes out from, as it sends them; each SIGSTOP's in stops, given one."""
    sent, sends = [], processes._signal

    def recorded(pids, groups, signum, spared=frozenset()):
        if signum == signal.SIGKILL:
            sent.append(threading.current_thread().name)
        elif signum == signal.SIGSTOP and stops is not None:
            stops.append(threading.current_thread().name)
        sends(pids, groups, signum, spared)

    monkeypatch.setattr(processes, "_signal", recorded)
    return sent


@pytest.mark.parametrize("failure", [processes.Blind, ValueError])
def test_a_kill_whose_second_read_fails_kills_what_it_stopped(tmp_path, monkeypatch, failure):
    """review/code/A55-386.md L1 and A55-389.md L1: a read of the table that cannot be made in the stop's rounds ends
    them, and what was stopped is killed, never left stopped; any other raise there is killed through too and raised
    in the caller after the kill, where a Blind is not."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    reads, raised = [], []
    table = processes._table

    def failing():
        reads.append("ps")
        if len(reads) == 2:
            raise failure("the second read fails")
        return table()

    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        monkeypatch.setattr(processes, "_table", failing)
        monkeypatch.setattr(threading, "excepthook", raised.append)
        kills = _kills(monkeypatch)
        with contextlib.nullcontext() if failure is processes.Blind else pytest.raises(failure):
            processes.end(child.pid)
        monkeypatch.undo()
        assert len(reads) == 2 and raised == [] and kills == ["proc-end"]
        assert child.wait(timeout=10) == -signal.SIGKILL and _stopped(tmp_path) == []
    finally:
        monkeypatch.undo()
        child.kill()
        child.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


# A helper that forks a process and says its pid, then, at a line, moves it into the group of the pid it is given, and
# at the next into a group of its own, saying so each time: the folder it is given is in each one's command line.
MOVES = (
    "import os, sys, time\n"
    "member = os.fork()\n"
    "if member == 0:\n"
    "    time.sleep(120)\n"
    "    os._exit(0)\n"
    "print(member, flush=True)\n"
    "sys.stdin.readline()\n"
    "os.setpgid(member, int(sys.argv[2]))\n"
    "print('joined', flush=True)\n"
    "sys.stdin.readline()\n"
    "os.setpgid(member, member)\n"
    "print('left', flush=True)\n"
    "time.sleep(120)\n"
)


def _moved(helper: subprocess.Popen, reads: list) -> None:
    """MOVES's next move asked of helper, its word on it kept in reads."""
    assert helper.stdin is not None and helper.stdout is not None
    helper.stdin.write(b"move\n")
    helper.stdin.flush()
    reads.append(helper.stdout.readline())


@pytest.mark.parametrize("joins", ["after the first read", "before the end"])
def test_a_kill_stops_what_a_read_named_never_a_group_so_one_leaving_the_group_is_never_left_stopped(
    tmp_path, monkeypatch, joins
):
    """A56: a stop sent to a group reaches a process no read named, which can be in another group by the kill (a setsid
    racing the stop); where no later read named it, no kill did and it stayed stopped for good, the shape the fork
    storm's [ValueError] case above left on macOS's CI. Here a member of the root's group leaves it at the end's second
    read, which fails. Joining after the first read, no read finds it, and the stop goes to what the reads named alone;
    joining before, the first read names it (A57), and it is stopped and killed by its pid, out of the group."""
    root = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", str(tmp_path)], process_group=0)
    helper = subprocess.Popen(
        [sys.executable, "-c", MOVES, str(tmp_path), str(root.pid)],
        process_group=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    reads, table = [], processes._table
    assert helper.stdout is not None

    def leaving():
        reads.append("ps")
        if reads.count("ps") == 2:
            _moved(helper, reads)
            raise processes.Blind("the second read fails")
        read = table()
        if joins == "after the first read":
            _moved(helper, reads)
        return read

    try:
        member = int(helper.stdout.readline())
        if joins == "before the end":
            _moved(helper, reads)
        monkeypatch.setattr(processes, "_table", leaving)
        processes.end(root.pid)
        monkeypatch.undo()
        assert root.wait(timeout=10) == -signal.SIGKILL and _stopped(tmp_path) == []
        if joins == "before the end":
            assert reads == [b"joined\n", "ps", "ps", b"left\n"] and _gone(tmp_path, but=helper.pid) == []
        else:
            assert reads == ["ps", b"joined\n", "ps", b"left\n"] and os.getpgid(member) == member
    finally:
        monkeypatch.undo()
        for each in (root, helper):
            each.kill()
            each.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


# A helper that forks a process into the group of the pid it is given and says its pid; that process calls setsid at a
# line, then waits: the folder it is given is in each one's command line.
SETSIDS = (
    "import os, sys, time\n"
    "member = os.fork()\n"
    "if member == 0:\n"
    "    sys.stdin.readline()\n"
    "    os.setsid()\n"
    "    time.sleep(120)\n"
    "    os._exit(0)\n"
    "os.setpgid(member, int(sys.argv[2]))\n"
    "print(member, flush=True)\n"
    "time.sleep(120)\n"
)
# A run's root that forks a child and exits, the child forking as FORKS does, left in the root's group.
EXITS = "import os\nif os.fork():\n    os._exit(0)\n" + FORKS


def _state(pid: int) -> str:
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def test_a_kill_names_a_member_of_the_root_s_group_at_its_first_read_so_one_calling_setsid_after_is_killed(
    tmp_path, monkeypatch
):
    """review/code/A56-439.md M1, P1: since A56 a member of the root's group that no parentage names ran through the
    rounds unstopped, and one calling setsid at the second read escaped the kill, running. A read names every member
    of a group the kill signals, so it is stopped by its pid before that read and killed by its pid."""
    root = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", str(tmp_path)], process_group=0)
    helper = subprocess.Popen(
        [sys.executable, "-c", SETSIDS, str(tmp_path), str(root.pid)],
        process_group=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    reads, table = [], processes._table
    assert helper.stdin is not None and helper.stdout is not None

    def setsid():
        reads.append("ps")
        if len(reads) == 2:
            helper.stdin.write(b"setsid\n")
            helper.stdin.flush()
            _until(lambda: (state := _state(member)).startswith("T") or "s" in state, "the member stopped or a leader")
        return table()

    try:
        member = int(helper.stdout.readline())
        assert os.getpgid(member) == root.pid
        monkeypatch.setattr(processes, "_table", setsid)
        assert processes.end(root.pid) == [root.pid]
        monkeypatch.undo()
        assert root.wait(timeout=10) == -signal.SIGKILL and _stopped(tmp_path) == []
        assert _gone(tmp_path, but=helper.pid) == []
    finally:
        monkeypatch.undo()
        for each in (root, helper):
            each.kill()
            each.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


def test_a_kill_whose_root_exited_names_each_member_of_its_group_and_what_is_under_it(tmp_path):
    """review/code/A56-439.md M1, P2: a root that exited leaves its children in its group, under it no more, and since
    A56 such a child forked workers through the rounds that setsid out of the kill. A read names each member of the
    root's group with what is under it, so each worker it forked is stopped and killed by its pid, none left stopped."""
    root = subprocess.Popen([sys.executable, "-c", EXITS, str(tmp_path)], process_group=0)
    try:
        assert root.wait(timeout=10) == 0
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        time.sleep(0.1)
        assert processes.end(root.pid) == [root.pid]
        stopped = _stopped(tmp_path)
        assert _gone(tmp_path) == [] and stopped == []
    finally:
        root.kill()
        root.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


def test_a_kill_names_each_member_of_a_group_it_signals_never_of_this_group_a_spared_one_or_none():
    """A57: the members a kill names (_named) are every process of a group it signals, the groups it was given and each
    named pid's group as the table lists it, with what find takes under each, read again for a group a member brought;
    never one of this process's group, a spared group, or group 0, which ps may show a zombie in."""
    own = os.getpgrp()
    table = {
        10: (1, "a start", 10),
        11: (1, "a start", 10),
        12: (11, "a start", 12),
        13: (1, "a start", 12),
        14: (1, "a start", 14),
        15: (1, "a start", own),
        16: (1, "a start", 20),
        17: (1, "a start", 0),
        18: (1, "a start", 0),
        19: (1, "a start", 20),
    }

    def find(table, also):
        pids = [10, 16, 17]
        for each in also:
            pids.extend(under for under in (each, *processes.descendants(each, table)) if under not in pids)
        return pids

    assert processes._named(find, table, [10, 16, 17], set(), frozenset({20})) == [11, 12, 13]
    assert processes._named(find, table, [10, 16, 17], {14, own}, frozenset()) == [11, 12, 14, 19, 13]


def test_an_end_spares_the_groups_above_this_process_so_it_never_names_itself_or_what_started_it():
    """review/code/A57-441.md M1: a member of a group the kill signals can be a process above this one, and what is
    under it this process, which a stop by its pid would stop for good. The groups of this process and of each above
    it as the table lists them (_above) are spared, so no member of theirs is named."""
    own, parent = os.getpgrp(), os.getppid()
    table = {
        os.getpid(): (parent, "a start", own),
        parent: (900001, "a start", 900050),
        900001: (1, "a start", 900060),
        1: (0, "a start", 1),
        900070: (1, "a start", 900050),
    }

    def find(table, also):
        pids = [900070]
        for each in also:
            pids.extend(under for under in (each, *processes.descendants(each, table)) if under not in pids)
        return pids

    assert processes._above(table) == {own, 900050, 900060, 1}
    assert os.getpid() in processes._named(find, table, [900070], set(), frozenset())
    assert processes._named(find, table, [900070], set(), processes._above(table)) == []


def test_the_groups_above_this_process_are_each_one_s_whatever_group_its_child_shares():
    """A57, the coordinator on _above: a shell's job shares its group with what started it, and the walk up the parents
    goes on past a group already found, to every group above (a pid seen, or one the table lacks, ends it)."""
    own, parent = os.getpgrp(), os.getppid()
    table = {
        os.getpid(): (parent, "a start", own),
        parent: (900001, "a start", own),
        900001: (900002, "a start", 900050),
        900002: (900001, "a start", 900060),
    }
    assert processes._above(table) == {own, 900050, 900060}


# A process that starts, in its own group, one that waits and one that, in a group of its own, ends it with proc.end
# (ENDS, the lib folder and the folder given), each pid to the folder's "pids": the folder is in each one's command
# line.
ABOVE = (
    "import subprocess, sys, time\n"
    "folder, lib, ends = sys.argv[1:4]\n"
    "root = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', folder])\n"
    "ender = subprocess.Popen([sys.executable, '-I', '-c', ends, lib, str(root.pid), folder], process_group=0)\n"
    "open(folder + '/pids', 'w').write(f'{root.pid} {ender.pid}')\n"
    "time.sleep(120)\n"
)
ENDS = (
    "import sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from claude_vm import proc\n"
    "ended = proc.end(int(sys.argv[2]))\n"
    "open(sys.argv[3] + '/ended', 'w').write(str(ended))\n"
)


def test_an_end_whose_root_is_in_the_group_of_its_parent_kills_the_root_alone_and_stops_nothing_above(tmp_path):
    """review/code/A57-441.md M1, P3: X ends S, which X's parent A started in A's group. X's end named A as a member of
    S's group, and X itself under A, and stopped itself before any kill. It ends S alone: X returns, A runs on, and
    nothing is left stopped."""
    above = subprocess.Popen([sys.executable, "-c", ABOVE, str(tmp_path), str(REPO / "lib"), ENDS], process_group=0)
    pids, ended = tmp_path / "pids", tmp_path / "ended"
    started: list[int] = []
    try:
        _until(lambda: pids.exists() and len(pids.read_text().split()) == 2, "the root and the ender started")
        started.extend(int(each) for each in pids.read_text().split())
        _until(lambda: ended.exists() and ended.read_text() != "", "the end returned", timeout=10)
        assert ended.read_text() == f"[{started[0]}]"
        _until(lambda: _state(started[0]).startswith("Z"), "the root killed")
        assert above.poll() is None and not _state(above.pid).startswith(("T", "Z"))
        assert _stopped(tmp_path) == []
    finally:
        for pid in started:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        above.kill()
        above.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


# A run's root that starts a child in its own group, its pid to the folder's "child", and waits.
UNDER = (
    "import subprocess, sys, time\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', sys.argv[1]])\n"
    "open(sys.argv[1] + '/child', 'w').write(str(child.pid))\n"
    "time.sleep(120)\n"
)


def test_an_end_under_a_root_names_no_member_of_the_root_s_group_which_it_spares(tmp_path):
    """review/code/A57-441.md L1, P4: end_under never signals the root's group (aw cancel's last kill ends a run from
    another process, and an attached run's group holds just), so a process moved into it that is no child of the root
    is named by no read, the first or a round's, and runs on."""
    root = subprocess.Popen([sys.executable, "-c", UNDER, str(tmp_path)], process_group=0)
    helper = subprocess.Popen(
        [sys.executable, "-c", SETSIDS, str(tmp_path), str(root.pid)],
        process_group=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert helper.stdout is not None
    child_file = tmp_path / "child"
    try:
        member = int(helper.stdout.readline())
        _until(lambda: child_file.exists() and child_file.read_text().isdigit(), "the root's child started")
        child = int(child_file.read_text())
        assert processes.end_under(root.pid) == [child]
        _until(lambda: _state(child).startswith("Z"), "the root's child killed")
        assert root.poll() is None and not _state(member).startswith(("T", "Z"))
        assert _stopped(tmp_path) == []
    finally:
        for each in (root, helper):
            each.kill()
            each.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


def test_a_kill_whose_thread_cannot_start_stops_nothing_and_kills_from_the_caller(tmp_path, monkeypatch):
    """review/code/A55-388.md H1: the stop, the reads and the kill run on a thread started before anything is stopped;
    where it cannot start (`can't start new thread`, at the task limit a fork storm reaches), nothing is stopped and the
    kill goes out from the caller."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    start = threading.Thread.start

    def refused(thread):
        if thread.name == "proc-end":
            raise RuntimeError("can't start new thread")
        start(thread)

    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        monkeypatch.setattr(threading.Thread, "start", refused)
        kills = _kills(monkeypatch)
        processes.end(child.pid)
        monkeypatch.undo()
        assert kills == ["MainThread"]
        assert child.wait(timeout=10) == -signal.SIGKILL
        assert _stopped(tmp_path) == []
    finally:
        monkeypatch.undo()
        child.kill()
        child.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


@pytest.mark.parametrize("where", ["the thread's making", "the thread's start", "the join"])
def test_a_raise_before_the_kill_leaves_nothing_stopped(tmp_path, monkeypatch, where):
    """review/code/A55-386.md L2, A55-388.md H1, A55-389.md H2 and A55-390.md L1: a signal's handler that raises in the
    caller, where Python runs it, before the kill's thread exists or while the caller waits on it, cuts the end short
    there: where the thread never started, nothing was stopped and the caller kills; where it did, it stops and kills
    alone, and the end raises once the thread has ended, SIGQUIT held off till then."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    made, start, join, table, reads = (
        threading.Thread.__init__,
        threading.Thread.start,
        threading.Thread.join,
        processes._table,
        [],
    )
    caller, joining = threading.main_thread().ident, threading.Event()

    def handler(*_):
        raise RuntimeError("a handler's raise")

    def making(thread, *args, **kwargs):
        if kwargs.get("name") == "proc-end":
            signal.raise_signal(signal.SIGUSR1)
        made(thread, *args, **kwargs)

    def starting(thread):
        if thread.name == "proc-end":
            signal.raise_signal(signal.SIGUSR1)
        start(thread)

    def joined(thread, timeout=None):
        if thread.name == "proc-end":
            joining.set()
        join(thread, timeout)

    def reread():
        reads.append("ps")
        if len(reads) == 2 and joining.wait(5):
            signal.pthread_kill(caller, signal.SIGUSR1)
            time.sleep(0.1)
        return table()

    previous = signal.signal(signal.SIGUSR1, handler)
    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        if where == "the thread's making":
            monkeypatch.setattr(threading.Thread, "__init__", making)
        elif where == "the thread's start":
            monkeypatch.setattr(threading.Thread, "start", starting)
        else:
            monkeypatch.setattr(threading.Thread, "join", joined)
            monkeypatch.setattr(processes, "_table", reread)
        kills = _kills(monkeypatch)
        with pytest.raises(RuntimeError, match="a handler's raise") as raised:
            processes.end(child.pid)
        running = [each for each in threading.enumerate() if each.name == "proc-end"]
        for each in running:
            each.join(10)
        monkeypatch.undo()
        assert running == []
        landed = {"the thread's making": "making", "the thread's start": "starting", "the join": "joined"}[where]
        assert landed in [entry.name for entry in raised.traceback]
        assert child.wait(timeout=10) == -signal.SIGKILL
        assert _stopped(tmp_path) == []
        assert kills == (["proc-end"] if where == "the join" else ["MainThread"])
    finally:
        monkeypatch.undo()
        signal.signal(signal.SIGUSR1, previous)
        child.kill()
        child.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


@pytest.mark.parametrize("first", ["the thread", "the caller"])
def test_a_raise_as_the_kill_s_thread_starts_leaves_the_end_to_the_side_that_claimed_it(tmp_path, monkeypatch, first):
    """review/code/A55-389.md H1 and A55-390.md M1: a handler's raise taken in the caller while the kill's thread
    starts, once that thread exists, ends the tree from one side alone, the first to claim the end: the thread, once
    it has stopped the tree and reads it again, whose kill alone goes out, so nothing of a fork storm is left; or
    the caller, before the thread has, whose kill alone goes out and nothing is stopped. Nothing is left stopped or
    killed twice."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    start, killed, table, reads = threading.Thread.start, processes._killed, processes._table, []
    reread, raised_here = threading.Event(), threading.Event()

    def handler(*_):
        raise RuntimeError("a handler's raise")

    def starting(thread):
        start(thread)
        if thread.name == "proc-end" and (first == "the caller" or reread.wait(5)):
            signal.raise_signal(signal.SIGUSR1)

    def read():
        reads.append("ps")
        if len(reads) == 2:
            reread.set()
        return table()

    def held_back(*args):
        raised_here.wait(5)
        killed(*args)

    previous = signal.signal(signal.SIGUSR1, handler)
    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        monkeypatch.setattr(threading.Thread, "start", starting)
        monkeypatch.setattr(processes, "_table", read)
        if first == "the caller":
            monkeypatch.setattr(processes, "_killed", held_back)
        stops: list[str] = []
        kills = _kills(monkeypatch, stops)
        with pytest.raises(RuntimeError, match="a handler's raise") as raised:
            processes.end(child.pid)
        raised_here.set()
        for each in threading.enumerate():
            if each.name == "proc-end":
                each.join(10)
        monkeypatch.undo()
        assert "starting" in [entry.name for entry in raised.traceback]
        assert child.wait(timeout=10) == -signal.SIGKILL and _stopped(tmp_path) == []
        if first == "the thread":
            assert kills == ["proc-end"] and stops and _gone(tmp_path, child.pid) == []
        else:
            assert kills == ["MainThread"] and stops == []
    finally:
        monkeypatch.undo()
        signal.signal(signal.SIGUSR1, previous)
        child.kill()
        child.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


# An end's caller: it ends the pid it is given (a fork storm) with its _table read through a stand-in that, at the
# second read, which the kill's thread makes once it has stopped the tree, sends this process a SIGQUIT at its
# default; the lib folder it is given is where proc is. It writes no core.
QUITS = (
    "import os, resource, signal, sys, time\n"
    "sys.path.insert(0, sys.argv[2])\n"
    "from claude_vm import proc\n"
    "signal.signal(signal.SIGQUIT, signal.SIG_DFL)\n"
    "resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
    "table, reads = proc._table, []\n"
    "def read():\n"
    "    reads.append(1)\n"
    "    if len(reads) == 2:\n"
    "        os.kill(os.getpid(), signal.SIGQUIT)\n"
    "        time.sleep(0.1)\n"
    "    return table()\n"
    "proc._table = read\n"
    "proc.end(int(sys.argv[1]))\n"
    "time.sleep(10)\n"
)


def test_a_ctrl_backslash_between_the_stop_and_the_kill_waits_for_the_kill(tmp_path):
    """review/code/A55-389.md L3: SIGQUIT's default (a Ctrl-\\) would end the end's process between the stop and the
    kill, and leave the tree stopped for good; it is held off till the kill has gone out, and the process ends of it
    then."""
    child = subprocess.Popen([sys.executable, "-c", FORKS, str(tmp_path)], process_group=0)
    try:
        _until(lambda: (tmp_path / "forking").exists(), "the child forking")
        quit_ = subprocess.run(
            [sys.executable, "-I", "-c", QUITS, str(child.pid), str(REPO / "lib")], process_group=0, timeout=20
        )
        assert _stopped(tmp_path) == []
        assert quit_.returncode == -signal.SIGQUIT and child.wait(timeout=10) == -signal.SIGKILL
    finally:
        child.kill()
        child.wait()
        for pid in _left_running(tmp_path):
            processes.end(pid)


def test_an_end_s_one_read_of_the_table_and_the_environments_splits_as_the_table_alone():
    """macOS's ps -E prints the environment after a command, and an end reads both in one ps (SHOWN_TABLE_PS): each
    process's group after its parent, each start lstart's five words in C's locale, the same as a read of the table
    alone keeps, and a mark found only as a whole word after it. The first line is the pid ps ran as, left out."""
    shown = (
        "4000\n"
        "  101     1   101 Mon Dec  8 01:21:51 2026     /usr/bin/python3 -c x A55_MARK=7f HOME=/h\n"
        "  102   101   101 Tue Dec 16 11:02:03 2026     sleep 9 A55_MARK=7f0 PATH=/bin\n"
        " 4000   101   101 Tue Dec 16 11:02:04 2026     ps -axEww A55_MARK=7f\n"
        "  103   102   103 Tue Dec 16 11:02:04 2026\n"
    )
    table, marked = processes._listed(shown, "A55_MARK=7f")
    assert table == {
        101: (1, "Mon Dec 8 01:21:51 2026", 101),
        102: (101, "Tue Dec 16 11:02:03 2026", 101),
        103: (102, "Tue Dec 16 11:02:04 2026", 103),
    }
    assert marked == [101]
    alone = "4000\n  101     1   101 Mon Dec  8 01:21:51 2026\n"
    assert processes._listed(alone) == ({101: table[101]}, [])
