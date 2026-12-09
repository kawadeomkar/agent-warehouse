"""Where a fleet's files and its state are, and that no test reaches the developer's (lib/claude_vm/fleet/paths.py;
docs/architecture/engine/9-fleet.md §16.9).

A checkout drives a fleet of its own, in its `.aw/`, so a new worktree has none and changes nothing; the installed
program drives the one in the computer's config folder; AGENT_WAREHOUSE_HOME moves either, and every test sets it to a
directory of its own. The key that opens the vault is in neither the folder that travels nor the state folder a cleanup
may remove, and only two modules name it. Nothing here touches the developer's folders: every home is a directory the
test made, and the session's guard (tests/unit/conftest.py) fails the run if one of the developer's changed.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import inspect
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import conftest
import harness
import live_kit
import pytest
import yaml
from harness import GIT_ENV, PASSED_ON, repo_files, repo_texts

from claude_vm import route
from claude_vm.fleet import overrides, paths, record, sealed, vaultkey
from claude_vm.runs import job as jobs
from claude_vm.runs import locks

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / "tests" / "check_no_local_files.sh"
VARIABLE = paths.VARIABLE

# The one module that may name the fleet's folders, and the modules that may name the key file: no cleanup, prune or
# sweep elsewhere can then reach the key by its name (docs/architecture/engine/9-fleet.md §16.9).
NAME_THE_FOLDERS = ("lib/claude_vm/fleet/paths.py",)
NAME_THE_KEY = ("lib/claude_vm/fleet/paths.py", "lib/claude_vm/fleet/vaultkey.py")
# The modules beside paths.py that name a variable of the fleet's folders, each in one line of its own that defines a
# constant, and nowhere else in their text: the lines, and why. Each passes the variables on to a run and works
# nothing out of them, which a test of its own holds by the module's syntax.
GIVE_THE_VARIABLE = {
    "lib/claude_vm/cli/mcp_serve.py": (
        (
            'HOME_VARIABLE = "AGENT_WAREHOUSE_HOME"',
            'CONFIG_VARIABLE = "XDG_CONFIG_HOME"',
            'STATE_VARIABLE = "XDG_STATE_HOME"',
        ),
        "the agents' server gives each run it starts the home and the terminal's config and state folders from its"
        " registered arguments, never from its own environment, and names each constant only as a key of the run's"
        " environment: tests/unit/test_aw_mcp_server.py::"
        "test_the_server_gives_the_variables_to_a_run_alone_and_opens_no_file",
    ),
}
FOLDERS = re.compile(
    r"XDG_CONFIG_HOME|XDG_STATE_HOME|AGENT_WAREHOUSE_HOME"
    r"|\.config\W{1,6}agent-warehouse(?![\w-])|\.local\W{1,6}state\W{1,6}agent-warehouse(?![\w-])"
)
# The code that runs on a machine, the one place the folder there is named: paths.ON_A_MACHINE, or its literal,
# followed by a name RESERVED_ON_A_MACHINE reserves, and nothing else.
GUEST = "lib/claude_vm/guest/"
ON_A_MACHINE_NAMED = re.compile(re.escape(paths.ON_A_MACHINE) + r"/(?P<name>[\w.-]+)(?![\w./{$*-])")
# The key file's name, which --vault-key-file is not; the fleet's own package, the one place KEY and OWN are named and
# a removal may reach the key; and the ways a removal is called.
KEY_NAMED = re.compile(r"\bvault-key\b(?!-)")
FLEET = "lib/claude_vm/fleet/"
REMOVES = frozenset({"unlink", "remove", "rmtree", "rmdir"})
# Each module outside fleet/ that reads key_file, with why. A card that writes one adds it here in the same commit
# (E4's engine/init.py, G8's engine/controller_writes.py, and D5 where its reader is outside fleet/).
READ_THE_KEY: dict[str, str] = {
    "lib/claude_vm/engine/controller_writes.py": "the list of what the engine writes on the computer names the key"
    " file's place by the function that gives it, which tests/unit/test_aw_controller_writes.py calls; it opens,"
    " writes and removes nothing",
}


def _checkout(where: Path, *, worktree: bool = False) -> Path:
    """A program root that is a checkout: a justfile and a .git, a folder or, as in a worktree, a file."""
    where.mkdir(parents=True)
    (where / "justfile").write_text("")
    if worktree:
        (where / ".git").write_text("gitdir: /elsewhere\n")
    else:
        (where / ".git").mkdir()
    return where


def _agent_warehouse(where: Path, *, worktree: bool = False) -> Path:
    """A checkout of agent-warehouse: a checkout that holds lib/claude_vm/, as every tree of the project has."""
    _checkout(where, worktree=worktree)
    (where / "lib" / "claude_vm").mkdir(parents=True)
    return where


def _release(data: Path, version: str = "v3.0.0") -> Path:
    """A program root that is an installed release: a clone of its tag, with release.json, in the data folder's
    releases/."""
    where = _checkout(data / "releases" / version)
    (where / "release.json").write_text("{}\n")
    return where


def _environ(tmp_path: Path, **more: str) -> dict:
    """A computer's environment with its home in the test's own directory, and no AGENT_WAREHOUSE_HOME."""
    return {"HOME": str(tmp_path / "user"), **more}


def _installed(tmp_path: Path) -> tuple[Path, Path, Path]:
    user = tmp_path / "user"
    return (
        user / ".config/agent-warehouse",
        user / ".local/state/agent-warehouse",
        user / ".local/share/agent-warehouse",
    )


def _tree(top: Path) -> list[str]:
    return sorted(str(path.relative_to(top)) for path in top.rglob("*"))


# ---------------------------------------------------------------- the three homes ----


@pytest.mark.parametrize("worktree", [False, True])
def test_a_checkout_drives_its_own_aw_folder(tmp_path, worktree) -> None:
    program = _checkout(tmp_path / "checkout", worktree=worktree)
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.how, where.pointer) == (program / ".aw", "checkout", None)
    assert paths.state(where) == program / ".aw" / "state"
    assert paths.key_file(where) == program / ".aw" / "vault-key"
    assert paths.client_file(where) == program / ".aw" / "client.yml"
    assert paths.fleet_dir(where) == program / ".aw" / "fleet"


def test_the_installed_program_drives_the_config_folder_and_keeps_state_and_key_apart(tmp_path) -> None:
    config, state, data = _installed(tmp_path)
    where = paths.home(_release(_installed(tmp_path)[2]), _environ(tmp_path))
    assert (where.root, where.how) == (config, "installed")
    assert (paths.state(where), paths.key_file(where)) == (state, data / "vault-key")
    assert paths.fleet_dir(where) == config / "fleet"


def test_the_installed_program_follows_the_xdg_folders_and_ignores_a_relative_one(tmp_path) -> None:
    xdg = {name: str(tmp_path / name.lower()) for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME")}
    where = paths.home(_release(tmp_path / "xdg_data_home" / "agent-warehouse"), _environ(tmp_path, **xdg))
    assert where.root == tmp_path / "xdg_config_home" / "agent-warehouse"
    assert where.state == tmp_path / "xdg_state_home" / "agent-warehouse"
    assert where.key_file == tmp_path / "xdg_data_home" / "agent-warehouse" / "vault-key"
    # The XDG specification: a relative or empty value is ignored, and the default under the home is used.
    relative = {name: "relative/folder" for name in xdg} | {"XDG_DATA_HOME": ""}
    assert paths.installed(_environ(tmp_path, **relative)) == _installed(tmp_path)


def test_a_release_is_told_by_release_json_before_its_git(tmp_path) -> None:
    # A release is a clone of its tag: a justfile and a .git, which alone would make it a checkout.
    environ = _environ(tmp_path)
    release = _release(_installed(tmp_path)[2])
    assert paths.kind(release, environ) == "installed"
    assert paths.kind(_checkout(tmp_path / "checkout"), environ) == "checkout"
    # Through a link to it, as the link current names it.
    (tmp_path / "current").symlink_to(release)
    assert paths.kind(tmp_path / "current", environ) == "installed"


def test_a_release_json_anywhere_but_a_folder_of_the_data_folder_s_releases_tells_no_release(tmp_path) -> None:
    """review/code/D1.md, finding 10: a checkout that gains a stray release.json stays a checkout and drives its own
    fleet, never the installed program's; nor is a folder beneath a release, or one in a folder not named as a data
    folder is, a release."""
    environ, data = _environ(tmp_path), _installed(tmp_path)[2]
    stray = _checkout(tmp_path / "checkout")
    (stray / "release.json").write_text("{}\n")
    assert paths.kind(stray, environ) == "checkout"
    assert paths.home(stray, environ).root == stray / ".aw"
    beneath = _release(data) / "sub"
    beneath.mkdir()
    (beneath / "release.json").write_text("{}\n")
    assert paths.kind(beneath, environ) is None
    elsewhere = _release(tmp_path / "other-data")
    assert paths.kind(elsewhere, environ) == "checkout"
    shown = _environ(tmp_path, XDG_DATA_HOME=str(tmp_path))
    assert paths.kind(_release(tmp_path / "agent-warehouse"), shown) == "installed"


def test_a_release_is_told_by_the_data_folder_it_sits_in_whatever_xdg_data_home_says(tmp_path) -> None:
    """review/code/H14q.md, finding 4: a release run under another XDG_DATA_HOME is still the installed program, its
    key and its releases the data folder's it sits in; the variable names the data folder of anything else."""
    data = _installed(tmp_path)[2]
    release = _release(data)
    moved = _environ(tmp_path, XDG_DATA_HOME=str(tmp_path / "other"))
    assert paths.kind(release, moved) == "installed" and paths.sitting(release) == data
    assert paths.installed(moved, release)[2] == data
    assert paths.installed(moved)[2] == paths.installed(moved, _checkout(tmp_path / "checkout"))[2]
    assert paths.installed(moved)[2] == tmp_path / "other" / "agent-warehouse"
    assert paths.home(release, moved).key_file == data / "vault-key"
    assert paths.sitting(data / "releases") is None


def test_another_home_is_the_installed_program_s_folder_a_path_lies_in_and_never_the_home_s_own(tmp_path) -> None:
    """Card C42 (X48's X8 and X9: a checkout's LOG_DIR in the installed program's state/logs/ pruned that program's
    log). For a checkout's home, a path in the installed program's config, state or data folder is another home's, by
    the file system's identity, a link's too; the deepest place that holds a path decides, so a home that holds the
    installed folders (HOME itself, as a test's home is) keeps its own state folder and not theirs; and for the
    installed program's own home none of its folders is another's. `L/../logs`, L a link to their `jobs/`, is their
    `logs/`, as the kernel reads it (review 210, finding 1)."""
    config, state, data = _installed(tmp_path)
    environ = _environ(tmp_path)
    program = _checkout(tmp_path / "checkout")
    checkout = paths.home(program, environ)
    for folder in (config, state, data):
        assert paths.another_home(folder / "logs", checkout, environ) == folder
    for own in (checkout.state / "logs", program / ".logs", tmp_path / "elsewhere"):
        assert paths.another_home(own, checkout, environ) is None
    state.mkdir(parents=True)
    (tmp_path / "linked").symlink_to(state)
    assert paths.another_home(tmp_path / "linked" / "logs", checkout, environ) == state
    (state / "jobs").mkdir()
    (tmp_path / "L").symlink_to(state / "jobs")
    assert paths.inside(tmp_path / "L" / ".." / "logs", state)
    assert paths.another_home(tmp_path / "L" / ".." / "logs", checkout, environ) == state
    user = paths.home(program, _environ(tmp_path, **{VARIABLE: str(tmp_path / "user")}))
    assert paths.another_home(state / "logs", user, environ) == state
    assert paths.another_home(user.state / "logs", user, environ) is None
    installed = paths.home(_release(data), environ)
    for folder in (config, state, data):
        assert paths.another_home(folder / "logs", installed, environ) is None


