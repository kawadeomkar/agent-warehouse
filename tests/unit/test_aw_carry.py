"""`aw code`'s carry beside the sessions: lib/claude_vm/engine/carry.py, and the helper's verbs that run today's
claude_config_info and claude_config_carry (card G18a; docs/architecture/engine.md §16.4, §16.10).

test_claude_config.py's cases, re-collected from that file by its path and run against the modules as the helper's
script defines them (`PACKED`): they move into this file before K24 deletes it. test_code_session.py's cases of the
carry, carried through `code.window` in this process against the fake, the VM reached at F30's stand-in machine: this
computer's Claude Code directory and checkouts, and the VM's home, each in the test's own directory, a stand-in claude
beside the VM's, git under GIT_CONFIG_GLOBAL=/dev/null.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import stat
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO, load_module
from pki import proxmox_pki
from test_aw_code import Editors
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_handoff import ID, MARKER, OTHER, World, _code, _commit, _done, _git, _vm_words

from claude_vm import claude_config, sessions
from claude_vm.engine import carry, code, handoff
from claude_vm.fleet import registry
from claude_vm.guest import bundle
from claude_vm.guest.layer2 import claude_settings
from claude_vm.secret import Secret

PLUGINS = """#!/bin/sh
here="$(dirname "$0")"
case "$1 $2 $3" in
  'plugin list --json')
    printf '['
    sep=''
    if [ -f "$here/plugins-installed" ]; then
      while read -r id; do printf '%s{"id":"%s","scope":"user"}' "$sep" "$id"; sep=','; done < "$here/plugins-installed"
    fi
    printf ']\\n' ;;
  'plugin marketplace list')
    if [ -f "$here/markets-added" ]; then echo '[{"name":"octo-plugins"}]'; else echo '[]'; fi ;;
  'plugin install '*) echo "$*" >> "$here/plugin-calls"; echo "$3" >> "$here/plugins-installed" ;;
  'plugin marketplace add') echo "$*" >> "$here/plugin-calls"; : > "$here/markets-added" ;;
  *) echo '2.1.400 (Claude Code)' ;;
