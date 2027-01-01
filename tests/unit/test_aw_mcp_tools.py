"""The agents' server's tools over the program (lib/claude_vm/cli/mcp_backend.py; §16.3).

test_mcp_tools.py's holds, carried against the one table of verbs and options (schema/words.py), where that test holds
today's server to the justfile's recipes and stays as it is until the cutover: every verb is a tool or has a reason in
the table; every option and word of a tool's verb has exactly one fate for it in the table's column agent, a property
of its schema, a value the server gives, or refused with the reason, and one added with no fate fails by name; every
verb whose run is a job has a tool that starts it detached; and no fate is written in the module, by a scan. Each word
a tool does not take is tried as an argument and refused before any child starts, with the table's reason; a value
with a space is one argument word, and a verb's word that starts with - is refused, while an option's value that does
is one word, --long=value. A schema is valid JSON Schema of exact types, each pattern the table's, anchored whole; its
descriptions are the table's sentences said; and a call's arguments are held by the one check before the printer.
The folder each run carries from (cli/mcp_runs.py's session_folder: deploy's and code's the session's folder, every
other none), and install's refusal of a virtualenv on the recorded PATH the server does not run on
(install_refusal), each a table in this process.
"""

from __future__ import annotations

import ast
import dataclasses
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from aw_kit import imports_of
from jsonschema import Draft202012Validator

from claude_vm.cli import mcp_backend, mcp_runs
from claude_vm.cli.mcp_backend import Refused, Unfated, command, schema, tools
from claude_vm.fleet import registry
from claude_vm.schema import check, printer, switches, words
from claude_vm.schema.patterns import PATTERNS
from claude_vm.schema.words import BEFORE, FATES, VERBS, Fate, Option, Words, fate

MODULE = "claude_vm.cli.mcp_backend"
SOURCE = Path(mcp_backend.__file__)
# The fifteen tools, by the verb each runs; None for the server's own reads of the state folder's jobs.
TOOLS = {
    "status": "status",
    "settings": "settings",
    "settings_set": "settings",
    "logs": "logs",
    "log": None,
    "hosts": "host",
    "deploy": "deploy",
    "login": "login",
    "code": "code",
    "jobs": None,
    "job": None,
    "cancel": "cancel",
    "destroy": "destroy",
    "release": "release",
    "init": "init",
    "install": "install",
    "approval_read": None,
}
# The verbs no tool runs.
NO_TOOL = {"help", "vault", "mcp", "control"}
# What a call needs beyond nothing for the one check to take it, by tool: the verb's needed word, and the VMs destroy
# deletes or the machine release lets go of, which its --confirm, given by the server, must name.
NEEDS = {
    "code": {"name": "alpha"},
    "destroy": {"names": ["alpha"]},
    "release": {"name": "alpha"},
    "cancel": {"job": "3f9a0c1e7b2d4a58"},
}
# What the rules between options need beside a property, for the one check to take the call, by the tool and the
# property's field.
COMPANIONS = {
    ("deploy", "start"): {"names": ["alpha"], "only": "provision"},
    ("deploy", "cores"): {"names": ["alpha"], "only": "provision"},
    ("deploy", "memory"): {"names": ["alpha"], "only": "provision"},
    ("deploy", "disk"): {"names": ["alpha"], "only": "provision"},
    ("deploy", "repos"): {"names": ["alpha"], "only": "provision"},
    ("deploy", "tags"): {"names": ["alpha"]},
    ("settings_set", "value"): {"name": "vm_cores"},
    ("settings_set", "reset"): {"name": "vm_cores"},
    ("logs", "save"): {"job": "3f9a0c1e7b2d4a58"},
}
# The values the server works out for each call, by the field of each fate fixed with no value.
GIVES = {"attended": "1", "confirm": "alpha"}


def _table_tools() -> list[str]:
    return [tool for tool, verb in TOOLS.items() if verb is not None]