@pytest.mark.parametrize("folder", ["releases", "checkouts"])
def test_a_home_in_the_data_folder_s_releases_or_checkouts_is_refused(tmp_path, folder) -> None:
    """review/code/D18.md, finding 6: aw install replaces a release's folder, and a cleanup removes a checkout's
    environment there; a fleet's files and its key are never kept in either."""
    data = _installed(tmp_path)[2]
    home = data / folder / "v3.0.0" / "fleet-home"
    with pytest.raises(paths.Refused, match=f"is {home}, inside {data / folder}, the installed program's"):
        paths.home(_checkout(tmp_path / "checkout"), _environ(tmp_path, **{VARIABLE: str(home)}))


@pytest.mark.parametrize("program", ["checkout", "release"])
def test_the_variable_outranks_both_and_moves_the_state_and_the_key_with_it(tmp_path, program) -> None:
    root = _checkout(tmp_path / program) if program == "checkout" else _release(_installed(tmp_path)[2])
    # A pointer in the default home's client.yml is not read under the variable.
    default = root / ".aw" if program == "checkout" else _installed(tmp_path)[0]
    default.mkdir(parents=True)
    (default / "client.yml").write_text(f"fleet_home: {tmp_path / 'elsewhere'}\n")
    where = paths.home(root, _environ(tmp_path, **{VARIABLE: str(tmp_path / "fleet-home")}))
    assert (where.root, where.how, where.pointer) == (tmp_path / "fleet-home", "variable", None)
    assert (where.state, where.key_file) == (tmp_path / "fleet-home/state", tmp_path / "fleet-home/vault-key")


def test_the_variable_naming_the_installed_home_keeps_its_state_and_key(tmp_path) -> None:
    # One fleet, one table of jobs and locks, one key: never a key in the config folder, which people publish.
    config, state, data = _installed(tmp_path)
    where = paths.home(_checkout(tmp_path / "checkout"), _environ(tmp_path, **{VARIABLE: str(config) + "/"}))
    assert (where.root, where.state, where.key_file) == (config, state, data / "vault-key")


def test_own_is_the_program_s_default_home_by_identity_and_never_another(tmp_path) -> None:
    """Review 213, finding 1: own tells the dispatch where the variable names no other fleet, the checkout's .aw for a
    checkout and the config folder's for the installed program, however spelled; from a checkout the installed home
    is another fleet, and a program that is neither has no home of its own."""
    config, _, data = _installed(tmp_path)
    checkout, release = _checkout(tmp_path / "checkout"), _release(data)
    (checkout / ".aw").mkdir()
    (tmp_path / "link").symlink_to(checkout / ".aw")
    (tmp_path / "copy").mkdir()

    def own(program: Path, named: Path | str) -> bool:
        environ = _environ(tmp_path, **{VARIABLE: str(named)})
        return paths.own(paths.home(program, environ), program, environ)

    assert own(checkout, checkout / ".aw") and own(checkout, f"{checkout}/.aw/") and own(checkout, tmp_path / "link")
    assert own(release, config) and own(release, f"{config}/")
    assert not own(checkout, config) and not own(release, checkout / ".aw")
    assert not own(checkout, tmp_path / "elsewhere") and not own(tmp_path / "copy", tmp_path / "copy" / ".aw")


def test_the_variable_takes_a_home_folder_and_refuses_a_relative_one(tmp_path) -> None:
    program = _checkout(tmp_path / "checkout")
    assert paths.home(program, _environ(tmp_path, **{VARIABLE: "~/fleet"})).root == tmp_path / "user" / "fleet"
    with pytest.raises(paths.Refused, match="AGENT_WAREHOUSE_HOME is 'fleet', which is not an absolute path"):
        paths.home(program, _environ(tmp_path, **{VARIABLE: "fleet"}))


def test_a_program_that_is_neither_is_refused_with_the_way_out(tmp_path) -> None:
    # A copy with no .git is not a checkout, and never drives the installed program's fleet by default.
    (tmp_path / "copy").mkdir()
    (tmp_path / "copy" / "justfile").write_text("")
    with pytest.raises(paths.Refused, match=f"neither a checkout .* nor an installed release .* set {VARIABLE}"):
        paths.home(tmp_path / "copy", _environ(tmp_path))


def test_a_relative_program_root_is_made_absolute(tmp_path, monkeypatch) -> None:
    program = _checkout(tmp_path / "checkout")
    monkeypatch.chdir(program)
    where = paths.home(".", _environ(tmp_path))
    assert where.root == program / ".aw" and where.root.is_absolute() and paths.kind(".") == "checkout"
    # It stays where it was worked out, whatever the process's folder is later.
    monkeypatch.chdir(tmp_path)
    assert paths.home("checkout", _environ(tmp_path)).root == where.root


def test_no_home_and_no_account_entry_is_refused_not_a_traceback(monkeypatch) -> None:
    # A container run as a uid the password database lacks, with HOME unset or relative.
    import pwd

    def unknown(uid: int):
        raise KeyError(f"getpwuid(): uid not found: {uid}")

    monkeypatch.setattr(pwd, "getpwuid", unknown)
    for environ in ({}, {"HOME": "relative/home"}):
        with pytest.raises(paths.Refused, match="not an absolute path, and this account .* set HOME"):
            paths.installed(environ)


def test_the_installed_home_spelled_through_a_link_keeps_its_state_and_key(tmp_path) -> None:
    # ~/.config is a link into a dotfiles folder, as dotfiles managers make it: the installed program's home spelled
    # by its real path, or a link to it, is still that home, never a fleet whose key sits in the published folder.
    config, state, data = _installed(tmp_path)
    dotfiles = tmp_path / "dotfiles" / "config"
    dotfiles.mkdir(parents=True)
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / ".config").symlink_to(dotfiles)
    (tmp_path / "linked").symlink_to(tmp_path / "user" / ".config")
    program = _checkout(tmp_path / "checkout")
    for spelled in (dotfiles / "agent-warehouse", tmp_path / "linked" / "agent-warehouse"):
        where = paths.home(program, _environ(tmp_path, **{VARIABLE: str(spelled)}))
        assert (where.root, where.state, where.key_file) == (spelled, state, data / "vault-key")
        (program / ".aw").mkdir(exist_ok=True)
        (program / ".aw" / "client.yml").write_text(f"fleet_home: {spelled}\n")
        where = paths.home(program, _environ(tmp_path))
        assert (where.root, where.state, where.key_file) == (spelled, state, data / "vault-key")
    # The run's XDG_CONFIG_HOME spelled otherwise than the shell's that wrote the pointer.
    environ = _environ(tmp_path, XDG_CONFIG_HOME=str(dotfiles))
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    assert (paths.home(program, environ).state, paths.home(program, environ).key_file) == (state, data / "vault-key")


def test_a_home_inside_the_installed_state_folder_is_refused(tmp_path) -> None:
    # A cleanup may remove the state folder: a fleet's files and its key are never kept there (O21).
    config, state, data = _installed(tmp_path)
    program = _checkout(tmp_path / "checkout")
    for inside in (state, state / "second", tmp_path / "user/.local/state/../state/agent-warehouse/third"):
        with pytest.raises(paths.Refused, match=f"{VARIABLE} is .*, inside .*, the installed program's state folder"):
            paths.home(program, _environ(tmp_path, **{VARIABLE: str(inside)}))
    # Through a link, and by fleet_home, too.
    state.mkdir(parents=True)
    (tmp_path / "linked-state").symlink_to(state)
    with pytest.raises(paths.Refused, match=f"{VARIABLE} is .*linked-state/second, inside"):
        paths.home(program, _environ(tmp_path, **{VARIABLE: str(tmp_path / "linked-state" / "second")}))
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {state / 'second'}\n")
    with pytest.raises(paths.Refused, match="client.yml's fleet_home is .*, inside .* state folder"):
        paths.home(program, _environ(tmp_path))
    # A folder beside it is not inside it.
    beside = state.parent / "agent-warehouse-work"
    assert paths.home(program, _environ(tmp_path, **{VARIABLE: str(beside)})).key_file == beside / "vault-key"


def _ignores_case(folder: Path) -> bool:
    """Whether the disk under folder takes a name in another case for the same file, as macOS's does by default."""
    probe = folder / "Case-Probe"
    probe.mkdir()
    try:
        return (folder / "case-probe").exists()
    finally:
        probe.rmdir()


def test_inside_asks_the_file_system_which_folder_each_path_is(tmp_path, monkeypatch) -> None:
    # review/code/D18.md finding 1: a folder is found among a path's parts by its identity, never by the text of either.
    folder = tmp_path / "home" / "state"
    folder.mkdir(parents=True)
    (tmp_path / "linked").symlink_to(tmp_path / "home")
    assert paths.inside(folder, folder) and paths.inside(folder / "jobs" / "one", folder)
    assert paths.inside(tmp_path / "linked" / "state" / "jobs", folder)
    assert not paths.inside(tmp_path / "home" / "state-two", folder) and not paths.inside(tmp_path / "home", folder)
    # Below the deepest part that exists, the names are compared as text, on every disk: nothing there is made yet.
    assert paths.inside(folder / "new" / "x", folder / "new") and not paths.inside(folder / "newer", folder / "new")
    assert not paths.inside(folder / "New" / "x", folder / "new")
    # With links left as written, the link's spelling is still the folder's: only the file system's identity says so.
    monkeypatch.setattr(paths, "_real", lambda path: Path(os.path.abspath(path)))
    assert paths.inside(tmp_path / "linked" / "state" / "jobs", folder)
    assert paths.inside(tmp_path / "linked" / "state" / "not-made" / "x", folder / "not-made")
    assert not paths.inside(tmp_path / "linked" / "elsewhere", folder)


def test_the_fleet_s_own_files_are_told_by_their_place_in_its_home_state_or_key_never_by_a_name(tmp_path) -> None:
    # Review 325's M3: the repository sync refuses what holds says is the fleet's, wherever the home lies; the
    # installed program's three places apart, each spelled through a link.
    config, state, data = tmp_path / "config", tmp_path / "state", tmp_path / "data"
    for folder in (config, state, data):
        folder.mkdir()
    (tmp_path / "spelled").symlink_to(config)
    where = paths.Home(root=tmp_path / "spelled", state=state, key_file=data / "key", how="installed")
    held = [config / "client.yml", tmp_path / "spelled" / "fleet" / "machines.yml", state / "jobs" / "x", data / "key"]
    assert all(paths.holds(where, path) for path in held)
    beside = [data / "key.txt", data / "other", tmp_path / "config-two" / "client.yml", tmp_path / "host.yml"]
    assert not any(paths.holds(where, path) for path in beside)
    assert paths.lies_in(where, tmp_path) and paths.lies_in(where, data) and paths.lies_in(where, config)
    assert not paths.lies_in(where, config / "fleet") and not paths.lies_in(where, tmp_path / "project")
    # Each by its path from the folder, for git; a key's hard link is held, and lies in no folder by a path.
    assert paths.paths_in(where, tmp_path) == ["config", "state", "data/key"] and paths.paths_in(where, config) == ["."]
    assert paths.paths_in(where, tmp_path / "project") == []
    (data / "key").write_text("key\n")
    (tmp_path / "other").mkdir()
    os.link(data / "key", tmp_path / "other" / "k2")
    assert paths.holds(where, tmp_path / "other" / "k2") and not paths.lies_in(where, tmp_path / "other")


