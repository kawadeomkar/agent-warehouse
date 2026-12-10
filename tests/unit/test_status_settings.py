"""aw status's engine in parts: how it reaches a VM (lib/claude_vm/status/reach.py), apt's answer kept
(guest/helper/status_probe.py), what it makes of a VM's reads (found.py), and what is known of one VM by its name
(status/inputs.py).

Every connection is to a stand-in: nothing here reaches a VM or this machine's ssh, or reads the developer's ~/.ssh.
"""

from __future__ import annotations

import getpass
import json
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from harness import REPO, _executable, load_module
from test_route import _end, _until_gone

from claude_vm.status import engine, found, inputs, reach
from claude_vm.status import model as S

PROBE = load_module(
    REPO / "lib" / "claude_vm" / "guest" / "helper" / "status_probe.py", "status_probe_settings", register=False
)


# ------------------------------------------------------------------------------------- what one VM is known as ----


def test_each_vm_gets_its_own_name_in_what_is_said_of_it() -> None:
    config = {
        "per_vm": {"special": {"vm": {"marker": "kept as it was rendered"}, "reach": {"port": "2200"}}},
        "vm": {
            "claude": {"login_command": f"aw login {inputs.PLACEHOLDER} --only claude"},
            "tailscale": {"hostname": inputs.dns_label(inputs.PLACEHOLDER)},
        },
        "reach": {"port": ""},
    }
    alpha = inputs.for_vm(config, "Alpha.lab")
    assert alpha["claude"]["login_command"] == "aw login Alpha.lab --only claude"
    assert alpha["tailscale"]["hostname"] == "alpha-lab"
    assert inputs.for_vm(config, "special") == {"marker": "kept as it was rendered"}
    # Reached as its own settings under machines say, too.
    assert inputs.reach_for(config, "special") == {"port": "2200"}
    assert inputs.reach_for(config, "alpha") == {"port": ""}


# ------------------------------------------------------------------------------------------- reaching a VM ----


# A stand-in ssh that runs the command it is given here, as the VM's sshd would: what reach.py sends, its last word.
LOOPBACK = '#!/bin/sh\nfor last; do :; done\nexec /bin/sh -c "exec $last"\n'


def _how(tmp_path: Path, **more) -> dict:
    """How reach.py reaches a VM, over the loopback stand-in ssh, its sockets' folder the test's own."""
    loopback = tmp_path / "loopback-ssh"
    if not loopback.exists():
        _executable(loopback, LOOPBACK)
    return {
        "become": True,
        "become_exe": "sudo",
        "python": sys.executable,
        "host": "x",
        "user": "",
        "ssh_args": "",
        "ssh_executable": str(loopback),
        "control_dir": str(tmp_path / "cp"),
        **more,
    }


def _asked(tree: Path) -> dict:
    (tree / "proc" / "sys" / "kernel").mkdir(parents=True)
    (tree / "proc" / "sys" / "kernel" / "osrelease").write_text("6.8.0-85-generic\n")
    (tree / "proc" / "loadavg").write_text("0.42 0.31 0.20 1/123 4567\n")
    (tree / "proc" / "meminfo").write_text("MemTotal: 4 kB\nMemAvailable: 2 kB\n")
    (tree / "proc" / "uptime").write_text("100.0 1.0\n")
    return {"user": getpass.getuser(), "limit": 10, "system": {"root": str(tree), "upgrades": False, "editors": []}}


# A sudo that says no without the password it is given on stdin, and runs its command once it has it.
SUDO = """#!/bin/sh
echo "$*" >> "$(dirname "$0")/sudo.log"
case "$1" in
  -n) echo "sudo: a password is required" >&2; exit 1 ;;
  -S)
    IFS= read -r password
    [ "$password" = "$(cat "$(dirname "$0")/password")" ] || { echo "sudo: wrong password" >&2; exit 1; }
    shift 3
    [ "$1" != -H ] || shift
    exec "$@"
    ;;
esac
echo "stand-in sudo: unexpected: $*" >&2
exit 2
"""


def test_a_sudo_that_asks_is_given_the_password_on_stdin_alone(tmp_path) -> None:
    sudo = _executable(tmp_path / "sudo", SUDO)
    (tmp_path / "password").write_text("hun'ter\"2\n")
    read = reach.read(
        _how(tmp_path, become_exe=str(sudo)), _asked(tmp_path / "tree"), lambda _: None, lambda: "hun'ter\"2"
    )
    assert read["user"]["system"]["os"] == "" and read["user"]["system"]["kernel"] == "6.8.0-85-generic"
    logged = (tmp_path / "sudo.log").read_text()
    assert "-n -H" in logged and "-S -p  -H" in logged and "hun" not in logged


