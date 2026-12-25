"""The harness every test that runs Ansible or a terminal shares (tests/unit/harness.py), held to what it promises: a
run inherits only what it names from the shell running pytest, git on a stand-in host never reaches the developer's
config, no run reads the terminal pytest runs at, a run that reaches for the desktop fails its test, and keys typed
before a prompt is ready still reach it; a lock a test's in-process run left held is let go at its end, and one whose
number it closed fails it (conftest.py's no_lock_left). Moved whole from test_remote_control_playbooks.py, which card
K28 deleted."""

from __future__ import annotations

import fcntl
import gc
import json
import os
import pty
import shutil
import signal
import socket
import subprocess
import sys
import time
import weakref
from pathlib import Path

import conftest
import pytest
import yaml
from harness import (
    DESKTOP_TOOLS,
    LOGINS,
    PASSED_ON,
    _env,
    _failures,
    _results,
    _run,
    _run_at_a_terminal,
    _stand_in_hosts,
    _take_the_terminal,
    placed,
)

# What the developer's shell may hold that would point a module under test at
# their own git, gh or Claude Code, with values that must never arrive.
DEVELOPER_ONLY = {
    "XDG_CONFIG_HOME": "/developer/.config",
    "GIT_CONFIG_GLOBAL": "/developer/.gitconfig",
    "GH_CONFIG_DIR": "/developer/.config/gh",
    "GH_TOKEN": "gho_fake-developer-token-0000",
    "GITHUB_TOKEN": "ghp_fake-developer-token-0000",
    "CLAUDE_CONFIG_DIR": "/developer/.claude",
}


def test_a_run_inherits_only_what_the_harness_names(tmp_path, monkeypatch):
    for name, value in DEVELOPER_ONLY.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("GIT_ASKPASS", "/developer/askpass.sh")
    monkeypatch.setenv("ANSIBLE_STDOUT_CALLBACK", "developer.own.callback")
    monkeypatch.setenv("ANSIBLE_COLLECTIONS_PATH", "/developer/collections")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    env = _env(tmp_path)
    assert not set(env) & {*DEVELOPER_ONLY, "GIT_ASKPASS", "ANSIBLE_STDOUT_CALLBACK"}, env
    inherited = {name for name in env if not name.startswith("ANSIBLE_") and name != "BROWSER"}
    assert all(name in PASSED_ON or name.startswith("LC_") for name in inherited), inherited
    # Passed on by name: where the Galaxy collections are, and the locale.
    assert env["ANSIBLE_COLLECTIONS_PATH"] == "/developer/collections"
    assert env["LC_ALL"] == "C.UTF-8"
    # The desktop stand-ins come first, and BROWSER is one of them.
    assert env["PATH"].split(os.pathsep)[0] == str(tmp_path / ".desktop")
    assert env["BROWSER"] == str(tmp_path / ".desktop" / "open")