def test_the_installed_home_spelled_in_another_case_keeps_its_state_and_key(tmp_path) -> None:
    # review/code/D18.md finding 1: on a disk that ignores case, the installed program's home spelled in another case
    # is still that home, its key in the data folder and never in the config folder people publish.
    if not _ignores_case(tmp_path):
        pytest.skip("the disk here tells names apart by their case (macOS's half: A18's engine job)")
    config, state, data = _installed(tmp_path)
    config.mkdir(parents=True)
    program = _checkout(tmp_path / "checkout")
    for spelled in (
        tmp_path / "user" / ".Config" / "agent-warehouse",
        tmp_path / "USER" / ".config" / "Agent-Warehouse",
    ):
        where = paths.home(program, _environ(tmp_path, **{VARIABLE: str(spelled)}))
        assert (where.root, where.state, where.key_file) == (spelled, state, data / "vault-key")
    # The config folder's own folder not made yet: the part that exists is found by its identity, the rest as text.
    config.rmdir()
    spelled = tmp_path / "user" / ".CONFIG" / "agent-warehouse"
    assert paths.home(program, _environ(tmp_path, **{VARIABLE: str(spelled)})).key_file == data / "vault-key"
    # The run's XDG_CONFIG_HOME in another case than the pointer's.
    config.mkdir()
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    environ = _environ(tmp_path, XDG_CONFIG_HOME=str(tmp_path / "User" / ".Config"))
    assert (paths.home(program, environ).state, paths.home(program, environ).key_file) == (state, data / "vault-key")


def test_a_home_inside_the_state_folder_spelled_in_another_case_is_refused(tmp_path) -> None:
    if not _ignores_case(tmp_path):
        pytest.skip("the disk here tells names apart by their case (macOS's half: A18's engine job)")
    state = _installed(tmp_path)[1]
    program = _checkout(tmp_path / "checkout")
    state.parent.mkdir(parents=True)
    # The state folder not made yet, and then made.
    for made in (False, True):
        if made:
            state.mkdir()
        for spelled in (
            tmp_path / "user/.local/STATE/agent-warehouse/x",
            tmp_path / "User/.Local/state/agent-warehouse",
        ):
            with pytest.raises(paths.Refused, match=f"{VARIABLE} is .*, inside .*, the installed program's state"):
                paths.home(program, _environ(tmp_path, **{VARIABLE: str(spelled)}))


def test_a_named_home_keeps_its_key_at_its_top(tmp_path) -> None:
    # V2-2: a person who names a home chooses where its key lives, a second fleet's beside the config folder included.
    work = tmp_path / "user" / ".config" / "aw-work"
    where = paths.home(_checkout(tmp_path / "checkout"), _environ(tmp_path, **{VARIABLE: "~/.config/aw-work"}))
    assert (where.root, where.state, where.key_file) == (work, work / "state", work / "vault-key")


# ---------------------------------------------------------------- fleet_home ----


def test_fleet_home_points_a_checkout_at_the_installed_home_once(tmp_path) -> None:
    config, state, data = _installed(tmp_path)
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"editor: zed\nfleet_home: {config}\n")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state, where.key_file) == (config, state, data / "vault-key")
    assert (where.how, where.pointer) == ("checkout", program / ".aw" / "client.yml")


def test_fleet_home_points_the_installed_program_at_a_checkout(tmp_path) -> None:
    config = _installed(tmp_path)[0]
    program = _checkout(tmp_path / "checkout")
    config.mkdir(parents=True)
    (config / "client.yml").write_text(f"fleet_home: '{program / '.aw'}'  # the checkout's\n")
    where = paths.home(_release(_installed(tmp_path)[2]), _environ(tmp_path))
    assert (where.root, where.state, where.key_file) == (
        program / ".aw",
        program / ".aw/state",
        program / ".aw/vault-key",
    )
    assert (where.how, where.pointer) == ("installed", config / "client.yml")


def test_fleet_home_is_never_followed_through_a_second_pointer(tmp_path) -> None:
    config = _installed(tmp_path)[0]
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    config.mkdir(parents=True)
    (config / "client.yml").write_text(f"fleet_home: {tmp_path / 'third'}\n")
    with pytest.raises(paths.Refused, match="points again: fleet_home is followed once"):
        paths.home(program, _environ(tmp_path))


# Each form of the fleet_home line, after a line of another key, and the folder it names, or None: as fleet/paths.py
# reads it and as YAML does (fleet/overrides.py's reader of client.yml is held to the same cases).
FLEET_HOME_LINES = [
    ("fleet_home: /fleets/one", "/fleets/one"),
    ('fleet_home: "/fleets/one two"', "/fleets/one two"),
    ("fleet_home: /fleets/one   # the shared one", "/fleets/one"),
    ("fleet_home: /fleets/one#two", "/fleets/one#two"),
    ("fleet_home: ~/fleets/one", "~/fleets/one"),
    ("fleet_home:", None),
    ("fleet_home: ~", None),
    ("fleet_home: null", None),
    ("fleet_home:   # none yet", None),
    ("fleet_home:\ndeploy_code: false", None),
    ("fleet_home:\n# a comment\n\ndeploy_code: false", None),
    ("claude_ssh_options:\n  fleet_home: /nested/under/another/key", None),
    ("# fleet_home: /a/comment", None),
    ("fleet_home:/not/a/key", None),
]
# Each fleet_home a client.yml may not hold, and what the refusal says: more than one path, or a form YAML would read
# as a pointer that the line does not say (its value on the line after the key, a flow mapping).
FLEET_HOME_REFUSED = [
    ("fleet_home: /a\nfleet_home: /b\n", "says fleet_home more than once"),
    ("fleet_home: [/a, /b]\n", "is not one plain path"),
    ("fleet_home: *anchor\n", "is not one plain path"),
    ('fleet_home: "/a\\"b"\n', "is not one plain path"),
    ("fleet_home: fleets/one\n", "which is not an absolute path"),
    ("fleet_home: ''\n", "which is not an absolute path"),
    ("fleet_home:\n  /elsewhere/fleet\n", "is not one plain path"),
    ("fleet_home:   # its value is below\n\n  /elsewhere/fleet\n", "is not one plain path"),
    ("fleet_home:\n- /a\n", "is not one plain path"),
    ("fleet_home:\n  nested: /a\n", "is not one plain path"),
    ("{editor: zed, fleet_home: /elsewhere/fleet}\n", "is one flow mapping"),
    ("# the computer's own\n--- {fleet_home: /elsewhere/fleet}\n", "is one flow mapping"),
    ("{editor: zed,\nfleet_home: /elsewhere/fleet}\n", "is one flow mapping"),
]


@pytest.mark.parametrize(("text", "followed"), FLEET_HOME_LINES)
def test_fleet_home_reads_one_line_as_yaml_does(tmp_path, text, followed) -> None:
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"editor: vscode\n{text}\n")
    environ = _environ(tmp_path)
    expected = Path(followed.replace("~", environ["HOME"], 1)) if followed else program / ".aw"
    assert paths.home(program, environ).root == expected
    # A YAML reader agrees, where the file is YAML at all (a key needs a space after its colon).
    try:
        read = yaml.safe_load((program / ".aw" / "client.yml").read_text()).get("fleet_home")
    except yaml.YAMLError:
        assert text == "fleet_home:/not/a/key"
        return
    assert (read if read is None else read.replace("~", environ["HOME"], 1)) == (str(expected) if followed else None)


@pytest.mark.parametrize(("text", "said"), FLEET_HOME_REFUSED)
def test_fleet_home_refuses_what_is_not_one_absolute_path(tmp_path, text, said) -> None:
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(text)
    with pytest.raises(paths.Refused, match=re.escape(said)):
        paths.home(program, _environ(tmp_path))


def test_a_target_naming_its_own_home_is_no_second_pointer(tmp_path) -> None:
    # As at the default home, a client.yml that names the folder it is in names no other: never "points again".
    config, state, data = _installed(tmp_path)
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    config.mkdir(parents=True)
    (config / "client.yml").write_text(f"editor: zed\nfleet_home: {config}/\n")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state, where.key_file) == (config, state, data / "vault-key")
    assert where.pointer == program / ".aw" / "client.yml"


def test_fleet_home_naming_its_own_home_is_no_pointer(tmp_path) -> None:
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").mkdir()
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {program / '.aw'}/\n")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.pointer) == (program / ".aw", None)


# ---------------------------------------------------------------- no link to another home ----


def _installed_fleet(tmp_path: Path) -> None:
    """The installed program's fleet, made by the program's own writers in the test's own home: its record, a setting,
    its vault sealed to its key in the data folder, and the fleet's lock held once in its state folder; and a host's
    folder and a job's, each with a file."""
    environ = _environ(tmp_path)
    where = paths.home(_release(_installed(tmp_path)[2]), environ)
    record.write(where, record.first(record.new_id()))
    overrides.set(where, "vm_cores", 7, None, overrides.MISSING, environ=environ)
    sealed.create(where, vaultkey.make_key(paths.key_file(where)))
    with locks.exclusive(paths.state(where), "aw vault --rotate"):
        pass
    for folder in (paths.fleet_dir(where) / paths.HOSTS / "pve", paths.jobs_dir(where) / "0123456789abcdef"):
        folder.mkdir(parents=True)
        (folder / "kept").write_text("kept\n")


def _sums(*folders: Path) -> dict[str, str]:
    return {
        str(path): hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "folder"
        for folder in folders
        for path in sorted(folder.rglob("*"))
    }


LINKED = [
    pytest.param(".aw", "config", "", id="aw-to-the-installed-home"),
    pytest.param(".aw/fleet", "config", "fleet", id="fleet-to-the-installed-fleet"),
    pytest.param(".aw/client.yml", "config", "client.yml", id="client-to-the-installed-client"),
    pytest.param(".aw", "state", "", id="aw-to-the-installed-state-folder"),
    pytest.param(".aw", "state", "locks", id="aw-into-the-installed-state-folder"),
    pytest.param(".aw/state", "state", "", id="state-to-the-installed-state-folder"),
    pytest.param(".aw", "data", "", id="aw-to-the-installed-data-folder"),
    pytest.param(".aw/vault-key", "data", "vault-key", id="key-to-the-installed-key"),
    pytest.param(".aw/fleet/hosts", "config", "fleet/hosts", id="hosts-to-the-installed-hosts"),
    pytest.param(".aw/fleet/hosts/pve", "config", "fleet/hosts/pve", id="a-host-to-an-installed-host"),
    pytest.param(".aw/state/jobs", "state", "jobs", id="jobs-to-the-installed-jobs"),
]


@pytest.mark.parametrize(("link", "folder", "below"), LINKED)
def test_a_checkout_s_aw_linked_into_the_installed_program_s_folders_is_refused_before_a_read(
    tmp_path, link, folder, below
) -> None:
    """X48 (F19, F20, X6, X7): a checkout's .aw, a name at its top, or its hosts or jobs (review 211, 4), made a link
    into the installed program's folders read its fleet, opened its vault with its key and put a run's job and lock in
    its state folder, unsaid. fleet_home is the way, which the folder records: the link is refused in one sentence that
    names it and that way, by the file system's identity, before any client.yml is read (the installed one here would
    be refused for its own reason), and so before any verb reads a fleet or makes a job or a lock."""
    _installed_fleet(tmp_path)
    config, state, data = _installed(tmp_path)
    (config / "client.yml").write_text("fleet_home: [read, and, refused]\n")
    before = _sums(config, state, data)
    assert {str(config / "fleet" / "vault.age"), str(state / "locks" / "fleet"), str(data / "vault-key")} <= set(before)
    program = _checkout(tmp_path / "checkout")
    (program / link).parent.mkdir(parents=True, exist_ok=True)
    top = {"config": config, "state": state, "data": data}[folder]
    (program / link).symlink_to(top / below if below else top)
    whose = {"config": "the installed program's home", "state": "the installed program's state folder"}.get(
        folder, "the installed program's data folder"
    )
    real = Path(os.path.realpath(program / link))
    way = (
        f"that fleet from this checkout, write fleet_home: {config}"
        if folder == "config"
        else "a fleet kept elsewhere from this checkout, write fleet_home: /the/folder"
    )
    with pytest.raises(paths.Refused) as refused:
        paths.home(program, _environ(tmp_path))
    assert str(refused.value) == (
        f"{program / link} is a link to {real}, {f'inside {top}, ' if below else ''}{whose}: a checkout's .aw reaches"
        f" no other home through a link, so take it out; to drive {way} in {program / '.aw' / 'client.yml'}"
    )
    assert _sums(config, state, data) == before


