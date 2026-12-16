"""The session notes `aw code` writes on a machine, and the helpers its editors' tasks run there, every command in them
saying aw: lib/claude_vm/engine/code.py's notes step and notes_text (card G19; §16.4).

test_session_notes.py's cases, moved here when K24 deleted that file: each of its sets of facts rendered by notes_text
alone as Ansible renders vm_session.md.j2, aw where no program is given (2.x's just went with K27); with the engine's
own list of the writes on this computer, every command line in them is the printer's, read back through the one check.
Each helper prints aw, given it or not, and never the value it is given: test_code_session.py's cases of the helpers,
moved here too. Without the
fake: the notes are on where today's window had them on.

On F30's stand-in machine, after `aw code` in Zed and in VS Code: no file in
code's directory there, and nothing its tasks' helpers print when run as the tasks run them, says `just` before a verb
of H2's table, but Zed's marker, which test_persisted_names.py holds; the notes name the VM as the fake lists it, 0600
in a directory 0700; and the live section the window's task wrote is kept by the next `aw code`.
"""

from __future__ import annotations

import ast
import json
import os
import pwd
import re
import select
import shlex
import shutil
import stat
import subprocess
import sys
import termios
import time
import types
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from harness import EDITOR_FILES_DIR as PLANNED_FD
from harness import (
    REPO,
    _at_a_pseudo_terminal,
    _failures,
    _lines,
    _run,
    editor_inputs,
)
from pki import proxmox_pki
from test_aw_code import Editors, _code, _folder, _opening, _plan, _ready, no_editor_but_the_test_s  # noqa: F401
from test_aw_create import Made, _making, _ok

from claude_vm.cli import parse, status_inputs
from claude_vm.editors import common
from claude_vm.editors import registry as editors_registry
from claude_vm.engine import code
from claude_vm.guest.signin import github as signin_github
from claude_vm.schema import printer
from claude_vm.schema.words import VERBS
from claude_vm.status import lines

AW = code.PRODUCT
# 2.x's variable the start helper read its program from, which no task sets now: whatever it says, the helper names aw.
PROGRAM_VARIABLE = "AGENT_WAREHOUSE_PROGRAM"
JUST = re.compile(rf"\bjust (?:{'|'.join(map(re.escape, sorted(VERBS)))})\b")
SPAN = re.compile(r"`(aw [^`\n]*)`")
WRITTEN = "## Written on your machine"
# The one form the notes give that the printer writes otherwise: its placeholder is <project> there.
FORM = f"{AW} code alpha --project <repo>"
# The commands the notes name, as who wrote them, not as a line to run.
NAMED = (f"{AW} code", f"{AW} deploy")
GIB = 1024**3


def _rendered(root: Path, given: dict) -> dict[str, str]:
    """Every variant of test_session_notes.py's, with given on top, rendered by Ansible as the code play rendered it."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        runs = {
            name: pool.submit(_render, root / re.sub(r"\W+", "-", name), {**over, **given})
            for name, over in VARIANTS.items()
        }
    return {name: run.result() for name, run in runs.items()}


def _aw(name: str, **given: object) -> str:
    return code.notes_text({**FACTS, **VARIANTS[name], **code.written_here(), "code_program": AW, **given})


# ---------------------------------------------------------------- without the fake ----


def test_the_notes_name_the_program_the_printer_names() -> None:
    assert code.PRODUCT == printer.PROGRAM


def test_each_of_today_s_sets_of_facts_renders_by_jinja2_alone_as_ansible_renders_it(tmp_path) -> None:
    for name, text in _rendered(tmp_path, {}).items():
        assert code.notes_text({**FACTS, **VARIANTS[name]}) == text, name


def test_with_the_engine_s_writes_the_notes_name_aw_whether_the_program_is_given_or_not(tmp_path) -> None:
    for name, text in _rendered(tmp_path, code.written_here()).items():
        assert _aw(name) == text and not JUST.search(text), name


@pytest.mark.parametrize("name", ["default", "on nuc", "zed, task", "zed, --editor zed", "switched off"])
def test_every_command_line_of_the_notes_is_the_printer_s_read_back_by_the_one_check(name) -> None:
    text = _aw(name)
    own = text[: text.index(WRITTEN)] + text[text.index("## When something is off") :]
    spans = SPAN.findall(own)
    assert spans and FORM.replace(" alpha", " alpha" + VARIANTS[name].get("code_editor_flag", "")) in spans
    host = " --host nuc" if name == "on nuc" else ""
    for span in spans:
        if span in NAMED or (span.startswith(f"{AW} code alpha") and span.endswith(" --project <repo>")):
            continue
        reading = parse.read(shlex.split(span)[1:])
        values = dict(reading.values)
        flag = str(values.pop("host", ""))
        assert printer.line(reading.verb, values, refused=False, host_flag=flag) == span, span
        if span.split()[1] not in ("status", "logs") and "alpha" in span.split():
            assert span.endswith(host) and (host or "--host" not in span), span
    for line in (
        f"| `{AW} code alpha{VARIANTS[name].get('code_editor_flag', '')}` | open this window again |",
        f"| `{AW} login alpha --only claude{host}` | sign Claude Code in |",
        f"| `{AW} deploy alpha --only configure{host}` | run the configuration again; `--tags <role>` for one part of"
        " it |",
        f"| `{AW} status` · `{AW} logs` | the fleet, and what it needs · the run logs |",
        f"| `{AW} destroy alpha{host}` | sign it out of everything, then delete it |",
        f"- **Private repositories missing?** `{AW} deploy alpha --tags github_projects{host}` on your machine.",
    ):
        assert line in text.splitlines(), line


def test_the_start_helper_names_aw_whether_its_task_sets_it_or_not(tmp_path) -> None:
    empty = tmp_path / "bin"
    empty.mkdir()
    said = "Claude Code is not installed on this VM yet: on your machine, {} deploy <vm> --only configure.\n"
    for given, program in (({PROGRAM_VARIABLE: AW}, AW), ({}, AW)):
        ran = subprocess.run(
            ["/bin/bash", str(code.FILES / code.START_HELPER)],
            cwd=tmp_path,
            env={"PATH": str(empty), "HOME": str(tmp_path), **given},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert (ran.returncode, ran.stdout) == (0, said.format(program)), ran


@pytest.mark.parametrize(
    "planted", [f"{AW}; touch planted", f"\x1b[2J{AW}", f"{AW}\x1b]0;x\x07", f" {AW}", f"{AW} ", "AW", "aws"]
)
def test_the_start_helper_names_aw_for_any_value_of_its_variable(tmp_path, planted) -> None:
    """The line is a command the person runs on their own machine: a value the VM's environment holds, a `;` or an
    escape sequence in it, is never printed there (review 125, finding 1)."""
    empty = tmp_path / "bin"
    empty.mkdir()
    ran = subprocess.run(
        ["/bin/bash", str(code.FILES / code.START_HELPER)],
        cwd=tmp_path,
        env={"PATH": str(empty), "HOME": str(tmp_path), PROGRAM_VARIABLE: planted},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    said = f"Claude Code is not installed on this VM yet: on your machine, {AW} deploy <vm> --only configure.\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, said, ""), ran


@pytest.mark.parametrize("program", [AW, None])
def test_the_claude_terminal_s_github_line_names_the_program_given_before_session(tmp_path, program) -> None:
    # The new engine's task gives the host's flag after the program, and starts the flow only on aw code's fresh go.
    given = {"program": program, "go": "fresh"} if program else {}
    argv, env = _terminal(tmp_path, status_rc=0, gh_status_rc=1, gh_login_rc=1, **given)
    # Run in tmp_path, the folder whose conversation _terminal files, so that the script continues it.
    ran = subprocess.run(argv, env=env, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60)
    said = "Not signed in to GitHub. From your machine: {} login alpha --only github\n"
    assert ran.returncode == 0 and said.format(AW) in ran.stdout, ran
    assert _lines(tmp_path / "claude.log")[-1].strip() == "claude --continue"
    assert not JUST.search(ran.stdout + ran.stderr)


@pytest.mark.parametrize(("name", "host"), [("default", ""), ("on nuc", " --host nuc")])
def test_the_notes_python_names_the_program_the_notes_say_wrote_them(tmp_path, name, host) -> None:
    refused = '{"hosts":{"github.com":[{"active":true,"login":"octocat","state":"failure"}]}}'
    for case, answers in (("out", SIGNED_OUT), ("refused", {**SIGNED_OUT, "gh": refused})):
        (tmp_path / case).mkdir()
        result, _, after, _, _ = _helper(tmp_path / case, answers=answers, text=_aw(name))
        live = _live(after)
        assert result.returncode == 0 and not JUST.search(live), live
        if case == "out":
            assert f"| Claude Code | not signed in: {AW} login alpha --only claude{host} on your machine |" in live
            assert f"| GitHub (`gh`) | not signed in: {AW} login alpha --only github{host} on your machine |" in live
            assert f"| Tailscale | NeedsLogin: {AW} login alpha --only tailscale{host} signs it in |" in live
        else:
            assert f"`octocat`, but its token is refused: {AW} login alpha --only github{host} |" in live


@pytest.mark.parametrize("word", ["rmrf", "aws"])
def test_the_notes_python_names_aw_where_the_notes_say_another_word_wrote_them(tmp_path, word) -> None:
    """The notes are the VM's own file: a header naming another program than aw or 2.x's just makes no row name it
    (review 125)."""
    text = _aw("default").replace(f"written by `{AW} code`", f"written by `{word} code`", 1)
    assert f"written by `{word} code`" in text
    result, _, after, _, _ = _helper(tmp_path, answers=SIGNED_OUT, text=text)
    live = _live(after)
    assert result.returncode == 0 and word not in live, live
    assert f"| Claude Code | not signed in: {AW} login alpha --only claude on your machine |" in live
    assert f"| GitHub (`gh`) | not signed in: {AW} login alpha --only github on your machine |" in live


def test_the_notes_are_on_with_the_claude_terminal_or_in_an_editor_whose_window_runs_no_task_and_off_by_setting():
    for key, values, on in (
        ("zed", {}, True),
        ("zed", {"editor_claude_terminal": False}, True),
        ("zed", {"editor_session_notes": False}, False),
        ("vscode", {"editor_claude_terminal": False}, False),
    ):
        opening = _opening(code.Asked("delta", editor=key), {"folder": ["dir"]}, **values)
        opening.key, opening.editor = key, code.EDITORS[key]
        settled = _folder(opening)
        assert settled["notes"] is on and (settled["writes"] or not on), (key, values)
    assert settled["notes_file"] == "/home/dev/projects/.agent-warehouse/session/delta-session.md"
    assert settled["notes_dir"] == "/home/dev/projects/.agent-warehouse/session"


# ---------------------------------------------------------------- on F30's stand-in machine ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture
def made(home, tmp_path, pki) -> Iterator[Made]:
    # aw init per test, no worker_fleet (card A49): one test makes a fleet here; a worker's template is an init too
    yield from _making(home, tmp_path, pki, True, None)


def _stand_ins(folder: Path) -> Path:
    """claude absent, and the notes' tools answering as on a VM signed in nowhere, alone on PATH."""
    folder.mkdir()
    (folder / "python3").symlink_to(sys.executable)
    (folder / "sleep").symlink_to("/bin/sleep")
    for name, answer in SIGNED_OUT.items():
        if name != "claude":
            (folder / name).write_text(f"#!/bin/sh\nprintf '%s\\n' '{answer}'\n")
            (folder / name).chmod(0o755)
    return folder


def _json(path: Path) -> dict | list:
    return json.loads("\n".join(line for line in path.read_text().splitlines() if not line.startswith("//")))


