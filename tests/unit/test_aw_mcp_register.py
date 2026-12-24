"""aw mcp registers the agents' server over the program, tools/mcp, with Claude Code (lib/claude_vm/engine/mcp.py,
docs/architecture/engine/4-engine.md §16.4): test_mcp_register.py's cases, carried for aw mcp, through a stand-in
claude first on PATH that records what it was asked and keeps the one entry it was given. No test runs the real
claude, or reads or writes ~/.claude.json.

Each test runs the launcher of a checkout of its own, a git repository on main with this checkout's lib/ and the tools
the launcher runs copied, so that the branch it is on is the test's to choose; its fleet is the test's own home, its
vault sealed to the key file there. A check that needs what no run of the kit can give (no claude on PATH: the kit puts
a failing one there; an environment with no MCP SDK; a release) is run in process, through engine/mcp.py's register.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from aw_kit import LAUNCHER, environment, on_path, run_launcher
from harness import GIT_ENV, REPO
from test_aw_mcp_server import HOSTS, _session, _text

from claude_vm.cli import install, mcp_serve
from claude_vm.engine import mcp
from claude_vm.fleet import overrides, paths, record, sealed, vaultkey

NAME = "agent-warehouse"
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
# The launcher's tools, as test_aw_install_checkout.py's checkout copies them, and the server's entry.
TOOLS = ("env-run", "git-hook", "stale_scripts.py", "aw", "mcp")
# The rules aw mcp prints, in aw's words where today's said just.
RULES = ('"mcp__agent-warehouse__status"', '"mcp__agent-warehouse__cancel"', '"Bash(aw destroy:*)"')


def _git(where: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", *args], cwd=where, env=env, check=True, capture_output=True, text=True, timeout=60)


@pytest.fixture
def checkout(home: Path) -> Path:
    """A checkout on main, one commit: the launcher, its tools and this checkout's lib/, copied."""
    root = home.parent / "checkout"
    (root / "tools").mkdir(parents=True)
    _git(root, "init", "-q", "-b", "main")
    shutil.copy2(LAUNCHER, root / "aw")
    for tool in TOOLS:
        shutil.copy2(REPO / "tools" / tool, root / "tools" / tool)
    shutil.copy2(REPO / "uv.lock", root / "uv.lock")
    shutil.copytree(REPO / "roles", root / "roles", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "justfile").write_text("# a justfile, which aw never runs\n")
    shutil.copytree(REPO / "lib", root / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "copy")
    return root.resolve()


@pytest.fixture
def fleet(home: Path) -> paths.Home:
    """The test's own fleet: its record, and its vault sealed to the key file at the home."""
    where = paths.home(REPO)
    record.write(where, record.first(FLEET))
    sealed.create(where, vaultkey.make_key(paths.key_file(where)))
    return where


def _claude(
    home: Path, version: str = "2.1.319", keeps: bool = True, add_refused: bool = False, elsewhere: bool = False
) -> Path:
    """test_mcp_register.py's stand-in claude, in a folder of the test's own for first_on_path: it records each call,
    its folder and its words one a line, and keeps the entry mcp add gives it until mcp remove."""
    bin_dir = home.parent / "claude-bin"
    bin_dir.mkdir(exist_ok=True)
    calls, entry = home.parent / "claude.args", home.parent / "entry"
    refused = '[ "$2" != add ] || { echo "the add was refused" >&2; exit 3; }\n' if add_refused else ""
    remove = "exit 1" if elsewhere else f'rm -f "{entry}"'
    if elsewhere:
        entry.write_text("added\n")
    claude = bin_dir / "claude"
    claude.write_text(
        "#!/bin/sh\n"
        f'{{ printf "cwd=%s\\n" "$(pwd -P)"; for arg in "$@"; do printf "%s\\n" "$arg"; done; echo --end--; }}'
        f' >> "{calls}"\n'
        f'[ "$1" != --version ] || {{ echo "{version} (Claude Code)"; exit 0; }}\n'
        f"{refused}"
        '[ "$2" != add ] || echo "Added stdio MCP server with command: the whole PATH"\n'
        f'case "$2" in add) {"echo added > " + str(entry) if keeps else ":"} ;; remove) {remove} ;;'
        f' get) [ -f "{entry}" ] || exit 1 ;; esac\n'
    )
    claude.chmod(0o755)
    return bin_dir


