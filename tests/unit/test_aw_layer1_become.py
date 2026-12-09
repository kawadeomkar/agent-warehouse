"""The one secret that can reach a play: the become password, asked of the run (lib/claude_vm/guest/layer1.py, its
lookup lib/claude_vm/guest/ansible/lookup_plugins/aw_secret.py; card F24; docs/architecture/engine/10-guest.md §16.10).

A play with become, on a stand-in machine whose sudo asks a password (tests/unit/aw_machine.py), run by layer1.run with
the password given, becomes root through the stand-in's sudo, which read it once; its tasks are given it as
ansible_become_password and common_user_password, as today's roles/common/tasks/sudo.yml compares and hashes them; and
it is in no file of the run, no event, no text log, no word or variable of the child's environment, its inventory holds
the lookup alone, and the socket is gone once the child ends. A task that prints it has it struck from every event and
the text log, by the run's strike or Ansible's own mask. The system play's check of the connection passes the lookup the
engine wrote and refuses a password set over it. The socket answers a name the run declared alone, and its own user
alone; under a TMPDIR as long as macOS's own, where its path in the run's directory would pass the 103 bytes macOS binds
(card F41), it is served from a short folder of the run's own, 0700 and gone with it; a password that is no one line
is refused before anything is written or started; and with no password the inventory and the environment hold no
lookup.

Ansible's own --become-password-file was tried first (the check, F24's Notes of 2026-11-29): ansible-core 2.22.0
resolves /dev/fd/<n> to the pipe's /proc name and refuses it, and gives no task the password as a variable.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import socket
import stat
import tempfile
from pathlib import Path

import pytest
from aw_kit import searched_for
from aw_machine import layer1_host, machine, target
from harness import REPO
from test_aw_layer1 import _filed, _play, _written
from test_aw_layer1_play import CHECK, SYSTEM, _results

from claude_vm.fleet import paths
from claude_vm.guest import layer1
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir, textlog
from claude_vm.secret import MARK, Secret, struck_all

# A made-up password, with what a shell, JSON or a template would read as its own: a space, a quote, a brace.
PASSWORD = 'f24 made-up "sudo" {{ password }}'
PLAY_MOST = 120
# What a task that prints the password says in its place: the run's mark, or ansible-core 2.22's own, which masks a
# become password it was handed (CLAUDE.md, "Things that have bitten this repo").
MASKED = (MARK, "$REDACTED$")
# Each form of it the run strikes (lib/claude_vm/secret.py's _forms): as given, as JSON writes it (the quotes escaped),
# and as repr does. A file a JSON writer leaked it into holds the second alone (review 137, F24.md 1).
FORMS = list(
    dict.fromkeys(
        [
            PASSWORD,
            json.dumps(PASSWORD)[1:-1],
            json.dumps(PASSWORD, ensure_ascii=False)[1:-1],
            repr(PASSWORD)[1:-1],
        ]
    )
)
# The length of macOS's own TMPDIR, /var/folders/<2>/<30>/T, as every Mac and GitHub's runner have it (card F41).
MACOS_TMPDIR = len("/var/folders/xx/" + "x" * 30 + "/T")


def _job_and_directory():
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    yield job
    textlog.finish(job)
    rundir.remove(job)
    jobs.drop(job)


@pytest.fixture
def made(home: Path):
    """A job of this process's own with its run's directory, as the run that starts layer 1 has; both gone after."""
    yield from _job_and_directory()


@pytest.fixture
def made_long(home: Path, tmp_path: Path, monkeypatch):
    """made's job, its run's directory under a TMPDIR at least as long as macOS's own."""
    padded = tmp_path / ("t" * max(1, MACOS_TMPDIR - len(str(tmp_path)) - 1))
    padded.mkdir()
    monkeypatch.setenv("TMPDIR", str(padded))
    monkeypatch.setattr(tempfile, "tempdir", None)
    yield from _job_and_directory()


