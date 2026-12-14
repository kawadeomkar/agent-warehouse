"""The names the new engine reads from a run's settings are the settings table's (card G40;
§16.4 and §16.9).

A run's settings hold a row of lib/claude_vm/fleet/registry.py by its name, a role's option that
lib/claude_vm/fleet/passthrough.py lets through by the option's, and the secret store's names
(lib/claude_vm/fleet/secrets.py); nothing else is ever in them. A read under any other
name - a role's variable a row stands for (github_projects_auth, which github_auth reaches through the wiring), or a
name no row or role has - reads None whatever the person set, and the default it falls back to hides that: code's plan
said signed in, auto and no extra scopes, whatever github_auth, github_auth_method and github_login_scopes said.

The scan reads every file of the new engine's engine/, cli/ and guest/ and finds each read with a name written out: a
`.get()`, a subscript, or a step's `_setting(ctx, name)`, of a mapping named settings, value or values (or ending
_settings), the name a literal or a module's constant of one. Each such name is a row, an option passed through, a
secret's, what the module's RUN_SET says a run sets for itself, a field of the verbs' table read from a mapping named
values (as the parser gives a handler its options), or one of OTHER's: a mapping so named that holds no run's settings,
by its file and its name, with the names read from it and what it holds. A name none of these is fails by its file, line
and name. Today's lib/claude_vm/status/, which reads the role variables, is not read, and reads as it does.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from harness import REPO

from claude_vm.fleet import passthrough, registry, secrets
from claude_vm.schema import check, words

LIB = REPO / "lib" / "claude_vm"
SCANNED = ("engine", "cli", "guest")
RECEIVER = re.compile(r"(?:[a-z_]*_)?settings\Z|values?\Z")
HANDLER_S_OWN = "values"
OTHER = {
    ("engine/carry.py", "settings"): (
        {"items", "managed", "unreadable", "values"},
        "the carry's part of a plan: settings.json as this computer has it, read for the carry",
    ),
    ("engine/create.py", "config.values"): (
        {"ciuser", "cores", "memory", "scsi0"},
        "a VM's configuration, as Proxmox gives it",
    ),
    ("guest/helper/claude_config_carry.py", "settings"): (
        {"items", "managed", "unreadable", "values"},
        "the carry's part of a plan, as engine/carry.py hands it to the module on the VM",
    ),
    ("engine/golden.py", "config.values"): ({"scsi0"}, "a VM's configuration, as Proxmox gives it"),
    ("engine/rekey.py", "config.values"): ({"sshkeys"}, "a VM's configuration, as Proxmox gives it"),
    ("engine/golden.py", "base_config.values"): ({"scsi0"}, "the base template's configuration, as Proxmox gives it"),
    ("cli/status_pool.py", "run.settings"): (
        {"tag"},
        "status's run, whose settings are the status model's own names, which cli/status_inputs.py's load makes from"
        " the rows",
    ),
    ("cli/status_pool.py", "vm_settings"): (
        {"drift", "asked"},
        "status's settings of one VM, in the shape today's status gives them",
    ),
    ("guest/variables.py", "value"): (
        {"__ansible_unsafe"},
        "a value of the system layer's variables, in the wrapped form Ansible's JSON decoder reads",
    ),
    ("guest/states.py", "settings"): (
        {"asked"},
        "the probe's input, the machine's settings in status's shape",
    ),
}


def _constants(tree: ast.Module) -> dict[str, str]:
    """The module's own names bound at its top to a string, annotated (`X: Final = "..."`) or not."""
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name) and isinstance(value, ast.Constant) and isinstance(value.value, str):
            found[target.id] = value.value
    return found