def _calls(home: Path) -> list[list[str]]:
    found = home.parent / "claude.args"
    text = found.read_text() if found.exists() else ""
    return [call.splitlines() for call in text.split("--end--\n")[:-1]]


def _adds(home: Path) -> list[list[str]]:
    return [call for call in _calls(home) if call[1:3] == ["mcp", "add"]]


def _first(home: Path, checkout: Path, **claude) -> tuple[Path, ...]:
    return (_claude(home, **claude), on_path(home, checkout / "aw"))


def _mcp(
    home: Path, checkout: Path, *words: str, env: dict | None = None, cwd: Path | None = None, **claude
) -> subprocess.CompletedProcess[str]:
    return run_launcher(
        "mcp",
        *words,
        home=home,
        launcher=checkout / "aw",
        env=env,
        cwd=cwd or home,
        first_on_path=_first(home, checkout, **claude),
    )


def _registered(add: list[str]) -> list[str]:
    return add[add.index("--") + 1 :]


def _expected(home: Path, checkout: Path, python: str, *extra: str, env: dict | None = None) -> list[str]:
    """The arguments aw mcp registers for the kit's environment: today's, then this registration's own."""
    path = environment(home, {"PYTHON": sys.executable, **(env or {})}, _first(home, checkout))["PATH"]
    where = paths.home(REPO)
    return [
        f"--checkout={checkout}",
        f"--python={python}",
        f"--path={path}",
        f"--home={home}",
        f"--data-home={home / '.local' / 'share'}",
        *extra,
        f"--program={checkout / 'aw'}",
        f"--fleet-home={where.root}",
        f"--state={where.state}",
    ]


def test_the_rules_let_every_tool_that_only_reads_run_and_ask_before_the_rest() -> None:
    """Review 399's L10: hosts only reads, and READS left it out, so the rules asked before an agent listed the hosts.
    The block aw mcp prints is JSON whole once braced: its allow list is READS's tools, hosts among them."""
    text = mcp._rules()
    rules = json.loads("{" + text[text.index('"permissions"') :] + "}")["permissions"]
    assert rules["allow"] == [f"mcp__{NAME}__{name}" for name in mcp.READS] and f"mcp__{NAME}__hosts" in rules["allow"]
    by_hand = ["Bash(aw destroy:*)", "Bash(aw release:*)", "Bash(aw settings:*)"]
    assert rules["ask"] == [*(f"mcp__{NAME}__{name}" for name in mcp.ASKED), *by_hand]


def test_it_registers_every_value_as_an_argument_reads_it_back_and_prints_the_rules(home, checkout, fleet):
    result = _mcp(home, checkout)
    assert result.returncode == 0, result.stderr
    calls = _calls(home)
    [add] = _adds(home)
    assert add[0] == f"cwd={checkout}"
    assert add[3:8] == ["--scope", "user", "--transport", "stdio", NAME]
    command = _registered(add)
    assert os.path.realpath(command[0]) == os.path.realpath(sys.executable)
    assert command[1:3] == ["-I", str(checkout / "tools" / "mcp")]
    assert command[3:] == _expected(home, checkout, command[0])
    asked = [["--version"], ["mcp", "get", NAME], ["mcp", "add", "--scope"], ["mcp", "get", NAME]]
    assert [call[1:4] for call in calls] == asked
    assert all(word in result.stdout for word in RULES), result.stdout
    assert "just" not in result.stdout, result.stdout


