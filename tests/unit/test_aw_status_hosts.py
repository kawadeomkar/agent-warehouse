"""aw status against one host of a fleet of two (lib/claude_vm/cli/status.py and status_inputs.py; docs/architecture/
§16.3).

The fleet is E4's folder with a second host, nuc, set up by init against a fake Proxmox of its own, each with a token of
its own. A run reads the host --host names, else the current one (client.yml's current_host), and nothing of the other:
its API, its token and its settings are the host's own, every command a line names ends with ` --host <host>`, and the
other host's name is one no VM may be named after. `aw status --host nuc --json` sends its GETs to nuc's fake alone,
none to pve's. A run that names no host and no VM reads every host at once, a child of the program each (card G44):
merged as one report, the vault opened once, and ended whole by a Ctrl-C.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from aw_kit import aw_at_a_terminal, run_aw, run_launcher
from fleet_fixture import HOST, Template, recorded, refusing_ssh, whole_fleet, with_port
from harness import ENGINE_POOL, REPO, _executable, _free_port, _pve, _pve_requests, _pve_vm, _text, fake_fleet
from pki import proxmox_pki
from test_aw_cli_imports import _checkout

from claude_vm import proc
from claude_vm.cli import status, status_inputs
from claude_vm.fleet import hosts, overrides, paths, vaultkey
from claude_vm.runs import children
from claude_vm.schema.words import STATUS_EXITS, VERBS
from claude_vm.secret import Secret
from claude_vm.status import engine, inputs
from claude_vm.status import hosts as across
from claude_vm.status.model import FIELD_LIMIT, status_clean
from claude_vm.text import one_line

OTHER = "nuc"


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
def two(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's fleet with its host pve, then nuc beside it against a fake of its own: pve's, nuc's, each fake's folder."""
    first_dir, second_dir = tmp_path / f"fake-{HOST}", tmp_path / f"fake-{OTHER}"
    first_dir.mkdir()
    second_dir.mkdir()
    for first_base in fake_fleet(first_dir, engine=True, certificate=(pki["cert"], pki["key"])):
        pve = whole_fleet(home, first_base, first_dir, pki, template=worker_fleet)
        recorded(first_base, (9010, 9011, 9012))
        for second_base in fake_fleet(second_dir, engine=True, certificate=(pki["cert"], pki["key"])):
            nuc = whole_fleet(home, second_base, second_dir, pki, host=OTHER, fleet=pve.fleet)
            recorded(second_base, (9010, 9011, 9012))
            engine_guard.first_on_path(refusing_ssh(home))
            yield pve, nuc, first_dir, second_dir


def _read_by(config: dict, two) -> str:
    """The host whose API took the token of config's client, and the other's was sent nothing."""
    _, _, first_dir, second_dir = two
    before = len(_pve_requests(first_dir)), len(_pve_requests(second_dir))
    with config["pool"]["client"] as client:
        client.version()
    sent = len(_pve_requests(first_dir)) - before[0], len(_pve_requests(second_dir)) - before[1]
    return {(1, 0): HOST, (0, 1): OTHER}[sent]


def _current(name: str) -> None:
    where = paths.home(REPO)
    hosts.make_current(hosts.Layout(where), name, overrides.read(where, None).client.digest)


def test_each_host_is_read_with_its_own_api_token_and_settings_and_says_its_name(two) -> None:
    where = paths.home(REPO)
    overrides.set(where, "vm_searchdomain", "nuc.internal", OTHER, overrides.read(where, OTHER).host.digest)
    for name, domain in ((HOST, ""), (OTHER, "nuc.internal")):
        config = status_inputs.load(where, name, status_inputs.Opts(), environ=os.environ)
        other = OTHER if name == HOST else HOST
        assert _read_by(config, two) == name
        assert config["fleet"]["settings"]["host_flag"] == f" --host {name}"
        assert config["fleet"]["hosts"] == ["localhost", name, other]
        assert config["hop"]["name"] == name
        assert config["vm"]["drift"]["searchdomain"] == domain
        assert config["vm"]["claude"]["login_command"].endswith(f" --host {name}")


def test_a_run_without_host_reads_the_current_one(two) -> None:
    where = paths.home(REPO)
    for name in (OTHER, HOST, OTHER):
        _current(name)
        assert status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)["hop"]["name"] == name
    current = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
    assert _read_by(current, two) == OTHER


