"""The session notes `aw code` writes on a machine, and the helpers its editors' tasks run there, every command in them
saying aw: lib/claude_vm/engine/code.py's notes step and notes_text (card G19; §16.4).

test_session_notes.py's cases carried, that file unchanged: each of its sets of facts rendered by notes_text alone as
Ansible renders vm_session.md.j2 for today's code.yml, `just` where no program is given; with aw and the engine's own
list of the writes on this computer, the notes are today's for the same facts but for the program's name, and every
command line in them is the printer's, read back through the one check. Each helper given aw prints aw, and today's
call, which gives none, prints just as before (test_code_session.py holds the rest of today's). Without the fake: the
notes are on where code.yml has them on. On F30's stand-in machine, after `aw code` in Zed and in VS Code: no file in
code's directory there, and nothing its tasks' helpers print when run as the tasks run them, says `just` before a verb
of H2's table, but Zed's marker, which test_persisted_names.py holds; the notes name the VM as the fake lists it, 0600
in a directory 0700; and the live section the window's task wrote is kept by the next `aw code`.
"""

from __future__ import annotations

import json
import re
import shlex
import stat
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from harness import _lines
from pki import proxmox_pki
from test_aw_code import Editors, _code, _folder, _opening, _ready, no_editor_but_the_test_s  # noqa: F401
from test_aw_create import Made, _making, _ok
from test_code_session import SIGNED_OUT, _helper, _live, _terminal
from test_session_notes import END, FACTS, START, VARIANTS, _render

from claude_vm.cli import parse
from claude_vm.editors import common
from claude_vm.engine import code
from claude_vm.schema import printer
from claude_vm.schema.words import VERBS

AW = code.PRODUCT
JUST = re.compile(rf"\bjust (?:{'|'.join(map(re.escape, sorted(VERBS)))})\b")
SPAN = re.compile(r"`(aw [^`\n]*)`")
WRITTEN = "## Written on your machine"
# The one form the notes give that the printer writes otherwise: its placeholder is <project> there.
FORM = f"{AW} code alpha --project <repo>"
# The commands the notes name, as who wrote them, not as a line to run.
NAMED = (f"{AW} code", f"{AW} deploy")
GIB = 1024**3


def _rendered(root: Path, given: dict) -> dict[str, str]:
    """Every variant of test_session_notes.py's, with given on top, rendered by Ansible as code.yml renders it."""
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


def test_with_aw_and_the_engine_s_writes_the_notes_are_today_s_but_for_the_program_s_name(tmp_path) -> None:
    for name, text in _rendered(tmp_path, code.written_here()).items():
        assert JUST.search(text), name
        assert _aw(name) == re.sub(r"\bjust ", f"{AW} ", text), name
        assert not JUST.search(_aw(name)), name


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


def test_the_start_helper_names_the_program_its_task_sets_and_just_where_it_sets_none(tmp_path) -> None:
    empty = tmp_path / "bin"
    empty.mkdir()
    said = "Claude Code is not installed on this VM yet: on your machine, {} deploy <vm> --only configure.\n"
    for given, program in (({common.PROGRAM_ENV: AW}, AW), ({}, "just")):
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
def test_the_start_helper_names_just_for_any_value_of_its_variable_but_aw_itself(tmp_path, planted) -> None:
    """The line is a command the person runs on their own machine: a value the VM's environment holds, a `;` or an
    escape sequence in it, is never printed there (review 125, finding 1)."""
    empty = tmp_path / "bin"
    empty.mkdir()
    ran = subprocess.run(
        ["/bin/bash", str(code.FILES / code.START_HELPER)],
        cwd=tmp_path,
        env={"PATH": str(empty), "HOME": str(tmp_path), common.PROGRAM_ENV: planted},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    said = "Claude Code is not installed on this VM yet: on your machine, just deploy <vm> --only configure.\n"
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, said, ""), ran


@pytest.mark.parametrize("program", [AW, None])
def test_the_claude_terminal_s_github_line_names_the_program_given_before_session(tmp_path, program) -> None:
    # The new engine's task gives the host's flag after the program, and starts the flow only on aw code's fresh go.
    given = {"program": program, "go": "fresh"} if program else {}
    argv, env = _terminal(tmp_path, status_rc=0, gh_status_rc=1, gh_login_rc=1, **given)
    # Run in tmp_path, the folder whose conversation _terminal files, so that the script continues it.
    ran = subprocess.run(argv, env=env, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=60)
    said = "Not signed in to GitHub. From your machine: {} login alpha --only github\n"
    assert ran.returncode == 0 and said.format(program or "just") in ran.stdout, ran
    assert _lines(tmp_path / "claude.log")[-1].strip() == "claude --continue"
    assert program is None or not JUST.search(ran.stdout + ran.stderr)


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
def test_the_notes_python_names_just_where_the_notes_say_another_word_wrote_them(tmp_path, word) -> None:
    """The notes are the VM's own file: a header naming another program than aw or just makes no row name it
    (review 125)."""
    text = _aw("default").replace(f"written by `{AW} code`", f"written by `{word} code`", 1)
    assert f"written by `{word} code`" in text
    result, _, after, _, _ = _helper(tmp_path, answers=SIGNED_OUT, text=text)
    live = _live(after)
    assert result.returncode == 0 and word not in live, live
    assert "| Claude Code | not signed in: just login alpha --only claude on your machine |" in live
    assert "| GitHub (`gh`) | not signed in: just login alpha --only github on your machine |" in live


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
    assert task["label"] == f"Claude ({AW} code)" and task["env"] == {common.PROGRAM_ENV: AW}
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
