"""machines.yml read from the fleet's files, held to its shape, and never written (lib/claude_vm/fleet/machines.py;
docs/architecture/engine.md §16.9).

Every case runs in this process against a fleet in the test's own home (conftest.py's aw_home): one host, nuc, at a
made-up name of its own, and the file written by the test. The example init prints loads two machines; each fault the
card names, and each rule beside it, is refused by the file and the line, with no value said back (each odd value holds
"odd"). The tracked-file guard's cases for the file are in tests/unit/test_tracked_files.py.
"""

from __future__ import annotations

import ast

import pytest
import yaml
from harness import REPO

from claude_vm.fleet import machines, paths
from claude_vm.fleet.machines import Machine

HOST_ADDRESS = "pve.example"
VMS = ("Alpha",)


@pytest.fixture
def home() -> paths.Home:
    where = paths.home(REPO)
    folder = paths.fleet_dir(where) / "hosts" / "nuc"
    folder.mkdir(parents=True)
    fields = {"address": HOST_ADDRESS, "token_user": "aw@pve", "token_id": "aw"}
    (folder / "host.yml").write_text(yaml.safe_dump(fields))
    return where


def _listed(home: paths.Home, text: str) -> list[Machine]:
    (paths.fleet_dir(home) / machines.FILE).write_text(text)
    return machines.load(home, vms=VMS)


def test_the_example_init_prints_loads_two_machines(home):
    assert _listed(home, machines.EXAMPLE) == [
        Machine(name="pi", address="192.0.2.40", user="me"),
        Machine(name="build-box", address="build.example.net", user="dev", port=2222, repos=("my-app", "my-lib")),
    ]


def test_what_the_shape_takes_beside_the_example(home):
    """A name with a dot is the owner's own choice, so its alias is taken; a host name with a trailing dot and an
    underscore is one word; an empty list of repositories is a list. No file, or an empty one, lists none."""
    assert machines.load(home, vms=VMS) == []
    assert _listed(home, "") == []
    text = "box.lan:\n  address: my_box.example.\n  user: dev_1\n  port: 65535\n  repos: []\n"
    taken = Machine(name="box.lan", address="my_box.example.", user="dev_1", port=65535, repos=())
    assert _listed(home, text) == [taken]


ENTRY = "pi:\n  address: 192.0.2.40\n  user: me\n"

FAULTS = [
    # The card's six, a name of two VMs' beside the first.
    ('"my pi odd":\n  address: 192.0.2.40\n  user: me\n', 1, "a machine's name is letters"),
    ('"pi,odd":\n  address: 192.0.2.40\n  user: me\n', 1, "a machine's name is letters"),
    ('pi:\n  address: "odd.example\\nProxyCommand odd"\n  user: me\n', 2, "address takes one IPv4 address"),
    (ENTRY + "  port: 0\n", 4, "port takes a port"),
    (ENTRY + "  odd_word: x\n", 4, "that key is none it takes"),
    (ENTRY + "pi:\n  address: odd.example\n  user: me\n", 4, "found a key given twice"),
    (ENTRY + "  identity_file: ~/.ssh/odd\n", 4, "a key file is this computer's own: keep it in client.yml"),
    # Beside them.
    ("pi:\n  address: 192.0.2.40\n", 1, "gives no user"),
    ("pi:\n", 1, "is no mapping"),
    ("- odd\n", 1, "is not a mapping of machines"),
    ("10.0.0.1:\n  address: 192.0.2.40\n  user: me\n", 1, "is its SSH alias, and this one cannot be"),
    ("nuc:\n  address: 192.0.2.40\n  user: me\n", 1, "is the name of a host of the fleet's"),
    (f"{HOST_ADDRESS}:\n  address: 192.0.2.40\n  user: me\n", 1, "is the address of a host of the fleet's"),
    ("alpha:\n  address: 192.0.2.40\n  user: me\n", 1, "is the name of a VM of the fleet's"),
    (ENTRY + "Pi:\n  address: 192.0.2.41\n  user: me\n", 4, "is named on line 1 too, in other letters' case"),
    ("pi:\n  address: '10.1'\n  user: me\n", 2, "address takes one IPv4 address"),
    ("pi:\n  address: 192.0.2.040\n  user: me\n", 2, "address takes an IPv4 address of four numbers"),
    ("pi:\n  address: -oodd\n  user: me\n", 2, "address takes one IPv4 address"),
    ("pi:\n  address: 192.0.2.40\n  user: odd@host\n", 3, "user takes the machine's own account"),
    (ENTRY + "  port: true\n", 4, "port takes a port"),
    (ENTRY + "  port: 65536\n", 4, "port takes a port"),
    (ENTRY + "  repos: [.odd]\n", 4, "repos takes a list of GitHub repositories"),
    (ENTRY + "  repos: odd-app\n", 4, "repos takes a list of GitHub repositories"),
    (ENTRY + "  repos: ['odd-a,odd-b']\n", 4, "repos takes a list of GitHub repositories"),
    ("pi:\n  address: '{{ odd }}'\n  user: me\n", 2, "a machine takes a value, never an expression"),
    ("pi: &odd\n  address: 192.0.2.40\n  user: me\n", 1, "found an anchor or an alias"),
]


@pytest.mark.parametrize(("text", "line", "words"), FAULTS)
def test_each_fault_is_refused_by_its_line_and_never_said_back(home, text, line, words):
    with pytest.raises(machines.Refused) as refused:
        _listed(home, text)
    said = str(refused.value)
    assert said.startswith(f"{paths.fleet_dir(home) / machines.FILE} line {line}: "), said
    assert words in said
    assert "odd" not in said


def _strings(tree: ast.AST) -> list[str]:
    """Every string constant of a module but its docstrings."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def _names_the_file(text: str) -> bool:
    """Whether a string is the file's name or a path to it, as a writer would be given it; a sentence is neither."""
    return text == machines.FILE or text.endswith(f"/{machines.FILE}")


def test_the_product_never_writes_machines_yml():
    """The file is the owner's alone: the module that reads it imports no writer of the fleet's files and calls no
    write, and no other module of the program names the file or a path to it, so none reaches it to write."""
    lib = REPO / "lib" / "claude_vm"
    module = lib / "fleet" / "machines.py"
    tree = ast.parse(module.read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert not imported & {"files", "store", "record"}
    called = {
        node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not {name for name in called if "write" in name or name in ("replace", "open", "unlink")}
    naming = [
        str(path.relative_to(REPO))
        for path in sorted(lib.rglob("*.py"))
        if path != module and any(_names_the_file(text) for text in _strings(ast.parse(path.read_text())))
    ]
    assert naming == []


def test_the_scan_reads_a_path_to_the_file_outside_a_docstring_alone():
    """The scan above finds a path to the file in a module's string, and neither its docstring nor a sentence."""
    tree = ast.parse('"""fleet/machines.yml"""\nWHERE = "fleet/machines.yml"\nSAID = "machines.yml, settings.yml"\n')
    assert [text for text in _strings(tree) if _names_the_file(text)] == ["fleet/machines.yml"]