def test_a_checkout_s_aw_linked_into_another_checkout_s_home_is_refused_and_fleet_home_reaches_it(tmp_path) -> None:
    """A new worktree has no fleet and changes nothing until init runs there (N-23 C-1): its .aw linked to the first
    checkout's, or its fleet/ to that one's fleet/, would drive the first checkout's fleet unsaid. fleet_home does."""
    first = _agent_warehouse(tmp_path / "first")
    (first / ".aw" / "fleet").mkdir(parents=True)
    second = _checkout(tmp_path / "second", worktree=True)
    client = second / ".aw" / "client.yml"
    way = f"so take it out; to drive that fleet from this checkout, write fleet_home: {first / '.aw'} in {client}"
    (second / ".aw").symlink_to(first / ".aw")
    with pytest.raises(paths.Refused) as refused:
        paths.home(second, _environ(tmp_path))
    assert str(refused.value) == (
        f"{second / '.aw'} is a link to {first / '.aw'}, the home of the checkout {first}: a checkout's .aw reaches no"
        f" other home through a link, {way}"
    )
    (second / ".aw").unlink()
    (second / ".aw").mkdir()
    (second / ".aw" / "fleet").symlink_to(first / ".aw" / "fleet")
    with pytest.raises(paths.Refused) as refused:
        paths.home(second, _environ(tmp_path))
    assert str(refused.value).startswith(
        f"{second / '.aw' / 'fleet'} is a link to {first / '.aw' / 'fleet'}, inside {first / '.aw'}, the home of the"
        f" checkout {first}: "
    )
    assert str(refused.value).endswith(way)
    (second / ".aw" / "fleet").unlink()
    client.write_text(f"fleet_home: {first / '.aw'}\n")
    where = paths.home(second, _environ(tmp_path))
    assert (where.root, where.state, where.pointer) == (first / ".aw", first / ".aw" / "state", client)
    assert paths.home(first, _environ(tmp_path)).root == first / ".aw"


def test_fleet_home_still_reaches_the_installed_home_and_a_link_to_a_folder_of_no_home_is_the_checkout_s_own(
    tmp_path,
) -> None:
    """The refusal is of a link into another home, never of a link: a .aw, or its fleet/, kept in a folder of no home
    (a dotfiles folder, another disk) is the checkout's own, its state and key with it; and fleet_home naming the
    installed home from there still reaches it, said by a changing run (tests/unit/test_aw_cli_parse.py)."""
    _installed_fleet(tmp_path)
    config, state, data = _installed(tmp_path)
    program = _checkout(tmp_path / "checkout")
    kept = tmp_path / "kept" / "fleet-home"
    kept.mkdir(parents=True)
    (program / ".aw").symlink_to(kept)
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state, where.key_file, where.pointer) == (
        program / ".aw",
        program / ".aw" / "state",
        program / ".aw" / "vault-key",
        None,
    )
    (kept / "fleet").symlink_to(tmp_path / "kept" / "fleet")
    assert paths.home(program, _environ(tmp_path)).root == program / ".aw"
    (kept / "client.yml").write_text(f"fleet_home: {config}\n")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state, where.key_file, where.pointer) == (
        config,
        state,
        data / "vault-key",
        program / ".aw" / "client.yml",
    )


def _refusal(program: Path, environ: dict) -> str:
    with pytest.raises(paths.Refused) as refused:
        paths.home(program, environ)
    return str(refused.value)


def test_another_checkout_s_home_is_told_at_each_hop_of_a_link_by_its_identity(tmp_path) -> None:
    """Review 211, 1 (P1): the first checkout's .aw a link to a folder of no home is its own, but a worktree's .aw, or
    its fleet/ or state/, linked through that .aw shares the first's fleet, state and key unsaid, though the last real
    path holds no .aw. Each hop of a link is read from the real folder it is in, and a hop that is another checkout's
    .aw, by its identity, is refused."""
    first = _agent_warehouse(tmp_path / "first")
    kept = tmp_path / "kept" / "fleet-home"
    for name in ("fleet", "state"):
        (kept / name).mkdir(parents=True)
    (first / ".aw").symlink_to(kept)
    assert paths.home(first, _environ(tmp_path)).state == first / ".aw" / "state"
    second = _checkout(tmp_path / "second", worktree=True)
    client = second / ".aw" / "client.yml"
    way = f"so take it out; to drive that fleet from this checkout, write fleet_home: {first / '.aw'} in {client}"
    (second / ".aw").symlink_to(first / ".aw")
    assert _refusal(second, _environ(tmp_path)) == (
        f"{second / '.aw'} is a link to {kept}, the home of the checkout {first}: a checkout's .aw reaches no other"
        f" home through a link, {way}"
    )
    (second / ".aw").unlink()
    (second / ".aw").mkdir()
    for name in ("fleet", "state"):
        (second / ".aw" / name).symlink_to(first / ".aw" / name)
        assert _refusal(second, _environ(tmp_path)) == (
            f"{second / '.aw' / name} is a link to {kept / name}, inside {first / '.aw'}, the home of the checkout"
            f" {first}: a checkout's .aw reaches no other home through a link, {way}"
        )
        (second / ".aw" / name).unlink()
    (second / ".aw" / "state").symlink_to("../../first/.aw/state")
    assert _refusal(second, _environ(tmp_path)).endswith(way)
    (second / ".aw" / "state").unlink()
    assert paths.home(second, _environ(tmp_path)).state == second / ".aw" / "state"


def test_another_checkout_s_home_spelled_in_another_case_is_its_home(tmp_path) -> None:
    """Review 211, 1: on a disk that ignores case, first/.AW is first/.aw, so a link to it is refused as one to it."""
    if not _ignores_case(tmp_path):
        pytest.skip("the disk here tells names apart by their case (macOS's half: A18's engine job)")
    first = _agent_warehouse(tmp_path / "first")
    (first / ".aw" / "fleet").mkdir(parents=True)
    second = _checkout(tmp_path / "second", worktree=True)
    (second / ".aw").symlink_to(first / ".AW")
    assert f", the home of the checkout {first}: " in _refusal(second, _environ(tmp_path))


def test_aw_home_naming_a_checkout_s_aw_is_held_as_the_checkout_is_and_so_is_the_agents_server_s_run(
    tmp_path,
) -> None:
    """Review 211, 2 (P2): aw mcp registers a checkout's .aw as the fleet's home, and every run of the agents' server
    takes it as AGENT_WAREHOUSE_HOME: a .aw linked to the installed home after the registration took its state folder
    and key, unsaid. Where the variable names a checkout's .aw, that .aw is held as the checkout's road holds it."""
    from claude_vm.cli import mcp_serve
    from claude_vm.mcp.config import Config

    _installed_fleet(tmp_path)
    config, state, data = _installed(tmp_path)
    before = _sums(config, state, data)
    program = _agent_warehouse(tmp_path / "checkout")
    (program / ".aw").symlink_to(config)
    sentence = (
        f"{program / '.aw'} is a link to {config}, the installed program's home: a checkout's .aw reaches no other home"
        f" through a link, so take it out; to drive that fleet from this checkout, write fleet_home: {config} in"
        f" {program / '.aw' / 'client.yml'}"
    )
    assert _refusal(program, _environ(tmp_path, **{VARIABLE: str(program / ".aw")})) == sentence
    registered = mcp_serve.Registered(str(program / "aw"), str(program / ".aw"), str(program / ".aw" / "state"))
    told = Config(program, "python3", "just", "uv", "/usr/bin:/bin", str(tmp_path / "user"))
    run = mcp_serve.Program(registered).env(told, {})
    assert run[VARIABLE] == str(program / ".aw")
    assert _refusal(program, run) == sentence
    assert _sums(config, state, data) == before
    (program / ".aw").unlink()
    (program / ".aw").mkdir()
    assert paths.home(program, run).state == program / ".aw" / "state"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.symlink_to(config)
    assert paths.home(program, _environ(tmp_path, **{VARIABLE: str(elsewhere)})).state == state


