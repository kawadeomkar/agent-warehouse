"""The vault's key: a file of this computer's own, found in one order (lib/claude_vm/fleet/vaultkey.py;
docs/architecture/engine/9-fleet.md §16.9).

The key is made once, `O_EXCL` at 0600, at paths.key_file by default, and never written over. A run finds it in one
order: AGENT_WAREHOUSE_VAULT_KEY_FILE, the one override, which names a file read and never run, even where it may be
run; then vault_key_command, a command of the person's whose output is the key, given a limit and ended with all it
started at it; then the file vault_key_file names, "" the default. A key file open to the group or others, to read,
write or run (ssh's 077), is refused, whichever place it is, as ssh refuses such a key, before anything of it is read,
in one sentence that says chmod 600 <file>. A place
that exists and fails is a refusal and the next is never tried; with no place, the first sentence says what would open
the vault, by vault_key_file and never the variable; a place that answers with what does not open the vault is the
third. With no vault yet a key comes only from the key file: the variable's file and a command are refused there in
one sentence, nothing read or run, and the key file left as it is. ANSIBLE_VAULT_PASSWORD_FILE is never read. A key
file named in the fleet's folder, the state folder or the installed program's config folder is refused by name. A vault
made by sealed.py under a key made here opens in a child with no terminal and standard input from /dev/null.

A command runs at the run's terminal in the terminal's foreground, where a question it asks is seen and a Ctrl-C
ends it, and with none in a session of its own with standard input /dev/null; each way it fails is one sentence, and
nothing after it is tried. Its stand-ins are the test's own: a key's command never reaches this machine's keychain,
since the guard's refusing stand-ins for security and secret-tool come first on PATH (tests/unit/aw_kit.py's
engine_guard). `rotate` seals the vault to a new key in the key file's folder alone, under the fleet's lock, and a
rotation killed between its renames is finished by the next run that opens the vault.

The invariant with its own test: only vaultkey.py names the variable, and only paths.py and vaultkey.py the key file's
name, so a run reads the key only through vaultkey.open; and no sentence holds the key or anything a file held: every
key and fake secret a case uses is looked for in its refusals and in everything it and its children printed. The public
half of every key a case makes, as good as the key for writing a vault, is looked for there too, and in every file under
the case's own directory, its home among them.
"""

from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import harness
import pyrage
import pytest
from aw_kit import aw_at_a_terminal, environment, run_aw, searched_for, stand_ins
from harness import REPO
from pyrage import x25519

from claude_vm.fleet import paths, record, sealed, vault_verb, vaultkey
from claude_vm.runs import job as jobs
from claude_vm.runs import lock_sets, locks
from claude_vm.schema import printer
from claude_vm.schema.printer import quoted, said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret

LIB = REPO / "lib"
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
VARIABLE = vaultkey.VARIABLE
# Made-up secrets of low entropy, which no sentence or output may hold.
WORD = "made-up-token-0000"
NOT_A_KEY = "made-up-not-a-key-0000"
COMMAND_WORD = "made-up-command-word-0000"
FAKES = (WORD, NOT_A_KEY, COMMAND_WORD)
# The new engine's subpackages, where ANSIBLE_VAULT_PASSWORD_FILE is never named (tests/unit/test_aw_packages.py's NEW).
NEW = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")


def _public(key: Secret) -> str:
    """key's public half as age writes one, age1...: what a vault is sealed to, never written or said."""
    return str(x25519.Identity.from_str(key.reveal()).to_public())


def _publics_nowhere(root: Path, used: list[str]) -> None:
    """No file under root holds the public half of a key a case made. The key itself is in its key file by design."""
    publics = [value for value in used if value.startswith("age1")]
    for folder, _, names in os.walk(root):
        for name in names:
            found = Path(folder) / name
            if found.is_symlink() or not found.is_file():
                continue
            if not os.access(found, os.R_OK):
                found.chmod(0o600)
            data = found.read_bytes()
            assert not [value for value in publics if value.encode() in data], f"{found} holds a key's public half"


@pytest.fixture(autouse=True)
def seen(tmp_path: Path, capfd) -> Iterator[list[str]]:
    """Every key, its public half and every fake secret a case uses: none in anything it or its children printed, and no
    public half in a file under its own directory, once it ends."""
    used = list(FAKES)
    yield used
    _publics_nowhere(tmp_path, used)
    out, err = capfd.readouterr()
    assert not [value for value in used if value in out or value in err], "a secret was printed"


def _saw(seen: list[str], key: Secret) -> Secret:
    """key, and its public half, among what nothing may say: key as given back."""
    seen.extend((key.reveal(), _public(key)))
    return key


def _key(seen: list[str]) -> Secret:
    return _saw(seen, Secret(str(x25519.Identity.generate())))


def _refused(error: pytest.ExceptionInfo, seen: list[str]) -> str:
    """The refusal's sentence, held to say no key and no secret."""
    sentence = str(error.value)
    assert not [value for value in seen if value in sentence], "a refusal said a secret"
    assert "\n" not in sentence and sentence.startswith("error: "), sentence
    return sentence


def _where() -> paths.Home:
    """The test's own fleet home (AGENT_WAREHOUSE_HOME, set by conftest.py's aw_home)."""
    return paths.home(REPO)


def _env(home: Path, **more: str) -> dict[str, str]:
    """A run's environment for vaultkey: the person's home, and no override unless a case gives one."""
    return {"HOME": str(home), **more}


def _put(path: Path, text: str, mode: int = 0o600) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


def _open(where: paths.Home, home: Path, key_file: str | None = "", key_command=(), **more: str) -> Secret:
    return vaultkey.open(where, key_file=key_file, key_command=key_command, environ=_env(home, **more))


@pytest.fixture
def fleet(home: Path) -> paths.Home:
    """A fleet's record, which a vault is kept beside."""
    where = _where()
    record.write(where, record.first(FLEET))
    return where


@pytest.fixture
def made(fleet: paths.Home, seen: list[str]) -> Secret:
    """The home's own key file made here, and the fleet's vault sealed to it, with one secret in it."""
    key = vaultkey.make_key(paths.key_file(fleet))
    _saw(seen, key)
    sealed.create(fleet, key)
    sealed.put(fleet, key, "github_token", Secret(WORD))
    return key


# ---------------------------------------------------------------- the key made ----


def test_a_key_is_made_once_at_the_home_s_key_file_and_never_over_one(home: Path, seen: list[str]) -> None:
    where = _where()
    path = paths.key_file(where)
    assert path == home / "vault-key"
    key = vaultkey.make_key(path)
    _saw(seen, key)
    assert isinstance(key, Secret) and repr(key) == "Secret('********')"
    assert path.read_text() == key.reveal() + "\n"
    assert x25519.Identity.from_str(key.reveal())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    before = path.read_bytes()
    with pytest.raises(vaultkey.Refused) as refused:
        vaultkey.make_key(path)
    assert (
        _refused(refused, seen) == f"error: {path} is there already: a key is made once, and nothing is written over it"
    )
    assert path.read_bytes() == before
    # Two keys made are two keys.
    other = vaultkey.make_key(home / "other-key")
    _saw(seen, other)
    assert other.reveal() != key.reveal()


def test_a_key_s_folder_is_made_at_0700_and_its_file_at_0600_whatever_the_umask(tmp_path: Path, seen) -> None:
    path = tmp_path / "keys" / "deeper" / "vault-key"
    was = os.umask(0o277)
    try:
        key = vaultkey.make_key(path)
    finally:
        os.umask(was)
    _saw(seen, key)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [stat.S_IMODE((tmp_path / name).stat().st_mode) for name in ("keys", "keys/deeper")] == [0o700, 0o700]


def test_a_key_is_never_written_through_a_link_and_a_folder_there_is_taken_as_it_is(tmp_path: Path, seen) -> None:
    # A link where the key goes, to a file or to none, is something there: nothing is written through it.
    target = tmp_path / "target"
    for link in (tmp_path / "dangling", tmp_path / "to-a-file"):
        if link.name == "to-a-file":
            _put(target, "the person's own\n")
        link.symlink_to(target)
        with pytest.raises(vaultkey.Refused, match="is there already"):
            vaultkey.make_key(link)
    assert target.read_text() == "the person's own\n"
    # A folder that is there is the person's, a link to one among them (an encrypted volume, say).
    (tmp_path / "volume").mkdir()
    (tmp_path / "keys").symlink_to(tmp_path / "volume")
    key = vaultkey.make_key(tmp_path / "keys" / "vault-key")
    _saw(seen, key)
    assert (tmp_path / "volume" / "vault-key").read_text() == key.reveal() + "\n"


def test_a_key_cannot_be_made_where_a_file_stands_for_its_folder(tmp_path: Path, seen) -> None:
    _put(tmp_path / "file", "x\n")
    with pytest.raises(vaultkey.Refused) as refused:
        vaultkey.make_key(tmp_path / "file" / "vault-key")
    assert "file" in _refused(refused, seen)


# ---------------------------------------------------------------- the order ----


def test_the_home_s_key_file_opens_the_vault_it_was_made_for(home: Path, fleet, made: Secret, seen) -> None:
    for key_file in ("", None, str(paths.key_file(fleet))):
        found = vaultkey.source(fleet, key_file=key_file, key_command=(), environ=_env(home))
        assert found == vaultkey.Source(vaultkey.FILE, paths.key_file(fleet), default=True)
        key = _open(fleet, home, key_file)
        assert key.reveal() == made.reveal()
    assert sealed.read(fleet, key)["github_token"].reveal() == WORD


def test_each_place_in_its_order_the_earlier_winning(home: Path, tmp_path: Path, fleet, made: Secret, seen) -> None:
    other = _key(seen)
    given = _put(tmp_path / "given-key", other.reveal() + "\n")
    named = _put(tmp_path / "named-key", made.reveal() + "\n")
    order = {
        "variable over the command and the file": (
            {VARIABLE: str(given)},
            [COMMAND_WORD],
            vaultkey.Source(vaultkey.OVERRIDE, given),
        ),
        "the command over the file": (
            {},
            [COMMAND_WORD, "--flag"],
            vaultkey.Source(vaultkey.COMMAND, words=(COMMAND_WORD, "--flag")),
        ),
        "the file vault_key_file names": ({}, [], vaultkey.Source(vaultkey.FILE, named)),
        "the home's key file": ({}, [], vaultkey.Source(vaultkey.FILE, paths.key_file(fleet), default=True)),
    }
    for case, (more, command, expected) in order.items():
        key_file = str(named) if case == "the file vault_key_file names" else ""
        found = vaultkey.source(fleet, key_file=key_file, key_command=command, environ=_env(home, **more))
        assert found == expected, case
    # The variable's key is the one used, and it is another fleet's here: the file after it is never tried.
    with pytest.raises(vaultkey.WrongKey) as refused:
        _open(fleet, home, str(named), **{VARIABLE: str(given)})
    assert _refused(refused, seen) == (
        f"error: the key in {given}, the file {VARIABLE} names does not open {sealed.path(fleet)}: it is another"
        " fleet's key, or the vault was changed after it was written; nothing else is tried"
    )
    # Unset, the file vault_key_file names is read; set, the variable's file is read over a file that would not open
    # the vault.
    assert _open(fleet, home, str(named)).reveal() == made.reveal()
    assert _open(fleet, home, str(given), **{VARIABLE: str(named)}).reveal() == made.reveal()


# ---------------------------------------------------------------- the key from a command ----


PASSPHRASE = "made-up-passphrase-0000"
NAMED = "the command vault_key_command names"
# The stand-ins of a person's command, each a program of the test's own: {argv} is the file each records its words
# in, {key} the file whose key it prints, {pid} where one that leaves a process writes that process's ID. Its session
# is asked of Python, a child in the same session: macOS's ps has no keyword for it.
COMMANDS = {
    "x-kept": (
        '#!/bin/sh\nprintf "%s\\n" "$@" > {argv}\necho $$ >> {argv}\n'
        "'{python}' -I -c 'import os, signal; print(os.getsid(0)); print(signal.getsignal(2))' >> {argv}\n"
        "read -r line && exit 9\ncat {key}\n"
    ),
    # The key in two writes; then a helper left behind, which holds its standard error alone, outlives it.
    "x-two": (
        "#!/bin/sh\nhead -c 30 {key}\nsleep 0.1\ntail -c +31 {key}\nexec > /dev/null\nsleep 3600 &\necho $! > {pid}\n"
        "sleep 0.1\n"
    ),
    "x-said": "#!/bin/sh\necho 'x: the stand-in keychain is locked' >&2\nexit 1\n",
    # Exits as macOS's security does over SSH, its keychain locked for that session (X44a, F3).
    "x-silent": "#!/bin/sh\nexit 36\n",
    "x-empty": "#!/bin/sh\nexit 0\n",
    "x-not-a-key": f"#!/bin/sh\necho {NOT_A_KEY}\n",
    "x-another": "#!/bin/sh\necho {another}\n",
    "x-long": "#!/bin/sh\nhead -c 2048 /dev/zero | tr '\\0' a\n",
    "x-killed": "#!/bin/sh\nkill -TERM $$\n",
    "x-hang": "#!/bin/sh\nsleep 3600 &\necho $! > {pid}\nwait\n",
    "x-hang-child": "#!/bin/sh\nsleep 3600 &\necho $! > {pid}\nexit 0\n",
    "x-closed": "#!/bin/sh\necho $$ > {pid}\nexec sleep 3600 >&- 2>&-\n",
    # Its echo off before its question, as a passphrase prompt turns it: macOS's bash 3.2 prints read -s's prompt
    # first, and an answer typed at once was echoed.
    "x-ask": (
        "#!/bin/bash\nstty -a | grep -qw -- -echo && echo x-echo-off >&2\n"
        'stty -echo\nprintf "x passphrase: " >&2\nread -r answer || exit 2\nstty echo\necho >&2\n'
        f'[ "$answer" = "{PASSPHRASE}" ] || exit 3\ncat {{key}}\n'
    ),
    "x-signals": '#!/bin/bash\necho $$ > {pid}\n[ -t 0 ] && stty -echo\nkill -"$1" $PPID\nexec sleep 3600\n',
    # Asks, waits a second for an answer, then turns the echo off and sends this process $1.
    "x-ask-signals": (
        '#!/bin/bash\necho $$ > {pid}\nread -r -s -t 1 -p "x passphrase: " answer\nstty -echo\nkill -"$1" $PPID\n'
        "exec sleep 3600\n"
    ),
}