def _run_set(tree: ast.Module) -> set[str]:
    """The names the module's RUN_SET, annotated or not, says a run sets for itself."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
        if any(getattr(each, "id", None) == "RUN_SET" for each in targets) and isinstance(value, ast.Dict):
            return {key.value for key in value.keys if isinstance(key, ast.Constant)}
    return set()


def _name(node: ast.expr, constants: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    return None


def _receiver(node: ast.expr) -> str | None:
    """A mapping named as settings are, by its dotted name; None for any other expression."""
    if not isinstance(node, ast.Name | ast.Attribute):
        return None
    text = ast.unparse(node)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", text) or not RECEIVER.fullmatch(text.rsplit(".", 1)[-1]):
        return None
    return text


def reads(source: str) -> Iterator[tuple[int, str, str]]:
    """Each read of a named setting in source: its line, the mapping's dotted name and the name read."""
    tree = ast.parse(source)
    constants = _constants(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get" and (receiver := _receiver(func.value)):
                if (name := _name(node.args[0], constants)) is not None:
                    yield node.lineno, receiver, name
            elif getattr(func, "id", getattr(func, "attr", None)) == "_setting":
                if (name := _name(node.args[-1], constants)) is not None:
                    yield node.lineno, "_setting", name
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            if (receiver := _receiver(node.value)) and (name := _name(node.slice, constants)) is not None:
                yield node.lineno, receiver, name


def _settings() -> set[str]:
    passed = {option.name for option in passthrough.options() if option.refused is None}
    return {row.name for row in registry.rows()} | passed | set(secrets.names())


def _fields() -> set[str]:
    found = {option.field for option in words.BEFORE}
    for verb in words.VERBS.values():
        found |= {option.field for option in check.options_of(verb)}
        if verb.words is not None:
            found.add(verb.words.field)
    return found


def _files() -> list[Path]:
    return [path for folder in SCANNED for path in sorted((LIB / folder).rglob("*.py"))]


def unknown(relative: str, source: str, settings: set[str], fields: set[str]) -> list[str]:
    """Each read in source of a name no run's settings hold, as file:line receiver name."""
    run_set = _run_set(ast.parse(source))
    found = []
    for line, receiver, name in reads(source):
        other, _ = OTHER.get((relative, receiver), (set(), ""))
        if name in settings or name in run_set or name in other:
            continue
        if receiver == HANDLER_S_OWN and name in fields:
            continue
        found.append(f"{relative}:{line} {receiver} {name}")
    return found


def test_every_name_read_from_a_run_s_settings_is_a_row_or_an_option_passed_through() -> None:
    settings, fields = _settings(), _fields()
    failed: list[str] = []
    seen: dict[str, int] = {}
    for path in _files():
        relative = path.relative_to(LIB).as_posix()
        source = path.read_text()
        failed += unknown(relative, source, settings, fields)
        seen[relative.split("/")[0]] = seen.get(relative.split("/")[0], 0) + len(list(reads(source)))
    assert not failed, "a name read from a run's settings that no row and no option passed through has:\n" + "\n".join(
        failed
    )
    assert all(seen.get(folder, 0) > 10 for folder in SCANNED), seen


def test_code_reads_github_s_sign_in_settings_by_their_rows_and_the_unit_through_layer_2() -> None:
    source = (LIB / "engine" / "code.py").read_text()
    read = {name for _, receiver, name in reads(source) if receiver == "self.settings"}
    assert {"github_auth", "github_auth_method", "github_login_scopes"} <= read, read
    assert not {name for name in read if name.startswith("github_projects_auth")}
    assert "github_projects_login_scopes" not in read
    for module in ("code", "handoff", "destroy"):
        text = (LIB / "engine" / f"{module}.py").read_text()
        assert "claude-remote-control" not in text and '"claude_code_remote_control_service"' not in text, module


def test_a_name_that_is_no_setting_fails_by_its_file_line_and_name() -> None:
    settings, fields = _settings(), _fields()
    source = (
        'SERVICE = "claude_code_remote_control_service"\n'
        'a = self.settings.get("github_projects_auth")\n'
        "b = host.values[SERVICE]\n"
        'c = settings["no_such_setting"]\n'
        'd = _setting(ctx, "github_projects_login_scopes")\n'
        'e = values.get("take_over")\n'
        'f = self.values.get("take_over")\n'
        'g = report.get("no_such_setting")\n'
        'M: Final = "claude_code_install_methods"\n'
        "h = value.get(M)\n"
        'i = value["github_projects_auth_method"]\n'
        'RUN_SET: dict[str, object] = {"vm_repos": None}\n'
        'j = _setting(ctx, "vm_repos")\n'
    )
    assert unknown("engine/x.py", source, settings, fields) == [
        "engine/x.py:2 self.settings github_projects_auth",
        "engine/x.py:4 settings no_such_setting",
        "engine/x.py:5 _setting github_projects_login_scopes",
        "engine/x.py:7 self.values take_over",
        "engine/x.py:10 value claude_code_install_methods",
        "engine/x.py:11 value github_projects_auth_method",
    ]


def test_each_mapping_other_names_is_read_so_and_holds_no_setting() -> None:
    settings = _settings()
    read: dict[tuple[str, str], set[str]] = {}
    for path in _files():
        relative = path.relative_to(LIB).as_posix()
        for _, receiver, name in reads(path.read_text()):
            read.setdefault((relative, receiver), set()).add(name)
    for where, (names, why) in OTHER.items():
        assert names and why and names <= read.get(where, set()), where
        assert not names & settings, where