def _items(tool: str) -> dict[str, Option | Words]:
    return mcp_backend.items(VERBS[TOOLS[tool]])


def _fates(tool: str) -> dict[str, Fate]:
    """Every fate the table gives tool: its verb's words and options, --detach among them, and the words before any
    verb."""
    row = VERBS[TOOLS[tool]]
    own = {field: mcp_backend.fate_of(row, item, tool) for field, item in _items(tool).items()}
    return own | {option.field: fate(option.agent, tool) for option in BEFORE}


def _given(tool: str) -> dict[str, object]:
    return {field: GIVES[field] for field, one in _fates(tool).items() if one.kind == "fixed" and one.value is None}


def _run(tool: str, arguments: dict | None = None) -> list[str]:
    return command(tool, {**NEEDS.get(tool, {}), **(arguments or {})}, _given(tool))


def _refusal(tool: str, arguments: dict) -> str:
    with pytest.raises(Refused) as refused:
        command(tool, arguments, _given(tool))
    return str(refused.value)


def _taken(item: Option | Words) -> object:
    """A value of item that its pattern takes: its own example, or its pattern's first, in a list for words or an
    option given more than once; true for a flag."""
    if isinstance(item, Option) and item.kind == "flag":
        return True
    example = item.example or PATTERNS[item.pattern].examples[0]
    listed = item.plural if isinstance(item, Words) else item.kind == "repeatable"
    return [example] if listed else example


def _said_in(argv: list[str], item: Option | Words, value: object) -> bool:
    """Whether the line says item's value: each word after the verb, a flag's spelling, or a value after its option."""
    if isinstance(item, Words):
        return all(word in argv for word in (value if isinstance(value, list) else [value]))
    spelled = check.spelled(item)
    if item.kind == "flag":
        return spelled in argv
    pairs = list(zip(argv, argv[1:], strict=False))
    values = value if isinstance(value, list) else [value]
    return all((spelled, each) in pairs or f"{spelled}={each}" in argv for each in values)


def _sample(item: Option | Words) -> object:
    """A value of item's own type, which a tool that does not take it refuses before any check."""
    if isinstance(item, Words):
        return ["alpha"] if item.plural else "alpha"
    return {"flag": True, "counted": 1, "repeatable": ["vm_cores=4"]}.get(item.kind, "alpha")


def _unfated() -> list[str]:
    """The sentence of each tool whose schema meets an option with no fate for it."""
    found = []
    for tool in mcp_backend.runs():
        try:
            schema(tool)
        except Unfated as unfated:
            found.append(str(unfated))
    return found


def test_the_tools_are_the_tables_and_the_servers_own_reads() -> None:
    listed = tools()
    assert {tool.name: tool.verb for tool in listed} == TOOLS
    assert len(listed) == len(TOOLS) == 17
    assert mcp_backend.runs() == {tool: verb for tool, verb in TOOLS.items() if verb is not None}
    for tool in listed:
        assert tool.schema == schema(tool.name)
        assert tool.description.strip() and "{" not in tool.description
        if tool.verb is not None:
            assert tool.description == printer.said(VERBS[tool.verb].doc)


def test_every_verb_is_a_tool_or_has_a_reason_in_the_table_and_not_both() -> None:
    ran = set(mcp_backend.runs().values())
    for name, verb in VERBS.items():
        if isinstance(verb.tools, tuple):
            assert verb.tools and name in ran, name
        else:
            assert isinstance(verb.tools, str) and verb.tools.strip() and name not in ran, name
    assert {name for name, verb in VERBS.items() if isinstance(verb.tools, str)} == NO_TOOL
    listed = [tool for verb in VERBS.values() if isinstance(verb.tools, tuple) for tool in verb.tools]
    assert listed == list(mcp_backend.runs())