def test_the_registered_command_starts_the_new_backend_and_takes_its_configuration_from_its_arguments_alone(
    home, checkout, fleet
):
    # What the stand-in recorded is the command Claude Code starts: the server over the program takes it whole, and
    # lists the program's tools. No word of it is an environment variable's (claude mcp add's -e).
    assert _mcp(home, checkout).returncode == 0
    [add] = _adds(home)
    command = _registered(add)
    assert "-e" not in add[: add.index("--")] and "--env" not in add[: add.index("--")]
    registered, config, refusal = mcp_serve.configured(command[3:])
    assert refusal == "" and registered is not None and config is not None, refusal
    assert (registered.program, registered.fleet_home, config.checkout) == (str(checkout / "aw"), str(home), checkout)
    env = {"HOME": str(home), "LANG": "C.UTF-8", "PATH": f"/usr/bin{os.pathsep}/bin"}
    listed = asyncio.run(asyncio.wait_for(_session(command, env, []), 120))
    assert {"status", "deploy", "jobs", "job"} <= set(listed["tools"]), sorted(listed["tools"])


def test_claude_config_dir_is_recorded_where_it_is_set(home, checkout, fleet):
    # The Claude Code whose user scope the server is registered in keeps its sessions there.
    env = {"CLAUDE_CONFIG_DIR": str(home / "claude-work")}
    result = _mcp(home, checkout, env=env)
    assert result.returncode == 0, result.stderr
    [add] = _adds(home)
    command = _registered(add)
    extra = f"--claude-config-dir={home / 'claude-work'}"
    assert command[3:] == _expected(home, checkout, command[0], extra, env=env)


def test_a_second_registration_replaces_the_first(home, checkout, fleet):
    assert _mcp(home, checkout).returncode == 0
    result = _mcp(home, checkout, "--attended=1", "--any-branch", "--browser=firefox --new-window")
    assert result.returncode == 0, result.stderr
    calls = [call[1:3] for call in _calls(home) if call[1] == "mcp"]
    assert calls[-4:] == [["mcp", "get"], ["mcp", "remove"], ["mcp", "add"], ["mcp", "get"]]
    assert "in place of the one registered before" in result.stdout
    command = _registered(_adds(home)[-1])
    given = ("--attended=1", "--any-branch", "--browser=firefox --new-window")
    assert command[3:] == _expected(home, checkout, command[0], *given)


def test_a_registration_in_another_scope_stays_and_is_not_said_to_be_replaced(home, checkout, fleet):
    project = home.parent / "project"
    project.mkdir()
    result = _mcp(home, checkout, f"--project-dir={project}", elsewhere=True)
    assert result.returncode == 0, result.stderr
    assert "in place of" not in result.stdout, result.stdout


def test_an_add_another_session_s_save_lost_is_said(home, checkout, fleet):
    result = _mcp(home, checkout, keeps=False)
    sentence = (
        "error: claude mcp add said it added agent-warehouse, but claude mcp get does not find it: another Claude Code"
        " session may have saved ~/.claude.json at the same moment. Run aw mcp again."
    )
    assert (result.returncode, result.stderr) == (1, sentence + "\n"), result.stderr  # mcp.10-1


def test_claude_code_s_line_with_the_whole_path_is_not_said_when_the_add_works(home, checkout, fleet):
    result = _mcp(home, checkout)
    assert result.returncode == 0, result.stderr
    assert "the whole PATH" not in result.stdout + result.stderr
    said = f"The agent-warehouse MCP server runs {checkout}, for every project."
    assert result.stdout.startswith(said), result.stdout


def test_what_claude_code_says_of_an_add_it_refused_is_said(home, checkout, fleet):
    result = _mcp(home, checkout, add_refused=True)
    assert result.returncode == 1 and "the add was refused" in result.stderr, result.stderr
    assert "MCP server runs" not in result.stdout


@pytest.mark.parametrize("version", ["2.1.300", "2.1.308", "1.0.0", "garbage"])
def test_a_claude_older_than_the_oldest_tried_is_refused(home, checkout, fleet, version):
    result = _mcp(home, checkout, version=version)
    sentence = (
        f"error: Claude Code {version} is older than 2.1.309, the oldest this server was tried with. Run: claude update"
    )
    assert (result.returncode, result.stderr) == (1, sentence + "\n"), result.stderr  # mcp.7-1
    assert not _adds(home)


