"""aw vault: the closed list set or not set, one secret put or taken out, and every secret in the person's editor
(lib/claude_vm/fleet/vault_verb.py, lib/claude_vm/fleet/editor.py; docs/architecture/engine/9-fleet.md §16.9).

Every fleet is two hosts, lab current and lab2, each with its token in the vault, and a made-up GitHub token beside
them, all in the test's own folder (AGENT_WAREHOUSE_HOME). The editor is a stand-in the test scripts (VISUAL), run at a
pseudo-terminal opened through harness._at_a_pseudo_terminal, with the temporary folder (TMPDIR) and the runtime folder
(XDG_RUNTIME_DIR, the kit's runtime) the test's own: the cases of experiment 46 (a save with no change writes nothing;
a removed line; an unknown name; a document that does not parse; what is on disk after the editor is killed, and after
the command is; no terminal), and --host, which shows
that host's token and no other name. A value is put typed hidden at the terminal, never echoed, or from --file, whose
file open to other accounts is said. The invariant: the plaintext is in no file but the editor's document, at 0600 in a
folder of its own, while the editor runs (the stand-in lists every file under the home and the temporary folder and
reads each for the made-up secrets), and in none once the command has ended, however it ended: a SIGKILL of aw
included, through the guard it starts, and a Ctrl-\\ at its own questions, which is a Ctrl-C there; a Ctrl-C in the
editor's first instant is the editor's, as one later is; a process that opened the vault dumps no core. No refusal
says a value, and no tool of the agents' server runs vault.
"""

from __future__ import annotations

import contextlib
import json
import os
import resource
import select
import shlex
import signal
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from aw_kit import aw_at_a_terminal, environment, nested_aw, run_aw, runtime, shm
from fleet_fixture import pinned
from harness import REPO
from pyrage import x25519

from claude_vm.cli import mcp_backend
from claude_vm.fleet import editor, hosts, overrides, paths, record, sealed, vault_verb, vaultkey
from claude_vm.schema.words import EXITS, NO_TOOL_VAULT, VERBS
from claude_vm.secret import Secret
from claude_vm.tui import typed

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
HOSTS = {"lab": "192.0.2.20", "lab2": "192.0.2.21"}
TOKEN = {"token_user": "aw@pve", "token_id": "aw"}
ALWAYS = {"proxmox_storage": "local-lvm", "proxmox_bridge": "vmbr0"}
TOKENS = {"lab": "11111111-1111-4111-8111-111111111111", "lab2": "22222222-2222-4222-8222-222222222222"}
GITHUB = "ghp_000000000000000000000000000000000000"
NEW_GITHUB = "ghp_222222222222222222222222222222222222"
PASSWORD = "not-a-real-password-0000"
TYPED = "swordfish-not-a-word"
SECRETS = (*TOKENS.values(), GITHUB, NEW_GITHUB, PASSWORD, TYPED)
ASKED = b"typed hidden, then Enter: "
AGAIN = b"[Y/n] "
OPEN = b"STAND-IN-EDITOR-OPEN"
STAND_IN = textwrap.dedent(
    """\
    import json, os, signal, stat, sys, time
    from pathlib import Path
    plan, scanned = Path(sys.argv[1]), [Path(each) for each in json.loads(sys.argv[2])]
    secrets = [each.encode() for each in json.loads(sys.argv[3])]
    path = Path(sys.argv[4])
    count = plan.parent / "runs"
    run = int(count.read_text()) if count.exists() else 0
    count.write_text(str(run + 1))
    step = json.loads(plan.read_text())[run]
    text = path.read_text(encoding="utf-8")
    holding = sorted(
        str(each)
        for root in scanned
        for each in root.rglob("*")
        if each.is_file() and not each.is_symlink() and any(secret in each.read_bytes() for secret in secrets)
    )
    seen = {
        "holding": holding,
        "document": str(path),
        "mode": stat.S_IMODE(path.stat().st_mode),
        "folder_mode": stat.S_IMODE(path.parent.stat().st_mode),
        "has": {label: part in text for label, part in step.get("has", {}).items()},
        "at": {
            label: next((n for n, line in enumerate(text.splitlines(), 1) if line.startswith(part)), 0)
            for label, part in step.get("at", {}).items()
        },
    }
    (plan.parent / f"seen-{run}.json").write_text(json.dumps(seen))
    for old, new in step.get("edits", []):
        assert not old or old in text, old
        text = new + text if not old else text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    if step.get("decoy"):
        os.mkdir(step["decoy"], 0o700)
    if step.get("run"):
        import subprocess
        subprocess.run(step["run"], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    if step.get("then") == "kill":
        os.kill(os.getpid(), signal.SIGKILL)
    if step.get("then") == "wait":
        (plan.parent / f"pid-{run}").write_text(str(os.getpid()))
        print("STAND-IN-EDITOR-OPEN", flush=True)
        for _ in range(300):
            time.sleep(0.1)
        (plan.parent / f"outlived-{run}").write_text("the signal was not passed on")
    raise SystemExit(step.get("exit", 0))
    """
)


def _fleet() -> tuple[paths.Home, Secret]:
    """Two hosts, lab current, each with its token in the vault, and the GitHub token: each file by its one writer."""
    where = paths.home(REPO)
    record.write(where, record.first(FLEET))
    layout = hosts.Layout(where)
    for name, address in HOSTS.items():
        fields = {"address": address, "api_port": 8006, **TOKEN}
        hosts.write(layout, name, hosts.MISSING, change=lambda raw, fields=fields: raw.update(fields))
        digest = overrides.MISSING
        for setting, value in {"proxmox_node": name, **ALWAYS}.items():
            digest = overrides.set(where, setting, value, name, digest)
    hosts.make_current(layout, "lab", overrides.MISSING)
    for name in HOSTS:
        pinned(name)
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    for name, token in TOKENS.items():
        sealed.put(where, key, "token", Secret(token), host=name)
    sealed.put(where, key, "github_token", Secret(GITHUB))
    return where, key


