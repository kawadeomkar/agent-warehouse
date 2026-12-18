"""A fleet with no Proxmox host, from init onward (card J14; lib/claude_vm/engine/init.py's road for machines alone,
engine/init_machines.py, fleet/opened.py's machines_alone; docs/architecture/engine/4-engine.md §16.4 and §16.9).

In this process: init --machines beside each option that belongs to Proxmox refused with its sentence; the line init
--check says of each marker read; the client of a run with no Proxmox host, which sends nothing; and init --check's
lines against F30's stand-in machines whose sudo asks nothing, asks a password that is held, asks one that is not held,
and refuses the one held, beside one whose ssh does not answer and one whose host key is not filed.

Through tools/aw, against E4's fake Proxmox, which is sent nothing: `init --no-prompt --machines` writes the fleet's
folder with no host in it and prints machines.yml's form; with a stand-in machine listed, `init --check` passes, `deploy
--adopt pi` adopts and configures it, `status pi` reads it, and `login pi` refuses it as in a fleet with a host. At a
pseudo-terminal, from a shell, init answered machines and stopped with a Ctrl-Z at the GitHub question, then killed,
ends 143 with its lock free, and the next run answered machines writes the same folder.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import AW, SWAPPED, _run, environment, nested_aw, run_aw
from aw_machine import SSH_FOLDER, Machine, layer1_host, machine, ssh_stand_in
from live_kit import ESCAPES
from test_aw_adopt import OWNER, _four, _play, made, worker_fleet  # noqa: F401
from test_aw_adopt import _given as _adopt_given
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _no_terminal as _adopt_deploy
from test_aw_configure import TOUCHED
from test_aw_engine_init import DOWN, ENTER, _files, _home, _init, fake, pki, short_home  # noqa: F401

from claude_vm.engine import adoption, configure, init_checks, init_machines
from claude_vm.engine import init as engine_init
from claude_vm.fleet import overrides, paths, sealed
from claude_vm.fleet import record as fleet_record
from claude_vm.fleet.opened import NoHost
from claude_vm.guest import marker
from claude_vm.pve.answers import ProxmoxError
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema import printer, rules
from claude_vm.schema.patterns import full
from claude_vm.schema.words import EXITS, VERBS
from claude_vm.secret import Secret
from claude_vm.ssh import runner

FLEET = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
PASSWORD = "the-right-one"
# init's options that set up a Proxmox host, each refused by name beside --machines.
PROXMOX = (
    "address", "host", "token_user", "token_id", "token_secret_file", "storage", "bridge", "certificate", "pool",
    "print_commands",
)  # fmt: skip
# aw_kit's SWAPPED, its markers the test's, and init_machines' sudo the stand-in's, which refuses one named by its path.
HOSTLESS = SWAPPED.replace(
    "sys.argv = sys.argv[2:]\n",
    "from claude_vm.engine import init_machines\n\ninit_machines.BECOME = 'sudo'\nsys.argv = sys.argv[2:]\n",
)


# ---------------------------------------------------------------- in this process ----


def test_machines_beside_each_option_of_proxmox_is_refused_with_its_sentence(monkeypatch) -> None:
    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    longs = {option.field: option.long for option in VERBS["init"].options}
    rule = rules.RULES["init.7"]
    for field in PROXMOX:
        option = next(option for option in VERBS["init"].options if option.field == field)
        given = True if option.kind == "flag" else "x"
        assert rule.check({"machines": True, field: given}) == (
            "error: aw init --machines sets up a fleet of the machines machines.yml lists, with no Proxmox host: it"
            f" takes no --{longs[field]}, which each set up a Proxmox host"
        ), field
        assert rule.check({field: given}) is None
    shared = {"machines": True, "github_user": "octocat", "tailscale": "on", "no_prompt": True, "check": False}
    assert rule.check(shared) is None
    assert rules.PROXMOX_OWN == PROXMOX
    # init --check --host names the host it checks.
    assert {*PROXMOX, "machines"} - {"host"} <= set(engine_init.CHECK_REFUSES)


def test_the_line_of_each_marker_read(monkeypatch) -> None:
    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    reads = {
        "this": (marker.Fields(FLEET, marker.NONE), init_checks.OK),
        "none": (marker.Absent(), init_checks.NOTE),
        "theirs": (marker.Fields(OTHER, marker.NONE), init_checks.PROBLEM),
        "held": (marker.Fields(OTHER, CONTROLLER), init_checks.PROBLEM),
        "odd": (marker.Unreadable("permission"), init_checks.PROBLEM),
        "dir": (marker.Unreadable("directory"), init_checks.PROBLEM),
    }
    said = {name: init_machines._marker_line(FLEET, name, read) for name, (read, _) in reads.items()}
    assert {name: check.state for name, check in said.items()} == {name: state for name, (_, state) in reads.items()}
    assert said["this"].line == f"  ok   this: its marker says this fleet, {FLEET}"
    assert said["none"].line == (
        f"  note none: it carries no marker, so it is not adopted into this fleet, {FLEET}: to adopt it, run aw"
        " deploy none at a terminal and answer y"
    )
    assert said["theirs"].text == f"theirs: its marker says fleet {OTHER}, controller none, another fleet's; this" + (
        f" fleet is {FLEET}"
    )
    assert said["theirs"].fix == (
        f"a machine is in one fleet at a time, so taking it takes it from fleet {OTHER}: to take it into this fleet,"
        " run aw deploy theirs at a terminal and type theirs when it asks"
    )
    assert said["odd"].text == f"odd: its marker cannot be read (permission); this fleet is {FLEET}"
    assert said["dir"].fix == "" and "a directory stands where its marker goes" in said["dir"].text
    for name, (read, _) in reads.items():
        assert adoption.status_line(FLEET, read, machine=name) in (None, said[name].text + ".", said[name].text)


def test_the_client_of_a_run_with_no_proxmox_host_sends_nothing() -> None:
    client = NoHost()
    with pytest.raises(ProxmoxError, match="this run reaches no Proxmox host, so nothing was sent"):
        client.resources("vm")
    with pytest.raises(ProxmoxError):
        client._deliver("GET", "version")
    with pytest.raises(ProxmoxError, match=r"nothing was sent \(GET nodes/pve/tasks\)"):
        client.clones_running("pve", 100)
    client.close()
    assert repr(client) == "Proxmox(none)"


def test_machines_with_the_token_s_variable_set_is_refused(home) -> None:
    environ = {**os.environ, "AGENT_WAREHOUSE_TOKEN_SECRET": "a-secret"}
    variable = engine_init.taken(environ)
    with pytest.raises(engine_init.Refused) as refused:
        engine_init.given({"machines": True, "no_prompt": True}, cwd=str(home), environ=environ, variable=variable)
    assert refused.value.sentence == (
        "error: AGENT_WAREHOUSE_TOKEN_SECRET is set, and --machines sets up a fleet with no Proxmox host, which holds"
        " no token: unset it; nothing was written"
    )


def test_init_check_reads_what_the_fleet_is_and_says_a_hosts_file_as_a_fault(home, monkeypatch) -> None:
    # fleet.json alone, as init --print-commands leaves it: no host and no machine, so the host's checks say so; a file
    # where fleet/hosts goes is one -- line, never a traceback.
    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    where = paths.home(harness.REPO)
    fleet_record.write(where, fleet_record.first(FLEET))

    def said() -> list[str]:
        found = init_checks.check(where, "", environ=dict(os.environ), job=None, write=False)
        return [each.line for each in asyncio.run(found)[0].checks]

    no_host = "nothing is checked on the Proxmox host: the fleet has no host yet: aw init sets up the first"
    assert said() == [f"  --   {no_host}"]
    (paths.fleet_dir(where) / "hosts").write_text("")
    [line] = said()
    assert line.startswith("  --   nothing is checked: ") and "cannot be read" in line, line


@pytest.fixture
def alone(home) -> Iterator[paths.Home]:
    """The fleet's folder as init --no-prompt --machines writes it, in this process: no host in it."""
    where = paths.home(harness.REPO)
    environ = dict(os.environ)
    typed = engine_init.given({"machines": True, "no_prompt": True}, cwd=str(home), environ=environ)
    asyncio.run(engine_init.unattended(where, typed, environ=environ))
    yield where


