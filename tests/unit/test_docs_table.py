"""tools/docs.py's readers of the new engine's tables, behind --from-table, which the cutover makes the default.

K26 deletes playbooks/vars/controller_writes.yml on the strength of the first test: the section made from the engine's
own list (lib/claude_vm/engine/controller_writes.py) holds every row of today's list, and the rows the new engine adds
to it. The commands come from the one table through cli/reference.py, the writer help shares, then the repository's
own tasks from the justfile; the settings from the settings table and the vault's named secrets. Text from a source is
escaped as today's readers escape it. A run without the switch loads nothing of the new engine, so just docs, which
tests/unit/test_docs.py holds, is today's; test_aw_layout.py holds that the three readers alone name the new engine
(docs/architecture/engine.md §16.1).
"""

from __future__ import annotations

import re
import subprocess
import sys
from html.parser import HTMLParser

import pytest
import yaml
from harness import REPO, load_module
from markdown_it import MarkdownIt

from claude_vm.cli import help as helps
from claude_vm.cli import reference
from claude_vm.engine import controller_writes as listed
from claude_vm.fleet import registry, secrets
from claude_vm.schema.patterns import PATTERNS
from claude_vm.schema.words import BEFORE, VERBS

TODAYS = REPO / "playbooks" / "vars" / "controller_writes.yml"
# The rows the report and the trims add to today's list: the fleet's folder, the vault's key file, the state folder's
# job folders and lock files, a run's temporary directory, and the release folders and the launcher (H14).
NEW_ROWS = ("fleet", "vault_key", "jobs", "locks", "run_dir", "releases", "launcher")
# What today's list names in a line of its own that the engine's leaves out, each with why.
LEFT_OUT = {
    "~/.ansible/tmp": "layer 1's Ansible keeps its local_tmp in the run's own directory (guest/layer1.py): run_dir",
    "~/.ansible/galaxy_cache": "ansible-galaxy's, which just install, a task of the repository's own, runs",
    "~/.cache/pre-commit": "a contributor's tool, the repository's lint",
    "~/.cache/ansible-compat": "a contributor's tool, the repository's lint",
    "~/.cache/molecule": "a contributor's tool, the repository's scenarios",
}
HOME_PATH = re.compile(r"~/[\w./-]*\w")
# Any module of the new engine, as python -X importtime names one.
NEW_ENGINE = re.compile(r"\bclaude_vm\.(schema|cli|engine|pve|ssh|vendors|runs|fleet|guest|control|secret)\b")
GITHUB = MarkdownIt("commonmark").enable("table")


@pytest.fixture(scope="module")
def docs():
    return load_module("tools/docs.py", "docs_generator", register=False)


def _cells(row: str) -> list[str]:
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row)[1:-1]]


def _table_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| ") and not re.match(r"\|[-|]+\Z", line)]


def test_the_section_holds_every_row_of_today_s_list_and_the_engine_s_new_ones(docs) -> None:
    """Each of today's rows and each new one is in the engine's list under its id, and rendered once, whole."""
    by_id = {row.id: row for row in listed.ROWS}
    today = [entry["id"] for entry in yaml.safe_load(TODAYS.read_text())["code_controller_writes"]]
    assert len(today) >= 9 and [id_ for id_ in (*today, *NEW_ROWS) if id_ not in by_id] == []
    section = docs.controller_writes_from()[0]
    rows = [_cells(line) for line in _table_rows(section)][1:]
    assert len(rows) == len(listed.ROWS)
    for id_ in (*today, *NEW_ROWS):
        row = by_id[id_]
        named = f"`{row.setting}`" if row.setting else ""
        where = row.path + (f" ({named})" if named and named not in row.path else "")
        fields = (where, row.what, row.writer, row.when, row.removed_by)
        assert rows.count([docs.cell(field) for field in fields]) == 1, id_
    assert [line[2:] for line in section.splitlines() if line.startswith("- ")] == [docs.escape(a) for a in listed.ALSO]


def test_every_place_today_s_list_names_apart_is_in_the_section_or_left_out_with_why(docs) -> None:
    also = " ".join(yaml.safe_load(TODAYS.read_text())["code_controller_also"])
    section = docs.controller_writes_from()[0]
    named = set(HOME_PATH.findall(also))
    assert len(named) >= 7
    assert sorted(path for path in named if path not in section and path not in LEFT_OUT) == []
    assert sorted(path for path in LEFT_OUT if path in section or path not in named) == []


