"""destroy, release and settings_set keep today's two gates over the program, and init and install the first
(lib/claude_vm/cli/mcp_runs.py; docs/architecture/engine/3-cli.md §16.3).

The five carry requiresUserInteraction, Claude Code's own prompt, which no hook of the calling project answers, and run
only for Claude Code 2.1.309 or later. destroy, release and settings_set then ask in a dialog, a resolved first answer
that shows what is at stake and wants a code with the names, since a project's Elicitation hook can answer a dialog: a
decline, a cancel, a generic hook's answer, other words - nothing runs. The settings an agent may ask for are the
settings table's column agent, today's ALLOWED, read through aw settings <name> --json by the program the server runs,
which says why not for every other name: the server holds no list of its own, and loads nothing of fleet/
(test_aw_mcp_server.py).

test_mcp_confirm.py's cases, carried against test_aw_mcp_jobs.py's stand-in aw, with a stand-in status that prints
REPORT; its settings verb is the program's own, writing the test's own fleet. release's run is the stand-in's for pi,
the listed machine here, and the program's own for any other name, which no machines.yml lists (card I7).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import sys
from pathlib import Path

import pytest
from harness import REPO
from test_aw_mcp_jobs import CLAUDE_CODE, SERVER, STANDIN, World, made_world
from test_aw_settings_verb import _fleet

from claude_vm.cli import mcp_runs, parse
from claude_vm.fleet import overrides, passthrough, paths, registry, secrets, settings_verb
from claude_vm.mcp import confirm
from claude_vm.schema import printer
from claude_vm.schema.words import PLACEHOLDER, Line

REPORT = {
    "exit": 0,
    "vms": [
        {
            "name": "alpha",
            "vmid": 105,
            "node": "pve",
            "status": "running",
            "vcpus": 4,
            "maxmem": 8 * 1024**3,
            "maxdisk": 32 * 1024**3,
            "work": {"repositories": [{"name": "demo", "commits_on_no_remote": 2, "branches_on_no_remote": 1}]},
        }
    ],
}
# The stand-in's status: the report alone, whatever it is asked.
STATUS = r"""
def status(run, **values):
    note("status")
    print(json.dumps(@REPORT@))
    return 0


words.VERBS["status"] = dataclasses.replace(words.VERBS["status"], handler="standin:status")
seen = dispatch._load
dispatch._load = lambda named: status if named == "standin:status" else seen(named)
given_host = host
standing_in_release = handler("release")


def release(run, **values):
    if values.get("name") == LISTED:
        return standing_in_release(run, **values)
    return real("engine.release:run")(run, **values)


served = dispatch._load
dispatch._load = lambda named: release if named == "standin:release" else served(named)


def host(run, **values):
    # As the host verb reads its JSON with a host given: that host is where the run goes.
    if not values.get("host"):
        return given_host(run, **values)
    note("host", server=os.environ.get(SERVER))
    print(json.dumps(json.loads((CONTROL / "host.json").read_text()) | {"where": {"host": values["host"]}}))
    return 0
"""
GATED = ("destroy", "release", "settings_set", "init", "install")
# The machine release's stand-in run takes as listed: any other name is the program's own run's.
LISTED = "pi"
# The rows the card names that no agent may change, each a row of the table.
NEW_ROWS = (
    "agents_vm_cap",
    "agents_vm_idle_shutdown_minutes",
    "run_detached_limit",
    "run_lock",
    "machine_claims",
    "vault_key_file",
    "vault_key_command",
    "run_forks",
    "tls_ca_file",
    "vm_ssh_route",
    "vm_label",
    "destroy_confirm",
    "vm_first_boot_upgrade",
)


@pytest.fixture
def world(home: Path, tmp_path: Path):
    last = STANDIN.rindex("sys.exit(")
    status = STATUS.replace("@REPORT@", repr(REPORT)).replace("LISTED", repr(LISTED))
    standin = STANDIN[:last] + status + STANDIN[last:]
    with made_world(tmp_path, home, standin) as made:
        yield made


async def _session(world: World, steps, answer, client: tuple[str, str], mode: str):
    """One client, its dialogs answered by answer(message) -> (action, content), or none where answer is None: the
    tools listed, what each dialog said, and each call's result."""
    from mcp import Client, StdioServerParameters
    from mcp_types import ElicitResult, Implementation

    asked: list[str] = []

    async def elicit(context, params):
        asked.append(params.message)
        action, content = answer(params.message)
        return ElicitResult(action=action, content=content)

    params = StdioServerParameters(command=sys.executable, args=["-I", str(SERVER), *world.args()], env=world.env())
    info = Implementation(name=client[0], version=client[1])
    callback = elicit if answer is not None else None
    async with Client(params, client_info=info, elicitation_callback=callback, mode=mode) as session:
        listed = await session.list_tools()
        results = [await asyncio.wait_for(session.call_tool(name, arguments), 60) for name, arguments in steps]
    return {tool.name: tool for tool in listed.tools}, asked, results


