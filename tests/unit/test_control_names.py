"""The add-on's names, spelled once in lib/claude_vm/control/names.py (docs/architecture/engine/11-control.md §16.11).

Every account, group, unit, socket, directory, file, peer role and job kind the add-on gives a controller is a constant
of names.py, and no other file under lib/claude_vm/control/ or roles/controller/ spells one, in its text or its own
name: not whole, not in the form a unit's line takes (a directory relative to /run, /var/lib or /var/cache, a socket
after %t), not as anything that begins with aw-, and not from names.PREFIX or names.DIRECTORY. A role's file named for
a unit of names.UNITS is that unit's. And a name that is a piece of another (a root, a directory with a name under it,
a socket's or file's own name, an account a unit begins with) is used only whole: nothing that holds a letter (a
job's %i aside), and no other name, is joined to it, by +, /, %, format, an f-string or a path's join in code, or by
~, +, a joining filter or text against {{ }} in a role's file, a loop's variable aside.

What the scan follows in code: the module however imported, a constant imported from it, and, within one function or
at the top, a variable assigned a name whole, a parameter defaulting to one, and a loop over names.py's collections; a
class's field assigned one, by its name. What it does not: a name kept in a dict or another container of the file's
own, returned by a function, or passed in as an argument; two variables glued in a template ({{ a }}/{{ b }}), a loop's
variable glued to anything; and Ansible's bare Jinja (that:, when:). names.py imports the standard library alone,
since the bridge's programs and the updater read it where no package of the release is installed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import string
import subprocess
import sys
from pathlib import Path

import pytest
from harness import REPO, repo_files

from claude_vm.control import names
from claude_vm.schema.words import VERBS

LIB = REPO / "lib"
NAMES = LIB / "claude_vm" / "control" / "names.py"
# Where a name could be spelled again: the add-on's code, and the controller's role once it exists.
SCANNED = ("lib/claude_vm/control", "roles/controller")
# sun_path is 108 bytes on Linux and 104 on macOS, where the add-on's tests run too; the card asks for under 100.
SOCKET_BYTES = 100
# A Linux account's or group's name as useradd takes it, at most 32 bytes.
ACCOUNT = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
# A unit's name as systemd takes it, a template's included.
UNIT = re.compile(r"[a-z0-9-]+@?\.(?:service|socket|timer|slice)\Z")
# needrestart's override for the product's units, which L16 writes into names.NEEDRESTART: a library's update must
# never restart a running job's unit (which would end the job) or the key holder (which would seal the store).
NEEDRESTART_OVERRIDE = re.compile(r"\Aaw-")
# The roots names.py builds its names from: read nowhere else, since a name built from one is a name spelled again.
# Neither is looked for as text: every account, group and unit begins with aw- (AW finds those), and agent-warehouse
# alone is the product's name, which a pool's mark or a VM's label says too.
ROOTS = {"PREFIX", "DIRECTORY"}
AW = re.compile(r"\baw-")
# Where a unit's line or a task places a path: a name found after one of these is found in the form the line writes.
BASES = ("/run/", "/var/lib/", "/var/cache/", "/etc/", "/opt/", "/usr/lib/")
# A name with one of these in it is found anywhere in a file's text; one without, a word, as a whole Python string.
DISTINCT = frozenset("/-._")
# A socket's or file's own name that other programs' paths end in too, looked for only in its whole path: Proxmox's
# status/current, which a status read asks for; any program's socket; a machine's ~/.ssh/authorized_keys.
COMMON = {"current", "socket", "authorized_keys"}
# A job kind named for a verb of the base's (names.DEPLOY): a word command lines and approvals' table say as the verb.
VERB_WORDS = frozenset(VERBS)
# §16.11: a string of names.py that is a piece of another (PIECES) is used only whole. What is glued to it, up to one
# of these, may hold no letter and no other name: names.STATE + "/jobs" and {{ controller_directory }}/jobs build a name
# again; f"{names.JOBS_RUN}/{job}", "cannot reach " + names.API_SOCKET and User={{ controller_job }} do not.
GLUE_ENDS = re.compile(r"[\s=\"',;()\[\]<>]")
LETTER = re.compile(r"[^\W\d_]")
# A job's instance (%i, %I) is the unit's own; every other specifier is a letter, since %t/ and %S/ are /run/ and
# /var/lib/ (names.in_unit writes those).
SPECIFIER = re.compile(r"%[iI]")
# A piece of another name, a name that is none, and any other value.
NAME, WHOLE, OTHER = "\0", "\2", "\1"
# A role's loop variable, which the scan cannot read: Ansible's own, and a task's loop_var.
LOOP_VAR = re.compile(r"loop_var:\s*['\"]?(\w+)")
# Calls that take a name whole (a path made of it, its bytes), and those that join their arguments with a /.
WHOLE_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "str", "fspath", "fsencode"}
PATH_JOINS = {"join", "joinpath"}
# What takes a piece of a name or rewrites it: a string's methods, a path's parts, and os.path's.
CUTS = {
    *("replace", "removeprefix", "removesuffix", "split", "rsplit", "partition", "rpartition", "strip", "lstrip"),
    *("rstrip", "upper", "lower", "title", "capitalize", "casefold", "translate", "joinpath", "relative_to"),
    *("with_name", "with_stem", "with_suffix", "parent", "parents", "name", "stem", "suffix", "suffixes", "parts"),
}
CUT_CALLS = {"basename", "dirname", "splitext", "relpath", "commonpath"}
PERCENT = re.compile(r"%(?:\((\w+)\))?[-#0 +]*(?:\d+|\*)?(?:\.\d+)?([a-zA-Z%])")
JINJA = re.compile(r"\{\{(.*?)\}\}|\{%(.*?)%\}", re.DOTALL)
QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
# Jinja's ways to join: ~, +, %, and the filters that join or rewrite a string.
JINJA_JOIN = re.compile(r"~|\+|%|\|\s*(?:join|format|path_join|replace|regex_replace)\b")


def _constants() -> dict[str, str]:
    """Every module-level string of names.py, by its constant's name, a Role's value among them."""
    found = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    found.update({f"Role.{role.name}": role.value for role in names.Role})
    return found


def _spellings() -> tuple[set[str], set[str], set[str]]:
    """What the scan looks for: texts, found anywhere in a file's text or name (a name with a /, -, . or _, and each
    path's form relative to a base); words, found as a whole Python string; and leaves, the word that ends a socket's or
    a file's path, found after a / too."""
    texts, words = set(), set()
    for key, value in _constants().items():
        if key in ROOTS or value in COMMON or value in VERB_WORDS:
            continue
        (texts if DISTINCT & set(value) else words).add(value)
        for base in BASES:
            if value.startswith(base) and "/" in value.removeprefix(base):
                texts.add(value.removeprefix(base))
    leaves = {path.rsplit("/", 1)[1] for path in (*names.SOCKETS, *names.FILES)}
    return texts, words, {leaf for leaf in leaves if not DISTINCT & set(leaf)} - COMMON