def _task(task: dict, cwd: Path, path: Path) -> str:
    """A task's helper run as its task runs it, its environment too, but in a shell that reads no profile: what it
    printed and said."""
    args = task["args"]
    words = args[1:] if args[:1] == ["-l"] else args
    env = {"PATH": str(path), "HOME": str(cwd), **task.get("env", {})}
    ran = subprocess.run(
        ["/bin/bash", *words], cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=60
    )
    assert ran.returncode == 0, ran
    return ran.stdout + ran.stderr


def test_nothing_aw_code_writes_on_the_machine_nor_its_helpers_print_says_just_and_the_notes_are_the_fake_s(
    made, tmp_path
) -> None:
    machine = _ready(made)
    root = machine.home / "projects"
    ours = root / ".agent-warehouse"
    path = _stand_ins(tmp_path / "tools")
    _ok(_code(made, Editors(tmp_path / "zed", extension=True), "delta", "--editor", "zed"))
    [task] = _json(ours / ".zed" / "tasks.json")
    assert task["label"] == f"Claude ({AW} code)" and "env" not in task
    assert task["args"] == [str(ours / common.HELPERS / code.START_HELPER)]
    printed = [_task(task, root, path)]
    _ok(_code(made, Editors(tmp_path / "vscode", extension=True), "delta", "--editor", "vscode"))
    [workspace] = ours.rglob("*.code-workspace")
    tasks = {each["label"]: each for each in _json(workspace)["tasks"]["tasks"]}
    assert tasks["Claude"]["args"][-3:] == [AW, "", ""]
    printed += [_task(tasks[label], root, path) for label in ("Claude", "Session notes")]
    assert f"run {AW} deploy delta --only configure" in printed[1], printed
    notes = ours / "session" / "delta-session.md"
    live = _live(notes.read_bytes())
    assert f"not signed in: {AW} login delta --only github on your machine" in live
    files = sorted(each for each in ours.rglob("*") if each.is_file())
    assert {notes, ours / ".zed" / "tasks.json", workspace} <= set(files)
    for each in files:
        text = "\n".join(line for line in each.read_text().splitlines() if line != common.MARKER)
        assert not JUST.search(text), (each, JUST.search(text))
    for text in printed:
        assert not JUST.search(text), text
    # The notes: the fake's VM, as it lists it, the live section the task wrote kept by the next run.
    _ok(_code(made, Editors(tmp_path / "again", extension=True), "delta", "--editor", "vscode"))
    text = notes.read_text()
    assert _live(notes.read_bytes()) == live and text.count(START) == 1 and text.count(END) == 1
    [listed] = [entry for entry in made.listed().values() if entry.get("name") == "delta"]
    assert f"VM {listed['vmid']} on Proxmox node **{listed['node']}** · written by `{AW} code`" in text
    memory, disk = (f"{round(listed[key] / GIB, 1):g}" for key in ("maxmem", "maxdisk"))
    assert f"| Machine | {listed['maxcpu']} cores · {memory} GiB memory · {disk} GiB disk |" in text
    assert f"| LAN address | `{machine.address}` (DHCP" in text
    assert stat.S_IMODE(notes.stat().st_mode) == 0o600 and stat.S_IMODE(notes.parent.stat().st_mode) == 0o700


# ------------------------------------------------------------- test_session_notes.py's cases, moved here ----
TEMPLATE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "vm_session.md.j2"
# What the project writes on this machine outside the checkout, as aw code hands it to the notes: the engine's one list.
WRITES = code.written_here()
START, END = "<!-- agent-warehouse:live -->", "<!-- /agent-warehouse:live -->"
LIVE = f"{START}\n## Signed in\n\n| | as of 14:02 on 12 Oct |\n|---|---|\n| Claude Code | `dev@example.com` |\n{END}"
VM = {
    "name": "alpha",
    "vmid": 101,
    "node": "pve",
    "status": "running",
    "maxcpu": 2,
    "maxmem": 4 * 1024**3,
    "maxdisk": 32 * 1024**3,
    "address": "192.0.2.51",
}
FACTS = {
    "claude_vm_names": ["alpha"],
    "claude_vm_addressed": [VM],
    "vm_user": "dev",
    "code_root": "/home/dev/projects",
    "code_target": "/home/dev/projects",
    "code_notes_dir": "/home/dev/projects/.agent-warehouse/session",
    "code_remote_control_unit": "claude-remote-control",
    "code_notes_live": "",
    **WRITES,
}
SECTIONS = [
    "# alpha",
    START,
    "## At a glance",
    "## Reach this VM",
    "## Start here",
    "## From your machine",
    "## Written on your machine",
    "## When something is off",
    "## About this file",
]


def _render(root: Path, overrides: dict) -> str:
    """The notes as code.yml's "Write the session notes on the VM" writes them, with FACTS and overrides."""
    root.mkdir(parents=True)
    out = root / "notes.md"
    playbook = root / "render.yml"
    playbook.write_text(
        json.dumps(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "ansible.builtin.copy": {
                                "dest": str(out),
                                "content": "{{ lookup('ansible.builtin.template', '" + str(TEMPLATE) + "') }}",
                            }
                        }
                    ],
                }
            ]
        )
    )
    local = {"localhost": {"ansible_connection": "local", "ansible_python_interpreter": sys.executable}}
    report = _run(root, playbook, local, "-e", json.dumps({**FACTS, **overrides}), timeout=120)
    assert report["rc"] == 0, (_failures(report), report["stderr"][-2000:])
    return out.read_text()


def _outside(text: str) -> str:
    return text[: text.index(START)] + text[text.index(END) + len(END) :]


# An editor whose window runs no task, and lists its Claude task (Zed), as code.yml says it.
LISTED = {
    "code_editor": "zed",
    "code_editor_family": "zed",
    "code_editor_name": "Zed",
    "code_editor_tasks": False,
    "code_editor_claude": "listed",
}
# Every set of facts a test renders the notes with, by name: each rendered once, for the module (notes).
VARIANTS = {
    "default": {},
    # What the window wrote in the live section, carried over.
    "live": {"code_notes_live": LIVE},
    # VS Code's notes, the editor said rather than left to the template's default.
    "vscode said": {"code_editor_name": "VS Code", "code_editor_tasks": True, "code_editor_claude": "started"},
    # Zed's Claude task: written, the window of another folder, not written, unset.
    "zed, task": {**LISTED, "code_claude_task_there": True},
    "zed, task, one project": {**LISTED, "code_claude_task_there": True, "code_target": "/home/dev/projects/repo"},
    "zed, no task": {**LISTED, "code_claude_task_there": False},
    "zed, task unset": LISTED,
    # A run whose --editor is not the setting's editor (code.yml's code_editor_flag).
    "zed, --editor zed": {**LISTED, "code_claude_task_there": True, "code_editor_flag": " --editor zed"},
    "vscode, --editor vscode": {
        "code_editor": "vscode",
        "code_editor_family": "vscode",
        "code_editor_flag": " --editor vscode",
    },
    # A VM on another of more than one host: claude_host_flag, which code.yml's code_editor_flag ends with too.
    "on nuc": {"claude_host_flag": " --host nuc", "claude_ssh_origin": "nuc", "code_editor_flag": " --host nuc"},
    "switched off": {"tailscale_enabled": False, "claude_code_remote_control": False, "github_auth": False},
    "no sizes": {"claude_vm_addressed": [{key: value for key, value in VM.items() if not key.startswith("max")}]},
    # A window of one repository.
    "one project": {"code_target": "/home/dev/projects/discord-music-bot"},
}


@pytest.fixture(scope="module")
def notes(tmp_path_factory) -> dict[str, str]:
    """Every variant's notes, side by side: each is a playbook run of its own, about two seconds long."""
    root = tmp_path_factory.mktemp("notes")
    with ThreadPoolExecutor(max_workers=8) as pool:
        runs = {name: pool.submit(_render, root / re.sub(r"\W+", "-", name), given) for name, given in VARIANTS.items()}
    return {name: run.result() for name, run in runs.items()}


def test_a_machine_s_notes_say_nothing_only_a_vm_has_and_name_the_deploy_that_adopts_it_again() -> None:
    # Card J12, review 505's medium 3 and low 1: a listed machine has no VM ID, node, console, Docker group or destroy,
    # and its new host key is the vault's, filed by the deploy that adopts it again, never by ssh-keygen -R (J8's).
    machine = {"name": "alpha", "node": "", "address": "192.0.2.60", "machine": True}
    text, vm = _aw("default", claude_vm_addressed=[machine]), _aw("default")
    assert text.startswith("# alpha\n\nA machine machines.yml lists · written by `aw code` on your machine")
    assert "\n## Reach this machine\n" in text and "\n## Reach this VM\n" in vm
    for only_a_vm in (
        "Proxmox node",
        "Proxmox's console",
        "docker ps",
        "aw destroy alpha",
        "ssh-keygen",
        "DHCP",
        "ssh dev@",
    ):
        assert only_a_vm not in text and only_a_vm in vm, only_a_vm
    assert (
        '- **"REMOTE HOST IDENTIFICATION HAS CHANGED"** after the machine was installed again: `aw deploy alpha` on'
        " your machine adopts it again and files its new key.\n"
    ) in text


def test_the_sections_in_order_with_the_placeholder_until_the_window_has_opened(notes):
    text = notes["default"]
    at = [text.index(section) for section in SECTIONS]
    assert at == sorted(at), at
    live = text[text.index(START) : text.index(END) + len(END)]
    placeholder = 'Opening the window fills this in; "Tasks: Run Task", **Session notes** refreshes it.'
    assert live == f"{START}\n## Signed in\n\n{placeholder}\n{END}"
    assert text.startswith("# alpha\n\nVM 101 on Proxmox node **pve** · written by `aw code` on your machine")


LISTED_TASK = (
    "- In the window of `aw code alpha`, the task **Claude (aw code)** runs Claude Code in a terminal of Zed's,"
    " which is this VM's: it picks the folder's conversation up, or starts a fresh one where a `claude` already has it"
    " open; `/clear` starts afresh. In any other window, run `claude` in its terminal. How to start the task:"
    " `docs/guides/zed.md` in the project."
)


def test_in_an_editor_whose_window_runs_no_task_the_notes_say_what_to_do_instead(notes):
    # Zed runs nothing as its window opens: no Claude terminal below, no Session notes task to refresh the live
    # section or to run by hand, and none of VS Code's own fixes.
    zed = notes["zed, no task"]
    live = zed[zed.index(START) : zed.index(END) + len(END)]
    placeholder = "Zed does not fill this in: `aw status alpha` on your machine says what is signed in."
    assert live == f"{START}\n## Signed in\n\n{placeholder}\n{END}"
    assert "| Zed | `aw code alpha`, or one repository: `aw code alpha --project <repo>` |" in zed
    assert "- Run `claude` in Zed's terminal, which is this VM's:" in zed
    for vs_code in ("Tasks:", "VS Code", "The terminal below", "Restricted Mode", "Session notes**"):
        assert vs_code not in zed, vs_code
    # VS Code's notes, as before, whether the editor is said or left to the template's default.
    assert notes["vscode said"] == notes["default"]