@pytest.fixture
def job(alone) -> Iterator[jobs.Job]:
    stood = jobs.create(paths.jobs_dir(alone), "init", "init --check", None, [], {"kind": "terminal"}, True)
    rundir.make(stood)
    yield stood
    rundir.remove(stood)
    jobs.drop(stood)


def _listed(where: paths.Home, home: Path, stood: dict[str, Machine], keyed: tuple[str, ...]) -> None:
    """stood listed in machines.yml, the host key of each of keyed filed under its listed identity, a / of each own."""
    text = "".join(f"{one.name}:\n  address: {one.address}\n  user: {one.account}\n" for one in stood.values())
    (paths.fleet_dir(where) / "machines.yml").write_text(text)
    known = home / ".ssh" / "agent-warehouse.known_hosts"
    known.parent.mkdir(parents=True, exist_ok=True)
    with known.open("a") as handle:
        handle.writelines(f"{runner.listed_identity(name)} {stood[name].key}\n" for name in keyed)
    for one in stood.values():
        (one.directory / "slash" / "var" / "lib").mkdir(parents=True)
        (one.directory / "slash" / "etc").mkdir()
        (one.directory / "slash" / "etc" / "os-release").write_text("ID=debian\n")


def test_the_four_sudo_lines_against_stand_in_machines(alone, job, home, tmp_path, engine_guard, monkeypatch) -> None:
    root = tmp_path / "machines"
    stood = {name: machine(root, name) for name in ("easy", "gone", "unkeyed", "vaulted")}
    stood |= {name: machine(root, name, sudo_password=PASSWORD) for name in ("held", "unheld", "wrong")}
    _listed(alone, home, stood, ("easy", "held", "unheld", "wrong", "gone"))
    engine_guard.first_on_path(ssh_stand_in(root, [one for name, one in stood.items() if name != "gone"]))
    roots = {runner.listed_identity(name): (str(one.directory / "slash"), *OWNER) for name, one in stood.items()}
    real = marker.read

    async def read(job, target, **more):
        return await real(job, target, **{**more, "stand_in": roots[target.identity], "python": "python3"})

    held = {"held": Secret(PASSWORD), "wrong": Secret("not-it")}
    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    monkeypatch.setattr(marker, "read", read)
    monkeypatch.setattr(init_machines, "BECOME", "sudo")
    # A call of six seconds, not twenty: a wrong password's session ends at sudo's asking again (card J22), and one
    # whose sudo says other words REFUSAL_GRACE before the call's end.
    monkeypatch.setattr(init_machines, "LIMITS", runner.Limits(seconds=6, silent=None))
    monkeypatch.setattr(init_machines, "password_of", lambda host, name: held.get(name))
    # Review 493's F6: the fleet's vault holds vaulted's key, which this computer files none of.
    vaulted = {runner.listed_identity("vaulted"): (stood["vaulted"].key,)}
    monkeypatch.setattr(sealed, "host_keys", lambda where, key: vaulted)
    checked = asyncio.run(init_machines.check(alone, init_checks._Said(job), environ=dict(os.environ), key=None))
    lines = [check.line for check in checked.checks]
    sudo = [line for line in lines if ": sudo " in line]
    assert sudo[:3] == [
        "  ok   easy: sudo asks nothing",
        "  ok   held: sudo asks a password, and takes the one the vault holds",
        "  !!   unheld: sudo asks a password, and the vault holds none, so its right to run as root is not checked:"
        " put the machines' sudo password in it with aw vault vm_password",
    ], lines
    wrong = "  !!   wrong: sudo asks a password, and refused with the one the vault holds ("
    assert len(sudo) == 4 and sudo[3].startswith(wrong) and "Sorry, try again." in sudo[3], lines
    assert stood["wrong"].failures() == ["wrong"], stood["wrong"].failures()
    assert re.fullmatch(r"  !!   gone: not reached \(.+\)", next(line for line in lines if "gone" in line)), lines
    assert [line for line in lines if "unkeyed" in line] == [
        "  !!   unkeyed: no host key of it is filed here, so it is not reached: aw deploy unkeyed at a terminal shows"
        " its key's fingerprint and files the key on your y"
    ]
    assert [line for line in lines if "vaulted" in line] == [
        "  note vaulted: no host key of it is filed here, and the fleet's vault holds one, so it is not reached: aw"
        " deploy vaulted files that key here and asks nothing"
    ]
    absent = f"  note easy: it carries no marker, so it is not adopted into this fleet, {_fleet_id(alone)}: to adopt"
    assert absent + " it, run aw deploy easy at a terminal and answer y" in lines, lines
    assert checked.exit == EXITS["refused"]
    # The password is sent where sudo -n asked for one, and only where one is held.
    asked = {name: [(call["n"], call["S"]) for call in _sudo(stood[name])] for name in ("easy", "held", "unheld")}
    assert asked == {"easy": [(True, False)], "held": [(True, False), (False, True)], "unheld": [(True, False)]}