@pytest.mark.parametrize("tool", _table_tools())
def test_every_option_and_word_has_exactly_one_fate_for_the_tool(tool: str) -> None:
    row = VERBS[TOOLS[tool]]
    properties = schema(tool)["properties"]
    argv = _run(tool)
    for field, one in _fates(tool).items():
        item = _items(tool).get(field) or next(option for option in BEFORE if option.field == field)
        if isinstance(item.agent, dict):
            assert sorted(item.agent) == sorted(row.tools), (tool, field)
        assert one.kind in FATES, (tool, field)
        if one.kind == "property":
            assert field in properties, (tool, field)
            # Given a value the one check takes, with what its rules need beside it, the property reaches the line.
            value = _taken(item)
            arguments = {**NEEDS.get(tool, {}), **COMPANIONS.get((tool, field), {}), field: value}
            line = command(tool, arguments, _given(tool))
            assert _said_in(line, item, value), (tool, field, line)
            continue
        assert field not in properties, (tool, field)
        refusal = _refusal(tool, {**NEEDS.get(tool, {}), field: _sample(item)})
        assert refusal.startswith(f"error: the {tool} tool takes no {field}: "), refusal
        if one.why:
            assert printer.said(one.why) in refusal, (tool, field)
        if one.kind == "fixed":
            assert "the server gives it" in refusal, (tool, field)
            # Given to every call, by the table's value or the server's for this call.
            assert check.spelled(item) in argv, (tool, field, argv)
    # Each property is one of the verb's, or the server's wait.
    assert set(properties) - set(_fates(tool)) <= {mcp_backend.WAIT}


def test_an_option_added_to_the_table_with_no_fate_fails_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _unfated() == []
    deploy, settings = VERBS["deploy"], VERBS["settings"]
    fateless = Option("brand-new", None, "flag", None, "brand_new", "A word with no fate", {})
    one_tool_only = Option(
        "half-new", None, "flag", None, "half_new", "A word for one tool", {"settings": words.PROPERTY}
    )
    unknown = Option("odd-new", None, "flag", None, "odd_new", "A fate of no kind", Fate("perhaps"))
    monkeypatch.setitem(VERBS, "deploy", replace(deploy, options=(*deploy.options, fateless, unknown)))
    monkeypatch.setitem(VERBS, "settings", replace(settings, options=(*settings.options, one_tool_only)))
    assert _unfated() == [
        "deploy's --brand-new has no fate for the tool deploy in schema/words.py's column agent",
        "settings's --half-new has no fate for the tool settings_set in schema/words.py's column agent",
    ]
    monkeypatch.setitem(VERBS, "deploy", replace(deploy, options=(*deploy.options, unknown)))
    assert _unfated() == [
        "deploy's --odd-new has no fate for the tool deploy in schema/words.py's column agent",
        "settings's --half-new has no fate for the tool settings_set in schema/words.py's column agent",
    ]


@pytest.mark.parametrize("tool", _table_tools())
def test_a_tool_whose_verb_s_run_is_a_job_starts_it_detached(tool: str) -> None:
    row = VERBS[TOOLS[tool]]
    argv = _run(tool, {mcp_backend.WAIT: 5} if row.changes else {})
    assert argv[0] == "aw"
    # Nothing travels before the verb but the words the server gives: no setting, no ANSIBLE_ARGS.
    verb_at = argv.index(row.name)
    assert argv[1:verb_at] == ["--attended", "1"], argv
    assert ("--detach" in argv) is row.changes, argv
    assert (mcp_backend.WAIT in schema(tool)["properties"]) is row.changes
    assert str(5) not in argv
    if not row.changes:
        assert _refusal(tool, {mcp_backend.WAIT: 5}) == f"error: the {tool} tool has no argument {mcp_backend.WAIT}"


def test_every_verb_whose_run_is_a_job_has_a_tool() -> None:
    # But control (card L18), which asks the administrator's credential hidden at the person's terminal alone.
    for name, verb in VERBS.items():
        if verb.changes and name != "control":
            assert isinstance(verb.tools, tuple) and verb.tools, name


