"""The idle shutdown's check, roles/common/files/idle_shutdown.py (§16.10): one table of what it finds on a VM last seen
in use some minutes ago, and whether it then powers the VM off at 45 minutes or writes the time down again. journalctl
and systemctl are stand-ins first on PATH, logind's sessions and the load average files of the test's. The same check
over a real logind, journal and sshd is the common role's scenario's (roles/common/molecule/default)."""

from __future__ import annotations

import time
import types

import pytest
from harness import REPO

CHECK = REPO / "roles" / "common" / "files" / "idle_shutdown.py"
# A login as long ago as the VM was last seen in use, which a shorter look back misses.
SINCE = 'echo aw-reader; case "$*" in *--since=-276?s*) echo dev;; esac'
OFF, ON, USED = "powers off", "stays on", "stays on, its time written down again"


@pytest.mark.parametrize(
    ("idle", "found", "outcome"),
    [
        pytest.param(46, {}, OFF, id="nobody-for-the-minutes"),
        pytest.param(44, {}, ON, id="nobody-for-less"),
        pytest.param(None, {}, USED, id="the-first-check-since-the-boot"),
        pytest.param(46, {"session": "USER=dev\nCLASS=user\nSTATE=active\n"}, USED, id="a-login"),
        pytest.param(46, {"session": "USER=dev\nCLASS=user\nSTATE=closing\n"}, USED, id="work-a-login-left-running"),
        pytest.param(46, {"session": "USER=aw-reader\nCLASS=user\nSTATE=active\n"}, OFF, id="a-status-read-s-login"),
        pytest.param(46, {"session": "USER=dev\nCLASS=manager\nSTATE=active\n"}, OFF, id="a-user-s-manager-alone"),
        pytest.param(46, {"journalctl": SINCE}, USED, id="a-login-since-the-last-check"),
        pytest.param(46, {"journalctl": "echo aw-reader"}, OFF, id="a-status-read-s-since"),
        pytest.param(46, {"systemctl": "echo active"}, USED, id="remote-control"),
        pytest.param(46, {"load": "0.00 0.90 0.00 1/99 1"}, USED, id="the-cpu"),
        pytest.param(46, {"session": None}, USED, id="logind-unread"),
        pytest.param(46, {"journalctl": "exit 1"}, USED, id="the-journal-unread"),
        pytest.param(46, {"systemctl": "exit 1"}, USED, id="the-unit-unread"),
        pytest.param(46, {"load": None}, USED, id="the-load-unread"),
    ],
)
def test_the_vm_powers_off_once_nobody_used_it_for_the_minutes(idle, found, outcome, tmp_path, monkeypatch) -> None:
    check = types.ModuleType("idle_shutdown")
    exec(compile(CHECK.read_text(), str(CHECK), "exec"), check.__dict__)
    state, off, load = tmp_path / "state", tmp_path / "off", tmp_path / "load"
    if found.get("session", "") is not None:
        (tmp_path / "sessions").mkdir()
    if found.get("session"):
        (tmp_path / "sessions" / "4").write_text(found["session"])
    if found.get("load", "") is not None:
        load.write_text(found.get("load", "0.90 0.10 0.90 1/99 1"))
    poweroff = f'if [ "$1" = poweroff ]; then echo > {off}; exit; fi\n'
    for name, script in (
        ("journalctl", found.get("journalctl", "")),
        ("systemctl", poweroff + found.get("systemctl", "echo inactive")),
    ):
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    for name, path in (("STATE", state), ("SESSIONS", tmp_path / "sessions"), ("LOAD", load)):
        monkeypatch.setattr(check, name, str(path))
    before = "" if idle is None else str(time.monotonic() - idle * 60)
    if before:
        state.write_text(before)
    check.main(45, "claude-remote-control")
    written = state.read_text() != before
    assert (USED if written else OFF if off.exists() else ON) == outcome
    assert not (written and off.exists())