def _plain(where: paths.Home, key: Secret) -> dict[str, str]:
    return {entry: value.reveal() for entry, value in (sealed.read(where, key) or {}).items()}


def _public(key: Secret) -> str:
    """key's public half, age1...: what the vault is sealed to, never written or said (D7.md 4)."""
    return str(x25519.Identity.from_str(key.reveal()).to_public())


def _tmp(tmp_path: Path) -> Path:
    folder = tmp_path / "tmp"
    folder.mkdir(exist_ok=True)
    return folder


def _holding(*roots: Path) -> list[str]:
    """Every file under roots that holds a made-up secret, by its path."""
    return sorted(
        str(each)
        for root in roots
        for each in root.rglob("*")
        if each.is_file() and not each.is_symlink() and any(secret.encode() in each.read_bytes() for secret in SECRETS)
    )


def _editor(tmp_path: Path, home: Path, *steps: dict) -> tuple[dict[str, str], Path]:
    """The environment of a run whose editor is the stand-in, outside the home and the temporary folder it scans, each
    run of it a step: what it is to look for in the document (has), its edits, (old, new) with old "" putting new first,
    a folder it makes at 0700 (decoy), a program it runs (run), and then: kill (SIGKILL itself), wait (say OPEN and wait
    to be ended) or exit with exit's status."""
    own = tmp_path / "editor"
    own.mkdir()
    (own / "plan.json").write_text(json.dumps(list(steps)))
    (own / "stand_in.txt").write_text(STAND_IN)
    words = [
        sys.executable,
        "-I",
        str(own / "stand_in.txt"),
        str(own / "plan.json"),
        json.dumps([str(home), str(_tmp(tmp_path)), str(runtime(home))]),
        json.dumps(SECRETS),
    ]
    return {"VISUAL": shlex.join(words), "TMPDIR": str(_tmp(tmp_path))}, own


def _seen(own: Path, run: int = 0) -> dict:
    return json.loads((own / f"seen-{run}.json").read_text())


def _answering(*answers: bytes) -> Callable:
    """An act that types each answer at the n-th question to open the document again."""
    typed: list[bytes] = []

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if output.count(AGAIN) > len(typed) and len(typed) < len(answers):
            typed.append(answers[len(typed)])
            os.write(master, typed[-1])

    return act


def _at(home: Path, env: dict, *words: str, act: Callable | None = None) -> tuple[int, str]:
    status, output = aw_at_a_terminal("vault", *words, home=home, env=env, act=act, timeout=60)
    return status, output.decode(errors="replace")


def _nothing_left(home: Path, tmp_path: Path) -> None:
    """No file holds a made-up secret, and neither the temporary folder nor the runtime folder holds anything of the
    editor's document."""
    assert _holding(home, _tmp(tmp_path), runtime(home)) == []
    assert sorted(each.name for each in _tmp(tmp_path).iterdir()) == []
    assert sorted(each.name for each in runtime(home).iterdir()) == []


# ------------------------------------------------------------------------------------------------ the list ----


def _drives(home: Path) -> str:
    """The line a write says first, before its handler: the fleet AGENT_WAREHOUSE_HOME names, the kit's (X48's B)."""
    return f"aw drives the fleet in {home}, which {paths.VARIABLE} names\n"


def test_list_says_each_name_set_or_not_set_and_never_a_value(home, tmp_path) -> None:
    where, key = _fleet()
    ran = run_aw("vault", "--list", home=home)
    assert ran.returncode == EXITS["done"], ran.stderr
    lines = dict(line.split(None, 1) for line in ran.stdout.splitlines())
    assert lines["github_token"] == "set" and lines["vm_password"] == "not set"
    assert lines["token"] == "set for the host lab" and "become_password" not in lines
    assert not [secret for secret in (*SECRETS, _public(key)) if secret in ran.stdout + ran.stderr]
    assert not [each for each in where.root.rglob("*") if each.is_file() and _public(key).encode() in each.read_bytes()]
    one = run_aw("vault", "--list", "--host", "lab2", home=home)
    assert (one.returncode, one.stdout) == (EXITS["done"], "token  set for the host lab2\n"), one.stderr
    # A read says no fleet's line.
    assert "aw drives the fleet in " not in ran.stderr + one.stderr


def test_a_fleet_with_no_vault_names_aw_init_with_the_host_s_flag(home) -> None:
    ran = run_aw("vault", "--list", home=home)
    vault = sealed.path(paths.home(REPO))
    assert (ran.returncode, ran.stderr) == (EXITS["refused"], f"error: {vault} missing. Run: aw init\n")
    ran = run_aw("vault", "token", "--host", "lab2", "--remove", home=home)
    assert ran.stderr == _drives(home) + f"error: {vault} missing. Run: aw init --host lab2\n"


# ------------------------------------------------------------------------------------ one put, one removal ----


def test_a_value_typed_hidden_at_the_terminal_is_put_and_never_echoed(home, tmp_path) -> None:
    where, key = _fleet()
    typed: list[bool] = []

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if ASKED in output and not typed:
            typed.append(True)
            os.write(master, NEW_GITHUB.encode() + b"\n")

    status, output = _at(home, {"TMPDIR": str(_tmp(tmp_path))}, "github_token", act=act)
    assert status == EXITS["done"], output
    assert "Put github_token in the vault." in output and NEW_GITHUB not in output
    assert _plain(where, key)["github_token"] == NEW_GITHUB
    status, output = _at(home, {}, "token", "--host", "lab2", act=_typing(PASSWORD))
    assert status == EXITS["refused"] and PASSWORD not in output
    assert "that value of token@lab2 is not a UUID" in output and _plain(where, key)["token@lab2"] == TOKENS["lab2"]
    _nothing_left(home, tmp_path)