def test_a_stand_in_host_never_sees_the_developer_s_git_gh_or_claude_config(tmp_path):
    hosts = _stand_in_hosts(tmp_path, {"probe": LOGINS["claude-ai"]})
    # Run the interpreter wrapper as a module would be, with everything a test
    # might pass on itself.
    seen = json.loads(
        subprocess.run(
            [
                hosts["probe"]["ansible_python_interpreter"],
                "-c",
                "import json, os; print(json.dumps(dict(os.environ)))",
            ],
            env={"PATH": os.environ["PATH"], "HOME": "/developer", **DEVELOPER_ONLY},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    home = tmp_path / "probe"
    assert seen["HOME"] == str(home)
    assert seen["XDG_CONFIG_HOME"] == str(home / ".config")
    assert seen["GIT_CONFIG_NOSYSTEM"] == "1"
    assert not set(seen) & (set(DEVELOPER_ONLY) - {"XDG_CONFIG_HOME"}), seen
    assert seen["PATH"].split(os.pathsep)[0] == str(tmp_path / "bin")


def test_git_on_a_stand_in_host_writes_inside_that_host_only(tmp_path, monkeypatch):
    if shutil.which("git") is None:
        pytest.skip("no git on this machine")
    # The developer's own global config, where git would write it: through
    # XDG_CONFIG_HOME, and through GIT_CONFIG_GLOBAL. Both are exported in the
    # shell running pytest.
    developer = tmp_path / "developer"
    xdg_config = developer / "xdg" / "git" / "config"
    xdg_config.parent.mkdir(parents=True)
    xdg_config.write_text("[user]\n\tname = The Developer\n")
    global_config = developer / "gitconfig"
    global_config.write_text("[user]\n\temail = developer@example.com\n")
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (xdg_config, global_config)}
    monkeypatch.setenv("XDG_CONFIG_HOME", str(developer / "xdg"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    root = tmp_path / "run"
    root.mkdir()
    hosts = _stand_in_hosts(root, {"probe": LOGINS["claude-ai"]})
    playbook = root / "git.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Write the global git config, as the clones and gh setup-git do, and read it back",
                    "hosts": "claude_vms",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Write",
                            "ansible.builtin.command": {"argv": ["git", "config", "--global", "user.name", "stand-in"]},
                        },
                        {
                            "name": "Read",
                            "ansible.builtin.command": {
                                "argv": ["git", "config", "--global", "--show-origin", "--list"]
                            },
                        },
                    ],
                }
            ]
        )
    )
    report = _run(root, playbook, hosts)
    assert report["rc"] == 0, _failures(report)
    listed = next(result["stdout_lines"] for name, _, result in _results(report) if name == "Read")
    assert listed, report
    for line in listed:
        origin = Path(line.split("\t")[0].removeprefix("file:")).resolve()
        assert origin.is_relative_to((root / "probe").resolve()), line
    assert "user.name=stand-in" in "\n".join(listed)
    assert before == {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before}