def _commands(tmp_path: Path, key: Path, another: Secret | None = None) -> Path:
    """The folder of the command's stand-ins, under the test's own directory."""
    folder = tmp_path / "commands"
    folder.mkdir(exist_ok=True)
    fields = {"argv": tmp_path / "argv", "key": key, "pid": tmp_path / "pid", "another": "", "python": sys.executable}
    if another is not None:
        fields["another"] = another.reveal()
    for name, text in COMMANDS.items():
        harness._executable(folder / name, text.format(**fields))
    return folder


def test_a_command_s_output_is_the_key_with_no_terminal_in_a_session_of_its_own(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # Its words as given, never through a shell; standard input /dev/null, whose first read ends; one trailing
    # newline off its output; and the key in none of its words. It leads a session of its own (its sid its own pid),
    # where a group of its own alone would leave it this session's terminal to open.
    folder = _commands(tmp_path, paths.key_file(fleet))
    words = [str(folder / "x-kept"), COMMAND_WORD, "two words; $HOME"]
    # A Ctrl-C ends it though this process ignores one, as under nohup.
    was = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        key = _open(fleet, home, "", key_command=words)
    finally:
        signal.signal(signal.SIGINT, was)
    assert key.reveal() == made.reveal()
    recorded = harness._lines(tmp_path / "argv")
    assert "default_int_handler" in recorded[4], recorded
    assert recorded[:2] == [COMMAND_WORD, "two words; $HOME"]
    assert int(recorded[3]) == int(recorded[2]) != os.getsid(0) and made.reveal() not in "".join(recorded)
    began = time.monotonic()
    try:
        assert _open(fleet, home, "", key_command=[str(folder / "x-two")]).reveal() == made.reveal()
        assert time.monotonic() - began < vaultkey.KEY_COMMAND_LIMIT / 3, "the helper left behind was waited for"
    finally:
        os.kill(int((tmp_path / "pid").read_text()), signal.SIGKILL)


@pytest.mark.parametrize(
    ("command", "error", "says"),
    [
        # Each case starts its stand-in and takes a road of its own through _ran and _from_command, named by the fault
        # that only it catches. Its standard error's last line said: _failed given no standard error.
        ("x-said", vaultkey.Failed, f"error: {NAMED} failed (exit 1: x: the stand-in keychain is locked)"),
        # Nothing said: the keyring's sentence lost, its clause of where the question went lost, or standard error not
        # read with no terminal.
        (
            "x-silent",
            vaultkey.Failed,
            f"error: {NAMED} printed no key and ended with exit 36, saying nothing, as a keyring's command does for an"
            " item it does not hold or a keyring locked with nobody to unlock it (where it asked, a dialog may wait on"
            " the screen after it has ended, and in a session with no screen of its own, as over SSH, a keychain is"
            " often locked for that session): nothing else is tried",
        ),
        # Exit 0 and nothing printed: an empty output handed to the age key's check.
        ("x-empty", vaultkey.Failed, f"error: {NAMED} printed nothing, so there is no key"),
        # A line that is no key: its output said, or taken for a key.
        ("x-not-a-key", vaultkey.WrongKey, f"error: {NAMED} printed no age key, so it does not open the fleet's vault"),
        # Another fleet's key: a key given back without the vault opened with it.
        ("x-another", vaultkey.WrongKey, f"error: the key {NAMED} printed does not open "),
        # Past MOST: the output read whole however long it is.
        ("x-long", vaultkey.Failed, f"error: {NAMED} printed more than 1024 bytes, which no key is"),
        # Ended by a signal: a negative status said as an exit.
        ("x-killed", vaultkey.Failed, f"error: {NAMED} failed (ended by SIGTERM)"),
        # No program there: Popen's OSError let out as a traceback.
        ("x-missing", vaultkey.Failed, f"error: {NAMED} cannot be run (No such file or directory)"),
    ],
)
def test_a_command_that_gives_no_key_is_one_sentence_and_nothing_after_it_is_tried(
    home: Path, tmp_path: Path, fleet, made: Secret, seen, command: str, error: type, says: str
) -> None:
    # The key file, which would open the vault, is there all along: a command that fails is never followed by it.
    folder = _commands(tmp_path, paths.key_file(fleet), _key(seen))
    with pytest.raises(error) as refused:
        _open(fleet, home, "", key_command=[str(folder / command), COMMAND_WORD])
    sentence = _refused(refused, seen)
    assert sentence.startswith(says) and sentence.endswith("nothing else is tried"), sentence
    assert COMMAND_WORD not in sentence and str(folder) not in sentence


def _gone(pid: int) -> bool:
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("command", ["x-hang", "x-hang-child", "x-closed"])
def test_a_command_that_gives_no_key_is_ended_at_its_limit_with_all_it_started(
    home: Path, tmp_path: Path, fleet, made: Secret, monkeypatch, seen, command: str
) -> None:
    # x-hang-child exits at once and leaves a child that holds its output open: the read ends at the limit all the same.
    # x-closed closes its outputs and goes on, so nothing is left to read: its exit is waited for to the limit alone.
    monkeypatch.setattr(vaultkey, "KEY_COMMAND_LIMIT", 0.3)
    folder = _commands(tmp_path, paths.key_file(fleet))
    began = time.monotonic()
    with pytest.raises(vaultkey.Failed) as refused:
        _open(fleet, home, "", key_command=[str(folder / command)])
    took = time.monotonic() - began
    assert _refused(refused, seen) == (
        f"error: {NAMED} gave no key within 0.3 s, and was ended with everything it started: a command that waits for a"
        " person has nobody to answer it here (where it asked, a dialog may wait on the screen after it has ended, and"
        " in a session with no screen of its own, as over SSH, a keychain is often locked for that session), and the"
        " key file vault_key_file names opens the vault with nobody there; nothing else is tried"
    )
    assert 0.3 <= took < 5, took
    assert _gone(int((tmp_path / "pid").read_text()))


def test_a_key_s_command_never_reaches_this_machine_s_keychain(home: Path, fleet, made: Secret, seen) -> None:
    # The guard puts its refusing stand-ins for macOS's security and Linux's secret-tool first on PATH, so a key's
    # command naming either reaches the stand-in, which fails saying nothing, as secret-tool does for an item it does
    # not hold. What the stand-in recorded is read here, then taken out, since the guard fails a test it reached.
    root = stand_ins(home)
    for program in ("security", "secret-tool"):
        assert shutil.which(program) == str(root / ".refused" / program)
    with pytest.raises(vaultkey.Failed) as refused:
        _open(fleet, home, "", key_command=["secret-tool", "lookup", "service", COMMAND_WORD])
    assert "saying nothing, as a keyring's command does" in _refused(refused, seen)
    assert harness._refused_calls(root) == f"secret-tool lookup service {COMMAND_WORD}\n"
    (root / ".refused" / "calls.log").unlink()


# The one test that names macOS's security or Linux's secret-tool as a program, each reaching the guard's refusing
# stand-in (tests/unit/harness.py's REFUSED_TOOLS, which tests/unit/aw_kit.py puts first on PATH).
NAMES_THE_KEYCHAIN = {
    ("tests/unit/test_aw_fleet_vaultkey.py", "test_a_key_s_command_never_reaches_this_machine_s_keychain"),
}
KEYCHAIN = {"security", "secret-tool"}
# A line of a shell's that runs either: security with a subcommand of its (find-generic-password, -i), secret-tool with
# any.
KEYCHAIN_LINE = re.compile(r"(?:\A|[\s;&|(`'\"/])(?:security\s+(?:-i\b|[a-z]+-[a-z-]+)|secret-tool\s+[a-z])")


def _runs_the_keychain(text: str) -> list[tuple[str, int]]:
    """Each function of a test module's code, by name, and the line, where an argument list or a call's first argument
    is security or secret-tool, by name or path, or a string of its code runs one; its docstrings left out."""
    tree = ast.parse(text)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }

    def program(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.split("/")[-1] in KEYCHAIN

    found: list[tuple[str, int]] = []

    def walk(node: ast.AST, where: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            where = node.name
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and program(node.elts[0]):
            found.append((where, node.lineno))
        elif isinstance(node, ast.Call) and node.args and program(node.args[0]):
            found.append((where, node.lineno))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            if KEYCHAIN_LINE.search(node.value):
                found.append((where, node.lineno))
        for child in ast.iter_child_nodes(node):
            walk(child, where)

    walk(tree, "<module>")
    return found


def test_no_test_names_the_keychain_s_programs_but_as_the_refusing_stand_in() -> None:
    # The guard holds PATH alone: a program named by its path, /usr/bin/security, would pass it. So no test's code names
    # either program but the one that shows a key's command reaching the stand-in; the scan's own spellings, each
    # once: an argument list by path, a call, a shell's line.
    tests = sorted((REPO / "tests").rglob("*.py"))
    assert len(tests) > 200, len(tests)
    texts = {str(path.relative_to(REPO)): path.read_text() for path in tests}
    named = {
        (path, where)
        for path, text in texts.items()
        if any(name in text for name in KEYCHAIN)
        for where, _ in _runs_the_keychain(text)
    }
    assert named == NAMES_THE_KEYCHAIN, sorted(named - NAMES_THE_KEYCHAIN)
    tool, security = sorted(KEYCHAIN)
    spelled = '["/usr/bin/{security}", "-i"]\nrun("{tool}")\nLINE = "x=$({tool} lookup a b)"\n'
    found = _runs_the_keychain(spelled.format(security=security, tool=tool))
    assert found == [("<module>", 1), ("<module>", 2), ("<module>", 3)]
    prose = '"""{security} upgrades, and {tool} lookup in a docstring"""\nX = "{security} fixes"\n'
    assert _runs_the_keychain(prose.format(security=security, tool=tool)) == []


AT_A_TERMINAL = """\
import os, sys, termios, time
sys.path.insert(0, {lib!r})
from claude_vm.fleet import paths, sealed, vaultkey
vaultkey.KEY_COMMAND_LIMIT_AT_A_TERMINAL = float(sys.argv[1])
where = paths.home({repo!r})
before = termios.tcgetattr(0) if os.isatty(0) else None
began = time.monotonic()
try:
    print("opened", sorted(sealed.read(where, vaultkey.open(where, key_file="", key_command=sys.argv[2:]))))
except vaultkey.Refused as refused:
    print(refused)
print(f"took {{time.monotonic() - began:.1f}} s")
print("foreground again", os.tcgetpgrp(0) == os.getpgrp(), "settings again", termios.tcgetattr(0) == before)
"""
# Well under the Ctrl-Z case's limit of 20 s: its stop seen at once, never at the limit (review 278, 6).
AT_ONCE = 5.0


@pytest.mark.parametrize(
    ("typed", "limit", "says"),
    [
        # Its question seen, and the answer typed read by the command: the terminal not handed to it (its read stopped
        # in the background) fails here.
        (f"{PASSPHRASE}\r", "60", "opened ['github_token']"),
        # A Ctrl-C at its question is the command's alone (bash ends by it, or exits 130): this process, out of the
        # foreground meanwhile, lives to say it. Its signals left as this process holds them fails here alone.
        ("\x03", "60", f"error: {NAMED} failed ("),
        # Nobody answers: ended at the limit, and the terminal given back with its settings as found, though the
        # command it killed left its echo off: settings not given back fails here alone.
        (None, "0.5", f"error: {NAMED} gave no key within 0.5 s, and was ended with everything it started"),
        # A wrong answer: its own words are on the screen above, and the sentence does not say it said nothing.
        ("wrong\r", "60", f"error: {NAMED} failed (exit 3), and anything it said is above"),
        # A Ctrl-Z at its question stops it: ended at once, not at the limit, and said as a stop. Its exit waited for
        # without its stops (no WSTOPPED) fails here alone.
        ("\x1a", "20", f"error: {NAMED} was stopped at the terminal (a Ctrl-Z), so it was ended with everything"),
    ],
)
def test_at_a_terminal_the_command_asks_in_the_foreground_and_gives_it_back(
    home: Path, tmp_path: Path, fleet, made: Secret, seen, typed: str | None, limit: str, says: str
) -> None:
    folder = _commands(tmp_path, paths.key_file(fleet))
    asked = []

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if b"x passphrase: " in output and not asked:
            asked.append(True)
            if typed is not None:
                os.write(master, typed.encode())

    code = AT_A_TERMINAL.format(lib=str(LIB), repo=str(REPO))
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-c", code, limit, "x-ask", COMMAND_WORD],
        home,
        environment(home, first_on_path=[folder]),
        act=act,
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert rc == 0 and asked, said
    assert says in said and "foreground again True settings again True" in said, said
    assert PASSPHRASE not in said and COMMAND_WORD not in said and "x-echo-off" not in said
    took = re.search(r"took (\d+\.\d) s", said)
    assert took is not None and (typed != "\x1a" or float(took[1]) < AT_ONCE), said


AT_A_VIEW = """\
import os, sys, threading
sys.path.insert(0, {lib!r})
os.environ["TERM"] = "xterm-256color"
from claude_vm.fleet import paths, sealed, vaultkey
from claude_vm.runs import job as jobs, live
from claude_vm.runs.stages import DEPLOY
where = paths.home({repo!r})
made = jobs.create(paths.jobs_dir(where), "deploy", "aw deploy alpha", "pve", ["alpha"], {{"kind": "terminal"}}, True)
view = live.Live(made, DEPLOY, title="aw deploy alpha")
said = []
def opening():
    key = vaultkey.open(where, key_file="", key_command=sys.argv[1:], aside=view.aside)
    said.append(sorted(sealed.read(where, key)))
thread = threading.Thread(target=opening)
thread.start()
thread.join()
view.close()
jobs.drop(made)
print("opened", said)
"""
# The start of one frame of the live region, which draws each in synchronized output.
FRAME = b"\x1b[?2026h"


def test_in_a_run_the_live_view_steps_aside_for_the_command_s_question(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # The vault opened in a thread, as a run opens it, while the run's view draws a frame each 0.1 s: from the question
    # to the answer, typed half a second later, no frame is drawn, and the command finds the echo on, not the view's
    # echo off.
    folder = _commands(tmp_path, paths.key_file(fleet))
    marks: dict[str, int] = {}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if "asked" not in marks:
            if b"x passphrase: " in output:
                marks["asked"], marks["ticks"] = output.index(b"x passphrase: "), 0
        elif "typed" not in marks:
            marks["ticks"] += 1
            if marks["ticks"] >= 10:
                marks["typed"] = len(output)
                os.write(master, f"{PASSPHRASE}\r".encode())

    code = AT_A_VIEW.format(lib=str(LIB), repo=str(REPO))
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-X", "utf8", "-c", code, "x-ask", COMMAND_WORD],
        home,
        environment(home, first_on_path=[folder]),
        size=(100, 30),
        act=act,
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert rc == 0 and "opened [['github_token']]" in said, said
    assert FRAME in output[: marks["asked"]], said
    assert FRAME not in output[marks["asked"] : marks["typed"]], said
    assert b"x-echo-off" not in output and PASSPHRASE not in said and COMMAND_WORD not in said


SHELL = """\
import os, select, signal, subprocess, sys, termios, time
signal.signal(signal.SIGTTOU, signal.SIG_IGN)
before = termios.tcgetattr(0)
def job():
    os.setpgid(0, 0)
    os.tcsetpgrp(0, os.getpgrp())
    signal.signal(signal.SIGTTOU, signal.SIG_DFL)
aw = subprocess.Popen([sys.executable, "-I", "-c", {opening!r}, *sys.argv[1:]], preexec_fn=job)
rc = aw.wait()
held = os.tcgetpgrp(0)
os.tcsetpgrp(0, os.getpgrp())
settings = termios.tcgetattr(0) == before
now = termios.tcgetattr(0)
raw = [*now[:3], now[3] & ~(termios.ICANON | termios.ECHO), *now[4:6], list(now[6])]
raw[6][termios.VMIN], raw[6][termios.VTIME] = 0, 0
termios.tcsetattr(0, termios.TCSANOW, raw)
pending = os.read(0, 4096) if select.select([0], [], [], 0.2)[0] else b""
termios.tcsetattr(0, termios.TCSANOW, now)
print("pending typed", b"typed" in pending)
pid = int(open({pid!r}).read()) if os.path.exists({pid!r}) else None
def alive():
    if pid is None:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")
for _ in range(100):
    if not alive():
        break
    time.sleep(0.05)
else:
    os.kill(pid, signal.SIGKILL)
    print("the command lived on")
print("aw ended", rc, "foreground aw's", held == aw.pid, "settings as found", settings)
"""


@pytest.mark.parametrize("sent", ["TERM", "HUP"])
def test_a_signal_to_this_process_at_a_terminal_ends_the_command_and_gives_the_terminal_back(
    home: Path, tmp_path: Path, fleet, made: Secret, seen, sent: str
) -> None:
    # A shell of the test's own keeps the terminal and runs aw as its foreground job: the command, given the terminal,
    # turns its echo off and sends aw the signal. aw ends it with all it started, gives the foreground and the settings
    # back, and dies of the signal; never the command left holding the terminal, its echo off, reading what is typed.
    folder = _commands(tmp_path, paths.key_file(fleet))
    opening = AT_A_TERMINAL.format(lib=str(LIB), repo=str(REPO))
    code = SHELL.format(opening=opening, pid=str(tmp_path / "pid"))
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-c", code, "60", "x-signals", sent],
        home,
        environment(home, first_on_path=[folder]),
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    signum = getattr(signal, f"SIG{sent}")
    assert rc == 0 and f"aw ended -{signum} foreground aw's True settings as found True" in said, said
    assert "lived on" not in said


def test_a_signal_to_this_process_with_no_terminal_ends_the_command(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # SIGQUIT, the third of SIGTERM, SIGHUP and SIGQUIT, each covered once: with no terminal the command runs in a
    # session of its own, which nothing else would end.
    folder = _commands(tmp_path, paths.key_file(fleet))
    child = subprocess.run(
        [sys.executable, "-I", "-c", AT_A_TERMINAL.format(lib=str(LIB), repo=str(REPO)), "60", "x-signals", "QUIT"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environment(home, first_on_path=[folder]),
        start_new_session=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == -signal.SIGQUIT, child.stdout + child.stderr
    assert _gone(int((tmp_path / "pid").read_text()))


def test_the_handlers_and_the_mask_are_as_found_on_every_road_with_no_signal(
    home: Path, tmp_path: Path, fleet, made: Secret, monkeypatch, seen
) -> None:
    # On the main thread, answered, failed and at the limit with no signal: SIGTERM at a handler of the test's own,
    # SIGHUP ignored and SIGQUIT at its default are as found, and so is the thread's mask. Handlers put back only where
    # a signal came (review 278, 5's F1) leaves _Outside's own in place here.
    assert threading.current_thread() is threading.main_thread()
    monkeypatch.setattr(vaultkey, "KEY_COMMAND_LIMIT", 0.3)
    folder = _commands(tmp_path, paths.key_file(fleet))
    numbers = (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
    found = {number: signal.getsignal(number) for number in numbers}

    def held() -> tuple[dict, set]:
        return {number: signal.getsignal(number) for number in numbers}, signal.pthread_sigmask(signal.SIG_BLOCK, ())

    def mine(_signum, _frame) -> None:
        pass

    try:
        signal.signal(signal.SIGTERM, mine)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        before = held()
        for command in ("x-kept", "x-said", "x-hang"):
            with contextlib.suppress(vaultkey.Failed):
                _open(fleet, home, "", key_command=[str(folder / command)])
            assert held() == before, command
    finally:
        for number, handler in found.items():
            signal.signal(number, signal.SIG_DFL if handler is None else handler)


RUN_HELD = """\
import asyncio, os, sys, threading, time
sys.path.insert(0, {lib!r})
os.environ["TERM"] = "xterm-256color"
from claude_vm import runs
from claude_vm.fleet import paths, vaultkey
from claude_vm.runs import attached, live
from claude_vm.runs.stages import DEPLOY
vaultkey.KEY_COMMAND_LIMIT_AT_A_TERMINAL = float(sys.argv[1])
where = paths.home({repo!r})
if sys.argv[2] == "held":
    handed, taken = attached.hand, attached._taken_back
    def hand(tty, group, settings=None, **flags):
        if group == os.getpgrp() and threading.current_thread() is not threading.main_thread():
            time.sleep(3)
        handed(tty, group, settings, **flags)
    def taken_back():
        time.sleep(0.5)
        taken()
    attached.hand, attached._taken_back = hand, taken_back
async def body(ctx):
    view = live.Live(ctx.job, DEPLOY, title="aw deploy alpha")
    await asyncio.to_thread(vaultkey.open, where, key_file="", key_command=sys.argv[3:], aside=view.aside)
    return 0
draft = runs.Draft(
    paths.jobs_dir(where), "deploy", "aw deploy alpha", "pve", ["alpha"], {{"kind": "terminal"}}, True,
    values={{"names": ["alpha"]}}, lock_machines=[("pve", "alpha")],
)
sys.exit(runs.run(draft, body))
"""


TYPED = "partial-typed-0000"


def _typing(typed: str | None):
    """An act for _at_a_pseudo_terminal that types typed, with no Enter, once the command asks."""
    asked = []

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if b"x passphrase: " in output and not asked:
            asked.append(True)
            if typed is not None:
                os.write(master, typed.encode())

    return act


@pytest.mark.parametrize(("command", "typed"), [("x-signals", None), ("x-ask-signals", TYPED)])
def test_a_run_ended_before_its_opening_thread_gives_the_terminal_back_gives_it_back_itself(
    home: Path, tmp_path: Path, fleet, made: Secret, seen, command: str, typed: str | None
) -> None:
    # A run that opens the vault in a thread, as open_for_run does, its view up: the command, given the terminal, turns
    # its echo off and sends the run SIGTERM, and the thread's give-back is held (review 278, 4's P2), the run's end
    # held half a second first, so that the thread is in it then. The run's end gives the foreground and the settings
    # back from the main thread before it dies of the signal, never leaving the terminal to the ended command's group
    # with its echo off; and before it puts its settings back, so that what was typed at the question and not read is
    # thrown away with them, never left for the shell (review 280, M3's P6).
    folder = _commands(tmp_path, paths.key_file(fleet))
    code = SHELL.format(opening=RUN_HELD.format(lib=str(LIB), repo=str(REPO)), pid=str(tmp_path / "pid"))
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-X", "utf8", "-c", code, "60", "held", command, "TERM"],
        home,
        environment(home, first_on_path=[folder]),
        size=(100, 30),
        act=_typing(typed),
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert rc == 0 and f"aw ended -{signal.SIGTERM} foreground aw's True settings as found True" in said, said
    assert "pending typed False" in said and "lived on" not in said, said


@pytest.mark.parametrize("opening", ["no run", "a run"])
def test_what_was_typed_at_a_question_the_limit_ended_never_reaches_the_shell(
    home: Path, tmp_path: Path, fleet, made: Secret, seen, opening: str
) -> None:
    # Review 280, M1's P5: half an answer typed with no Enter when the limit ends the command, with no run and in a run
    # (its view up, the vault opened in a thread). aw gives the terminal back with what was typed thrown away: nothing
    # of it is queued for the shell once aw has ended.
    folder = _commands(tmp_path, paths.key_file(fleet))
    if opening == "no run":
        program, words = AT_A_TERMINAL.format(lib=str(LIB), repo=str(REPO)), ["2"]
    else:
        program, words = RUN_HELD.format(lib=str(LIB), repo=str(REPO)), ["2", "free"]
    code = SHELL.format(opening=program, pid=str(tmp_path / "pid"))
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-X", "utf8", "-c", code, *words, "x-ask", COMMAND_WORD],
        home,
        environment(home, first_on_path=[folder]),
        size=(100, 30),
        act=_typing(TYPED),
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert rc == 0 and "x passphrase: " in said and (opening == "a run" or "gave no key within 2 s" in said), said
    assert "foreground aw's True settings as found True" in said and "pending typed False" in said, said


SERVER_CHECK = """\
import os, sys
sys.path.insert(0, {lib!r})
from pathlib import Path
from claude_vm.engine import mcp
from claude_vm.fleet import vaultkey
vaultkey.KEY_COMMAND_LIMIT_AT_A_TERMINAL = 1.0
try:
    mcp._vault(mcp.Asked(), Path({repo!r}), dict(os.environ))
    print("opened with no terminal")
except mcp.Refused as refused:
    print(refused)
"""


def test_the_agents_server_s_check_runs_the_command_with_no_terminal(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # aw mcp registered at a terminal checks the vault as a run the server starts opens it, with none: the stand-in that
    # waits for a line on its standard input gets /dev/null's end at once and leads a session of its own, never the
    # registering terminal, where nobody answers and its limit ends it (review 278, 7).
    folder = _commands(tmp_path, paths.key_file(fleet))
    paths.client_file(fleet).write_text("vault_key_command: [x-kept]\n")
    rc, output = harness._at_a_pseudo_terminal(
        [sys.executable, "-I", "-c", SERVER_CHECK.format(lib=str(LIB), repo=str(REPO))],
        home,
        environment(home, first_on_path=[folder]),
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert rc == 0 and "opened with no terminal" in said, said
    recorded = (tmp_path / "argv").read_text().split()
    assert int(recorded[0]) == int(recorded[1]), recorded


def test_aw_init_at_a_terminal_steps_its_view_aside_for_the_command_s_question(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # aw init draws its view from its first event: from the question of the command client.yml names to the answer,
    # typed a while later, no frame is drawn, and the command finds the echo on, not the view's echo off (review 278,
    # 1's P1). The run is ended at its next question, what the fleet runs on (card J14).
    folder = _commands(tmp_path, paths.key_file(fleet))
    paths.client_file(fleet).write_text("vault_key_command: [x-ask]\n")
    marks: dict[str, int] = {}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if "asked" not in marks:
            if b"x passphrase: " in output:
                marks["asked"], marks["ticks"] = output.index(b"x passphrase: "), 0
        elif "typed" not in marks:
            marks["ticks"] += 1
            if marks["ticks"] >= 10:
                marks["typed"] = len(output)
                os.write(master, f"{PASSPHRASE}\r".encode())
        elif "next" not in marks and b"What the fleet runs on" in output[marks["typed"] :]:
            marks["next"] = len(output)
            os.write(master, b"\x03")

    rc, output = aw_at_a_terminal(
        "init",
        home=home,
        env={"TERM": "xterm-256color"},
        first_on_path=[folder],
        size=(100, 30),
        act=act,
        timeout=60,
        poll=0.05,
    )
    said = output.decode(errors="replace")
    assert "next" in marks, said
    assert FRAME not in output[marks["asked"] : marks["typed"]], said
    assert b"x-echo-off" not in output and PASSPHRASE not in said, said


def test_init_s_checks_open_the_vault_with_the_key_its_run_opened(home: Path, fleet, made: Secret, monkeypatch, seen):
    # The key init's run opened is handed to its checks, which open the host with the vault read with it: a key's
    # command runs once a run, never again for the checks (review 278, 1).
    import asyncio
    from types import SimpleNamespace

    from claude_vm.engine import init_checks
    from claude_vm.fleet import opened

    handed = []

    def connect(home, reached, values, *, environ, vault):
        handed.append(vault)
        raise opened.Refused("error: the test's own end of the checks")

    def again(*_given, **_named):
        raise AssertionError("the vault was opened again")

    monkeypatch.setattr(vaultkey, "open", again)
    reached = SimpleNamespace(host=SimpleNamespace(name="pve"))
    monkeypatch.setattr(init_checks.hosts, "reach", lambda layout, request: reached)
    monkeypatch.setattr(init_checks.opened, "connect", connect)
    # The host is the test's own, with no folder of its own: a host's checks, not a fleet of machines alone's (J14).
    found = init_checks.check(fleet, "", environ=dict(os.environ), job=None, write=False, key=made, machines=False)
    checked, _ = asyncio.run(found)
    assert [{entry: value.reveal() for entry, value in vault.items()} for vault in handed] == [{"github_token": WORD}]
    assert "the test's own end of the checks" in checked.checks[0].line


def test_init_hands_the_key_its_run_opened_to_its_checks(home: Path, fleet, made: Secret, monkeypatch, seen) -> None:
    # Through init's handler with nobody there, its run's body run in this process up to the checks, the host's part
    # and the writes the test's own: the vault is opened once, by init's own read, and the key it opened is the one
    # the checks are given (review 280, M2).
    import asyncio
    from types import SimpleNamespace

    from claude_vm import runs
    from claude_vm.engine import init as engine_init
    from claude_vm.engine import init_checks

    opens, given = [], []
    real = vaultkey.open

    def counted(*args, **named):
        opens.append(True)
        return real(*args, **named)

    async def host(found, typed, held, **_named):
        return SimpleNamespace(typed=typed, offered=None)

    async def check(where, host, **named):
        given.append(named.get("key"))
        return SimpleNamespace(lines=lambda flag: [], exit=0), None

    monkeypatch.setattr(vaultkey, "open", counted)
    monkeypatch.setattr(engine_init, "_the_host", host)
    monkeypatch.setattr(engine_init, "_write", lambda *_given: [])
    monkeypatch.setattr(engine_init, "_report", lambda *_given: [])
    monkeypatch.setattr(init_checks, "check", check)
    monkeypatch.setattr(runs, "run", lambda draft, body: asyncio.run(body(SimpleNamespace(job=None))))
    assert engine_init.init(SimpleNamespace(set=()), no_prompt=True, address="127.0.0.1") == 0
    assert len(opens) == 1 and [None if key is None else key.reveal() for key in given] == [made.reveal()]


# What a command's standard error may hold of a key, each withheld: the key whole in lower case, as sh -x traces it;
# review 278's split at 40, split inside the start and form feed inside the start, each of which left the last line
# alone said (3); its data alone, 32 of it, with no start; that data split over lines; and cut by an escape; its start
# with too little of its data to be seen by that, whole, and both split and cut.
WITHHELD = (
    lambda key: f"+ echo {key.lower()}",
    lambda key: f"x: {key[:40]}\n{key[40:]}",
    lambda key: f"x: {key[:9]}\n{key[9:]}",
    lambda key: f"x: {key[:7]}\f{key[7:]}",
    lambda key: f"x: {key[16:48]}",
    lambda key: f"x: {key[16:32]}\n{key[32:48]}",
    lambda key: f"x: {key[16:32]}\x1b[0m{key[32:48]}",
    lambda key: f"x: cannot parse {key[:40]}...",
    lambda key: f"x: {key[:9]}\x1b[0m\n{key[9:40]}",
)
# And a keyring's own words, each said (review 280, L6's table and L5): pass's item named age-key, op's, gpg's with a
# 16-digit key ID before its last line, and a line of 150 characters, said whole.
LONG = "x: " + "locked " * 20 + "locked."
SAID = (
    ("Error: age-key is not in the password store.", "Error: age-key is not in the password store."),
    ("could not read secret 'op://Private/age-key/password'", "could not read secret 'op://Private/age-key/password'"),
    (
        "gpg: encrypted with rsa3072 key, ID 3F2A6C9D8E7A4C50, created 2025-01-02\n"
        "gpg: decryption failed: No secret key",
        "gpg: decryption failed: No secret key",
    ),
    (LONG, LONG),
)


def test_a_command_s_line_end_a_word_with_a_nul_and_a_key_on_its_error_line(
    home: Path, fleet, made: Secret, monkeypatch, seen
) -> None:
    # In this process: a key line ending in CRLF is taken as a key file's is; a word holding a NUL byte is one
    # sentence, before anything runs; standard error that holds any part of a key, on any line of what was kept, is
    # withheld (WITHHELD's rows).
    monkeypatch.setattr(vaultkey, "_ran", lambda words, aside, **_: made.reveal().encode() + b"\r\n")
    assert _open(fleet, home, "", key_command=["x-crlf"]).reveal() == made.reveal()
    monkeypatch.undo()
    with pytest.raises(vaultkey.Failed) as refused:
        _open(fleet, home, "", key_command=["x-ask", f"{COMMAND_WORD}\0"])
    assert _refused(refused, seen) == vaultkey.WITH_NUL
    withheld = (
        f"error: {NAMED} failed (exit 1), and what it said on its standard error held what may be part of a key, so it"
        " is withheld: nothing else is tried"
    )
    key = made.reveal()
    for at, row in enumerate(WITHHELD):
        assert vaultkey._failed(1, b"x: opened\n" + row(key).encode() + b"\n") == withheld, at
    assert len(LONG) == 150
    for line, last in SAID:
        said_ = f"error: {NAMED} failed (exit 1: {last}): nothing else is tried"
        assert vaultkey._failed(1, line.encode() + b"\n") == said_, line
    locked = f"error: {NAMED} failed (exit 1: x: the stand-in keychain is locked): nothing else is tried"
    assert vaultkey._failed(1, b"x: opened\nx: the stand-in keychain is locked\n") == locked
    assert "failed (exit 1: x: \ufffd is locked)" in vaultkey._failed(1, b"x: \xff is locked\n")
    # At a terminal its standard error is the terminal's, never read: ssh -t's silent exit 36 (X44a, F3) still says
    # where the question may have gone.
    above = (
        f"error: {NAMED} failed (exit 36), and anything it said is above (where it asked, a dialog may wait on the"
        " screen after it has ended, and in a session with no screen of its own, as over SSH, a keychain is often"
        " locked for that session): nothing else is tried"
    )
    assert vaultkey._failed(36, None) == above


def test_a_run_of_aw_opens_the_vault_with_the_command_client_yml_names(home: Path, tmp_path: Path, fleet, made, seen):
    # From main to the terminal: tools/aw finds the command first on PATH by its name, and nothing it says, nor any
    # word the command was given, holds the key.
    folder = _commands(tmp_path, paths.key_file(fleet))
    paths.client_file(fleet).write_text(f"vault_key_command: [x-kept, {COMMAND_WORD}]\n")
    ran = run_aw("vault", "--list", home=home, first_on_path=[folder])
    assert ran.returncode == EXITS["done"] and "github_token" in ran.stdout, ran.stderr
    assert harness._lines(tmp_path / "argv")[0] == COMMAND_WORD
    assert searched_for([made], tmp_path / "argv") == []
    assert made.reveal() not in ran.stdout + ran.stderr


# ---------------------------------------------------------------- vault --rotate ----


TOKEN = "11111111-1111-4111-8111-111111111111"
ROTATED = (
    "The vault is sealed to a new key, in {file}: the old key opens it no more, so keep a copy of this one where you"
    " kept the old. The old key is kept in {old}: delete it once no other vault opens with it.\n"
)
ROTATED_NAMED = (
    " Anything else that read the old key from {file}, which vault_key_file names, finds the new one there now.\n"
)
KEPT_OLD = (
    "the old key, kept in {old}, opens the vault no more, so keep a copy of the new one where you kept the old, and"
    " delete the old once no other vault opens with it\n"
)


def _plain_map(where: paths.Home, key: Secret) -> dict[str, str]:
    return {entry: value.reveal() for entry, value in (sealed.read(where, key) or {}).items()}


def _new_file(where: paths.Home) -> Path:
    return paths.key_file(where).with_name("vault-key.new")


def _old_file(where: paths.Home) -> Path:
    return paths.key_file(where).with_name("vault-key.old")


def _raise_the_record(where: paths.Home) -> None:
    """fleet.json as a newer program leaves it: the vault's number above what this one reads."""
    found = json.loads(record.path(where).read_text())
    found["stores"]["vault"] = record.KNOWN["vault"] + 1
    record.path(where).write_text(json.dumps(found))


def _as_it_was(where: paths.Home) -> tuple[bytes, bytes, bool]:
    return sealed.path(where).read_bytes(), paths.key_file(where).read_bytes(), _new_file(where).exists()


def _said_nothing(capfd, seen: list[str]) -> tuple[str, str]:
    out, err = capfd.readouterr()
    assert not [value for value in seen if value in out + err], "a secret was printed"
    return out, err


@contextlib.contextmanager
def _a_run(where: paths.Home) -> Iterator[jobs.Job]:
    """A run of the fleet's, made in the test's own process, holding its locks: the fleet's shared and its VM's."""
    state = paths.state(where)
    made = jobs.create(state / paths.JOBS, "deploy", "aw deploy alpha", "lab", ["alpha"], {"kind": "terminal"}, True)
    try:
        locks.take(made, "machines", [("lab", "alpha")], "machine")
        yield made
    finally:
        locks._let_go(jobs._key(made.folder))
        if made._held_here() is not None:
            jobs.drop(made)


def test_rotate_seals_every_name_to_a_new_key_under_the_fleet_s_lock_and_none_opens_with_the_old(
    home: Path, fleet, made: Secret, monkeypatch, capfd, seen
) -> None:
    sealed.put(fleet, made, "token", Secret(TOKEN), host="lab")
    before = _plain_map(fleet, made)
    # A scratch file a write killed before its rename left beside the vault, sealed to the key a rotation retires:
    # each write takes it out under the vault's short lock, the rotation's too.
    scratch = sealed.path(fleet).with_name(".vault.age.abcd1234.tmp")
    scratch.write_bytes(b"what a write killed part way left")
    sealed.put(fleet, made, "github_token", Secret(WORD))
    assert not scratch.exists()
    scratch.write_bytes(b"what a write killed part way left")
    taken = []
    real = locks.exclusive

    def counted(state, command):
        taken.append(command)
        return real(state, command)

    monkeypatch.setattr(locks, "exclusive", counted)
    inode = paths.key_file(fleet).stat().st_ino
    for given in ({"list": True}, {"rotate": True}):
        assert vault_verb.vault(None, **given) == EXITS["done"]
        assert (len(taken) == 1) == (lock_sets.locks_for("vault", given) == lock_sets.FLEET), given
    assert taken == [printer.line("vault", {"rotate": True}, refused=False)]
    old = _old_file(fleet)
    rotated = ROTATED.format(file=paths.key_file(fleet).resolve(), old=old.resolve())
    assert _said_nothing(capfd, seen)[0].endswith(rotated)
    new = _saw(seen, Secret(paths.key_file(fleet).read_text().strip()))
    assert new.reveal() != made.reveal() and stat.S_IMODE(paths.key_file(fleet).stat().st_mode) == 0o600
    assert _plain_map(fleet, new) == before and _open(fleet, home).reveal() == new.reveal()
    with pytest.raises(sealed.NotOpened):
        sealed.read(fleet, made)
    assert not scratch.exists() and not _new_file(fleet).exists()
    # The old key kept, at 0600, for a vault that may share it, by a hard link of the key file, never read (review 280,
    # L8); while it is there a rotation is refused before the lock.
    assert old.read_text().strip() == made.reveal() and stat.S_IMODE(old.stat().st_mode) == 0o600
    assert old.stat().st_ino == inode
    assert vault_verb.vault(None, rotate=True) == EXITS["refused"]
    assert _said_nothing(capfd, seen)[1] == (
        f"error: {old.resolve()} is there already, the old key an earlier aw vault --rotate kept: move it away, or"
        " delete it once no vault opens with it, then run aw vault --rotate again; nothing was changed\n"
    )
    assert len(taken) == 1 and paths.key_file(fleet).read_text().strip() == new.reveal()


def test_the_new_key_is_made_beside_the_fleet_s_own_key_file_and_nowhere_else(
    home: Path, tmp_path: Path, fleet, made: Secret, monkeypatch, seen
) -> None:
    key_file = paths.key_file(fleet)
    during = []
    real = sealed.reseal

    def watched(where, old, new, *, then):
        during.append(_new_file(fleet).exists())
        return real(where, old, new, then=then)

    def no_link(*_given):
        raise PermissionError(1, "Operation not permitted")

    # Where the key file's folder takes no hard link, the old key is kept by the bytes the key file holds (review 280,
    # L8): the same bytes, at 0600, another file.
    held = key_file.read_bytes()
    monkeypatch.setattr(sealed, "reseal", watched)
    monkeypatch.setattr(os, "link", no_link)
    rotated = vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home))
    assert rotated == (key_file.resolve(), _old_file(fleet).resolve())
    old = _old_file(fleet)
    assert old.read_bytes() == held and stat.S_IMODE(old.stat().st_mode) == 0o600 and old.stat().st_nlink == 1
    assert during == [True] and not _new_file(fleet).exists()
    new = _saw(seen, Secret(key_file.read_text().strip()))
    assert [found.resolve() for found, _ in searched_for([new], tmp_path)] == [key_file.resolve()]
    assert [found.resolve() for found, _ in searched_for([made], tmp_path)] == [_old_file(fleet).resolve()]
    assert _plain_map(fleet, new) == {"github_token": WORD}


def _shared(home: Path, rotating: paths.Home, other: paths.Home, seen: list[str]) -> None:
    """rotating's rotation refused, saying other's home and the key file both open with, before anything is changed."""
    env = _env(home)
    real = vaultkey.place(rotating, "", environ=env).resolve()
    before = sorted(os.listdir(real.parent))
    with pytest.raises(vaultkey.Failed) as refused:
        vaultkey.rotate(rotating, key_file="", key_command=(), environ=env)
    assert _refused(refused, seen) == (
        f"error: the fleet at {other.root} opens its vault with the key file {real} too, so aw vault --rotate would"
        " leave that vault unopened: give one of the two fleets a key file of its own, the key copied there with chmod"
        " 600 and named in its vault_key_file, then run aw vault --rotate again; nothing was changed"
    )
    assert sorted(os.listdir(real.parent)) == before


def test_rotate_refuses_where_another_fleet_is_seen_to_open_its_vault_with_the_key_file(
    home: Path, tmp_path: Path, fleet, made: Secret, seen
) -> None:
    # Review 278, 2's P5, each rotated from the side that holds the key file as its own: the installed program's home
    # beside a home at its data folder, which shares its key file, either way; a fleet whose vault_key_file names the
    # key file; one whose key file is a link to it. A hard link is another name, which the rename leaves: the rotation
    # goes ahead, and the other vault still opens. So does a fleet's own vault_key_file that no fleet is seen to share,
    # its old key kept beside it.
    config, data = home / ".config/agent-warehouse", home / ".local/share/agent-warehouse"
    installed = paths.home(REPO, {**_env(home), paths.VARIABLE: str(config)})
    at_data = paths.home(REPO, {**_env(home), paths.VARIABLE: str(data)})
    record.write(installed, record.first("7a2b3c4d-5e6f-4a70-8b8c-9d0e1f2a3b4c"))
    record.write(at_data, record.first("8b3c4d5e-6f7a-4b80-9c9d-0e1f2a3b4c5d"))
    shared = _saw(seen, vaultkey.make_key(paths.key_file(installed)))
    sealed.create(installed, shared)
    sealed.create(at_data, shared)
    _shared(home, installed, at_data, seen)
    _shared(home, at_data, installed, seen)
    shutil.rmtree(paths.fleet_dir(at_data))
    paths.key_file(installed).unlink()
    paths.client_file(installed).write_text(f"vault_key_file: {paths.key_file(fleet)}\n")
    sealed.path(installed).unlink()
    sealed.create(installed, made)
    _shared(home, fleet, installed, seen)
    paths.client_file(installed).write_text("")
    paths.key_file(installed).symlink_to(paths.key_file(fleet))
    _shared(home, fleet, installed, seen)
    paths.key_file(installed).unlink()
    os.link(paths.key_file(fleet), paths.key_file(installed))
    file, old = vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home))
    _saw(seen, Secret(file.read_text().strip()))
    assert vaultkey.open(installed, key_file="", key_command=(), environ=_env(home)).reveal() == made.reveal()
    old.unlink()
    keys = tmp_path / "keys"
    key = _saw(seen, vaultkey.make_key(keys / "fleet-key"))
    sealed.path(fleet).unlink()
    sealed.create(fleet, key)
    file, old = vaultkey.rotate(fleet, key_file=str(keys / "fleet-key"), key_command=(), environ=_env(home))
    assert (file, old) == ((keys / "fleet-key").resolve(), (keys / "fleet-key.old").resolve())
    assert old.read_text().strip() == key.reveal()
    assert _plain_map(fleet, _saw(seen, Secret(file.read_text().strip()))) == {}


def test_rotate_refuses_where_another_fleet_keeps_its_settings_newer_than_it_reads_naming_that_home(
    home: Path, fleet, made: Secret, seen
) -> None:
    """Review 282, 5: another fleet's settings, where its vault_key_file is said, are read only once its record says
    this program reads them (§16.9); its settings newer, or fleet.json itself, and the rotation is refused, naming it
    and the way out of the program's kind;
    at this program's numbers, its own key file seen to be another, it goes ahead."""
    other = paths.home(REPO, {**_env(home), paths.VARIABLE: str(home / ".config/agent-warehouse")})
    record.write(other, record.FleetRecord(1, "7a2b3c4d-5e6f-4a70-8b8c-9d0e1f2a3b4c", {**record.KNOWN, "settings": 2}))
    sealed.create(other, made)
    for text, what in (("", "its settings"), ('{"format": 3}\n', "its record (fleet.json)")):
        if text:
            record.path(other).write_text(text)
        with pytest.raises(vaultkey.Failed) as refused:
            vaultkey.rotatable(fleet, key_file="", key_command=(), environ=_env(home))
        assert _refused(refused, seen) == (
            f"error: the fleet at {other.root} keeps {what} in a format newer than this program reads, so whether its"
            f" vault opens with this key file too cannot be seen, and nothing was changed: {record.way_out('it')}"
        )
    record.path(other).write_text(record._text(record.first("7a2b3c4d-5e6f-4a70-8b8c-9d0e1f2a3b4c")))
    assert vaultkey.rotatable(fleet, key_file="", key_command=(), environ=_env(home)) is None
    # Nor does one whose key comes from a command, or whose record is none, stop it.
    paths.client_file(other).write_text(f"vault_key_file: {paths.key_file(fleet)}\nvault_key_command: [x-key]\n")
    assert vaultkey.rotatable(fleet, key_file="", key_command=(), environ=_env(home)) is None
    record.path(other).write_text("{")
    assert vaultkey.rotatable(fleet, key_file="", key_command=(), environ=_env(home)) is None


def test_a_fleet_that_shares_the_key_file_is_seen_in_a_checkout_and_told_where_its_key_went_unseen(
    home: Path, tmp_path: Path, fleet, made: Secret, capfd, seen
) -> None:
    # Review 280, L7: a checkout's own fleet whose vault_key_file names this fleet's key file is seen where the
    # rotation runs from that checkout, and refused. Run from elsewhere it is not seen: the rotation says that anything
    # else that read the file vault_key_file names finds the new key there, and the fleet that shared it is told, at
    # its next open, where the old key that opens its vault is.
    keys = tmp_path / "keys"
    key_file = keys / "fleet-key"
    key = _saw(seen, vaultkey.make_key(key_file))
    sealed.path(fleet).unlink()
    sealed.create(fleet, key)
    paths.client_file(fleet).write_text(f"vault_key_file: {key_file}\n")
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    os.makedirs(checkout / paths.CHECKOUT_HOME / paths.FLEET)
    env = _env(home)
    [theirs] = [each for each in paths.others(fleet, env, checkout) if each.how == "checkout"]
    record.write(theirs, record.first("9c4d5e6f-7a8b-4c90-8d0e-1f2a3b4c5d6e"))
    sealed.create(theirs, key)
    paths.client_file(theirs).write_text(f"vault_key_file: {key_file}\n")
    shares = f"error: the fleet at {theirs.root} opens its vault with the key file {key_file.resolve()} too"
    for look in (vaultkey.rotatable, vaultkey.rotate):  # the verb's look, and the one under the lock
        with pytest.raises(vaultkey.Failed) as refused:
            look(fleet, key_file=str(key_file), key_command=(), environ=env, program_root=checkout)
        assert shares in _refused(refused, seen)
    assert vault_verb.vault(None, rotate=True) == EXITS["done"]
    file, old = key_file.resolve(), key_file.with_name("fleet-key.old").resolve()
    out = _said_nothing(capfd, seen)[0]
    assert out.endswith(ROTATED.format(file=file, old=old).rstrip("\n") + ROTATED_NAMED.format(file=file)), out
    _saw(seen, Secret(file.read_text().strip()))
    with pytest.raises(vaultkey.WrongKey) as refused:
        vaultkey.open(theirs, key_file=str(key_file), key_command=(), environ=env)
    assert _refused(refused, seen) == (
        f"error: the key in {key_file}, the file vault_key_file names does not open {sealed.path(theirs)}, and {old}"
        " does, the old key an earlier aw vault --rotate kept beside the key file this fleet shares with another: copy"
        " it to a key file of this fleet's own, chmod 600, and name that file in vault_key_file; nothing else is tried"
    )
    # An old key that does not open it, or a file there that holds none, a cut rotation's new one too, is no way in.
    for text in (_key(seen).reveal(), NOT_A_KEY):
        old.write_text(text + "\n")
        _put(key_file.with_name("fleet-key.new"), text + "\n")
        with pytest.raises(vaultkey.WrongKey, match="it is another fleet's key, or the vault was changed"):
            vaultkey.open(theirs, key_file=str(key_file), key_command=(), environ=env)


def test_a_rotation_cut_while_it_keeps_the_old_key_takes_out_what_it_wrote_and_nothing_else(
    home: Path, fleet, made: Secret, monkeypatch, capfd, seen
) -> None:
    # Review 280, L4's P7: the old key kept by its bytes, and a Ctrl-C once 20 of them are written. What it wrote is
    # taken out, the key file and the vault as they were, so "Nothing was written." is true, exit 130. An old key's file
    # found there, which a rotation that does not look first meets, is never taken out.
    def no_link(*_given):
        raise PermissionError(1, "Operation not permitted")

    written, wrote = vaultkey._written, os.write

    def cut(handle, data):
        wrote(handle, data[:20])
        raise KeyboardInterrupt

    def partly(where, data, **named):
        os.write = cut
        try:
            written(where, data, **named)
        finally:
            os.write = wrote

    before = _as_it_was(fleet)
    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(vaultkey, "_written", partly)
    assert vault_verb.vault(None, rotate=True) == EXITS["cancelled"]
    assert _said_nothing(capfd, seen)[1] == vault_verb.NOTHING + "\n"
    assert not os.path.lexists(_old_file(fleet)) and _as_it_was(fleet) == before
    monkeypatch.undo()
    _put(_old_file(fleet), "what an earlier rotation kept\n")
    monkeypatch.setattr(vaultkey, "rotatable", lambda *_given, **_named: None)
    with pytest.raises(vaultkey.Failed):
        vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home))
    assert _old_file(fleet).read_text() == "what an earlier rotation kept\n" and _as_it_was(fleet) == before


def test_a_rotation_cut_short_once_the_vault_is_resealed_says_where_the_new_key_is(
    home: Path, fleet, made, monkeypatch, capfd, seen
) -> None:
    # A Ctrl-C between the two renames: the vault opens with vault-key.new alone, which is kept, and said, for the next
    # run to finish, with the old key kept beside; never "Nothing was written.", with exit 130. The guard that keeps it
    # (the new key opens the vault) taken away loses the vault's only key here.
    def interrupted(new, path):
        raise KeyboardInterrupt

    monkeypatch.setattr(vaultkey, "_renamed", interrupted)
    assert vault_verb.vault(None, rotate=True) == EXITS["cancelled"]
    err = _said_nothing(capfd, seen)[1]
    new_file, key_file, old = _new_file(fleet), paths.key_file(fleet), _old_file(fleet)
    kept = KEPT_OLD.format(old=old.resolve())
    assert err == (
        f"error: aw vault --rotate was cut short (a Ctrl-C) once the vault was sealed to its new key, which is in"
        f" {new_file.resolve()}: the next run that opens the vault moves it to {key_file.resolve()}; {kept}"
    )
    new = _saw(seen, Secret(new_file.read_text().strip()))
    assert old.read_text().strip() == made.reveal()
    monkeypatch.undo()
    assert _open(fleet, home).reveal() == new.reveal() and not new_file.exists()
    old.unlink()
    # A raise after the key's rename (its folder's flush failing): the key file holds the new key, said so, exit 2.
    renamed = vaultkey._renamed

    def failed(new, path):
        renamed(new, path)
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(vaultkey, "_renamed", failed)
    assert vault_verb.vault(None, rotate=True) == EXITS["failed"]
    newer = _saw(seen, Secret(key_file.read_text().strip()))
    assert _said_nothing(capfd, seen)[1] == (
        "error: aw vault --rotate was cut short (Input/output error) once the vault was sealed to its new key, which is"
        f" in {key_file.resolve()}: {kept}"
    )
    assert newer.reveal() != new.reveal() and _plain_map(fleet, newer) == {"github_token": WORD}
    old.unlink()
    # A second Ctrl-C as the rotation looks at whether the new key opens the vault is held till it has looked
    # (review 278, 8): the same sentence, exit 130. A newer program's raise of the record just before that look is no
    # sign that nothing was sealed: the vault's only key stays (D27).
    looked = sealed.opens

    def again(where, key):
        _raise_the_record(where)
        signal.raise_signal(signal.SIGINT)
        return looked(where, key)

    monkeypatch.setattr(vaultkey, "_renamed", interrupted)
    monkeypatch.setattr(sealed, "opens", again)
    found = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        assert vault_verb.vault(None, rotate=True) == EXITS["cancelled"]
    finally:
        signal.signal(signal.SIGINT, found)
    _saw(seen, Secret(new_file.read_text().strip()))
    assert _said_nothing(capfd, seen)[1].startswith(
        f"error: aw vault --rotate was cut short (a Ctrl-C) once the vault was sealed to its new key, which is in"
        f" {new_file.resolve()}: "
    )


def test_a_rotation_cut_once_its_key_is_renamed_keeps_the_old_key_whatever_vault_is_there(
    home: Path, fleet, made, monkeypatch, capfd, seen
) -> None:
    """The key file holds the new key by then, so the old key's file is all that is left of the old one."""
    renamed, recipient = vaultkey._renamed, x25519.Identity.from_str(_key(seen).reveal()).to_public()

    def failed(new, path):
        renamed(new, path)
        sealed.path(fleet).write_bytes(pyrage.encrypt(b"{}", [recipient], armored=True))
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(vaultkey, "_renamed", failed)
    assert vault_verb.vault(None, rotate=True) == EXITS["failed"]
    assert _old_file(fleet).read_text().strip() == made.reveal()
    assert _saw(seen, Secret(paths.key_file(fleet).read_text().strip())).reveal() != made.reveal()
    _said_nothing(capfd, seen)


KILLED = """\
import os, signal, sys
sys.path.insert(0, {lib!r})
from claude_vm.fleet import paths, vaultkey
vaultkey._renamed = lambda new, path: os.kill(os.getpid(), signal.SIGKILL)
vaultkey.rotate(paths.home({repo!r}), key_file="", key_command=())
"""


def test_a_rotation_killed_between_its_renames_is_finished_by_the_next_run(home: Path, fleet, made, seen) -> None:
    # The vault is sealed to the new key and the key file still holds the old: the next run opens the vault with
    # vault-key.new and renames it over vault-key, so nothing is lost.
    child = subprocess.run(
        [sys.executable, "-I", "-c", KILLED.format(lib=str(LIB), repo=str(REPO))],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environment(home),
        start_new_session=True,
        timeout=120,
        check=False,
    )
    assert child.returncode == -signal.SIGKILL, child.stderr
    assert paths.key_file(fleet).read_text().strip() == made.reveal()
    new = _saw(seen, Secret(_new_file(fleet).read_text().strip()))
    with pytest.raises(sealed.NotOpened):
        sealed.read(fleet, made)
    assert _open(fleet, home).reveal() == new.reveal()
    assert paths.key_file(fleet).read_text().strip() == new.reveal() and not _new_file(fleet).exists()
    assert _plain_map(fleet, new) == {"github_token": WORD}


def test_a_rotation_cut_short_before_the_vault_is_replaced_leaves_the_old_key(
    home: Path, fleet, made, monkeypatch, seen
) -> None:
    def cut(*_given):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(sealed, "_seal", cut)
        with pytest.raises(KeyboardInterrupt):
            vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home))
    assert paths.key_file(fleet).read_text().strip() == made.reveal() and not _new_file(fleet).exists()
    assert not _old_file(fleet).exists()
    assert _plain_map(fleet, made) == {"github_token": WORD}
    file, _ = vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home))
    assert _plain_map(fleet, _saw(seen, Secret(file.read_text().strip()))) == {"github_token": WORD}