def _pieces() -> frozenset[str]:
    """The names another name begins or ends with: the roots, a directory with a name under it (and its relative form),
    a socket's or file's own name, an account a unit begins with, a role an account ends with."""
    values = set(_constants().values())
    return frozenset(
        value
        for value in values
        if any(other != value and (other.startswith(value) or other.endswith(value)) for other in values)
    )


PIECES = _pieces()


def _glued(rendered: str, *, names_apart: bool) -> list[str]:
    """Each run of rendered (a piece marked NAME, a whole name WHOLE, any other value OTHER) in which a piece has a
    letter glued to it, or, where names_apart, another name."""
    runs = []
    for run in GLUE_ENDS.split(rendered):
        named = run.count(NAME) + run.count(WHOLE)
        if NAME in run and (LETTER.search(SPECIFIER.sub("", run)) or (names_apart and named > 1)):
            runs.append(run)
    return runs


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (base := _dotted(node.value)):
        return f"{base}.{node.attr}"
    return None


class _Names:
    """What a Python file reads of names.py: the module by whatever it is imported as, a constant imported from it, and,
    within one function or at the module's top, a variable assigned one whole, a parameter defaulting to one, and a
    loop over one of its collections; and anywhere, a class's field assigned one, by the field's name."""

    def __init__(self, tree: ast.Module) -> None:
        self.modules: set[str] = set()
        self.imported: dict[str, str] = {}
        self.bound: dict[str, tuple[str, bool]] = {}
        self.fields: dict[str, tuple[str, bool]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.modules |= {alias.asname or alias.name for alias in node.names if alias.name.endswith(".names")}
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    if alias.name == "names" and (module.endswith("control") or (node.level and not module)):
                        self.modules.add(alias.asname or alias.name)
                    elif module.rsplit(".", 1)[-1] == "names":
                        self.imported[alias.asname or alias.name] = alias.name
        for node in ast.walk(tree):
            for field in ast.iter_child_nodes(node) if isinstance(node, ast.ClassDef) else ():
                if isinstance(field, ast.Assign | ast.AnnAssign) and field.value and (label := self.label(field.value)):
                    targets = field.targets if isinstance(field, ast.Assign) else [field.target]
                    self.fields |= {target.id: label for target in targets if isinstance(target, ast.Name)}

    def enter(self, scope: ast.AST, own: list[ast.AST], outer: dict[str, tuple[str, bool]]) -> None:
        """Bind what scope's own nodes assign a name, over what outer bound and scope does not assign again."""
        assigned = {target.id for node in own for target in _targets(node) if isinstance(target, ast.Name)}
        arguments = scope.args if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) else None
        parameters = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs] if arguments else []
        self.bound = {key: value for key, value in outer.items() if key not in assigned | {p.arg for p in parameters}}
        if arguments:
            positional = [*arguments.posonlyargs, *arguments.args]
            defaults = [*zip(positional[len(positional) - len(arguments.defaults) :], arguments.defaults, strict=True)]
            defaults += [*zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)]
            self.bound |= {arg.arg: label for arg, default in defaults if default and (label := self.label(default))}
        assigning = [node for node in own if _targets(node)]
        for _ in range(len(assigning) + 1):
            before = dict(self.bound)
            for node in assigning:
                if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
                    label = self.each(node.iter)
                else:
                    label = self.label(node.context_expr if isinstance(node, ast.withitem) else node.value)
                if label:
                    self.bound |= {target.id: label for target in _targets(node) if isinstance(target, ast.Name)}
            if self.bound == before:
                break

    def resolve(self, node: ast.expr | None) -> tuple[str, object] | None:
        """The path within names.py that node reads, and what it holds there."""
        dotted = _dotted(node) if node is not None else None
        if dotted is None:
            return None
        head, _, rest = dotted.partition(".")
        if head in self.imported:
            path = self.imported[head] + (f".{rest}" if rest else "")
        elif module := next((name for name in self.modules if dotted.startswith(f"{name}.")), None):
            path = dotted.removeprefix(f"{module}.")
        else:
            return None
        value: object = names
        for attribute in path.split("."):
            value = getattr(value, attribute, None)
        return (path, value) if value is not None else None

    def label(self, node: ast.expr | None) -> tuple[str, bool] | None:
        """names.X where node is a string of names.py, whole or wrapped whole (Path(names.RUN)), and whether it is a
        piece of another; else None."""
        if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
            if (_dotted(node.func) or "").rsplit(".", 1)[-1] in WHOLE_CALLS:
                return self.label(node.args[0])
        if isinstance(node, ast.Name) and node.id in self.bound:
            return self.bound[node.id]
        if isinstance(node, ast.Subscript) and (members := self.each(node.value)):
            return members
        if (found := self.resolve(node)) and isinstance(found[1], str):
            return f"names.{found[0]}", found[1] in PIECES
        if isinstance(node, ast.Attribute) and node.attr in self.fields:
            return self.fields[node.attr]
        return None

    def each(self, node: ast.expr | None) -> tuple[str, bool] | None:
        """names.X[] where node is one of names.py's collections of strings, and whether any is a piece."""
        found = self.resolve(node)
        if found is None or isinstance(found[1], str) or not hasattr(found[1], "__iter__"):
            return None
        members = [member for member in found[1] if isinstance(member, str)]
        return (f"names.{found[0]}[]", any(member in PIECES for member in members)) if members else None

    def render(self, parts: list[ast.expr], separator: str = "") -> tuple[str, list[str]]:
        """parts joined by separator, each a name (NAME), a literal (itself) or another value (OTHER)."""
        rendered, labels = [], []
        for part in parts:
            if label := self.label(part):
                rendered.append(NAME if label[1] else WHOLE)
                labels.append(label[0])
            elif isinstance(part, ast.Constant) and isinstance(part.value, str):
                rendered.append(part.value)
            else:
                rendered.append(OTHER)
        return separator.join(rendered), labels

    def joined(self, node: ast.AST) -> list[str]:
        """The names node joins to what it may not (as _glued), or cuts (a slice, a piece of a path, a rewrite)."""
        if isinstance(node, ast.Subscript) and (label := self.label(node.value)):
            return [f"{label[0]}[]"]
        if isinstance(node, ast.Attribute) and node.attr in CUTS and not self.label(node):
            if label := self.label(node.value):
                return [f"{label[0]}.{node.attr}"]
        if isinstance(node, ast.Call) and (_dotted(node.func) or "").rsplit(".", 1)[-1] in CUT_CALLS:
            return [f"{label[0]} cut" for label in map(self.label, node.args) if label]
        rendered, labels = self.pieces(node)
        return [f"{label} joined" for label in labels] if _glued(rendered, names_apart=True) else []

    def pieces(self, node: ast.AST) -> tuple[str, list[str]]:
        if isinstance(node, ast.JoinedStr):
            parts = [value.value if isinstance(value, ast.FormattedValue) else value for value in node.values]
            return self.render(parts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Div):
            return self.render(_chain(node, type(node.op)), "/" if isinstance(node.op, ast.Div) else "")
        if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add | ast.Div):
            return self.render([node.target, node.value], "/" if isinstance(node.op, ast.Div) else "")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _is_str(node.left):
            arguments = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            keyed = (
                dict(zip(node.right.keys, node.right.values, strict=True)) if isinstance(node.right, ast.Dict) else {}
            )
            return self.template(node.left.value, arguments, {_key(key): value for key, value in keyed.items()})
        if not isinstance(node, ast.Call):
            return "", []
        function = _dotted(node.func) or (node.func.attr if isinstance(node.func, ast.Attribute) else "")
        last = function.rsplit(".", 1)[-1]
        if isinstance(node.func, ast.Attribute) and _is_str(node.func.value):
            separator = node.func.value.value
            if last == "format":
                keywords = {keyword.arg: keyword.value for keyword in node.keywords}
                return self.template(separator, node.args, keywords, braces=True)
            if last == "join" and node.args and isinstance(node.args[0], ast.List | ast.Tuple | ast.Set):
                return self.render(node.args[0].elts, separator)
            return "", []
        if last in PATH_JOINS or (last in WHOLE_CALLS and len(node.args) > 1):
            receiver = [node.func.value] if last == "joinpath" and isinstance(node.func, ast.Attribute) else []
            return self.render([*receiver, *node.args], "/")
        if node.args and _is_str(node.args[0]) and PERCENT.search(node.args[0].value):
            return self.template(node.args[0].value, node.args[1:], {})
        return "", []

    def template(
        self, template: str, arguments: list[ast.expr], keywords: dict, *, braces: bool = False
    ) -> tuple[str, list[str]]:
        """A %- or {}-template filled with its arguments: each field the argument's mark."""
        rendered, labels, position = [], [], iter(arguments)
        fields = []
        if braces:
            for literal, field, _, _ in string.Formatter().parse(template):
                rendered.append(literal)
                if field is not None:
                    fields.append(field.split(".")[0].split("[")[0])
                    rendered.append(None)
        else:
            last = 0
            for match in PERCENT.finditer(template):
                rendered.append(template[last : match.start()])
                last = match.end()
                if match.group(2) == "%":
                    rendered.append("%")
                else:
                    fields.append(match.group(1) or "")
                    rendered.append(None)
            rendered.append(template[last:])
        filled = []
        for piece in rendered:
            if piece is not None:
                filled.append(piece)
                continue
            field = fields.pop(0)
            argument = keywords.get(field) if field and not field.isdigit() else None
            if field.isdigit():
                argument = arguments[int(field)] if int(field) < len(arguments) else None
            elif not field:
                argument = next(position, None)
            piece, label = self.render([argument]) if argument is not None else (OTHER, [])
            filled.append(piece)
            labels += label
        return "".join(filled), labels


