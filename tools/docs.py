"""Generate the reference sections of the wiki in docs/ from the files they describe.

    python tools/docs.py                # rewrite every generated section (just docs), with the project's Python
    python tools/docs.py --check        # exit 1 naming each page that is out of date
    python tools/docs.py --from-table   # the cutover's readers, with --check too: see below

Each generated section sits between two marker lines in a page that is otherwise written by hand,
so context goes above and below it and survives every run:

    docs/reference/commands.md       BEGIN_GENERATED: commands       the justfile's recipes, by `just --json`
    docs/reference/settings.md       BEGIN_GENERATED: settings       local.yml.example and vault.yml.example,
                                                                     with defaults and wiring from
                                                                     defaults.yml and the roles' defaults,
                                                                     and each role variable's description
    docs/reference/roles/<role>.md   BEGIN_GENERATED: role           roles/<role>/: the variables from
                                                                     meta/argument_specs.yml, the internal
                                                                     values from vars/main.yml, and every
                                                                     task, with a flowchart of each task
                                                                     file, rendered by docsible with
                                                                     tools/templates/role.md.j2
    docs/architecture/security-model.md
                                     BEGIN_GENERATED: controller-writes
                                                                     playbooks/vars/controller_writes.yml:
                                                                     what the project writes on this
                                                                     machine outside the checkout, the
                                                                     list the session notes show too

With --from-table, three sections are read from the new engine's tables instead, as the cutover will have them:

    commands            the one table of verbs (schema/words.py), written by cli/reference.py's
                        commands(), then the repository's own tasks (REPOSITORY_TASKS) from the justfile
    settings            the settings table (fleet/registry.py) and the vault's named secrets
                        (fleet/secrets.py)
    controller-writes   the engine's own list (engine/controller_writes.py)

Those three readers alone name the new engine, each inside itself, so a run without the switch loads none of it
(docs/architecture/engine.md §16.1). Each gives its section and the source the page names. The role pages are
docsible's either way.

A role without a page gets one, holding only its title and the markers. Text taken from a source is
escaped outside code spans, so a placeholder such as <name> reads as text on GitHub and on the site
rather than as an HTML tag that vanishes.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
GROUP_VARS = ROOT / "inventory" / "group_vars" / "all"

sys.path.insert(0, str(ROOT / "lib"))  # the controller's package (docs/architecture/custom-code.md §7.10)
from claude_vm import plugin
from claude_vm.wiring import alias_of, parse_example, role_of, roles, set_by, specs, wiring

plugin.own(str(ROOT / "lib"))  # this checkout's package, never another's that sys.path had first

ROLE_TEMPLATE = ROOT / "tools" / "templates" / "role.md.j2"

# Spans left as they are: Markdown code, an HTML code element, a Markdown link's target.
CODE = re.compile(r"(`+)(?:.+?)\1|<code>.*?</code>|\]\([^)]*\)")
# What the role template writes where argument_specs gives no default; filled from defaults/main.yml.
NO_DEFAULT = "@@no-default@@"
# Where the role template puts the role's internal values, which docsible cannot show in full.
INTERNALS = "@@internals@@"
# What the role template writes for each level a task sits inside a block: an em space, put in after the
# escaping, which turned the template's own `&emsp;` into text.
INDENT = "@@indent@@"
# How a recipe's options and words sit under it in the commands table: an em space in.
INDENT_CELL = "&emsp;"


def escape(text: str) -> str:
    """HTML-escape text outside code spans, so `<name>` stays text in both renderers."""
    out, last = [], 0
    for m in CODE.finditer(text):
        out += [html.escape(text[last : m.start()], quote=False), m.group(0)]
        last = m.end()
    return "".join(out + [html.escape(text[last:], quote=False)])


def cell(text: str) -> str:
    return escape(text).replace("|", "\\|").strip()


def inject(page: Path, text: str, name: str, body: str, source: str) -> str:
    """Replace what lies between the page's BEGIN_GENERATED and END_GENERATED markers for name."""
    begin, end = f"<!-- BEGIN_GENERATED: {name} -->", f"<!-- END_GENERATED: {name} -->"
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == begin]
    ends = [i for i, line in enumerate(lines) if line.strip() == end]
    if len(starts) != 1 or len(ends) != 1 or starts[0] > ends[0]:
        raise SystemExit(f"{page.relative_to(ROOT)}: expected one {begin} line, then one {end} line")
    note = f"<!-- Generated by `just docs` from {source}: edit that, not this section. -->"
    section = [begin, note, "", body.strip(), "", end]
    return "\n".join(lines[: starts[0]] + section + lines[ends[0] + 1 :]) + "\n"