@pytest.mark.parametrize("when", ["before", "meanwhile"])
def test_a_rotation_never_takes_out_a_new_key_s_file_it_did_not_make(
    home: Path, fleet, made, monkeypatch, capfd, seen, when: str
) -> None:
    """A fleet that shares the key file unseen, its own rotation cut short between its renames, opens its vault with
    vault-key.new alone: one found there, or put there meanwhile, is all that is left of that key (review 291)."""
    theirs, new, real = _key(seen).reveal() + "\n", _new_file(fleet), vaultkey._kept

    def kept(old, found):
        real(old, found)
        _put(new, theirs)

    if when == "before":
        _put(new, theirs)
    else:
        monkeypatch.setattr(vaultkey, "_kept", kept)
    before = _as_it_was(fleet)[:2]
    assert vault_verb.vault(None, rotate=True) == EXITS["refused"]
    why = {
        "before": ", a new key an earlier aw vault --rotate left, and another fleet's vault may open with it alone:"
        " move it away, keep it while any vault opens with it, then run aw vault --rotate again; nothing was changed",
        "meanwhile": ": a key is made once, and nothing is written over it",
    }[when]
    assert _said_nothing(capfd, seen)[1] == f"error: {new.resolve()} is there already{why}\n"
    assert new.read_text() == theirs and _as_it_was(fleet)[:2] == before and not os.path.lexists(_old_file(fleet))