def _asking(root: Path):
    return _filed(machine(root, "alpha", sudo_password=PASSWORD))


def _heard(job: jobs.Job, folder: Path) -> tuple[list[jobs.Event], Path]:
    """Every event the job emits from now on, and the run's own text log (runs/textlog.py) opened in folder for them."""
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    log = textlog.start(job, textlog.Logs(folder), "deploy", True)
    assert log is not None
    return heard, log.path


def _found(job: jobs.Job, heard: list[jobs.Event], tmp_path: Path, *paths: Path) -> list:
    """Each file under paths, and the events heard dumped as JSON, that holds a form of the password (FORMS), once the
    run's text log is closed."""
    textlog.finish(job)
    dumped = tmp_path / "events.json"
    dumped.write_text(json.dumps([[event.kind, event.text, dict(event.data)] for event in heard]))
    return searched_for(FORMS, dumped, *paths)


def _run(job: jobs.Job, made_machine, play: Path, **given) -> layer1.Ended:
    given.setdefault("env", dict(os.environ))
    given.setdefault("test_connection", {**layer1_host(made_machine), "ansible_become": True})
    return asyncio.run(
        asyncio.wait_for(layer1.run(job, target(made_machine), play, name="alpha", host_flag="", **given), PLAY_MOST)
    )


def _short_folders(job: jobs.Job) -> list[Path]:
    """The folders of the job's own that layer1._short made for its socket."""
    return sorted(Path(rundir.FALLBACK).glob(f"{layer1.SOCKET_PREFIX}{job.id}-*"))


def _sockets(job: jobs.Job) -> list[Path]:
    """Each socket in the run's directory, and in a short folder of the job's own."""
    directory = rundir.made(job)
    assert directory is not None
    folders = [directory, *_short_folders(job)]
    return [entry for folder in folders for entry in folder.iterdir() if stat.S_ISSOCK(entry.lstat().st_mode)]


def test_a_play_with_become_reaches_root_by_the_password_the_run_answers_and_finds_it_nowhere_else(made, tmp_path):
    alpha = _asking(tmp_path / "machines")
    who, digest, same = alpha.home / "who", alpha.home / "digest", alpha.home / "same"
    play = _play(
        tmp_path / "play",
        {"name": "as root", "ansible.builtin.command": {"argv": ["/bin/sh", "-c", f'echo "$USER $SUDO_USER" > {who}']}},
        {
            "name": "what the tasks are given",
            "ansible.builtin.copy": {"dest": str(digest), "content": "{{ common_user_password | hash('sha256') }}"},
            "no_log": True,
        },
        {
            "name": "the two the same",
            "ansible.builtin.copy": {
                "dest": str(same),
                "content": "{{ ansible_become_password == common_user_password }}",
            },
        },
    )
    seen: dict[str, object] = {}

    def started(child) -> None:
        proc = Path(f"/proc/{child.pid}")
        if proc.is_dir():
            seen["words"] = (proc / "cmdline").read_bytes()
            seen["environment"] = (proc / "environ").read_bytes()
        seen["sockets"] = _sockets(made)

    heard, log = _heard(made, tmp_path / "logs")
    ended = _run(made, alpha, play, become=Secret(PASSWORD), started=started)
    assert ended.status == 0, ended.said
    # Root, by the stand-in's sudo, which read the password once.
    assert who.read_text().split() == ["root", alpha.account]
    ran = [call for call in alpha.sudo_calls() if call.get("outcome") == "ran"]
    assert ran and all(call["read"] == 1 for call in ran), alpha.sudo_calls()
    # The tasks are given it under both names, as today's sudo.yml reads them.
    assert digest.read_text() == hashlib.sha256(PASSWORD.encode()).hexdigest()
    assert same.read_text() == "True"
    # One socket while the child ran, none after; the inventory holds the lookup alone.
    assert len(seen["sockets"]) == 1 and _sockets(made) == []
    directory = rundir.made(made)
    assert directory is not None
    [inventory] = [name for name in _written(made) if name.startswith(layer1.INVENTORY_PREFIX)]
    [host] = json.loads((directory / inventory).read_text())["all"]["hosts"].values()
    assert {name: host[name] for name in layer1.ASKED_BY} == dict.fromkeys(layer1.ASKED_BY, layer1.ASKED)
    # In no file of the run, no event, no text log, and no word or variable of the child, in any form the run strikes.
    assert _found(made, heard, tmp_path, directory, made.folder, log) == []
    assert not [form for form in FORMS if form in ended.said]
    if "words" in seen:
        assert not [form for form in FORMS if form.encode() in seen["words"] + seen["environment"]]
        assert f"{layer1.SECRETS_VARIABLE}=".encode() in seen["environment"]
        # The child's real words (F3.md 4): no -e but before @ and a file, and no variable set as key=value.
        words = seen["words"].decode().split("\0")
        assert all(words[at + 1].startswith("@") for at, word in enumerate(words) if word == "-e"), words
        assert not [word for word in words if word.startswith(("-e", "--extra")) and word != "-e"], words
    assert any(secret.reveal() == PASSWORD for secret in made.redacted)