def test_each_word_a_tool_does_not_take_is_refused_before_any_child_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    def started(*args, **kwargs):
        raise AssertionError("a child was started")

    for module, name in ((subprocess, "Popen"), (os, "fork"), (os, "posix_spawn"), (os, "execv"), (os, "execve")):
        monkeypatch.setattr(module, name, started)
    tried = 0
    for tool in _table_tools():
        for field, one in _fates(tool).items():
            if one.kind == "property":
                continue
            item = _items(tool).get(field) or next(option for option in BEFORE if option.field == field)
            _refusal(tool, {**NEEDS.get(tool, {}), field: _sample(item)})
            tried += 1
    # --set and -v on each verb that takes them, the four of hosts, init's and install's, --take-over and the rest.
    assert tried >= 40, tried
    assert _refusal("login", {"set": ["deploy_sign_in=false"]}).endswith(printer.said(words.SET_REFUSED))
    assert _refusal("logs", {"job": "1", "follow": True}).endswith(printer.said(words.FOLLOW_REFUSED))
    assert _refusal("deploy", {"bogus": 1}) == "error: the deploy tool has no argument bogus"
    assert _refusal("deploy", {"Bad Name!": 1}) == "error: the deploy tool has no argument of that name"
    # Held whole: a name that starts as one could and goes on as none could is said as none.
    assert _refusal("deploy", {"bad name!": 1}) == "error: the deploy tool has no argument of that name"
    for own in ("log", "jobs", "job", "vault", "nothing"):
        with pytest.raises(Refused):
            command(own, {})


def test_no_tool_adopts_a_machine_and_release_s_alone_lets_one_go() -> None:
    """I7: release's tool, behind destroy's two gates, alone says adopt, and takes the one machine and no --confirm;
    no tool takes --adopt (an agent never adopts), and init's alone takes --machines (J14)."""
    made = tools()
    assert [(tool.name, tool.verb) for tool in made if "release" in (tool.name, tool.verb)] == [("release", "release")]
    taken = {(tool.name, field) for tool in made for field in tool.schema["properties"]}
    assert [pair for pair in taken if pair[1] in ("adopt", "machines")] == [("init", "machines")]
    assert [tool.name for tool in made if re.search(r"(?i)adopt", f"{tool.description} {tool.schema}")] == ["release"]
    assert set(schema("release")["properties"]) == {"name", mcp_backend.WAIT}
    assert schema("release")["required"] == ["name"]
    argv = command("release", {"name": "pi"}, {"attended": "1", "confirm": "pi"})
    assert argv[argv.index("release") + 1] == "pi" and argv[argv.index("--confirm") + 1] == "pi", argv
    assert "--detach" in argv and len(argv) == argv.index("release") + 5, argv
    assert _refusal("release", {"name": "pi", "confirm": "pi"}).endswith(printer.said(words.CONFIRMED_NAME))


def test_a_value_with_a_space_is_one_word() -> None:
    argv = _run("settings_set", {"name": "editor", "value": "two words"})
    assert argv[argv.index("--value") + 1] == "two words"
    assert "two" not in argv and "words" not in argv
    argv = _run("init", {"github_user": "octocat", "address": "pve.lan"})
    assert argv[argv.index("--address") + 1] == "pve.lan"


@pytest.mark.parametrize(
    ("tool", "arguments", "field"),
    [
        ("deploy", {"names": ["alpha", "-x"]}, "names"),
        ("status", {"names": ["--only=vms"]}, "names"),
        ("code", {"name": "--project=x"}, "name"),
        ("login", {"names": ["-v"]}, "names"),
        ("cancel", {"job": "-1"}, "job"),
        ("logs", {"job": "--save"}, "job"),
        ("settings", {"name": "-all"}, "name"),
        ("destroy", {"names": ["-alpha"]}, "names"),
    ],
)
def test_a_verb_s_word_that_starts_with_a_dash_is_refused(tool: str, arguments: dict, field: str) -> None:
    sentence = f"error: the {tool} tool takes no {field} that starts with -, which aw would read as an option"
    with pytest.raises(Refused, match=re.escape(sentence)):
        command(tool, arguments, _given(tool))