def test_a_host_that_is_none_of_the_fleet_s_is_refused_before_anything_is_read(two) -> None:
    with pytest.raises(status_inputs.Refused) as refused:
        status_inputs.load(paths.home(REPO), "elsewhere", status_inputs.Opts(), environ=os.environ)
    assert "elsewhere" in refused.value.sentence


def test_aw_status_host_json_asks_that_host_s_api_alone(two, home, tmp_path) -> None:
    _, _, first_dir, second_dir = two
    # pve the current host: --host nuc reads nuc in its place.
    _current(HOST)
    before = len(_pve_requests(first_dir)), len(_pve_requests(second_dir))
    checkout = _checkout(tmp_path / "made", {"status": "cli.status:main"})
    words = ("status", "--host", OTHER, "--json")
    ran = run_launcher(*words, home=home, launcher=checkout / "aw", first_on_path=(refusing_ssh(home),), timeout=180)
    assert ran.returncode in (0, 1, 2), ran.stderr[-2000:]
    report = json.loads(ran.stdout)
    assert {"alpha", "beta", "gamma"} <= {vm["name"] for vm in report["vms"]}
    assert len(_pve_requests(first_dir)) == before[0]
    sent = _pve_requests(second_dir)[before[1] :]
    assert sent and {request["method"] for request in sent} == {"GET"}


# The verbs whose lines take --host, by the table: each such line a report names, of a fleet of two hosts, names the
# host it was read from (`logs` and `help` take none), at its end but where the printer puts it before a form's
# placeholders (the code form's).
_HOSTED = sorted(name for name, verb in VERBS.items() if any(option.long == "host" for option in verb.options))
_NAMED = re.compile(rf"\baw ({'|'.join(map(re.escape, _HOSTED))})\b")


def _lines(text: str) -> list[str]:
    """Each line of an aw verb that takes --host, in text whose whitespace is made one space (the text report wraps a
    line at its width): from the program's name to the next one's, or to a sentence's "(" after it."""
    flat = " ".join(text.split())
    starts = [found.start() for found in re.finditer(r"\baw ", flat)] + [len(flat)]
    return [
        re.split(r" \(| · ", flat[start:end])[0].rstrip(" ,.;:")
        for start, end in zip(starts, starts[1:], strict=False)
        if _NAMED.match(flat, start)
    ]


def _commands(value, key=""):
    """Every command the JSON document names: each item's command and every *_command, wherever it is."""
    if isinstance(value, dict):
        return [found for inner_key, inner in value.items() for found in _commands(inner, inner_key)]
    if isinstance(value, list):
        return [found for inner in value for found in _commands(inner, key)]
    return [value] if isinstance(value, str) and value and (key == "command" or key.endswith("_command")) else []