def _talk(world: World, steps, answer=None, client: tuple[str, str] = CLAUDE_CODE, mode: str = "auto"):
    return asyncio.run(asyncio.wait_for(_session(world, steps, answer, client, mode), 170))


def _typed(message: str) -> str:
    return re.search(r"type: (.+)$", message, re.MULTILINE).group(1)


def _accept(message: str) -> tuple[str, dict]:
    return "accept", {"confirm": _typed(message)}


def _text(result) -> str:
    return "".join(part.text for part in result.content if getattr(part, "text", None))


def _said(line: Line) -> str:
    return printer.said("{line}", {"line": line})


def _started(world: World, verb: str) -> list[list[str]]:
    """The command lines that started a run of verb: aw <verb> --detach."""
    return [each["argv"] for each in world.notes("program") if verb in each["argv"] and "--detach" in each["argv"]]


def _settings_file() -> Path:
    return overrides.files(paths.home(REPO), None)[0]


def _host_named(refusal: str) -> str | None:
    """The host the line a refusal ends with reaches, as aw's own parser reads it back."""
    line = refusal[refusal.rindex("aw ") :].replace("<value>", "x")
    return parse.read(shlex.split(line)[1:]).values.get("host")


def _read() -> settings_verb.Read:
    return settings_verb.Read(paths.home(REPO), None, False, dict(os.environ))


def test_the_gated_tools_carry_claude_code_s_prompt_and_init_takes_no_secret(world) -> None:
    tools, _, _ = _talk(world, [])
    for name in GATED:
        assert (tools[name].meta or {}).get("anthropic/requiresUserInteraction") is True, name
    assert set(GATED) == set(mcp_runs.GATED_TOOLS)
    for name, needed in (("destroy", "names"), ("release", "name")):
        assert tools[name].annotations.destructive_hint is True, name
        assert tools[name].input_schema["required"] == [needed], name
        assert "confirm" not in tools[name].input_schema["properties"], name
    assert not {"token_secret_file", "print_commands", "no_prompt"} & set(tools["init"].input_schema["properties"])
    assert world.notes("program") == []


def test_init_asks_nothing_makes_nothing_on_proxmox_and_is_given_no_secret(world) -> None:
    (result,) = _talk(world, [("init", {"github_user": "someone"})])[2]
    assert not result.is_error, _text(result)
    (started,) = _started(world, "init")
    assert "--no-prompt" in started and "--detach" in started
    assert not [word for word in started if "secret" in word or "print-commands" in word], started


def test_destroy_runs_with_confirm_only_once_the_person_typed_the_code_and_the_names(world) -> None:
    _, asked, (result,) = _talk(world, [("destroy", {"names": ["alpha"]})], _accept)
    (message,) = asked
    assert message.startswith("This deletes alpha and their disks on Proxmox.")
    assert message.splitlines()[1].startswith("To delete, type: ")
    assert "- alpha: VM 105 on pve, running, 4 cores, 8 GiB memory, 32 GiB disk" in message
    assert "    demo: 2 commits on 1 branch, on this VM alone" in message
    assert re.fullmatch(f"[{confirm.ALPHABET}]{{4}} alpha", _typed(message)), message
    assert not result.is_error and ": succeeded" in _text(result), _text(result)
    (started,) = _started(world, "destroy")
    assert started[started.index("--confirm") + 1] == "alpha" and "--detach" in started
    assert [each["verb"] for each in world.notes("run")] == ["destroy"]