def _typing(value: str) -> Callable:
    typed: list[bool] = []

    def act(_chunk: bytes, output: bytes, master: int, _process) -> None:
        if ASKED in output and not typed:
            typed.append(True)
            os.write(master, value.encode() + b"\n")

    return act


def test_a_ctrl_c_at_the_hidden_question_writes_nothing(home, tmp_path) -> None:
    where, key = _fleet()
    before = sealed.path(where).read_bytes()
    status, output = _at(home, {}, "github_token", act=_typing("\x03"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["cancelled"], before), output
    assert vault_verb.NOTHING in output


def test_a_value_with_no_terminal_and_no_file_is_refused_before_the_vault_is_read(home) -> None:
    where, _key = _fleet()
    sealed.path(where).write_bytes(b"not a vault")
    ran = run_aw("vault", "github_token", home=home)
    assert ran.returncode == EXITS["refused"]
    assert ran.stderr == _drives(home) + (
        "error: aw vault github_token reads the value hidden at a terminal, and none is here: give it in a file, aw"
        " vault github_token --file <file>; nothing was written\n"
    )


@pytest.mark.parametrize(("mode", "warned"), [(0o600, False), (0o644, True)], ids=["0600", "0644"])
def test_a_value_from_a_file_is_put_and_a_file_others_can_read_is_said(home, tmp_path, mode: int, warned: bool) -> None:
    where, key = _fleet()
    file = tmp_path / "secret"
    file.write_text(NEW_GITHUB + "\n")
    file.chmod(mode)
    ran = run_aw("vault", "github_token", "--file", str(file), home=home)
    assert ran.returncode == EXITS["done"], ran.stderr
    assert ("other accounts can read or write the file --file names (mode 0644)" in ran.stderr) is warned
    assert ran.stderr.startswith(_drives(home)) and ran.stderr.count(_drives(home)) == 1, ran.stderr
    assert str(file) not in ran.stderr + ran.stdout and NEW_GITHUB not in ran.stderr + ran.stdout
    assert _plain(where, key)["github_token"] == NEW_GITHUB


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("missing", "the file --file names cannot be read (No such file or directory)"),
        ("folder", "the file --file names cannot be read (Is a directory)"),
        ("long", "holds more than 8192 bytes"),
        ("not-a-word", "that value of github_token is not one word of printable ASCII"),
    ],
)
def test_a_file_that_gives_no_value_is_refused_never_saying_it_or_its_path(home, tmp_path, given, says) -> None:
    where, key = _fleet()
    before = sealed.path(where).read_bytes()
    file = tmp_path / TYPED
    if given == "folder":
        file.mkdir()
    elif given == "long":
        file.write_text("a" * 8193)
    elif given == "not-a-word":
        file.write_text(f"{TYPED} {TYPED}\n")
    ran = run_aw("vault", "github_token", "--file", str(file), home=home)
    assert ran.returncode == EXITS["refused"] and says in ran.stderr, ran.stderr
    assert TYPED not in ran.stderr + ran.stdout and sealed.path(where).read_bytes() == before


def test_a_removal_takes_one_out_and_one_not_there_is_said(home) -> None:
    where, key = _fleet()
    ran = run_aw("vault", "token", "--host", "lab2", "--remove", home=home)
    assert (ran.returncode, ran.stdout) == (EXITS["done"], "Took the host lab2's token out of the vault.\n")
    assert set(_plain(where, key)) == {"token@lab", "github_token"}
    ran = run_aw("vault", "vm_password", "--remove", home=home)
    assert (ran.returncode, ran.stdout) == (EXITS["done"], "vm_password is not in the vault: nothing was written.\n")


@pytest.mark.parametrize(
    ("words", "says"),
    [
        (["made_up_name"], "made_up_name is no secret the vault keeps"),
        (["github_token", "--host", "lab2"], "github_token is one for the whole fleet"),
        (["become_password", "--remove"], "become_password is no secret the vault keeps"),
        (["--rotate"], "aw vault --rotate is not built yet (card D13 builds it)"),
    ],
)
def test_a_name_the_vault_does_not_keep_there_is_refused_and_rotate_is_d13_s(home, words, says) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    ran = run_aw("vault", *words, home=home)
    assert ran.returncode == EXITS["refused"] and says in ran.stderr, ran.stderr
    assert sealed.path(where).read_bytes() == before


# -------------------------------------------------------------------------------------------- the editor ----


def test_the_editor_refuses_with_no_terminal_before_anything_is_read(home, tmp_path) -> None:
    where, _key = _fleet()
    sealed.path(where).write_bytes(b"not a vault")
    env, own = _editor(tmp_path, home, {})
    ran = run_aw("vault", home=home, env=env)
    assert ran.returncode == EXITS["refused"]
    assert ran.stderr == _drives(home) + (
        "error: aw vault opens your editor, at a terminal: none is here, so nothing was opened\n"
    )
    assert not (own / "runs").exists()


def test_a_save_with_no_change_writes_nothing_and_the_plaintext_is_only_in_the_document(home, tmp_path) -> None:
    where, key = _fleet()
    before = sealed.path(where).read_bytes()
    has = {"public": _public(key), "github": f"\ngithub_token: {GITHUB}\n", "unset": "\nvm_password:\n"}
    has["said"] = "# A GitHub token: private"
    env, own = _editor(tmp_path, home, {"has": has | {"token": "\ntoken:"}})
    status, output = _at(home, env)
    assert (status, sealed.path(where).read_bytes()) == (EXITS["done"], before), output
    assert vault_verb.UNCHANGED in output and not [secret for secret in SECRETS if secret in output]
    seen = _seen(own)
    assert seen["has"] == {"public": False, "github": True, "unset": True, "said": True, "token": False}
    assert _public(key) not in output
    assert seen["holding"] == [seen["document"]] and Path(seen["document"]).parent.parent == runtime(home)
    assert (seen["mode"], seen["folder_mode"]) == (0o600, 0o700)
    _nothing_left(home, tmp_path)