def test_the_notes_say_a_listed_claude_task_only_where_aw_code_wrote_it(notes):
    # There - written, aw code's directory inside the projects directory, and over no tasks file of someone else's
    # - the task is named by its label, with the editor's guide for how to start it and no key; every window of the
    # VM opens these notes, so they say which window lists it, and nothing of one window's.
    written = notes["zed, task"]
    assert LISTED_TASK in written
    assert "Run `claude` in Zed's terminal" not in written
    assert notes["zed, task, one project"] == written
    # Not there - the directory outside the projects directory, the terminal's switch off, a path the task could
    # not be handed, a tasks file of someone else's - no word of a task.
    for name in ("zed, no task", "zed, task unset"):
        start_here = notes[name].split("## Start here", 1)[1].split("##", 1)[0]
        assert "task" not in start_here and "Run `claude` in Zed's terminal" in start_here, name
    # No key of the project's, and nothing of Zed's own words in the template: the editor's name and guide come in.
    assert "ctrl-" not in written and "cmd-" not in written
    assert not re.search(r"\bzed\b", TEMPLATE.read_text(), re.I)


# A bare aw code opens the editor setting's editor: where --editor chose another, code.yml's code_editor_flag puts
# it on every aw code line of the notes, so they open this run's window again.
RUNS = {
    "no --editor": ("default", "aw code alpha", "trusting the window of `aw code alpha` once"),
    "the setting vscode, --editor zed": (
        "zed, --editor zed",
        "aw code alpha --editor zed",
        "- In the window of `aw code alpha --editor zed`, the task **Claude (aw code)**",
    ),
    "the setting zed, --editor vscode": (
        "vscode, --editor vscode",
        "aw code alpha --editor vscode",
        "trusting the window of `aw code alpha --editor vscode` once",
    ),
}


@pytest.mark.parametrize("run", RUNS)
def test_the_notes_aw_code_lines_open_the_window_of_the_run_s_editor(notes, run):
    variant, line, also = RUNS[run]
    text = notes[variant]
    assert f"`{line}`, or one repository: `{line} --project <repo>` |" in text, text
    assert f"| `{line}` | open this window again |" in text, text
    assert also in text, text
    if line != "aw code alpha":
        assert "`aw code alpha`" not in text, text


def test_with_more_than_one_host_the_notes_name_the_vms_host_on_every_aw_line(notes):
    text = notes["on nuc"]
    assert text.startswith("# alpha\n\nVM 101 on Proxmox host **nuc**, node **pve** · written by `aw code`")
    # The marker the window's notes task reads, so the rows it writes name the host too (session_notes.py).
    assert "\n<!-- agent-warehouse:on --host nuc -->\n" in text
    lines = re.findall(r"`(aw (?:code|login|deploy|destroy) alpha[^`]*)`", text)
    assert lines and all(line.endswith(" --host nuc") or " --host nuc " in line for line in lines), lines
    # With one host, no line names one, nor the marker: the vault's row alone says the option, in its words.
    assert "agent-warehouse:on" not in notes["default"]
    assert [line for line in re.findall(r"`(aw [^`]*)`", notes["default"]) if "--host" in line] == []


def test_what_the_window_wrote_is_carried_over_as_it_is(notes):
    text = notes["live"]
    assert LIVE in text and text.count(START) == 1
    # Nothing outside it depends on when it was written: an unchanged VM, an unchanged file.
    assert _outside(text) == _outside(notes["default"])


def test_the_vm_s_facts_and_the_commands_with_its_name(notes):
    text = notes["default"]
    assert "| Machine | 2 cores · 4 GiB memory · 32 GiB disk |" in text
    assert "| LAN address | `192.0.2.51` (DHCP, as the guest agent reported it) |" in text
    for command in (
        "`ssh alpha`",
        "`ssh dev@192.0.2.51`",
        "`aw code alpha`",
        "`aw login alpha --only claude`",
        "`aw login alpha --only github`",
        "`aw login alpha --only tailscale`",
        "`aw destroy alpha`",
        "`ssh-keygen -R 192.0.2.51 -f ~/.ssh/agent-warehouse.known_hosts`",
        "`systemctl status claude-remote-control`",
    ):
        assert command in text, command
    # The way in over Tailscale is the VM's to know: a pointer here, the command in the live section.
    assert "| SSH, over Tailscale | the command in the Tailscale row of **Signed in**" in text
    assert ".ts.net" not in _outside(text)


def test_switched_off_parts_are_left_out(notes):
    text = notes["switched off"]
    assert "Tailscale" not in _outside(text)
    assert "Remote Control" not in text and "claude-remote-control" not in text
    assert "--only github" not in text


def test_a_listing_without_the_vm_s_sizes_leaves_the_machine_row_out(notes):
    text = notes["no sizes"]
    assert "| Machine |" not in text and "| User | `dev` · projects in `/home/dev/projects` |" in text


def test_every_window_of_the_vm_writes_the_same_notes(notes):
    # One file per VM, opened by each of its windows: nothing of one window's in it.
    assert notes["one project"] == notes["default"]


@pytest.mark.parametrize("marker", ["${", "{{", "{%", "gho_", "ghp_", "tskey-", "sk-ant-"])
def test_nothing_a_template_or_a_secret_would_leave(notes, marker):
    assert marker not in notes["live"]


def test_no_time_is_written_outside_the_live_section():
    # Only the window's task writes "as of": the template itself names no clock.
    source = TEMPLATE.read_text()
    assert not re.search(r"now\(|strftime|ansible_date_time|lookup\('pipe'", source)


def _written(text: str) -> list[str]:
    """The rows of the notes' Written on your machine table, its head left out."""
    section = text.split("## Written on your machine", 1)[1].split("\n## ", 1)[0]
    return [line for line in section.splitlines() if line.startswith("| ")][1:]


def test_the_notes_list_every_write_on_this_machine(notes):
    # One row per built row of the engine's list (engine/controller_writes.py), in its order, each with what writes it
    # and what takes it out, then a line for each of what the tools keep for themselves.
    rows = _written(notes["default"])
    for row, entry in zip(rows, WRITES["code_controller_writes"], strict=True):
        cells = (entry[key] for key in ("path", "what", "writer", "when", "removed_by"))
        assert row == "| " + " | ".join(cells) + " |"
    for line in WRITES["code_controller_also"]:
        assert f"\n- {line}\n" in notes["default"]


def test_another_editor_s_notes_leave_out_a_row_of_vs_code_s(notes):
    # VS Code's extension is installed only for VS Code's windows: Zed's notes have every other row.
    vscode = {row.split(" | ")[0] for row in _written(notes["default"])}
    zed = {row.split(" | ")[0] for row in _written(notes["zed, no task"])}
    assert vscode - zed == {"| VS Code's Remote - SSH extension, in `~/.vscode/extensions/`"}
    assert zed < vscode


def test_the_extension_s_row_goes_by_the_editor_s_family_as_aw_code_installs_it() -> None:
    # aw code installs the extension for an editor of VS Code's family (engine/code.py's SETTINGS_FAMILY), whatever its
    # key: the notes list the write for such an editor, and leave it out for one of another family named vscode.
    extension = "| VS Code's Remote - SSH extension, in `~/.vscode/extensions/`"
    of = {"code_editor_name": "VS Code Insiders", "code_editor_tasks": True, "code_editor_claude": "started"}
    insiders = _written(_aw("default", **of, code_editor="insiders", code_editor_family="vscode"))
    assert any(row.startswith(extension) for row in insiders)
    other = _written(_aw("default", **of, code_editor="vscode", code_editor_family="zed"))
    assert not any(row.startswith(extension) for row in other)
    assert code.SETTINGS_FAMILY == "vscode"
    # The engine hands the notes the editor's family, as the window it plans is of (test_aw_code.py's _plan, VS Code's).
    assert _plan()[1]["code_editor_family"] == "vscode"


# ------------------------------------------------- test_code_session.py's cases of the helpers, moved here ----


# The helpers aw code copies to the VM unchanged, which the workspace's tasks run there by path.
HELPERS = REPO / "playbooks" / "files"


TERMINAL = HELPERS / "claude-terminal.sh"


NOTES_HELPER = HELPERS / "session-notes.sh"


NOTES_PYTHON = HELPERS / "session_notes.py"


NOT_INSTALLED = "Claude Code is not installed here yet."


WATCHED = "Signed in; Remote Control starts by itself."


UNWATCHED = "Signed in; start Remote Control from your machine."


SIGNING_IN = "Signing in to Claude first. Your browser opens the sign-in page; if it shows a code, paste it here."


NOT_SIGNED_IN = 'Not signed in to Claude. To try again, reload the window or run "Tasks: Run Task", Claude.'


GITHUB_SIGNED_IN = "Signed in to GitHub; run aw deploy --only configure to clone the private repositories."


GITHUB_SIGNING_IN = (
    "Signing in to GitHub next, so that git push and gh work here; Ctrl-C skips this. "
    "Your browser opens github.com/login/device; enter the code below there."
)


GITHUB_STATUS = "gh auth status --hostname github.com --json hosts"


GITHUB_LOGIN = "gh auth login -h github.com -p https -w -s workflow --skip-ssh-key"


GITHUB_LOGIN_OWN = "gh auth login -h github.com -p https -w --skip-ssh-key"


GITHUB_PAGE = "browser https://github.com/login/device"


GITHUB_FAILED = "Not signed in to GitHub. From your machine: aw login alpha --only github"


# What the terminal says where aw code's go is past its fifteen minutes, or not there (card K14b).
GITHUB_STALE = (
    "Not signed in to GitHub, and no sign-in starts here but in the 15 minutes after aw code opens this window, which"
    " counts it against the ten GitHub keeps. From your machine: aw login alpha --only github --host nuc"
)


# head, where another window's flow mark is made as the terminal reads its go, between its look and its take.
RACING = """#!/bin/sh
case "$*" in *github-go*) [ -e "$GH_RACE" ] || echo another > "$GH_RACE";; esac
exec {head} "$@"
"""


# What it says where another window's flow on the VM is under way (review 412b).
GITHUB_UNDER_WAY = (
    "Not signed in to GitHub, and a GitHub sign-in is under way in another window of this VM, so none starts here."
    " From your machine: aw login alpha --only github --host nuc"
)


# What aw code hands the terminal where it held the device flow back at GitHub's ten (card K14b).
GITHUB_HELD = (
    "Not signed in to GitHub. A sign-in here would be GitHub CLI sign-in 11 of the ten GitHub keeps, by this fleet's"
    " count, and GitHub documents that it revokes the oldest when an eleventh is made, so none is started here. From"
    " your machine, aw login alpha --only github --host nuc counts them again and asks first."
)


# What aw code hands the terminal under the GitHub App opt-in where gh is not signed in (card L29e).
GITHUB_MINT = code.GITHUB_MINT.format(mint=lines.MINT)


GITHUB_CODE = "FAKE-C0DE"


GITHUB_EXPIRED = "failed to authenticate via web browser: This 'device_code' has expired. (expired_token)"


# --continue as Claude Code 2.1 answers it in a folder with nothing to continue,
# with CONTINUE_RC: at once, or with CONTINUE_SLEEP after a session of that long.
STAND_IN = """#!/bin/sh
echo "claude $*" >> "$CLAUDE_LOG"
case "$1 $2" in
  "auth status") exit "$STATUS_RC";;
  "auth login") exit "$LOGIN_RC";;
  "--continue "*)
    [ -n "$CONTINUE_RC" ] || exit 0
    [ -z "$CONTINUE_SLEEP" ] || /bin/sleep "$CONTINUE_SLEEP"
    echo "No conversation found to continue"
    exit "$CONTINUE_RC";;
  "--resume "*)
    [ -n "$RESUME_RC" ] || exit 0
    echo "No conversation found with session ID: $2"
    exit "$RESUME_RC";;
esac
exit 0
"""