def _sudo(one: Machine) -> list[dict]:
    log = one.directory / "sudo.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _fleet_id(where: paths.Home) -> str:
    found = fleet_record.read(where)
    assert found is not None
    return found.fleet


# ---------------------------------------------------------------- the program's own runs ----


def _swapped(given: dict[str, object], first: Path, *words: str):
    """aw <words> with no terminal, its system play, its marker and init_machines' sudo the test's (HOSTLESS)."""
    where = _home().root
    argv = [sys.executable, "-I", "-c", HOSTLESS, json.dumps(given), *nested_aw(*words, home=where)[2:]]
    ran = _run(
        words, home=where, stdin="", env=None, cwd=None, program=AW, timeout=180, first_on_path=(first,), argv=argv
    )
    return ran, " ".join((ran.stdout + ran.stderr).split())


def _given(stood: dict[str, Machine], play: Path) -> dict[str, object]:
    keyed = {runner.listed_identity(name): one for name, one in stood.items()}
    return {
        "play": str(play),
        "connections": {identity: layer1_host(one) for identity, one in keyed.items()},
        "markers": {identity: [str(one.directory / "slash"), *OWNER] for identity, one in keyed.items()},
    }


def test_one_machine_and_no_host_pass_init_check_and_a_deploy_of_the_machine(fake, tmp_path) -> None:  # noqa: F811
    sent = len(fake.calls())
    ran = _init(fake, "--no-prompt", "--machines", "--github-user", "octocat", "--tailscale", "off")
    said = " ".join(ran.stdout.split())
    assert ran.returncode == 0, (ran.stdout, ran.stderr)
    where = _home()
    fleet_id = _fleet_id(where)
    assert full("fleet_id", fleet_id) and fleet_id == fleet_id.lower()
    key = paths.key_file(where)
    beside = {str(key.relative_to(where.root))} if key.is_relative_to(where.root) else set()
    assert set(_files()) == {"fleet/fleet.json", "fleet/settings.yml", "fleet/vault.age", *beside}
    assert key.exists() and not paths.client_file(where).exists()
    assert dict(overrides.read(where, None).fleet.settings) == {"github_username": "octocat", "vpn": "none"}
    assert f"the fleet {fleet_id}, a fleet of machines alone" in said, said
    assert "nothing was sent to any Proxmox host: this fleet has none" in said, said
    assert "list each machine the fleet adopts in fleet/machines.yml, as: pi: address: 192.0.2.40 user: me" in said
    assert "note no machine is listed in fleet/machines.yml yet, so none is checked: list each, then run" in said
    assert len(fake.calls()) == sent
    # One machine listed: init --check passes it, and a deploy adopts it and configures it.
    root = where.root.parent / "machines"
    pi = machine(root, "pi")
    first = ssh_stand_in(root, [pi])
    _listed(where, where.root, {"pi": pi}, ("pi",))
    given = _given({"pi": pi}, _play(tmp_path))
    ran, said = _swapped(given, first, "init", "--check")
    assert ran.returncode == EXITS["done"], said
    assert "ok pi: answers, its host key the one filed here ok pi: sudo asks nothing note pi: it carries no" in said
    ran, said = _swapped(given, first, "deploy", "--adopt", "pi")
    assert ran.returncode == EXITS["done"], said[-3000:]
    assert (pi.directory / "slash" / marker.PATH.lstrip("/")).read_bytes() == _four("pi", fleet_id)
    assert all((pi.home / TOUCHED.format(part=part)).exists() for part in configure.SYSTEM_PARTS), said
    assert len(fake.calls()) == sent