def test_an_option_s_value_that_starts_with_a_dash_is_one_word() -> None:
    argv = _run("settings_set", {"name": "editor", "value": "-1"})
    assert "--value=-1" in argv and "-1" not in argv


def test_each_schema_is_valid_of_exact_types_and_its_patterns_the_table_s_anchored() -> None:
    for tool in TOOLS:
        made = schema(tool)
        Draft202012Validator.check_schema(made)
        assert made["type"] == "object" and made["additionalProperties"] is False
        for field, prop in made["properties"].items():
            item = _items(tool).get(field) if TOOLS[tool] else None
            where = prop["items"] if prop["type"] == "array" else prop
            assert prop["type"] in ("string", "boolean", "array", "integer"), (tool, field)
            if item is not None and item.pattern:
                # test: review L6-1's L2, set's items the switch-off list's (agent_pattern), all an agent's run takes
                text = PATTERNS[getattr(item, "agent_pattern", None) or item.pattern].text
                assert where["pattern"] == f"^(?:{text})$", (tool, field)
            if "pattern" in where:
                re.compile(where["pattern"])
    deploy = Draft202012Validator(schema("deploy"))
    assert deploy.is_valid({"names": ["alpha"], "cores": "8", "check": True, "repos": "one,two"})
    assert deploy.is_valid({"set": ["deploy_code=false", "repo_sync_ignored=false"]})
    # The agent's pattern takes each of schema/switches.py's list as false, and no other setting of the registry.
    names = {row.name for row in registry.ROWS}
    taken = {name for name in names if re.fullmatch(PATTERNS["switch_off"].text, f"{name}=false")}
    assert taken == set(switches.NAMES) and set(switches.OFF) <= names
    assert all(re.fullmatch(PATTERNS["switch_off"].text, f"{name}={value}") for name, value in switches.OFF.items())
    for bad in ({"cores": 8}, {"check": "true"}, {"names": "alpha"}, {"cores": "08"}, {"repos": "a b"}, {"set": "a=b"}):
        assert not deploy.is_valid(bad), bad
    for entry in ("vm_cores=8", "deploy_code=true", "deploy_code=false2", "xdeploy_code=false", "vpn=tailscale"):
        assert not deploy.is_valid({"set": [entry]}), entry
    code = Draft202012Validator(schema("code"))
    assert code.is_valid({"name": "alpha"}) and not code.is_valid({}) and not code.is_valid({"name": ["alpha"]})
    assert not code.is_valid({"name": "alpha beta"})
    # The schema is advice to the client, whose pattern's $ is ECMA-262's, the end alone, where Python's re (and so this
    # validator) takes a newline before it: the call's gate is the one check, which holds the value whole, as full does.
    assert check.form_of(VERBS["code"].words) in _refusal("code", {"name": "alpha\n"})


@pytest.mark.parametrize("tool", _table_tools())
def test_each_description_is_the_table_s_sentence_said(tool: str) -> None:
    for field, prop in schema(tool)["properties"].items():
        if field == mcp_backend.WAIT:
            continue
        item = _items(tool)[field]
        said = printer.said(item.help)
        if isinstance(item, Option) and item.agent_pattern:
            item = dataclasses.replace(item, pattern=item.agent_pattern, value_words=None, example=None)
        assert prop["description"] == (f"{said} {check.form_of(item)}" if item.pattern else said), (tool, field)
        assert "{" not in prop["description"] and "just " not in prop["description"], (tool, field)