def test_another_branch_or_a_tracked_change_is_refused_unless_any_branch(home, checkout, fleet):
    _git(checkout, "checkout", "-q", "-b", "topic")
    result = _mcp(home, checkout)
    sentence = (
        "error: this checkout is on topic: the server runs only main with no tracked change, since the settings and"
        " the vault are this checkout's. Switch back to main, or allow any branch: aw mcp --any-branch"
    )
    assert (result.returncode, result.stderr) == (1, sentence + "\n"), result.stderr  # mcp.8-1
    assert _mcp(home, checkout, "--any-branch").returncode == 0
    _git(checkout, "checkout", "-q", "main")
    (checkout / "justfile").write_text("# changed\n")
    result = _mcp(home, checkout)
    assert result.returncode == 1 and "is on main, with tracked changes:" in result.stderr, result.stderr
    assert len(_adds(home)) == 1


def test_a_vault_no_run_could_open_with_no_terminal_is_refused_and_its_key_file_named_registers(home, checkout, fleet):
    # The check that changed (mcp.9): the store opens with no terminal, or nothing is registered.
    key = paths.key_file(fleet)
    elsewhere = home.parent / "keys" / "fleet.key"
    elsewhere.parent.mkdir(mode=0o700)
    key.rename(elsewhere)
    result = _mcp(home, checkout)
    assert result.returncode == 1 and not _adds(home), result.stderr
    assert result.stderr.startswith(
        "error: a run the server starts, with no terminal, could not open the fleet's vault: nothing here opens"
    ), result.stderr
    assert result.stderr.endswith(". Or name the file that holds its key: aw mcp --vault-key-file <file>\n")
    result = _mcp(home, checkout, f"--vault-key-file={elsewhere}")
    assert result.returncode == 0, result.stderr
    command = _registered(_adds(home)[-1])
    assert command[-1] == f"--vault-key-file={elsewhere}", command


def test_the_key_file_s_path_takes_the_home_for_a_tilde_and_a_file_that_is_no_key_is_refused(home, checkout, fleet):
    key = paths.key_file(fleet)
    (home / "fleet.key").write_bytes(key.read_bytes())
    (home / "fleet.key").chmod(0o600)
    key.unlink()
    result = _mcp(home, checkout, "--vault-key-file=~/fleet.key")
    assert result.returncode == 0, result.stderr
    assert f"--vault-key-file={home / 'fleet.key'}" in _registered(_adds(home)[-1])
    script = home / "key-command"
    script.write_text("#!/bin/sh\necho AGE-SECRET-KEY-1\n")
    script.chmod(0o700)
    result = _mcp(home, checkout, f"--vault-key-file={script}")
    assert result.returncode == 1 and "holds no age key" in result.stderr, result.stderr
    assert len(_adds(home)) == 1


def test_an_exported_key_file_variable_is_never_read_nor_registered(home, checkout, fleet):
    # Only --vault-key-file names the key file a run of the server's is given: the shell's export is not the person's
    # word for the server, and it is read neither for the check nor for the registration.
    key = paths.key_file(fleet)
    moved = home.parent / "moved.key"
    key.rename(moved)
    env = {vaultkey.VARIABLE: str(moved)}
    result = _mcp(home, checkout, env=env)
    assert result.returncode == 1 and "could not open the fleet's vault" in result.stderr, result.stderr
    moved.rename(key)
    result = _mcp(home, checkout, env={vaultkey.VARIABLE: str(home.parent / "no-such.key")})
    assert result.returncode == 0, result.stderr
    command = _registered(_adds(home)[-1])
    assert not [word for word in command if "no-such.key" in word or word.startswith("--vault-key-file")], command


@pytest.mark.parametrize("kind", ["missing", "folder"])
def test_a_vault_key_file_that_is_not_a_file_is_refused(home, checkout, fleet, kind):
    given = home.parent / "none"
    if kind == "folder":
        given.mkdir()
    result = _mcp(home, checkout, f"--vault-key-file={given}")
    assert (result.returncode, result.stderr) == (1, f"error: --vault-key-file {given} is not a file\n")  # mcp.4-1
    assert _calls(home) == []


def test_a_project_dir_that_is_not_a_folder_is_refused(home, checkout, fleet):
    given = home.parent / "none"
    result = _mcp(home, checkout, f"--project-dir={given}")
    assert (result.returncode, result.stderr) == (1, f"error: --project-dir {given} is not a folder\n")  # mcp.3-1
    assert _calls(home) == []