def test_every_line_of_a_report_of_the_second_host_ends_with_its_host(two, home, tmp_path) -> None:
    # On nuc: delta a member with no record, whose line deletes it; alpha and beta running with no host key filed
    # here, whose line files it; and the model's own lines.
    _, nuc, _, _ = two
    _pve_vm(nuc.base, 9013, "delta")
    _pve(nuc.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9013")
    _current(HOST)
    # The checkout at a long path: a line names the program by the path it was started by, so every command of the
    # report is longer than a field's limit (status/model.py's FIELD_LIMIT), and its --host, which comes last, is kept.
    checkout = _checkout(tmp_path / ("a-checkout-at-a-long-path-" * 4), {"status": "cli.status:main"})
    assert len(f"{checkout}/aw destroy delta") > FIELD_LIMIT
    named = []
    for words in (("status", "--host", OTHER, "--json"), ("status", "--host", OTHER)):
        first = (refusing_ssh(home),)
        ran = run_launcher(*words, home=home, launcher=checkout / "aw", first_on_path=first, timeout=180)
        assert ran.returncode in (0, 1, 2), ran.stderr[-2000:]
        texts = _commands(json.loads(ran.stdout)) if "--json" in words else [ran.stdout]
        lines = [line for text in texts for line in _lines(text)]
        assert lines and [line for line in lines if f" --host {OTHER} " not in f"{line} "] == [], lines
        named += lines
    for wanted in ("aw destroy delta", "aw deploy alpha --only provision", "aw deploy beta --only provision"):
        assert sum(wanted in line for line in named) >= 2, (wanted, named)


def test_aw_s_printed_lines_and_commands_are_kept_whole_and_any_other_field_cut() -> None:
    # A command from a checkout at a long path: aw's run keeps it whole, where 2.x's cut it at a field's limit; any
    # other field is cut, and aw's printed lines (settings' "lines") are kept whole.
    long = f"/{'a-long-path/' * 12}aw deploy alpha --only configure --host nuc"
    assert len(long) > FIELD_LIMIT
    vm, cut = {"configure_command": long, "name": long}, one_line(long, FIELD_LIMIT)
    opts, screen = SimpleNamespace(cache=None), SimpleNamespace(sections=["vms"])
    config = {"fleet": {"settings": {}}, "run": {"names": []}}
    assert engine.Run(opts, screen, config, None, "aw").clean(vm) == {"configure_command": long, "name": cut}
    for key in ("lines", "ways"):
        assert status_clean({key: {"reconfigure": long}}) == {key: {"reconfigure": long}}


# ------------------------------------------------------------------------------------- every host at once ----


def _port(name: str, port: int) -> None:
    layout = hosts.Layout(paths.home(REPO))
    hosts.write(layout, name, layout.state(name).digest, change=lambda raw: raw.update({"api_port": port}))


def test_a_run_that_names_no_host_reads_each_once_and_a_silent_one_fails_it_only_as_the_current(
    two, home, tmp_path
) -> None:
    """Each fake takes its own host's token alone, so a child handed another's would be refused; the key's command,
    which may ask at the terminal, runs once for every host. A name both hosts have is the first run's problem."""
    _, _, first_dir, second_dir = two
    _current(HOST)
    key, asked = vaultkey.place(paths.home(REPO), None, environ=os.environ), tmp_path / "asked"
    command = _executable(tmp_path / "key", f"#!/bin/sh\necho >> '{asked}'\nexec cat '{key}'\n")
    before = len(_pve_requests(first_dir)), len(_pve_requests(second_dir))
    given = ("--only", "vms", "--set", f"vault_key_command={command}")
    ran = run_aw("status", "--json", *given, home=home, first_on_path=(refusing_ssh(home),), timeout=180)
    assert (ran.returncode, ran.stderr) == (1, ""), ran
    report = json.loads(ran.stdout)
    rows = [(one["name"], one["current"], one["failed"]) for one in report["hosts"]]
    assert rows == [(OTHER, False, None), (HOST, True, None)]
    of = {one["name"]: one["report"] for one in report["hosts"]}
    assert report["proxmox"] == of[HOST]["proxmox"] and report["known_at"] == of[HOST]["known_at"]
    assert {(vm["host"], vm["name"]) for vm in report["vms"]} >= {(HOST, "alpha"), (OTHER, "alpha")}
    shared = [
        (it["host"], it["level"]) for it in report["attention"] if it["vm"] == "alpha" and "name too" in it["text"]
    ]
    assert sorted(shared) == sorted([(HOST, "problem"), (OTHER, "problem")]), report["attention"]
    assert _text(asked) == "\n"
    for directory, sent in zip((first_dir, second_dir), before, strict=True):
        assert {request["method"] for request in _pve_requests(directory)[sent:]} == {"GET"}
    _port(OTHER, _free_port())
    ran = run_aw("status", "--only", "vms", home=home, first_on_path=(refusing_ssh(home),), timeout=180)
    assert (ran.returncode, of[HOST]["exit"]) == (0, 1), ran
    lines = ran.stdout.splitlines()
    assert [line for line in lines if len(line) > 100] == [] and lines[1] == "", ran.stdout
    assert re.search(r"\bjust (?!now)", ran.stdout) is None, ran.stdout
    assert [line for line in lines if line.startswith(f"▸ {HOST} · ")], ran.stdout
    assert f"{OTHER} · not read" in lines and "2 hosts" in lines[0], ran.stdout


def test_a_host_that_cannot_be_read_is_said_in_its_block_and_the_other_is_read(two, home) -> None:
    # nuc's own settings.yml gone: nothing gives its node, storage and bridge, so its files cannot be used
    # (fleet/hosts.py's unusable). pve, the current host, is read as ever, and the run's exit is its report's.
    _current(HOST)
    (hosts.Layout(paths.home(REPO)).hosts_dir / OTHER / overrides.SETTINGS).unlink()
    why = (
        "does not set proxmox_node, proxmox_storage, proxmox_bridge, which each host sets for itself:"
        f" aw init --host {OTHER} writes them"
    )
    on_path = (refusing_ssh(home),)
    ran = run_aw("status", "--json", "--only", "vms", home=home, first_on_path=on_path, timeout=180)
    report = json.loads(ran.stdout)
    rows = {one["name"]: one for one in report["hosts"]}
    assert ran.returncode == report["exit"] == rows[HOST]["exit"], ran.stderr[-2000:]
    assert rows[OTHER]["failed"].endswith(why) and rows[OTHER]["report"] is None, rows[OTHER]
    assert rows[HOST]["failed"] is None and {vm["host"] for vm in report["vms"]} == {HOST}, rows[HOST]
    ran = run_aw("status", "--only", "vms", home=home, first_on_path=on_path, timeout=180)
    said = " ".join(ran.stdout.split())
    assert f"{OTHER} · cannot be read: " in said and why in said, ran.stdout
    assert ran.returncode == report["exit"] and f"▸ {HOST} · " in ran.stdout, ran.stderr[-2000:]


@pytest.mark.parametrize("sent", [None, signal.SIGTERM, signal.SIGHUP], ids=["ctrl-c", "sigterm", "sighup"])
def test_a_run_stopped_ends_every_host_s_read_and_what_it_started(two, home, sent) -> None:
    """Two hosts that take a connection and never answer: the Ctrl-C, or the signal to the run alone, comes once both
    reads wait on them, and each is gone while its host still holds the connection."""
    _current(HOST)
    silent = [socket.create_server(("127.0.0.1", 0)) for _ in range(2)]
    for name, server in zip((HOST, OTHER), silent, strict=True):
        _port(name, server.getsockname()[1])
    reads: dict[int, str] = {}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if not reads and len(select.select(silent, [], [], 0)[0]) == 2:
            reads.update({pid: start for pid, start in proc.snapshot(process.pid).items() if pid != process.pid})
            if sent is None:
                os.write(master, b"\x03")
            else:
                process.send_signal(sent)

    try:
        on_path = (refusing_ssh(home),)
        rc, output = aw_at_a_terminal("status", home=home, first_on_path=on_path, act=act, size=(100, 30), timeout=120)
        until = time.monotonic() + 3
        while (left := [pid for pid, (_, start) in proc._table().items() if reads.get(pid) == start]) and (
            time.monotonic() < until
        ):
            time.sleep(0.05)
    finally:
        for server in silent:
            server.close()
    assert rc == STATUS_EXITS["cancelled"] and b"aw status: interrupted" in output, output[-2000:]
    assert len(reads) >= 2 and left == []


@pytest.mark.parametrize(
    "ignored",
    [
        (signal.SIGHUP,),
        (signal.SIGTERM,),
        (signal.SIGTERM, signal.SIGHUP),
        (signal.SIGTERM, signal.SIGHUP, signal.SIGINT),
    ],
    ids=["sighup", "sigterm", "both", "both-and-sigint"],
)
def test_a_signal_is_taken_once_never_while_a_read_starts_and_one_ignored_stays_ignored(ignored) -> None:
    """A SIGQUIT is not among the signals proc.py holds off while a read starts and is stored, so it waits as a SIGTERM,
    as a SIGHUP where SIGTERM is ignored, and as a SIGINT where both are, ignored or not; a second signal does not cut
    short the end of the reads."""
    ended = []
    given = {signal.SIGHUP: signal.SIG_DFL, signal.SIGTERM: signal.SIG_DFL, signal.SIGQUIT: signal.SIG_DFL}
    given |= {signal.SIGINT: signal.default_int_handler} | dict.fromkeys(ignored, signal.SIG_IGN)
    second = next((each for each in (signal.SIGTERM, signal.SIGHUP) if each not in ignored), signal.SIGQUIT)
    found = {each: signal.signal(each, handler) for each, handler in given.items()}
    try:
        with status._taken():
            assert signal.getsignal(signal.SIGQUIT) is not signal.SIG_DFL
            assert all(signal.getsignal(each) is signal.SIG_IGN for each in ignored)
            with pytest.raises(KeyboardInterrupt):
                proc._held_off(lambda: (signal.raise_signal(signal.SIGQUIT), ended.append(1)))
            assert signal.getsignal(signal.SIGINT) == given[signal.SIGINT]
            with contextlib.suppress(KeyboardInterrupt):
                signal.raise_signal(second)
                ended.append(2)
        assert ended == [1, 2] and {each: signal.getsignal(each) for each in given} == given
    finally:
        for each, handler in found.items():
            signal.signal(each, handler)


@pytest.mark.parametrize(
    "where", ["sections", "made", "merge", "twice"], ids=["before-the-screen", "as-it-is-made", "merge", "twice"]
)
def test_an_interrupt_before_the_reads_or_in_their_merge_is_said_once_the_screen_is_finished(
    monkeypatch, where
) -> None:
    """No read is started yet, or every one has been waited for: nothing is left to end but the run. The line is said
    after the region is finished, whose erase at exit would otherwise take it; a signal as the screen is made waits
    for it to be whole, and a second while the reads are ended finds it finished."""
    said: list[str] = []

    class Screen(across.HostsScreen):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)
            finish = self.out.finish
            self.out.finish = lambda: (said.append("finished"), finish())
            if where == "made":
                signal.raise_signal(signal.SIGINT)

    def interrupted(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(across, "HostsScreen", Screen)
    if where != "made":
        monkeypatch.setattr(*((inputs, "sections") if where == "sections" else (across, "reconcile")), interrupted)
    if where == "twice":
        monkeypatch.setattr(across, "_ended", lambda _children: signal.raise_signal(signal.SIGINT))
    monkeypatch.setattr(sys, "stderr", SimpleNamespace(write=said.append, flush=lambda: None))
    every = [{"name": name, "current": name == HOST, "problem": "its files cannot be used"} for name in (HOST, OTHER)]
    found = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        ended = status._across(status_inputs.Opts(), every, Secret("the-key"))
    except KeyboardInterrupt:
        pytest.fail("the interrupt passed aw status by")
    finally:
        signal.signal(signal.SIGINT, found)
    line = said.index("aw status: interrupted")
    assert ended == STATUS_EXITS["cancelled"] and ("finished" in said[:line]) is (where != "sections"), said


def test_the_key_reaches_a_read_on_its_standard_input_alone_and_no_core_holds_it(monkeypatch) -> None:
    """With no key there the read is refused, never opening the vault by itself."""
    started, guarded = [], []

    def start_read(argv, env, cwd, given) -> None:
        started.append((" ".join(argv), dict(env), os.read(given, 100)))

    monkeypatch.setattr(children, "start_read", start_read)
    monkeypatch.setattr(across, "run", lambda _opts, every, start, *_: start(every[0]) or 0)
    status._across(status_inputs.Opts(), [{"name": OTHER, "current": True}], Secret("the-key"))
    [(words, env, given)] = started
    assert given == b"the-key" and "the-key" not in words and "the-key" not in "".join(env.values())

    monkeypatch.setattr(vaultkey, "undumpable", lambda: guarded.append(True))
    stdin = io.StringIO("the-key")
    stdin.read = lambda: guarded.append("read") or "the-key"
    monkeypatch.setattr(sys, "stdin", stdin)
    assert status._handed().reveal() == "the-key" and guarded == [True, "read"]
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    with pytest.raises(status_inputs.Refused, match="needs the vault's key"):
        status._handed()


def test_a_read_that_cannot_be_started_ends_those_before_it() -> None:
    started = []

    def start(_host: object) -> subprocess.Popen[bytes]:
        if started:
            raise OSError("no process is free")
        child = children.start_read(["sleep", "60"], os.environ, os.curdir)
        started.append(child)
        return started[0]

    every = [{"name": name, "current": False, "problem": ""} for name in (HOST, OTHER)]
    try:
        with pytest.raises(OSError, match="no process is free"):
            across.run(status_inputs.Opts(), every, start, "aw")
        assert started[0].wait(timeout=5) == -signal.SIGTERM
    finally:
        started[0].kill()


@pytest.mark.parametrize(
    ("given", "asked"),
    [({}, True), ({"names": ("alpha",)}, False), ({"host": OTHER}, False)],
)
def test_a_host_or_a_vm_named_is_never_every_host(home, monkeypatch, given, asked) -> None:
    calls = []

    def load(*_args: object, **_kwargs: object) -> None:
        raise status_inputs.Refused("one host is read")

    monkeypatch.setattr(status_inputs, "every", lambda *_args, **_kwargs: calls.append(True) or [])
    monkeypatch.setattr(status_inputs, "load", load)
    assert status.main(SimpleNamespace(set=()), **given) == 1 and bool(calls) is asked


def test_with_no_host_current_every_host_is_read_and_a_line_says_how_to_make_one(home, capsys) -> None:
    where = paths.home(REPO)
    with_port(1, HOST)
    assert status_inputs.every(where, environ=os.environ) == []
    with_port(1, OTHER)
    unset = status_inputs.every(where, environ=os.environ)
    assert [(one["name"], one["current"]) for one in unset] == [(OTHER, False), (HOST, False)]
    assert all(one["problem"] for one in unset)
    assert status._across(status_inputs.Opts(), unset, Secret("the-key")) == 2
    assert capsys.readouterr().out.splitlines()[1] == "no host is current: aw host <name> makes one so"
    for setting in ("proxmox_node", "proxmox_storage", "proxmox_bridge", "proxmox_pool"):
        own = overrides.read(where, HOST).host
        overrides.set(where, setting, "made", HOST, own.digest if own else overrides.MISSING)
    _current(HOST)
    unset, usable = status_inputs.every(where, environ=os.environ)
    assert usable == {"name": HOST, "current": True, "problem": ""}
    assert (unset["name"], unset["current"]) == (OTHER, False) and "does not set" in unset["problem"]


def _report(problem: int = 0, unread: str = "", *names: str) -> dict:
    return {
        "exit": 2 if unread else 1 if problem else 0,
        "counts": {"unread": int(bool(unread)), "problem": problem, "todo": 0},
        "proxmox": {"unread": unread} if unread else {},
        "settings": {"names": []},
        "attention": [],
        "vms": [{"name": name} for name in names],
        "storages": [],
        "capacity": [],
    }


FINE, WRONG, SILENT = _report(), _report(1), _report(0, "it did not answer")


@pytest.mark.parametrize(
    ("current", "other", "failed", "exits"),
    [
        (FINE, FINE, {}, 0),
        (FINE, SILENT, {}, 0),
        (FINE, _report(1, "it did not answer"), {}, 1),
        (SILENT, FINE, {}, 2),
        (FINE, WRONG, {}, 1),
        (FINE, None, {OTHER: "its read exited 3"}, 0),
        (None, FINE, {HOST: "its read exited 3"}, 3),
        (None, FINE, {}, 2),
    ],
)
def test_a_host_fails_a_run_of_several_by_its_state_and_by_its_silence_only_as_the_current(
    current, other, failed, exits
) -> None:
    listed = {HOST: {"current": True, "problem": ""}, OTHER: {"current": False, "problem": ""}}
    merged = across.combined({HOST: current, OTHER: other}, listed, failed)
    assert merged["exit"] == exits
    assert [(one["name"], one["failed"]) for one in merged["hosts"]] == [
        (name, failed.get(name)) for name in (HOST, OTHER)
    ]


@pytest.mark.parametrize(("one", "another", "exits"), [(FINE, SILENT, 0), (WRONG, SILENT, 1), (SILENT, SILENT, 2)])
def test_with_no_host_current_silence_fails_the_run_only_where_none_answered(one, another, exits) -> None:
    merged = across.combined({HOST: one, OTHER: another}, {HOST: {"problem": ""}, OTHER: {"problem": ""}}, {})
    assert merged["exit"] == exits


def test_what_only_every_listing_shows_is_said_with_aw_s_lines() -> None:
    reports = {HOST: _report(0, "", "alpha"), OTHER: _report()}
    blocks = [{"name": "gone", "origin": OTHER}, {"name": "old", "origin": ""}]
    lines = {name: status_inputs.lines(name) for name in reports}
    across.reconcile(reports, blocks, HOST, lines)
    (stale,), (unplaced,) = reports[OTHER]["attention"], reports[HOST]["attention"]
    assert stale["command"].endswith("aw deploy --only ssh-config --host nuc")
    assert unplaced["text"].startswith("its SSH alias records no host and no host lists")