def test_text_from_the_list_is_escaped_as_today(docs) -> None:
    row = listed.Row(
        id="probe",
        path="`~/<a>|b`",
        what="a <name> | b & c",
        writer="`<code>` and <code>x|y</code>",
        when="[a link](<y>)",
        removed_by=" padded ",
        setting="a_setting",
    )
    made, source = docs.controller_writes_from([row], ["<also> `<kept>`"])
    assert source == "lib/claude_vm/engine/controller_writes.py"
    assert made.splitlines()[2:] == [
        "| `~/<a>\\|b` (`a_setting`) | a &lt;name&gt; \\| b &amp; c | `<code>` and <code>x\\|y</code>"
        " | [a link](<y>) | padded |",
        "",
        "- &lt;also&gt; `<kept>`",
    ]


def test_the_commands_are_the_table_s_then_the_repository_s_own_tasks(docs) -> None:
    """After the table's verbs, under one heading, the tasks the cutover keeps in the justfile, install among them,
    which just clean's row names: no other recipe that names a verb."""
    made, source = docs.commands_from_table()
    product = reference.commands()
    assert made.startswith(product + "\n### Develop\n") and made.count("### Develop") == 1
    recipes = re.findall(r"^\| `just ([a-z-]+)\b", made[len(product) :], re.M)
    assert sorted(recipes) == ["clean", "docs", "install", "lint", "test", "vagrant"]
    clean = made[made.index("| `just clean") :].split("\n| `", 1)[0]
    assert "just install" in clean, clean
    assert source == "lib/claude_vm/schema/words.py, and the justfile's own tasks"
    assert re.findall(r"^\| `aw ([a-z-]+)\b", made, re.M) == [name for name in VERBS if name != reference.HELP]