def test_a_sudo_that_asks_for_no_password_never_hands_it_to_python(tmp_path) -> None:
    # A sudo that lets it through unasked leaves the password on stdin, ahead of the script: Python's syntax error would
    # say that line, so what starts the probe drops everything before its mark.
    sudo = _executable(tmp_path / "sudo", '#!/bin/sh\nshift 3\n[ "$1" != -H ] || shift\nexec "$@"\n')
    fails_once = tmp_path / "sudo-once"
    _executable(
        fails_once,
        f'#!/bin/sh\nif [ "$1" = -n ]; then echo no >&2; exit 1; fi\nexec "{sudo}" "$@"\n',
    )
    read = reach.read(
        _how(tmp_path, become_exe=str(fails_once)), _asked(tmp_path / "tree"), lambda _: None, lambda: "not python (("
    )
    assert read["user"]["system"]["kernel"] == "6.8.0-85-generic", read


def test_where_sudo_cannot_be_had_the_user_s_reads_are_made_and_root_s_said_not_to_be(tmp_path) -> None:
    sudo = _executable(tmp_path / "sudo", '#!/bin/sh\necho "sudo: not in the sudoers file" >&2\nexit 1\n')
    asked = {**_asked(tmp_path / "tree"), "tailscale": {"wanted": True}}
    read = reach.read(_how(tmp_path, become_exe=str(sudo)), asked, lambda _: None, lambda: "")
    assert read["user"]["system"]["kernel"] == "6.8.0-85-generic"
    assert read["root"] == {"failed": True, "msg": "sudo refused: sudo: not in the sudoers file"}


def test_no_program_asked_for_the_password_means_it_is_never_read(tmp_path) -> None:
    # Asked only for sudo's password: with sudo out of the way, nothing asks.
    asked_for: list[int] = []
    read = reach.read(
        _how(tmp_path, become=False), _asked(tmp_path / "tree"), lambda _: None, lambda: asked_for.append(1) or ""
    )
    assert read["user"]["system"]["kernel"] == "6.8.0-85-generic" and asked_for == []


def test_ssh_that_cannot_connect_is_unreachable_with_its_own_words(tmp_path) -> None:
    ssh = _executable(
        tmp_path / "ssh", '#!/bin/sh\necho "ssh: connect to host x port 22: Connection refused" >&2\nexit 255\n'
    )
    how = _how(tmp_path, ssh_executable=str(ssh), control_dir=str(tmp_path / "cp"))
    read = reach.read(how, {"user": "dev"}, lambda _: None, lambda: "")
    assert read == {"unreachable": True, "msg": "ssh: connect to host x port 22: Connection refused"}


def test_a_vm_that_takes_the_connection_and_says_nothing_is_said_once_and_soon(tmp_path, monkeypatch) -> None:
    # A live VM did this: every ssh to it hung past its ConnectTimeout, and the engine tried each of sudo's three ways.
    monkeypatch.setattr(reach, "START_SECONDS", 1)
    calls = tmp_path / "calls"
    ssh = _executable(tmp_path / "ssh", f'#!/bin/sh\necho x >> "{calls}"\nexec sleep 30\n')
    how = _how(tmp_path, ssh_executable=str(ssh), control_dir=str(tmp_path / "cp"))
    read = reach.read(how, {"user": "dev"}, lambda _: None, lambda: "a-password")
    assert read["unreachable"] and "said nothing" in read["msg"], read
    assert S.status_refusal(read["msg"]) == "timeout"
    assert calls.read_text() == "x\n", "tried more than once"


@pytest.mark.parametrize(
    ("said", "wanted"),
    [
        ("not json\n[1,2,3]\n42\n", "exit 1"),
        ('{"started": true}\n', "exit 1"),
        ('{"started": true}\n{"user": {"n": 1e999}}\n', "exit 1"),
    ],
)
def test_what_a_vm_sends_is_read_with_care_for_its_shape(tmp_path, said: str, wanted: str) -> None:
    # A VM's root chooses every byte: anything that is not the probe's own document is no answer at all.
    interpreter = _executable(tmp_path / "python", f"#!/bin/sh\nprintf '{said}'\nexit 1\n")
    read = reach.read(
        _how(tmp_path, become=False, python=str(interpreter)), {"user": "dev"}, lambda _: None, lambda: ""
    )
    assert read.get("failed") and wanted in read["msg"], read