def test_with_two_hosts_the_dialog_names_the_host_its_code_carries_it_and_the_run_reaches_it(world) -> None:
    """aw host --json --for alpha puts alpha on attic, where no host is given: the same names on another host are
    another question, with another code, and a run where no host was given is given the one its dialog named. A
    refusal's line for a terminal names the host given, or placed where none was (X66's fault 2)."""
    placed = {"hosts": [{"name": "lab", "current": True}, {"name": "attic"}]}
    (world.control / "host.json").write_text(json.dumps(placed | {"where": {"host": "attic"}}))
    said = "This deletes alpha and their disks on the Proxmox host {}. It cannot be undone."
    seen: list[str] = []

    def answer(message: str) -> tuple[str, dict | None]:
        seen.append(message)
        return _accept(message) if len(seen) == 3 else ("decline", None)

    steps = [("destroy", {"names": ["alpha"], "host": "lab"}), *[("destroy", {"names": ["alpha"]})] * 2]
    _, asked, (declined, placed_declined, result) = _talk(world, steps, answer)
    lab, attic, again = asked
    assert lab.startswith(said.format("lab")) and attic.startswith(said.format("attic")) and again == attic, asked
    for refused, host in ((declined, "lab"), (placed_declined, "attic")):
        line = _said(Line("destroy", {"names": ["alpha"]}, host_flag=host))
        text = _text(refused)
        assert refused.is_error and text.endswith(f"the user's answer was decline. At a terminal: {line}"), text
    assert _typed(attic) != _typed(lab) and _typed(attic).endswith(" alpha"), asked
    assert not result.is_error and ": succeeded" in _text(result), _text(result)
    (started,) = _started(world, "destroy")
    assert started[started.index("--host") + 1] == "attic" and started[started.index("--confirm") + 1] == "alpha"
    assert [each["verb"] for each in world.notes("run")] == ["destroy"]


def test_a_host_that_changed_after_the_dialog_was_shown_is_said_and_nothing_is_deleted(world) -> None:
    """Review 288, low 4: the refusal said the code was wrong, and its line named a host the dialog never showed. The
    handshake's protocol asks in the middle of the call, so the placement is read again only after the answer: a
    decline's line names the host the dialog showed."""
    placed = {"hosts": [{"name": "lab", "current": True}, {"name": "attic"}]}

    def put(host: str) -> None:
        (world.control / "host.json").write_text(json.dumps(placed | {"where": {"host": host}}))

    def answer(message: str) -> tuple[str, dict | None]:
        moving = "lab" if " host attic." in message else "attic"
        put(moving)
        return _accept(message) if moving == "attic" else ("decline", None)

    put("lab")
    _, asked, (accepted, declined) = _talk(world, [("destroy", {"names": ["alpha"]})] * 2, answer, mode="legacy")
    assert [" host lab." in asked[0], " host attic." in asked[1], len(asked)] == [True, True, 2], asked
    line = _said(Line("destroy", {"names": ["alpha"]}, host_flag="attic"))
    for result, why in ((accepted, mcp_runs.moved("lab", "attic")), (declined, "the user's answer was decline")):
        assert result.is_error and _text(result).endswith(f"Nothing was deleted: {why}. At a terminal: {line}")
    assert not _started(world, "destroy") and world.notes("run") == []