# The device flow as gh prints it with no terminal: a clipboard warning on
# stderr, the code and the page on stdout, then the outcome - or, with
# GH_LOGIN_RC=wait, a minute's wait for an approval that never comes, in one
# process as gh's is: a shell looping over sleep can outlive a Ctrl-C that
# lands between its fork and the exec.
# The status, asked as JSON for github.com, answers as gh 2.81.0 writes it (experiment X78): the active account's
# entry from GH_STATUS_RC (0 its check passed, 1 its token refused, 2 no login at all), then a second account's,
# inactive, from GH_STATUS_ANY_RC, each exit 0. Asked any other way it answers as gh's text does, for every host and
# account it holds, with most of an installation's token on its Token line, from GH_STATUS_ANY_RC.
GH_STAND_IN = """#!/bin/sh
echo "gh $*" >> "$CLAUDE_LOG"
case "$1 $2" in
  "auth status")
    [ -z "$GH_AGES" ] || touch -t 200001010000 -- "$GH_AGES"
    [ -z "$GH_GONE" ] || rm -f -- "$GH_GONE"
    if [ "$*" != "auth status --hostname github.com --json hosts" ]; then
      echo "  - Token: ghs_424242_eyJh.eyJ_first-0.sig"
      exit "$GH_STATUS_ANY_RC"
    fi
    refused='"state":"error","error":"HTTP 401: Bad credentials (https://api.github.com/)"'
    [ "$GH_STATUS_RC" != 2 ] || { echo '{"hosts":{}}'; exit 0; }
    active='"state":"success"' second='"state":"success"'
    [ "$GH_STATUS_RC" = 0 ] || active=$refused
    [ "$GH_STATUS_ANY_RC" = 0 ] || second=$refused
    printf '{"hosts":{"github.com":[{%s,"active":true,"host":"github.com","login":"octo"},' "$active"
    printf '{%s,"active":false,"host":"github.com","login":"old"}]}}\\n' "$second"
    exit 0;;
  "auth login")
    t=$(date -r "${GH_AGES%/*}/github-flow" +%s 2>/dev/null) || t=0
    [ -z "$GH_AGES" ] || [ -e "$GH_AGES" ] || [ $(($(date +%s) - t)) -ge 60 ] ||
      echo "flow marked" >> "$CLAUDE_LOG"
    [ -z "$GH_SWAP" ] || { rm -f -- "$GH_SWAP"; echo another > "$GH_SWAP"; }
    echo "! Failed to copy one-time code to clipboard" >&2
    echo "! First copy your one-time code: FAKE-C0DE"
    echo "Open this URL to continue in your web browser: https://github.com/login/device"
    if [ "$GH_LOGIN_RC" = 0 ]; then echo "Logged in as octo"; exit 0; fi
    if [ "$GH_LOGIN_RC" = wait ]; then exec /bin/sleep 60; fi
    echo "failed to authenticate via web browser: This 'device_code' has expired. (expired_token)"
    exit 1;;
esac
exit 0
"""


BROWSER_STAND_IN = """#!/bin/sh
echo "browser $*" >> "$CLAUDE_LOG"
"""


def _script() -> str:
    return TERMINAL.read_text()


def _terminal(
    tmp_path: Path,
    *,
    installed=True,
    status_rc=1,
    login_rc=0,
    watched=False,
    signed_in=(WATCHED, UNWATCHED),
    gh_installed=True,
    gh_status_rc=0,
    gh_status_any_rc=None,
    gh_login_rc=0,
    github_signed_in=GITHUB_SIGNED_IN,
    continue_rc=None,
    continue_sleep=None,
    session="",
    resume_rc=None,
    scopes="workflow",
    protocol="https",
    earlier=True,
    program="",
    host="",
    go=None,
    ages=False,
    gone=False,
    flow_linked=False,
    flowing=None,
    swap=False,
    race=False,
) -> tuple[list[str], dict]:
    """The script's command line and environment, with the stand-ins in place: run in tmp_path, with a Claude Code
    config of the test's own that holds a conversation of that folder unless earlier is false. The script runs from a
    helpers folder of the test's own, where go ("fresh", or "old": past its fifteen minutes) puts aw code's go beside
    it, which ages makes gh's status read age past them and gone remove, and flow_linked makes its flow mark a link to
    a file, flowing ("fresh" or "old") another window's, swap another's during the flow, race another's as the go is
    read; program and host, the new engine's two words before --session, where program is given."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text, there in (
        ("claude", STAND_IN, installed),
        ("gh", GH_STAND_IN, gh_installed),
        ("browser", BROWSER_STAND_IN, True),
    ):
        if there:
            stand_in = bin_dir / name
            stand_in.write_text(text)
            stand_in.chmod(0o755)
    # The tools the script names a folder's conversations with and reads, links and removes the go and the flow mark
    # with, the system's: nothing else of it is on PATH.
    for tool in ("tr", "wc", "find", "dirname", "rm", "touch", "ln", "head", "date", "mv"):
        (bin_dir / tool).symlink_to(shutil.which(tool, path="/usr/bin:/bin"))
    if race:
        (bin_dir / "head").unlink()
        (bin_dir / "head").write_text(RACING.format(head=shutil.which("head", path="/usr/bin:/bin")))
        (bin_dir / "head").chmod(0o755)
    # Where the claude_code role's path unit is on a VM that has one.
    watch = tmp_path / "claude-remote-control.path"
    if watched:
        watch.write_text("[Path]\n")
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    shutil.copy(TERMINAL, helpers / TERMINAL.name)
    if go is not None:
        (helpers / "github-go").write_text("0" * 16 + "\n")
        if go == "old":
            past = time.time() - 16 * 60
            os.utime(helpers / "github-go", (past, past))
    if flowing is not None:
        (helpers / "github-flow").write_text("another\n")
        if flowing == "old":
            past = time.time() - signin_github.WAIT - 60
            os.utime(helpers / "github-flow", (past, past))
    if flow_linked:
        (tmp_path / "elsewhere").write_text("")
        (helpers / "github-flow").symlink_to(tmp_path / "elsewhere")
    argv = ["/bin/bash", str(helpers / TERMINAL.name), NOT_INSTALLED, *signed_in, str(watch), github_signed_in]
    env = {
        "PATH": str(bin_dir),
        "BROWSER": str(bin_dir / "browser"),
        "CLAUDE_LOG": str(tmp_path / "claude.log"),
        "STATUS_RC": str(status_rc),
        "LOGIN_RC": str(login_rc),
        "GH_STATUS_RC": str(gh_status_rc),
        "GH_STATUS_ANY_RC": str(gh_status_rc if gh_status_any_rc is None else gh_status_any_rc),
        "GH_LOGIN_RC": str(gh_login_rc),
        "CONTINUE_RC": "" if continue_rc is None else str(continue_rc),
        "CONTINUE_SLEEP": "" if continue_sleep is None else str(continue_sleep),
        "RESUME_RC": "" if resume_rc is None else str(resume_rc),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
        "GH_AGES": str(helpers / "github-go") if ages else "",
        "GH_GONE": str(helpers / "github-go") if gone else "",
        "GH_SWAP": str(helpers / "github-flow") if swap else "",
        "GH_RACE": str(helpers / "github-flow") if race else "",
    }
    if earlier:
        _conversation(tmp_path / "config", tmp_path)
    # Then the session notes' four, off here, and --session, last as the task passes them.
    engine = [program, host] if program else []
    return [*argv, protocol, scopes, "alpha", "", "", "claude-remote-control", "UTC", *engine, session], env


def _asked(tmp_path: Path) -> list[str]:
    log = tmp_path / "claude.log"
    return [line.strip() for line in log.read_text().splitlines()] if log.exists() else []


def _conversation(config: Path, folder: Path) -> None:
    """A conversation of folder's, filed as Claude Code files it: under its path, every other character a dash."""
    name = re.sub(r"[^A-Za-z0-9]", "-", str(folder.resolve()))
    (config / "projects" / name).mkdir(parents=True)
    (config / "projects" / name / f"{SESSION_ID}.jsonl").write_text("{}\n")


def _run_terminal(tmp_path: Path, folder: str = "", **case):
    argv, env = _terminal(tmp_path, **case)
    (tmp_path / folder).mkdir(exist_ok=True)
    result = subprocess.run(
        argv, env=env, cwd=tmp_path / folder, capture_output=True, text=True, check=False, timeout=30
    )
    return result, _asked(tmp_path)