def test_status_reads_and_login_refuses_a_machine_of_a_fleet_with_no_host(fake) -> None:  # noqa: F811
    sent = len(fake.calls())
    assert _init(fake, "--no-prompt", "--machines").returncode == 0
    where = _home()
    root = where.root.parent / "machines"
    pi = machine(root, "pi")
    first = ssh_stand_in(root, [pi])
    _listed(where, where.root, {"pi": pi}, ("pi",))
    ran = run_aw("status", "pi", "--json", "--only", "system", home=where.root, first_on_path=(first,), timeout=180)
    report = json.loads(ran.stdout)
    assert ran.returncode == report["exit"] == 0 and [vm["name"] for vm in report["vms"]] == ["pi"], ran.stderr
    off = ("--set", "login_desktop=false", "--set", "claude_code_remote_control=false")
    ran = run_aw("login", "pi", "--only", "claude", *off, home=where.root, first_on_path=(first,), timeout=180)
    said = " ".join((ran.stdout + ran.stderr).split())
    # Since J10 login signs a listed machine in, against no host where it names machines alone; pi, not adopted, is
    # refused by its marker before anything of its sign-ins is read, here as in a fleet with a host.
    assert ran.returncode == EXITS["machine_refused"] and "the fleet has no host" not in said, said
    assert "pi: it carries no marker, so it is not adopted into this fleet" in said, said
    assert "To adopt it, run aw deploy pi at a terminal and answer y" in said, said
    assert len(fake.calls()) == sent