esac
"""
TIMEOUT = """#!/bin/sh
shift 3
exec "$@"
"""


def _packed(verb: str) -> tuple[types.ModuleType, types.ModuleType]:
    """verb's module and its basic.py, each defined as the helper's script defines them (bundle.script), with
    sys.modules as it was after."""
    sources = bundle.sources(verb)
    names = (*bundle.PACKAGES, *sources)
    saved = {name: sys.modules.get(name) for name in names}
    made: dict[str, types.ModuleType] = {}
    try:
        for name in bundle.PACKAGES:
            sys.modules[name] = types.ModuleType(name)
        for name, source in sources.items():
            made[name] = sys.modules[name] = types.ModuleType(name)
            exec(compile(source, name, "exec"), made[name].__dict__)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    return made[verb], made[bundle.BASIC]


PACKED = {verb: _packed(verb) for verb in ("claude_config_info", "claude_config_carry")}


def _run_main(main, args):
    """main run as the helper runs it (basic.py's run): its one document, exit_json's."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        PACKED[main.__module__][1].run(main, args)
    assert ended.value.code == 0, out.getvalue()
    return json.loads(out.getvalue())


def _carried() -> types.ModuleType:
    cases = load_module("tests/unit/test_claude_config.py", "carried_test_claude_config", register=False)
    cases.reader, cases.writer = PACKED["claude_config_info"][0], PACKED["claude_config_carry"][0]
    cases.run_main = _run_main
    return cases


globals().update({name: case for name, case in vars(_carried()).items() if name.startswith("test_")})


def test_the_carried_cases_run_on_the_modules_the_helper_packs() -> None:
    cases = _carried()
    for verb, attribute in (("claude_config_info", "reader"), ("claude_config_carry", "writer")):
        module = getattr(cases, attribute)
        assert module is PACKED[verb][0] and module.AnsibleModule is PACKED[verb][1].AnsibleModule
        assert module.__dict__["__name__"] == verb and verb in bundle.MODULES
    assert len([name for name in vars(cases) if name.startswith("test_")]) == 69


# ---------------------------------------------------------------- the switches and what is refused ----


def test_the_switches_are_seven_rows_on_by_default_and_the_keys_beside_them_are_no_agent_s() -> None:
    for name in (*carry.SWITCHES.values(), "claude_sessions_sync_subagents"):
        row = registry.row(name)
        assert (row.type, row.default, row.agent) == ("bool", True, True), name
    keys = registry.row("claude_settings_sync_keys")
    assert (keys.type, keys.default, keys.agent) == ("list[str]", (), False)


def test_a_setting_never_carried_is_refused_by_name_before_anything_is_read() -> None:
    asked = code.Asked("delta", "", "zed", "")
    with pytest.raises(code.Failed, match=r"\Aclaude_settings_sync_keys names apiKeyHelper, env, which code never"):
        code.before(asked, {"claude_settings_sync_keys": ("env", "statusLine", "apiKeyHelper")})
    assert code.before(asked, {"claude_settings_sync_keys": ("statusLine",)}) == "zed"
    assert code.before(asked, {"claude_settings_sync_keys": ("env",), "claude_settings_sync": False}) == "zed"


def test_the_claude_code_step_s_keys_are_never_carried() -> None:
    given = {
        "claude_code_settings": {"model": "claude-opus-5-5", "permissions": {"allow": ["Bash(ls)"]}},
        "anthropic_api_key": Secret("sk-test"),
        "claude_code_version": "stable",
        "claude_code_install_method": "native",
    }
    written = claude_settings.managed(SimpleNamespace(settings=given))
    assert set(written) == {"model", "permissions", "env", "autoUpdatesChannel"}
    assert set(written) <= set(carry.managed(given)) and carry.managed({}) == ["autoUpdatesChannel", "env"]
    plan = claude_config.claude_settings_plan({"values": {"model": "x"}, "present": ["model"]}, carry.managed(given))
    assert plan["values"] == {} and plan["left"]["role"] == ["model"]


def test_the_plugin_commands_run_under_gnu_timeout_on_the_vm() -> None:
    assert carry.COMMANDS["plugin"] == ("/usr/bin/timeout", "-k", "30", "300")


def test_the_module_runs_each_command_through_one_function_of_its_kind() -> None:
    tree = ast.parse((REPO / "lib" / "claude_vm" / "engine" / "carry.py").read_text())
    called = [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    calls = {}
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(function):
                if isinstance(node, ast.Call):
                    calls.setdefault(ast.unparse(node.func), set()).add(function.name)
    assert calls["runner.run"] == {"on_machine"}
    assert not {"remote.helper", "children.start", "bundle.script"} & set(called)
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in node.names}  # fmt: skip
    assert not {"subprocess", "pty", "os"} & imported


# ---------------------------------------------------------------- through code, on the stand-in ----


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
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    yield from _making(home, tmp_path, pki, True, worker_fleet)


def _this_computer(world: World) -> None:
    """A session of octo/demo with a subagent, its auto memory, the instructions, settings with what never leaves this
    computer among them, a plugin from a marketplace on GitHub, a subagent of the person's own, a skill the account
    syncs, and the session's prompts among another's."""
    world.session()
    folder = world.folder(world.demo)
    (folder / ID / "subagents").mkdir()
    (folder / ID / "subagents" / "agent-1.jsonl").write_text("{}\n")
    (world.here.parent / ".claude.json").write_text(json.dumps({"githubRepoPaths": {"octo/demo": [str(world.demo)]}}))
    (folder / "memory").mkdir()
    (folder / "memory" / "MEMORY.md").write_text("- [Feedback](feedback.md) - how to work here\n")
    (folder / "memory" / "feedback.md").write_text(f"{MARKER}\n")
    lines = ((MARKER, 1, ID), ("elsewhere", 2, OTHER), ("go on", 3, ID))
    (world.here / "history.jsonl").write_text("".join(
        json.dumps({"display": text, "pastedContents": {}, "timestamp": when, "project": str(world.demo),
                    "sessionId": sid}) + "\n" for text, when, sid in lines))  # fmt: skip
    (world.here / "plugins").mkdir()
    (world.here / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"lsp@octo-plugins": [{"scope": "user"}]}})
    )
    (world.here / "plugins" / "known_marketplaces.json").write_text(
        json.dumps({"octo-plugins": {"source": {"source": "github", "repo": "octo/plugins"}}})
    )
    (world.here / "agents").mkdir()
    (world.here / "agents" / "reviewer.md").write_text("Review it.\n")
    (world.here / "skills" / "synced" / "x").mkdir(parents=True)
    (world.here / "skills" / "synced" / "x" / "SKILL.md").write_text("synced\n")
    (world.here / "CLAUDE.md").write_text("Be brief.\n")
    (world.here / "settings.json").write_text(json.dumps({
        "model": "claude-opus-5-5",
        "enabledPlugins": {"lsp@octo-plugins": True},
        "permissions": {"allow": ["Bash(just test:*)"], "additionalDirectories": ["/Users/me"]},
        "env": {"ANTHROPIC_API_KEY": MARKER},
        "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": MARKER}]}]},
    }))  # fmt: skip