def test_a_task_that_prints_the_password_has_it_struck_from_every_event_and_the_text_log(made, tmp_path) -> None:
    alpha = _asking(tmp_path / "machines")
    play = _play(
        tmp_path / "play",
        {"name": "says it", "ansible.builtin.debug": {"msg": "{{ ansible_become_password }}"}},
        {"name": "says the role's", "ansible.builtin.debug": {"msg": "role {{ common_user_password }}"}},
    )
    heard, log = _heard(made, tmp_path / "logs")
    ended = _run(made, alpha, play, become=Secret(PASSWORD), verbosity=1)
    assert ended.status == 0, ended.said
    directory = rundir.made(made)
    assert directory is not None
    assert _found(made, heard, tmp_path, directory, made.folder, log) == []
    said = {event.data.get("task"): event.data.get("message") for event in heard if event.data.get("status") == "ok"}
    assert said["says it"] in MASKED and said["says the role's"] in {f"role {each}" for each in MASKED}, said


def _checked(made: jobs.Job, tmp_path: Path, *before: dict) -> tuple[layer1.Ended, dict[str, dict]]:
    """The system play's check of the connection, then a task that marks the machine, run with the password given."""
    alpha = _asking(tmp_path / "machines")
    after = {"name": "after", "ansible.builtin.file": {"path": str(alpha.home / "after"), "state": "touch"}}
    play = tmp_path / "play" / "play.yml"
    play.parent.mkdir(parents=True)
    play.write_text(
        json.dumps(
            [
                {
                    "hosts": "all",
                    "gather_facts": False,
                    "vars": SYSTEM["vars"],
                    "pre_tasks": [*before, SYSTEM["pre_tasks"][0], after],
                }
            ]
        )
    )
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    return _run(made, alpha, play, become=Secret(PASSWORD)), _results(heard)


def test_the_play_s_check_passes_the_lookup_the_engine_wrote(made, tmp_path) -> None:
    ended, results = _checked(made, tmp_path)
    assert ended.status == 0, ended.said
    assert results[CHECK]["status"] == "ok" and results["after"]["status"] == "changed", results


@pytest.mark.parametrize("name", ["ansible_become_password", "ansible_become_pass", "ansible_sudo_pass"])
def test_a_password_set_over_the_lookup_fails_the_play_s_check_by_its_name(made, tmp_path, name) -> None:
    fact = {"name": "set", "ansible.builtin.set_fact": {name: "f24-forged"}}
    ended, results = _checked(made, tmp_path, fact)
    assert ended.status != 0
    assert results[CHECK]["status"] == "failed", results
    assert f": {name} set where it outranks the inventory the engine wrote" in results[CHECK]["message"]
    assert "after" not in results