def test_a_fleet_with_a_host_refuses_machines_and_a_machine_s_runs_send_proxmox_nothing(made, tmp_path) -> None:  # noqa: F811
    pi = _adopt_listed(made, "pi")["pi"]
    where = paths.home(harness.REPO)
    first = (made.root / SSH_FOLDER,)
    sent = len(harness._pve_requests(made.directory))
    kept = {path: path.read_bytes() for path in sorted(paths.fleet_dir(where).rglob("*")) if path.is_file()}
    ran = run_aw("init", "--no-prompt", "--machines", home=made.home, first_on_path=first, timeout=180)
    said = " ".join((ran.stdout + ran.stderr).split())
    assert ran.returncode == EXITS["refused"], said
    assert "error: aw init --machines sets up a fleet with no Proxmox host, and this fleet has the host " in said, said
    assert "list each machine in fleet/machines.yml, which its first deploy adopts; nothing was written" in said, said
    assert {path: path.read_bytes() for path in kept} == kept
    ran, said = _adopt_deploy(made, _adopt_given({"pi": pi}, _play(tmp_path)), "--adopt", "pi")
    assert ran.returncode == EXITS["done"], said[-3000:]
    assert (pi.directory / "slash" / marker.PATH.lstrip("/")).read_bytes() == _four("pi", _fleet_id(where))
    ran = run_aw("status", "pi", "--json", "--only", "system", home=made.home, first_on_path=first, timeout=180)
    report = json.loads(ran.stdout)
    assert ran.returncode == report["exit"] == 0 and [vm["name"] for vm in report["vms"]] == ["pi"], ran.stderr
    assert len(harness._pve_requests(made.directory)) == sent


