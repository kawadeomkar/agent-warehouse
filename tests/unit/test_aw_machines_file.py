"""machines.yml read from the fleet's files, held to its shape, and never written (lib/claude_vm/fleet/machines.py;
docs/architecture/engine/9-fleet.md §16.9).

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

HOST_ADDRESS = "pve-lab"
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
    """A host name with a trailing dot and an underscore is one word; an empty list of repositories is a list; a name
    of 63 characters is taken; loopback is an address (a tunnel's); a machine's name may be its own address. No file,
    or an empty one, lists none."""
    assert machines.load(home, vms=VMS) == []
    assert _listed(home, "") == []
    long = "b" * 63
    text = (
        "box:\n  address: my_box.example.\n  user: dev_1\n  port: 65535\n  repos: []\n"
        f"{long}:\n  address: 127.0.0.1\n  user: me\nnas:\n  address: NAS\n  user: me\n"
    )
    assert _listed(home, text) == [
        Machine(name="box", address="my_box.example.", user="dev_1", port=65535, repos=()),
        Machine(name=long, address="127.0.0.1", user="me"),
        Machine(name="nas", address="NAS", user="me"),
    ]


def test_automation_opts_a_machine_in_to_the_product_s_account_and_none_is_false(home):
    """Card L20d: automation true or false beside the rest; a machine that gives none is not opted in."""
    text = "pi:\n  address: 192.0.2.40\n  user: me\n  automation: true\nnas:\n  address: NAS\n  user: me\n"
    text += "box:\n  address: 192.0.2.41\n  user: me\n  automation: false\n"
    found = [(each.name, each.automation) for each in _listed(home, text)]
    assert found == [("pi", True), ("nas", False), ("box", False)]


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
    ("10.0.0.1:\n  address: 192.0.2.40\n  user: me\n", 1, "ssh reads this one as an address"),
    ("'3232235777':\n  address: 192.0.2.40\n  user: me\n", 1, "ssh reads this one as an address"),
    ("nuc:\n  address: 192.0.2.40\n  user: me\n", 1, "is a name no machine may take"),
    (ENTRY + "localhost:\n  address: 192.0.2.41\n  user: me\n", 4, "is a name no machine may take (localhost"),
    (ENTRY + "LOCALHOST:\n  address: 192.0.2.41\n  user: me\n", 4, "is a name no machine may take (localhost"),
    ("odd.example:\n  address: 192.0.2.40\n  user: me\n", 1, "is its SSH alias and has no dot"),
    (
        "pi:\n  address: Store\n  user: me\nstore:\n  address: 192.0.2.41\n  user: me\n",
        4,
        "is another machine's address",
    ),
    (ENTRY + "yes:\n  address: 192.0.2.41\n  user: me\n", 4, "YAML reads this one as a number, a boolean or a null"),
    (ENTRY + "~:\n  address: 192.0.2.41\n  user: me\n", 4, "YAML reads this one as a number, a boolean or a null"),
    (ENTRY + "007:\n  address: 192.0.2.41\n  user: me\n", 4, "YAML reads this one as a number, a boolean or a null"),
    # A quoted key and a plain one of one text are two keys: the plain one is refused on its own line, last or not.
    ('"yes":\n  address: 192.0.2.40\n  user: me\nyes:\n  address: 192.0.2.41\n  user: me\n', 4, "YAML reads"),
    ('"null":\n  address: 192.0.2.40\n  user: me\nnull:\n  address: 192.0.2.41\n  user: me\n' + ENTRY, 4, "YAML"),
    (f"{'b' * 61}odd:\n  address: 192.0.2.40\n  user: me\n", 1, "at most 63 characters"),
    # Review 328's high 2 (the coordinator's ruling, J1's rule made in J3): the command line reads _ as -.
    (ENTRY + "my_odd:\n  address: 192.0.2.41\n  user: me\n", 4, "a machine's name has no underscore"),
    ("pi:\n  address: 0.0.0.0\n  user: me\n", 2, "address takes an address a machine is reached at"),
    ("pi:\n  address: 255.255.255.255\n  user: me\n", 2, "address takes an address a machine is reached at"),
    ("pi:\n  address: 224.0.0.1\n  user: me\n", 2, "address takes an address a machine is reached at"),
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
    # Card L20d: the opt-in to the automation account is true or false, never a word that reads as one.
    (ENTRY + "  automation: odd\n", 4, "automation takes true or false"),
    (ENTRY + "  automation: 'true'\n", 4, "automation takes true or false"),
    (ENTRY + "  automation: 1\n", 4, "automation takes true or false"),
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


def test_vms_given_as_one_string_is_a_caller_s_fault_never_read_letter_by_letter(home):
    (paths.fleet_dir(home) / machines.FILE).write_text("a:\n  address: 192.0.2.40\n  user: me\n")
    with pytest.raises(TypeError, match="never one string"):
        machines.load(home, vms="alpha")


def test_hosts_that_cannot_be_read_refuse_the_file_by_its_name(home):
    """Where fleet/hosts/ cannot be read, no name can be held apart from the hosts': the file's own refusal says so."""
    (paths.fleet_dir(home) / machines.FILE).write_text(ENTRY)
    hosts_dir = paths.fleet_dir(home) / "hosts"
    hosts_dir.chmod(0)
    try:
        with pytest.raises(machines.Refused) as refused:
            machines.load(home, vms=VMS)
    finally:
        hosts_dir.chmod(0o700)
    where = paths.fleet_dir(home) / machines.FILE
    assert str(refused.value).startswith(f"{where}: no machine's name can be held apart from the fleet's hosts: ")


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


def _reaches_the_file(tree: ast.AST) -> bool:
    """Whether a module names the file: by a string outside its docstrings, by the reader's FILE imported, or by FILE
    read off the reader however the reader is imported."""
    if any(_names_the_file(text) for text in _strings(tree)):
        return True
    readers: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (node.module or "").endswith("machines") and alias.name == "FILE":
                    return True
                if alias.name == "machines":
                    readers.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            readers.update(alias.asname for alias in node.names if alias.asname and alias.name.endswith(".machines"))
    return any(
        isinstance(node, ast.Attribute)
        and node.attr == "FILE"
        and (
            (isinstance(node.value, ast.Name) and node.value.id in readers)
            or (isinstance(node.value, ast.Attribute) and node.value.attr == "machines")
        )
        for node in ast.walk(tree)
    )


# What the reader may import, by module and name. hosts and overrides hold writers of the fleet's files too, so each
# call the reader makes through what it imports is held to READER_CALLS by name.
READER_IMPORTS = {
    ("__future__", "annotations"),
    ("ipaddress", None),
    ("re", None),
    ("collections.abc", "Callable"),
    ("collections.abc", "Iterable"),
    ("collections.abc", "Mapping"),
    ("dataclasses", "dataclass"),
    ("pathlib", "Path"),
    ("claude_vm", "checks"),
    ("claude_vm.fleet", "hosts"),
    ("claude_vm.fleet", "overrides"),
    ("claude_vm.fleet", "paths"),
    ("claude_vm.schema", "patterns"),
    ("yaml", None),
}
READER_CALLS = {
    "dataclass",
    "ipaddress.IPv4Address",
    "checks.ADDRESS_LIKE_RE.fullmatch",
    "hosts.ACCOUNT.fullmatch",
    "hosts.Layout",
    "overrides.literals",
    "overrides._bytes",
    "paths.fleet_dir",
    "patterns.full",
    "re.compile",
    "yaml.SafeLoader",
}
# A call that writes, makes, moves or removes a file, or reaches a name nobody reads here: by a word of its name, or
# by the module it is called on.
WRITING_WORDS = ("write", "replace", "unlink", "rename", "copy", "move", "remove", "rmdir", "mkdir", "touch", "chmod")
WRITING_WORDS += ("truncate", "link", "open", "dump", "save")
BARE = ("open", "exec", "eval", "compile", "__import__", "getattr", "setattr")
WRITING_MODULES = ("os", "shutil", "io", "tempfile", "store", "files", "subprocess", "pathlib")


def _imports(tree: ast.AST) -> set[tuple[str, str | None]]:
    found: set[tuple[str, str | None]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found.update(("." * node.level + (node.module or ""), alias.name) for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update((alias.name, None) for alias in node.names)
    return found


def _dotted(node: ast.expr) -> list[str] | None:
    """An attribute chain off a name, as its words (hosts.fleet_files.folder); None where it starts elsewhere."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        under = _dotted(node.value)
        return None if under is None else [*under, node.attr]
    return None


def _calls_through_imports(tree: ast.AST) -> list[str]:
    """Each call a module makes through a name it imports, by its dotted name."""
    imported = {
        alias.asname or alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (words := _dotted(node.func)) and words[0] in imported:
            found.append(".".join(words))
    return found


def _writes(tree: ast.AST) -> list[str]:
    """Each call of a module that may write a file, by how it is called."""
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in BARE:
            found.append(func.id)
        elif isinstance(func, ast.Attribute) and (
            any(word in func.attr.lower() for word in WRITING_WORDS)
            or (isinstance(func.value, ast.Name) and func.value.id in WRITING_MODULES)
        ):
            found.append(func.attr)
    return found


CARRIERS = {
    "lib/claude_vm/control/layer.py": "the service hands a job the file's text as it lies, read by _listed (card L58)",
    "lib/claude_vm/fleet/export.py": "init --export carries the file into an export as it lies, read by _file (D14)",
}
COPIERS = {
    "lib/claude_vm/control/service/opened.py": {
        "_relist": "the controller's copy of the machines.yml a computer sent, once machines.load takes it (L69)",
    },
}


def _names_file(node: ast.AST, holding: frozenset[str] = frozenset()) -> bool:
    """Whether node names the reader's FILE, a path to it as a string, or a name of holding, the module's own names
    whose value names it."""
    return any(
        (isinstance(each, ast.Attribute) and each.attr == "FILE" and ast.unparse(each.value) == "machines")
        or (isinstance(each, ast.Constant) and isinstance(each.value, str) and _names_the_file(each.value))
        or (isinstance(each, ast.Name) and each.id in holding)
        for each in ast.walk(node)
    )


def _loaded_first(function: ast.AST, holding: frozenset[str]) -> bool:
    """Whether function writes the file (a writing call that names it, or a name of function's own holding it) only
    after a try of its body that calls machines.load and whose every handler raises, as _relist (review 693's L6)."""
    named = set(holding)
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and _names_file(node.value, frozenset(named)):
            named |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    writes = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and _writes(ast.Expr(node)) and _names_file(node, frozenset(named))
    ]
    tries = [
        each
        for each in getattr(function, "body", [])
        if isinstance(each, ast.Try)
        and each.handlers
        and all(handler.body and isinstance(handler.body[-1], ast.Raise) for handler in each.handlers)
        and any(isinstance(call, ast.Call) and ast.unparse(call.func) == "machines.load" for call in ast.walk(each))
    ]
    return bool(writes) and any(all(write.lineno > each.end_lineno for write in writes) for each in tries)


def _holding(tree: ast.Module) -> frozenset[str]:
    """The names a module assigns at its top whose value names the reader's FILE, as export.py's TOP does."""
    return frozenset(
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None and _names_file(node.value)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    )


# The one module but the carrier that reads an export's members (export.read): init --import's, which writes each by
# its name, machines.yml among them, in the functions named here alone (D15).
IMPORTERS = {
    "lib/claude_vm/fleet/importing.py": {
        "_members_written": "writes each member export.read returned, by its name, into the staged fleet folder",
    },
}


def _reads_members(tree: ast.AST) -> bool:
    """Whether a module reads an export's members: export.read called, or read imported from export."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("export"):
            if any(alias.name == "read" for alias in node.names):
                return True
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("export.read"):
            return True
    return False


def _writes_by_member(function: ast.AST) -> bool:
    """Whether a function writes a file by a name a loop of its takes from a mapping's items or keys."""
    for loop in ast.walk(function):
        if not (isinstance(loop, ast.For) and isinstance(loop.iter, ast.Call)):
            continue
        if not (isinstance(loop.iter.func, ast.Attribute) and loop.iter.func.attr in ("items", "keys")):
            continue
        names = {each.id for each in ast.walk(loop.target) if isinstance(each, ast.Name)}
        for node in ast.walk(loop):
            if isinstance(node, ast.Call) and _writes(ast.Expr(node)):
                given = [*node.args, *node.keywords]
                used = {each.id for arg in given for each in ast.walk(arg) if isinstance(each, ast.Name)}
                if used & names or _named_from(loop, used, names):
                    return True
    return False


def _named_from(loop: ast.For, used: set[str], names: set[str]) -> bool:
    """Whether a name used is assigned in loop from one of names: path = folder / name."""
    return any(
        isinstance(node, ast.Assign)
        and {target.id for target in node.targets if isinstance(target, ast.Name)} & used
        and {each.id for each in ast.walk(node.value) if isinstance(each, ast.Name)} & names
        for node in ast.walk(loop)
    )


def test_the_product_never_writes_machines_yml():
    """The file is the owner's alone: the reader imports nothing but what it reads by and calls no writer, and no other
    module of the program names the file, by a path or by the reader's FILE, so none reaches it to write, but a carrier
    (CARRIERS), which reads it as it lies and whose functions that name it, or a name of its own that holds it (TOP),
    call no writer; and the controller's copier (COPIERS), whose one writer of its copy has machines.load take it."""
    lib = REPO / "lib" / "claude_vm"
    module = lib / "fleet" / "machines.py"
    tree = ast.parse(module.read_text())
    assert _imports(tree) <= READER_IMPORTS
    assert set(_calls_through_imports(tree)) <= READER_CALLS
    assert _writes(tree) == []
    naming = [
        str(path.relative_to(REPO))
        for path in sorted(lib.rglob("*.py"))
        if path != module and _reaches_the_file(ast.parse(path.read_text()))
    ]
    assert naming == sorted({**CARRIERS, **COPIERS}) and all(CARRIERS.values())
    for carrier in sorted({**CARRIERS, **COPIERS}):
        tree = ast.parse((REPO / carrier).read_text())
        holding = _holding(tree)
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
        carrying = [function for function in functions if _names_file(function, holding)]
        writing = [function for function in carrying if _writes(function)]
        assert carrying and [function.name for function in writing] == list(COPIERS.get(carrier, {})), carrier
        assert all(_loaded_first(function, holding) for function in writing), carrier
    reading = [
        str(path.relative_to(REPO)) for path in sorted(lib.rglob("*.py")) if _reads_members(ast.parse(path.read_text()))
    ]
    assert reading == sorted(IMPORTERS)
    for path in sorted(lib.rglob("*.py")):
        rel = str(path.relative_to(REPO))
        tree = ast.parse(path.read_text())
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        by_member = [function.name for function in functions if _writes_by_member(function)]
        if rel in IMPORTERS or _reads_members(tree):
            assert sorted(by_member) == sorted(IMPORTERS.get(rel, {})), rel


@pytest.mark.parametrize(
    ("source", "reaches"),
    [
        ('WHERE = "fleet/machines.yml"\n', True),
        ("from claude_vm.fleet import machines\nmachines.FILE\n", True),
        ("from claude_vm.fleet import machines as m\nm.FILE\n", True),
        ("from . import machines\nmachines.FILE\n", True),
        ("from claude_vm.fleet.machines import FILE\n", True),
        ("import claude_vm.fleet.machines\nclaude_vm.fleet.machines.FILE\n", True),
        ("import claude_vm.fleet.machines as m\nm.FILE\n", True),
        ('"""fleet/machines.yml"""\nSAID = "machines.yml, settings.yml"\n', False),
        ("from claude_vm.fleet import machines\nmachines.load(home, vms=())\nother.FILE\n", False),
    ],
)
def test_the_scan_finds_each_way_a_module_names_the_file(source, reaches):
    assert _reaches_the_file(ast.parse(source)) is reaches


RAISED = "    try:\n        machines.load(h, vms=())\n    except ValueError:\n        raise\n"
NAMED = "    path = h / machines.FILE\n"
COPIED = "    store.replace(path, t)\n"
WRITTEN = "    (h / 'machines.yml').write_text(t)\n"


@pytest.mark.parametrize(
    ("source", "first"),
    [
        ("def f(h, t):\n" + NAMED + RAISED + COPIED, True),
        ("async def f(h, t):\n" + RAISED + WRITTEN, True),
        ("def f(h, t):\n" + NAMED + COPIED + RAISED, False),
        ("def f(h, t):\n" + RAISED.replace("raise", "pass") + WRITTEN, False),
        ("def f(h, t):\n    machines.load(h, vms=())\n" + WRITTEN, False),
    ],
)
def test_a_copier_writes_the_file_only_after_its_reader_refused_nothing(source, first):
    [function] = ast.parse(source).body
    assert _loaded_first(function, frozenset()) is first


LOOP = "def f(members):\n    for name, data in members.items():\n"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (f"{LOOP}        (folder / name).write_bytes(data)\n", True),
        (f"{LOOP}        path = folder / name\n        said(path, data)\n", False),
        (f"{LOOP}        path = folder / name\n        os.open(path, 0)\n", True),
        ("def f(members):\n    for name in members.keys():\n        shutil.copy(name, there)\n", True),
        (f"{LOOP}        print(name)\n    os.replace(a, b)\n", False),
    ],
)
def test_the_scan_sees_a_write_by_a_member_s_name(source, found):
    assert _writes_by_member(ast.parse(source).body[0]) is found


def test_the_scan_finds_each_way_the_reader_could_write():
    found = _writes(ast.parse('open(p, "w")\nshutil.copyfile(a, b)\nos.replace(a, b)\nPath(p).write_text("")\n'))
    assert found == ["open", "copyfile", "replace", "write_text"]
    source = "from claude_vm.fleet import hosts, overrides\nhosts.fleet_files.folder(x)\noverrides.set(h, 'a', 'b')\n"
    assert _calls_through_imports(ast.parse(source + "hosts.Layout(h).named_hosts()\nlocal.write(x)\n")) == [
        "hosts.fleet_files.folder",
        "overrides.set",
        "hosts.Layout",
    ]
    assert _imports(ast.parse("import shutil\nfrom claude_vm.fleet import files\n")) == {
        ("shutil", None),
        ("claude_vm.fleet", "files"),
    }