def test_show_with_no_key_file_prints_the_command_and_an_entry_for_claude_desktop_and_writes_nothing(
    home, checkout, fleet
):
    """X66's fault 1: --show prints what an add would register and opens no store, as --remove opens none, so the
    vault's key file gone, it is not refused and writes nothing of the fleet's."""
    key = paths.key_file(fleet)
    key.rename(home.parent / "moved.key")
    before = {str(each): each.stat().st_mtime_ns for each in fleet.root.rglob("*")}
    result = _mcp(home, checkout, "--show")
    assert result.returncode == 0, result.stderr
    assert {str(each): each.stat().st_mtime_ns for each in fleet.root.rglob("*")} == before and not key.exists()
    assert result.stdout.startswith(f"claude mcp add --scope user --transport stdio {NAME} -- ")
    desktop = json.loads(result.stdout[result.stdout.index("{") :])
    entry = desktop["mcpServers"][NAME]
    assert os.path.realpath(entry["command"]) == os.path.realpath(sys.executable)
    assert entry["args"][:2] == ["-I", str(checkout / "tools" / "mcp")] and entry["args"][-1] == "--attended=1"
    assert not [call for call in _calls(home) if call[1] == "mcp"]
    given = _mcp(home, checkout, "--show", "--attended=0").stdout
    assert given.count("--attended=0") == 2 and '"--attended=1"' not in given, given