def _chain(node: ast.expr, operator: type) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, operator):
        return [*_chain(node.left, operator), *_chain(node.right, operator)]
    return [node]


def _is_str(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _key(node: ast.expr | None) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _targets(node: ast.AST) -> list[ast.expr]:
    """What node assigns: an assignment's targets, a loop's, a with's, a walrus's, each unpacked."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr | ast.For | ast.AsyncFor | ast.comprehension):
        targets = [node.target]
    elif isinstance(node, ast.withitem):
        targets = [node.optional_vars] if node.optional_vars else []
    else:
        return []
    return [name for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)]


def _scopes(tree: ast.Module) -> list[tuple[ast.AST, list[ast.AST]]]:
    """The module and each function, the module's first, with its own nodes (not a nested function's)."""
    scopes, waiting = [], [tree]
    while waiting:
        scope, own = waiting.pop(0), []
        stack = list(ast.iter_child_nodes(scope))
        while stack:
            node = stack.pop()
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                waiting.append(node)
                stack.extend([*node.args.defaults, *[default for default in node.args.kw_defaults if default]])
                continue
            own.append(node)
            stack.extend(ast.iter_child_nodes(node))
        scopes.append((scope, own))
    return scopes


def _joined_in_python(tree: ast.Module) -> set[str]:
    read, found, top = _Names(tree), set(), {}
    for scope, own in _scopes(tree):
        read.enter(scope, own, top)
        if scope is tree:
            top = read.bound
        found |= {joined for node in own for joined in read.joined(node)}
    return found


def _joined_in_text(text: str) -> set[str]:
    """A template's or unit file's joins: a Jinja expression that joins a literal holding a letter (~, +, a filter), and
    text with a letter glued against an expression, which might hold a name."""
    found, loop = set(), {"item", *LOOP_VAR.findall(text)}

    def looped(expression: str) -> bool:
        return (first := re.match(r"\s*(\w+)", expression)) is not None and first.group(1) in loop

    for match in JINJA.finditer(text):
        expression = match.group(1) if match.group(1) is not None else match.group(2)
        literals = [literal[1:-1] for literal in QUOTED.findall(expression)]
        joins = JINJA_JOIN.search(QUOTED.sub("''", expression))
        if joins and any(LETTER.search(literal) for literal in literals) and not looped(expression):
            found.add(f"{{{{{expression.strip()}}}}} joined")
    rendered = JINJA.sub(
        lambda match: "\n" if match.group(1) is None else OTHER if looped(match.group(1)) else NAME, text
    )
    found |= {f"{run.replace(NAME, '{{ }}')} glued" for run in _glued(rendered, names_apart=False)}
    return found


def _text(path: Path) -> str | None:
    """A scanned file's text, or None where it is no UTF-8 text (an image, a packed archive)."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _spelled_in(name: str, text: str | None) -> set[str]:
    """What a scanned file spells of names.py, by its path from the checkout's top and its text (None where it is no
    UTF-8 text): each name, the form it was found in, or the join that builds one."""
    texts, words, leaves = _spellings()
    found, (folder, _, own) = set(), name.rpartition("/")
    # A role's file named for a unit of names.UNITS is that unit's, which the role's loop over the units finds by it.
    named = folder if name.startswith("roles/controller/") and own.removesuffix(".j2") in names.UNITS else name
    for where in (named, text or ""):
        found |= {spelled for spelled in texts if spelled in where}
        found |= {f"/{leaf}" for leaf in leaves if re.search(rf"/{re.escape(leaf)}(?![\w./-])", where)}
        found |= {match.group() for match in AW.finditer(where)}
    if text is not None and name.endswith(".py"):
        tree = ast.parse(text)
        strings = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)}
        found |= words & strings
        found |= {
            f"names.{node.attr}" for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr in ROOTS
        }
        imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names]
        found |= {f"names.{alias}" for alias in imported if alias in ROOTS}
        found |= _joined_in_python(tree)
    elif text is not None:
        found |= _joined_in_text(text)
    return found