def test_a_new_key_that_cannot_be_written_whole_is_taken_out_and_said_so(
    home: Path, fleet, made, monkeypatch, capfd, seen
) -> None:
    written, wrote = vaultkey._written, os.write

    def full(handle, data):
        wrote(handle, data[:20])
        raise OSError(28, "No space left on device")

    def partly(where, data, **named):
        os.write = full
        try:
            written(where, data, **named)
        finally:
            os.write = wrote

    before = _as_it_was(fleet)
    monkeypatch.setattr(vaultkey, "_written", partly)
    assert vault_verb.vault(None, rotate=True) == EXITS["refused"]
    assert _said_nothing(capfd, seen)[1] == (
        f"error: {_new_file(fleet).resolve()} could not be written whole (No space left on device): it was taken out,"
        " and nothing was changed\n"
    )
    assert _as_it_was(fleet) == before and not os.path.lexists(_old_file(fleet))
    # A first key's file is left as it is, and said to hold none.
    with pytest.raises(vaultkey.Refused, match="what it holds is no key, and it is left as it is; remove it"):
        vaultkey.make_key(home / "first-key")
    assert (home / "first-key").stat().st_size == 20


# What overtakes a rotation between its opening the vault and its sealing it: the record raised, the vault there then
# (ours, one sealed to another key, or one that holds an entry this program does not know), and a Ctrl-C.
OVERTAKEN = [
    pytest.param(True, "ours", False, id="a-raise"),
    pytest.param(True, "ours", True, id="a-raise-and-a-ctrl-c"),
    pytest.param(False, "theirs", False, id="another-key-s-vault"),
    pytest.param(False, "theirs", True, id="another-key-s-vault-and-a-ctrl-c"),
    pytest.param(True, "theirs", False, id="a-raise-and-another-key-s-vault"),
    pytest.param(False, "unknown", True, id="an-unknown-entry-and-a-ctrl-c"),
]