@pytest.mark.parametrize(
    "answer",
    [
        lambda m: ("decline", None),
        lambda m: ("cancel", None),
        lambda m: ("accept", {"confirm": "alpha"}),
        lambda m: ("accept", {"confirm": _typed(m).replace("alpha", "beta")}),
        lambda m: ("accept", {"confirm": "ZZZZ alpha"}),
    ],
    ids=["decline", "cancel", "a hook's names alone", "other names", "a wrong code"],
)
def test_nothing_is_deleted_without_exactly_what_the_dialog_asked(world, answer) -> None:
    """A generic hook that accepts every dialog with the names, as one could be written, gives no code."""
    _, asked, (result,) = _talk(world, [("destroy", {"names": ["alpha"]})], answer)
    text = _text(result)
    assert asked and result.is_error and "Nothing was deleted" in text, text
    assert text.endswith(f". At a terminal: {_said(Line('destroy', {'names': ['alpha']}, host_flag=''))}"), text
    assert not _started(world, "destroy")
    assert world.notes("run") == []


def test_release_runs_with_confirm_only_once_the_person_typed_the_code_and_the_name(world) -> None:
    """I7: the dialog says what a release ends, that nothing is uninstalled and what the run refuses, then the code with
    the machine's name; a decline, a cancel, a hook's name alone, the code alone, a wrong code or another machine's
    code release nothing, said with the line for a terminal, and the right answer starts aw release pi --confirm=pi
    --detach. pi2's dialog, declined, gives another machine's code (review 527, low 2)."""
    codes: dict[str, str] = {}
    answers = iter(
        [
            lambda m: ("decline", None),
            lambda m: ("cancel", None),
            lambda m: ("accept", {"confirm": LISTED}),
            lambda m: ("accept", {"confirm": codes[LISTED]}),
            lambda m: ("accept", {"confirm": f"ZZZZ {LISTED}"}),
            lambda m: ("accept", {"confirm": f"{codes['pi2']} {LISTED}"}),
            _accept,
        ]
    )

    def answer(message: str) -> tuple[str, dict | None]:
        code, name = _typed(message).split(" ")
        codes[name] = code
        return ("decline", None) if name == "pi2" else next(answers)(message)

    steps = [("release", {"name": "pi2"}), *[("release", {"name": LISTED})] * 7]
    _, asked, (_, *results) = _talk(world, steps, answer)
    other, first, *_ = asked
    assert len(set(asked[1:])) == 1 and len(asked) == 8 and codes["pi2"] != codes[LISTED], asked
    lines = first.splitlines()
    assert lines[0].startswith(f"This releases {LISTED}, an adopted machine machines.yml lists: it ends"), first
    assert "the vault's API key" in lines[0] and "whose device is deleted from the tailnet" in lines[0], first
    assert "SSH alias and this fleet's adoption marker" in lines[0], first
    assert re.fullmatch(f"To release, type: [{confirm.ALPHABET}]{{4}} {LISTED}", lines[1]), first
    assert lines[2].startswith("Nothing is uninstalled"), first
    assert "another fleet or a controller, or cannot be read, is left" in lines[2], first
    refused = "A VM, or a name machines.yml does not list, is refused by the run: destroy deletes a VM."
    assert lines[2].endswith(refused), first
    terminal = _said(mcp_runs.release_line(LISTED))
    wrong = "what was typed was not the code and the names the dialog showed"
    why = ("the user's answer was decline", "the user's answer was cancel", *[wrong] * 4)
    for result, said in zip(results, why, strict=False):
        text = _text(result)
        assert result.is_error and text.endswith(f"Nothing was released: {said}. At a terminal: {terminal}"), text
    assert not results[-1].is_error and ": succeeded" in _text(results[-1]), _text(results[-1])
    (started,) = _started(world, "release")
    assert started[started.index("release") + 1] == LISTED and started[started.index("--confirm") + 1] == LISTED
    assert [each["verb"] for each in world.notes("run")] == ["release"]