# ---------------------------------------------------------------- commands ----


def _just(*args: str) -> str:
    """just, as `just docs` gave it (JUST), or the one on PATH, on this checkout's justfile."""
    just = os.environ.get("JUST") or shutil.which("just")
    if not just:
        raise SystemExit("tools/docs.py: no just on PATH, which the commands page is read from")
    return subprocess.run(
        [just, "--justfile", str(ROOT / "justfile"), *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


def _attribute(recipe: dict, name: str):
    return next(
        (attribute[name] for attribute in recipe["attributes"] if isinstance(attribute, dict) and name in attribute),
        None,
    )


def _word(parameter: dict) -> str:
    """What a parameter that takes words stands for: its name in lower case, in the singular (NAMES: name)."""
    name = parameter["name"].lower()
    return name if parameter["kind"] == "singular" else name.removesuffix("s")


def _usage(name: str, recipe: dict) -> str:
    """`just deploy [<name>...]`: the recipe and the words it takes, its options in the rows below it."""
    words = []
    for parameter in recipe["parameters"]:
        if parameter["long"] or parameter["short"] or parameter["name"] == "EXTRA":
            continue
        word = _word(parameter)
        # code opens one VM: the one name it needs is not optional.
        if name == "code" and word == "name":
            words.append("<name>")
        elif parameter["kind"] == "singular":
            words.append(f"[<{word}>]" if parameter["default"] is not None else f"<{word}>")
        elif not parameter["name"].endswith("S"):
            # A * parameter named in the singular takes one word, and its recipe refuses a second.
            words.append(f"[<{word}>]")
        else:
            words.append(f"[<{word}>...]" if parameter["kind"] == "star" else f"<{word}>...")
    return " ".join(["just", name, *words])


def _option(parameter: dict) -> str:
    """`-t, --tags ROLES`, or `--check` for a flag."""
    spelled = ", ".join([*([f"-{parameter['short']}"] if parameter["short"] else []), f"--{parameter['long']}"])
    return spelled if parameter["value"] is not None else f"{spelled} {parameter['name']}"


def commands(leave_out: frozenset[str] = frozenset(), group: str | None = None) -> str:
    """One table per group of the justfile, or one under group where it is given: every public recipe but help and
    those named in leave_out, its usage and [doc], and a row for each of its options and the words it takes, with each
    one's help. Only these fields of `just --json` are read, and the layout is this script's own, so a newer just
    generates the same page."""
    justfile = json.loads(_just("--json"))
    recipes = justfile["recipes"]
    # Each recipe has one name, and this page lists no other: an alias fails here rather than go unlisted.
    if justfile.get("aliases"):
        raise SystemExit(f"justfile: aliases ({', '.join(sorted(justfile['aliases']))}), which the commands page lacks")
    groups: dict[str, list[str]] = {}
    for name in _just("--summary", "--unsorted").split():
        recipe = recipes[name]
        if recipe["private"] or name == "help" or name in leave_out:
            continue
        groups.setdefault(group or _attribute(recipe, "group") or "other", []).append(name)
    out = []
    for group, names in groups.items():
        out += [f"### {group.capitalize()}", "", "| Recipe | What it does |", "|---|---|"]
        for name in names:
            recipe = recipes[name]
            out.append(f"| `{_usage(name, recipe)}` | {cell(_attribute(recipe, 'doc') or recipe['doc'] or '')} |")
            for parameter in recipe["parameters"]:
                if parameter["name"] == "EXTRA":
                    continue
                spelled = _option(parameter) if parameter["long"] else f"<{_word(parameter)}>"
                out.append(f"| {INDENT_CELL}`{spelled}` | {cell(parameter['help'] or '')} |")
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- settings ----


def first_sentence(description) -> str:
    text = " ".join(description) if isinstance(description, list) else str(description or "")
    m = re.match(r"(.+?\.)(?:\s|\Z)", text.strip())
    return (m.group(1) if m else text).strip()


def value(v) -> str:
    """A default as the table shows it: YAML in a code span, or what a template value stands for."""
    if v == "":
        return '`""`'
    if isinstance(v, str) and "{{" in v:
        same = alias_of(v)
        return f"same as `{same}`" if same else "computed"
    dumped = yaml.safe_dump(v, default_flow_style=True, width=1000).strip().removesuffix("...").strip()
    if "|" in dumped:
        # A pipe splits a GitHub table cell, and `\|` inside backticks shows its backslash on the site.
        return f"<code>{html.escape(dumped, quote=False).replace('|', '&#124;')}</code>"
    return f"`{dumped}`"


def _prose(lines: list[str]) -> str:
    """A comment block as one paragraph, escaped, its docs/ paths linked from docs/reference/."""
    return re.sub(r"\bdocs/([\w./-]+\.md)", r"[docs/\1](../\1)", escape(" ".join(lines)))


def _notes(name: str, feeds: dict[str, list[str]], role_specs: dict) -> list[str]:
    """What a setting does, from the description of the role variable it is or ends up in."""
    targets = [name] if role_of(name, role_specs) else set_by(name, feeds, role_specs)
    notes = []
    for var in targets:
        role = role_of(var, role_specs)
        sentence = first_sentence(role_specs[role][var].get("description"))
        where = f"[`{role}`](roles/{role}.md)"
        if var == name:
            notes.append(f"{escape(sentence)} A variable of {where}." if sentence else f"A variable of {where}.")
        else:
            notes.append(f"Sets `{var}` ({where}): {escape(sentence)}" if sentence else f"Sets `{var}` ({where}).")
    return notes


def settings() -> str:
    defaults, feeds = wiring()
    role_specs = specs()
    # The setting a role variable is set through, for a default that is one: vm_memory_mb, not
    # proxmox_vm_memory_mb, is what the reader of this page sets.
    fed_by = {var: setting for setting, variables in feeds.items() for var in variables}
    out = []
    for title, groups in parse_example(GROUP_VARS / "local.yml.example", secret=False):
        out += [f"### {title}", ""]
        for prose, found in groups:
            out += [_prose(prose), ""] if prose else []
            out += ["| Setting | Default | Notes |", "|---|---|---|"]
            for name, example in found:
                if name not in defaults:
                    # A comment line read as a setting, or a typo: either way the page would lie.
                    raise SystemExit(f"local.yml.example sets {name}, which has no default anywhere")
                default = defaults[name]
                computed = isinstance(default, str) and "{{" in default
                if not computed and example is not None and default is not None:
                    if not isinstance(example, type(default)) and not isinstance(default, type(example)):
                        raise SystemExit(
                            f"local.yml.example gives {name} a {type(example).__name__}, but its default is a "
                            f"{type(default).__name__}: a comment line read as a setting?"
                        )
                notes = _notes(name, feeds, role_specs)
                if example not in ("", [], {}, None) and example != default:
                    notes.append(f"For example {value(example)}.")
                shown = value(default)
                same = alias_of(default)
                if same in fed_by:
                    shown = f"same as `{fed_by[same]}`"
                out.append(f"| `{name}` | {shown} | {' '.join(notes)} |")
            out.append("")
    for title, groups in parse_example(GROUP_VARS / "vault.yml.example", secret=True):
        out += [f"### Secrets: {title}", ""]
        for prose, found in groups:
            out += [_prose(prose), ""] if prose else []
            out += ["| Secret, in `vault.yml` | Notes |", "|---|---|"]
            out += [f"| `{name}` | {' '.join(_notes(name, feeds, role_specs))} |" for name, _ in found]
            out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- roles ----


def internals(role: str) -> str:
    """The role's vars/main.yml as a table, every value as written - docsible's own reading of the file
    shows a multi-line value as a placeholder - and what each is for, from the comment above it."""
    path = ROOT / "roles" / role / "vars" / "main.yml"
    values = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    if not values:
        return ""
    purposes = _purposes(path.read_text())
    computed = sum(isinstance(v, str) and "{{" in v for v in values.values())
    # Not escaped here: _role_section escapes every row of the page, this table's included.
    said = {name: purposes.get(name, "").replace("|", "\\|") for name in values}
    rows = "\n".join(f"| `{name}` | {said[name]} | {_literal(v)} |" for name, v in values.items())
    share = "All" if computed == len(values) else f"{computed} of the"
    count = f" {share} {len(values)} are computed during a run, from earlier tasks' results." if computed else ""
    return (
        f"## Internal values\n\nSet in `roles/{role}/vars/main.yml`. These are not settings: Ansible ranks a "
        f"role's vars above `local.yml`, so a value set there has no effect.{count} Each one's purpose is the first "
        "sentence of the comment above it, where it has one of its own.\n\n"
        f"| Name | Purpose | Value |\n|---|---|---|\n{rows}"
    )


# A comment's banner ("# --- the browser sign-in ---"), which heads a group rather than describing a value.
COMMENT_BANNER = re.compile(r"^#\s*-{3,}.*-{3,}\s*\Z")
# What a vars file's comments open with, which says nothing of the value: "Internal, not meant to be overridden:".
COMMENT_INTERNAL = re.compile(r"^Internal(?:, not meant to be overridden)?[:.]\s*")
# A sentence's end: a full stop before a space and the next sentence, or at the end - not one in a name
# (api.anthropic.com), a quotation ("Login successful.") or before an ellipsis ("Invalid code. ...").
SENTENCE = re.compile(r"(.+?\.)(?=\s+[^\s.]|\s*\Z)")


def _purposes(text: str) -> dict[str, str]:
    """Each top-level key of a vars file and the first sentence of the comment lines straight above it: '' for a key
    with none, which follows another and shares its comment."""
    lines = text.splitlines()
    out = {}
    for i, line in enumerate(lines):
        key = re.match(r"^([a-z_][a-z0-9_]*):", line)
        if not key:
            continue
        start = i
        while start > 0 and lines[start - 1].startswith("#"):
            start -= 1
        words = " ".join(c[1:].strip() for c in lines[start:i] if not COMMENT_BANNER.match(c) and c[1:].strip())
        words = COMMENT_INTERNAL.sub("", words)
        sentence = SENTENCE.match(words)
        said = (sentence.group(1) if sentence else words).strip()
        out[key.group(1)] = said[:1].upper() + said[1:]
    return out


def _literal(v) -> str:
    """A value as written, on one line: a code span, or a code element where a span cannot hold it."""
    text = " ".join(v.split()) if isinstance(v, str) else json.dumps(v)
    if "|" in text or "`" in text or "</" in text:
        return "<code>" + text.replace("&", "&amp;").replace("<", "&lt;").replace("|", "&#124;") + "</code>"
    return f"`{text}`" if text else '`""`'


def set_through() -> dict[str, str]:
    """The sentence a role variable's description ends with when a setting of the example files reaches it through
    the wiring: the nearest such setting, and the file it is set in. A variable that is a setting itself has none."""
    _, feeds = wiring()
    files = {}
    for name, secret in (("local.yml.example", False), ("vault.yml.example", True)):
        for _, groups in parse_example(GROUP_VARS / name, secret):
            files.update({setting: name.removesuffix(".example") for _, found in groups for setting, _ in found})
    sources: dict[str, list[str]] = {}
    for setting, variables in feeds.items():
        for var in variables:
            sources.setdefault(var, []).append(setting)
    out = {}
    for var in sources:
        level, seen = [] if var in files else sources[var], set()
        while level:
            found = [setting for setting in level if setting in files]
            if found:
                out[var] = "Set through " + " or ".join(f"`{s}` in {files[s]}" for s in found) + "."
                break
            seen.update(level)
            level = [source for setting in level for source in sources.get(setting, []) if source not in seen]
    return out


def _role_section(role: str, section: str) -> str:
    """docsible's output, finished: internal values put in, missing defaults filled, the setting each variable is set
    through said, text escaped and blank lines collapsed - outside the flowcharts' fences, which pass through as they
    are."""
    defaults = yaml.safe_load((ROOT / "roles" / role / "defaults" / "main.yml").read_text()) or {}
    own = specs()[role]
    through = {var: said for var, said in set_through().items() if var in own}
    out: list[str] = []
    fence = False
    for line in section.replace(INTERNALS, internals(role)).splitlines():
        if line.startswith("```"):
            fence = not fence
        elif not fence:
            var = re.match(r"\| `(\w+)` \|", line)
            if NO_DEFAULT in line:
                shown = value(defaults[var.group(1)]) if var and var.group(1) in defaults else ""
                line = line.replace(NO_DEFAULT, shown)
            if var and var.group(1) in through and line.rstrip().endswith("|"):
                line = f"{line.rstrip()[:-1].rstrip()} {through[var.group(1)]} |"
            line = escape(line) if not line.startswith("|") else _escape_row(line)
            line = line.replace(INDENT, "&emsp;")
            if not line and (not out or not out[-1]):
                continue
        out.append(line)
    return "\n".join(out).strip()


def _escape_row(row: str) -> str:
    """Escape a table row's cells, keeping the `|` separators and escaped `\\|` inside cells."""
    cells = re.split(r"(?<!\\)\|", row)
    return "|".join(escape(c) if c.strip() not in ("---", "") else c for c in cells)


def role_page(role: str, page: Path, text: str) -> str:
    """The page with its role section rendered by docsible from roles/<role>/."""
    docsible = Path(sys.executable).parent / "docsible"
    if not docsible.exists():
        raise SystemExit(f"{docsible} is missing: run just install")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / f"{role}.md"
        command = [str(docsible), "--role", str(ROOT / "roles" / role), "--md-template", str(ROLE_TEMPLATE)]
        command += ["--graph", "--no-backup", "--no-docsible", "--output", str(work)]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        if result.returncode != 0 or not work.exists():
            said = (result.stdout + result.stderr).strip()
            raise SystemExit(f"{page.relative_to(ROOT)}: docsible failed on roles/{role}: {said}")
        rendered = work.read_text()
    # docsible wraps what it renders in markers of its own.
    section = rendered.split("<!-- DOCSIBLE START -->", 1)[-1].split("<!-- DOCSIBLE END -->", 1)[0]
    source = f"roles/{role}/meta/argument_specs.yml, vars/main.yml and tasks/"
    return inject(page, text, "role", _role_section(role, section), source)


# ------------------------------------------------------- controller writes ----


def writes_table(rows: list[tuple[str, str, str, str, str, str]], also: list[str]) -> str:
    """The table of writes, each row (path, setting, what, writer, when, removed_by), then a line for each of also."""
    out = ["| Where | What | Written by | When | Taken out by |", "|---|---|---|---|---|"]
    for path, setting, what, writer, when, removed_by in rows:
        named = f"`{setting}`" if setting else ""
        where = path + (f" ({named})" if named and named not in path else "")
        out.append("| " + " | ".join(cell(c) for c in (where, what, writer, when, removed_by)) + " |")
    return "\n".join(out + [""] + [f"- {escape(line)}" for line in also])


def controller_writes() -> str:
    """What the project writes on this machine outside the checkout: the list the session notes show too."""
    data = yaml.safe_load((ROOT / "playbooks" / "vars" / "controller_writes.yml").read_text())
    fields = ("path", "setting", "what", "writer", "when", "removed_by")
    rows = [tuple(w.get(field) or "" for field in fields) for w in data["code_controller_writes"]]
    return writes_table(rows, data["code_controller_also"])


# ---------------------------------------------------------- from the tables ----


# The justfile's recipes that are the repository's own tasks, which the cutover keeps: install is aw install's, run
# from the checkout. Every other recipe that names a verb of aw's is the product's, which the one table lists.
REPOSITORY_TASKS = ("install", "lint", "test", "docs", "vagrant", "clean")
# The heading the repository's tasks share on the commands page.
REPOSITORY_GROUP = "develop"


def commands_from_table() -> tuple[str, str]:
    """The product's verbs as the one table's writer gives them (cli/reference.py), then the repository's own tasks
    from the justfile, under one heading; and the source the page names."""
    from claude_vm.cli import reference
    from claude_vm.schema.words import VERBS

    tasks = commands(leave_out=frozenset(VERBS) - set(REPOSITORY_TASKS), group=REPOSITORY_GROUP)
    return reference.commands() + "\n" + tasks, "lib/claude_vm/schema/words.py, and the justfile's own tasks"


# Where a setting is kept, by its row's home, and for whom, by its scope where the home alone does not say it.
KEPT_IN = {"fleet": "the fleet", "host": "each host", "client": "this computer", "run": "no file: one run's `--set`"}
KEPT_FOR = {"host": ", for each host", "machine": ", for each machine"}
# What a worked-out default's function says of it: "<name>'s default: <what it is>."
WORKED_OUT = re.compile(r"\S+ default: (.+)", re.S)


def _setting_type(row) -> str:
    choices = ", ".join(f"`{choice}`" for choice in row.choices)
    return f"`{row.type}`" + (f", one of {choices}" if choices else "")


def _setting_default(row, plain) -> str:
    if not callable(row.default):
        return value(plain(row.default))
    said = WORKED_OUT.match(" ".join((row.default.__doc__ or "").split()))
    if not said:
        raise SystemExit(f"{row.name}: its default's function, {row.default.__name__}, does not say what it works out")
    return f"worked out: {cell(first_sentence(said.group(1)))}"


def _described(text: str) -> str:
    """A description in a table's cell: escaped, its docs/ paths linked, its | kept from splitting the cell."""
    return _prose([text]).replace("|", "\\|")


def settings_from_table() -> tuple[str, str]:
    """One table for each group of the settings table: each setting's type, default, where it is kept, whether it may
    hold a secret, and its description; then the vault's named secrets; and the source the page names."""
    from claude_vm.fleet import registry, secrets

    out = []
    for group in registry.GROUPS:
        out += [f"### `{group}`", "", "| Setting | Type | Default | Kept in | Secret | What it is |"]
        out.append("|---|---|---|---|---|---|")
        for row in registry.group(group):
            if row.home not in KEPT_IN:
                raise SystemExit(f"{row.name}: kept in {row.home}, which this page does not know")
            kept = KEPT_IN[row.home] + ("" if row.scope == row.home else KEPT_FOR.get(row.scope, ""))
            cells = (_setting_type(row), _setting_default(row, registry.plain), kept, "yes" if row.secret else "")
            out.append(f"| `{row.name}` | {' | '.join(cells)} | {_described(row.description)} |")
        out.append("")
    out += ["### Secrets, in the vault", "", "| Secret | Kept for | What it is |", "|---|---|---|"]
    for each in secrets.ROWS:
        kept = "the fleet" if each.scope == "global" else "each host"
        out.append(f"| `{each.name}` | {kept} | {_described(each.description)} |")
    return "\n".join(out + [""]), "lib/claude_vm/fleet/registry.py and secrets.py"


def controller_writes_from(rows=None, also=None) -> tuple[str, str]:
    """What the new engine writes on the computer outside the checkout, from its one list (engine/controller_writes.py),
    or from the rows and lines given in its stead; and the source the page names."""
    from claude_vm.engine import controller_writes as listed

    rows = listed.ROWS if rows is None else rows
    fields = [(w.path, w.setting, w.what, w.writer, w.when, w.removed_by) for w in rows]
    section = writes_table(fields, list(listed.ALSO if also is None else also))
    return section, "lib/claude_vm/engine/controller_writes.py"


# ---------------------------------------------------------------- main ----


def expected(from_table: bool = False) -> dict[Path, str]:
    """Every generated page, as the sources say it should read now: with from_table, as the new engine's tables do."""
    pages: dict[Path, str] = {}
    page = DOCS / "reference" / "commands.md"
    if from_table:
        made, source = commands_from_table()
    else:
        made, source = commands(), "the justfile's recipes, their `[doc]` and `[arg]` help"
    pages[page] = inject(page, page.read_text(), "commands", made, source)
    page = DOCS / "reference" / "settings.md"
    if from_table:
        made, source = settings_from_table()
    else:
        made = settings()
        source = "inventory/group_vars/all/local.yml.example and vault.yml.example, the defaults and argument_specs"
    pages[page] = inject(page, page.read_text(), "settings", made, source)
    for role in roles():
        page = DOCS / "reference" / "roles" / f"{role}.md"
        text = (
            page.read_text()
            if page.exists()
            else f"# `{role}`\n\n<!-- BEGIN_GENERATED: role -->\n<!-- END_GENERATED: role -->\n"
        )
        pages[page] = role_page(role, page, text)
    page = DOCS / "architecture" / "security-model.md"
    if from_table:
        made, source = controller_writes_from()
    else:
        made, source = controller_writes(), "playbooks/vars/controller_writes.yml"
    pages[page] = inject(page, page.read_text(), "controller-writes", made, source)
    return pages


# What --check says with the switch: today's readers write the pages up to the cutover.
FROM_TABLE_ADVICE = (
    "That is the new engine's tables against today's pages, which just docs keeps writing from today's sources until"
    " the cutover: commit none of it before then."
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if a generated section is out of date")
    parser.add_argument(
        "--from-table", action="store_true", help="read the new engine's tables, as the cutover will (see above)"
    )
    args = parser.parse_args()
    stale = []
    for path, text in expected(args.from_table).items():
        current = path.read_text() if path.exists() else None
        if current == text:
            continue
        stale.append(path.relative_to(ROOT))
        if not args.check:
            path.write_text(text)
    if args.check and stale:
        names = ", ".join(str(p) for p in stale)
        advice = FROM_TABLE_ADVICE if args.from_table else "Run just docs and commit the result."
        print(f"Out of date: {names}. {advice}", file=sys.stderr)
        return 1
    for path in stale:
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