def test_no_name_is_spelled_anywhere_else_under_control_or_the_controller_s_role() -> None:
    """A name written a second time drifts from the first: the unit file listens on one path and the code connects to
    another. Each must be read from names.py. The files are git's, so what it ignores is never read; a file that is no
    UTF-8 text is held by its name alone."""
    scanned = [path for path in repo_files(*SCANNED, untracked=True) if path != NAMES]
    assert LIB / "claude_vm" / "control" / "__init__.py" in scanned
    spelled = {}
    for path in scanned:
        if found := _spelled_in(str(path.relative_to(REPO)), _text(path)):
            spelled[str(path.relative_to(REPO))] = sorted(found)
    assert spelled == {}


SPELLED = [
    # Review 321's probes: a unit file in systemd's own forms, named by its unit.
    (
        "roles/controller/files/aw-job@.service",
        "RuntimeDirectory=agent-warehouse/jobs/%i\nStateDirectory=agent-warehouse/jobs\n"
        "CacheDirectory=agent-warehouse/uv\n",
        {names.JOBS_RUNTIME, names.UV_CACHE_DIRECTORY},
    ),
    ("roles/controller/files/aw-broker.socket", "ListenStream=%t/agent-warehouse/api.sock\n", {"aw-", "api.sock"}),
    ("roles/controller/files/one.socket", "ListenStream=%t/agent-warehouse/api.sock\n", {"agent-warehouse/api.sock"}),
    ("roles/controller/files/one.socket", f"ListenStream={names.API_SOCKET}\n", {names.API_SOCKET}),
    # A leaf joined to a constant, in code and in a template.
    (
        "lib/claude_vm/control/r321_probe.py",
        "from pathlib import Path\nfrom claude_vm.control import names\nAPI = Path(names.RUN) / 'api.sock'\n"
        "PAGE = f'{names.RUN}/page.sock'\nSIGNERS = names.CONFIG + '/release_signers'\n",
        {"api.sock", "page.sock", "release_signers"},
    ),
    (
        "roles/controller/templates/web.socket.j2",
        "ListenStream={{ controller_run }}/page.sock\nSocketGroup={{ controller_prefix }}api\n",
        {"page.sock", "{{ }}api glued"},
    ),
    # A unit or an account by the prefix or a glob, in code and in a task.
    (
        "lib/claude_vm/control/r321_probe.py",
        "from claude_vm.control import names\nGLOB = 'aw-job@*.service'\nKICK = f'{names.PREFIX}kick.timer'\n"
        "USER = names.PREFIX + 'engine'\n",
        {"aw-", "names.PREFIX"},
    ),
    ("roles/controller/tasks/main.yml", "- command: systemctl list-units 'aw-job@*.service'\n", {"aw-"}),
    ("lib/claude_vm/control/probe.py", "from claude_vm.control.names import DIRECTORY\n", {"names.DIRECTORY"}),
    # A word: a role, root and a program's own name, as a whole Python string; the program's after a / anywhere.
    ("lib/claude_vm/control/probe.py", f"ROLE = '{names.Role.JUMP}'\nWHO = 'root'\n", {"jump", "root"}),
    (
        "lib/claude_vm/control/probe.py",
        "import os\nfrom claude_vm.control import names\nBRIDGE = os.path.join(names.PROGRAMS, 'bridge')\n",
        {"bridge"},
    ),
    ("roles/controller/files/one.conf", "ForceCommand {{ controller_programs }}/bridge\n", {"/bridge"}),
    ("lib/claude_vm/control/probe.py", f"KIND = '{names.READ_STATUS}'\n", {names.READ_STATUS}),
    # Review 323's probes: a directory's own name joined to a constant, and two constants joined.
    (
        "lib/claude_vm/control/r323_probe.py",
        "import os\nfrom pathlib import Path\nfrom claude_vm.control import names\nJOBS = names.STATE + '/jobs'\n"
        "AGENT = Path(names.RUN) / 'ssh-agent'\nRELEASES = os.path.join(names.INSTALL, 'releases')\n"
        "KEYS = f'{names.STATE}/keys'\nUV = f'{names.CACHE}/uv'\n",
        {"names.STATE joined", "names.RUN joined", "names.INSTALL joined", "names.CACHE joined"},
    ),
    (
        "lib/claude_vm/control/r323_probe.py",
        "from claude_vm.control import names\nUNIT = f'{names.JOB}@{job_id}.service'\nSOCKET = f'{names.JOB}.socket'\n"
        "AGAIN = f'{names.RUN}/{names.JOB_SOCKET_NAME}'\n",
        {"names.JOB joined", "names.RUN joined", "names.JOB_SOCKET_NAME joined"},
    ),
    # ...and a directory's own name, or the prefix, joined in a template.
    (
        "roles/controller/templates/aw-job@.service.j2",
        "RuntimeDirectory={{ controller_directory }}/jobs/%i\nStateDirectory={{ controller_directory }}/jobs\n"
        "ReadWritePaths=%S/{{ controller_directory }}/keys\nEnvironment=UV_CACHE_DIR=%C/{{ controller_directory }}/uv\n"
        "User={{ controller_prefix ~ 'job' }}\nGroup={{ controller_prefix + 'keyclients' }}\n",
        {
            "{{ }}/jobs/%i glued",
            "{{ }}/jobs glued",
            "%S/{{ }}/keys glued",
            "%C/{{ }}/uv glued",
            "{{controller_prefix ~ 'job'}} joined",
            "{{controller_prefix + 'keyclients'}} joined",
        },
    ),
    # Two the scan before review 323 passed: a name kept in a variable and joined later, or filled into a template;
    # and Ansible's path_join.
    (
        "lib/claude_vm/control/probe.py",
        "from pathlib import Path\nfrom claude_vm.control import names as n\n"
        "from claude_vm.control.names import STATE as state\nbase = Path(state)\nJOBS = base.joinpath('jobs')\n"
        "KEYS = '{}/{}'.format(state, 'keys')\nUV = '%s/uv' % (n.CACHE,)\n",
        {"names.STATE.joinpath", "names.STATE joined", "names.CACHE joined"},
    ),
    (
        "roles/controller/tasks/main.yml",
        "- file:\n    path: \"{{ [controller_state, 'keys'] | path_join }}\"\n",
        {"{{[controller_state, 'keys'] | path_join}} joined"},
    ),
    # Review 324's: a base specifier glued to a piece of a name, in a template and in code.
    (
        "roles/controller/templates/one.socket.j2",
        "ListenStream=%t/{{ controller_api_socket_name }}\nReadWritePaths=%S/{{ controller_directory }}\n"
        "RuntimeDirectory={{ controller_directory }}/%p/%i\n",
        {"%t/{{ }} glued", "%S/{{ }} glued", "{{ }}/%p/%i glued"},
    ),
    (
        "lib/claude_vm/control/probe.py",
        "from claude_vm.control import names\nUNIT = f'[Socket]\\nListenStream=%t/{names.API_SOCKET_NAME}\\n'\n",
        {"names.API_SOCKET_NAME joined"},
    ),
    # ...and a name through a parameter's default, a class's field, a loop over names.py's collections, and an item of
    # one, each a row of its own.
    (
        "lib/claude_vm/control/probe.py",
        "from claude_vm.control import names\ndef jobs(base=names.STATE):\n    return base + '/jobs'\n",
        {"names.STATE joined"},
    ),
    (
        "lib/claude_vm/control/probe.py",
        "from dataclasses import dataclass\nfrom claude_vm.control import names\n@dataclass\nclass Paths:\n"
        "    state: str = names.STATE\n    def keys(self):\n        return self.state + '/keys'\n",
        {"names.STATE joined"},
    ),
    (
        "lib/claude_vm/control/probe.py",
        "from claude_vm.control import names\nUNITS = [f'{account}.service' for account in names.ACCOUNTS]\n",
        {"names.ACCOUNTS[] joined"},
    ),
    (
        "lib/claude_vm/control/probe.py",
        "from claude_vm.control import names\nSOCKET = names.ACCOUNTS[1] + '.socket'\n",
        {"names.ACCOUNTS[] joined"},
    ),
    # A piece of a name taken: a slice, a path's part, a rewrite.
    (
        "lib/claude_vm/control/probe.py",
        "import os\nfrom pathlib import Path\nfrom claude_vm.control import names\nP = names.PREFIX[:-1]\n"
        "L = Path(names.API_SOCKET).name\nD = os.path.dirname(names.JOB_SOCKET)\n"
        "U = names.JOB_UNIT.replace('@', '@1')\n",
        {"names.PREFIX[]", "names.API_SOCKET.name", "names.JOB_SOCKET cut", "names.JOB_UNIT.replace"},
    ),
]
NOT_SPELLED = [
    # Words inside prose or other names, a package named like a program, Proxmox's status/current, and names read.
    (
        "lib/claude_vm/control/bridge/forced.py",
        '"""The web server and the bridge, as root; see control/bridge/."""\nimport webbrowser\n'
        "from claude_vm.control import names\nREAD = 'nodes/n/qemu/1/status/current'\nSOCKET = names.API_SOCKET\n",
    ),
    ("roles/controller/tasks/main.yml", "- name: the service's jobs\n  vars:\n    role: job\n"),
    # Review 324's: the role's loop over names.UNITS, a unit's template named for it, and a job's file under a folder
    # that is no piece of another name.
    (
        "roles/controller/tasks/main.yml",
        '- ansible.builtin.template:\n    src: "{{ item }}.j2"\n    dest: "/etc/systemd/system/{{ item }}"\n'
        '  loop: "{{ controller_units }}"\n- ansible.builtin.file:\n    path: "/etc/systemd/system/{{ unit }}.d"\n'
        "  loop_control:\n    loop_var: unit\n",
    ),
    ("roles/controller/templates/aw-job@.service.j2", "[Service]\nUser={{ controller_job }}\n"),
    (
        "lib/claude_vm/control/probe.py",
        "from pathlib import Path\nfrom claude_vm.control import names\n"
        "EVENTS = Path(names.JOBS_STATE) / job_id / 'events.jsonl'\n"
        "STORE = Path(names.SERVICE_STATE) / 'store.sqlite'\n",
    ),
    # A variable bound to a name in one function is not in another.
    (
        "lib/claude_vm/control/probe.py",
        "from claude_vm.control import names\ndef one():\n    state = names.STATE\n    return state\n"
        "def two():\n    state = load()\n    return state + 'ok'\n",
    ),
    # A name used whole: beside a value that is no name, in a message, as a path asked of, and in a template.
    (
        "lib/claude_vm/control/probe.py",
        "import logging\nfrom pathlib import Path\nfrom claude_vm.control import names\n"
        "RUN = f'{names.JOBS_RUN}/{job_id}'\nWHY = 'cannot reach ' + names.API_SOCKET\n"
        "logging.warning('no socket at %s: %s', names.API_SOCKET, error)\nUP = Path(names.API_SOCKET).exists()\n"
        "RAW = names.API_SOCKET.encode()\nSAID = f'no socket at {names.API_SOCKET}: {error}'\n",
    ),
    (
        "roles/controller/templates/one.service.j2",
        "User={{ controller_job }}\nExecStart={{ controller_programs_bridge }} --to {{ controller_run }}\n"
        "# {{ item | default('none') }} unit {{ unit }} failed\nRuntimeDirectory={{ controller_jobs_runtime }}\n",
    ),
    # A machine's own key file, which is no controller's.
    ("lib/claude_vm/control/probe.py", "KEYS = '~/.ssh/authorized_keys'\n"),
    ("roles/controller/.DS_Store", None),
]