# A run of aw init from the shell, and the shell's `kill %1` of a stopped one: up to five seconds for it to be gone.
RUN = b'"$PY" -I "$AW_PROGRAM" init\n'
KILLED = (
    b"P=$(jobs -p %1); kill %1; for i in $(seq 100); do kill -0 $P 2>/dev/null || break; sleep 0.05; done; "
    b'if kill -0 $P 2>/dev/null; then echo "stuck=$((1))"; kill -9 %1; else echo "gone=$((1))"; fi\n'
)
ENDED = re.compile(rb"\bended=(\d+)")
KIND_ASKED = b"What the fleet runs on"


def _menu(*keys: bytes):
    """keys typed a moment apart once the terminal is in its raw mode, as a menu puts it: up to ten seconds for it."""

    def typed(master: int, output: bytes) -> None:
        end = time.monotonic() + 10
        while not harness._in_raw_mode(master) and time.monotonic() < end:
            time.sleep(0.05)
        for key in keys:
            os.write(master, key)
            time.sleep(0.15)

    return typed


def test_at_a_terminal_a_stopped_question_ends_143_and_machines_writes_the_fleet(fake, tmp_path) -> None:  # noqa: F811
    # At the first question, a menu whose keys are raw, a Ctrl-Z is a key it has no use for (runs/ask.py); at the
    # GitHub question after it, a line, the run stopped and killed (kill %1) ends 143 with its lock free, as the next
    # run, answered machines, shows.
    sent = len(fake.calls())
    shell = tmp_path / "shell"
    shell.mkdir()
    where = _home()
    program = nested_aw(home=where.root)[2]
    env = environment(where.root, {"TERM": "xterm-256color", "PY": sys.executable, "AW_PROGRAM": program}, (fake.ssh,))
    prompt = harness.SHELL_PROMPT
    steps = [(prompt, b"ulimit -c 0\n"), (prompt, RUN), (KIND_ASKED, _menu(b"\x1a", DOWN, ENTER))]
    steps += [(b"GitHub username: ", b"\x1a"), (b"Stopped", []), (prompt, KILLED)]
    steps += [(prompt, RUN), (KIND_ASKED, _menu(DOWN, ENTER)), (b"GitHub username: ", b"\n")]
    steps += [(b"\r\nVPN\r\n", _menu(ENTER))]
    steps += [(prompt, b'echo "ended=$?"\n'), (prompt, b"exit\n")]
    output, _ = harness._in_a_shell(shell, env, steps, timeout=300)
    said = " ".join(ESCAPES.sub("", output.decode(errors="replace")).replace("\r", "").split())
    assert b"stuck=1" not in output and b"gone=1" in output and b"Terminated" in output, said
    assert [int(each) for each in ENDED.findall(output)] == [EXITS["done"]], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(where))]
    assert ("cancelled", 128 + signal.SIGTERM) in [(record["outcome"], record["exit"]) for record in records], said
    assert "nothing was sent to any Proxmox host: this fleet has none" in said, said
    assert full("fleet_id", _fleet_id(where)) and not (paths.fleet_dir(where) / "hosts").exists()
    assert dict(overrides.read(where, None).fleet.settings) == {"vpn": "none"}
    assert len(fake.calls()) == sent