def test_the_installed_home_linked_to_a_checkout_s_real_aw_is_one_fleet_that_two_programs_drive(tmp_path) -> None:
    """Review 211, 3 (P4): only a place that is, or goes through, a link is refused. The installed home made a link to
    a checkout's real .aw is one fleet that both programs drive, sharing its state folder and key, and fleet_home
    naming it passes; a checkout kept inside the installed data folder, its .aw a real folder, keeps its own."""
    config, state, data = _installed(tmp_path)
    program = _checkout(tmp_path / "checkout")
    (program / ".aw" / "fleet").mkdir(parents=True)
    config.parent.mkdir(parents=True)
    config.symlink_to(program / ".aw")
    shared = (program / ".aw", state, data / "vault-key")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state, where.key_file, where.pointer) == (*shared, None)
    installed = paths.home(_release(data), _environ(tmp_path))
    assert (installed.state, installed.key_file) == shared[1:]
    (program / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    assert paths.home(program, _environ(tmp_path)).state == state
    inner = _checkout(data / "kept" / "checkout")
    (inner / ".aw").mkdir()
    where = paths.home(inner, _environ(tmp_path))
    assert (where.root, where.state, where.key_file) == (
        inner / ".aw",
        inner / ".aw" / "state",
        inner / ".aw" / "vault-key",
    )


def test_a_aw_in_a_project_that_is_no_checkout_of_agent_warehouse_is_no_checkout_s_home(tmp_path) -> None:
    """Review 211, 5 (P5): a .aw folder kept in a project of the person's own, a justfile and a .git but no
    agent-warehouse, is a folder of no home, so a .aw linked to it is the checkout's own; once that project is a
    checkout of agent-warehouse, the same link is refused."""
    project = _checkout(tmp_path / "project")
    (project / ".aw" / "fleet").mkdir(parents=True)
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").symlink_to(project / ".aw")
    where = paths.home(program, _environ(tmp_path))
    assert (where.root, where.state) == (program / ".aw", program / ".aw" / "state")
    (project / "lib" / "claude_vm").mkdir(parents=True)
    assert _refusal(program, _environ(tmp_path)).startswith(
        f"{program / '.aw'} is a link to {project / '.aw'}, the home of the checkout {project}: "
    )


def test_this_checkout_is_told_by_its_identity_however_its_root_is_spelled(tmp_path) -> None:
    """Review 211, 6: a link in a checkout's .aw to its own .aw passes this checkout's .aw at a hop, and that is no
    other checkout's, though the program's root is spelled by a link to it: told by identity, never by text."""
    program = _agent_warehouse(tmp_path / "checkout")
    (program / ".aw" / "state-kept").mkdir(parents=True)
    (program / ".aw" / "state").symlink_to(program / ".aw" / "state-kept")
    spelled = tmp_path / "spelled"
    spelled.symlink_to(program)
    assert paths.home(spelled, _environ(tmp_path)).root == spelled / ".aw"
    assert paths.home(spelled, _environ(tmp_path, **{VARIABLE: str(spelled / ".aw")})).root == spelled / ".aw"


def test_the_fleet_home_line_the_refusal_names_is_read_back_whole_where_its_path_holds_a_comment_mark(tmp_path) -> None:
    """Review 211, 7 (P7): a fleet_home line whose path holds " #" is read up to the #, so the line the sentence names,
    written as said, made a new home there. The sentence quotes it where a plain value would not be read back whole."""
    user = tmp_path / "my #1" / "user"
    environ = {"HOME": str(user)}
    config = user / ".config" / "agent-warehouse"
    (config / "fleet").mkdir(parents=True)
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").symlink_to(config)
    client = program / ".aw" / "client.yml"
    said = _refusal(program, environ)
    assert said.endswith(f"write fleet_home: '{config}' in {client}")
    (program / ".aw").unlink()
    (program / ".aw").mkdir()
    client.write_text(said.rpartition("write ")[2].rpartition(f" in {client}")[0] + "\n")
    where = paths.home(program, environ)
    assert (where.root, where.state) == (config, user / ".local" / "state" / "agent-warehouse")


def _resolved(path: Path) -> Path:
    return Path(os.path.realpath(path))


def test_a_link_inside_this_checkout_s_own_aw_that_stays_inside_it_reaches_no_other_home(tmp_path) -> None:
    """Review 215, 1 (H3, H4, K2): where .aw is no link, a link inside it that stays inside it reaches no other home,
    though the installed home is a link to that .aw or the checkout lies in the installed data folder: it was refused
    with "take it out" and a way out that could not pass. A link that leaves .aw for an installed folder (K4), and
    another checkout's .aw linked to the installed home (K5), are still refused."""
    config, state, data = _installed(tmp_path)
    environ = _environ(tmp_path)
    program = _checkout(tmp_path / "checkout")
    aw = program / ".aw"
    (aw / "fleets" / "a").mkdir(parents=True)
    config.parent.mkdir(parents=True)
    config.symlink_to(aw)
    (aw / "fleet").symlink_to("fleets/a")
    shared = (aw, state, data / "vault-key")
    where = paths.home(program, environ)
    assert (where.root, where.state, where.key_file) == shared
    (aw / "client.yml").write_text(f"fleet_home: {config}\n")
    where = paths.home(program, environ)
    assert (where.root, where.state, where.key_file) == shared
    installed = paths.home(_release(data), environ)
    assert (installed.state, installed.key_file) == shared[1:]
    state.mkdir(parents=True)
    (aw / "state").symlink_to(state)
    assert _refusal(program, environ).startswith(
        f"{aw / 'state'} is a link to {_resolved(state)}, the installed program's state folder: "
    )
    (aw / "state").unlink()
    second = _checkout(tmp_path / "second", worktree=True)
    (second / ".aw").symlink_to(config)
    assert _refusal(second, environ).startswith(
        f"{second / '.aw'} is a link to {_resolved(aw)}, the installed program's home: "
    )
    inner = _checkout(data / "kept" / "checkout")
    (inner / ".aw" / "fleets" / "a").mkdir(parents=True)
    (inner / ".aw" / "fleet").symlink_to("fleets/a")
    where = paths.home(inner, environ)
    assert (where.root, where.state, where.key_file) == (
        inner / ".aw",
        inner / ".aw" / "state",
        inner / ".aw" / "vault-key",
    )


def test_another_checkout_is_told_by_lib_claude_vm_so_a_checkout_at_2x_keeps_its_home(tmp_path) -> None:
    """Review 215, 2 (C1, K6): git leaves a checkout's .aw, the fleet the new engine made there, where it is when the
    tree is switched to one without fleet/paths.py (today's 2.x, an older commit), and a worktree's .aw linked to it
    drove that fleet, its state and its key, unsaid. Another checkout is told by lib/claude_vm/, which every tree of
    the project holds and a project of the person's own does not."""
    environ = _environ(tmp_path)
    old = _checkout(tmp_path / "old")
    (old / "lib" / "claude_vm").mkdir(parents=True)
    (old / "lib" / "claude_vm" / "route.py").write_text("")
    mine = paths.home(old, environ)
    record.write(mine, record.first(record.new_id()))
    sealed.create(mine, vaultkey.make_key(paths.key_file(mine)))
    with locks.exclusive(paths.state(mine), "aw vault --rotate"):
        pass
    before = _sums(old / ".aw")
    worktree = _checkout(tmp_path / "worktree", worktree=True)
    (worktree / ".aw").symlink_to(old / ".aw")
    assert _refusal(worktree, environ).startswith(
        f"{worktree / '.aw'} is a link to {_resolved(old / '.aw')}, the home of the checkout {_resolved(old)}: "
    )
    assert _sums(old / ".aw") == before


def test_a_link_below_the_places_is_never_followed_by_the_fleet_s_readers(tmp_path) -> None:
    """Review 215, 3 (D1, D2, D3): fleet.json linked to the installed one made the checkout's record name the installed
    fleet, which init takes as its own, and a job's folder linked to an installed job's let aw cancel write into its
    record. Neither reader follows a link, as the settings' and the key's do not: the record is refused, the job's
    folder is refused by find and passed over by listed; a linked vault.age opens with no key of the checkout's."""
    _installed_fleet(tmp_path)
    config, state, data = _installed(tmp_path)
    job = "0123456789abcdef"
    (state / "jobs" / job / "job.json").write_text('{"started": 1.0}\n')
    before = _sums(config, state, data)
    program = _checkout(tmp_path / "checkout")
    where = paths.home(program, _environ(tmp_path))
    paths.fleet_dir(where).mkdir(parents=True)
    for name in ("fleet.json", "vault.age"):
        (paths.fleet_dir(where) / name).symlink_to(config / "fleet" / name)
    paths.jobs_dir(where).mkdir(parents=True)
    (paths.jobs_dir(where) / job).symlink_to(state / "jobs" / job)
    assert paths.home(program, _environ(tmp_path)) == where
    with pytest.raises(record.Unreadable) as refused:
        record.read(where)
    assert str(refused.value) == (
        f"error: {record.path(where)} is a link, which is never followed: put the fleet's record itself there"
    )
    with pytest.raises(OSError, match=r"is a link, which is never followed: no job is read through it\Z"):
        jobs.find(paths.jobs_dir(where), job)
    assert jobs.listed(paths.jobs_dir(where)) == []
    with pytest.raises(sealed.Refused):
        sealed.read(where, vaultkey.make_key(paths.key_file(where)))
    assert _sums(config, state, data) == before


def test_fleet_home_naming_another_checkout_s_aw_is_held_as_the_variable_naming_it_is(tmp_path) -> None:
    """Review 215, 4 (E1, E2, E3): a checkout's .aw linked to the installed home is refused on its own run and under
    the variable, but fleet_home naming it from another checkout took the installed state folder and key. The
    pointer's target is held as the variable's is."""
    _installed_fleet(tmp_path)
    config, state, data = _installed(tmp_path)
    before = _sums(config, state, data)
    first = _agent_warehouse(tmp_path / "first")
    (first / ".aw").symlink_to(config)
    sentence = _refusal(first, _environ(tmp_path))
    assert sentence.startswith(f"{first / '.aw'} is a link to {_resolved(config)}, the installed program's home: ")
    assert _refusal(first, _environ(tmp_path, **{VARIABLE: str(first / ".aw")})) == sentence
    second = _agent_warehouse(tmp_path / "second", worktree=True)
    (second / ".aw").mkdir()
    (second / ".aw" / "client.yml").write_text(f"fleet_home: {first / '.aw'}\n")
    assert _refusal(second, _environ(tmp_path)) == sentence
    assert _sums(config, state, data) == before


def test_the_walk_follows_the_links_the_kernel_does_and_refuses_a_loop_where_it_is_cut(tmp_path, monkeypatch) -> None:
    """Review 215, 5 and 6 (B, A1, A2): the walk was cut at 256 names, unsaid, so 30 links through deep folders, which
    the kernel follows to another checkout's .aw, passed it unseen; and no test made a loop, so a walk with no bound
    went untold. It counts the links as Linux does, 40, and refuses where it is cut."""
    environ = _environ(tmp_path)
    first = _agent_warehouse(tmp_path / "first")
    (first / ".aw" / "fleet").mkdir(parents=True)
    second = _checkout(tmp_path / "second", worktree=True)
    deep = tmp_path.joinpath("deep", *(f"d{at}" for at in range(12)))
    deep.mkdir(parents=True)
    last = first / ".aw"
    for at in range(30):
        (deep / f"l{at}").symlink_to(last)
        last = deep / f"l{at}"
    (second / ".aw").symlink_to(last)
    assert os.path.samefile(second / ".aw", first / ".aw")
    assert f", the home of the checkout {_resolved(first)}: " in _refusal(second, environ)
    (second / ".aw").unlink()
    read, followed = os.readlink, []

    def counted(path):
        followed.append(path)
        assert len(followed) < 1000, "the walk follows a loop of links with no end"
        return read(path)

    monkeypatch.setattr(paths.os, "readlink", counted)
    cut = (
        f"{_resolved(second) / '.aw'} goes through more than 40 links, more than the file system follows: a checkout's"
        " .aw reaches its fleet through none of them, so take them out"
    )
    (second / ".aw").symlink_to(".aw")
    assert _refusal(second, environ) == cut
    (second / ".aw").unlink()
    (second / "x").symlink_to(".aw")
    (second / ".aw").symlink_to("x")
    followed.clear()
    assert _refusal(second, environ) == cut


def test_dot_dot_after_a_link_is_walked_as_the_kernel_walks_it(tmp_path) -> None:
    """Review 215, 6 (G1): L/../.aw, L a link to first/sub, is first/.aw to the kernel, never this checkout's .aw as
    the text made normal would read it."""
    first = _agent_warehouse(tmp_path / "first")
    (first / "sub").mkdir()
    (first / ".aw" / "fleet").mkdir(parents=True)
    second = _checkout(tmp_path / "second", worktree=True)
    (second / "L").symlink_to(first / "sub")
    (second / ".aw").symlink_to("L/../.aw")
    assert os.path.samefile(second / ".aw", first / ".aw")
    assert _refusal(second, _environ(tmp_path)).startswith(
        f"{second / '.aw'} is a link to {_resolved(first / '.aw')}, the home of the checkout {_resolved(first)}: "
    )


def test_the_variable_naming_a_checkout_s_aw_that_links_to_itself_is_that_checkout_s_own(tmp_path) -> None:
    """Review 215, 6: under the variable, the .aw it names is held as its own checkout's, never as the running
    program's: a link in it that passes that .aw is no other checkout's home."""
    first = _agent_warehouse(tmp_path / "first")
    (first / ".aw" / "fleets" / "a").mkdir(parents=True)
    (first / ".aw" / "fleet").symlink_to(first / ".aw" / "fleets" / "a")
    second = _agent_warehouse(tmp_path / "second", worktree=True)
    where = paths.home(second, _environ(tmp_path, **{VARIABLE: str(first / ".aw")}))
    assert (where.root, where.state) == (first / ".aw", first / ".aw" / "state")
    assert paths.home(first, _environ(tmp_path)).root == first / ".aw"


def test_a_link_to_another_checkout_s_aw_not_there_yet_is_refused_by_its_name(tmp_path) -> None:
    """Review 215, 6 (B5): a .aw not made yet has no identity to be told by; its name in a checkout of agent-warehouse
    tells it, so the first init through the link would make that checkout's home."""
    later = _agent_warehouse(tmp_path / "later")
    second = _checkout(tmp_path / "second", worktree=True)
    (second / ".aw").symlink_to(later / ".aw")
    assert _refusal(second, _environ(tmp_path)).startswith(
        f"{second / '.aw'} is a link to {_resolved(later) / '.aw'}, the home of the checkout {_resolved(later)}: "
    )


def test_a_checkout_that_cannot_be_told_is_taken_for_one_so_the_link_is_refused(tmp_path, monkeypatch) -> None:
    """Review 215, 8: Python 3.13's Path.is_file raises where a folder's mode forbids the look, where 3.14 says no
    file, so a link through such a folder to a .aw raised a bare error from home. A checkout that cannot be told is
    taken for one, which refuses and so fails safe."""
    other = _checkout(tmp_path / "other")
    (other / ".aw").mkdir()
    program = _checkout(tmp_path / "checkout")
    (program / ".aw").symlink_to(other / ".aw")
    told = paths.kind

    def forbidden(root, environ=None):
        if _resolved(root) == _resolved(other):
            raise PermissionError(13, "Permission denied", str(root))
        return told(root, environ)

    monkeypatch.setattr(paths, "kind", forbidden)
    assert _refusal(program, _environ(tmp_path)).startswith(
        f"{program / '.aw'} is a link to {_resolved(other / '.aw')}, the home of the checkout {_resolved(other)}: "
    )


# ---------------------------------------------------------------- reads only ----


def test_a_new_worktree_has_no_folder_and_a_read_makes_none(tmp_path) -> None:
    program = _checkout(tmp_path / "checkout", worktree=True)
    before = _tree(tmp_path)
    for environ in (_environ(tmp_path), _environ(tmp_path, **{VARIABLE: str(tmp_path / "moved")})):
        where = paths.home(program, environ)
        for function in (
            paths.state,
            paths.key_file,
            paths.fleet_dir,
            paths.client_file,
            paths.jobs_dir,
            paths.locks_dir,
            paths.logs_dir,
            paths.status_cache,
        ):
            function(where)
        paths.installed(environ)
        paths.control_dir(environ)
    assert _tree(tmp_path) == before
    assert not (program / ".aw").exists()


# ---------------------------------------------------------------- the key file ----


def _homes(tmp_path: Path) -> dict[str, paths.Home]:
    """Every way to a home: a checkout's, the variable's, the installed program's, and each fleet_home pointer."""
    config = _installed(tmp_path)[0]
    checkout, pointing = _checkout(tmp_path / "checkout"), _checkout(tmp_path / "pointing")
    (pointing / ".aw").mkdir()
    (pointing / ".aw" / "client.yml").write_text(f"fleet_home: {config}\n")
    release = _release(_installed(tmp_path)[2])
    environ = _environ(tmp_path)
    homes = {
        "checkout": paths.home(checkout, environ),
        "variable": paths.home(checkout, _environ(tmp_path, **{VARIABLE: str(tmp_path / "moved")})),
        "installed": paths.home(release, environ),
        "checkout to installed": paths.home(pointing, environ),
    }
    config.mkdir(parents=True)
    (config / "client.yml").write_text(f"fleet_home: {checkout / '.aw'}\n")
    homes["installed to checkout"] = paths.home(release, environ)
    return homes


def test_the_key_file_is_at_the_top_of_the_home_or_in_the_data_folder(tmp_path) -> None:
    homes = _homes(tmp_path)
    data = _installed(tmp_path)[2]
    assert {name: paths.key_file(where) for name, where in homes.items()} == {
        "checkout": tmp_path / "checkout/.aw/vault-key",
        "variable": tmp_path / "moved/vault-key",
        "installed": data / "vault-key",
        "checkout to installed": data / "vault-key",
        "installed to checkout": tmp_path / "checkout/.aw/vault-key",
    }


def test_no_folder_that_travels_or_that_a_cleanup_may_remove_holds_the_key(tmp_path) -> None:
    for name, where in _homes(tmp_path).items():
        key = paths.key_file(where)
        cleaned = [paths.fleet_dir(where), paths.state(where)] + [
            function(where) for function in (paths.jobs_dir, paths.locks_dir, paths.logs_dir, paths.status_cache)
        ]
        assert [folder for folder in cleaned if key.is_relative_to(folder)] == [], name
        assert not paths.fleet_dir(where).is_relative_to(paths.state(where)), name


def test_the_names_beneath_the_state_folder(tmp_path) -> None:
    for where in _homes(tmp_path).values():
        state = paths.state(where)
        names = (paths.jobs_dir, paths.locks_dir, paths.logs_dir, paths.status_cache, paths.computer_file)
        assert [function(where) for function in names] == [state / name for name in paths.BENEATH_STATE]


def test_two_fleets_share_no_state_folder(tmp_path) -> None:
    environ = _environ(tmp_path)
    one, two = (paths.home(_checkout(tmp_path / name), environ) for name in ("one", "two"))
    assert paths.locks_dir(one) != paths.locks_dir(two) and paths.jobs_dir(one) != paths.jobs_dir(two)


# ---------------------------------------------------------------- the control directory ----


def test_the_control_directory_is_the_hops_own_and_every_fleets(tmp_path) -> None:
    environ = _environ(tmp_path)
    default = inspect.signature(route.hop_settings).parameters["control_dir"].default
    assert paths.control_dir(environ) == Path(default.replace("~", environ["HOME"], 1))
    # The same for every fleet: it takes no home.
    assert list(inspect.signature(paths.control_dir).parameters) == ["environ"]


# ---------------------------------------------------------------- the names ----


def test_own_and_the_names_reserved_on_a_machine_never_meet() -> None:
    own = (*paths.OWN, *paths.BENEATH_STATE)
    assert len(set(own)) == len(own) and not set(own) & set(paths.RESERVED_ON_A_MACHINE)
    for name in own:
        for reserved in paths.RESERVED_ON_A_MACHINE:
            assert not fnmatch.fnmatchcase(name, reserved), (name, reserved)
            assert not fnmatch.fnmatchcase(reserved, name), (name, reserved)


def test_every_file_a_role_writes_into_the_folder_on_a_machine_is_reserved() -> None:
    # The installed program's home is ~/.config/agent-warehouse/, where today's roles keep a sign-in's files on every
    # machine the product configured: a new one there is reserved, or a later installed program could take it.
    written = {}
    for role, folder in (("claude_code", "claude_code_login_dir"), ("github_projects", "github_projects_state_dir")):
        values = yaml.safe_load((REPO / "roles" / role / "vars" / "main.yml").read_text())
        assert values[folder].endswith(paths.ON_A_MACHINE.removeprefix("~")), (role, values[folder])
        written[role] = {
            name
            for _, text in repo_texts("roles", "playbooks")
            for name in re.findall(rf"{{{{ {folder} }}}}/([^\"'\s]+)", text)
        }
    assert written == {
        "claude_code": {f"claude-login.{end}" for end in ("out", "in", "pid", "run", "browser", "page", "forward.pid")},
        "github_projects": {"gh-login", "gh-login.out", "gh-login.pid", "gh-device-login"},
    }
    unreserved = [
        name
        for names in written.values()
        for name in names
        if not any(fnmatch.fnmatchcase(name, reserved) for reserved in paths.RESERVED_ON_A_MACHINE)
    ]
    assert unreserved == [], "reserve each in paths.RESERVED_ON_A_MACHINE"


# ---------------------------------------------------------------- who names them ----


def _engine_texts() -> list[tuple[str, str]]:
    """lib/claude_vm/ and tools/aw*, each file's text, new files included."""
    found = []
    for path in repo_files("lib/claude_vm", "tools", untracked=True):
        rel = str(path.relative_to(REPO))
        if rel.startswith("lib/claude_vm/") or rel.startswith("tools/aw"):
            try:
                found.append((rel, path.read_text(encoding="utf-8")))
            except UnicodeDecodeError:
                continue
    return found


def _reserved(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, reserved) for reserved in paths.RESERVED_ON_A_MACHINE)