class _Rows(HTMLParser):
    """Each table row a page renders: its cells' text, and the text of each code element in it."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[list[str], list[str]]] = []
        self._code: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append(([], []))
        elif tag in ("td", "th"):
            self.rows[-1][0].append("")
        elif tag == "code":
            self._code = []

    def handle_endtag(self, tag):
        if tag == "code" and self._code is not None:
            self.rows[-1][1].append("".join(self._code))
            self._code = None

    def handle_data(self, data):
        if self.rows and self.rows[-1][0]:
            self.rows[-1][0][-1] += data
        if self._code is not None:
            self._code.append(data)


def test_every_row_of_the_commands_renders_whole_on_github(docs) -> None:
    """review 11 (H29.md 6): inside an HTML code element a page's text is read as Markdown still, so a pattern with a |
    and a backslash, a pair of * or _, or a backtick would lose a character or a cell. Every row is rendered as GitHub
    renders it, has its two cells, and gives each pattern it shows back whole from its code element."""
    made, _ = docs.commands_from_table()
    parser = _Rows()
    parser.feed(GITHUB.render(made))
    assert len(parser.rows) == len(_table_rows(made)) > 0
    assert [cells for cells, _ in parser.rows if len(cells) != 2] == []
    shown = {
        item.pattern
        for name, verb in VERBS.items()
        if name != reference.HELP
        for item in (*helps.options(verb), *([verb.words] if verb.words and not verb.words.refused else []))
    } | {option.pattern for option in BEFORE if option.help is not None}
    codes = {code for _, found in parser.rows for code in found}
    assert shown >= {"stage", "sign_in", "sections", "editor", "attended", "on_off"}
    assert sorted(name for name in shown - {None} if PATTERNS[name].text not in codes) == []
    for shape in ("(a|b)*x*", "(a|b)_x_", "a`b", r"(stable|[0-9]+\.[0-9]+)?", "(a|b)<c>&d"):
        probe = _Rows()
        probe.feed(GITHUB.render(f"| a | b |\n|---|---|\n| x | {reference.code(shape)} |\n"))
        assert ([cell.strip() for cell in probe.rows[-1][0]], probe.rows[-1][1]) == (["x", shape], [shape]), shape


# Where a setting is kept, by its row's home and scope, and a secret, by its scope: every pair the tables hold.
KEPT_IN = {
    ("fleet", "global"): "the fleet",
    ("fleet", "machine"): "the fleet, for each machine",
    ("host", "host"): "each host",
    ("client", "global"): "this computer",
    ("client", "host"): "this computer, for each host",
    ("client", "machine"): "this computer, for each machine",
    ("run", "global"): "no file: one run's `--set`",
}
KEPT_FOR = {"global": "the fleet", "host": "each host"}


def test_the_settings_section_has_a_row_for_every_setting_and_every_secret(docs) -> None:
    made, source = docs.settings_from_table()
    assert source == "lib/claude_vm/fleet/registry.py and secrets.py"
    assert [line for line in made.splitlines() if line.startswith("### ")] == [
        *(f"### `{group}`" for group in registry.GROUPS),
        "### Secrets, in the vault",
    ]
    rows = {_cells(line)[0]: _cells(line) for line in _table_rows(made)}
    for row in registry.rows():
        cells = rows[f"`{row.name}`"]
        choices = ", ".join(f"`{choice}`" for choice in row.choices)
        assert len(cells) == 6 and cells[1] == f"`{row.type}`" + (f", one of {choices}" if choices else ""), row.name
        assert cells[2].startswith("worked out: ") == callable(row.default), row.name
        assert cells[3] == KEPT_IN[row.home, row.scope], row.name
        assert cells[4] == ("yes" if row.secret else ""), row.name
        assert cells[5] == docs._described(row.description), row.name
    assert {cells[1] for cells in rows.values() if ", one of " in cells[1]}, "no setting's choices are shown"
    for each in secrets.ROWS:
        cells = rows[f"`{each.name}`"]
        assert cells[1:] == [KEPT_FOR[each.scope], docs._described(each.description)], each.name
    assert len(_table_rows(made)) == len(registry.GROUPS) + 1 + len(registry.rows()) + len(secrets.ROWS)


def test_a_setting_s_description_is_escaped_as_today(docs) -> None:
    """A description is text from a source: a placeholder outside code is escaped, so it reads as text rather than
    vanishing as an HTML tag; a | is kept from splitting the cell; a docs/ page is linked from docs/reference/."""
    said = "Point aliases at <name>.<domain> & a | b, as `<x> | y` shows (docs/guides/vscode.md)."
    assert docs._described(said) == (
        "Point aliases at &lt;name&gt;.&lt;domain&gt; &amp; a \\| b, as `<x> \\| y` shows"
        " ([docs/guides/vscode.md](../guides/vscode.md))."
    )
    made, _ = docs.settings_from_table()
    prose = {row.name: re.sub(r"`[^`]*`", "", row.description) for row in registry.rows()}
    placeholders = [name for name, text in prose.items() if re.search(r"<[a-z]", text)]
    assert placeholders
    for name in placeholders:
        line = next(line for line in made.splitlines() if line.startswith(f"| `{name}` |"))
        assert "&lt;" in _cells(line)[5] and not re.search(r"<[a-z]", re.sub(r"`[^`]*`", "", _cells(line)[5])), name


def _imports(*args: str) -> tuple[subprocess.CompletedProcess, set[str]]:
    result = subprocess.run(
        [sys.executable, "-X", "importtime", str(REPO / "tools" / "docs.py"), "--check", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    return result, {m.group(0) for m in NEW_ENGINE.finditer(result.stderr)}


def test_the_switch_alone_reads_the_new_engine() -> None:
    """Without --from-table tools/docs.py loads nothing of the new engine and finds every page up to date; with it,
    the three sections it reads from the tables differ from today's pages, and no role page does."""
    today, loaded = _imports()
    assert today.returncode == 0 and loaded == set(), today.stderr[-2000:]
    switched, loaded = _imports("--from-table")
    assert switched.returncode == 1 and {"claude_vm.cli", "claude_vm.engine", "claude_vm.fleet"} <= loaded
    said = next(line for line in switched.stderr.splitlines() if line.startswith("Out of date: "))
    assert "roles/" not in said and "Run just docs" not in said and "commit none of it" in said, said
    pages = ("docs/reference/commands.md", "docs/reference/settings.md", "docs/architecture/security-model.md")
    assert all(page in said for page in pages), said