@pytest.mark.parametrize(("raised", "there", "stopped"), OVERTAKEN)
def test_a_rotation_overtaken_before_it_seals_says_nothing_was_and_leaves_the_key_file(
    home: Path, tmp_path: Path, fleet, made, monkeypatch, capfd, seen, raised: bool, there: str, stopped: bool
) -> None:
    """A person told that the vault has a new key puts a copy of that key in place of their good one: never said where
    nothing was sealed to it."""
    monkeypatch.setattr(record, "PROGRAM_ROOT", tmp_path)
    vault, key_file, numbers = sealed.path(fleet), paths.key_file(fleet), record.path(fleet)
    kept, real = {path: path.read_bytes() for path in (vault, key_file, numbers)}, sealed.reseal
    document = json.dumps({"format": 1, "secrets": {"nonesuch": WORD} if there == "unknown" else {}}).encode()
    sealed_to = x25519.Identity.from_str((_key(seen) if there == "theirs" else made).reveal()).to_public()
    found = kept[vault] if there == "ours" else pyrage.encrypt(document, [sealed_to], armored=True)

    def overtaken(where, old, new, *, then):
        vault.write_bytes(found)
        if raised:
            _raise_the_record(where)
        if stopped:
            raise KeyboardInterrupt
        return real(where, old, new, then=then)

    monkeypatch.setattr(sealed, "reseal", overtaken)
    newer = (
        "error: this fleet keeps its vault in format 4, where this program reads 3 at most: run the release of"
        " agent-warehouse that wrote it, or a newer one; nothing was sealed, and the key file"
        f" {key_file.resolve()} is as it was"
    )
    another = (
        f"error: {vault} does not open with this key: it is sealed to another key, or it was changed after it was"
        " written, so nothing is read or written"
    )
    assert vault_verb.vault(None, rotate=True) == EXITS["cancelled" if stopped else "refused"]
    said_then = vault_verb.NOTHING if stopped else newer if raised else another
    assert _said_nothing(capfd, seen)[1] == said_then + "\n"
    assert key_file.read_bytes() == kept[key_file] and vault.read_bytes() == found
    assert not os.path.lexists(_new_file(fleet)) and not os.path.lexists(_old_file(fleet))
    monkeypatch.setattr(sealed, "reseal", real)
    vault.write_bytes(kept[vault])
    numbers.write_bytes(kept[numbers])
    assert vault_verb.vault(None, rotate=True) == EXITS["done"]
    assert _plain_map(fleet, _saw(seen, Secret(key_file.read_text().strip()))) == {"github_token": WORD}