def test_a_release_of_a_vm_is_refused_by_the_run_with_the_destroy_line(world) -> None:
    """I7: no machines.yml lists alpha, so the program's own release refuses it once the dialog is answered, before any
    job, naming the line that deletes a VM."""
    _, asked, (result,) = _talk(world, [("release", {"name": "alpha"})], _accept)
    text = _text(result)
    assert len(asked) == 1 and result.is_error and "release: exit 1, no run" in text, text
    destroy = _said(Line("destroy", {"names": ["alpha"]}, host_flag=""))
    refused = "alpha is no machine machines.yml lists, and release lets go of a listed machine alone: a VM is deleted"
    assert f"{refused} by {destroy}" in text, text
    (started,) = _started(world, "release")
    assert started[started.index("--confirm") + 1] == "alpha"
    assert world.notes("run") == [] and not [*world.jobs_dir.glob("*")]


@pytest.mark.parametrize(
    "client", [("claude-ai", "1.0"), ("claude-code", "2.1.308")], ids=["another client", "an older Claude Code"]
)
def test_no_other_client_is_asked_anything_and_nothing_runs(world, client) -> None:
    steps = [("destroy", {"names": ["alpha"], "host": "lab"}), ("release", {"name": LISTED})]
    steps.append(("settings_set", {"name": "vm_cores", "value": "4", "host": "lab"}))
    _, asked, results = _talk(world, steps, _accept, client)
    lines = (
        Line("destroy", {"names": ["alpha"]}, host_flag="lab"),
        mcp_runs.release_line(LISTED),
        Line("settings", {"name": "vm_cores", "value": "4"}, host_flag="lab"),
    )
    for result, line in zip(results, lines, strict=True):
        text = _text(result)
        assert result.is_error and f"this client is {client[0]} {client[1]}" in text, text
        assert text.endswith(f"Ask the user to run it at a terminal: {_said(line)}"), text
    assert asked == [] and world.notes("program") == []


def test_a_headless_client_with_no_dialog_deletes_or_releases_nothing(world) -> None:
    """Claude Code with no dialog to show: the SDK's resolver refuses each call for the capability the client lacks, a
    protocol error that ends the session, so each tool is called in a server of its own (review 527, low 1)."""
    for name, arguments in (("destroy", {"names": ["alpha"]}), ("release", {"name": LISTED})):
        with pytest.raises(BaseException) as raised:
            _talk(world, [(name, arguments)], None)
        leaves = _leaves(raised.value)
        assert [type(each).__name__ for each in leaves] == ["MCPError"], (name, leaves)
        assert "elicitation" in str(leaves[0]).lower(), (name, leaves)
    assert not _started(world, "destroy") and not _started(world, "release") and world.notes("run") == []


def _leaves(error: BaseException) -> list[BaseException]:
    grouped = getattr(error, "exceptions", None)
    return [leaf for each in grouped for leaf in _leaves(each)] if grouped else [error]


def test_settings_set_changes_an_allowed_setting_once_confirmed(world) -> None:
    _, asked, (result,) = _talk(world, [("settings_set", {"name": "vm_cores", "value": "4"})], _accept)
    (message,) = asked
    now = json.dumps(registry.row("vm_cores").default)
    file = _read().where[overrides.FLEET]
    assert message.startswith(f"This changes vm_cores in {file}, for every run from now on: now {now}, new 4.")
    assert re.fullmatch(f"[{confirm.ALPHABET}]{{4}} vm_cores", _typed(message)), message
    assert not result.is_error, _text(result)
    assert "vm_cores: 4" in _settings_file().read_text()


def test_settings_set_in_the_program_s_own_home_carries_no_warning_of_which_fleet(world) -> None:
    """Review 213, finding 1: the server sets AGENT_WAREHOUSE_HOME to the home it registered for every child, and what
    a child says on standard error reaches the model as warnings. Where that home is the program's own (here the
    stand-in's checkout's .aw, a link to the test's fleet), the write says no line, so the result carries none."""
    (world.root / "justfile").write_text("")
    (world.root / ".git").mkdir()
    (world.root / ".aw").symlink_to(paths.home(REPO).root)
    _, _, (result,) = _talk(world, [("settings_set", {"name": "vm_cores", "value": "4"})], _accept)
    text = _text(result)
    assert not result.is_error and "vm_cores: 4" in _settings_file().read_text(), text
    assert "aw drives the fleet" not in text and "warnings" not in json.loads(text), text