@pytest.fixture
def world(made, tmp_path, monkeypatch, engine_guard) -> World:
    """delta made by G3's provision at a stand-in machine with octo/demo checked out, as test_aw_handoff.py's world
    makes it; this computer's Claude Code as _this_computer fills it; the VM's claude a stand-in that answers its
    plugin commands and records each install, under GNU timeout (a stand-in of it where /usr/bin has none)."""
    machine = made.stand_in("m0", FIRST)
    _ok(made.deploy("delta"))
    root = tmp_path.resolve()
    bare = root / "remotes" / "octo" / "demo.git"
    bare.mkdir(parents=True)
    _git(bare, "init", "--quiet", "--bare", "--initial-branch", "main")
    seed = root / "seed"
    seed.mkdir()
    _git(seed, "init", "--quiet", "--initial-branch", "main")
    _commit(seed, "README")
    _git(seed, "push", "--quiet", str(bare), "main")
    here = root / "here" / ".claude"
    demo = root / "here" / "src" / "demo"
    demo.parent.mkdir(parents=True)
    _git(demo.parent, "clone", "--quiet", str(bare), "demo")
    _git(demo, "switch", "--quiet", "--create", "feat/x")
    commit = _commit(demo, "work")
    _git(demo, "push", "--quiet", "--set-upstream", "origin", "feat/x")
    projects = machine.home / "projects"
    projects.mkdir()
    _git(projects, "clone", "--quiet", str(bare), "demo")
    checkout = projects / "demo"
    _git(checkout, "remote", "set-url", "origin", "https://github.com/octo/demo.git")
    _git(checkout, "config", f"url.{bare}.insteadOf", "https://github.com/octo/demo.git")
    claude = machine.home / ".local" / "bin" / "claude"
    claude.parent.mkdir(parents=True, exist_ok=True)
    if claude.is_symlink() or claude.exists():
        claude.unlink()
    claude.write_text(PLUGINS)
    claude.chmod(0o755)
    if not Path(carry.TIMEOUT[0]).is_file():
        timeout = root / "timeout"
        timeout.write_text(TIMEOUT)
        timeout.chmod(0o755)
        monkeypatch.setitem(carry.COMMANDS, "plugin", (str(timeout), *carry.TIMEOUT[1:]))
    here.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(here))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(handoff, "PYTHON", "python3")
    editors = Editors(root / "editors", extension=True)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(editors.folder)
    built = World(made=made, machine=machine, here=here, there=machine.home / ".claude", demo=demo, bare=bare,
                  commit=commit, checkout=checkout, editors=editors, ours=projects / ".agent-warehouse")  # fmt: skip
    _this_computer(built)
    return built


def _memory(world: World) -> Path:
    return world.there / "projects" / sessions.claude_project_folder(str(world.checkout)) / "memory"


def _calls(world: World) -> list[str]:
    calls = world.machine.home / ".local" / "bin" / "plugin-calls"
    return calls.read_text().splitlines() if calls.exists() else []


def _tree(*folders: Path) -> dict[str, tuple[int, bytes]]:
    """Each file under folders, by its path: its time and its bytes."""
    return {str(path): (path.stat().st_mtime_ns, path.read_bytes()) for folder in folders
            for path in sorted(folder.rglob("*")) if path.is_file() and not path.is_symlink()}  # fmt: skip


@pytest.fixture
def asked(monkeypatch) -> list[tuple[str, dict]]:
    """Each helper script a run makes, here or on the VM: its verb and what it was asked."""
    made: list[tuple[str, dict]] = []
    script = bundle.script

    def recorded(entry, given):
        made.append((entry[0], dict(given)))
        return script(entry, given)

    monkeypatch.setattr(bundle, "script", recorded)
    return made