def test_a_call_is_held_by_the_one_check_before_the_printer() -> None:
    # A value outside its pattern, of another type, or a rule between options broken: the check's sentence, never the
    # printer's words that the program is at fault.
    for tool, arguments in (
        ("deploy", {"names": ["alpha"], "cores": "0"}),
        ("deploy", {"names": ["alpha"], "cores": 8}),
        ("deploy", {"names": ["alpha"], "check": "yes"}),
        ("deploy", {"names": ["alpha"], "tags": "a,,b"}),
        ("code", {"name": ["alpha", "beta"]}),
        ("settings_set", {"name": "editor", "value": "zed", "reset": True}),
        ("status", {"names": ["alpha"], "only": "nothing"}),
        # A character a terminal does not show as it is, which no line could say: the check's too (X24 F3).
        ("settings_set", {"name": "editor", "value": "a\u202eb"}),
    ):
        refusal = _refusal(tool, arguments)
        assert refusal.startswith("error: ") and printer.OWN_FAULT not in refusal, (tool, refusal)
        assert refusal == check.check(TOOLS[tool], {**arguments, **_fixed(tool)}), (tool, refusal)
    assert "a terminal does not show" in refusal, refusal


def _fixed(tool: str) -> dict[str, object]:
    """The values the server gives tool's verb itself, the words before any verb aside."""
    row = VERBS[TOOLS[tool]]
    out = {}
    for field, item in _items(tool).items():
        one = mcp_backend.fate_of(row, item, tool)
        if one.kind == "fixed":
            out[field] = GIVES[field] if one.value is None else one.value
    return out


def test_a_given_value_the_table_does_not_ask_for_is_the_server_s_fault() -> None:
    with pytest.raises(TypeError):
        command("destroy", {"names": ["alpha"]}, {"attended": "1"})
    with pytest.raises(TypeError):
        command("status", {}, {"attended": "1", "confirm": "alpha"})
    argv = command("destroy", {"names": ["alpha"]}, {"attended": "0", "confirm": "alpha"})
    assert argv[:4] == ["aw", "--attended", "0", "destroy"] and argv[argv.index("--confirm") + 1] == "alpha"
    # An empty value the server gives is no value: --confirm= with no names would reach the default VM.
    for empty in ("", None, []):
        with pytest.raises(TypeError, match="no value"):
            command("destroy", {}, {"attended": "1", "confirm": empty})
        with pytest.raises(TypeError, match="no value"):
            command("destroy", {"names": ["alpha"]}, {"attended": empty, "confirm": "alpha"})


@pytest.mark.parametrize(
    ("tool", "field"), [("destroy", "names"), ("cancel", "job"), ("code", "name"), ("release", "name")]
)
def test_a_word_an_agent_s_tool_needs_is_required_and_none_is_refused(tool: str, field: str) -> None:
    # None would reach what nobody named: the default VM, the one job that runs, a terminal's among them.
    made = schema(tool)
    assert field in made["required"]
    assert not Draft202012Validator(made).is_valid({})
    words = {"names": []} if tool == "destroy" else {"job": ""} if tool == "cancel" else {field: ""}
    for arguments in ({}, words):
        refusal = _refusal(tool, arguments)
        assert refusal == f"error: the {tool} tool takes its {field}, and none was given: name what it is for"


@pytest.mark.parametrize("tool", ["settings", "settings_set"])
def test_settings_edit_is_refused_to_an_agent_s_tool(tool: str) -> None:
    # It opens an editor on the person's screen: each settings tool gives --json, which a rule of the table refuses
    # beside it.
    refusal = _refusal(tool, {"name": "edit"})
    assert refusal == check.check("settings", {"name": "edit", "json": True})
    assert refusal and "editor" in refusal


# The names the module may read from the table and never writes: each a fate, a reason or what makes one.
_FATE_MAKERS = {"fixed", "refused", "Fate"}