def test_settings_set_writes_nothing_without_exactly_what_the_dialog_asked(world) -> None:
    _, asked, (result,) = _talk(
        world, [("settings_set", {"name": "vm_cores", "value": "4"})], lambda m: ("accept", {"confirm": "vm_cores"})
    )
    text = _text(result)
    assert asked and result.is_error and "Nothing was changed" in text, text
    assert _said(Line("settings", {"name": "vm_cores", "value": PLACEHOLDER})) in text, text
    assert not _settings_file().exists()


def test_a_setting_outside_the_column_is_refused_naming_aw_settings_and_nothing_is_asked(world) -> None:
    """The card's new rows, a role's option passed through by its name (D17: some a role runs as root), today's
    refused settings, a secret's row, a group and a vault's name: each refused before any dialog, nothing written."""
    option = next(each.name for each in passthrough.options() if each.refused is None)
    terminal = (*NEW_ROWS, option, "claude_ssh_options", "proxmox_storage", "vm_ssh_public_keys")
    steps = [("settings_set", {"name": name, "value": "x"}) for name in (*terminal, "claude_code_settings")]
    steps += [("settings_set", {"name": name, "value": "x"}) for name in ("tailscale", "github_token")]
    _, asked, results = _talk(world, steps, _accept)
    assert asked == [] and not _settings_file().exists()
    for name, result in zip(terminal, results, strict=False):
        text = _text(result)
        row, why, _where = settings_verb.settable(name)
        if row is None:
            assert result.is_error and why in text, (name, text)
            continue
        assert result.is_error and "is not a setting an agent may change" in text, (name, text)
        assert _said(Line("settings", {"name": name, "value": PLACEHOLDER})) in text, (name, text)
    secret, group, vault = (_text(result) for result in results[len(terminal) :])
    assert "may hold a secret" in secret and "settings_set changes one setting" in group, (secret, group)
    assert _said(Line("vault", {"name": "github_token"})) in vault, vault


def test_a_refused_host_s_setting_or_secret_names_at_a_terminal_the_host_the_call_gave(world) -> None:
    """Review 288, medium 1, through the server: the host of the call reaches the child whose sentence it says. The line
    named no host, so a person who ran it changed the current one's."""
    _fleet(vault=False)
    steps = [("settings_set", {"name": name, "value": "x", "host": "lab2"}) for name in ("proxmox_storage", "token")]
    _, asked, results = _talk(world, steps, _accept)
    assert asked == []
    assert [_host_named(_text(result)) for result in results] == ["lab2", "lab2"], [_text(each) for each in results]


def test_every_refused_name_s_line_for_a_terminal_names_the_host_where_the_name_is_a_host_s(home) -> None:
    """Review 288, medium 1: each row an agent may not change and each secret of the vault's, its line read by aw's own
    parser. A host's own (15 rows, and its token) names the host asked about, with more than one; any other names
    none."""
    paths.fleet_dir(paths.home(REPO)).mkdir(parents=True)
    for many in (True, False):
        read = settings_verb.Read(paths.home(REPO), "attic", many, dict(os.environ))
        said, held = {}, {}
        for each in (*registry.rows(), *secrets.ROWS):
            found = read.agent(each.name)
            if found["may"] or "aw " not in found["why"]:
                continue
            said[each.name] = _host_named(found["why"])
            held[each.name] = "attic" if many and "host" in (each.scope, getattr(each, "home", "")) else None
        assert said == held
        assert len([name for name, host in said.items() if host]) == (16 if many else 0), said


def test_claude_code_s_version_is_a_version_and_never_another_package(world) -> None:
    values = ("npm:other-package", "github:someone/pkg", "https://example.com/pkg.tgz", "2.1.319 || x")
    steps = [("settings_set", {"name": "claude_code_version", "value": value}) for value in values]
    steps.append(("settings_set", {"name": "claude_code_version", "value": "2.1.319"}))
    _, asked, results = _talk(world, steps, _accept)
    for value, result in zip(values, results, strict=False):
        text = _text(result)
        assert result.is_error and "stable, latest or a version" in text and value not in text, text
    assert len(asked) == 1 and not results[-1].is_error, _text(results[-1])
    assert "claude_code_version: 2.1.319" in _settings_file().read_text()