def _session(sid: int) -> str:
    """Each process left in a session, with its group, its terminal's foreground group and its signal masks.

    What a hang leaves running, from /proc (Linux): the evidence for why a Ctrl-C ended nothing.
    """
    lines = []
    for status in sorted(Path("/proc").glob("[0-9]*/status")):
        try:
            stat_text = (status.parent / "stat").read_text()
            # state ppid pgrp session tty_nr tpgid, after the parenthesised command name
            state, ppid, pgrp, session, _, tpgid = stat_text[stat_text.rindex(")") + 2 :].split()[:6]
            if int(session) != sid:
                continue
            fields = dict(line.split(":\t", 1) for line in status.read_text().splitlines() if ":\t" in line)
            command = (status.parent / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except (OSError, ValueError):
            continue
        masks = " ".join(f"{name} {fields.get(name, '?').strip()}" for name in ("SigIgn", "SigBlk", "SigCgt", "SigPnd"))
        lines.append(f"pid {status.parent.name} ppid {ppid} pgrp {pgrp} tpgid {tpgid} {state} {masks}: {command}")
    return "\n".join(lines) or "(nothing, or no /proc)"


def _script_at_a_terminal(tmp_path: Path, keys: bytes, *, after: str, **case) -> tuple[int, str, list[str]]:
    """Run the script at a pseudo-terminal of its own, as VS Code does; type `keys` once the stand-ins logged `after`.

    The run leads a session of its own with that terminal as its controlling one (harness._at_a_pseudo_terminal), so
    a Ctrl-C reaches bash and everything it started, as in VS Code, with SIGINT not ignored whatever started the suite.
    """
    argv, env = _terminal(tmp_path, **case)
    typed = []

    def act(chunk, output, master, process):
        if not typed and after in _asked(tmp_path):
            os.write(master, keys)
            typed.append(keys)

    def explain(process, master):
        isig = "on" if termios.tcgetattr(master)[3] & termios.ISIG else "off"
        return f"the terminal's ISIG is {isig}; what is left of its session:\n" + _session(process.pid)

    rc, raw = _at_a_pseudo_terminal(argv, tmp_path, env, act=act, timeout=30, poll=0.1, explain=explain)
    return rc, raw.decode(errors="replace"), _asked(tmp_path)


def _planned(editor: str, **over) -> dict:
    """An editor's plan of a window, as the core makes it from inputs as code.yml gives them."""
    return editors_registry.editor_open_plan(editor, status_inputs.EDITORS, editor_inputs(**over))


def _workspace_planned(**over) -> dict:
    (written,) = [write for write in _planned("vscode", **over)["vm_writes"] if write["kind"] == "file"]
    return json.loads(written["content"])


def test_the_script_and_its_messages_are_not_templates():
    # Ansible templates play vars, so the script must reach the VM as written;
    # VS Code resolves ${...} in a task's arguments before bash sees them.
    script = _script()
    for marker in ("{{", "{%", "{#", "${"):
        assert marker not in script
    claude = _workspace_planned()["tasks"]["tasks"][-1]
    assert [arg for arg in claude["args"] if "${" in arg or "{{" in arg] == [], claude["args"]


SESSION_ID = "0a608ad8-1b2c-4d3e-8f90-123456789abc"


# The GitHub sign-in as the gh stand-in says it, through the script: the code on a line of its own.
GITHUB_FLOW = GITHUB_SIGNING_IN + "\n" + "\n    " + GITHUB_CODE + "\n\n"


SIGNED_OUT_OF_GITHUB = [
    "claude auth status",
    GITHUB_STATUS,
    GITHUB_LOGIN,
    GITHUB_PAGE,
    "gh auth setup-git -h github.com",
    "claude --continue",
]


class Holds(str):
    """A stdout compared by what it holds: the rest is the stand-in's to say."""


# Each case of the Claude terminal's script: the stand-ins' settings (_terminal), what was asked of claude and gh in
# order, and the script's stdout - exactly, or what it holds (Holds), or not compared (None). Every run exits 0: a
# non-zero exit makes VS Code print the whole command line, script and messages included, under the line that
# matters.
TERMINAL_CASES = [
    # Claude Code 2.1 exits 1 at once on --continue in a folder with no conversation of its own; VS Code then printed
    # the whole command line.
    pytest.param(
        {"status_rc": 0, "continue_rc": 1},
        ["claude auth status", GITHUB_STATUS, "claude --continue", "claude"],
        None,
        id="nothing-to-continue-starts-a-fresh-claude",
    ),
    # A folder Claude Code holds no conversation of: a fresh claude, never --continue, which in a folder not yet
    # trusted asks the trust question first and says there is nothing to continue only after the answer, too late
    # for a fresh claude to start (live, 2026-11-18).
    pytest.param(
        {"status_rc": 0, "earlier": False},
        ["claude auth status", GITHUB_STATUS, "claude"],
        None,
        id="a-folder-with-no-conversation-starts-a-fresh-claude-without-continue",
    ),
    # --session: the copy this machine's session became, never a fork, and never --continue.
    pytest.param(
        {"status_rc": 0, "session": SESSION_ID},
        ["claude auth status", GITHUB_STATUS, f"claude --resume {SESSION_ID}"],
        None,
        id="a-session-handed-over-is-resumed-under-its-own-id",
    ),
    # Claude Code's own reason is said; a fresh claude would look like the session.
    pytest.param(
        {"status_rc": 0, "session": SESSION_ID, "resume_rc": 1},
        ["claude auth status", GITHUB_STATUS, f"claude --resume {SESSION_ID}"],
        Holds(f"No conversation found with session ID: {SESSION_ID}"),
        id="a-resume-that-fails-starts-no-other-claude",
    ),
    # Only a --continue that fails at once means there was nothing to continue. Five seconds is the least that is not
    # at once: bash's SECONDS counts whole seconds of the clock, so it says five or more after a sleep of five.
    pytest.param(
        {"status_rc": 0, "continue_rc": 1, "continue_sleep": 5},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        None,
        id="a-continued-session-that-ends-badly-is-not-started-again",
    ),
    pytest.param({"installed": False}, [], NOT_INSTALLED + "\n", id="without-claude-it-says-how-to-install-it"),
    # --continue: the folder's latest conversation, or a new one. A task terminal does not survive a window reload,
    # and the task then runs again.
    pytest.param(
        {"status_rc": 0},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        "",
        id="a-signed-in-vm-picks-the-folder-s-conversation-up",
    ),
    pytest.param(
        {"status_rc": 1, "login_rc": 0, "watched": True},
        ["claude auth status", "claude auth login", GITHUB_STATUS, "claude --continue"],
        SIGNING_IN + "\n" + WATCHED + "\n",
        id="a-sign-in-the-path-unit-watches-says-remote-control-starts-by-itself",
    ),
    # A VM with a setting that blocks Remote Control, or last configured before the path unit existed: nothing
    # starts it by itself.
    pytest.param(
        {"status_rc": 1, "login_rc": 0, "watched": False},
        ["claude auth status", "claude auth login", GITHUB_STATUS, "claude --continue"],
        SIGNING_IN + "\n" + UNWATCHED + "\n",
        id="a-sign-in-nothing-watches-names-the-run-that-starts-remote-control",
    ),
    pytest.param(
        {"status_rc": 1, "login_rc": 1},
        ["claude auth status", "claude auth login"],
        SIGNING_IN + "\n" + NOT_SIGNED_IN + "\n",
        id="a-failed-sign-in-says-how-to-try-again-and-stops",
    ),
    *(
        pytest.param(
            {"status_rc": 1, "login_rc": 0, "watched": watched, "signed_in": ("", "")},
            ["claude auth status", "claude auth login", GITHUB_STATUS, "claude --continue"],
            SIGNING_IN + "\n",
            id=f"no-remote-control-hint-when-there-is-none-to-give-{watched}",
        )
        for watched in (True, False)
    ),
    # Claude first: the session is the point of the window. Then the device flow with no terminal of its own, the
    # page opened through BROWSER and the code printed on a line of its own, then setup-git, so a push from this
    # terminal works at once. gh's clipboard warning is not repeated into the terminal.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 2},
        SIGNED_OUT_OF_GITHUB,
        GITHUB_FLOW + "Logged in as octo\n" + GITHUB_SIGNED_IN + "\n",
        id="a-vm-signed-out-of-github-signs-in-there-and-makes-gh-git-s-helper",
    ),
    # No scope asked for on top of gh's own, as by default: no -s at all, never an empty one.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "scopes": ""},
        [GITHUB_LOGIN_OWN if call == GITHUB_LOGIN else call for call in SIGNED_OUT_OF_GITHUB],
        GITHUB_FLOW + "Logged in as octo\n" + GITHUB_SIGNED_IN + "\n",
        id="with-no-scopes-set-gh-asks-for-its-own-alone",
    ),
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "gh_login_rc": 1},
        ["claude auth status", GITHUB_STATUS, GITHUB_LOGIN, GITHUB_PAGE, "claude --continue"],
        GITHUB_FLOW + GITHUB_EXPIRED + "\n" + GITHUB_FAILED + "\n",
        id="a-failed-github-sign-in-still-starts-claude",
    ),
    # gh's JSON holds a second account with a dead token beside the active one, signed in: the script reads the active
    # one's entry alone.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 0, "gh_status_any_rc": 1},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        "",
        id="a-stale-second-github-account-starts-no-device-flow",
    ),
    # gh's JSON holds a second account signed in beside the active one, whose token GitHub refused: the script reads
    # the active one's entry alone.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "gh_status_any_rc": 0},
        SIGNED_OUT_OF_GITHUB,
        GITHUB_FLOW + "Logged in as octo\n" + GITHUB_SIGNED_IN + "\n",
        id="gh-signed-in-only-to-another-host-is-signed-in-to-github-com",
    ),
    pytest.param(
        {"status_rc": 0, "gh_installed": False},
        ["claude auth status", "claude --continue"],
        "",
        id="without-gh-the-github-step-is-skipped",
    ),
    # An empty GitHub line is how code.yml says github_projects_auth is off.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "github_signed_in": ""},
        ["claude auth status", "claude --continue"],
        "",
        id="github-auth-off-leaves-gh-alone",
    ),
    # aw code held the device flow back (card K14b): the protocol empty, GitHub's line is said in place of the flow.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "github_signed_in": GITHUB_HELD, "protocol": "", "scopes": ""},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_HELD + "\n",
        id="a-device-flow-aw-code-held-back-is-never-started-and-its-line-is-said",
    ),
    # Under the GitHub App opt-in (card L29e): the line aw code hands the terminal, the protocol empty.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "github_signed_in": GITHUB_MINT, "protocol": "", "scopes": ""},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_MINT + "\n",
        id="under-the-github-app-s-opt-in-no-device-flow-starts-and-the-mint-s-line-is-said",
    ),
    # A window reopened past its go's fifteen minutes (card K14b, review 404): no flow, the login line with --host.
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "program": "aw", "host": " --host nuc", "go": "old"},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_STALE + "\n",
        id="a-go-past-its-fifteen-minutes-starts-no-device-flow-and-says-the-login-line",
    ),
    # A go removed after the script started (a later aw code held the step) starts none either (review 410).
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "program": "aw", "host": " --host nuc", "go": "fresh", "gone": True},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_STALE + "\n",
        id="a-go-removed-since-the-script-started-starts-no-device-flow",
    ),
    # A flow mark that is a link is never written through: no flow (review 412, finding 4).
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "program": "aw", "host": " --host nuc", "go": "fresh", "flow_linked": True},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_STALE + "\n",
        id="a-flow-mark-that-is-a-link-starts-no-device-flow",
    ),
    # Another window's flow mark made between the look and the take is never replaced: no flow (review 412b).
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "program": "aw", "host": " --host nuc", "go": "fresh", "race": True},
        ["claude auth status", GITHUB_STATUS, "claude --continue"],
        GITHUB_STALE + "\n",
        id="a-flow-mark-made-as-the-go-is-taken-is-never-replaced",
    ),
    # Under the new engine's task the failure line names the host (review 404, finding 3).
    pytest.param(
        {"status_rc": 0, "gh_status_rc": 1, "gh_login_rc": 1, "program": "aw", "host": " --host nuc", "go": "fresh"},
        ["claude auth status", GITHUB_STATUS, GITHUB_LOGIN, GITHUB_PAGE, "claude --continue"],
        GITHUB_FLOW + GITHUB_EXPIRED + "\nNot signed in to GitHub. From your machine: aw login alpha --only github"
        " --host nuc\n",
        id="the-new-engine-s-failed-github-sign-in-names-the-host",
    ),
]


@pytest.mark.parametrize(("case", "asked", "stdout"), TERMINAL_CASES)
def test_the_claude_terminal(tmp_path, case: dict, asked: list[str], stdout: str | None) -> None:
    result, ran = _run_terminal(tmp_path, **case)
    assert result.returncode == 0, result.stdout + result.stderr
    assert ran == asked
    if isinstance(stdout, Holds):
        assert stdout in result.stdout, result.stdout
    elif stdout is not None:
        assert result.stdout == stdout


@pytest.mark.parametrize("case", ["under way", "past its bound", "another's by the end"])
def test_a_second_window_of_one_vm_starts_no_flow_beside_the_first_s_and_removes_only_its_own_mark(tmp_path, case):
    # Card K14b, review 412b's finding 1 (its P4): two windows of one VM, each with a go of its own aw code. While the
    # first window's flow mark is under its bound (the count's WAIT), the second starts no flow and both stay; past it,
    # the second takes the go (never over a mark under way) and starts its flow; and a flow removes the mark at its end
    # only where it still holds the go's ID.
    flowing = {"under way": "fresh", "past its bound": "old"}.get(case)
    values = {"program": "aw", "host": " --host nuc", "go": "fresh", "flowing": flowing, "swap": case.endswith("end")}
    result, ran = _run_terminal(tmp_path, status_rc=0, gh_status_rc=1, gh_login_rc=0, **values)
    assert result.returncode == 0, result.stdout + result.stderr
    helpers = tmp_path / "helpers"
    if case == "under way":
        assert ran == ["claude auth status", GITHUB_STATUS, "claude --continue"]
        assert result.stdout == GITHUB_UNDER_WAY + "\n"
        assert [(helpers / name).read_text() for name in ("github-go", "github-flow")] == ["0" * 16 + "\n", "another\n"]
    else:
        assert ran[:3] == ["claude auth status", GITHUB_STATUS, GITHUB_LOGIN], ran
        kept = {"github-flow": "another\n"} if case.endswith("end") else {}
        assert {path.name: path.read_text() for path in helpers.iterdir() if path.name != TERMINAL.name} == kept
    assert f'young "$flow" {int(signin_github.WAIT)}' in _script()