def _forbidden_strings() -> set[str]:
    """What a fate of the module's own would have to name: a verb, a tool of the table's, a kind of fate, a reason the
    table gives, or a word any tool does not take."""
    out = set(VERBS) | set(mcp_backend.runs()) | set(FATES)
    out |= {verb.tools for verb in VERBS.values() if isinstance(verb.tools, str)}
    for verb in VERBS.values():
        received = [verb.words] if verb.words is not None else []
        for item in [*received, *check.options_of(verb), *BEFORE]:
            agents = item.agent.values() if isinstance(item.agent, dict) else [item.agent]
            for one in agents:
                if one.why:
                    out.add(one.why)
                if one.kind != "property":
                    name = item.name if isinstance(item, Words) else item.long or item.short
                    out |= {item.field, str(name)}
    return out


def _fate_names() -> set[str]:
    """The table's names whose value is a fate, a fate by tool, or a reason."""
    reasons = _forbidden_strings()
    out = set()
    for name, value in vars(words).items():
        if isinstance(value, Fate) or (isinstance(value, dict) and any(isinstance(v, Fate) for v in value.values())):
            out.add(name)
        elif isinstance(value, str) and value in reasons:
            out.add(name)
    return out


def _written_fates(source: str) -> list[str]:
    """Each place in source where a fate is written rather than read from the table."""
    found: list[tuple[int, str]] = []
    forbidden, names = _forbidden_strings(), _fate_names()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in _FATE_MAKERS:
            found.append((node.lineno, "makes a fate"))
        elif isinstance(node, ast.ImportFrom) and node.module == "claude_vm.schema.words":
            found += [(node.lineno, f"imports {alias.name}") for alias in node.names if alias.name in names]
        elif isinstance(node, ast.Attribute) and node.attr in names:
            found.append((node.lineno, f"reads {node.attr}"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in forbidden:
            found.append((node.lineno, f"names {node.value!r}"))
    return [f"{line}: {what}" for line, what in sorted(found)]


def test_no_fate_is_written_in_the_module() -> None:
    assert _written_fates(SOURCE.read_text()) == []
    # The scan sees each road a fate of the module's own would take.
    planted = (
        "from claude_vm.schema.words import JSON, refused\n"
        "LEFT = {'deploy': ('take_over',)}\n"
        "GIVEN = {'json': True}\n"
        "WHY = refused('a reason')\n"
        "from claude_vm.schema import words\n"
        "KIND = words.SET_REFUSED\n"
        "ALSO = 'refused'\n"
    )
    assert [line.split(":")[0] for line in _written_fates(planted)] == ["1", "2", "2", "3", "4", "6", "7"]


def test_the_module_loads_nothing_heavy_at_import(home) -> None:
    added = imports_of(module=MODULE, home=home) - imports_of(module="claude_vm", home=home)
    assert MODULE in added, sorted(added)
    tops = {name.split(".")[0] for name in added}
    assert sorted(tops - set(sys.stdlib_module_names) - {"claude_vm"}) == []
    assert sorted(name for name in added if name.startswith(("claude_vm.mcp", "claude_vm.engine"))) == []
    assert {"asyncio", "subprocess"} & added == set()


def test_no_tool_s_run_names_where_just_was_started() -> None:
    # main's test_mcp_tools.py, carried: with no session's folder, no tool's child starts anywhere but the checkout,
    # whose run carries nothing (cli/started.py's source).
    for tool in [*_table_tools(), *mcp_runs.RUN_TOOLS]:
        assert mcp_runs.session_folder(tool, {"PWD": str(Path.cwd())}) == "", tool


def test_deploy_and_code_carry_from_the_session_s_folder_alone(tmp_path: Path) -> None:
    # main's 428e1a00 (test_mcp_tools.py), carried: CLAUDE_PROJECT_DIR is the folder the session runs in, which a
    # project's settings env cannot change (2.1.311); the origin match then holds the carry to that repository.
    folder = tmp_path / "my-app"
    folder.mkdir()
    environ = {"CLAUDE_PROJECT_DIR": str(folder)}
    assert mcp_runs.session_folder("code", environ) == mcp_runs.session_folder("deploy", environ) == str(folder)
    for tool in {*_table_tools(), *mcp_runs.RUN_TOOLS} - set(mcp_runs.SOURCE_TOOLS):
        assert mcp_runs.session_folder(tool, environ) == "", tool
    odd = tmp_path / "odd\x1bname"
    odd.mkdir()
    (tmp_path / "to-odd").symlink_to(odd)
    (tmp_path / "linked\x1bname").symlink_to(folder)
    refused = [str(tmp_path / name) for name in ("gone", "odd\x1bname", "to-odd", "linked\x1bname")]
    for given in ("", ".", "relative/my-app", f"{folder}\x7f", *refused):
        assert mcp_runs.session_folder("code", {"CLAUDE_PROJECT_DIR": given}) == "", repr(given)
    assert mcp_runs.session_folder("code", {}) == ""
    # The owner's answer of 2026-12-06: a folder whose path, or what it resolves to, opens a template is carried as any
    # other, since nothing renders it.
    for name in ("{{ 6 * 7 }}", "{% if 1 %}", "{# x #}"):
        (tmp_path / name).mkdir()
        assert mcp_runs.session_folder("code", {"CLAUDE_PROJECT_DIR": str(tmp_path / name)}) == str(tmp_path / name)
    (tmp_path / "plain-name").symlink_to(tmp_path / "{{ 6 * 7 }}")
    linked = str(tmp_path / "plain-name")
    assert mcp_runs.session_folder("deploy", {"CLAUDE_PROJECT_DIR": linked}) == linked


def _venv(folder: Path) -> Path:
    """A virtualenv's layout at folder, its python3 and python a program each: its bin folder."""
    (folder / "bin").mkdir(parents=True)
    (folder / "pyvenv.cfg").write_text("home = /usr/bin\n")
    for name in ("python3", "python"):
        (folder / "bin" / name).write_text("#!/bin/sh\nexit 1\n")
        (folder / "bin" / name).chmod(0o755)
    return folder / "bin"


def test_install_is_refused_where_python3_on_the_recorded_path_is_a_virtualenv_the_server_does_not_run_on(
    tmp_path: Path,
) -> None:
    # Review 327's M8: the launcher takes python3 on the PATH aw mcp recorded where it is a virtualenv (told), so aw mcp
    # run with another project's active would have install sync it.
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    own, other, plain = _venv(tmp_path / "own"), _venv(tmp_path / "other"), tmp_path / "plain"
    plain.mkdir()
    (plain / "python3").write_text("#!/bin/sh\nexit 1\n")
    (plain / "python3").chmod(0o755)
    (tmp_path / "linked").symlink_to(tmp_path / "own")
    python = str(own / "python")
    rows = [
        (f"{other}{os.pathsep}{own}", True),
        ("../other/bin", True),
        (f"{own}{os.pathsep}{other}", False),
        (str(tmp_path / "linked" / "bin"), False),
        (f"{plain}{os.pathsep}{other}", False),
        (f"{tmp_path / 'none'}{os.pathsep}", False),
    ]
    for path, refused in rows:
        said = mcp_runs.install_refusal(path, checkout, python)
        assert bool(said) is refused, (path, said)
    said = mcp_runs.install_refusal(str(other), checkout, python)
    line = printer.said("{line}", {"line": words.Line("install")})
    assert said.startswith(f"error: python3 on the PATH {printer.said('{l}', {'l': words.Line('mcp')})} recorded is "
                           f"{other.parent}'s, a virtualenv other than the one this server runs on"), said  # fmt: skip
    assert f"run {line} at a terminal in {checkout}" in said, said
    # I11: a release's install syncs its own .venv alone, so the same PATH refuses nothing from a release.
    release = tmp_path / "agent-warehouse" / "releases" / "v3.0.0"
    release.mkdir(parents=True)
    (release / mcp_runs.RELEASE).write_text("{}\n")
    assert mcp_runs.install_refusal(str(other), release, python) == ""