def _ask(path: Path, line: bytes) -> dict | None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as asking:
        asking.settimeout(10)
        asking.connect(str(path))
        asking.sendall(line)
        data = b""
        while chunk := asking.recv(4096):
            data += chunk
    return json.loads(data) if data else None


def _served(job: jobs.Job, *lines: bytes) -> tuple[list[dict | None], int]:
    """What the run's server answers each line, asked one connection a line, and its socket's mode."""
    path = rundir.path_for(job, f"{layer1.SOCKET_PREFIX}test{layer1.SOCKET_SUFFIX}")

    async def asked() -> tuple[list[dict | None], int]:
        server = await layer1._serve(path, {layer1.BECOME: Secret(PASSWORD)})
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
            return [await asyncio.to_thread(_ask, path, line) for line in lines], mode
        finally:
            server.close()
            await server.wait_closed()

    return asyncio.run(asked())


def test_the_search_reads_each_form_the_run_strikes_a_json_writer_s_among_them() -> None:
    """A JSON writer escapes the password's quotes, which the plain text alone never matches (review 137, F24.md 1):
    the search's forms are the run's own, each struck whole, and the escaped one is among them."""
    assert PASSWORD not in json.dumps(PASSWORD) and json.dumps(PASSWORD)[1:-1] in FORMS
    assert {struck_all(form, [Secret(PASSWORD)]) for form in FORMS} == {MARK}


def test_the_socket_answers_a_name_the_run_declared_alone_at_0600(made) -> None:
    answers, mode = _served(
        made,
        b'{"name": "become"}\n',
        b'{"name": "other"}\n',
        b'{"name": 7}\n',
        b"not json\n",
        b'["become"]\n',
    )
    assert mode == 0o600
    assert answers[0] == {"value": PASSWORD}
    refused = {"refused": "the run answers a name it declared for this child alone"}
    assert answers[1:3] == [refused, refused] and answers[4] == refused
    assert answers[3] is None


def test_the_socket_answers_the_run_s_own_user_alone(made, monkeypatch) -> None:
    monkeypatch.setattr(layer1, "_peer_user", lambda connected: os.getuid() + 1)
    answers, _ = _served(made, b'{"name": "become"}\n')
    assert answers == [{"refused": "the run answers its own user alone"}]


def test_the_peer_s_user_is_the_system_s_own_word_for_the_other_end() -> None:
    one, other = socket.socketpair(socket.AF_UNIX)
    with one, other:
        assert layer1._peer_user(one) == os.getuid()


def test_a_socket_path_too_long_for_the_system_is_refused(made, tmp_path) -> None:
    deep = tmp_path / ("d" * 120)
    with pytest.raises(layer1.Refused, match="too long a path for a socket"):
        asyncio.run(layer1._serve(deep / "s.sock", {}))


def test_a_socket_path_that_fits_stays_and_one_past_the_most_goes_to_a_short_folder_of_the_job_s_own(made) -> None:
    """A path of SOCKET_MOST bytes is bound where it is, as on Linux's /tmp; one byte more goes, by its name, into a
    folder made for the job under /tmp, 0700 and this account's, short enough for any socket's name of the run's."""
    name = f"{layer1.SOCKET_PREFIX}{'0' * 16}{layer1.SOCKET_SUFFIX}"
    fits = Path("/") / ("d" * (layer1.SOCKET_MOST - len(name) - 2)) / name
    assert len(os.fsencode(fits)) == layer1.SOCKET_MOST
    assert layer1._short(made, fits) == (fits, None) and _short_folders(made) == []
    past = fits.with_name(f"0{name}")
    moved, folder = layer1._short(made, past)
    try:
        assert folder is not None and _short_folders(made) == [folder] and moved == folder / past.name
        found = folder.lstat()
        assert stat.S_ISDIR(found.st_mode) and stat.S_IMODE(found.st_mode) == 0o700 and found.st_uid == os.geteuid()
        assert len(os.fsencode(folder / name)) < layer1.SOCKET_MOST
    finally:
        if folder is not None:
            shutil.rmtree(folder)