@pytest.mark.parametrize("folder", ["p" * 210, "prøjects"], ids=["past 200 characters", "outside ASCII"])
def test_a_folder_whose_name_claude_code_may_file_otherwise_is_continued_as_before(tmp_path, folder):
    # Past 200 characters Claude Code may shorten the name it files a folder's conversations under, and a character
    # outside ASCII may be one dash or two, so the script cannot tell there are none: --continue, and a fresh claude
    # where it fails at once.
    result, ran = _run_terminal(tmp_path, folder=folder, status_rc=0, earlier=False, continue_rc=1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert ran == ["claude auth status", GITHUB_STATUS, "claude --continue", "claude"]


@pytest.mark.parametrize("signs_in", [True, False], ids=["signed-in", "failed"])
def test_a_go_fresh_as_the_terminal_starts_holds_its_flow_which_takes_it_as_its_mark_and_removes_that_at_its_end(
    tmp_path, signs_in
):
    # Card K14b, reviews 404, 410 and 412: the go aw code left holds the sign-in to the window it opened. Its age is
    # read once, as the script starts, so time spent signing in to Claude does not take the window's sign-in (here gh's
    # status read ages it past fifteen minutes, and the flow still starts); as the flow starts the go becomes the flow's
    # own mark (linked, then touched), which every count reads as under way while its code lives and no aw code
    # removes, and that is removed once the flow ends, either way, so a reload starts no second flow. The fifteen
    # minutes and the names are the count's (guest/signin/github.py's GO_MINUTES, GO and FLOWING).
    case = {"gh_login_rc": 0 if signs_in else 1, "program": "aw", "host": " --host nuc", "go": "fresh", "ages": True}
    result, ran = _run_terminal(tmp_path, status_rc=0, gh_status_rc=1, **case)
    assert result.returncode == 0, result.stdout + result.stderr
    assert ran[:4] == ["claude auth status", GITHUB_STATUS, GITHUB_LOGIN, "flow marked"], ran
    if signs_in:
        assert result.stdout == GITHUB_FLOW + "Logged in as octo\n" + GITHUB_SIGNED_IN + "\n"
    else:
        assert result.stdout.endswith("From your machine: aw login alpha --only github --host nuc\n"), result.stdout
    assert sorted(path.name for path in (tmp_path / "helpers").iterdir()) == [TERMINAL.name]
    assert f'young "$go" {signin_github.GO_MINUTES * 60}' in _script()
    assert (signin_github.GO, signin_github.FLOWING) == ("github-go", "github-flow")


def test_ctrl_c_during_github_s_device_flow_skips_it_and_starts_claude(tmp_path):
    # VS Code's terminal sends Ctrl-C to bash and everything bash started.
    # Without the trap bash dies with gh, and Claude never starts; with it, gh
    # and the read loop end, and claude starts as after a sign-in that failed,
    # long before the code would have expired.
    rc, output, asked = _script_at_a_terminal(
        tmp_path, b"\x03", after=GITHUB_PAGE, status_rc=0, gh_status_rc=1, gh_login_rc="wait"
    )
    assert rc == 0, output
    assert asked == ["claude auth status", GITHUB_STATUS, GITHUB_LOGIN, GITHUB_PAGE, "claude --continue"]
    assert GITHUB_FAILED in output
    assert GITHUB_EXPIRED not in output


def test_the_task_runs_the_helper_and_passes_its_messages_as_arguments():
    # The helper by path, then the lines it says (test_the_terminal_is_handed_the_lines_for_this_vm), then the
    # session notes' helper, their path, the Remote Control unit and the time zone, for the refresh after a sign-in
    # in the terminal, and --session last: the script reads it as the last argument.
    claude = _workspace_planned(session_id=SESSION_ID)["tasks"]["tasks"][-1]
    assert claude["command"] == "/bin/bash"
    assert claude["args"][:2] == ["-l", f"{PLANNED_FD}/helpers/claude-terminal.sh"]
    assert claude["args"][10:] == [
        f"{PLANNED_FD}/helpers/session-notes.sh",
        f"{PLANNED_FD}/session/alpha-session.md",
        "claude-remote-control",
        "UTC",
        SESSION_ID,
    ]
    assert claude["runOptions"] == {"runOn": "folderOpen"}


# The shared helper, run as the task runs it - `bash <helper>`, in the window's folder - against a stand-in claude
# and a registry of Claude Code's in the test's own directory, with a claude of a terminal running where a case has
# one: a stand-in named claude, which the helper takes for one as the modules do.
START_HELPER = HELPERS / "claude-start.sh"


NOT_RUNNING = 99999999


def _start(
    tmp_path: Path, *, entry=None, continue_rc=0, installed=True, files=None, earlier=True, folder="projects"
) -> dict:
    folder = tmp_path / folder
    folder.mkdir()
    for name, text in (files or {}).items():
        (folder / name).write_text(text)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "claude.log"
    if installed:
        (bin_dir / "claude").write_text(
            f'#!/bin/sh\necho "claude $*" >> "{log}"\n[ "$1" = --continue ] && exit {continue_rc}\nexit 0\n'
        )
        (bin_dir / "claude").chmod(0o755)
    # The helper's PATH is this directory alone: python3, and ps, which its Python asks where there is no /proc
    # (macOS). Nothing else of the system's, so no claude of this machine's - a /usr/bin/claude - runs in place of
    # the stand-in, or where there is none; the shell part needs only its builtins.
    (bin_dir / "python3").symlink_to(sys.executable)
    ps = shutil.which("ps", path="/bin:/usr/bin")
    if ps:
        (bin_dir / "ps").symlink_to(ps)
    config = tmp_path / "config"
    if earlier:
        _conversation(config, folder)
    running = None
    try:
        if entry is not None:
            (config / "sessions").mkdir(parents=True)
            pid = entry.get("pid")
            if pid is None:
                other = tmp_path / "running" / "claude"
                other.parent.mkdir()
                other.write_text("#!/bin/sh\n/bin/sleep 60\n")
                other.chmod(0o755)
                running = subprocess.Popen([str(other)], start_new_session=True, stdin=subprocess.DEVNULL)
                pid = running.pid
            record = {"pid": pid, "sessionId": SESSION_ID, "cwd": str(entry.get("cwd", folder)), **entry}
            record["pid"] = pid
            (config / "sessions" / f"{pid}.json").write_text(json.dumps(record))
        run = subprocess.run(
            ["/bin/bash", str(START_HELPER)],
            cwd=folder,
            env={"PATH": str(bin_dir), "HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(config)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    finally:
        if running:
            os.killpg(running.pid, 9)
            running.wait(timeout=10)
    return {
        "rc": run.returncode,
        "output": run.stdout + run.stderr,
        "asked": [line.rstrip() for line in log.read_text().splitlines()] if log.exists() else [],
    }


@pytest.mark.parametrize(
    ("entry", "continue_rc", "asked"),
    [
        # No registry: nothing open, so the folder's last conversation is picked up.
        (None, 0, ["claude --continue"]),
        # Nothing to continue: Claude Code says so and exits 1 at once, and a fresh claude starts.
        (None, 1, ["claude --continue", "claude"]),
        # A claude of a terminal has this folder open: never a second one on its conversation.
        ({"entrypoint": "cli"}, 0, ["claude"]),
        # Remote Control's sessions are not a terminal's; nor is a claude in another folder, or one gone.
        ({"entrypoint": "sdk-cli"}, 0, ["claude --continue"]),
        ({"entrypoint": "cli", "cwd": "/elsewhere"}, 0, ["claude --continue"]),
        ({"entrypoint": "cli", "pid": NOT_RUNNING}, 0, ["claude --continue"]),
        # An entry no path can be the folder of, a running claude's: passed over, not the end of the check.
        ({"entrypoint": "cli", "cwd": "/else\0where"}, 0, ["claude --continue"]),
    ],
    ids=["no registry", "nothing to continue", "open here", "remote control", "another folder", "gone", "a NUL"],
)
def test_the_shared_helper_continues_the_folder_or_starts_a_fresh_claude_where_one_has_it_open(
    tmp_path, entry, continue_rc, asked
):
    run = _start(tmp_path, entry=entry, continue_rc=continue_rc)
    assert (run["rc"], run["asked"]) == (0, asked), run["output"]


@pytest.mark.parametrize(
    ("folder", "asked"),
    [
        # No conversation of the folder's: a fresh claude, never --continue, which in a folder not yet trusted asks
        # the trust question first and says there is nothing to continue only after the answer (live, 2026-11-18).
        ("projects", ["claude"]),
        # A folder Claude Code may file otherwise - past 200 characters, or outside ASCII: --continue, as before.
        ("p" * 210, ["claude --continue"]),
        ("prøjects", ["claude --continue"]),
    ],
    ids=["no conversation", "past 200 characters", "outside ASCII"],
)
def test_the_shared_helper_continues_only_where_the_folder_has_a_conversation(tmp_path, folder, asked):
    run = _start(tmp_path, earlier=False, folder=folder)
    assert (run["rc"], run["asked"]) == (0, asked), run["output"]


def test_the_shared_helper_without_claude_says_so_and_exits_0(tmp_path):
    run = _start(tmp_path, installed=False)
    assert run["rc"] == 0 and run["asked"] == []
    assert run["output"].startswith("Claude Code is not installed on this VM yet"), run["output"]


def test_the_shared_helper_runs_no_module_of_the_folder_it_starts_in(tmp_path):
    # The folder is often a repository's root, and its files are not the standard library: a json.py there that
    # would run, and then say the check found no claude here, and so ask for a --continue beside the claude a
    # terminal has open there.
    ran = tmp_path / "ran"
    hostile = f"open({str(ran)!r}, 'w').close()\nraise SystemExit(0)\n"
    run = _start(tmp_path, entry={"entrypoint": "cli"}, files={"json.py": hostile})
    assert (run["rc"], run["asked"]) == (0, ["claude"]), run["output"]
    assert not ran.exists()


def _start_python() -> str:
    text = START_HELPER.read_text()
    return text.split("<<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]


def test_the_shared_helper_counts_a_running_claude_as_the_modules_do():
    # Its copy of the modules' test, function by function: the native binary or the npm package under node, from
    # /proc or ps, one whose argv cannot be read counted as running.
    def functions(source: str) -> dict:
        return {node.name: ast.dump(node) for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}

    helper = functions(_start_python())
    shared = functions((REPO / "lib" / "claude_vm" / "guest" / "helper" / "agent_warehouse.py").read_text())
    for name in ("alive", "is_claude", "process_argv", "running_claude"):
        assert helper[name] == shared[name], name


def test_the_shared_helper_takes_a_ps_that_fails_reading_nothing_as_unread(tmp_path, engine_guard):
    # Its copy run, not only compared: with no /proc, procps fails having read nothing, so a claude's argv is unread
    # (counted as running), never [] (review 313 of card F48, finding 1). The ps put first through the guard.
    tree = ast.parse(_start_python())
    kept = [node for node in tree.body if isinstance(node, ast.Import) or getattr(node, "name", "") == "process_argv"]
    space: dict = {}
    exec(compile(ast.Module(body=kept, type_ignores=[]), "claude-start", "exec"), space)
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "ps").write_text("#!/bin/sh\necho 'Unable to find /proc: mount -t proc proc /proc' >&2\nexit 1\n")
    (folder / "ps").chmod(0o755)
    engine_guard.first_on_path(folder)
    assert space["process_argv"](42, str(tmp_path / "no-proc")) is None


def test_the_shared_helper_is_fixed_text_run_with_no_arguments():
    # Any editor's: run as `bash <helper>`, with nothing variable in it and nothing to hand it, ending exit 0 with
    # no exec, and naming no editor.
    text = START_HELPER.read_text()
    shell = text.replace(_start_python(), "")
    assert "{{" not in text and "{%" not in text
    assert not re.search(r"\$[1-9@*#]|\$\{[1-9@*#]", shell), shell
    assert not re.search(r"^\s*exec\b", shell, re.M)
    assert shell.rstrip().endswith("exit 0")
    # Its Python isolated: no module of the folder it runs in, nor of a PYTHONPATH or the user's site.
    assert shell.count("python3") == 1 and re.search(r"^python3 -I - ", shell, re.M), shell
    assert not re.search(r"\bzed\b|vs ?code", text, re.I)


# ---------------------------------------------------------------- the session notes' helper ---
# Run as the "Session notes" task runs it, with stand-ins for what it reads, and
# nothing else on PATH: never this machine's own claude, gh, tailscale or code.
LIVE_START, LIVE_END = "<!-- agent-warehouse:live -->", "<!-- /agent-warehouse:live -->"


NOTES_TEXT = (
    f"# alpha\n\nVM 101\n\n{LIVE_START}\n## Signed in\n\nOpening the window fills this in.\n{LIVE_END}\n"
    "\n## At a glance\n"
)


SIGNED_IN = {
    "claude": '{"loggedIn": true, "authMethod": "claude.ai", "email": "dev@example.com", "subscriptionType": "max"}',
    "systemctl": "active",
    "gh": '{"hosts":{"github.com":[{"active":true,"login":"octocat","state":"success","gitProtocol":"https",'
    '"token":"gho_NEVERSHOWN"}]}}',
    "tailscale": '{"BackendState":"Running","Self":{"DNSName":"alpha.tail1234.ts.net.",'
    '"TailscaleIPs":["100.64.0.7","fd7a:115c:a1e0::7"]}}',
}


SIGNED_OUT = {
    "claude": '{"loggedIn": false, "authMethod": "none"}',
    "systemctl": "inactive",
    # gh 2.81+ signed out: no github.com entry at all (tests/molecule/fake_gh.sh, from gh itself).
    "gh": '{"hosts":{}}',
    "tailscale": '{"BackendState":"NeedsLogin"}',
}


def _helper(
    tmp_path: Path,
    *,
    answers=SIGNED_IN,
    slow=(),
    python="real",
    text=NOTES_TEXT,
    refresh=False,
    errexit=False,
    zone="UTC",
    sleep_takes=None,
    bash_env=None,
):
    """Run the helper; its exit status, the seconds it took, the notes after, and what `code` was asked."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if sleep_takes is None:
        (bin_dir / "sleep").symlink_to("/bin/sleep")
    else:
        # A sleep that takes sleep_takes seconds whatever it is asked, and says each time it ran.
        sleep = f'#!/bin/sh\necho "$*" >> "{tmp_path}/sleeps.log"\nexec /bin/sleep {sleep_takes}\n'
        (bin_dir / "sleep").write_text(sleep)
        (bin_dir / "sleep").chmod(0o755)
    for name, answer in answers.items():
        stand_in = bin_dir / name
        # printf is the shell's own: nothing but the stand-ins is on PATH.
        wait = "exec /bin/sleep 30\n" if name in slow else ""
        stand_in.write_text(f"#!/bin/sh\n{wait}printf '%s\\n' '{answer}'\n")
        stand_in.chmod(0o755)
    (bin_dir / "code").write_text(f'#!/bin/sh\necho "code $*" >> "{tmp_path}/code.log"\n')
    (bin_dir / "code").chmod(0o755)
    if python == "real":
        (bin_dir / "python3").symlink_to(sys.executable)
    elif python is not None:
        body = {"raise": "exit 1", "hang": "exec /bin/sleep 30"}[python]
        (bin_dir / "python3").write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / "python3").chmod(0o755)
    notes = tmp_path / "alpha-session.md"
    if isinstance(text, bytes):
        notes.write_bytes(text)
    elif text is not None:
        notes.write_text(text)
    if notes.exists():
        notes.chmod(0o600)
    argv = ["/bin/bash", *(["-e"] if errexit else []), str(NOTES_HELPER), str(notes), "alpha"]
    argv += ["claude-remote-control", zone, *(["refresh-only"] if refresh else [])]
    env = {"PATH": str(bin_dir)}
    if bash_env is not None:
        (tmp_path / "bash_env").write_text(bash_env)
        env["BASH_ENV"] = str(tmp_path / "bash_env")
    began = time.monotonic()
    result = subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=60)
    took = time.monotonic() - began
    log = tmp_path / "code.log"
    after = notes.read_bytes() if notes.exists() and not notes.is_symlink() else None
    return result, took, after, (log.read_text().splitlines() if log.exists() else []), notes


def _live(text: bytes) -> str:
    decoded = text.decode()
    return decoded[decoded.index(LIVE_START) : decoded.index(LIVE_END) + len(LIVE_END)]


def test_the_helper_rewrites_the_live_section_only_and_opens_the_notes(tmp_path):
    result, took, after, asked, notes = _helper(tmp_path)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == "", result
    before = NOTES_TEXT
    outside = before[: before.index(LIVE_START)], before[before.index(LIVE_END) + len(LIVE_END) :]
    text = after.decode()
    assert text.startswith(outside[0]) and text.endswith(outside[1])
    live = _live(after)
    user = pwd.getpwuid(os.getuid()).pw_name
    assert "| Claude Code | `dev@example.com` · claude.ai, max plan |" in live
    assert "| Remote Control | live: open claude.ai/code or the Claude app, and pick **alpha** |" in live
    assert "| GitHub (`gh`) | `octocat` · git over https |" in live
    assert (
        "| Tailscale | running as `alpha.tail1234.ts.net` · `100.64.0.7` · "
        f"`ssh {user}@alpha.tail1234.ts.net` |" in live
    ), live
    # Said with its zone, the one it was given.
    assert re.search(r"^\| \| as of \d\d:\d\d UTC on \d\d \w\w\w \|$", live, re.M), live
    assert "gho_" not in text
    assert stat.S_IMODE(notes.stat().st_mode) == 0o600
    assert asked == [f"code -r {notes}"]
    assert took < 4, took


def test_the_helper_finds_the_live_section_as_1x_marked_it_and_writes_it_with_2_0_s_markers(tmp_path):
    # Notes 1.x wrote, read before aw code writes them again: the section is still found, and written back marked
    # as from 2.0, so the next run finds it by either.
    old = NOTES_TEXT.replace("agent-warehouse:live", "claude-on-proxmox:live")
    result, _, after, _, _ = _helper(tmp_path, text=old)
    assert result.returncode == 0, result
    text = after.decode()
    assert text.count(LIVE_START) == 1 and text.count(LIVE_END) == 1 and "claude-on-proxmox:live" not in text
    assert "| Claude Code | `dev@example.com` · claude.ai, max plan |" in _live(after)


# The time is said in the zone of the machine aw code ran on, which the VM's clock (UTC) is not; for a zone the VM's
# tzdata lacks, or no zone, it is still said, in UTC.
@pytest.mark.parametrize(
    ("zone", "label"), [("Asia/Kolkata", "IST"), ("Mars/Olympus", "UTC"), ("../../etc/passwd", "UTC"), ("", "UTC")]
)
def test_the_helper_says_its_time_in_the_zone_it_is_given_or_in_utc(tmp_path, zone, label):
    _, _, after, _, _ = _helper(tmp_path, zone=zone)
    assert re.search(rf"^\| \| as of \d\d:\d\d {label} on \d\d \w\w\w \|$", _live(after), re.M), _live(after)


def test_a_vm_signed_in_nowhere_names_each_sign_in(tmp_path):
    _, _, after, _, _ = _helper(tmp_path, answers=SIGNED_OUT)
    live = _live(after)
    assert "| Claude Code | not signed in: aw login alpha --only claude on your machine |" in live
    assert "| Remote Control | not running (inactive) |" in live
    assert "| GitHub (`gh`) | not signed in: aw login alpha --only github on your machine |" in live
    assert "| Tailscale | NeedsLogin: aw login alpha --only tailscale signs it in |" in live


def test_with_more_than_one_host_each_sign_in_line_names_the_vms_host(tmp_path):
    # The host aw code wrote into the notes (vm_session.md.j2's marker), on every aw line of the rows, as on the
    # notes' own lines; anything at the marker but a host's name is nothing.
    marked = NOTES_TEXT.replace("VM 101\n", "VM 101\n<!-- agent-warehouse:on --host nuc -->\n")
    (tmp_path / "nuc").mkdir()
    (tmp_path / "odd").mkdir()
    _, _, after, _, _ = _helper(tmp_path / "nuc", answers=SIGNED_OUT, text=marked)
    live = _live(after)
    assert "| Claude Code | not signed in: aw login alpha --only claude --host nuc on your machine |" in live
    assert "| GitHub (`gh`) | not signed in: aw login alpha --only github --host nuc on your machine |" in live
    assert "| Tailscale | NeedsLogin: aw login alpha --only tailscale --host nuc signs it in |" in live
    odd = NOTES_TEXT.replace("VM 101\n", "VM 101\n<!-- agent-warehouse:on --host nuc; rm -rf ~ -->\n")
    _, _, after, _, _ = _helper(tmp_path / "odd", answers=SIGNED_OUT, text=odd)
    assert "| Claude Code | not signed in: aw login alpha --only claude on your machine |" in _live(after)


def test_what_a_tool_prints_is_read_as_utf_8_whatever_the_locale(tmp_path):
    # No LANG here: an account name outside ASCII is still read, never a failure that leaves the notes stale.
    answers = {**SIGNED_IN, "claude": SIGNED_IN["claude"].replace("dev@example.com", "dév@exämple.com")}
    _, _, after, _, _ = _helper(tmp_path, answers=answers)
    assert "| Claude Code | `dév@exämple.com` · claude.ai, max plan |" in _live(after)


def test_what_a_tool_prints_reaches_the_notes_as_plain_text_in_one_cell(tmp_path):
    # An account name is whoever chose it: a sequence that writes the clipboard (OSC 52) or clears the
    # screen when the notes are shown in a terminal, a column break, a code span closed early.
    answers = {
        **SIGNED_IN,
        "claude": SIGNED_IN["claude"].replace("dev@example.com", r"dev\u001b[2J\u009b31m@example.com\tx"),
        "gh": SIGNED_IN["gh"].replace('"octocat"', r'"octo\u001b]52;c;aGk=\u0007cat|`rm`\n"'),
    }
    _, _, after, _, _ = _helper(tmp_path, answers=answers)
    live = _live(after)
    assert "| Claude Code | `dev@example.com x` · claude.ai, max plan |" in live
    assert "| GitHub (`gh`) | `octocat\\|'rm'` · git over https |" in live
    assert all(ch == "\n" or (ord(ch) >= 0x20 and not 0x7F <= ord(ch) <= 0x9F) for ch in live), repr(live)
    for row in live.splitlines():
        if row.startswith("| "):
            assert len(re.findall(r"(?<!\\)\|", row)) == 3, row


def _helper_patterns() -> dict[str, str]:
    """The patterns the helper compiles, read from its Python."""
    source = NOTES_PYTHON.read_text()
    patterns = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and len(node.targets) == 1:
            name = getattr(node.targets[0], "id", None)
            if name in ("SEQUENCES", "CONTROL"):
                patterns[name] = ast.literal_eval(node.value.args[0])
    return patterns


def test_the_helper_removes_what_plain_text_removes():
    # It runs on the VM, so it has its own copy of plain_text's patterns, and this test keeps it one:
    # a sequence plain_text learns to remove, the notes must not keep.
    from claude_vm import text

    helper = _helper_patterns()
    assert helper["SEQUENCES"] == text._SEQUENCES.pattern
    # A table cell takes no tab or newline either: every control character plain_text removes, and those two.
    every = "".join(map(chr, range(0x110000)))
    assert set(re.findall(helper["CONTROL"], every)) == set(text._CONTROL.findall(every)) | {"\t", "\n"}


@pytest.mark.parametrize(
    ("gh", "row"),
    [
        pytest.param('{"hosts":{"github.com":[]}}', "not signed in: aw login ", id="an empty github.com"),
        pytest.param("", "unknown (gh gave no status as JSON; it needs gh 2.81.0 or newer)", id="no JSON"),
        pytest.param('{"error":"unknown flag"}', "unknown (gh gave no status as JSON", id="not gh's JSON"),
    ],
)
def test_the_github_row_tells_signed_out_from_a_gh_it_cannot_read(tmp_path, gh, row):
    _, _, after, _, _ = _helper(tmp_path, answers={**SIGNED_IN, "gh": gh})
    assert f"| GitHub (`gh`) | {row}" in _live(after)


def _notes_helper(**given: object):
    """session_notes.py run in this process as a module of its own, its globals set from given: compiled from its
    text, so that no bytecode lands beside the helpers aw code copies."""
    helper = types.ModuleType("session_notes_in_process")
    exec(compile(NOTES_PYTHON.read_text(), str(NOTES_PYTHON), "exec"), helper.__dict__)
    for name, value in {"vm": "alpha", **given}.items():
        setattr(helper, name, value)
    return helper


# The notes' row of the line that signs gh in by the device flow, with one host.
GITHUB_ROW = "| `aw login alpha --only github` | sign `gh` in, then clone the private repositories |\n"


# gh's status as JSON, its active account (login, state) or none at all, and the GitHub row under the opt-in or not.
MINT_ROW = "under the GitHub App opt-in the controller's mint signs gh in, a mint now (credentials.mint)"
APP_ROWS = (
    (None, False, "not signed in: aw login alpha --only github on your machine"),
    (("octocat", "error"), False, "`octocat`, but its token is refused: aw login alpha --only github"),
    (None, True, f"not signed in: {MINT_ROW}"),
    (
        ("aw-app[bot]", "error"),
        True,
        "`aw-app[bot]`, the GitHub App's, its hour out: a mint now (credentials.mint) signs gh in with its next token",
    ),
    (("octocat", "error"), True, "`octocat`, but its token is refused: a login of your own, left as it is"),
    (("aw-app[bot]", "success"), True, "`aw-app[bot]` · git over https"),
)


def test_under_the_github_app_s_opt_in_the_notes_say_the_mint_and_list_no_device_flow(tmp_path):
    """Review 525's M2 (card L29e): under the opt-in aw code marks the notes, whose GitHub row then says the mint for
    gh signed out or the App's login past its hour, and nothing for a person's own refused login, never aw login's
    device flow; the notes' table lists no aw login --only github. The opt-in off, as before."""
    marker = "\n<!-- agent-warehouse:github-app -->\n"
    app, off = _aw("default", github_app=True), _aw("default")
    assert marker in app and marker not in off and app.replace(marker, "\n") == off.replace(GITHUB_ROW, "")
    for account, opted, row in APP_ROWS:
        entry = {} if account is None else {"active": True, "login": account[0], "state": account[1]}
        entries = [{**entry, "gitProtocol": "https"}] if entry else []
        answer = (0, json.dumps({"hosts": {"github.com": entries}}))
        assert _notes_helper(app=opted).github_row(answer) == row, (account, opted)
    helper = _notes_helper()
    assert (helper.BOT.pattern, helper.MINT) == (lines.APP_ACCOUNT.pattern, lines.MINT)
    _, _, after, _, _ = _helper(tmp_path, answers=SIGNED_OUT, text=NOTES_TEXT.replace("VM 101\n", "VM 101" + marker))
    assert f"| GitHub (`gh`) | {APP_ROWS[2][2]} |" in _live(after)


def test_a_read_that_hangs_costs_two_seconds_and_is_said(tmp_path):
    # The four run at once, so a GitHub that does not answer delays the others by nothing.
    result, took, after, asked, _ = _helper(tmp_path, slow=("gh",))
    assert result.returncode == 0
    live = _live(after)
    assert "| GitHub (`gh`) | unknown (no answer in 2 s) |" in live
    assert "`dev@example.com`" in live and "alpha.tail1234.ts.net" in live
    assert asked and took < 5, took


@pytest.mark.parametrize("python", ["raise", "hang", None])
def test_the_helper_exits_0_and_opens_the_notes_whatever_its_python_does(tmp_path, python):
    # Whatever its Python does, the notes are left as they were and opened, and the helper ends 0,
    # so VS Code never reports the task failed with its whole command line.
    result, took, after, asked, notes = _helper(tmp_path, python=python)
    assert result.returncode == 0, result
    assert after == NOTES_TEXT.encode()
    assert asked == [f"code -r {notes}"]
    assert took < 8, took


def test_a_slow_sleep_does_not_stretch_the_wait_for_a_python_that_hangs(tmp_path):
    # Where a process starts slowly (a Mac runner, a busy VM), each of the wait's sleeps takes 0.4 s:
    # the wait still ends by the clock, in its 4 to 5 s and one slow sleep, where fifty sleeps would take 20 s (K28b).
    result, took, after, asked, notes = _helper(tmp_path, python="hang", sleep_takes=0.4)
    assert result.returncode == 0, result
    assert after == NOTES_TEXT.encode()
    assert asked == [f"code -r {notes}"]
    assert (tmp_path / "sleeps.log").is_file(), "the helper never ran the slow sleep"
    assert took < 8, took


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(NOTES_TEXT.encode().replace(b"VM 101", b"VM \xff\xfe"), id="not UTF-8"),
        pytest.param("# alpha\n\nno live section\n", id="no markers"),
    ],
)
def test_notes_it_cannot_read_or_has_no_section_in_are_left_as_they_are(tmp_path, text):
    result, _, after, asked, _ = _helper(tmp_path, text=text)
    assert result.returncode == 0
    assert after == (text if isinstance(text, bytes) else text.encode())
    assert asked


def test_a_symlink_at_the_notes_path_is_neither_followed_nor_opened(tmp_path):
    target = tmp_path / "elsewhere.md"
    target.write_text(NOTES_TEXT)
    (tmp_path / "alpha-session.md").symlink_to(target)
    result, _, _, asked, _ = _helper(tmp_path, text=None)
    assert result.returncode == 0
    assert target.read_text() == NOTES_TEXT
    assert asked == []


def test_errexit_from_a_login_profile_does_not_end_the_helper_early(tmp_path):
    # A login shell reads the user's profile, which may set -e; bash -e stands in for it.
    result, _, after, asked, _ = _helper(tmp_path, python="raise", errexit=True)
    assert result.returncode == 0 and asked, result


def test_nounset_from_a_login_profile_does_not_end_the_helper_early(tmp_path):
    # A login profile may set -u; BASH_ENV stands in for it. The window's call gives four arguments, not five.
    (tmp_path / "window").mkdir()
    (tmp_path / "refresh").mkdir()
    result, _, after, asked, notes = _helper(tmp_path / "window", python="raise", bash_env="set -u\n")
    assert result.returncode == 0, result
    assert after == NOTES_TEXT.encode() and asked == [f"code -r {notes}"]
    # The Claude terminal's refresh-only call is a plain bash, which reads BASH_ENV too; without SECONDS
    # the wait ends at once.
    env = "set -u\nunset SECONDS\n"
    result, _, _, asked, _ = _helper(tmp_path / "refresh", python="hang", refresh=True, sleep_takes=0.01, bash_env=env)
    assert result.returncode == 0, result
    assert asked == []


def test_refresh_only_waits_rewrites_and_opens_nothing(tmp_path):
    # After a sign-in in the Claude terminal: Remote Control is given a moment,
    # and the notes, open already, follow the file.
    result, took, after, asked, _ = _helper(tmp_path, refresh=True)
    assert result.returncode == 0
    assert "`dev@example.com`" in _live(after)
    assert asked == []
    assert took >= 5, took


def test_the_helper_hands_bash_nothing_it_could_lose_control_to():
    script = NOTES_HELPER.read_text()
    assert not re.search(r"^\s*exec\b", script, re.M)
    lines = [line for line in script.splitlines() if not line.startswith("#")]
    assert lines[0] == "set +eu" and lines[-1] == "exit 0"
    # Nothing waits on it any more, so no wait of its own; code -r in the
    # foreground, so the task's terminal does not close under it.
    assert "sleep 1" not in script
    assert re.search(r'^  code -r "\$1" </dev/null >/dev/null 2>&1$', script, re.M)
    # Its Python is the file beside it, found from bash's own $0: nothing else on PATH but python3.
    python = r"""^python3 "\$\{0%/\*\}/session_notes.py" "\$1" "\$2" "\$3" "\$4" >/dev/null 2>&1 &$"""
    assert re.search(python, script, re.M)


# ------------------------------------------------- the Claude terminal refreshes them after a sign-in ---
def _signing_in(tmp_path: Path, helper: str | None, **case):
    """The Claude script with the notes' four arguments; what it printed, and what the helper was asked."""
    argv, env = _terminal(tmp_path, **case)
    (tmp_path / "bin" / "bash").symlink_to("/bin/bash")
    marker = tmp_path / "helper.log"
    stand_in = tmp_path / "session-notes.sh"
    stand_in.write_text(f'printf "%s\\n" "session-notes $*" >> "{marker}"\n')
    script = "" if helper is None else str(stand_in)
    argv = [*argv[:-5], script, str(tmp_path / "alpha-session.md"), "claude-remote-control", "Asia/Kolkata", ""]
    # Every process the script starts inherits the pipe's write end, the helper it backgrounds too, so the pipe
    # ends only once they all have: the helper's log is whole when it is read, where a file that merely existed
    # could still be empty, and no helper can start after it.
    done, holder = os.pipe()
    try:
        result = subprocess.run(
            argv, env=env, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=30, pass_fds=(holder,)
        )
    finally:
        os.close(holder)
    try:
        if not select.select([done], [], [], 30)[0]:
            pytest.fail("something the script started was still running 30 seconds after it")
    finally:
        os.close(done)
    return result, (marker.read_text().splitlines() if marker.exists() else [])


def test_a_claude_sign_in_in_the_terminal_refreshes_the_notes_in_the_background(tmp_path):
    result, called = _signing_in(tmp_path, "log", status_rc=1, login_rc=0)
    assert result.returncode == 0
    assert called == [
        f"session-notes {tmp_path}/alpha-session.md alpha claude-remote-control Asia/Kolkata refresh-only"
    ]
    # Its terminal sees what it saw before: nothing from the helper.
    assert result.stdout == SIGNING_IN + "\n" + UNWATCHED + "\n"


def test_a_github_sign_in_in_the_terminal_refreshes_the_notes(tmp_path):
    _, called = _signing_in(tmp_path, "log", status_rc=0, gh_status_rc=1, gh_login_rc=0)
    assert called and called[0].endswith("refresh-only")


@pytest.mark.parametrize(
    "case",
    [
        pytest.param({"status_rc": 0}, id="signed in already"),
        pytest.param({"status_rc": 1, "login_rc": 1}, id="a sign-in that failed"),
    ],
)
def test_no_sign_in_here_leaves_the_notes_to_the_window(tmp_path, case):
    _, called = _signing_in(tmp_path, "log", **case)
    assert called == []


def test_without_notes_a_sign_in_starts_no_helper(tmp_path):
    result, called = _signing_in(tmp_path, None, status_rc=1, login_rc=0)
    assert result.returncode == 0 and called == []