def test_rotate_refuses_a_key_from_a_command_or_the_variable_and_changes_nothing(
    home: Path, tmp_path: Path, fleet, made, capfd, seen
) -> None:
    mark = tmp_path / "ran"
    program = _put(tmp_path / "program", f"#!/bin/sh\n: > {mark}\n", mode=0o755)
    given = _put(tmp_path / "given", made.reveal() + "\n")
    before = _as_it_was(fleet)
    with pytest.raises(vaultkey.Failed) as refused:
        vaultkey.rotate(fleet, key_file="", key_command=[str(program), COMMAND_WORD], environ=_env(home))
    assert _refused(refused, seen) == (
        "error: the vault's key comes from the command vault_key_command names, and is yours to change where that"
        f" command reads it: put the key it prints in {paths.key_file(fleet)} (vault_key_file) and run"
        " aw settings vault_key_command --reset to take the command out, then aw vault --rotate makes a new key there,"
        " which you put where your command reads it; nothing was changed"
    )
    with pytest.raises(vaultkey.Failed) as refused:
        vaultkey.rotate(fleet, key_file="", key_command=(), environ=_env(home, **{VARIABLE: str(given)}))
    assert _refused(refused, seen) == (
        f"error: {VARIABLE} names the file the vault's key is read from here, and a key named there is not changed"
        " from here: unset it for aw vault --rotate; nothing was changed"
    )
    # Through the verb, refused before the fleet's lock is taken.
    paths.client_file(fleet).write_text(f"vault_key_command: [{program}, {COMMAND_WORD}]\n")
    assert vault_verb.vault(None, rotate=True) == EXITS["refused"]
    assert "is yours to change where that command reads it" in _said_nothing(capfd, seen)[1]
    assert not mark.exists() and _as_it_was(fleet) == before
    assert not (paths.state(fleet) / paths.LOCKS / locks.FLEET).exists()
    # A key file of the person's own is the one named; with none there, what would open the vault is said.
    own = tmp_path / "own-key"
    with pytest.raises(vaultkey.Failed, match=f"put the key it prints in {own} "):
        vaultkey.rotate(fleet, key_file=str(own), key_command=[str(program)], environ=_env(home))
    with pytest.raises(vaultkey.NoKey, match=f"the key file {own} "):
        vaultkey.rotate(fleet, key_file=str(own), key_command=(), environ=_env(home))


def test_rotate_and_a_run_keep_each_other_out_and_a_put_under_the_old_key_writes_nothing(
    home: Path, fleet, made, monkeypatch, capfd, seen
) -> None:
    before = _as_it_was(fleet)
    with _a_run(fleet), pytest.raises(locks.Held) as held:
        vault_verb.vault(None, rotate=True)
    assert held.value.sentence == (
        "error: runs on machines of this fleet are under way, and `aw vault --rotate` needs the whole fleet:"
        " `aw logs` lists them"
    )
    assert _as_it_was(fleet) == before
    refused = []
    real = sealed.reseal

    def inside(where, key, new_key, *, then):
        with pytest.raises(locks.Held) as during, _a_run(where):
            pass
        refused.append(during.value.sentence)
        return real(where, key, new_key, then=then)

    monkeypatch.setattr(sealed, "reseal", inside)
    assert vault_verb.vault(None, rotate=True) == EXITS["done"]
    assert refused == ["error: the fleet is held for one write, or by a run that is starting or ending: try again"]
    # A vault <name> that read the key before the rotation: its put opens the vault with that key under the lock, and
    # writes nothing.
    rotated = sealed.path(fleet).read_bytes()
    with pytest.raises(sealed.NotOpened):
        sealed.put(fleet, made, "github_token", Secret(WORD))
    assert sealed.path(fleet).read_bytes() == rotated
    _said_nothing(capfd, seen)


# ---------------------------------------------------------------- a place that exists and fails ----


def _fifo(path: Path) -> Path:
    os.mkfifo(path)
    return path


def test_a_place_that_exists_and_fails_is_a_refusal_and_the_next_is_not_tried(
    home: Path, tmp_path: Path, fleet, made, seen
) -> None:
    # The key file after each would open the vault: none of them is ever tried in its place.
    folder = tmp_path / "a-folder"
    folder.mkdir()
    failing = {
        tmp_path / "missing": "cannot be read (No such file or directory)",
        folder: "is not a file",
        _fifo(tmp_path / "a-pipe"): "is not a file",
    }
    (tmp_path / "dangling").symlink_to(tmp_path / "nowhere")
    failing[tmp_path / "dangling"] = "cannot be read (No such file or directory)"
    if os.geteuid() != 0:
        failing[_put(tmp_path / "unreadable", made.reveal() + "\n", mode=0o000)] = "cannot be read (Permission denied)"
    for path, why in failing.items():
        with pytest.raises(vaultkey.Failed) as refused:
            _open(fleet, home, "", **{VARIABLE: str(path)})
        assert _refused(refused, seen) == f"error: {path}, the file {VARIABLE} names {why}: nothing else is tried"
    # The same for the file vault_key_file names, and for the home's own.
    with pytest.raises(vaultkey.Failed) as refused:
        _open(fleet, home, str(folder))
    assert (
        _refused(refused, seen)
        == f"error: {folder}, the file vault_key_file names is not a file: nothing else is tried"
    )
    paths.key_file(fleet).chmod(0o000)
    if os.geteuid() != 0:
        with pytest.raises(vaultkey.Failed) as refused:
            _open(fleet, home, "")
        assert _refused(refused, seen) == (
            f"error: the key file {paths.key_file(fleet)} cannot be read (Permission denied): nothing else is tried"
        )