def _parents(tree: ast.AST) -> dict[int, ast.AST]:
    return {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _text(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _joined_to(node: ast.AST, up: dict[int, ast.AST]) -> str | None:
    """The one name joined to the folder node stands for, in the four ways to join one: folder + "/name",
    f"{folder}/name", PurePosixPath(folder) / "name", or a join(folder, "name"); None for any other use."""
    parent = up.get(id(node))
    if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Add) and parent.left is node:
        joined = _text(parent.right)
        return joined[1:] if joined and joined.startswith("/") else None
    if isinstance(parent, ast.FormattedValue) and parent.conversion == -1 and parent.format_spec is None:
        whole = up.get(id(parent))
        if isinstance(whole, ast.JoinedStr) and len(whole.values) == 2 and whole.values[0] is parent:
            joined = _text(whole.values[1])
            return joined[1:] if joined and joined.startswith("/") else None
        return None
    if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node and not parent.keywords:
        called = parent.func.attr if isinstance(parent.func, ast.Attribute) else getattr(parent.func, "id", None)
        if called == "join" and len(parent.args) == 2:
            return _text(parent.args[1])
        divided = up.get(id(parent))
        if len(parent.args) == 1 and isinstance(divided, ast.BinOp) and isinstance(divided.op, ast.Div):
            return _text(divided.right) if divided.left is parent else None
    return None


def _on_a_machine_misused(text: str) -> list[int]:
    """The lines where paths.ON_A_MACHINE is used other than joined to one reserved name, by Python's syntax tree;
    in a file that is not Python, every line that names it."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [number for number, line in enumerate(text.splitlines(), 1) if "ON_A_MACHINE" in line]
    up = _parents(tree)
    names = {"ON_A_MACHINE"} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name == "ON_A_MACHINE" and alias.asname
    }
    lines = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and node.id in names) or (
            isinstance(node, ast.Attribute) and node.attr == "ON_A_MACHINE"
        ):
            joined = _joined_to(node, up)
            if joined is None or "/" in joined or not _reserved(joined):
                lines.append(node.lineno)
    return lines


def _folder_problems(rel: str, text: str) -> list[str]:
    """What a file of the new engine names of the fleet's folders, where only paths.py names them, and of the folder
    on a machine other than as guest/ may."""
    if rel in NAME_THE_FOLDERS:
        return []
    problems, rest = [], text
    if rel in GIVE_THE_VARIABLE:
        defined = GIVE_THE_VARIABLE[rel][0]
        rest = "\n".join(line for line in text.splitlines() if line not in defined)
    if rel.startswith(GUEST):
        rest = ON_A_MACHINE_NAMED.sub(lambda found: "" if _reserved(found["name"]) else found[0], text)
        problems += [f"line {line}: ON_A_MACHINE not before one reserved name" for line in _on_a_machine_misused(text)]
    elif re.search(r"\bON_A_MACHINE\b", text):
        problems.append("ON_A_MACHINE outside guest/")
    if FOLDERS.search(rest):
        problems.append(f"names {FOLDERS.search(rest)[0]!r}")
    return problems


def _key_problems(rel: str, text: str, readers: Mapping[str, str] = READ_THE_KEY) -> set[str]:
    """What a file of the new engine does that could reach the key file: "the name", which only paths.py and
    vaultkey.py say; and outside fleet/, "KEY or OWN" named, "a removal" that reaches key_file, KEY or OWN, and "a
    read" of key_file by a module readers does not list."""
    found = set() if rel in NAME_THE_KEY or not KEY_NAMED.search(text) else {"the name"}
    if rel.startswith(FLEET):
        return found
    try:
        tree = ast.parse(text)
    except SyntaxError:
        found |= {"KEY or OWN"} if re.search(r"\bpaths\.(?:KEY|OWN)\b", text) else set()
        found |= {"a read"} if re.search(r"\bkey_file\b", text) and rel not in readers else set()
        return found
    # The names the paths module, its KEY and OWN, and its key_file are known by here, as imported.
    modules, constants, readings = {"paths"}, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.asname for alias in node.names if alias.asname and alias.name.endswith("paths")}
        elif isinstance(node, ast.ImportFrom):
            from_paths = (node.module or "").endswith("paths")
            for alias in node.names:
                if alias.name == "paths":
                    modules.add(alias.asname or alias.name)
                elif from_paths and alias.name in ("KEY", "OWN"):
                    constants.add(alias.asname or alias.name)
                    found.add("KEY or OWN")
                elif from_paths and alias.name == "key_file":
                    readings.add(alias.asname or alias.name)
                    found.add("a read")

    def direct(node: ast.AST) -> str | None:
        """ "KEY or OWN" for the paths module's, "a read" for a key_file (a Home's, the paths module's, a call of
        one), each also by the name it was imported as; None for anything else."""
        if isinstance(node, ast.Attribute) and node.attr == "key_file":
            return "a read"
        if isinstance(node, ast.Attribute) and node.attr in ("KEY", "OWN"):
            value = node.value
            if (isinstance(value, ast.Name) and value.id in modules) or (
                isinstance(value, ast.Attribute) and value.attr == "paths"
            ):
                return "KEY or OWN"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "key_file":
            return "a read"
        if isinstance(node, ast.Name):
            return "KEY or OWN" if node.id in constants else "a read" if node.id in readings else None
        return None

    found |= {kind for node in ast.walk(tree) if (kind := direct(node))}
    # What reaches the key: those, and every name bound from them, through an assignment, a loop or a with.
    tainted: set[str] = set()

    def reaches(node: ast.AST | None) -> bool:
        return node is not None and any(
            direct(part) or (isinstance(part, ast.Name) and part.id in tainted) for part in ast.walk(node)
        )

    bindings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            bindings += [(target, node.value) for target in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            bindings.append((node.target, node.value))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            bindings.append((node.target, node.iter))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            bindings.append((node.optional_vars, node.context_expr))
    while True:
        more = {
            part.id
            for target, value in bindings
            if reaches(value)
            for part in ast.walk(target)
            if isinstance(part, ast.Name) and part.id not in tainted
        }
        if not more:
            break
        tainted |= more
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
            given = [*node.args, *(keyword.value for keyword in node.keywords), receiver]
            if called in REMOVES and any(reaches(part) for part in given):
                found.add("a removal")
    if "a read" in found and rel in readers:
        found.discard("a read")
    return found


def test_only_paths_names_the_fleets_folders() -> None:
    texts = _engine_texts()
    assert len(texts) > 80 and "tools/aw" in dict(texts), len(texts)
    assert FOLDERS.search(dict(texts)[NAME_THE_FOLDERS[0]]), "the scan finds the folders where they are named"
    found = {rel: problems for rel, text in texts if (problems := _folder_problems(rel, text))}
    assert found == {}, "ask fleet/paths.py where they are; on a machine, paths.ON_A_MACHINE + a reserved name"


def test_only_paths_and_vaultkey_name_the_key_file_and_nothing_outside_fleet_removes_it() -> None:
    texts = dict(_engine_texts())
    assert KEY_NAMED.search(texts[NAME_THE_KEY[0]]), "the scan finds the key's name where it is named"
    found = {rel: problems for rel, text in texts.items() if (problems := _key_problems(rel, text))}
    assert found == {}, "the key file is reached through fleet/ alone, or by a reader READ_THE_KEY lists"
    # Each reader listed is outside fleet/, exists, and reads the key: the list holds no stale line.
    assert {rel: _key_problems(rel, texts.get(rel, ""), readers={}) for rel in READ_THE_KEY} == {
        rel: {"a read"} for rel in READ_THE_KEY
    }
    assert all(reason.strip() for reason in READ_THE_KEY.values())


@pytest.mark.parametrize(
    ("source", "names"),
    [
        ("os.environ.get('XDG_CONFIG_HOME')", True),
        ("os.environ['XDG_STATE_HOME']", True),
        ("HOME = os.environ['AGENT_WAREHOUSE_HOME']", True),
        ("Path.home() / '.config' / 'agent-warehouse'", True),
        ("'~/.config/agent-warehouse/client.yml'", True),
        ("Path('.local', 'state', 'agent-warehouse')", True),
        ("os.environ['XDG_DATA_HOME']", False),
        ("'agent-warehouse-' + uuid", False),
        ("'.config/agent-warehouse-staging'", False),
    ],
)
def test_the_scan_for_the_folders_sees_each_way_to_name_one(source, names) -> None:
    assert bool(FOLDERS.search(source)) is names
    assert bool(_folder_problems("lib/claude_vm/engine/deploy.py", source)) is names


ON_A_MACHINE_CASES = [
    # paths.ON_A_MACHINE joined to a reserved name, each way to join one, or its literal so followed.
    ('MARKER = paths.ON_A_MACHINE + "/gh-login"', True),
    ('PAGE = f"{paths.ON_A_MACHINE}/claude-login.page"', True),
    ('PID = PurePosixPath(paths.ON_A_MACHINE) / "claude-login.pid"', True),
    ('CODE = posixpath.join(paths.ON_A_MACHINE, "gh-device-login")', True),
    ('from claude_vm.fleet.paths import ON_A_MACHINE\nOUT = ON_A_MACHINE + "/gh-login.out"', True),
    ('MARKER = "~/.config/agent-warehouse/gh-login"', True),
    ('"""The marker, `~/.config/agent-warehouse/gh-login`, holds the digest."""', True),
    # Anything else: a name of the fleet's, a name made at run time, the folder alone, a way out of it.
    ('MARKER = paths.ON_A_MACHINE + "/elsewhere"', False),
    ('SETTINGS = paths.ON_A_MACHINE + "/client.yml"', False),
    ('PAGE = f"{paths.ON_A_MACHINE}/{name}"', False),
    ("FOLDER = paths.ON_A_MACHINE", False),
    ('MARKER = paths.ON_A_MACHINE + "/gh-login/../client.yml"', False),
    ('from claude_vm.fleet.paths import ON_A_MACHINE as THERE\nOUT = THERE + "/vault-key"', False),
    ('MARKER = "~/.config/agent-warehouse/client.yml"', False),
    ("MARKER = f'~/.config/agent-warehouse/{name}'", False),
    ('MARKER = "~/.config/agent-warehouse/claude-login.out/x"', False),
    ("os.environ['XDG_CONFIG_HOME']", False),
]


@pytest.mark.parametrize(("source", "allowed"), ON_A_MACHINE_CASES)
def test_guest_names_the_folder_on_a_machine_only_before_a_reserved_name(source, allowed) -> None:
    assert (_folder_problems("lib/claude_vm/guest/layer2/github.py", source) == []) is allowed
    # Outside guest/, never: the computer's folders are paths.py's to say.
    assert _folder_problems("lib/claude_vm/engine/status.py", source) != []


@pytest.mark.parametrize(
    ("rel", "source", "found"),
    [
        ("lib/claude_vm/engine/init.py", "paths.key_file(where)", {"a read"}),
        ("lib/claude_vm/engine/init.py", "from claude_vm.fleet.paths import key_file", {"a read"}),
        ("lib/claude_vm/engine/init.py", "key = where.key_file", {"a read"}),
        ("lib/claude_vm/engine/init.py", "key_file(where)", {"a read"}),
        ("lib/claude_vm/engine/init.py", "ssh_key_file = '~/.ssh/id_ed25519'", set()),
        ("lib/claude_vm/engine/init.py", "'ansible_ssh_private_key_file'", set()),
        # I6's option, and D4's setting, are not the file's name.
        ("lib/claude_vm/mcp/register.py", 'parser.add_argument("--vault-key-file")', set()),
        ("lib/claude_vm/schema/words.py", "'vault_key_file'", set()),
        ("lib/claude_vm/fleet/overrides.py", "KEY = 'vault-key'", {"the name"}),
        ("lib/claude_vm/runs/sweep.py", "where.root / 'vault-key'", {"the name"}),
        # The forms a cleanup would use.
        ("lib/claude_vm/runs/sweep.py", "shutil.rmtree(where.root / paths.KEY)", {"KEY or OWN", "a removal"}),
        (
            "lib/claude_vm/runs/sweep.py",
            "for name in paths.OWN:\n    shutil.rmtree(where.root / name)",
            {"KEY or OWN", "a removal"},
        ),
        (
            "lib/claude_vm/runs/sweep.py",
            "from claude_vm.fleet import paths as p\nfor name in p.OWN:\n    (where.root / name).unlink()",
            {"KEY or OWN", "a removal"},
        ),
        (
            "lib/claude_vm/runs/sweep.py",
            "from claude_vm.fleet.paths import KEY\nos.remove(KEY)",
            {"KEY or OWN", "a removal"},
        ),
        ("lib/claude_vm/runs/prune.py", "where.key_file.unlink(missing_ok=True)", {"a read", "a removal"}),
        ("lib/claude_vm/runs/prune.py", "key = paths.key_file(where)\nos.remove(path=key)", {"a read", "a removal"}),
        ("lib/claude_vm/runs/prune.py", "shutil.rmtree(paths.logs_dir(where))", set()),
        ("lib/claude_vm/runs/prune.py", "for name in paths.BENEATH_STATE:\n    print(name)", set()),
        # The fleet's own package reads and writes its key.
        ("lib/claude_vm/fleet/overrides.py", "default = paths.key_file(where)", set()),
        ("lib/claude_vm/fleet/vaultkey.py", "KEY = paths.KEY\nos.replace(new, where.root / KEY)", set()),
    ],
)
def test_the_scan_for_the_key_sees_each_way_to_reach_it(rel, source, found) -> None:
    assert _key_problems(rel, source) == found


def test_a_listed_reader_may_read_the_key_and_never_remove_it() -> None:
    readers = {"lib/claude_vm/engine/init.py": "init makes the key file at its place"}
    assert _key_problems("lib/claude_vm/engine/init.py", "key = paths.key_file(where)", readers) == set()
    removes = "key = paths.key_file(where)\nkey.unlink()"
    assert _key_problems("lib/claude_vm/engine/init.py", removes, readers) == {"a removal"}


# ---------------------------------------------------------------- the checkout's folder in git ----


def _git(repo: Path, *words: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *words],
        env={**os.environ, **GIT_ENV, "HOME": str(repo.parent)},
        capture_output=True,
        text=True,
        check=True,
    )