@pytest.mark.parametrize(("name", "text", "spelled"), SPELLED)
def test_the_scan_finds_a_name_however_it_is_written(name: str, text: str, spelled: set[str]) -> None:
    """Each road through the scan: the whole name, the form a unit's line takes, a socket's or file's own name joined
    to a constant, aw- in a glob or a file's name, a root read, a name glued to a variable, and a word."""
    found = _spelled_in(name, text)
    assert spelled <= found, found


def test_a_file_that_is_no_text_is_held_by_its_name(tmp_path: Path) -> None:
    (tmp_path / "aw-mark.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    assert _text(tmp_path / "aw-mark.png") is None
    assert _spelled_in("roles/controller/files/aw-mark.png", None) == {"aw-"}


@pytest.mark.parametrize(("name", "text"), NOT_SPELLED)
def test_the_scan_leaves_a_word_that_is_no_name(name: str, text: str | None) -> None:
    assert _spelled_in(name, text) == set()


def test_every_socket_is_absolute_and_under_100_bytes() -> None:
    assert set(names.SOCKETS) >= set(names.SOCKET_UNITS.values())
    long = {path: len(os.fsencode(path)) for path in names.SOCKETS if len(os.fsencode(path)) >= SOCKET_BYTES}
    assert long == {}
    assert [path for path in names.SOCKETS if not os.path.isabs(path)] == []


def test_a_unit_s_name_of_the_add_on_s_form_is_every_unit_and_no_other() -> None:
    """L17a: the updater writes a unit a later release's plan names under /etc/systemd/system only where is_unit holds,
    so a name that climbs out, is another program's or of another type is refused."""
    assert all(names.is_unit(unit) for unit in names.UNITS)
    later = names.SERVICE_UNIT.replace(".", "-later.")
    assert names.is_unit(later)
    refused = ["ssh.service", f"../{later}", f"{later}.conf", later.replace("-later", "-"), later.upper(), "", "/"]
    refused += [later.replace(".service", ".mount"), later + "\n", later.replace("-", "--")]
    assert [name for name in refused if names.is_unit(name)] == []


def test_every_path_is_absolute_and_normal() -> None:
    paths = [*names.DIRECTORIES, *names.SOCKETS, *names.FILES]
    assert [path for path in paths if not (os.path.isabs(path) and os.path.normpath(path) == path)] == []


def test_a_directory_a_unit_makes_has_the_form_its_line_takes_and_a_socket_or_file_its_own_name() -> None:
    """RuntimeDirectory=, StateDirectory= and CacheDirectory= take a path relative to /run, /var/lib and /var/cache;
    what an install makes (INSTALLED_DIRECTORIES) is no unit's, and systemd's own (SYSTEMD_DIRECTORIES, its tmpfiles.d
    makes each at every boot) neither a unit's nor an install's."""
    relative = {
        "/run/": names.RUNTIME_DIRECTORIES,
        "/var/lib/": names.STATE_DIRECTORIES,
        "/var/cache/": names.CACHE_DIRECTORIES,
    }
    made = {base + directory for base, directories in relative.items() for directory in directories}
    assert made == set(names.UNIT_DIRECTORIES) - {names.RUN, names.STATE, names.CACHE}
    assert set(names.DIRECTORIES) == {*names.UNIT_DIRECTORIES, *names.INSTALLED_DIRECTORIES, *names.SYSTEMD_DIRECTORIES}
    assert not set(names.UNIT_DIRECTORIES) & set(names.INSTALLED_DIRECTORIES)
    assert not {*names.UNIT_DIRECTORIES, *names.INSTALLED_DIRECTORIES} & set(names.SYSTEMD_DIRECTORIES)
    own = {value for key, value in vars(names).items() if key.endswith("_NAME") and isinstance(value, str)}
    assert own == {path.rsplit("/", 1)[1] for path in (*names.SOCKETS, *names.FILES) if path != names.JOURNAL_SOCKET}
    assert names.in_unit(names.API_SOCKET) == "%t/" + names.API_SOCKET.removeprefix("/run/")
    assert names.in_unit(names.KEYS_STATE) == f"%S/{names.KEYS_STATE_DIRECTORY}"
    # The jobs' state folder is the service's and the job's both (L17 makes it): no unit's StateDirectory= takes it.
    assert names.JOBS_STATE in names.INSTALLED_DIRECTORIES
    assert names.JOBS_STATE.removeprefix("/var/lib/") not in names.STATE_DIRECTORIES
    assert names.in_unit(names.UV_CACHE) == f"%C/{names.UV_CACHE_DIRECTORY}"
    assert names.in_unit(names.SIGNERS) == names.SIGNERS


def test_every_name_is_in_the_collection_a_reader_walks() -> None:
    """A socket, unit, directory or file left out of its tuple would escape the checks here and every loop of a later
    card over the tuple (the role makes each account of ACCOUNTS, each directory of INSTALLED_DIRECTORIES).
    RETIRE_KEYED, the retire's key job the hold admits, joins JOB_KINDS with the job's work (card L68b). BOOTSTRAP_RULE
    is the guest helper's file on a machine of the person's own, which the hand-over removes (card L20g)."""
    constants = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    sockets = {value for key, value in constants.items() if key.endswith("_SOCKET")}
    units = {value for value in constants.values() if UNIT.fullmatch(value)}
    prefixed = {value for key, value in constants.items() if value.startswith(names.PREFIX) and key != "PREFIX"}
    assert sockets == set(names.SOCKETS)
    assert units == set(names.UNITS)
    assert prefixed - units == {*names.ACCOUNTS, *names.GROUPS, *names.OUTSIDE}
    relative = {*names.RUNTIME_DIRECTORIES, *names.STATE_DIRECTORIES, *names.CACHE_DIRECTORIES}
    listed = {*names.SOCKETS, *names.UNITS, *names.ACCOUNTS, *names.GROUPS, *names.DIRECTORIES, *names.FILES, *relative}
    listed |= set(names.OUTSIDE)
    listed |= set(names.JOB_KINDS)
    listed |= set(names.SIGNIN_WORDS)
    left = {key for key, value in constants.items() if value not in listed and not key.endswith("_NAME")}
    assert left == {"PREFIX", "DIRECTORY", "ROOT", "TABLE", "NEEDRESTART_OVERRIDE", "RETIRE_KEYED", "BOOTSTRAP_RULE"}


def test_no_two_names_are_one() -> None:
    """Two constants of one value would be one socket, account or directory under two names."""
    values = [
        *names.ACCOUNTS,
        *names.GROUPS,
        *names.UNITS,
        *names.SOCKETS,
        *names.DIRECTORIES,
        *names.FILES,
        *names.JOB_KINDS,
    ]
    assert sorted(value for value in set(values) if values.count(value) > 1) == []


def test_every_account_group_and_unit_is_the_product_s_by_its_prefix() -> None:
    """useradd takes each account and group, systemd each unit, and needrestart's one override (^aw-) leaves every unit
    of the product alone."""
    assert [name for name in (*names.ACCOUNTS, *names.GROUPS) if not ACCOUNT.fullmatch(name)] == []
    assert [unit for unit in names.UNITS if not UNIT.fullmatch(unit)] == []
    every = (*names.ACCOUNTS, *names.GROUPS, *names.UNITS)
    assert [name for name in every if not NEEDRESTART_OVERRIDE.match(name)] == []
    assert NEEDRESTART_OVERRIDE.pattern == rf"\A{names.PREFIX}"
    written = re.fullmatch(r"\$nrconf\{override_rc\}\{qr\(\^(?P<prefix>[^)]*)\)\} = 0;", names.NEEDRESTART_OVERRIDE)
    assert written is not None and written["prefix"] == names.PREFIX


def test_the_firewall_s_table_is_one_nftables_name() -> None:
    """nft takes a table's name as an identifier: a letter, then letters, digits and underscores."""
    assert re.fullmatch(r"[a-z][a-z0-9_]*", names.TABLE)


def test_each_group_s_members_and_each_role_s_account_are_the_add_on_s() -> None:
    assert {member for members in names.GROUPS.values() for member in members} <= set(names.ACCOUNTS)
    assert set(names.ROLE_ACCOUNTS) == set(names.Role)
    assert set(names.ROLE_ACCOUNTS.values()) <= {*names.ACCOUNTS, names.ROOT}


def test_names_imports_the_standard_library_alone() -> None:
    """Run as the bridge's programs and the updater run it: isolated, with no site-packages, so that a package of the
    release imported here fails the import."""
    script = (
        f"import json, sys; sys.path.insert(0, {str(LIB)!r}); before = set(sys.modules); "
        "import claude_vm.control.names; "
        "print(json.dumps(sorted({key.split('.')[0] for key in set(sys.modules) - before}"
        " - set(sys.stdlib_module_names))))"
    )
    done = subprocess.run([sys.executable, "-I", "-S", "-c", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["claude_vm"]