def test_a_place_that_answers_with_no_key_is_the_third_sentence_never_saying_what_it_holds(
    home: Path, tmp_path: Path, fleet, made, seen
) -> None:
    other = _key(seen)
    holding = {
        "a fake secret": NOT_A_KEY + "\n",
        "empty": "",
        "white space": " \n\t\n",
        "two keys": f"{made.reveal()}\n{other.reveal()}\n",
        "age-keygen's comments and the key": f"# created: today\n# public key: age1x\n{made.reveal()}\n",
        "the key and a word after it": f"{made.reveal()} {WORD}\n",
        "more than a key's file": made.reveal() + "\n" + " " * vaultkey.MOST,
        "not text": "\udcff",
    }
    for case, text in holding.items():
        path = tmp_path / "holding"
        path.write_bytes(text.encode("utf-8", errors="surrogateescape"))
        path.chmod(0o600)
        with pytest.raises(vaultkey.WrongKey) as refused:
            _open(fleet, home, "", **{VARIABLE: str(path)})
        assert _refused(refused, seen) == (
            f"error: {path}, the file {VARIABLE} names holds no age key, so it does not open the fleet's vault: the"
            " file holds the key alone, one line that starts AGE-SECRET-KEY-1; nothing else is tried"
        ), case


def test_the_key_s_line_may_end_in_white_space_of_either_system(home: Path, tmp_path: Path, fleet, made, seen) -> None:
    for text in (made.reveal(), made.reveal() + "\r\n", "  " + made.reveal() + "\n\n"):
        path = _put(tmp_path / "with-ends", text)
        assert _open(fleet, home, "", **{VARIABLE: str(path)}).reveal() == made.reveal()


def test_a_file_the_variable_names_is_read_and_never_run(home: Path, tmp_path: Path, fleet, made, seen) -> None:
    # Even where it may be run: a file that would leave a mark if it were run holds no key, and leaves none; a key in a
    # file that may be run is read as the key. Each is the person's alone (0700); one open to others as well (0755) is
    # refused for that before anything of it is read, and is never run either.
    mark = tmp_path / "ran"
    script = _put(tmp_path / "a-script", f"#!/bin/sh\n: > {mark}\necho {made.reveal()}\n", mode=0o700)
    with pytest.raises(vaultkey.WrongKey, match="holds no age key"):
        _open(fleet, home, "", **{VARIABLE: str(script)})
    assert not mark.exists()
    runnable = _put(tmp_path / "runnable-key", made.reveal() + "\n", mode=0o700)
    assert _open(fleet, home, "", **{VARIABLE: str(runnable)}).reveal() == made.reveal()
    for each in (script, runnable):
        each.chmod(0o755)
        with pytest.raises(vaultkey.Failed, match=r"is open to other accounts \(its mode is 0755\)"):
            _open(fleet, home, "", **{VARIABLE: str(each)})
    assert not mark.exists()


def _open_to_others(found: str, path: Path, mode: int) -> str:
    """The sentence for a key file open to the group or others: found as the sentence names the place."""
    return (
        f"error: {found} is open to other accounts (its mode is {mode:04o}), and the vault's key is read only from a"
        f" file you alone can read or change, as ssh reads a private key: chmod 600 {quoted(str(path))}; nothing else"
        " is tried"
    )


def test_a_key_file_open_to_other_accounts_is_refused_before_anything_of_it_is_read(
    home: Path, tmp_path: Path, fleet, made, monkeypatch, seen
) -> None:
    # The owner's answer of 2026-11-23 to review 23 (D8.md 2): the key that opens every secret is taken only from a file
    # this account alone can read or change, as ssh takes a private key (any of 077 refused), whichever place names it:
    # one who could write it could put a key of theirs in its place. Each file below holds the key that opens the
    # vault, so the refusal is the mode's alone; nothing of the file is read, and it is left as it is.
    given = _put(tmp_path / "given-key", made.reveal() + "\n")
    named = _put(tmp_path / "a folder of mine" / "named key", made.reveal() + "\n")
    places = {
        "the variable's file": (f"{given}, the file {VARIABLE} names", given, "", {VARIABLE: str(given)}),
        "vault_key_file's file": (f"{named}, the file vault_key_file names", named, str(named), {}),
        "the home's own key file": (f"the key file {paths.key_file(fleet)}", paths.key_file(fleet), "", {}),
    }
    real, reads = os.read, []

    def recorded(handle: int, most: int) -> bytes:
        reads.append(handle)
        return real(handle, most)

    for case, (found, path, key_file, more) in places.items():
        before = path.read_bytes()
        # Readable by the group or by others; writable by them and not readable; runnable by them.
        for mode in (0o640, 0o604, 0o644, 0o620, 0o602, 0o711):
            path.chmod(mode)
            reads.clear()
            with monkeypatch.context() as patched:
                patched.setattr(os, "read", recorded)
                with pytest.raises(vaultkey.Failed) as refused:
                    _open(fleet, home, key_file, **more)
            assert _refused(refused, seen) == _open_to_others(found, path, mode), case
            assert reads == [], f"{case} at {mode:04o} was read"
            assert path.read_bytes() == before and stat.S_IMODE(path.stat().st_mode) == mode, case
        # The person's alone, to read and write, to read alone, or to run too: taken.
        for mode in (0o600, 0o400, 0o700):
            path.chmod(mode)
            assert _open(fleet, home, key_file, **more).reveal() == made.reveal(), (case, mode)
    # A path a shell would split is said as one word, as chmod is to be given it.
    assert "chmod 600 '" in _open_to_others("x", named, 0o644)


def test_every_mode_that_gives_the_group_or_others_any_bit_of_a_key_file_is_refused(
    home: Path, tmp_path: Path, fleet, made, seen
) -> None:
    # Every one of the 256 modes in which the person may read the file, the group's and others' 64 beside each of the
    # person's own four: refused where the group or others have any bit, to read, write or run (ssh's 077), and taken
    # only where they have none, whatever the person's own bits.
    given = _put(tmp_path / "given-key", made.reveal() + "\n")
    modes = list(range(0o400, 0o1000))
    refused, taken = [], []
    for mode in modes:
        given.chmod(mode)
        try:
            assert _open(fleet, home, "", **{VARIABLE: str(given)}).reveal() == made.reveal()
        except vaultkey.Failed as error:
            assert str(error) == _open_to_others(f"{given}, the file {VARIABLE} names", given, mode)
            refused.append(mode)
        else:
            taken.append(mode)
    # Writable by the group or by others and not readable, or runnable by them, as readable: each refused.
    named = {0o620, 0o602, 0o711, 0o640, 0o604, 0o644}
    assert named <= set(refused), sorted(f"{mode:04o} taken" for mode in named - set(refused))
    assert taken == [0o400, 0o500, 0o600, 0o700], [f"{mode:04o}" for mode in taken]
    assert refused == [mode for mode in modes if mode & 0o077] and len(refused) == 252


def test_the_key_file_made_here_is_taken_whatever_the_umask(home: Path, fleet, seen) -> None:
    # make_key makes its file the person's alone, so the rule never refuses the key init makes, under a umask that would
    # have made any other file open to all.
    was = os.umask(0)
    try:
        key = _saw(seen, vaultkey.make_key(paths.key_file(fleet)))
    finally:
        os.umask(was)
    assert stat.S_IMODE(paths.key_file(fleet).stat().st_mode) == 0o600
    assert _open(fleet, home).reveal() == key.reveal()


def test_ansible_s_vault_password_file_is_never_read_and_is_no_refusal(
    home: Path, tmp_path: Path, fleet, made, seen
) -> None:
    other = _key(seen)
    for text in (other.reveal() + "\n", NOT_A_KEY + "\n"):
        ansible = _put(tmp_path / "vault_pass", text, mode=0o755)
        assert _open(fleet, home, "", ANSIBLE_VAULT_PASSWORD_FILE=str(ansible)).reveal() == made.reveal()
    paths.key_file(fleet).rename(tmp_path / "put-aside")
    with pytest.raises(vaultkey.NoKey) as refused:
        _open(fleet, home, "", ANSIBLE_VAULT_PASSWORD_FILE=str(tmp_path / "vault_pass"))
    assert "ANSIBLE" not in _refused(refused, seen)


# ---------------------------------------------------------------- no core ----


def _no_core() -> None:
    raise vaultkey.Failed(vaultkey.NO_CORE.format(why="a test's own"))


def test_the_process_is_undumpable_before_the_key_is_looked_for_or_made(
    home: Path, fleet, engine_guard, monkeypatch, seen
) -> None:
    """open calls undumpable before it looks for the key, so that a fleet with no key file yet, init's road, is kept
    from a core as the key file's reader is, and make_key before it makes one (the kit stands in for undumpable in this
    process and records its callers). Where it fails, nothing is looked for, read or made: Failed, its sentence."""
    with pytest.raises(vaultkey.NoKey):
        _open(fleet, home)
    assert engine_guard.undumpable == ["open"]
    monkeypatch.setattr(vaultkey, "undumpable", _no_core)
    with pytest.raises(vaultkey.Failed) as refused:
        _open(fleet, home)
    assert _refused(refused, seen) == vaultkey.NO_CORE.format(why="a test's own")
    with pytest.raises(vaultkey.Failed):
        vaultkey.make_key(paths.key_file(fleet))
    assert not os.path.lexists(paths.key_file(fleet))


# ---------------------------------------------------------------- no place at all ----


def test_with_no_place_the_first_sentence_says_what_would_open_the_vault(
    home: Path, tmp_path: Path, fleet, seen
) -> None:
    key_file = paths.key_file(fleet)
    assert vaultkey.source(fleet, key_file="", key_command=(), environ=_env(home)) is None
    init = said("{init}", {"init": Line("init")})
    settings = said("{settings}", {"settings": Line("settings", {"name": "vault_key_file", "value": PLACEHOLDER})})
    # No vault yet: init makes the fleet and its key, in the key file vault_key_file names, never the variable's.
    with pytest.raises(vaultkey.NoKey) as refused:
        _open(fleet, home)
    sentence = _refused(refused, seen)
    assert sentence == (
        f"error: nothing here opens the fleet's vault: it has none yet, and the key file {key_file} (vault_key_file) is"
        f" not there: {init} makes the fleet, its key there and its vault"
    )
    assert VARIABLE not in sentence
    # The person's own file, named and not there, is the one said.
    own = tmp_path / "keys" / "one"
    with pytest.raises(vaultkey.NoKey) as refused:
        _open(fleet, home, str(own))
    assert f"the key file {own} (vault_key_file) is not there" in _refused(refused, seen)
    # A vault there whose key is not: the fleet's folder was copied, and its key is to be copied apart from it, or
    # named in vault_key_file, never in the variable, which is a script's and the agents' server's.
    sealed.create(fleet, _key(seen))
    with pytest.raises(vaultkey.NoKey) as refused:
        _open(fleet, home)
    sentence = _refused(refused, seen)
    assert sentence == (
        f"error: nothing here opens {sealed.path(fleet)}: the key file {key_file} (vault_key_file) is not there, and"
        " vault_key_command names no command: copy the key file of the computer that made the fleet to"
        f" {key_file}, or name the file that holds it in vault_key_file: {settings}"
    )
    assert VARIABLE not in sentence
    # An empty variable is none.
    with pytest.raises(vaultkey.NoKey):
        _open(fleet, home, **{VARIABLE: ""})


def test_a_key_that_opens_with_no_vault_yet_is_given_back_once_it_is_an_age_key(
    home: Path, tmp_path: Path, fleet, seen
) -> None:
    key = vaultkey.make_key(paths.key_file(fleet))
    _saw(seen, key)
    assert not sealed.path(fleet).exists()
    assert _open(fleet, home).reveal() == key.reveal()
    # The person's own key file, the one vault_key_file names, is the key file too.
    own = vaultkey.make_key(tmp_path / "keys" / "own")
    _saw(seen, own)
    assert _open(fleet, home, str(tmp_path / "keys" / "own")).reveal() == own.reveal()


def _unmade(fleet: paths.Home, named: str, undo: str, nothing: str) -> str:
    init = said("{init}", {"init": Line("init")})
    return (
        f"error: {named}, and the fleet has no vault yet: a new fleet's vault is sealed to the key in its own key file,"
        f" {paths.key_file(fleet)} (vault_key_file), which {init} makes, and never to one named elsewhere: {undo} for"
        f" {init}; {nothing}"
    )


def test_with_no_vault_yet_the_variable_s_key_is_refused_and_the_key_file_kept(
    home: Path, tmp_path: Path, fleet, seen
) -> None:
    # Review 23 (D8.md 1): with no vault, open gave back the variable's key, over the home's own key file, and the
    # vault init made was sealed to it with no word. A new fleet's vault is sealed to its own key file's key alone.
    mine = vaultkey.make_key(paths.key_file(fleet))
    _saw(seen, mine)
    kept = paths.key_file(fleet).read_bytes()
    theirs = _key(seen)
    given = _put(tmp_path / "another-fleet-s-key", theirs.reveal() + "\n")
    folder = tmp_path / "a-folder"
    folder.mkdir()
    # Whatever the variable's file is, or is not: nothing is read there, so no refusal of its own is said.
    for path in (given, tmp_path / "missing", folder, _fifo(tmp_path / "a-pipe")):
        for key_file in ("", str(paths.key_file(fleet))):
            with pytest.raises(vaultkey.NoVaultYet) as refused:
                _open(fleet, home, key_file, **{VARIABLE: str(path)})
            assert _refused(refused, seen) == _unmade(
                fleet, f"{VARIABLE} names {path}", f"unset {VARIABLE}", "nothing is read"
            )
    assert not sealed.path(fleet).exists()
    assert paths.key_file(fleet).read_bytes() == kept
    # Unset, the key file's key is given back, the vault is sealed to it, and the variable's key opens nothing.
    assert _open(fleet, home).reveal() == mine.reveal()
    sealed.create(fleet, mine)
    with pytest.raises(vaultkey.WrongKey):
        _open(fleet, home, **{VARIABLE: str(given)})
    assert sealed.read(fleet, _open(fleet, home)) == {}