def test_a_line_taken_out_removes_its_secret_and_a_changed_one_puts_its_value(home, tmp_path) -> None:
    where, key = _fleet()
    edits = [[f"github_token: {GITHUB}\n", ""], ["\nvm_password:\n", f"\nvm_password: {PASSWORD}\n"]]
    env, _own = _editor(tmp_path, home, {"edits": edits})
    status, output = _at(home, env)
    assert status == EXITS["done"], output
    assert "Took github_token out of the vault." in output and "Put vm_password in the vault." in output
    assert _plain(where, key) == {"token@lab": TOKENS["lab"], "token@lab2": TOKENS["lab2"], "vm_password": PASSWORD}
    _nothing_left(home, tmp_path)


def test_an_unknown_name_is_refused_by_the_name_alone_and_a_pasted_value_by_its_line(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    env, own = _editor(tmp_path, home, {"edits": [["", f"made_up_name: {TYPED}\n{TYPED}\n"]]})
    status, output = _at(home, env, act=_answering(b"n\n"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), output
    assert "line 1: the text before its colon names no secret of this document, which holds vm_password," in output
    assert "made_up_name" not in output
    assert "line 2: not one secret's name, then a colon and its value" in output
    assert TYPED not in output and vault_verb.NOTHING in output and (own / "runs").read_text() == "1"
    _nothing_left(home, tmp_path)


def test_a_document_that_does_not_parse_is_said_by_its_line_and_offered_again(home, tmp_path) -> None:
    where, key = _fleet()
    broken = [[f"github_token: {GITHUB}\n", f"github_token {NEW_GITHUB}\n"]]
    mended = [[f"github_token {NEW_GITHUB}\n", f"github_token: {NEW_GITHUB}\n"]]
    again = {"has": {"kept": f"github_token {NEW_GITHUB}"}, "at": {"line": "github_token "}, "edits": mended}
    env, own = _editor(tmp_path, home, {"edits": broken}, again)
    status, output = _at(home, env, act=_answering(b"y\n"))
    assert status == EXITS["done"], output
    line = _seen(own, 1)["at"]["line"]
    assert line > 1 and f"line {line}: not one secret's name, then a colon and its value" in output
    assert _seen(own, 1)["has"] == {"kept": True} and _seen(own, 1)["holding"] == [_seen(own, 1)["document"]]
    assert _plain(where, key)["github_token"] == NEW_GITHUB and NEW_GITHUB not in output
    _nothing_left(home, tmp_path)


def test_a_value_not_of_its_kind_is_refused_by_its_line_never_said(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    env, _own = _editor(tmp_path, home, {"edits": [[f"github_token: {GITHUB}", f"github_token: {TYPED} {TYPED}"]]})
    status, output = _at(home, env, act=_answering(b"n\n"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), output
    assert "that value of github_token is not one word of printable ASCII" in output and TYPED not in output
    _nothing_left(home, tmp_path)


def test_host_shows_that_host_s_token_and_no_other_name(home, tmp_path) -> None:
    where, key = _fleet()
    has = {"lab2": f"\ntoken: {TOKENS['lab2']}\n", "lab": TOKENS["lab"], "github": "github_token"}
    has["fleet"] = "vm_password"
    env, own = _editor(tmp_path, home, {"has": has, "edits": [[TOKENS["lab2"], TOKENS["lab"]]]})
    status, output = _at(home, env, "--host", "lab2")
    assert status == EXITS["done"], output
    assert _seen(own)["has"] == {"lab2": True, "lab": False, "github": False, "fleet": False}
    assert "Put the host lab2's token in the vault." in output
    assert _plain(where, key) == {"token@lab": TOKENS["lab"], "token@lab2": TOKENS["lab"], "github_token": GITHUB}
    _nothing_left(home, tmp_path)


@pytest.mark.parametrize(
    ("then", "says"),
    [("kill", "the editor was ended by signal 9: nothing was written"), ("fail", "the editor ended with exit 3")],
)
def test_an_editor_killed_or_failed_writes_nothing_and_leaves_no_plaintext(home, tmp_path, then, says) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    step = {"edits": [[f"github_token: {GITHUB}\n", ""]], "then": then, "exit": 3}
    env, _own = _editor(tmp_path, home, step)
    status, output = _at(home, env)
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), output
    assert says in output
    _nothing_left(home, tmp_path)


def _while_open(do: Callable[[int, object], None]) -> Callable:
    done: list[bool] = []

    def act(_chunk: bytes, output: bytes, master: int, process) -> None:
        if OPEN in output and not done:
            done.append(True)
            do(master, process)

    return act


def test_the_command_ended_while_the_editor_is_open_ends_it_and_leaves_no_plaintext(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    env, own = _editor(tmp_path, home, {"edits": [[f"github_token: {GITHUB}\n", ""]], "then": "wait"})
    status, output = _at(home, env, act=_while_open(lambda _master, process: process.send_signal(signal.SIGTERM)))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["cancelled"], before), output
    assert editor.STOPPED in output and not (own / "outlived-0").exists()
    _nothing_left(home, tmp_path)


def test_a_ctrl_c_while_the_editor_is_open_is_the_editor_s_and_leaves_no_plaintext(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    env, _own = _editor(tmp_path, home, {"edits": [[f"github_token: {GITHUB}\n", ""]], "then": "wait"})
    status, output = _at(home, env, act=_while_open(lambda master, _process: os.write(master, b"\x03")))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), output
    assert "the editor was ended by signal 2: nothing was written" in output
    _nothing_left(home, tmp_path)


def _ctrl_c_first(tmp_path: Path, monkeypatch) -> list[str]:
    """A stand-in editor whose first instructions send a Ctrl-C to its parent and then to itself, as a Ctrl-C at the
    terminal reaches both, with a start of it (os.posix_spawnp's, or subprocess.Popen's) returning only once it has
    sent the parent's: the editor's first instant, widened past any moment aw could ignore it after the start. Returns
    the stand-in's words."""
    own = tmp_path / "first-instant"
    own.mkdir()
    sent = own / "sent"
    script = own / "stand_in.txt"
    script.write_text(
        "import os, signal, time\nos.kill(os.getppid(), signal.SIGINT)\n"
        f"open({str(sent)!r}, 'x').close()\nos.kill(os.getpid(), signal.SIGINT)\ntime.sleep(10)\n"
    )
    words = [sys.executable, "-I", str(script)]

    def late(real: Callable) -> Callable:
        def start(*args, **kwargs):
            child = real(*args, **kwargs)
            if any(isinstance(each, list) and each[: len(words)] == words for each in args):
                deadline = time.monotonic() + 30
                while not sent.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                time.sleep(0.1)
            return child

        return start

    monkeypatch.setattr(os, "posix_spawnp", late(os.posix_spawnp))
    monkeypatch.setattr(subprocess, "Popen", late(subprocess.Popen))
    return words


def test_a_ctrl_c_in_the_editor_s_first_instant_is_the_editor_s_and_leaves_the_vault_as_it_was(
    home, tmp_path, monkeypatch, capsys
) -> None:
    """aw ignores a Ctrl-C from before it starts the editor, not once it has started: a Ctrl-C that comes before the
    start has returned (C44's round-2 macOS run met it, 3 of 100 on a loaded runner) is the editor's, as one a moment
    later is, and no 'Nothing was written.' of aw's own."""
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    words = _ctrl_c_first(tmp_path, monkeypatch)
    monkeypatch.setattr(editor, "command", lambda environ=None: words)
    monkeypatch.setattr("tempfile.tempdir", str(_tmp(tmp_path)))
    monkeypatch.setattr(vault_verb, "_terminal", lambda: 0)
    status = vault_verb.vault(None)
    err = capsys.readouterr().err
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), err
    assert "the editor was ended by signal 2: nothing was written" in err and vault_verb.NOTHING not in err
    _nothing_left(home, tmp_path)


def test_the_editor_starts_with_ctrl_c_and_ctrl_backslash_ignored_here_and_at_their_defaults_in_it(
    tmp_path, monkeypatch
) -> None:
    """A disposition of SIG_IGN outlives an exec, so the editor is started with both at their defaults, and SIGPIPE
    and SIGXFSZ, which Python ignores, with them; here both are ignored from before the start to the editor's end, and
    the handlers found are put back. A descriptor here that a child would inherit is closed in the editor."""
    seen, script, document = tmp_path / "seen.json", tmp_path / "stand_in.txt", tmp_path / "document"
    read, written = os.pipe()
    os.set_inheritable(written, True)
    script.write_text(
        "import json, os, signal\n"
        f"open({str(seen)!r}, 'w').write(json.dumps([signal.getsignal(signal.SIGINT) is signal.default_int_handler,"
        f" signal.getsignal(signal.SIGQUIT) == signal.SIG_DFL, {written} not in map(int, os.listdir('/dev/fd'))]))\n"
    )
    document.write_text("kept\n")
    real, at_start = os.posix_spawnp, []

    def spawn(*args, **kwargs):
        at_start.append(([signal.getsignal(each) for each in editor.LEFT_TO_IT], set(kwargs.get("setsigdef", ()))))
        return real(*args, **kwargs)

    monkeypatch.setattr(os, "posix_spawnp", spawn)
    found = [signal.getsignal(each) for each in editor.LEFT_TO_IT]
    try:
        assert editor.edited(document, [sys.executable, "-I", str(script)]) == "kept\n"
    finally:
        os.close(read)
        os.close(written)
    every = {signal.SIGINT, signal.SIGQUIT, signal.SIGPIPE, signal.SIGXFSZ}
    assert at_start == [([signal.SIG_IGN, signal.SIG_IGN], every)]
    assert json.loads(seen.read_text()) == [True, True, True]
    assert [signal.getsignal(each) for each in editor.LEFT_TO_IT] == found


def test_the_editor_s_changes_are_one_write_of_the_whole_vault(home, tmp_path, monkeypatch, capsys) -> None:
    where, key = _fleet()
    edits = [[f"github_token: {GITHUB}\n", ""], ["\nvm_password:\n", f"\nvm_password: {PASSWORD}\n"]]
    env, _own = _editor(tmp_path, home, {"edits": edits})
    monkeypatch.setattr(editor, "command", lambda environ=None: shlex.split(env["VISUAL"]))
    monkeypatch.setattr("tempfile.tempdir", env["TMPDIR"])
    monkeypatch.setattr(vault_verb, "_terminal", lambda: 0)
    calls: list[str] = []
    for name in ("write", "put", "remove"):
        real = getattr(sealed, name)
        monkeypatch.setattr(sealed, name, lambda *a, real=real, called=name, **k: calls.append(called) or real(*a, **k))
    assert vault_verb.vault(None) == EXITS["done"], capsys.readouterr().err
    assert calls == ["write"] and set(_plain(where, key)) == {"token@lab", "token@lab2", "vm_password"}
    _nothing_left(home, tmp_path)


def test_no_tool_of_the_agents_server_runs_vault() -> None:
    assert VERBS["vault"].tools == NO_TOOL_VAULT and "vault" not in set(mcp_backend.runs().values())
    assert VERBS["vault"].handler == "fleet.vault_verb:vault" and VERBS["vault"].changes is False


KEPT = ["-i", "NONE", "-n", "-c", "setlocal noundofile nobackup"]


@pytest.mark.parametrize(
    ("words", "run"),
    [
        (["vim"], ["vim", *KEPT]),
        (["/usr/bin/vim", "-p"], ["/usr/bin/vim", *KEPT, "-p"]),
        (["nvim"], ["nvim", *KEPT]),
        (["rvim"], ["rvim", *KEPT]),
        (["vimx"], ["vimx", *KEPT]),
        (["vim.gtk3"], ["vim.gtk3", *KEPT]),
        (["vim.nox"], ["vim.nox", *KEPT]),
        (["gvim", "-f"], ["gvim", "-f", *KEPT, "-f"]),
        (["mvim"], ["mvim", "-f", *KEPT]),
        (["nvim-qt", "--maximized"], ["nvim-qt", "--maximized", "--nofork", "--", *KEPT]),
        (["code", "--wait"], ["code", "--wait"]),
        (["nano"], ["nano"]),
        (["vimeo"], ["vimeo"]),
    ],
)
def test_vim_and_neovim_are_run_keeping_no_history_swap_undo_or_backup(words: list[str], run: list[str]) -> None:
    assert editor.private(words) == run


def _recording(folder: Path, name: str, argv: Path) -> Path:
    """A stand-in editor named name in folder that records its words in argv and leaves the document as it was."""
    folder.mkdir(exist_ok=True)
    script = folder / name
    recorded = f"open({str(argv)!r}, 'w').write(json.dumps(sys.argv[1:]))"
    script.write_text("\n".join([f"#!{sys.executable} -I", "import json, sys", recorded, ""]))
    script.chmod(0o700)
    return script


@pytest.mark.parametrize("reached", ["vim", "editor", "vi", "vi that is no vim"])
def test_an_editor_that_is_vim_by_its_name_or_its_file_is_given_the_words_that_keep_nothing(
    home, tmp_path, reached: str
) -> None:
    _fleet()
    argv = tmp_path / "argv.json"
    if reached == "vi that is no vim":
        program = _recording(tmp_path / "nvi", "vi", argv)
    else:
        program = _recording(tmp_path / "bin", "vim", argv)
        if reached != "vim":
            (tmp_path / "links").mkdir()
            (tmp_path / "links" / reached).symlink_to(program)
            program = tmp_path / "links" / reached
    status, output = _at(home, {"VISUAL": str(program), "TMPDIR": str(_tmp(tmp_path))})
    assert status == EXITS["done"] and vault_verb.UNCHANGED in output, output
    given = json.loads(argv.read_text())
    assert given[:-1] == ([] if reached == "vi that is no vim" else KEPT)
    assert Path(given[-1]).name == vault_verb.DOCUMENT
    _nothing_left(home, tmp_path)


@pytest.mark.parametrize(("answer", "runs"), [(b"y\n", "2"), (b"n\n", "1")], ids=["again", "no"])
def test_a_put_made_while_the_editor_is_open_is_kept_and_the_document_offered_again(
    home, tmp_path, answer: bytes, runs: str
) -> None:
    """A second aw vault that puts a secret while the editor is open is started through the kit (nested_aw), so its
    sweep looks in the test's own places: a folder of a dead aw's that the editor makes in the test's shm, after the
    first aw's sweep, is deleted by it, and nothing in this machine's /dev/shm is listed or deleted."""
    where, key = _fleet()
    file = tmp_path / "password"
    file.write_text(PASSWORD + "\n")
    put = nested_aw("vault", "vm_password", "--file", str(file), home=home)
    decoy = shm(home) / "aw-vault-999999999-decoy"
    first = {"edits": [[f"github_token: {GITHUB}\n", ""]], "decoy": str(decoy), "run": put}
    env, own = _editor(tmp_path, home, first, {"has": {"kept": "github_token"}})
    status, output = _at(home, env, act=_answering(answer))
    assert vault_verb.MEANWHILE in output and (own / "runs").read_text() == runs, output
    assert not decoy.exists() and vault_verb.SWEPT.format(folder=decoy) in output, output
    kept = {"token@lab": TOKENS["lab"], "token@lab2": TOKENS["lab2"], "vm_password": PASSWORD}
    if runs == "2":
        assert status == EXITS["done"] and _seen(own, 1)["has"] == {"kept": False}
        assert "Took github_token out of the vault." in output and _plain(where, key) == kept
    else:
        assert status == EXITS["refused"] and _plain(where, key) == {**kept, "github_token": GITHUB}
    _nothing_left(home, tmp_path)


def _gone(home: Path, tmp_path: Path, within: float) -> None:
    """_nothing_left, once within seconds have passed at most."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline and (
        _holding(home, _tmp(tmp_path), runtime(home)) or [*_tmp(tmp_path).iterdir(), *runtime(home).iterdir()]
    ):
        time.sleep(0.05)
    _nothing_left(home, tmp_path)


def test_an_aw_killed_while_its_editor_is_open_leaves_no_plaintext_within_a_second(home, tmp_path) -> None:
    """A SIGKILL, which no process catches (X46's kill -9 of aw): the guard aw started before it wrote the document
    deletes the document's folder once aw is gone, so no file holds a secret while the orphaned editor runs on, and no
    later command is needed for it."""
    _fleet()
    env, own = _editor(tmp_path, home, {"then": "wait"})

    def kill(_master: int, process) -> None:
        process.kill()

    try:
        status, _output = _at(home, env, act=_while_open(kill))
        assert status == -signal.SIGKILL
        _gone(home, tmp_path, 1.0)
    finally:
        with contextlib.suppress(ProcessLookupError, FileNotFoundError):
            os.kill(int((own / "pid-0").read_text()), signal.SIGKILL)


def test_a_folder_an_aw_killed_with_its_guard_left_is_deleted_by_the_next_vault(
    home, tmp_path, monkeypatch, capsys
) -> None:
    """The fallback, for a guard killed too: each folder of an aw that is gone, the person's own, in the runtime
    folder, in the memory-backed folder (SHM) and in the temporary folder alike, is deleted by the next aw vault and
    said, whatever its mode: one an orphaned editor made again on save at the person's umask (X46's 0775) holds every
    secret as one aw left does, and its name and dead pid are what make it aw's. One of a live process, a link of that
    name, and one of another account's are kept. Every place is the test's own (the kit's runtime and shm), and only
    the lines that name them are read: no test's sweep deletes or says anything of this machine's own."""
    _fleet()
    dead = 999_999_999
    with pytest.raises(ProcessLookupError):
        os.kill(dead, 0)
    left = []
    roots = (runtime(home), shm(home), _tmp(tmp_path))
    for root in roots:
        folder = root / f"aw-vault-{dead}-left"
        folder.mkdir(mode=0o700)
        folder.chmod(0o700)
        (folder / "vault.yml").write_text(f"github_token: {GITHUB}\n")
        left.append(folder)
    remade = _tmp(tmp_path) / f"aw-vault-{dead}-remade"
    remade.mkdir()
    remade.chmod(0o775)
    (remade / "vault.yml").write_text(f"github_token: {GITHUB}\n")
    left.append(remade)
    alive = runtime(home) / f"aw-vault-{os.getpid()}-alive"
    alive.mkdir()
    alive.chmod(0o755)
    target = tmp_path / "linked"
    target.mkdir()
    target.chmod(0o755)
    (target / "kept").write_text("kept\n")
    link = runtime(home) / f"aw-vault-{dead}-link"
    link.symlink_to(target, target_is_directory=True)
    uid = os.getuid()
    with monkeypatch.context() as other:
        other.setattr(vault_verb, "_places", lambda: list(roots))
        other.setattr(os, "getuid", lambda: uid + 1)
        vault_verb.swept()
    assert all(each.is_dir() for each in left) and capsys.readouterr() == ("", "")
    ran = run_aw("vault", "--list", home=home, env={"TMPDIR": str(_tmp(tmp_path))})
    assert ran.returncode == EXITS["done"], ran.stderr
    own = [line for line in ran.stderr.splitlines(keepends=True) if any(str(root) in line for root in roots)]
    assert own == [vault_verb.SWEPT.format(folder=each) + "\n" for each in left], ran.stderr
    assert sorted(each.name for each in runtime(home).iterdir()) == sorted([alive.name, link.name])
    assert [each.name for each in shm(home).iterdir()] == []
    assert [each.name for each in _tmp(tmp_path).iterdir()] == []
    assert (target / "kept").read_text() == "kept\n"
    alive.rmdir()
    link.unlink()
    _nothing_left(home, tmp_path)


def test_a_ctrl_backslash_at_the_question_writes_nothing_and_ends_as_a_ctrl_c(home, tmp_path) -> None:
    """At aw's own question, with the document in its memory, a Ctrl-\\ is a Ctrl-C: nothing written, exit 130 and no
    core (X46's Ctrl-\\ at [Y/n], which ended aw by SIGQUIT and, with core dumps on, wrote every secret to a core)."""
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    env, own = _editor(tmp_path, home, {"edits": [["", "made_up_name: x\n"]]})
    status, output = _at(home, env, act=_answering(b"\x1c"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["cancelled"], before), output
    assert vault_verb.NOTHING in output and (own / "runs").read_text() == "1"
    _nothing_left(home, tmp_path)


def test_a_ctrl_backslash_at_the_hidden_question_writes_nothing_and_ends_as_a_ctrl_c(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    status, output = _at(home, {}, "github_token", act=_typing("\x1c"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["cancelled"], before), output
    assert vault_verb.NOTHING in output
    _nothing_left(home, tmp_path)


def test_ctrl_backslash_s_handler_is_put_back_as_it_was_found_and_after_a_ctrl_c() -> None:
    """_quit_as_ctrl_c's block takes SIGQUIT as a Ctrl-C and, once it ends, by its end or by the KeyboardInterrupt a
    Ctrl-\\ raised in it, gives SIGQUIT back the handler it found: a function of the program's, or the default."""

    def own(_signal: int, _frame: object) -> None:
        return None

    found = signal.signal(signal.SIGQUIT, own)
    try:
        with vault_verb._quit_as_ctrl_c():
            assert signal.getsignal(signal.SIGQUIT) is vault_verb._quitting
        assert signal.getsignal(signal.SIGQUIT) is own
        with pytest.raises(KeyboardInterrupt), vault_verb._quit_as_ctrl_c():
            signal.raise_signal(signal.SIGQUIT)
        assert signal.getsignal(signal.SIGQUIT) is own
        signal.signal(signal.SIGQUIT, signal.SIG_DFL)
        with pytest.raises(KeyboardInterrupt), vault_verb._quit_as_ctrl_c():
            signal.raise_signal(signal.SIGQUIT)
        assert signal.getsignal(signal.SIGQUIT) == signal.SIG_DFL
    finally:
        signal.signal(signal.SIGQUIT, found)


def test_a_ctrl_backslash_due_as_the_answer_s_read_begins_ends_it_at_once() -> None:
    """A Ctrl-\\ whose handler is due as the answer's read begins ends the read at once, never once a line is typed
    (tui/typed.py's line waits STEP at a time). Here the signal reaches another thread once the wait is called, as at
    [Y/n] one reached aw between Python's last look for a signal and its read (C53: 2 in 600 under load, aw then
    sleeping in the terminal's read with SIGQUIT caught, unblocked and not pending, till a typed Enter ended it 130)."""
    read, written = os.pipe()
    called, ended = threading.Event(), threading.Event()
    freed: list[bool] = []

    def hook(_frame: object, event: str, arg: object) -> None:
        if event == "c_call" and arg in (select.select, os.read):
            called.set()

    def quit_once_called() -> None:
        called.wait(10)
        time.sleep(0.05)
        signal.pthread_kill(threading.get_ident(), signal.SIGQUIT)
        if not ended.wait(5):
            freed.append(True)
            os.write(written, b"\n")

    helper = threading.Thread(target=quit_once_called)
    helper.start()
    try:
        with pytest.raises(KeyboardInterrupt), vault_verb._quit_as_ctrl_c():
            sys.setprofile(hook)
            try:
                typed.line(read)
            finally:
                sys.setprofile(None)
    finally:
        ended.set()
        helper.join()
        os.close(read)
        os.close(written)
    assert freed == [], "the read waited for a line after the Ctrl-\\ was due"


def test_the_runtime_folder_is_taken_only_at_0700_by_an_absolute_path_and_a_link_to_one_is_followed(tmp_path) -> None:
    """XDG_RUNTIME_DIR is where the document's folder is made only where it is an absolute path to a folder at 0700 of
    this account's; a link to one is taken by the link's path, since the folder it names is what is checked, and the
    document's own folder is made at 0700 in it. Else the next place is the first: a folder open to others, a link to
    one, a relative path, or none there."""
    after = vault_verb._places({})
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    private.chmod(0o700)
    link = tmp_path / "link"
    link.symlink_to(private)
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o755)
    to_shared = tmp_path / "to-shared"
    to_shared.symlink_to(shared)
    assert vault_verb._places({"XDG_RUNTIME_DIR": str(private)}) == [private, *after]
    assert vault_verb._places({"XDG_RUNTIME_DIR": str(link)}) == [link, *after]
    relative = os.path.relpath(private)
    assert not os.path.isabs(relative) and os.path.isdir(relative)
    for refused in (str(shared), str(to_shared), relative, str(tmp_path / "missing"), ""):
        assert vault_verb._places({"XDG_RUNTIME_DIR": refused}) == after, refused


# A program that opens the test's vault as a run does, with core dumps on up to its hard limit (ulimit -c unlimited),
# which the test's own process left as it found it, since the kit stands in for vaultkey.undumpable there; it says its
# core limit before and after the vault is opened and its dumpable flag, then ends by a SIGQUIT, as a Ctrl-\\ ends it.
QUITS = """\
import ctypes, json, resource, signal, sys
sys.path.insert(0, {lib!r})
from claude_vm.fleet import paths, sealed, vaultkey
hard = resource.getrlimit(resource.RLIMIT_CORE)[1]
resource.setrlimit(resource.RLIMIT_CORE, (hard, hard))
said = {{"before": list(resource.getrlimit(resource.RLIMIT_CORE))}}
where = paths.home({repo!r})
opened = sealed.read(where, vaultkey.open(where, key_file="", key_command=()))
said["after"] = list(resource.getrlimit(resource.RLIMIT_CORE))
said["dumpable"] = ctypes.CDLL(None).prctl(3, 0, 0, 0, 0) if sys.platform.startswith("linux") else None
said["opened"] = sorted(opened)
print(json.dumps(said), flush=True)
signal.raise_signal(signal.SIGQUIT)
"""


def test_a_process_that_opened_the_vault_dumps_no_core_when_it_quits(home, tmp_path, engine_guard) -> None:
    """A process that read the vault's key keeps a core of its memory nowhere, whatever ends it: its core limit none,
    soft and hard, and on Linux not dumpable, since a core_pattern piped to apport is handed the core whatever the limit
    (X46: a core of aw held every secret and the key). The kernel says no core was dumped, and no file of its folder,
    where a plain core_pattern puts one, holds a secret or the key. The stand-in starts with core dumps on: the test's
    own process ran the kit's stand-in for undumpable when it made the key, never the real one, which would have set
    the hard limit its children inherit to 0 and left nothing for the stand-in's own call to show."""
    if resource.getrlimit(resource.RLIMIT_CORE)[1] == 0:
        pytest.skip("this machine's hard core limit is 0, so no process here starts with core dumps on")
    _where, key = _fleet()
    assert engine_guard.undumpable == ["make_key"]
    folder = tmp_path / "quits"
    folder.mkdir()
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", QUITS.format(lib=str(REPO / "lib"), repo=str(REPO))],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        env=environment(home),
        cwd=folder,
        start_new_session=True,
    )
    assert process.stdout is not None
    with process.stdout:
        said = json.loads(process.stdout.read() or b"{}")
    _pid, waited = os.waitpid(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(waited)
    assert os.WIFSIGNALED(waited) and os.WTERMSIG(waited) == signal.SIGQUIT, waited
    assert not os.WCOREDUMP(waited)
    assert said["before"][0] == said["before"][1] and said["before"] != [0, 0] and said["after"] == [0, 0], said
    assert said["dumpable"] == (0 if sys.platform.startswith("linux") else None), said
    assert said["opened"] == sorted(["token@lab", "token@lab2", "github_token"]), said
    kept = (GITHUB.encode(), key.reveal().encode())
    found = [each for each in folder.rglob("*") if each.is_file()]
    assert [each for each in found if any(secret in each.read_bytes() for secret in kept)] == []


def test_a_name_given_twice_is_refused_by_its_second_line_never_saying_a_value(home, tmp_path) -> None:
    where, _key = _fleet()
    before = sealed.path(where).read_bytes()
    at = {"first": "github_token: ghp_2", "second": f"github_token: {GITHUB}"}
    step = {"edits": [["", f"github_token: {NEW_GITHUB}\n"]], "at": at}
    env, own = _editor(tmp_path, home, step)
    status, output = _at(home, env, act=_answering(b"n\n"))
    assert (status, sealed.path(where).read_bytes()) == (EXITS["refused"], before), output
    at = _seen(own)["at"]
    assert at["first"] == 0 and at["second"] > 1
    assert f"line {at['second'] + 1}: github_token is given on line 1 too: give it once" in output
    assert NEW_GITHUB not in output and GITHUB not in output
    _nothing_left(home, tmp_path)