@pytest.mark.parametrize("number", ["1e999", "-1e999", "NaN", "Infinity", "-Infinity"])
def test_a_number_python_cannot_count_is_no_answer(number: str) -> None:
    with pytest.raises(ValueError, match="is not a number"):
        reach.loads(f'{{"n": {number}}}')
    assert reach.loads('{"n": 1.5e3, "m": 7, "s": "1e999"}') == {"n": 1500.0, "m": 7, "s": "1e999"}


@pytest.mark.parametrize("told_early", [False, True])
def test_what_cannot_be_made_of_one_vm_s_answer_costs_that_vm_alone(monkeypatch, told_early: bool) -> None:
    # Anything its root's answer makes the reading raise: never the whole report, which every other VM's is part of.
    def read(how, asked, early, password):
        if told_early:
            early({"user": {}})
        return {"user": {}, "root": {}}

    monkeypatch.setattr(reach, "read", read)

    def ssh_found(read, *_):
        if not read.get("failed"):
            raise OverflowError("cannot convert float infinity to integer")
        return {"unread": read["msg"]}

    monkeypatch.setattr(found, "ssh_found", ssh_found)
    landed = []
    run = engine.Run.__new__(engine.Run)
    run.opts, run.sections, run.known, run.kept, run.lock = None, ["system"], {}, {}, threading.Lock()
    run.screen = type(
        "Screen", (), {"land": lambda self, name, part, merge=False: landed.append((name, part, merge))}
    )()
    run.password = lambda name: ""
    vm = {"asked": {"user": "dev", "limit": 25, "system": {}}}
    run.probe("alpha", {"host": "x"}, vm, False, "alpha/9010")
    assert landed == [("alpha", {"ssh": {"unread": "cannot convert float infinity to integer"}}, True)]


def test_each_vm_s_password_is_asked_for_once_and_by_its_own_name() -> None:
    asked = []
    run = engine.Run.__new__(engine.Run)
    run.password_lock, run.passwords = threading.Lock(), {}
    run.config = {"password": lambda name: asked.append(name) or f"{name}-password"}
    assert [run.password("alpha"), run.password("beta"), run.password("alpha")] == [
        "alpha-password",
        "beta-password",
        "alpha-password",
    ]
    assert asked == ["alpha", "beta"]


def test_no_connection_is_made_once_the_run_has_ended(tmp_path, monkeypatch) -> None:
    # A run that failed or was refused ends every probe, and a probe about to start finds the run over.
    monkeypatch.setattr(reach, "_over", threading.Event())
    ran = tmp_path / "ran"
    interpreter = _executable(tmp_path / "python", f"#!/bin/sh\ntouch {ran}\n")
    reach.end_all()
    read = reach.read(
        _how(tmp_path, become=False, python=str(interpreter)), {"user": "dev"}, lambda _: None, lambda: ""
    )
    assert read == {"failed": True, "msg": "the run ended before it was reached"} and not ran.exists()


# A run that ends at once (os._exit, which runs no thread's finally) right after end_all, while a probe's connection is
# still being started on a thread of its pool: the connection running, and Popen held for a second before it returns.
ENDS_AT_ONCE = r"""
import os, subprocess, sys, threading, time
lib, program, ssh, cp, pid_file = sys.argv[1:6]
sys.path.insert(0, lib)
from claude_vm.status import reach
started = threading.Event()


class Held(subprocess.Popen):
    def __init__(self, argv, *args, **kwargs):
        super().__init__(argv, *args, **kwargs)
        if argv[:1] == [ssh]:
            with open(pid_file + ".part", "w") as written:
                written.write(str(self.pid))
            os.rename(pid_file + ".part", pid_file)
            started.set()
            time.sleep(1)


subprocess.Popen = Held
how = {"become": False, "python": program, "host": "x", "user": "", "ssh_args": "", "ssh_executable": ssh,
       "control_dir": cp}
threading.Thread(target=reach.read, args=(how, {"user": "dev"}, lambda _: None, lambda: ""), daemon=True).start()
if not started.wait(10):
    sys.exit("the stand-in connection never started")
reach.end_all()
os._exit(0)
"""