def test_remove_takes_it_out_and_project_dir_registers_it_for_that_repository_alone(home, checkout, fleet):
    project = home.parent / "project"
    (project / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    assert _mcp(home, checkout, f"--project-dir={project / 'sub'}").returncode == 0
    add = _adds(home)[-1]
    assert add[0] == f"cwd={project.resolve()}" and add[3:5] == ["--scope", "local"]
    assert _mcp(home, checkout, "--remove", f"--project-dir={project}").returncode == 0
    remove = _calls(home)[-1]
    assert remove[1:] == ["mcp", "remove", "--scope", "local", NAME]
    assert remove[0] == f"cwd={project.resolve()}"
    assert _mcp(home, checkout, "--remove").returncode == 0
    assert _calls(home)[-1] == [f"cwd={checkout}", "mcp", "remove", "--scope", "user", NAME]


def test_a_word_after_the_options_or_remove_with_show_is_refused(home, checkout, fleet):
    assert "nothing after them" in _mcp(home, checkout, "test").stderr
    assert "one or the other" in _mcp(home, checkout, "--remove", "--show").stderr
    assert _calls(home) == []


def test_the_permission_rules_say_aw_however_aw_was_started(home, checkout, fleet):
    # Started as ./aw, with no aw on PATH, its lines say ./aw; the rules say aw, which an agent in any project types.
    lost = run_launcher("mcp", home=home, launcher="./aw", cwd=checkout, first_on_path=(_claude(home, keeps=False),))
    assert lost.returncode == 1 and lost.stderr.endswith(" Run ./aw mcp again.\n"), lost.stderr
    result = run_launcher("mcp", home=home, launcher="./aw", cwd=checkout, first_on_path=(_claude(home),))
    assert result.returncode == 0, result.stderr
    rules = ('"Bash(aw destroy:*)"', '"Bash(aw release:*)"', '"Bash(aw settings:*)"')
    rules += ("runs aw destroy, aw release or aw settings itself",)
    assert all(word in result.stdout for word in rules), result.stdout
    assert "./aw" not in result.stdout, result.stdout


def _deploy_said(command: list[str], home: Path) -> str:
    """What the server started from command answers a deploy that names nothing: past the branch guard, deploy's own
    refusal, before any child."""
    env = {"HOME": str(home), "LANG": "C.UTF-8", "PATH": f"/usr/bin{os.pathsep}/bin"}
    [result] = asyncio.run(asyncio.wait_for(_session(command, env, [("deploy", {})]), 120))["results"]
    said = _text(result)
    assert result.is_error and said.startswith("Error executing tool deploy: "), said
    return said.removeprefix("Error executing tool deploy: ")


def test_a_registered_release_runs_a_changing_tool_past_the_branch_guard_and_a_checkout_off_main_is_refused(
    home, checkout, fleet
):
    # A release is a clone of its tag, so its HEAD is detached; the guard, and --any-branch, are a checkout's.
    _git(checkout, "tag", "v3.0.0")
    release = home / ".local/share/agent-warehouse/releases/v3.0.0"
    release.parent.mkdir(parents=True)
    _git(home.parent, "clone", "-q", "--depth", "1", "--branch", "v3.0.0", f"file://{checkout}", str(release))
    release = release.resolve()
    (release / "release.json").write_text("{}\n")
    assert paths.kind(release) == "installed" and _git(release, "rev-parse", "--abbrev-ref", "HEAD").stdout == "HEAD\n"
    environ = {"PATH": f"{_claude(home)}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(home)}
    environ[paths.VARIABLE] = str(home)
    out, err = io.StringIO(), io.StringIO()
    assert mcp.register(mcp.Asked(), root=release, python=sys.executable, environ=environ, out=out, err=err) == 0
    [add] = _adds(home)
    command = _registered(add)
    assert command[1:4] == ["-I", str(release / "tools" / "mcp"), f"--checkout={release}"], command
    said = _deploy_said(command, home)
    assert said.startswith("deploy creates the VMs named, and none were: name them."), said
    assert _mcp(home, checkout).returncode == 0
    _git(checkout, "checkout", "-q", "-b", "topic")
    said = _deploy_said(_registered(_adds(home)[-1]), home)
    assert said.startswith(f"The checkout {checkout} is on topic at "), said
    assert "these tools run only main" in said, said
    assert said.endswith(" Switch it back, or run aw mcp --any-branch to allow any branch."), said
    # A release.json an agent writes into the checkout, untracked, lifts no guard: the server tells a release as kind
    # does, by its place under the data folder's releases/ (review/code/H14.md, finding 7).
    (checkout / "release.json").write_text("{}\n")
    assert paths.kind(checkout, environ) == "checkout"
    said = _deploy_said(_registered(_adds(home)[-1]), home)
    assert said.startswith(f"The checkout {checkout} is on topic at "), said


# A release's tools/aw that writes which tree it is and whether it runs isolated, then the hosts read's report.
STAND_IN_AW = """import json, sys
with open({mark!r}, "a") as out:
    out.write(json.dumps({{"aw": __file__, "isolated": sys.flags.isolated, "words": sys.argv[1:]}}) + "\\n")
print(json.dumps({hosts!r}))
"""


def _released(home: Path, checkout: Path, tag: str) -> Path:
    """A release of checkout's tag as install.py makes one, by its real path: a clone of the tag in the data folder's
    releases/, its release.json, its .venv a link to this suite's environment, and its tools/aw STAND_IN_AW."""
    _git(checkout, "tag", tag)
    release = home / ".local/share/agent-warehouse/releases" / tag
    release.parent.mkdir(parents=True, exist_ok=True)
    _git(home.parent, "clone", "-q", "--depth", "1", "--branch", tag, f"file://{checkout}", str(release))
    release = release.resolve()
    (release / install.RELEASE_FILE).write_text("{}\n")
    (release / install.ENVIRONMENT).symlink_to(Path(sys.executable).parent.parent)
    (release / "tools" / "aw").write_text(STAND_IN_AW.format(mark=str(home.parent / "ran"), hosts=HOSTS))
    return release


def _current(release: Path) -> Path:
    """The link current switched to name release, as install.py's _switched does."""
    current = release.parent.parent / install.CURRENT
    staged = current.with_name(".current.staged")
    staged.symlink_to(Path(paths.RELEASES, release.name))
    os.replace(staged, current)
    return current


def test_a_release_registers_current_on_its_own_python_and_the_server_runs_the_release_current_names(
    home, checkout, fleet
):
    """I11, from K23a: a release registered its own folder and its launcher, which made a checkout's environment and
    wrote git's hook into the release, and kept the server on that release after an aw install. From the release current
    names, the registration names current, its .venv's Python and its tools/aw; a session started after current moves
    runs the release it names then, read once: a switch under the living server changes no run of its."""
    first, second = _released(home, checkout, "v3.0.0"), _released(home, checkout, "v3.0.1")
    current = _current(first)
    python = first / install.ENVIRONMENT / "bin" / Path(sys.executable).name
    environ = {"PATH": f"{_claude(home)}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(home)}
    environ[paths.VARIABLE] = str(home)
    out, err = io.StringIO(), io.StringIO()
    assert mcp.register(mcp.Asked(), root=first, python=str(python), environ=environ, out=out, err=err) == 0
    named = current / install.ENVIRONMENT / "bin" / python.name
    [add] = _adds(home)
    command = _registered(add)
    assert command[:4] == [str(named), "-I", str(current / "tools" / "mcp"), f"--checkout={current}"], command
    assert {f"--python={named}", f"--program={current / 'tools' / 'aw'}"} <= set(command), command
    assert not [word for word in command if str(first.parent) in word], command
    assert f"The {NAME} MCP server runs the release {current} names, now {first}, for every project." in out.getvalue()
    _current(second)

    async def twice() -> None:
        from mcp import Client, StdioServerParameters
        from mcp_types import Implementation

        env = {"HOME": str(home), "LANG": "C.UTF-8", "PATH": f"/usr/bin{os.pathsep}/bin"}
        params = StdioServerParameters(command=command[0], args=command[1:], env=env)
        async with Client(params, client_info=Implementation(name="claude-code", version="2.1.319")) as client:
            await client.call_tool("hosts", {})
            _current(first)
            await client.call_tool("hosts", {})
            # A deploy naming a VM reads its host (hosts_for), then the cap (read), each a read of mcp_runs.py's own;
            # the stand-in's report is no settings', so the cap is refused before any job.
            deployed = await client.call_tool("deploy", {"names": ["alpha"]})
            assert deployed.is_error and "could not be read as a whole number" in _text(deployed), _text(deployed)

    asyncio.run(asyncio.wait_for(twice(), 120))
    ran = [json.loads(line) for line in (home.parent / "ran").read_text().splitlines()]
    assert [(each["aw"], each["isolated"]) for each in ran] == [(str(second / "tools" / "aw"), 1)] * 4, ran
    verbs = [next(word for word in ("host", "settings") if word in each["words"]) for each in ran]
    assert verbs == ["host", "host", "host", "settings"] and "alpha" in ran[2]["words"], ran
    hooks = [release / ".git" / "hooks" / "pre-commit" for release in (first, second)]
    assert not any(hook.exists() for hook in hooks) and not (first.parent.parent / paths.CHECKOUTS).exists()


# ---------------------------------------------------------------- in process: what no run of the kit can give ----


def _register(root: Path, environ: dict[str, str], python: str = sys.executable, **asked) -> str:
    out, err = io.StringIO(), io.StringIO()
    with pytest.raises(mcp.Refused) as refused:
        mcp.register(mcp.Asked(**asked), root=root, python=python, environ=environ, out=out, err=err)
    assert out.getvalue() == err.getvalue() == ""
    return str(refused.value)


def test_no_claude_on_path_is_refused_but_for_show(home, checkout, fleet):
    nothing = home.parent / "empty"
    nothing.mkdir()
    environ = {"PATH": str(nothing), "HOME": str(home), paths.VARIABLE: str(home)}
    sentence = "error: no claude on PATH: install Claude Code first, then run aw mcp again"
    assert _register(checkout, environ) == sentence  # mcp.5-1
    out = io.StringIO()
    asked = mcp.Asked(show=True, any_branch=True)
    shown = mcp.register(asked, root=checkout, python=sys.executable, environ=environ, out=out)
    assert shown == 0 and out.getvalue().startswith("claude mcp add --scope user"), out.getvalue()


def test_an_environment_with_no_mcp_sdk_is_refused(home, checkout, fleet):
    python = home.parent / "bin" / "python"
    python.parent.mkdir()
    python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    environ = {"PATH": f"/usr/bin{os.pathsep}/bin", "HOME": str(home)}
    sentence = f"error: the environment in {python.parent} has no MCP SDK. Run: aw install"
    assert _register(checkout, environ, str(python), show=True) == sentence  # mcp.6-1


@pytest.mark.parametrize(
    ("name", "value"), [("vault_key_file", 1), ("vault_key_command", "a-command"), ("vault_key_command", ["a", 1])]
)
def test_a_key_setting_of_another_type_than_its_row_s_is_refused_before_the_vault_is_opened(
    home, checkout, fleet, monkeypatch, name, value
):
    """engine/mcp.py reads the two settings it hands vaultkey.open through overrides.vault_key, never passing on an
    object."""
    resolve = overrides.resolve

    def mistyped(*args, **kwargs):
        values = resolve(*args, **kwargs)
        return {**values, name: replace(values[name], value=value)}

    monkeypatch.setattr(overrides, "resolve", mistyped)
    monkeypatch.setattr(vaultkey, "open", lambda *args, **kwargs: pytest.fail("the vault was opened"))
    environ = {"PATH": f"{_claude(home)}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(home)}
    environ[paths.VARIABLE] = str(home)
    sentence = (
        "error: a run the server starts, with no terminal, could not open the fleet's vault: vault_key_file takes a"
        " path and vault_key_command a list of words. Or name the file that holds its key: aw mcp --vault-key-file"
        " <file>"
    )
    assert _register(checkout, environ, any_branch=True) == sentence


def test_the_terminal_s_config_and_state_folders_are_recorded_where_they_are_not_the_defaults(home, checkout, fleet):
    # The kit's are the defaults under its home, so a run of it records neither: the server gives each run what fleet/
    # paths.py places the installed home's state folder and key by (test_aw_mcp_server.py).
    environ = {"PATH": f"/usr/bin{os.pathsep}/bin", "HOME": str(home), paths.VARIABLE: str(home)}
    environ |= {"XDG_CONFIG_HOME": str(home.parent / "conf"), "XDG_STATE_HOME": "relative/state"}
    out = io.StringIO()
    asked = mcp.Asked(show=True, any_branch=True)
    assert mcp.register(asked, root=checkout, python=sys.executable, environ=environ, out=out) == 0
    command = out.getvalue().splitlines()[0]
    assert command.endswith(f" --state={paths.home(REPO).state} --config-home={home.parent / 'conf'}"), command
    assert "--state-home" not in command and "relative" not in command


def test_an_agent_device_is_registered_and_no_vault_is_opened_for_it(home, checkout, fleet, monkeypatch):
    """Card L30a: at a controller's client, aw mcp registers the agent device it enrolled (--device), and opens no vault
    here: a run of the server's is asked of the controller."""
    monkeypatch.setattr(vaultkey, "open", lambda *args, **kwargs: pytest.fail("the vault was opened"))
    environ = {"PATH": f"{_claude(home)}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(home)}
    environ[paths.VARIABLE] = str(home)
    out, err = io.StringIO(), io.StringIO()
    asked = mcp.Asked(any_branch=True, device="agent0a1b2c3d")
    assert mcp.register(asked, root=checkout, python=sys.executable, environ=environ, out=out, err=err) == 0, err
    [add] = _adds(home)
    assert "--device=agent0a1b2c3d" in _registered(add)


def test_any_branch_is_taken_only_from_a_checkout(home, checkout, fleet):
    release = home / ".local/share/agent-warehouse/releases/v3.0.0"
    release.parent.mkdir(parents=True)
    checkout = checkout.rename(release)
    (checkout / "release.json").write_text("{}\n")
    environ = {"PATH": f"/usr/bin{os.pathsep}/bin", "HOME": str(home), paths.VARIABLE: str(home)}
    assert paths.kind(checkout, environ) == "installed"
    sentence = (
        "error: --any-branch lets the server run a checkout on any branch: this is a release's, which the server runs"
        " at its tag with no branch guard. Run aw mcp without it"
    )
    assert _register(checkout, environ, show=True, any_branch=True) == sentence
    out = io.StringIO()
    assert mcp.register(mcp.Asked(show=True), root=checkout, python=sys.executable, environ=environ, out=out) == 0