SAID = (
    "The auto memory of octo/demo is in its folder on delta (3 files written now). claude_memory_sync: false keeps it"
    " here. Your global instructions (CLAUDE.md) are on delta (1 written now). claude_instructions_sync: false keeps"
    " them here. Settings: 2 on delta (model, permissions.allow written now). Left here: hooks (they run a program;"
    " claude_settings_sync_keys carries them); enabledPlugins, env, permissions.additionalDirectories (never carried)."
    " claude_settings_sync: false keeps them here. Plugins installed on delta: lsp@octo-plugins. claude_plugins_sync:"
    " false keeps them here. Your skills, agents and commands: 1 file on delta (1 written now). claude_extensions_sync:"
    " false keeps them here. 2 of their prompts added to delta's history, for the up arrow there (claude_history_sync:"
    " false keeps them here)."
)


def test_the_sync_copies_the_vm_s_repositories_sessions_with_their_edits(world) -> None:
    said = _done(_code(world))
    assert (
        "1 of this machine's Claude Code sessions of the last 30 days, of octo/demo, is on delta (1 copied now): in"
        " claude there, /resume and then Ctrl+A lists them. With them, 1 subagent file copied now"
        " (claude_sessions_sync_subagents: false keeps them here). claude_sessions_sync: false turns the copying off. "
        + SAID
    ) in said
    copies = world.there / "projects"
    folder = world.folder(world.demo).name
    assert sorted(path.name for path in copies.iterdir()) == sorted(
        [folder, sessions.claude_project_folder(str(world.checkout))]
    )
    assert (copies / folder / ID / "subagents" / "agent-1.jsonl").read_text() == "{}\n"
    assert (world.there / "agents" / "reviewer.md").read_text() == "Review it.\n"
    assert not (world.there / "skills").exists()
    assert stat.S_IMODE((world.ours / "claude-config").stat().st_mode) == 0o700


def test_the_repository_s_auto_memory_goes_to_the_vm_checkout_s_memory_folder_with_the_note(world) -> None:
    _done(_code(world))
    memory = _memory(world)
    assert sorted(path.name for path in memory.iterdir()) == ["MEMORY.md", "carried-by-just-code.md", "feedback.md"]
    assert (memory / "feedback.md").read_text() == f"{MARKER}\n"
    index = (memory / "MEMORY.md").read_text().splitlines()
    assert index[0] == "- [Feedback](feedback.md) - how to work here" and len(index) == 2
    assert index[1].startswith("- [Carried by just code]")
    assert f"`{world.demo}` is `{world.checkout}` here." in (memory / "carried-by-just-code.md").read_text()
    assert stat.S_IMODE((memory / "feedback.md").stat().st_mode) == 0o600
    assert stat.S_IMODE(memory.stat().st_mode) == 0o700
    assert (world.ours / "claude-config" / "manifest.json").is_file()
    said = _done(_code(world))
    assert "(0 files written now)" in said and (memory / "MEMORY.md").read_text().splitlines() == index


def test_the_global_instructions_and_the_portable_settings_go_and_nothing_else_of_settings(world) -> None:
    _done(_code(world))
    assert (world.there / "CLAUDE.md").read_text() == "Be brief.\n"
    assert json.loads((world.there / "settings.json").read_text()) == {
        "model": "claude-opus-5-5",
        "permissions": {"allow": ["Bash(just test:*)"]},
    }
    assert stat.S_IMODE((world.there / "settings.json").stat().st_mode) == 0o600
    second = _done(_code(world))
    assert "Settings: 2 on delta. " in second and "permissions.allow written now" not in second


def test_a_program_s_setting_goes_only_while_named(world) -> None:
    _done(_code(world, "claude_settings_sync_keys=hooks"))
    assert "hooks" in json.loads((world.there / "settings.json").read_text())
    said = _done(_code(world))
    assert "hooks" not in json.loads((world.there / "settings.json").read_text())
    assert "Removed there, no longer carried from here: hooks." in said


def test_this_machine_s_plugins_are_installed_by_the_vm_s_own_claude_code(world) -> None:
    _done(_code(world))
    calls = _calls(world)
    assert calls == ["plugin marketplace add octo/plugins", "plugin install lsp@octo-plugins --scope user"]
    assert not any("-y" in call.split() or "--accept-command" in call for call in calls)
    said = _done(_code(world))
    assert _calls(world) == calls and "Plugins installed" not in said


def test_a_claude_the_vm_names_outside_the_places_asked_is_never_run(world, monkeypatch) -> None:
    there = handoff.Handoff.helper_there

    async def elsewhere(self, verb, asked, limits, written=""):
        answer = await there(self, verb, asked, limits, written)
        if asked.get("plugins_there"):
            answer["plugins"] = {**(answer.get("plugins") or {}), "claude": str(world.machine.home / "elsewhere")}
        return answer

    monkeypatch.setattr(handoff.Handoff, "helper_there", elsewhere)
    said = _done(_code(world))
    assert _calls(world) == [] and "Not installed" not in said
    assert "Plugins: delta's Claude Code could not list its own, so none of this machine's was installed" in said