def test_the_checkouts_folder_is_ignored_by_git_and_refused_by_the_guard(tmp_path) -> None:
    repo = tmp_path / "checkout"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    shutil.copy(REPO / ".gitignore", repo / ".gitignore")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "-m", "ignore")
    for name in ("fleet/vault.age", "vault-key", "client.yml", "fleet/settings.yml", "state/jobs/1/job.json"):
        (repo / ".aw" / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / ".aw" / name).write_text("made\n")
    assert _git(repo, "status", "--porcelain", "--untracked-files=all").stdout == ""
    # Staged by force, the tracked-file guard refuses them.
    _git(repo, "add", "-f", ".aw/fleet/settings.yml", ".aw/vault-key")
    guarded = subprocess.run(
        ["bash", str(GUARD)], cwd=repo, env={**os.environ, **GIT_ENV}, capture_output=True, text=True, check=False
    )
    assert guarded.returncode == 1, guarded.stdout + guarded.stderr
    assert guarded.stdout.splitlines()[:2] == [".aw/fleet/settings.yml", ".aw/vault-key"]


# ---------------------------------------------------------------- tests never reach the developer's ----


@pytest.fixture(scope="module")
def module_runs_environment(tmp_path_factory) -> tuple[dict, tuple[Path, ...]]:
    """What a module's own run, made once before its tests, is given; and the installed program's three folders as this
    process's environment names them here, before any test's guard holds: the developer's own (review/code/A24.md
    finding 5), each a path, none opened."""
    return harness._env(tmp_path_factory.mktemp("module-run")), paths.installed(os.environ)


EACH_WORKER = {"module_runs_environment"}