def test_under_a_tmpdir_as_long_as_macos_s_own_the_password_is_served_from_a_short_folder(made_long, tmp_path) -> None:
    """macOS's own TMPDIR puts the socket's path in the run's directory past the 103 bytes macOS binds, which nine
    tests met on macOS as the refusal (card F41): the play still reaches root by the password, asked over a socket in a
    folder of the run's own under /tmp, 0700 and this account's, which is gone with the socket once the child ends."""
    directory = rundir.made(made_long)
    assert directory is not None and len(str(directory.parent)) >= MACOS_TMPDIR
    name = f"{layer1.SOCKET_PREFIX}{'0' * 16}{layer1.SOCKET_SUFFIX}"
    assert len(os.fsencode(directory / name)) > layer1.SOCKET_MOST
    alpha = _asking(tmp_path / "machines")
    digest = alpha.home / "digest"
    play = _play(
        tmp_path / "play",
        {
            "name": "what the tasks are given",
            "ansible.builtin.copy": {"dest": str(digest), "content": "{{ common_user_password | hash('sha256') }}"},
            "no_log": True,
        },
    )
    seen: dict[str, list] = {}

    def started(child) -> None:
        seen["sockets"] = _sockets(made_long)
        found = [each.lstat() for each in _short_folders(made_long)]
        seen["folders"] = [(stat.S_IMODE(each.st_mode), each.st_uid) for each in found]

    ended = _run(made_long, alpha, play, become=Secret(PASSWORD), started=started)
    assert ended.status == 0, ended.said
    assert digest.read_text() == hashlib.sha256(PASSWORD.encode()).hexdigest()
    [asked] = seen["sockets"]
    assert asked.parent.parent == Path(rundir.FALLBACK) and len(os.fsencode(asked)) <= layer1.SOCKET_MOST
    assert seen["folders"] == [(0o700, os.geteuid())]
    assert _sockets(made_long) == [] and _short_folders(made_long) == []


@pytest.mark.parametrize("given", ["", "f24-line\nbreak", "f24-return\r", "f24\x00nul"])
def test_a_password_that_is_no_one_line_is_refused_before_anything_is_written_or_started(made, tmp_path, given) -> None:
    alpha = _asking(tmp_path / "machines")
    play = _play(tmp_path / "play", {"name": "ping", "ansible.builtin.ping": {}})
    with pytest.raises(layer1.Refused, match=r"^the become password is one line, not empty"):
        _run(made, alpha, play, become=Secret(given))
    assert _written(made) == [] and alpha.sudo_calls() == []
    assert made.redacted == ()


@pytest.mark.parametrize("given", ["f24-plain-text", b"f24-bytes", 7])
def test_a_become_password_that_is_no_secret_is_refused(made, tmp_path, given) -> None:
    alpha = _asking(tmp_path / "machines")
    play = _play(tmp_path / "play", {"name": "ping", "ansible.builtin.ping": {}})
    with pytest.raises(layer1.Refused, match=r"^the become password is a Secret"):
        _run(made, alpha, play, become=given)
    assert _written(made) == []


def test_with_no_password_the_inventory_and_the_environment_name_no_lookup(made, tmp_path) -> None:
    alpha = _filed(machine(tmp_path / "machines", "alpha"))
    host = layer1.host_variables(target(alpha), "alpha", layer1_host(alpha))
    assert not set(layer1.ASKED_BY) & set(host)
    assert layer1.ASKED not in json.dumps(host)
    config = tmp_path / "layer1.cfg"
    assert layer1.SECRETS_VARIABLE not in layer1.environment(dict(os.environ), config, 3)
    seen: dict[str, list[Path]] = {}
    play = _play(tmp_path / "play", {"name": "ping", "ansible.builtin.ping": {}})
    ended = _run(made, alpha, play, test_connection=layer1_host(alpha), started=lambda _: seen.update(s=_sockets(made)))
    assert ended.status == 0, ended.said
    assert seen["s"] == []