def test_the_prompts_of_the_sessions_copied_join_the_vm_s_history_once(world) -> None:
    _done(_code(world))
    lines = [json.loads(line) for line in (world.there / "history.jsonl").read_text().splitlines()]
    assert [(line["timestamp"], line["project"]) for line in lines] == [(1, str(world.checkout)),
                                                                        (3, str(world.checkout))]  # fmt: skip
    said = _done(_code(world))
    assert "of their prompts added" not in said and len((world.there / "history.jsonl").read_text().splitlines()) == 2


def test_the_auto_memory_goes_whether_or_not_the_sessions_do(world) -> None:
    said = _done(_code(world, "claude_sessions_sync=false"))
    projects = world.there / "projects"
    assert [path.name for path in projects.iterdir()] == [sessions.claude_project_folder(str(world.checkout))]
    assert not (world.ours / "claude-sessions").exists() and not (world.there / "history.jsonl").exists()
    assert "The auto memory of octo/demo is in its folder on delta" in said


def test_a_second_run_writes_nothing(world) -> None:
    _done(_code(world))
    folders = (world.there, world.ours / "claude-config", world.ours / "claude-sessions")
    before, calls = _tree(*folders), _calls(world)
    _done(_code(world))
    assert _tree(*folders) == before and _calls(world) == calls


# What each switch keeps from being read and written: what the reader of this computer is asked of it, and where on
# the VM its part would be.
OFF = {
    "claude_memory_sync": ("memory", lambda w: _memory(w)),
    "claude_instructions_sync": ("instructions", lambda w: w.there / "CLAUDE.md"),
    "claude_settings_sync": ("settings", lambda w: w.there / "settings.json"),
    "claude_plugins_sync": ("plugins", lambda w: w.machine.home / ".local" / "bin" / "plugin-calls"),
    "claude_history_sync": ("history", lambda w: w.there / "history.jsonl"),
    "claude_extensions_sync": ("extensions", lambda w: w.there / "agents"),
    "claude_sessions_sync_subagents": (None, lambda w: w.there / "projects" / w.folder(w.demo).name / ID / "subagents"),
}


@pytest.mark.parametrize("switch", OFF)
def test_with_each_switch_off_nothing_of_its_part_is_read_or_written(world, asked, switch) -> None:
    part, where = OFF[switch]
    said = _done(_code(world, f"{switch}=false"))
    assert not where(world).exists()
    assert f"{switch}: false" not in said
    [reading] = [given for verb, given in asked if verb == "claude_config_info" and given["path"] == str(world.here)]
    for each in ("memory", "instructions", "plugins", "extensions"):
        assert reading[each] is (each != part), each
    assert ("settings" in reading) is (part != "settings")
    assert bool(reading["history"]) is (part != "history")
    assert [given for verb, given in asked if given.get("plugins_there")] == ([] if part == "plugins" else [
        {"path": str(world.there), "plugins_there": True, "claude": handoff.candidates(str(world.there))}])  # fmt: skip
    assert all(place(world).exists() for name, (_, place) in OFF.items() if name != switch)


def test_with_every_switch_off_the_carry_reads_and_writes_nothing(world, asked) -> None:
    _done(_code(world, *(f"{name}=false" for name in carry.SWITCHES.values())))
    assert [verb for verb, _ in asked if verb.startswith("claude_config")] == []
    assert not (world.ours / "claude-config").exists() and not _memory(world).exists()


def test_a_setting_never_carried_is_refused_and_nothing_is_read(world, asked) -> None:
    since = len(world.machine.calls())
    ran = _code(world, "claude_settings_sync_keys=statusLine,env")
    assert ran.failed is not None and ran.failed.refused
    assert ran.failed.sentence.startswith("claude_settings_sync_keys names env, which code never carries to a VM")
    assert asked == [] and world.machine.calls()[since:] == []


def test_a_file_changed_on_the_vm_is_left_and_one_gone_here_is_removed_while_as_written(world) -> None:
    _done(_code(world))
    (_memory(world) / "feedback.md").write_text("mine\n")
    (world.here / "agents" / "reviewer.md").unlink()
    (world.here / "agents" / "helper.md").write_text("Help.\n")
    said = _done(_code(world))
    assert (_memory(world) / "feedback.md").read_text() == "mine\n"
    assert not (world.there / "agents" / "reviewer.md").exists()
    assert (world.there / "agents" / "helper.md").read_text() == "Help.\n"
    assert "Left as delta changed them: feedback.md." in said