def _over_ssh(tmp_path: Path) -> tuple[str, str]:
    """The loopback stand-in ssh and a folder for its sockets: (ssh, control_dir)."""
    how = _how(tmp_path)
    return how["ssh_executable"], how["control_dir"]


def test_a_connection_being_started_is_ended_by_end_all_before_the_run_ends_at_once(tmp_path) -> None:
    # just status's Ctrl-C ends every probe, then its process at once: a connection whose start was still under way
    # when end_all ran is waited for and ended with the rest, never left to run on by itself under init.
    program = _executable(tmp_path / "python", "#!/bin/sh\nexec sleep 60\n")
    pid_file = tmp_path / "pid"
    pids: tuple[int, ...] = ()
    try:
        ran = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                ENDS_AT_ONCE,
                str(REPO / "lib"),
                str(program),
                *_over_ssh(tmp_path),
                str(pid_file),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if pid_file.exists():
            pids = (int(pid_file.read_text()),)
        assert ran.returncode == 0 and pids, ran.stderr
        assert _until_gone(*pids), "the probe's connection was left running after its run had ended"
    finally:
        _end(*pids)


def test_a_vm_that_sends_too_much_is_cut_off(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(reach, "LINE_BYTES", 1024)
    script = "#!/bin/sh\necho '{\"started\": true}'\nhead -c 100000 /dev/zero | tr '\\000' x\n"
    interpreter = _executable(tmp_path / "python", script)
    read = reach.read(
        _how(tmp_path, become=False, python=str(interpreter)), {"user": "dev"}, lambda _: None, lambda: ""
    )
    assert read == {"failed": True, "msg": "it sent more than it may"}


def test_ssh_is_told_the_host_key_options_first(tmp_path) -> None:
    how = _how(
        tmp_path,
        ssh_args="-o StrictHostKeyChecking=yes -o UpdateHostKeys=no",
        host="192.0.2.60",
        user="dev",
        control_dir=str(tmp_path / "cp"),
        port=2222,
        key="/k",
    )
    argv = reach.command(how)
    assert argv[1:5] == ["-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no"]
    assert argv[argv.index("-p") + 1] == "2222" and argv[argv.index("-i") + 1] == "/k"
    assert argv[argv.index("-l") + 1] == "dev" and argv[-2] == "192.0.2.60"
    assert argv[-1].startswith("sudo -n -H ") and "/usr/bin/python3" not in argv[-1] or sys.executable in argv[-1]


# ------------------------------------------------------------------------------------- the engine's waves ----


def test_every_vm_s_address_is_asked_for_before_any_vm_s_history() -> None:
    # A later VM's probe starts on its own address, never behind the history of the VMs listed before it.
    vms = [{"vmid": 9000 + n, "node": "pve", "name": f"vm{n}", "status": "running"} for n in range(3)]
    kinds = [item["kind"] for item in engine._second_wave(vms, None, [], {"vm0", "vm1", "vm2"})]
    assert kinds[:6] == ["config", "network"] * 3 and set(kinds[6:]) == {"api"}


def test_a_vm_not_read_further_gets_none_of_its_own_reads() -> None:
    # On a node that is down, nameless, or one of two of a name: each read would wait out its timeout for nothing.
    vms = [{"vmid": 9000 + n, "node": "pve", "name": f"vm{n}", "status": "running"} for n in range(3)]
    items = engine._second_wave(vms, None, [], {"vm0"})
    assert [item["kind"] for item in items[:6]] == ["config", "network"] * 3
    assert {item["vmid"] for item in items if item["kind"] == "api"} == {9000}


def test_no_more_vms_are_read_at_once_than_run_forks() -> None:
    assert (
        '"forks": _count(value["run_forks"])' in (REPO / "lib" / "claude_vm" / "cli" / "status_inputs.py").read_text()
    )
    run = engine.Run.__new__(engine.Run)
    run.fleet = {"forks": "20"}
    sizes = []
    for count in (30, 3, 0):
        pool = run.probes(count)
        sizes.append(pool._max_workers)
        pool.shutdown()
    assert sizes == [20, 3, 1]


def test_a_vm_s_proxmox_and_ssh_parts_are_both_kept_whichever_lands_first() -> None:
    # Two threads land them: neither may replace the other.
    proxmox, ssh = {"api": {"read": True}, "drift": []}, {"ssh": {"system": {}}}
    for order in ((proxmox, ssh), (ssh, proxmox)):
        screen = engine.Screen(["vms"], True)
        for part in order:
            screen.land("alpha", part, merge=True)
        assert screen.found["alpha"] == {**proxmox, **ssh}
    source = (REPO / "lib" / "claude_vm" / "status" / "engine.py").read_text()
    # The probe's two, and a VM not read for the hop's sake (unread_through).
    assert source.count("self.screen.land(name,") == source.count("merge=True)") == 3


@pytest.mark.parametrize(
    "answer",
    [b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{"data"', b"NOT HTTP AT ALL\r\n\r\n"],
    ids=["cut-short", "not-http"],
)
def test_a_read_cut_short_or_not_http_is_that_read_failed(answer: bytes) -> None:
    # http.client's own errors (IncompleteRead, BadStatusLine) are no OSError: each is one read failed, not the run.
    one = _got(answer)
    assert one["status"] == -1 and one["msg"].startswith("Request failed: ") and one["json"] is None


def test_a_refusal_whose_body_never_arrives_is_that_read_s_status_alone() -> None:
    one = _got(b"HTTP/1.1 500 Oops\r\nContent-Length: 100\r\n\r\nshort")
    assert one["status"] == 500 and one["msg"] == "HTTP Error 500: Oops" and one["json"] is None


def _got(answer: bytes) -> dict:
    """What one GET makes of a server that answers it with these bytes and hangs up."""
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        connection, _ = server.accept()
        with connection:
            connection.recv(65536)
            connection.sendall(answer)

    threading.Thread(target=serve, daemon=True).start()
    fleet = {"url": f"http://127.0.0.1:{server.getsockname()[1]}", "headers": {}, "timeout": 5}
    api = engine.Proxmox({**fleet, "ca_path": "", "validate": True})
    try:
        one = api.get("version")
    finally:
        api.pool.shutdown()
        server.close()
    return one


# ---------------------------------------------------------------------------------------- apt's answer kept ----


def _system(upgrades_on=True, known=None):
    return {"root": "/nonexistent", "upgrades": upgrades_on, "timeout": 1, "editors": [], "known": known or {}}


def test_a_known_package_state_needs_no_simulation(monkeypatch) -> None:
    monkeypatch.setattr(PROBE, "apt_key", lambda: "k1")

    def never(limit):
        raise AssertionError("the simulation ran")

    monkeypatch.setattr(PROBE, "upgrades", never)
    told = []
    found_ = PROBE.user_reads(
        {"limit": 5, "system": _system(known={"key": "k1", "upgrades": 7, "security": 2})}, "/h", told.append
    )
    system = found_["system"]
    assert (system["upgrades"], system["security"], system["upgrades_key"]) == (7, 2, "k1")
    assert told == [] and "upgrades_pending" not in system


def test_an_unknown_one_is_simulated_and_everything_else_said_first(monkeypatch) -> None:
    monkeypatch.setattr(PROBE, "apt_key", lambda: "k2")
    monkeypatch.setattr(PROBE, "upgrades", lambda limit: {"upgrades": 3, "security": 1})
    told = []
    found_ = PROBE.user_reads({"limit": 5, "system": _system(known={"key": "stale", "upgrades": 7})}, "/h", told.append)
    assert found_["system"]["upgrades"] == 3 and found_["system"]["upgrades_key"] == "k2"
    assert len(told) == 1 and told[0]["system"]["upgrades_pending"] is True and told[0]["system"]["upgrades"] is None


def test_the_engine_keeps_each_vm_s_answer_by_its_name_and_id(tmp_path, monkeypatch) -> None:
    read = {"user": {"system": {"upgrades": 3, "security": 1, "upgrades_key": "k3", "unread": {}}}, "root": {}}
    monkeypatch.setattr(reach, "read", lambda how, asked, early, password: read)
    run = engine.Run.__new__(engine.Run)
    run.opts, run.sections, run.known, run.kept, run.lock = None, ["system"], {}, {}, __import__("threading").Lock()
    run.screen = type("Screen", (), {"land": lambda self, *_, **__: None})()
    run.password = lambda name: ""
    vm = {
        "asked": {"user": "dev", "limit": 25, "system": {}},
        "claude": {},
        "github": {},
        "tailscale": {},
        "vpn": "none",
        "projects_dir": "",
    }
    run.probe("alpha", {"host": "x"}, vm, False, "alpha/9010")
    assert run.kept == {"alpha/9010": {"key": "k3", "upgrades": 3, "security": 1}}


def test_only_what_the_sections_read_is_asked_for() -> None:
    run = engine.Run.__new__(engine.Run)
    run.sections = ["system"]
    run.known = {"a/1": {"key": "k"}}
    settings_ = {
        "asked": {"user": "dev", "limit": 25, "system": {}, "claude": {}, "github": {}, "work": {}, "tailscale": {}}
    }
    asked = run.asked(settings_, "a/1")
    assert set(asked) == {"user", "limit", "system"} and asked["system"]["known"] == {"key": "k"}
    assert found.parts_wanted(["vms", "storage"]) == set()
    assert found.parts_wanted(["access"]) == {"tailscale"}
    assert found.parts_wanted(["work"]) == {"system", "work"}
    assert found.parts_wanted(["sign-ins"]) == {"claude", "github", "tailscale"}


# --------------------------------------------------------------------------------- what a VM's reads mean ----

GITHUB = {
    "user": "dev",
    "auth": True,
    "auth_method": "auto",
    "token_wanted": False,
    "token_set": False,
    "configure_command": "just deploy x --tags github_projects",
    "login_command": "just login x --only github",
    "workflow_asked": False,
}
ALL_SETTINGS = {
    "claude": {},
    "github": GITHUB,
    "tailscale": {},
    "vpn": "none",
    "projects_dir": "",
}


def test_a_read_that_failed_is_said_by_name_and_the_others_kept() -> None:
    read = {
        "user": {"system": {"failed": True, "msg": "it took longer than 25 s"}, "github": {"found": False}},
        "root": {},
    }
    part = found.ssh_found(read, ALL_SETTINGS, "x", "192.0.2.1", ["system", "sign-ins"], False)
    assert part["unread"]["system"] == "it took longer than 25 s"
    assert part["github"]["line"].startswith("gh is not installed")
    assert part["reached"] and part["system"] is None


def test_a_connection_refused_says_nothing_was_read() -> None:
    part = found.ssh_found(
        {"unreachable": True, "msg": "Connection refused"}, ALL_SETTINGS, "x", "h", ["system"], False
    )
    assert part["reached"] is False and part["refusal"] == "refused" and part["unreachable"] == "Connection refused"


def test_the_whole_probe_failing_is_each_read_s_reason() -> None:
    part = found.ssh_found({"failed": True, "msg": "no python here"}, ALL_SETTINGS, "x", "h", ["system", "work"], False)
    assert (
        part["reached"] and part["unread"]["system"] == "no python here" and part["unread"]["work"] == "no python here"
    )


def test_an_early_read_shows_a_spinner_only_where_apt_is_working() -> None:
    assert S.status_system_read({"upgrades_pending": True, "unread": {}})["upgrades_pending"] is True


def _device_flow_read() -> dict:
    status = {
        "hosts": {"github.com": [{"active": True, "state": "success", "login": "octocat", "scopes": "gist, repo"}]}
    }
    return {"user": {"github": {"found": True, "kind": "oauth", "status": {"rc": 0, "stdout": json.dumps(status)}}}}


@pytest.mark.parametrize(("asked", "lacks"), [(False, False), (True, True)])
def test_a_device_flow_login_lacks_the_workflow_scope_only_where_the_settings_ask_for_it(asked, lacks) -> None:
    settings_ = {**ALL_SETTINGS, "github": {**GITHUB, "workflow_asked": asked}}
    part = found.ssh_found({**_device_flow_read(), "root": {}}, settings_, "x", "h", ["sign-ins"], False)
    assert ("lacks the workflow scope" in part["github"]["line"]) is lacks, part["github"]


def test_the_engine_asks_whether_the_login_scopes_name_workflow() -> None:
    source = (REPO / "lib" / "claude_vm" / "cli" / "status_inputs.py").read_text()
    assert '"workflow_asked": "workflow" in _listed(value["github_login_scopes"])' in source


def test_garbage_from_a_vm_is_said_not_raised() -> None:
    settings_ = {**ALL_SETTINGS, "github": {**GITHUB, "auth": True}}
    read = {"user": {"github": {"found": True, "status": {"rc": 0, "stdout": "{" * 100000}}}, "root": {}}
    part = found.ssh_found(read, settings_, "x", "h", ["sign-ins"], False)
    assert part["github"]["signed_in"] is False or part["unread"]["github"]