def test_the_rows_an_agent_may_ask_for_are_today_s_allowed_and_no_other_name(home) -> None:
    paths.fleet_dir(paths.home(REPO)).mkdir(parents=True)
    read = _read()
    allowed = {each.name for each in registry.rows() if read.agent(each.name)["may"]}
    assert allowed == set(confirm.ALLOWED)
    rule = read.agent("claude_code_version")["values"]
    pattern, said = confirm.VALUES["claude_code_version"]
    assert rule == {"pattern": pattern.pattern, "said": said}
    assert all(read.agent(name)["file"] for name in allowed)


@pytest.mark.parametrize("name", ["vault_key_file", "vault_key_command"])
def test_the_vault_s_key_settings_are_the_person_s_at_a_terminal_and_never_an_agent_s(home, name: str) -> None:
    """settable takes both (D25), and an agent is told AGENT_REFUSED, naming the line a person runs at a terminal: the
    command that gives the vault's key runs on this computer, which stays the person's."""
    paths.fleet_dir(paths.home(REPO)).mkdir(parents=True)
    assert settings_verb.settable(name)[0] is not None
    line = Line("settings", {"name": name, "value": PLACEHOLDER})
    refused = printer.said(settings_verb.AGENT_REFUSED, {"name": name, "set": line})
    assert _read().agent(name) == {"may": False, "why": refused, "file": None, "values": None}


def test_a_role_s_option_passed_through_by_its_name_is_never_an_agent_s(home) -> None:
    """D17's options are marked no agent's, and settings_set reads the mark through the settings verb's own lookup,
    which finds an option where the table has no row."""
    paths.fleet_dir(paths.home(REPO)).mkdir(parents=True)
    read = _read()
    options = [each.name for each in passthrough.options() if each.refused is None]
    assert options
    for name in options:
        found = read.agent(name)
        assert found["may"] is False and "is not a setting an agent may change" in found["why"], name


@pytest.mark.parametrize(
    ("line", "said"),
    [
        (mcp_runs.destroy_line(["ag2"], ""), "aw destroy ag2"),
        (mcp_runs.destroy_line(["ag2", "ag3"], "attic"), "aw destroy ag2 ag3 --host attic"),
        (mcp_runs.setting_line("vm_cores", False, ""), "aw settings vm_cores --value <value>"),
        (mcp_runs.setting_line("vm_cores", False, "lab"), "aw settings vm_cores --host lab --value <value>"),
        (mcp_runs.setting_line("vm_cores", True, "lab"), "aw settings vm_cores --reset --host lab"),
        (mcp_runs.release_line("pi"), "aw release pi"),
    ],
    ids=[
        "destroy, one host",
        "destroy, a host",
        "settings_set, none given",
        "settings_set, given",
        "a reset",
        "release",
    ],
)
def test_a_gated_tool_s_line_for_a_terminal_names_a_host_only_where_one_was_given_or_placed(line, said) -> None:
    """X66's fault 2: destroy's refusal ended aw destroy ag2 --host= where no host was given, which a person would not
    type; settings_set's line repeats the host the call gave, and a reset's says --reset, as the call asked."""
    assert _said(line) == said


# Carried from test_mcp_confirm.py (K14): a code a person reads off a dialog and types holds no 0, 1, I, L or O.
def test_the_code_changes_with_what_is_asked_and_reads_unambiguously() -> None:
    first, second = confirm.code("destroy", "alpha"), confirm.code("destroy", "beta")
    assert first != second and first == confirm.code("destroy", "alpha")
    assert len(first) == 4 and not set(first) & set("01IOL") and set(first) <= set(confirm.ALPHABET)
    assert not set(confirm.ALPHABET) & set("01IOL")