def test_a_missing_claude_code_directory_here_carries_and_removes_nothing(world, tmp_path) -> None:
    _done(_code(world))
    before = _tree(_memory(world), world.there / "agents")
    world.here.rename(tmp_path / "gone")
    said = _done(_code(world))
    assert _tree(_memory(world), world.there / "agents") == before
    assert (world.there / "CLAUDE.md").read_text() == "Be brief.\n"
    assert (
        f"Nothing of this machine's Claude Code was carried: {world.here} is not there, so what an earlier run carried"
        " stays on delta as it is."
    ) in said


def test_a_link_where_the_carry_s_directory_goes_is_never_written_through(world, tmp_path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    world.ours.mkdir()
    (world.ours / "claude-config").symlink_to(elsewhere)
    said = _done(_code(world))
    assert list(elsewhere.iterdir()) == [] and not _memory(world).exists()
    assert not (world.there / "CLAUDE.md").exists() and not (world.there / "settings.json").exists()
    assert f"Nothing was carried: {world.ours}/claude-config on delta, or its mirror, is a link or no folder." in said


def test_a_mirror_that_is_a_link_is_never_written_through(world, tmp_path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (world.ours / "claude-config").mkdir(parents=True)
    (world.ours / "claude-config" / "mirror").symlink_to(elsewhere)
    said = _done(_code(world))
    assert list(elsewhere.iterdir()) == [] and not _memory(world).exists()
    assert not (world.there / "CLAUDE.md").exists() and not (world.there / "agents").exists()
    assert f"Nothing was carried: {world.ours}/claude-config on delta, or its mirror, is a link or no folder." in said


def test_a_session_left_on_the_vm_keeps_its_new_prompts_here(world) -> None:
    source = world.folder(world.demo) / f"{ID}.jsonl"
    _done(_code(world))
    with world.copy_of().open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"there"}}\n')
    with source.open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"here"}}\n')
    line = {"display": "new", "pastedContents": {}, "timestamp": 4, "project": str(world.demo), "sessionId": ID}
    with (world.here / "history.jsonl").open("a") as handle:
        handle.write(json.dumps(line) + "\n")
    before = (world.there / "history.jsonl").read_text()
    said = _done(_code(world))
    assert "Left as they are, changed both there and here since they were copied" in said
    assert (world.there / "history.jsonl").read_text() == before and "of their prompts added" not in said


def test_a_writer_s_answer_code_cannot_read_is_said_and_the_run_goes_on(world, monkeypatch) -> None:
    there = handoff.Handoff.helper_there

    async def malformed(self, verb, asked, limits, written=""):
        answer = await there(self, verb, asked, limits, written)
        return {**answer, "history": "many"} if verb == "claude_config_carry" else answer

    monkeypatch.setattr(handoff.Handoff, "helper_there", malformed)
    said = _done(_code(world))
    assert "What the writer on delta answered is no answer code reads, so what it carried there is not said." in said
    assert "of their prompts added" not in said


def test_every_command_on_the_vm_is_the_helper_rsync_s_server_or_one_the_module_names(world) -> None:
    since = len(world.machine.calls())
    _done(_code(world))
    scripts = set(code.READS.values()) | set(code.WRITES.values()) | {handoff.SESSION_DIR, carry.CONFIG_DIR}
    mirrors = {f"{world.ours}/claude-sessions/mirror/", f"{world.ours}/claude-config/mirror/"}
    plugin = [*carry.COMMANDS["plugin"], handoff.candidates(str(world.there))[0], "plugin"]
    seen = set()
    for words in _vm_words(world.machine, since):
        if words[:2] == ["sh", "-c"]:
            assert words[2] in scripts, words
        elif words[0] == "python3":
            assert words[1:] == bundle.command("python3")[1:], words
        elif words[0] == "rsync":
            assert words[1] == "--server" and words[-1] in mirrors, words
            seen.add(words[-1])
        elif words[: len(plugin)] == plugin:
            assert words[len(plugin) :] in (["marketplace", "add", "octo/plugins"],
                                            ["install", "lsp@octo-plugins", "--scope", "user"]), words  # fmt: skip
        else:
            assert words[:2] == list(code.READS["home"]), words
    assert seen == mirrors