def test_with_no_vault_yet_a_command_is_refused_and_never_run(home: Path, tmp_path: Path, fleet, seen) -> None:
    mark = tmp_path / "ran"
    program = _put(tmp_path / "program", f"#!/bin/sh\n: > {mark}\n", mode=0o755)
    for made in (False, True):
        if made:
            _saw(seen, vaultkey.make_key(paths.key_file(fleet)))
        with pytest.raises(vaultkey.NoVaultYet) as refused:
            _open(fleet, home, "", key_command=[str(program), COMMAND_WORD])
        sentence = _refused(refused, seen)
        assert sentence == _unmade(
            fleet,
            "vault_key_command names a command",
            said("{reset} takes it out", {"reset": Line("settings", {"name": "vault_key_command", "reset": True})}),
            "nothing is run",
        )
        assert str(program) not in sentence and not mark.exists()
    with pytest.raises(vaultkey.NoVaultYet, match=f"its own key file, {tmp_path / 'own'} "):
        _open(fleet, home, str(tmp_path / "own"), key_command=[str(program)])


def test_a_key_from_the_variable_is_given_back_only_for_a_vault_it_opened(
    home: Path, tmp_path: Path, fleet, monkeypatch, seen
) -> None:
    # A vault seen when the place was looked at, and gone when it was read: the variable's key is refused all the same.
    theirs = _key(seen)
    given = _put(tmp_path / "another-fleet-s-key", theirs.reveal() + "\n")
    looked, vault = os.path.lexists, str(sealed.path(fleet))
    monkeypatch.setattr(os.path, "lexists", lambda path: str(path) == vault or looked(path))
    with pytest.raises(vaultkey.NoVaultYet) as refused:
        _open(fleet, home, **{VARIABLE: str(given)})
    assert _refused(refused, seen) == _unmade(
        fleet, f"{VARIABLE} names {given}", f"unset {VARIABLE}", "nothing is read"
    )


def test_the_vault_s_own_refusals_are_its_own(home: Path, fleet, made, seen) -> None:
    # A vault that is no vault is sealed.py's to say, whatever the key.
    sealed.path(fleet).write_text("no vault\n")
    with pytest.raises(sealed.Unreadable) as refused:
        _open(fleet, home)
    assert not isinstance(refused.value, vaultkey.WrongKey)
    assert "is not an armored age file" in _refused(refused, seen)


# ---------------------------------------------------------------- where a key file is never kept ----


def _release(where: Path) -> Path:
    """A program root that is an installed release: a clone of its tag, with release.json, where it is a folder of
    the data folder's releases/."""
    where.mkdir(parents=True)
    (where / "justfile").write_text("")
    (where / ".git").mkdir()
    (where / "release.json").write_text("{}\n")
    return where


def test_a_key_file_named_where_the_key_is_never_kept_is_refused_by_name(
    home: Path, tmp_path: Path, fleet, seen
) -> None:
    fleet_dir, state = paths.fleet_dir(fleet), paths.state(fleet)
    fleet_dir.joinpath("hosts").mkdir(parents=True)
    state.mkdir(exist_ok=True)
    (tmp_path / "linked-fleet").symlink_to(fleet_dir)
    misplaced = {
        fleet_dir / "vault-key": (fleet_dir, "the fleet's folder, which is copied to another computer"),
        fleet_dir / "hosts" / "lab" / "key": (fleet_dir, "the fleet's folder, which is copied to another computer"),
        tmp_path / "linked-fleet" / "key": (fleet_dir, "the fleet's folder, which is copied to another computer"),
        state / "key": (state, "the state folder, which a cleanup may remove"),
        fleet_dir: (fleet_dir, "the fleet's folder, which is copied to another computer"),
    }
    for path, (folder, why) in misplaced.items():
        for named, more, key_file in (("vault_key_file", {}, str(path)), (VARIABLE, {VARIABLE: str(path)}, "")):
            with pytest.raises(vaultkey.Misplaced) as refused:
                _open(fleet, home, key_file, **more)
            assert _refused(refused, seen) == (
                f"error: {named} is {path}, inside {folder}, {why}: the vault's key is kept apart from it, so nothing"
                " is read there; name a file outside it"
            )
    # Beside client.yml, at the top of a named home or a checkout's .aw/, is where the default is: taken.
    beside = _put(home / "my-key", "x\n")
    assert vaultkey.place(fleet, str(beside), environ=_env(home)) == beside
    assert vaultkey.place(fleet, "~/my-key", environ=_env(home)) == beside


def test_the_installed_program_s_key_is_never_in_its_config_folder(tmp_path: Path, seen) -> None:
    environ = {"HOME": str(tmp_path / "user")}
    where = paths.home(_release(tmp_path / "user/.local/share/agent-warehouse/releases/v3.0.0"), environ)
    config = where.root
    assert (
        where.how == "installed" and paths.key_file(where) == tmp_path / "user/.local/share/agent-warehouse/vault-key"
    )
    for path in (config / "vault-key", config / "keys" / "one"):
        with pytest.raises(vaultkey.Misplaced) as refused:
            vaultkey.place(where, str(path), environ=environ)
        assert _refused(refused, seen) == (
            f"error: vault_key_file is {path}, inside {config}, the installed program's config folder, which people"
            " publish: the vault's key is kept apart from it, so nothing is read there; name a file outside it"
        )
    state = paths.state(where)
    with pytest.raises(vaultkey.Misplaced, match="the state folder, which a cleanup may remove"):
        vaultkey.place(where, str(state / "key"), environ=environ)
    assert vaultkey.place(where, "", environ=environ) == paths.key_file(where)


def test_a_value_that_is_no_path_is_refused_and_never_said(home: Path, fleet, seen) -> None:
    # A key pasted where its file's path goes would be on the screen.
    pasted = _key(seen).reveal()
    for key_file, more, named in ((pasted, {}, "vault_key_file"), ("", {VARIABLE: pasted}, VARIABLE)):
        with pytest.raises(vaultkey.Failed) as refused:
            _open(fleet, home, key_file, **more)
        assert _refused(refused, seen) == (
            f"error: {named} is not an absolute path: name the file that holds the vault's key from / or from ~, and"
            " the value given is not said"
        )
    # ~ is the person's home.
    assert vaultkey.place(fleet, "~/keys/one", environ=_env(home)) == home / "keys" / "one"
    found = vaultkey.source(fleet, key_file="", key_command=(), environ=_env(home, **{VARIABLE: "~/keys/two"}))
    assert found == vaultkey.Source(vaultkey.OVERRIDE, home / "keys" / "two")


# ---------------------------------------------------------------- with nobody at the terminal ----


CHILD = """\
import sys
sys.path.insert(0, {lib!r})
from claude_vm.fleet import paths, sealed, vaultkey
where = paths.home({repo!r})
key = vaultkey.open(where, key_file="", key_command=())
print(sorted(sealed.read(where, key)), sys.stdin.read() == "")
"""


def test_a_vault_made_under_a_key_made_here_opens_in_a_child_with_no_terminal(home: Path, fleet, made, seen) -> None:
    # No terminal and nothing on standard input: the run opens the vault as a run at a terminal does, asking nothing.
    child = subprocess.run(
        [sys.executable, "-I", "-c", CHILD.format(lib=str(LIB), repo=str(REPO))],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environment(home),
        start_new_session=True,
        timeout=120,
        check=False,
    )
    assert (child.returncode, child.stdout, child.stderr) == (0, "['github_token'] True\n", "")


# ---------------------------------------------------------------- what the module holds to ----


def _texts() -> dict[str, str]:
    """Every module of lib/claude_vm/ and every program of tools/, by its path in the checkout."""
    found = {str(path.relative_to(REPO)): path.read_text() for path in sorted((LIB / "claude_vm").rglob("*.py"))}
    for path in sorted((REPO / "tools").iterdir()):
        if path.is_file():
            try:
                found[str(path.relative_to(REPO))] = path.read_text()
            except UnicodeDecodeError:
                continue
    return found


# The modules beside vaultkey.py that name its VARIABLE, in one line of their own that defines a constant and nowhere
# else in their text: the line, and why. Each gives it to a run and reads no key, which a test of its own holds by the
# module's syntax.
GIVE_THE_VARIABLE = {
    "lib/claude_vm/cli/mcp_serve.py": (
        'KEY_VARIABLE = "AGENT_WAREHOUSE_VAULT_KEY_FILE"',
        "the agents' server gives each run it starts the variable from its registered arguments, never from its own"
        " environment, names the constant only as a key of the run's environment, and opens no file:"
        " tests/unit/test_aw_mcp_server.py::test_the_server_gives_the_variables_to_a_run_alone_and_opens_no_file",
    ),
}


def _past_the_given(rel: str, text: str) -> str:
    """text, past the one line of GIVE_THE_VARIABLE's where rel is one of its modules."""
    if rel not in GIVE_THE_VARIABLE:
        return text
    return "\n".join(line for line in text.splitlines() if line != GIVE_THE_VARIABLE[rel][0])


def test_a_run_reads_the_key_only_through_vaultkey() -> None:
    texts = _texts()
    assert len(texts) > 100, len(texts)
    # The variable's name in vaultkey.py alone; the key file's name in paths.py and vaultkey.py alone (an option such
    # as --vault-key-file is not it); Ansible's variable in no module of the new engine.
    variable = sorted(rel for rel, text in texts.items() if VARIABLE in _past_the_given(rel, text))
    assert variable == ["lib/claude_vm/fleet/vaultkey.py"]
    assert all(VARIABLE in texts[rel] for rel in GIVE_THE_VARIABLE), "an exception that names nothing any more"
    named = {rel for rel, text in texts.items() if re.search(r"\bvault-key\b(?!-)", text)}
    assert "lib/claude_vm/fleet/paths.py" in named
    # And the repository sync's patterns of what it never carries to a VM, which keep the key file here.
    never_carried = "lib/claude_vm/guest/helper/git_sync.py"
    assert named <= {"lib/claude_vm/fleet/paths.py", "lib/claude_vm/fleet/vaultkey.py", never_carried}, sorted(named)
    engine = [rel for rel in texts if rel.startswith(tuple(f"lib/claude_vm/{package}/" for package in NEW))]
    assert len(engine) > 40, len(engine)
    ansible = "ANSIBLE_VAULT_PASSWORD_FILE"
    assert [rel for rel in engine if any(ansible in text for text in _code_strings(texts[rel]))] == []
    # The scan reads the code's strings, never a docstring: vaultkey.py's says the variable is never read.
    assert ansible in texts["lib/claude_vm/fleet/vaultkey.py"]
    module = f"'''{ansible}'''\nX = 1\ndef f():\n    '''{ansible}'''\n    return '{ansible}'\n"
    assert _code_strings(module) == [ansible]


def _code_strings(text: str) -> list[str]:
    """Every string constant of a module's code, its docstrings and those of its classes and functions left out."""
    tree = ast.parse(text)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def test_a_detached_run_s_check_holds_the_key_s_place_and_mode_and_reads_or_runs_nothing(
    home: Path, tmp_path: Path, fleet, made, monkeypatch, seen
) -> None:
    # Experiment 44's P1 (card C18): what a detached run checks before its job is made, so that its starter says the
    # refusal open would: no file of the key opened, and no command run.
    path, env = paths.key_file(fleet), _env(home)

    def checked(key_command=()) -> None:
        with monkeypatch.context() as patched:
            patched.setattr(vaultkey.os, "open", lambda *_: pytest.fail("the check opened a file"))
            assert vaultkey.usable(fleet, key_file="", key_command=key_command, environ=env) is None

    checked()
    # Review 310's low: a key no one can read, which the mode check passes, so any way of reading it fails the check.
    mode = path.stat().st_mode & 0o777
    path.chmod(0o000)
    try:
        if os.geteuid() != 0:
            assert not os.access(path, os.R_OK)
        assert vaultkey.usable(fleet, key_file="", key_command=(), environ=env) is None
    finally:
        path.chmod(mode)
    path.chmod(0o644)
    with pytest.raises(vaultkey.Failed) as refused:
        vaultkey.usable(fleet, key_file="", key_command=(), environ=env)
    assert _refused(refused, seen) == _open_to_others(f"the key file {path}", path, 0o644)
    path.unlink()
    mark = tmp_path / "ran"
    checked([str(_put(tmp_path / "a-command", f"#!/bin/sh\n: > {mark}\n", mode=0o700))])
    assert not mark.exists()
    with pytest.raises(vaultkey.NoKey) as none:
        vaultkey.usable(fleet, key_file="", key_command=(), environ=env)
    with pytest.raises(vaultkey.NoKey) as opened:
        _open(fleet, home, "")
    assert _refused(none, seen) == str(opened.value)
    # The file vault_key_file names is the one looked for, and the one said.
    own = tmp_path / "own-key"
    with pytest.raises(vaultkey.NoKey, match=f"the key file {own} "):
        vaultkey.usable(fleet, key_file=str(own), key_command=(), environ=env)
    _put(own, made.reveal() + "\n")
    assert vaultkey.usable(fleet, key_file=str(own), key_command=(), environ=env) is None