# A run of the harness from a process whose controlling terminal is a pseudo-
# terminal of the test's own, as pytest's is under `pytest -s`. It prints what
# the prompts took.
RUN_AT_A_TERMINAL = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from harness import _results, _run
report = _run(Path(sys.argv[2]), Path(sys.argv[3]), {}, timeout=30)
print(json.dumps({"rc": report["rc"], "said": [r.get("msg") for _, _, r in _results(report) if "msg" in r]}))
"""


def test_a_run_never_reads_the_terminal_pytest_runs_at(tmp_path):
    # pytest's own capture points fd 0 at /dev/null, so this matters only under
    # `pytest -s` at a terminal, where a run that inherited it would wait at a
    # prompt and take the developer's keystrokes. Here keys are typed at the
    # terminal throughout the run: a run reading it would take them, or wait.
    playbook = tmp_path / "prompts.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Ask, as the sign-ins do",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars_prompt": [{"name": "answer", "prompt": "Type here", "private": False, "default": "untyped"}],
                    "tasks": [
                        {"name": "Ask again", "ansible.builtin.pause": {"prompt": "Type here"}, "register": "paused"},
                        {"name": "Say", "ansible.builtin.debug": {"msg": "{{ answer }}|{{ paused.user_input }}"}},
                    ],
                }
            ]
        )
    )
    master, slave = pty.openpty()
    helper = subprocess.Popen(
        [sys.executable, "-c", RUN_AT_A_TERMINAL, str(Path(__file__).parent), str(tmp_path), str(playbook)],
        stdin=slave,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=_take_the_terminal,  # only signal, setsid and ioctl, safe beside xdist's thread
    )
    os.close(slave)
    os.set_blocking(master, False)
    deadline = time.monotonic() + 90
    try:
        while helper.poll() is None and time.monotonic() < deadline:
            for act in (lambda: os.write(master, b"typed-at-the-terminal\n"), lambda: os.read(master, 65536)):
                try:
                    act()
                except OSError:
                    pass
            time.sleep(0.5)
    finally:
        if helper.poll() is None:
            os.killpg(helper.pid, signal.SIGKILL)
        stdout, stderr = helper.communicate()
        os.close(master)
    assert helper.returncode == 0, stderr.decode(errors="replace")
    assert json.loads(stdout) == {"rc": 0, "said": ["untyped|"]}, stdout


# Calls every opener and clipboard in TOOLS, then BROWSER, each only if it
# resolves into DESKTOP: a stand-in.
REACH_FOR_THE_DESKTOP = """
for tool in $TOOLS; do
  found=$(command -v "$tool") || exit 3
  case $found in "$DESKTOP"/*) "$found" https://example.invalid/page ;; *) exit 4 ;; esac
done
case $BROWSER in "$DESKTOP"/*) "$BROWSER" https://example.invalid/page ;; *) exit 5 ;; esac
"""


def test_a_run_that_reaches_for_the_desktop_fails_its_test(tmp_path):
    # Every opener and clipboard the sign-ins look for, and BROWSER, resolve to
    # a stand-in, and a run that calls one fails its test. Only a stand-in is
    # ever called here, whatever PATH holds.
    playbook = tmp_path / "desktop.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Reach for the desktop, as a sign-in with its switch on would",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "name": "Call each opener and clipboard, if it is a stand-in",
                            "ansible.builtin.shell": REACH_FOR_THE_DESKTOP,
                            "environment": {"DESKTOP": str(tmp_path / ".desktop"), "TOOLS": " ".join(DESKTOP_TOOLS)},
                            "changed_when": False,
                        }
                    ],
                }
            ]
        )
    )
    with pytest.raises(pytest.fail.Exception, match="called this machine's browser or clipboard"):
        _run(tmp_path, playbook, {})
    calls = (tmp_path / ".desktop" / "calls.log").read_text().splitlines()
    assert calls == [f"{tool} https://example.invalid/page" for tool in (*DESKTOP_TOOLS, "open")], calls


def test_keys_typed_before_a_prompt_is_ready_still_reach_it(tmp_path):
    # pause flushes the terminal's input as it starts, so keys typed a moment
    # early are lost; the terminal driver waits for the prompt's raw mode, and
    # types again when the prompt has not taken its keys. Here the keys are due
    # a second before the prompt.
    playbook = tmp_path / "early.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Say a prompt is coming, then ask",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "tasks": [
                        {"name": "Say", "ansible.builtin.debug": {"msg": "a prompt comes in a second"}},
                        {"name": "Wait", "ansible.builtin.wait_for": {"timeout": 1}},
                        {"name": "Ask", "ansible.builtin.pause": {"prompt": "Type here"}, "register": "paused"},
                        {"name": "Answer", "ansible.builtin.debug": {"msg": "took {{ paused.user_input }}"}},
                    ],
                }
            ]
        )
    )
    steps = [(b"a prompt comes in a second", b"typed-early\n")]
    rc, output, log = _run_at_a_terminal(tmp_path, playbook, {}, {}, steps=steps, timeout=60)
    assert rc == 0, output
    assert "took typed-early" in log, output


def test_placed_copies_to_free_numbers_in_a_row_and_leaves_a_number_held_in_the_way_alone() -> None:
    # A number held where the second copy would go first, as a pytest worker holds numbers for its other tests.
    one, two = socket.socketpair()
    in_the_way = fcntl.fcntl(one.fileno(), fcntl.F_DUPFD, max(one.fileno(), two.fileno()) + 2)
    try:
        with placed((one.fileno(), two.fileno())) as first:
            assert in_the_way not in (first, first + 1)
            assert os.path.sameopenfile(first, one.fileno()) and os.path.sameopenfile(first + 1, two.fileno())
        assert os.path.sameopenfile(in_the_way, one.fileno())
    finally:
        os.close(in_the_way)
        one.close()
        two.close()


def test_placed_closes_no_copy_the_block_closed_and_fails_its_test() -> None:
    """A copy closed in the block (what wraps it closed, not detached) and its number taken by another holder: placed
    fails the test and closes nothing, so the other holder's descriptor stays open (review 629's finding 3); a copy
    closed and left free fails it too."""
    one, two = socket.socketpair()
    try:
        with pytest.raises(AssertionError, match="closed in its block"):
            with placed((one.fileno(),)) as first:
                os.close(first)
                other = fcntl.fcntl(two.fileno(), fcntl.F_DUPFD, first)
        assert other == first and os.path.sameopenfile(other, two.fileno())
        os.close(other)
        with pytest.raises(AssertionError, match="closed in its block"):
            with placed((two.fileno(),)) as first:
                os.close(first)
    finally:
        one.close()
        two.close()


def test_placed_finds_the_sockets_over_its_copies_beside_a_dead_weak_proxy() -> None:
    """placed's scan for sockets over its copies reads no attribute of an object, so a weak proxy whose referent is
    gone, anywhere in the worker, neither stops it nor leaves its copies open (review 629's finding 4)."""

    class Gone:
        pass

    held = Gone()
    dead = weakref.proxy(held)
    del held
    gc.collect()
    one, two = socket.socketpair()
    try:
        with pytest.raises(AssertionError, match="detach what wraps"):
            with placed((one.fileno(),)) as first:
                wrapped = socket.socket(fileno=first)
        assert wrapped.fileno() == -1 and dead is not None
        with pytest.raises(OSError):
            os.fstat(first)
    finally:
        one.close()
        two.close()


def _run_s_locks(tmp_path: Path) -> list[int]:
    """A job made, its fleet's and a machine's locks taken, and a block's lock held in this process, as an in-process
    run, or a block a raise left, leaves them: their numbers."""
    from claude_vm.fleet import paths
    from claude_vm.runs import job as jobs
    from claude_vm.runs import locks

    folder = tmp_path / "state" / paths.JOBS
    folder.mkdir(parents=True)
    made = jobs.create(folder, "deploy", "aw deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    locks.take(made, "machines", [("pve", "alpha")], "machine")
    block = locks._open(tmp_path / "state" / "block")
    locks._hold(block, fcntl.LOCK_EX)
    locks._IN_BLOCKS[block] = "a block's"
    taken = (number for _, number, _ in locks._TAKEN[jobs._key(made.folder)])
    return [jobs._HELD[jobs._key(made.folder)], *taken, block]


def test_the_locks_a_test_s_run_left_held_are_let_go_at_its_end(tmp_path: Path) -> None:
    """Each closed and forgotten, the test passing: its state folder moved first, as a test that renames its home does
    (test_aw_mixed_mark.py's import), which leaves each descriptor its lock's all the same."""
    from claude_vm.runs import job as jobs
    from claude_vm.runs import locks

    before = conftest._locks_now()
    numbers = _run_s_locks(tmp_path)
    os.rename(tmp_path / "state", tmp_path / "moved")
    assert len(numbers) == 4 and not conftest._let_go(before)
    held = {*jobs.locks_held(), *locks.locks_held()}
    for number in numbers:
        assert number not in held
        with pytest.raises(OSError):
            os.fstat(number)


def test_a_held_lock_whose_number_the_test_closed_is_forgotten_never_closed_again_and_fails_it(tmp_path: Path) -> None:
    """A number the test closed and another took since: forgotten, so no spawn fstat's it, and left open as its new
    holder's, the test failed with each lock's name."""
    before = conftest._locks_now()
    numbers = _run_s_locks(tmp_path)
    taken = []
    with open(os.devnull, "rb") as other:
        for number in numbers:
            os.close(number)
            taken.append(fcntl.fcntl(other.fileno(), fcntl.F_DUPFD, number))
        try:
            closed = conftest._let_go(before)
            assert taken == numbers and len(closed) == 4, closed
            assert closed[0].startswith("job ") and closed[3] == f"the lock of a block's, at {numbers[3]}", closed
            assert all(os.path.sameopenfile(number, other.fileno()) for number in taken)
        finally:
            for number in taken:
                os.close(number)