def test_every_environment_the_harness_builds_carries_the_tests_own_home(tmp_path, aw_home) -> None:
    assert VARIABLE in PASSED_ON
    assert os.environ[VARIABLE] == str(aw_home) and aw_home == tmp_path / "aw-home"
    for env in (
        harness._env(tmp_path),
        harness._refusing_ssh(tmp_path, harness._env(tmp_path)),
        live_kit.environment(tmp_path, "deploy"),
    ):
        assert env[VARIABLE] == str(aw_home)
    assert not aw_home.exists()


def test_a_run_made_before_the_tests_own_home_gets_the_sessions(module_runs_environment, tmp_path) -> None:
    # Not the developer's, whatever their shell exported: a directory of the session's own, in the temporary folder.
    environment, developers = module_runs_environment
    session = Path(environment[VARIABLE])
    assert session.parent == Path(tempfile.gettempdir()) and session.name.startswith("aw-home-")
    # The developer's folders were read before this test's guard put HOME in its own directory: read under it, they
    # would be the test's own, which the session's folder can never be inside, and the last assertion could not fail.
    assert len(developers) == 3 and not any(folder.is_relative_to(tmp_path) for folder in developers), developers
    assert all(folder.is_relative_to(tmp_path) for folder in paths.installed(os.environ))
    assert not any(paths.inside(session, folder) for folder in developers)


def _three(tmp_path: Path) -> tuple[Path, Path, Path]:
    folders = paths.installed({"HOME": str(tmp_path / "developer")})
    for folder in folders:
        folder.mkdir(parents=True)
    return folders


def _whole(folders) -> dict:
    """Each folder watched for every name paths owns, as the installed program's three are."""
    return dict.fromkeys(folders, conftest.WHOLE)


def _aged(watched) -> dict:
    """The footprint, every name in it given a time long past first: a write the same second still shows."""
    for path in conftest.footprint(watched):
        os.utime(path, ns=(10**9, 10**9), follow_symlinks=False)
    return conftest.footprint(watched)


def test_the_footprint_sees_a_name_paths_owns_made_changed_or_removed(tmp_path) -> None:
    config, state, data = three = _three(tmp_path)
    folders = _whole(three)
    (config / "fleet").mkdir()
    (config / "fleet" / "settings.yml").write_text("a: 1\n")
    (data / "vault-key").write_text("AGE-SECRET-KEY-1FAKE\n")
    before = _aged(folders)
    assert str(data / "vault-key") in before and str(config / "fleet" / "settings.yml") in before
    for touch in (
        lambda: (config / "client.yml").write_text("editor: zed\n"),
        lambda: (state / "jobs").mkdir(),
        lambda: (config / "fleet" / "settings.yml").write_text("a: 2\n"),
        lambda: (data / "vault-key").chmod(0o644),
        lambda: (data / "vault-key").unlink(),
    ):
        touch()
        assert conftest.footprint(folders) != before, touch
        before = _aged(folders)


def test_the_footprint_watches_nothing_else_there(tmp_path) -> None:
    config, state, data = _three(tmp_path)
    before = conftest.footprint(_whole((config, state, data)))
    # A sign-in on a machine the product configured, and today's per-checkout folder (tools/env-run --data).
    (config / "claude-login.out").write_text("")
    (config / "gh-login").write_text("digest\n")
    (data / "checkouts" / "agent-warehouse-1").mkdir(parents=True)
    assert conftest.footprint(_whole((config, state, data))) == before


def test_a_checkouts_state_folder_and_the_installed_one_are_left_to_the_developers_own_runs(tmp_path) -> None:
    """The developer's own aw, run while a suite runs, writes its job into a state folder, which can be made again
    (review/code/D1.md, finding 11): a checkout's .aw/state/, or the installed program's, which H14 decided alike.
    The fleet's files, client.yml and the key stay watched, the installed program's in its config and data folders,
    with its releases and the link current."""
    config, state, data = _three(tmp_path)
    checkout = _checkout(tmp_path / "checkout")
    watched = conftest.developers_folders({"HOME": str(tmp_path / "developer")}, checkout)
    assert watched[checkout / ".aw"] == conftest.CHECKOUT == ("client.yml", "fleet", "vault-key")
    assert state not in watched and watched[config] == conftest.WHOLE and watched[data] == conftest.INSTALLED
    assert conftest.INSTALLED[-2:] == ("releases", "current")
    (checkout / ".aw" / "fleet").mkdir(parents=True)
    (checkout / ".aw" / "vault-key").write_text("AGE-SECRET-KEY-1FAKE\n")
    before = _aged(watched)
    for state_folder in (checkout / ".aw" / "state", state):
        (state_folder / "jobs" / "0123456789abcdef").mkdir(parents=True)
        (state_folder / "jobs" / "0123456789abcdef" / "job.json").write_text("{}\n")
        (state_folder / "logs").mkdir()
    assert conftest.footprint(watched) == before
    for touch in (
        lambda: (data / "vault-key").write_text("AGE-SECRET-KEY-1FAKE\n"),
        lambda: (config / "fleet").mkdir(),
        lambda: (data / "releases" / "v3.0.0").mkdir(parents=True),
        lambda: os.symlink("releases/v3.0.0", data / "current"),
        lambda: (checkout / ".aw" / "client.yml").write_text("editor: zed\n"),
        lambda: (checkout / ".aw" / "fleet" / "settings.yml").write_text("a: 1\n"),
        lambda: (checkout / ".aw" / "vault-key").chmod(0o644),
    ):
        touch()
        assert conftest.footprint(watched) != before, touch
        before = _aged(watched)


def _session(tmp_path: Path, root: Path) -> SimpleNamespace:
    """A session that read the developer's folders, its home in the test's own directory, run from the checkout root."""
    session = SimpleNamespace(config=SimpleNamespace(stash=pytest.Stash()), exitstatus=pytest.ExitCode.OK)
    conftest.watch_the_developers_folders(session.config, {"HOME": str(tmp_path / "developer")}, root)
    return session


def test_the_session_fails_when_a_test_touched_the_developers_folders(tmp_path) -> None:
    config, state, data = _three(tmp_path)
    checkout = _checkout(tmp_path / "checkout")
    session = _session(tmp_path, checkout)
    conftest.pytest_sessionfinish(session, 0)
    assert session.exitstatus == pytest.ExitCode.OK
    (data / "vault-key").write_text("made by a test\n")
    conftest.pytest_sessionfinish(session, 0)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert session.config.stash[conftest.TOUCHED] == [str(data / "vault-key")]
    # The checkout's own .aw/: the developer's fleet, its key included, whenever they work from a checkout.
    session = _session(tmp_path, checkout)
    (checkout / ".aw").mkdir()
    (checkout / ".aw" / "client.yml").write_text("editor: zed\n")
    conftest.pytest_sessionfinish(session, 0)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert session.config.stash[conftest.TOUCHED] == [str(checkout / ".aw" / "client.yml")]
    # An xdist worker watches nothing: the process that ends the session does, once all are done.
    worker = SimpleNamespace(stash=pytest.Stash(), workerinput={})
    conftest.watch_the_developers_folders(worker, {"HOME": str(tmp_path / "developer")}, checkout)
    assert conftest.DEVELOPERS not in worker.stash


def _worktree_of(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout and a worktree of it, made by git in the test's own directory."""
    main, checkout = tmp_path / "main", tmp_path / "checkout"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "first")
    _git(main, "worktree", "add", "-q", str(checkout))
    return main, checkout


def _real(folders) -> list[str]:
    return [os.path.realpath(folder) for folder in folders]


def test_the_guard_watches_the_checkouts_fleet_the_main_worktrees_and_the_exported_home(tmp_path) -> None:
    main, checkout = _worktree_of(tmp_path)
    developer = {"HOME": str(tmp_path / "developer")}
    installed = paths.installed(developer)
    config, _, data = installed
    from_main = _real([config, data, main / ".aw"])
    # From a worktree, its own .aw/ and the main worktree's, where the developer's fleet is; from the main, one.
    from_checkout = _real([config, data, checkout / ".aw"]) + from_main[2:]
    assert _real(conftest.developers_folders(developer, checkout)) == from_checkout
    assert _real(conftest.developers_folders(developer, main)) == from_main
    # The home the developer exported, read as paths reads it; none it refuses, which the new engine never writes in.
    exported = conftest.developers_folders({**developer, VARIABLE: "~/fleets/work"}, main)
    assert _real(exported) == from_main + _real([tmp_path / "developer/fleets/work"])
    assert list(exported.values()) == [conftest.WHOLE, conftest.INSTALLED, conftest.CHECKOUT, conftest.CHECKOUT]
    # Exported as the checkout's own .aw/, it is that folder still, its state left to the developer's own runs.
    assert conftest.developers_folders({**developer, VARIABLE: str(main / ".aw")}, main) == {
        config: conftest.WHOLE,
        data: conftest.INSTALLED,
        main / ".aw": conftest.CHECKOUT,
    }
    for refused in ("relative/fleet", str(installed[1] / "inside")):
        assert _real(conftest.developers_folders({**developer, VARIABLE: refused}, main)) == from_main
    # Where git cannot say, the checkout's own .aw/ is still watched.
    plain = _checkout(tmp_path / "plain")
    assert _real(conftest.developers_folders(developer, plain)) == _real([config, data, plain / ".aw"])


PROBE = """
from pathlib import Path


def test_writes_where_the_developers_fleet_is():
    for name in {written!r}:
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text("editor: zed\\n")
"""


def test_a_test_that_writes_in_the_checkouts_fleet_folder_fails_the_session(tmp_path) -> None:
    # The review's probe (review/code/D1.md, finding 1), in a child pytest whose checkout is a worktree of the test's
    # own: this conftest.py copied there, so that its ROOT is that worktree, and every other helper linked. The probe
    # writes client.yml in the worktree's .aw/, the main worktree's, and the home the developer exported; the session
    # fails, naming each, though the probe's one test passed. A job it writes in the worktree's .aw/state/ or the
    # exported home's state/, as the developer's own aw run would, is not named.
    main, checkout = _worktree_of(tmp_path)
    unit = checkout / "tests" / "unit"
    unit.mkdir(parents=True)
    shutil.copy(REPO / "tests" / "unit" / "conftest.py", unit / "conftest.py")
    for helper in (REPO / "tests" / "unit").glob("*.py"):
        if helper.name != "conftest.py" and not helper.name.startswith("test_"):
            (unit / helper.name).symlink_to(helper)
    shutil.copy(REPO / "pyproject.toml", checkout / "pyproject.toml")
    for name in ("lib", "tools"):
        (checkout / name).symlink_to(REPO / name)
    (checkout / "justfile").write_text("")
    exported = tmp_path / "exported"
    written = [checkout / ".aw" / "client.yml", main / ".aw" / "client.yml", exported / "client.yml"]
    left = [folder / "state" / "jobs" / "0123456789abcdef" / "job.json" for folder in (checkout / ".aw", exported)]
    (unit / "test_probe.py").write_text(PROBE.format(written=[str(path) for path in written + left]))
    env = {name: value for name, value in os.environ.items() if name in PASSED_ON or name.startswith("LC_")}
    env.update({"HOME": str(tmp_path / "developer"), VARIABLE: str(exported)})
    ran = subprocess.run(
        harness.pytest_command(tmp_path, "-c", str(checkout / "pyproject.toml"), "--rootdir", str(checkout))
        + [str(unit / "test_probe.py")],
        cwd=checkout,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    said = ran.stdout + ran.stderr
    assert ran.returncode == pytest.ExitCode.TESTS_FAILED and "1 passed" in said, said
    named = said.split("the developer's fleet folders", 1)[-1]
    assert [path for path in written if os.path.realpath(path) not in named and str(path) not in named] == [], said
    assert [path for path in left if os.path.realpath(path) in named or str(path) in named] == [], said
    for path in written + left:
        path.unlink()
