"""aw's command line read against the one table, and the launcher at the checkout's top that starts it
(lib/claude_vm/cli/, lib/claude_vm/schema/check.py, aw; docs/architecture/engine/3-cli.md §16.3).

Every option of every verb parses as --long value and as --long=value, --set given twice and -v counted; a prefix of an
option is an option the verb has not got; a value outside its pattern, one with a newline after it and an option the
verb has not got are refused before the dispatch, in one sentence of the project's that says no value back, and never
with argparse's own text: no refusal has a usage block. A verb no card has built is refused naming that card, and just
<verb> only where today's justfile has the recipe. --detach is on exactly the verbs whose run is a job. No names means
the default VM or every VM as the reference says, with no fleet file read. An exported RUN_LOCK or ATTENDED changes
nothing, in run_words and in the program; --attended=1 before the verb does, and no word makes a run take no lock. A
Python that is no
virtualenv's is refused for every verb, naming PYTHON. A refusal imports no Ansible and no module of the engine.

The launcher, run as a person runs it, through the kit: through a link in another folder, through a relative link in a
folder that is itself a link, and from inside another checkout it runs its own checkout's tools/aw; the Python is the
one the checkout's folder picks, never the working folder's - not a version manager's choice there, not another
project's virtualenv, not a module planted there - and, of every kind of Python, the one tools/env-run --which names,
asked only where the launcher cannot tell it; with no environment yet it makes the checkout's own, with the
stand-in uv given today's just install's words, once, puts the git hook in place and then runs the program; aw install
--lock is uv lock alone, handed the Python the launcher chose (by its path) or uv's own and its environment, with uv's
variables that name a Python taken out, and with the real uv starts no virtualenv's Python on PATH, as the project's
.venv or as UV_PROJECT_ENVIRONMENT from another repository or a start gone before it, refused where neither is there,
in the floor's sentence below 3.13 and in the find's own words where it fails otherwise; core.hooksPath set,
no hook; --install-env only from a job; a virtualenv of the person's own is
never installed into unasked; a Python that cannot be run, no uv and a uv that made no Python are its own sentences;
every line it says that names a path or the program is said through printf as it is, from folders a shell would split
or whose names hold a backslash, and the program as the printer quotes a word, a path typed that starts with = among
them; and its Python version is the justfile's.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from aw_kit import LAUNCHER, environment, imports_of, on_path, run_aw, run_launcher
from harness import GIT_ENV, REPO, _lines

from claude_vm.cli import before, dispatch, habits, parse
from claude_vm.cli.main import main
from claude_vm.fleet import paths
from claude_vm.schema import check as checks
from claude_vm.schema import printer, rules
from claude_vm.schema.patterns import PATTERNS, full
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, VERBS, Verb

# A value a person may have typed where it does not belong: no sentence may say it back.
TYPED = "swordfish"
# A value no pattern takes: a control character in it.
BAD = f"{TYPED}\x07"
# One value each pattern takes, for an option or a verb's words that names it.
SAMPLES = {
    "vm_name": "alpha",
    "ip_prefix": "192.0.2.20/24",
    "age_recipient": "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p",
    "vm_names": "alpha,beta",
    "host_name": "lab2",
    "current_host": "lab2",
    "cores": "8",
    "memory": "16G",
    "disk": "64G",
    "repos": "app,lib",
    "roles": "claude_code",
    "stage": "configure",
    "sign_in": "github",
    "sections": "vms,work",
    "project": "app",
    "session": "0a608ad8-1b2c-4d3e-8f90-123456789abc",
    "setting_name": "vm_cores",
    "job_id": "0123456789abcdef",
    "approval_id": "0123456789abcdef0123456789abcdef",
    "device_name": "computer3f9a0c1e",
    "editor": "zed",
    "verb": "deploy",
    "text": "two words",
    "path": "/srv/aw/key",
    "attended": "1",
    "address": "pve.example",
    "proxmox_id": "local-lvm",
    "token_user": "ansible@pve",
    "github_user": "octocat",
    "secret_file": "/srv/aw/secret",
    "on_off": "on",
    "fingerprint": ":".join(["AB"] * 32),
    "assignment": "vm_cores=4",
    "secret_name": "github_token",
    "ssh_fingerprint": "SHA256:" + "A" * 43,
    "release": "v3.0.0",
    "control_word": "unlock",
    "device_kind": "agent",
    "agent_approve": "every_change",
    "dependency_group": "mcp",
    "release_tree": ".",
    "fleet_id": "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b",
    "date": "2026-12-06",
    "account": "pi",
    "machine_address": "build.example.net",
}
# What a refusal never has: argparse's own usage block.
USAGE = "usage:"
# The modules a refusal never loads.
HEAVY = ("pydantic", "ansible", "yaml", "claude_vm.engine")


def _spelled(option) -> str:
    return checks.spelled(option)


def _options():
    """Every verb's options as the parser takes them, --detach among them, each with its verb."""
    return [(verb, option) for verb in VERBS.values() for option in checks.options_of(verb)]


def _refused(words: list[str]) -> str:
    with pytest.raises(parse.Refused) as refused:
        parse.read(words)
    return refused.value.sentence


def _said_nothing_typed(sentence: str) -> None:
    assert sentence.startswith("error: aw") and "\n" not in sentence, sentence
    assert TYPED not in sentence and USAGE not in sentence, sentence


# ---------------------------------------------------------------- the parser, in process ----


def test_every_pattern_has_a_sample_it_takes() -> None:
    assert set(SAMPLES) == set(PATTERNS)
    assert [name for name, value in SAMPLES.items() if not full(name, value)] == []


@pytest.mark.parametrize(("verb", "option"), _options(), ids=lambda item: getattr(item, "name", None) or _spelled(item))
def test_every_option_of_every_verb_parses_in_both_spellings(monkeypatch, verb: Verb, option) -> None:
    # The parser alone: an option given on its own may break a rule between options (--tags with no name, --value with
    # no setting), which tests/unit/test_aw_cli_rules.py holds.
    monkeypatch.setattr(rules, "run", lambda codes, values: None)
    spelling, field = _spelled(option), option.field
    if option.kind == "flag":
        assert parse.read([verb.name, spelling]).values == {field: True}
        return
    if option.kind == "counted":
        assert parse.read([verb.name, f"-{option.short * 3}"]).values == {field: 3}
        assert parse.read([verb.name, spelling, spelling]).values == {field: 2}
        return
    sample = SAMPLES[option.pattern]
    taken = [sample] if option.kind == "repeatable" else sample
    spellings = [spelling, f"-{option.short}"] if option.short else [spelling]
    for given in spellings:
        assert parse.read([verb.name, given, sample]).values == {field: taken}, given
    assert parse.read([verb.name, f"{spelling}={sample}"]).values == {field: taken}
    if option.kind == "repeatable":
        assert parse.read([verb.name, spelling, sample, f"{spelling}={sample}"]).values == {field: [sample, sample]}


def test_set_twice_and_v_counted_beside_the_words() -> None:
    reading = parse.read(["deploy", "alpha", "--set", "vm_cores=4", "-vvv", "beta", "--set=vm_memory_mb=4096"])
    assert reading.values == {"names": ["alpha", "beta"], "set": ["vm_cores=4", "vm_memory_mb=4096"], "verbosity": 3}


def test_the_words_of_the_done_line_reach_the_dispatch_as_given() -> None:
    reading = parse.read(["deploy", "--cores", "8", "alpha"])
    values, said = habits.names(VERBS["deploy"], reading.values)
    run, values = before.run_words(reading.before, values, {})
    assert (reading.verb, values, said, run) == ("deploy", {"cores": "8", "names": ["alpha"]}, [], before.RunWords())


@pytest.mark.parametrize("verb", [verb for verb in VERBS.values() if any(option.long for option in verb.options)])
def test_a_prefix_of_an_option_is_an_option_the_verb_has_not_got(verb: Verb) -> None:
    longs = {option.long for option in checks.options_of(verb) if option.long}
    for long in sorted(longs):
        prefix = long[:-1]
        if prefix and prefix not in longs:
            sentence = _refused([verb.name, f"--{prefix}", "x"])
            assert sentence == checks.no_option(verb.name, f"--{prefix}"), sentence


@pytest.mark.parametrize(
    ("verb", "option"),
    [(verb, option) for verb, option in _options() if option.pattern is not None],
    ids=lambda item: getattr(item, "name", None) or _spelled(item),
)
def test_a_value_outside_its_pattern_or_with_a_newline_after_it_is_refused_unsaid(verb: Verb, option) -> None:
    spelling = _spelled(option)
    for value in (BAD, SAMPLES[option.pattern] + "\n" + TYPED, SAMPLES[option.pattern] + "\n"):
        sentence = _refused([verb.name, f"{spelling}={value}"])
        _said_nothing_typed(sentence)
        # The option's help, and what its value may be in words, which the person reads in aw help too (H25), never
        # the pattern itself (the owner's ruling, review/code/OWNER-9.md 2).
        assert spelling in sentence and said(option.help or "") in sentence, sentence
        assert sentence.endswith(f" {checks.form_of(option)}"), sentence
        assert PATTERNS[option.pattern].text not in sentence and "[pattern: " not in sentence, sentence


@pytest.mark.parametrize("verb", [verb for verb in VERBS.values() if verb.words and verb.words.pattern])
def test_a_word_outside_its_pattern_is_refused_unsaid(verb: Verb) -> None:
    for word in (BAD, SAMPLES[verb.words.pattern] + "\n"):
        sentence = _refused([verb.name, word])
        _said_nothing_typed(sentence)
        if verb.words.pattern == checks.JOB_ID:
            # Experiment 63's W7: a job's ID is refused in its own words, its form and aw logs (check.py's NO_JOB).
            assert sentence == checks.word_not_held(verb.name, verb.words) != said(verb.words.help), sentence
            continue
        assert said(verb.words.help) in sentence, sentence
        assert sentence.endswith(f" {checks.form_of(verb.words)}"), sentence
        assert PATTERNS[verb.words.pattern].text not in sentence and "[pattern: " not in sentence, sentence


@pytest.mark.parametrize("verb", [verb for verb in VERBS.values() if verb.words and verb.words.refused])
def test_any_word_of_a_verb_that_refuses_every_one_is_refused_by_its_own_rule_in_one_sentence(verb: Verb) -> None:
    # init's and mcp's words have no pattern, so a control character is refused as any word is, by the verb's own rule,
    # never in the check's sentence of a word outside its pattern (review/code/H24.md 1, H30.md 3).
    assert verb.words is not None and verb.words.pattern is None
    sentences = {_refused([verb.name, word]) for word in (TYPED, BAD, "a\x01b", f"<{verb.words.name}>")}
    assert sentences == {checks.check(verb.name, {verb.words.field: TYPED})}, sentences
    _said_nothing_typed(sentences.pop())


@pytest.mark.parametrize(
    "words",
    [
        ["deploy", f"--bogus={TYPED}"],
        ["deploy", "-x", TYPED],
        ["status", "--detach"],
        ["deploy", "--cores"],
        ["deploy", f"--check={TYPED}"],
        ["deploy", f"-v={TYPED}"],
        ["deploy", "--cores", "8", f"--cores={TYPED}"],
        ["deploy", "--check", "--check"],
        # A second name where one is taken, which no rule of today's says back (code's and help's do: H5's rules).
        ["logs", "0123456789abcdef", "fedcba9876543210"],
        ["init", TYPED],
        ["install", TYPED],
        ["control", TYPED],
        ["control", "--address", TYPED],
        [TYPED],
        ["--bogus", "deploy"],
        [f"--attended={TYPED}", "deploy"],
        ["--attended"],
        [f"--detached-run={TYPED}", "deploy"],
        ["--no-lock", "deploy"],
        # A value with a bell in it, a second ID after logs', the program's option before status, cancel's job.
        ["deploy", "--cores", BAD],
        ["deploy", BAD],
        ["logs", "0123456789abcdef", TYPED],
        [f"--attended={TYPED}", "status"],
        ["cancel", BAD],
    ],
)
def test_a_refusal_is_one_sentence_of_the_project_s_that_says_nothing_typed(words: list[str]) -> None:
    try:
        reading = parse.read(words)
        habits.names(VERBS[reading.verb], reading.values)
    except parse.Refused as refused:
        _said_nothing_typed(refused.sentence)
    else:
        pytest.fail(f"{words} was not refused")


def test_each_refusal_says_what_was_wrong() -> None:
    assert _refused(["deploy", "--bogus=x"]) == checks.no_option("deploy", "--bogus")
    assert _refused(["deploy", f"--{TYPED}"]) == checks.no_option("deploy", f"--{TYPED}")
    assert _refused(["deploy", "--Bogus"]) == checks.no_option("deploy", None)
    assert _refused([TYPED]) == checks.no_such_command()
    assert _refused(["install", "x"]) == checks.only_options("install")
    # init's word, and help's second, are refused by today's rules, in today's sentences (H5's, schema/rules.py).
    assert _refused(["init", "x"]) == rules.RULES["init.1"].check({"extra": "x"})
    assert _refused(["logs", "0123456789abcdef", "fedcba9876543210"]) == checks.one_word("logs", VERBS["logs"].words)
    assert "takes --cores once" in _refused(["deploy", "--cores=8", "--cores=9"])
    assert "--check takes no value" in _refused(["deploy", "--check=yes"])
    assert "--cores takes a value: --cores <cores>, or --cores=<cores>" in _refused(["deploy", "--cores"])
    assert checks.no_option("", "--bogus").endswith("has no --bogus option before its command (aw help lists them)")


def test_control_is_the_add_on_s_verb_its_word_and_kinds_held_to_their_patterns(capsys) -> None:
    # The owner's answer 3 of 2026-11-20: control is the add-on's, its row added by L22 with its four words and L18's
    # making of the control VM; with nothing given at a computer it is refused in one line before anything is asked.
    assert checks.check("control", {"word": "unlock"}) is None
    assert checks.check("control", {"add_device": "agent"}) is None
    assert checks.check("control", {"word": "sync"}) is None
    for values in ({"word": "rsync"}, {"add_device": "tablet"}, {"update": "main"}):
        assert checks.check("control", values) not in (None, checks.no_such_command()), values
    assert main([str(REPO / "tools" / "aw"), "control"]) == EXITS["refused"]
    said = capsys.readouterr()
    assert (said.out, said.err.startswith("error: "), said.err.count("\n")) == ("", True, 1)


def test_a_word_that_starts_with_a_dash_is_given_with_equals() -> None:
    assert parse.read(["settings", "vm_cores", "--value=-1"]).values == {"name": "vm_cores", "value": "-1"}
    assert "--value takes a value" in _refused(["settings", "vm_cores", "--value", "-1x"])


@pytest.mark.parametrize(
    ("value", "taken"),
    [("-1", True), ("-.5", True), ("-1.5", True), ("-1x", False), ("-1e5", False), ("-1_000", False), ("-1\n", False)],
)
def test_a_negative_number_is_one_rule_on_every_python(value: str, taken: bool) -> None:
    # Python 3.14's argparse takes any word that starts with - and a digit for a negative number, and so for an option's
    # value, where 3.13 took only -<digits> and -[<digits>].<digits>: aw reads by 3.13's on both, and any other value
    # that starts with - is given with =.
    words = ["settings", "vm_cores", "--value", value]
    if taken:
        assert parse.read(words).values == {"name": "vm_cores", "value": value}
    else:
        assert "--value takes a value" in _refused(words)


def test_argparse_s_two_exceptions_are_taken_and_each_then_meets_its_pattern() -> None:
    # A word with a space in it, and a lone -, start with - and are taken all the same, as a value or a word, on every
    # Python (argparse's own rule where a word is parsed): each then meets its pattern, as any value does.
    for value in ("-1 x", "-"):
        assert parse.read(["settings", "vm_cores", "--value", value]).values == {"name": "vm_cores", "value": value}
    for word in ("-x y", "-"):
        assert _refused(["destroy", word]).startswith("error: aw destroy takes no such name: "), word


@pytest.mark.parametrize(
    ("words", "verb"),
    [
        (["deploy", "--", "--check"], "deploy"),
        (["deploy", "--", "--cores", "9"], "deploy"),
        (["deploy", "--cores", "8", "--", "--cores", "9"], "deploy"),
        (["deploy", "--", "-alpha"], "deploy"),
        (["deploy", "alpha", "--"], "deploy"),
        (["settings", "vm_cores", "--value", "--"], "settings"),
        (["--", "deploy"], ""),
        (["--attended", "--", "status"], ""),
        (["--"], ""),
    ],
)
def test_an_end_of_options_is_refused_before_argparse_reads_it(monkeypatch, words: list[str], verb: str) -> None:
    # argparse's intermixed parse would take -- and drop it, and read the words after it as options all the same
    # (deploy -- --check was a dry run): no verb takes a word that starts with -, so -- is refused wherever it stands,
    # and the sentence says how a value that starts with - is given.
    read = parse.argparse.ArgumentParser.parse_known_intermixed_args

    def watched(self, args=None, namespace=None):
        assert "--" not in (args or []), "argparse was given --"
        return read(self, args, namespace)

    monkeypatch.setattr(parse.argparse.ArgumentParser, "parse_known_intermixed_args", watched)
    sentence = _refused(words)
    assert sentence == parse.no_end_of_options(verb)
    assert "--option=value" in sentence
    _said_nothing_typed(sentence)


def test_a_value_of_two_dashes_is_given_with_equals() -> None:
    assert parse.read(["settings", "vm_cores", "--value=--"]).values == {"name": "vm_cores", "value": "--"}
    assert _refused(["bogus", "--"]) == checks.no_such_command()


def test_no_verb_is_help() -> None:
    assert parse.read([]).verb == parse.read(["--attended=1"]).verb == "help"


def test_detach_is_on_exactly_the_verbs_whose_run_is_a_job(monkeypatch) -> None:
    # The parser alone: code with no VM breaks a rule between options (code.1).
    monkeypatch.setattr(rules, "run", lambda codes, values: None)
    for verb in VERBS.values():
        if verb.changes and verb.detach:
            assert parse.read([verb.name, "--detach"]).values == {"detach": True}, verb.name
        else:
            assert _refused([verb.name, "--detach"]) == checks.no_option(verb.name, "--detach")


def test_the_check_takes_json_with_exact_types_and_coerces_nothing() -> None:
    given = {"cores": "8", "names": ["alpha"], "start": True, "set": ["vm_cores=4"], "verbosity": 2, "detach": True}
    assert checks.check("deploy", given) is None
    verb = "deploy"
    assert checks.check(verb, {"cores": 8}) == f"error: aw {verb} --cores takes a string"
    assert checks.check("deploy", {"check": "true"}) is not None
    assert checks.check("deploy", {"verbosity": True}) is not None
    assert checks.check("deploy", {"names": "alpha"}) is not None
    assert checks.check("deploy", {"detach": True}) is None and checks.check("status", {"detach": True}) is not None
    assert checks.check("deploy", {"cores": None}) is None
    assert checks.check("deploy", {"no_such": "x"}) == checks.no_option("deploy", "no_such")
    assert checks.check(TYPED, {}) == checks.no_such_command()
    assert checks.check_before({"attended": "1", "detached_run": True}) is None
    assert checks.check_before({"no_lock": True}) is not None
    assert checks.check_before({"attended": "2"}) is not None


# ---------------------------------------------------------------- the habits ----


def test_a_name_s_underscore_is_taken_as_a_hyphen_and_said_and_commas_split_names() -> None:
    reading = parse.read(["deploy", "alpha_b,gamma", "beta"])
    values, said = habits.names(VERBS["deploy"], reading.values)
    assert values == {"names": ["alpha-b", "gamma", "beta"]}
    assert said == [habits.HYPHENATED.format(name="alpha_b", changed="alpha-b")]
    assert said[0].startswith("warning: Proxmox does not allow underscores in VM names, so alpha_b was changed to")
    values, said = habits.names(VERBS["code"], parse.read(["code", "my_vm"]).values)
    assert (values, len(said)) == ({"name": "my-vm"}, 1)


@pytest.mark.parametrize(
    ("words", "default_vm"),
    [
        (["deploy"], True),
        (["deploy", "--only", "provision"], True),
        (["deploy", "--only", "configure"], False),
        (["deploy", "--only", "ssh-config"], False),
        (["deploy", "--only", "template"], False),
        (["deploy", "--check"], False),
        (["destroy"], True),
        (["login"], False),
        (["status"], False),
    ],
)
def test_no_names_means_the_default_vm_or_every_vm_as_the_reference_says(monkeypatch, words, default_vm) -> None:
    # Read from no file of the fleet: the default VM's name is the handler's to read, never the parser's.
    def no_fleet(*args, **kwargs):
        raise AssertionError("the parser read the fleet's files")

    monkeypatch.setattr(paths, "home", no_fleet)
    monkeypatch.setattr(paths, "_pointer", no_fleet)
    values, _ = habits.names(VERBS[words[0]], parse.read(words).values)
    assert values["default_vm"] is default_vm
    if "template" in words:
        # The template takes no names: a rule between options says so (deploy.9).
        with pytest.raises(parse.Refused):
            parse.read([*words, "alpha"])
        return
    assert "default_vm" not in habits.names(VERBS[words[0]], parse.read([*words, "alpha"]).values)[0]


def test_a_verb_that_takes_one_name_is_given_no_default() -> None:
    assert habits.names(VERBS["code"], {})[0] == {}
    assert habits.names(VERBS["status"], {"only": "vms"})[0] == {"only": "vms", "default_vm": False}


# ---------------------------------------------------------------- the run's own words ----


def test_an_exported_run_lock_or_attended_changes_nothing_and_the_words_before_the_verb_do() -> None:
    environ = {"RUN_LOCK": "", "ATTENDED": "1", "LOG_DIR": "/srv/logs", "LOG_RETENTION_DAYS": "3"}
    run, values = before.run_words(parse.read(["deploy", "alpha"]).before, {"names": ["alpha"]}, environ)
    assert (run.attended, run.log_dir, run.log_retention_days) == (False, "/srv/logs", "3")
    reading = parse.read(["--attended=1", "--detached-run", "deploy", "--detach", "-vv", "--set=a=1"])
    run, values = before.run_words(reading.before, reading.values, {})
    assert run == before.RunWords(verbosity=2, set=("a=1",), detach=True, attended=True, detached_run=True)
    assert values == {}
    assert before.run_words(parse.read(["--attended", "0", "status"]).before, {}, {})[0].attended is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        run.attended = False  # type: ignore[misc]
    # No word, and no field of the run's own, makes a run take no lock.
    assert "no_lock" not in {field.name for field in dataclasses.fields(before.RunWords)}


def test_an_exported_run_lock_or_attended_changes_nothing_in_the_program_either(monkeypatch) -> None:
    # Held where it can break, in main, after run_words: the dispatch is a recorder of the run's own words it gets.
    received: list[before.RunWords] = []

    def recorder(program_root, verb, run, values) -> int:
        received.append(run)
        return EXITS["done"]

    monkeypatch.setattr(dispatch, "dispatch", recorder)
    for name in before.ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ATTENDED", "1")
    monkeypatch.setenv("RUN_LOCK", "")
    assert main([str(REPO / "tools" / "aw"), "status"]) == EXITS["done"]
    assert main([str(REPO / "tools" / "aw"), "--attended=1", "status"]) == EXITS["done"]
    assert received == [before.RunWords(), before.RunWords(attended=True)]


# ---------------------------------------------------------------- the dispatch ----


def _with_handler(name: str) -> Verb:
    return dataclasses.replace(VERBS[name], handler="engine.test:run")


def _unbuilt(name: str) -> Verb:
    """name's row with no handler: a verb no card has built, as login was until G12 (review 127)."""
    return dataclasses.replace(VERBS[name], handler=None)


UNBUILT = [verb for verb in VERBS.values() if verb.handler is None] or [_unbuilt("login")]


@pytest.mark.parametrize("verb", UNBUILT, ids=lambda verb: verb.name)
def test_a_verb_no_card_has_built_names_its_card_and_no_just(monkeypatch, verb) -> None:
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    with pytest.raises(parse.Refused) as refused:
        dispatch.dispatch(REPO, verb, before.RunWords(), {})
    sentence = refused.value.sentence
    assert sentence == dispatch.not_built(verb) and sentence.endswith(f"(card {verb.card} builds it)")
    assert "just" not in sentence, sentence


def test_a_changing_verb_with_no_fleet_names_aw_init_and_says_which_fleet_it_drives(monkeypatch, home, capsys) -> None:
    called = []
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: called.append((run, values)) or 3)
    run = before.RunWords(verbosity=1)
    with pytest.raises(parse.Refused) as refused:
        dispatch.dispatch(REPO, _with_handler("deploy"), run, {"names": ["alpha"]})
    assert refused.value.sentence == f"error: {paths.fleet_dir(paths.home(REPO))} missing. Run: aw init"
    assert called == []
    # init and install come before any fleet.
    for name in ("init", "install"):
        assert dispatch.dispatch(REPO, _with_handler(name), run, {}) == 3
    paths.fleet_dir(paths.home(REPO)).mkdir(parents=True)
    assert dispatch.dispatch(REPO, _with_handler("deploy"), run, {"names": ["alpha"]}) == 3
    assert called[-1] == (run, {"names": ["alpha"]})
    said = capsys.readouterr().err.splitlines()
    assert said[-1] == f"aw drives the fleet in {home}, which {paths.VARIABLE} names", said
    # A verb whose run is no job is handed on without a look at the fleet; a handler's None is done.
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: None)
    shutil.rmtree(paths.fleet_dir(paths.home(REPO)))
    assert dispatch.dispatch(REPO, _with_handler("status"), run, {}) == EXITS["done"]
    assert capsys.readouterr().err == ""


EMPTY_GIVEN = {
    ("init", "export"): "error: aw init --export <file> takes a value, and an empty one names nothing: nothing is run",
    ("init", "import_"): "error: aw init --import <file> takes a value, and an empty one names nothing: nothing is run",
    ("init", "rekey"): "error: aw init --rekey <names> takes a value, and an empty one names nothing: nothing is run",
}


@pytest.mark.parametrize(("name", "field"), list(dispatch.BY_OPTION))
def test_an_option_by_option_names_given_at_all_takes_its_handler_and_given_empty_runs_none(
    monkeypatch, home, name: str, field: str
) -> None:
    assert set(EMPTY_GIVEN) == set(dispatch.BY_OPTION)
    called = []
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: called.append(handler) or 0)
    verb, run = VERBS[name], before.RunWords()
    with pytest.raises(parse.Refused) as refused:
        dispatch.dispatch(REPO, verb, run, {field: ""})
    assert (refused.value.sentence, called) == (EMPTY_GIVEN[name, field], [])
    for value, handler in (("x", dispatch.BY_OPTION[name, field]), (None, verb.handler)):
        assert dispatch.dispatch(REPO, verb, run, {field: value}) == 0
        assert called.pop() == handler


def test_a_fleet_a_client_yml_points_at_is_said_and_the_default_is_not(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: 0)
    checkout, elsewhere = tmp_path / "checkout", tmp_path / "elsewhere"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    (checkout / ".aw" / "fleet").mkdir(parents=True)
    (elsewhere / "fleet").mkdir(parents=True)
    environ = {"HOME": str(tmp_path / "person")}
    said: list[str] = []

    class Err:
        def write(self, text: str) -> None:
            said.append(text)

    assert dispatch.dispatch(checkout, _with_handler("login"), before.RunWords(), {}, environ=environ, err=Err()) == 0
    assert "".join(said) == ""
    (checkout / ".aw" / "client.yml").write_text(f"fleet_home: {elsewhere}\n")
    assert dispatch.dispatch(checkout, _with_handler("login"), before.RunWords(), {}, environ=environ, err=Err()) == 0
    client = checkout / ".aw" / "client.yml"
    assert "".join(said) == f"aw drives the fleet in {elsewhere}, which fleet_home in {client} names\n"


# The runs of the verbs that are no job, each with whether it writes the fleet's files (words.py's writes).
WRITES_OR_READS = [
    ("settings", {"name": "vm_cores", "value": "6"}, True),
    ("settings", {"name": "vm_cores", "value": ""}, True),
    ("settings", {"name": "vm_cores", "reset": True}, True),
    ("settings", {"name": "edit"}, True),
    ("settings", {"name": "edit", "host": "lab"}, True),
    ("settings", {"name": "vm_cores", "json": True}, False),
    ("settings", {"all": True}, False),
    ("settings", {}, False),
    ("vault", {"name": "github_token"}, True),
    ("vault", {"name": "github_token", "file": "secret"}, True),
    ("vault", {"name": "token", "host": "lab", "remove": True}, True),
    ("vault", {}, True),
    ("vault", {"rotate": True}, True),
    ("vault", {"list": True}, False),
    ("vault", {"list": True, "host": "lab"}, False),
    ("host", {"name": "lab"}, True),
    ("host", {"name": "lab", "remove": True}, True),
    ("host", {}, False),
    ("host", {"json": True}, False),
    ("status", {}, False),
    ("logs", {}, False),
    ("cancel", {"job": "0123456789abcdef"}, True),
    ("cancel", {}, True),
]


@pytest.mark.parametrize(("name", "values", "writing"), WRITES_OR_READS, ids=lambda each: str(each))
def test_a_write_of_a_verb_that_is_no_job_says_which_fleet_it_drives_once_and_a_read_none(
    monkeypatch, home, capsys, tmp_path, name, values, writing
) -> None:
    """X48 (F18, X3): settings --value under fleet_home rewrote another home's settings.yml with no word of which.
    Under AGENT_WAREHOUSE_HOME and under a pointer a write says the line, once, before its handler; a read says none;
    and in the checkout's own fleet neither does, nor is any refused for a fleet with no files."""
    assert not VERBS[name].changes and dispatch.writes(name, values) is writing
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    order: list[str] = []
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **given: order.append("handler") or 0)
    said: list[str] = []

    class Err:
        def write(self, text: str) -> None:
            said.append(text)
            order.extend(["said"] if text.endswith("\n") else [])

    # Under the variable, the kit's home, whose fleet has no files yet.
    assert dispatch.dispatch(REPO, _with_handler(name), before.RunWords(), values, err=Err()) == 0
    drives = f"aw drives the fleet in {paths.home(REPO).root}, which {paths.VARIABLE} names\n"
    assert ("".join(said), order) == ((drives, ["said", "handler"]) if writing else ("", ["handler"]))
    # Under a pointer, and in the checkout's own fleet.
    checkout, elsewhere = tmp_path / "checkout", tmp_path / "elsewhere"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    (checkout / ".aw" / "fleet").mkdir(parents=True)
    (elsewhere / "fleet").mkdir(parents=True)
    environ = {"HOME": str(tmp_path / "person")}
    said.clear()
    assert dispatch.dispatch(checkout, _with_handler(name), before.RunWords(), values, environ=environ, err=Err()) == 0
    assert said == []
    client = checkout / ".aw" / "client.yml"
    client.write_text(f"fleet_home: {elsewhere}\n")
    assert dispatch.dispatch(checkout, _with_handler(name), before.RunWords(), values, environ=environ, err=Err()) == 0
    drives = f"aw drives the fleet in {elsewhere}, which fleet_home in {client} names\n"
    assert "".join(said) == (drives if writing else "")
    assert capsys.readouterr().err == ""


def test_cancel_of_another_home_s_job_says_which_fleet_it_drives_before_its_handler(monkeypatch, tmp_path) -> None:
    """Review 213, finding 2: cancel records its stop in the job's record of the home a pointer or the variable named,
    and signals that home's run, so it says the line first, with a job named or none, as a write does."""
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    order: list[str] = []
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **given: order.append("handler") or 0)
    checkout, elsewhere = tmp_path / "checkout", tmp_path / "elsewhere"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    (checkout / ".aw").mkdir()
    (checkout / ".aw" / "client.yml").write_text(f"fleet_home: {elsewhere}\n")
    elsewhere.mkdir()
    client = checkout / ".aw" / "client.yml"
    for values in ({"job": "0123456789abcdef"}, {}):
        said: list[str] = []
        order.clear()

        class Err:
            def write(self, text: str, said: list[str] = said) -> None:
                said.append(text)
                order.extend(["said"] if text.endswith("\n") else [])

        environ = {"HOME": str(tmp_path / "person")}
        verb = _with_handler("cancel")
        assert dispatch.dispatch(checkout, verb, before.RunWords(), values, environ=environ, err=Err()) == 0
        assert "".join(said) == f"aw drives the fleet in {elsewhere}, which fleet_home in {client} names\n"
        assert order == ["said", "handler"]


@pytest.mark.parametrize("spelled", ["as it is", "with a slash", "through a link"])
def test_the_variable_naming_the_program_s_own_home_says_no_line_for_a_write_or_a_job(
    monkeypatch, tmp_path, spelled
) -> None:
    """Review 213, finding 1: the agents' server sets AGENT_WAREHOUSE_HOME to its registered home for every child, the
    checkout's own .aw in the common case, so a line keyed to the variable alone came back with every settings_set as a
    warning. The variable naming the program's own home, however spelled, is no other fleet: a write and a job say
    nothing; naming another folder, both say it."""
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **given: 0)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    (checkout / ".aw" / "fleet").mkdir(parents=True)
    (tmp_path / "link").symlink_to(checkout / ".aw")
    named = {
        "as it is": str(checkout / ".aw"),
        "with a slash": f"{checkout / '.aw'}/",
        "through a link": str(tmp_path / "link"),
    }
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "fleet").mkdir(parents=True)
    runs = (("settings", {"name": "vm_cores", "value": "6"}), ("deploy", {"names": ["alpha"]}))
    for folder, line in ((named[spelled], False), (str(elsewhere), True)):
        environ = {"HOME": str(tmp_path / "person"), paths.VARIABLE: folder}
        for name, values in runs:
            said: list[str] = []

            class Err:
                def write(self, text: str, said: list[str] = said) -> None:
                    said.append(text)

            verb = _with_handler(name)
            assert dispatch.dispatch(checkout, verb, before.RunWords(), values, environ=environ, err=Err()) == 0
            drives = f"aw drives the fleet in {elsewhere}, which {paths.VARIABLE} names\n"
            assert "".join(said) == (drives if line else ""), (name, folder)


@pytest.mark.parametrize(("name", "values", "writing"), [case for case in WRITES_OR_READS if case[0] != "status"])
def test_writes_is_what_the_handler_of_settings_vault_and_host_does_with_the_values(
    monkeypatch, name, values, writing
) -> None:
    """words.py's writes restates the branches of three handlers, so each case is held to the branch its handler takes:
    settings's write, reset or edit against show; vault's every branch but the list, rotate being D13's; host's lock,
    the fleet's for its one write. cancel writes always: it records its stop in the job's record (review 213)."""
    from claude_vm.fleet import settings_verb, vault_verb
    from claude_vm.runs import lock_sets

    taken: list[str] = []
    if name == "settings":
        for branch in ("write", "reset", "edit", "show"):
            monkeypatch.setattr(settings_verb, branch, lambda run, *, _branch=branch, **given: taken.append(_branch))
        settings_verb.settings(before.RunWords(), **values)
        assert (taken[0] != "show") is writing, taken
    elif name == "vault":
        monkeypatch.setattr(vault_verb, "swept", lambda: None)
        monkeypatch.setattr(vault_verb, "open_vault", lambda host: None)
        for branch in ("listing", "edit", "removal", "put"):
            monkeypatch.setattr(vault_verb, branch, lambda *given, _branch=branch: taken.append(_branch) or 0)
        vault_verb.vault(before.RunWords(), **values)
        assert (taken != ["listing"]) is writing, taken
    elif name == "host":
        assert (lock_sets.locks_for("host", values) == lock_sets.FLEET) is writing
    else:
        assert writing is (name == "cancel") and name not in ("settings", "vault", "host")


def test_a_checkout_s_aw_linked_to_the_installed_home_stops_every_changing_verb_and_fleet_home_is_said(
    monkeypatch, tmp_path
) -> None:
    """X48 (X6): a changing run of a checkout whose .aw is a link to the installed program's home put its job and lock
    in that program's state folder, unsaid. Every changing verb is refused before its handler, in paths.home's
    sentence; fleet_home naming that home reaches it, said (tests/unit/test_aw_fleet_paths.py holds the rest)."""
    called: list[dict] = []
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: called.append(values) or 0)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    config = tmp_path / "person" / ".config" / "agent-warehouse"
    (config / "fleet").mkdir(parents=True)
    environ = {"HOME": str(tmp_path / "person")}
    said: list[str] = []

    class Err:
        def write(self, text: str) -> None:
            said.append(text)

    (checkout / ".aw").symlink_to(config)
    client = checkout / ".aw" / "client.yml"
    changing = [verb for verb in VERBS.values() if verb.changes]
    assert {"deploy", "destroy", "init", "install"} <= {verb.name for verb in changing}
    for verb in changing:
        with pytest.raises(parse.Refused) as refused:
            dispatch.dispatch(checkout, _with_handler(verb.name), before.RunWords(), {}, environ=environ, err=Err())
        assert refused.value.sentence == (
            f"error: {checkout / '.aw'} is a link to {config}, the installed program's home: a checkout's .aw reaches"
            " no other home through a link, so take it out; to drive that fleet from this checkout, write fleet_home:"
            f" {config} in {client}"
        )
    assert (called, said) == ([], [])
    assert sorted(path.name for path in (tmp_path / "person").rglob("*")) == [".config", "agent-warehouse", "fleet"]
    (checkout / ".aw").unlink()
    (checkout / ".aw").mkdir()
    client.write_text(f"fleet_home: {config}\n")
    assert dispatch.dispatch(checkout, _with_handler("deploy"), before.RunWords(), {}, environ=environ, err=Err()) == 0
    assert "".join(said) == f"aw drives the fleet in {config}, which fleet_home in {client} names\n"
    assert called == [{}]


def test_an_environment_without_the_packages_names_aw_install_but_for_install_and_help(monkeypatch, capsys) -> None:
    assert dispatch.lacking(("claude_vm", "no_such_module_of_aw")) == ["no_such_module_of_aw"]
    monkeypatch.setattr(dispatch, "lacking", lambda: ["ansible"])
    with pytest.raises(parse.Refused) as refused:
        dispatch.dispatch(REPO, VERBS["status"], before.RunWords(), {})
    assert refused.value.sentence.endswith("lacks ansible, which uv.lock pins: run aw install"), refused.value.sentence
    # help, built (H6), prints the table without them.
    assert dispatch.dispatch(REPO, VERBS["help"], before.RunWords(), {"command": "deploy"}) == EXITS["done"]
    assert capsys.readouterr().out.startswith("Usage: aw deploy [<name>...]\n")
    # install, which puts them there, reaches its handler (a recorder here: H18's runs the launcher).
    ran = []
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: ran.append(handler))
    assert dispatch.dispatch(REPO, VERBS["install"], before.RunWords(), {}) == EXITS["done"]
    assert ran == ["cli.install:install"]


def test_a_python_that_is_no_virtualenv_s_is_refused_for_every_verb_before_anything_else(monkeypatch) -> None:
    assert dispatch.in_a_virtualenv() is (sys.prefix != sys.base_prefix) is True
    monkeypatch.setattr(dispatch, "in_a_virtualenv", lambda: False)
    monkeypatch.setattr(dispatch, "lacking", lambda: pytest.fail("the environment's packages were asked about"))
    for verb in VERBS.values():
        with pytest.raises(parse.Refused) as refused:
            dispatch.dispatch(REPO, _with_handler(verb.name), before.RunWords(), {})
        sentence = refused.value.sentence
        assert sentence == dispatch.NO_VIRTUALENV.format(python=sys.executable), verb.name
    assert "PYTHON" in sentence and "aw install" not in sentence
    # A first install, install --from, runs on the standard library alone, on uv's own Python (card H47).
    ran = []
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda run, **values: ran.append((handler, values)))
    assert dispatch.dispatch(REPO, VERBS["install"], before.RunWords(), {"from_": "."}) == EXITS["done"]
    assert ran == [("cli.install:install", {"from_": "."})]


def test_main_exits_1_on_a_refusal_and_says_the_habit_first(monkeypatch, capsys) -> None:
    monkeypatch.setattr(dispatch, "lacking", lambda: [])
    monkeypatch.setitem(VERBS, "login", _unbuilt("login"))
    assert main([str(REPO / "tools" / "aw"), "login", "my_vm"]) == EXITS["refused"] == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err.splitlines() == [
        habits.HYPHENATED.format(name="my_vm", changed="my-vm"),
        dispatch.not_built(VERBS["login"]),
    ]


# ---------------------------------------------------------------- tools/aw and the launcher, as a person runs them ----


# The parser's refusal through main's one except, a name holding TYPED: a process layer that says the typed words fails
# it. Every spelling's sentence is held in-process by
# test: tests/unit/test_aw_cli_parse.py::test_a_refusal_is_one_sentence_of_the_project_s_that_says_nothing_typed
# and deploy --core 8's through the launcher by test_the_done_lines_are_said_as_the_card_says.
def test_tools_aw_and_the_launcher_refuse_in_one_line_that_says_nothing_typed(home) -> None:
    words = ("login", BAD)
    launched = run_launcher(*words, home=home, cwd=home, first_on_path=(on_path(home),))
    for ran in (run_aw(*words, home=home), launched):
        assert (ran.returncode, ran.stdout) == (1, ""), ran
        [line] = ran.stderr.splitlines()
        _said_nothing_typed(line)


def test_the_done_lines_are_said_as_the_card_says(home) -> None:
    # aw on PATH is the launcher, so its sentences name aw, as in this process. Every verb is built since G12, so the
    # not-built line is a stand-in row's, said in this process.
    path = (on_path(home),)
    unbuilt = _unbuilt("login")
    sentence = dispatch.not_built(unbuilt)
    assert sentence.startswith(f"error: aw login is not built yet (card {unbuilt.card} builds it)"), sentence
    core = run_launcher("deploy", "--core", "8", home=home, cwd=REPO, first_on_path=path)
    assert (core.returncode, core.stderr) == (1, checks.no_option("deploy", "--core") + "\n")


@pytest.mark.parametrize("words", [("deploy", "--core", "8"), ("login", "alpha"), (TYPED,), ("deploy", BAD)])
def test_a_refusal_imports_no_ansible_and_no_module_of_the_engine(home, words) -> None:
    loaded = imports_of(*words, home=home)
    assert "claude_vm.cli.parse" in loaded
    assert [name for name in loaded if name.split(".")[0] in HEAVY[:3] or name.startswith(HEAVY[3])] == []


# ---------------------------------------------------------------- the launcher, in checkouts a test makes ----

# A tools/aw that says which checkout it is, with what it was given and how.
PROGRAM = """#!/usr/bin/env python3
import json
import sys

print(json.dumps({{"checkout": {name!r}, "argv": sys.argv, "isolated": sys.flags.isolated, "prefix": sys.prefix}}))
"""
# A python3 first on PATH that is no virtualenv's: tools/env-run then names the checkout's own environment.
NO_VIRTUALENV = "#!/bin/sh\nexit 1\n"
JOB = "0123456789abcdef"
# git that reads no config of the developer's.
NO_GIT_CONFIG = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _git(checkout: Path, *args: str) -> None:
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", *args], cwd=checkout, env=env, check=True, capture_output=True, timeout=60)


def _checkout(where: Path, name: str, *, program: str = "stand-in") -> Path:
    """A checkout a test makes: a git repository with the launcher and the tools it runs, copied, and a tools/aw that
    says which checkout it is - or, with program="real", this checkout's own tools/aw and lib/."""
    checkout = where / name
    (checkout / "tools").mkdir(parents=True)
    _git(checkout, "init", "--quiet")
    shutil.copy2(LAUNCHER, checkout / "aw")
    for tool in ("env-run", "check", "git-hook", "stale_scripts.py", "bytecode.py"):
        shutil.copy2(REPO / "tools" / tool, checkout / "tools" / tool)
    shutil.copy2(REPO / "uv.lock", checkout / "uv.lock")
    (checkout / "justfile").write_text("# a justfile above, which aw never runs\n")
    if program == "real":
        shutil.copy2(REPO / "tools" / "aw", checkout / "tools" / "aw")
        (checkout / "lib").symlink_to(REPO / "lib")
    else:
        (checkout / "tools" / "aw").write_text(PROGRAM.format(name=name))
    return checkout


def _uv(where: Path) -> Path:
    """A uv that records each run - its words, the two variables it is given, where it ran, and the three that name or
    start a Python - and, for a sync into a folder under the test's home (the checkout's own environment), makes the
    environment's python: a wrapper of the suite's own Python. It never writes outside the test's home."""
    uv = where / "uv-bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text(
        "#!/bin/sh\n"
        f'{{ for word in "$@"; do printf "%s\\n" "$word"; done; echo --end--; }} >> "{where}/uv.args"\n'
        f'echo "UV_PROJECT_ENVIRONMENT=${{UV_PROJECT_ENVIRONMENT:-}}" >> "{where}/uv.env"\n'
        f'echo "UV_PYTHON_DOWNLOADS=${{UV_PYTHON_DOWNLOADS:-}}" >> "{where}/uv.env"\n'
        f'echo "PWD=$(pwd -P)" >> "{where}/uv.env"\n'
        'echo "UV_PYTHON=${UV_PYTHON-unset} UV_INTERNAL__PARENT_INTERPRETER=${UV_INTERNAL__PARENT_INTERPRETER-unset}"'
        ' "CONDA_PREFIX=${CONDA_PREFIX-unset}"'
        f' >> "{where}/uv.env"\n'
        'if [ "$1" = sync ]; then\n'
        "  case ${UV_PROJECT_ENVIRONMENT:-} in\n"
        '  "$HOME"/*)\n'
        '    mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'    printf \'#!/bin/sh\\nexec "%s" "$@"\\n\' "{sys.executable}" > "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        '    chmod 755 "$UV_PROJECT_ENVIRONMENT/bin/python" ;;\n'
        "  esac\n"
        "fi\n"
    )
    uv.chmod(0o755)
    return uv


def _uv_env(where: Path) -> list[str]:
    """The two variables the first run of uv was given."""
    return _lines(where / "uv.env")[:2]


def _uv_envs(where: Path) -> list[list[str]]:
    """Each run's four lines: the two variables, where it ran, and the three that name or start a Python."""
    lines = _lines(where / "uv.env")
    return [lines[at : at + 4] for at in range(0, len(lines), 4)]


def _uv_runs(where: Path) -> list[list[str]]:
    record = where / "uv.args"
    text = record.read_text() if record.exists() else ""
    return [run.splitlines() for run in text.split("--end--\n")[:-1]]


def _managed(where: Path, **more: str) -> dict[str, object]:
    """What has a launcher run with no environment yet, as run_launcher's arguments: PYTHON unset and a python3 first
    on PATH that is no virtualenv's, the stand-in uv, and git that reads no config of the developer's."""
    bin_dir = where / "no-virtualenv"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "python3").write_text(NO_VIRTUALENV)
    (bin_dir / "python3").chmod(0o755)
    env = {"PYTHON": "", "UV": str(where / "uv-bin" / "uv"), **NO_GIT_CONFIG, **more}
    return {"env": env, "first_on_path": (bin_dir,)}


def _ran(result: subprocess.CompletedProcess[str]) -> dict:
    """What the stand-in tools/aw said it was given: its one line on standard output, which nothing else wrote to."""
    [line] = result.stdout.splitlines()
    return json.loads(line)


def test_the_launcher_runs_its_own_checkout_through_a_link_and_from_inside_another(home, tmp_path) -> None:
    own, other = _checkout(tmp_path, "own"), _checkout(tmp_path, "other")
    (other / "deep" / "er").mkdir(parents=True)
    elsewhere = tmp_path / "bin"
    elsewhere.mkdir()
    (elsewhere / "aw").symlink_to(os.path.relpath(own / "aw", elsewhere))
    (elsewhere / "via").symlink_to(elsewhere / "aw")
    for launcher in (elsewhere / "aw", elsewhere / "via", own / "aw"):
        result = run_launcher("status", "--json", home=home, launcher=launcher, cwd=other / "deep" / "er")
        assert result.returncode == 0, result.stderr
        said = _ran(result)
        assert said == {
            "checkout": "own",
            "argv": [str(own.resolve() / "tools" / "aw"), "status", "--json"],
            "isolated": 1,
            "prefix": sys.prefix,
        }, launcher
    # Run by a relative path from its own folder, as ./aw.
    assert _ran(run_launcher("help", home=home, launcher="./aw", cwd=own))["checkout"] == "own"


def test_through_a_relative_link_in_a_folder_that_is_a_link_the_target_s_checkout_runs(home, tmp_path) -> None:
    # a/linkdir is a/deep/sub, where aw is ../../own/aw: the kernel reads that as a/own/aw. Read as text,
    # a/linkdir/../.. is the test's own folder, where a decoy checkout stands at own/.
    target = _checkout(tmp_path / "a", "own")
    decoy = _checkout(tmp_path, "own")
    (decoy / "tools" / "aw").write_text(PROGRAM.format(name="decoy"))
    sub = tmp_path / "a" / "deep" / "sub"
    sub.mkdir(parents=True)
    (sub / "aw").symlink_to(Path("..") / ".." / "own" / "aw")
    (tmp_path / "a" / "linkdir").symlink_to(sub, target_is_directory=True)
    result = run_launcher("status", home=home, launcher=tmp_path / "a" / "linkdir" / "aw", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    said = _ran(result)
    assert (said["checkout"], said["argv"][0]) == ("own", str(target.resolve() / "tools" / "aw"))


def _virtualenv(where: Path) -> Path:
    """A virtualenv the test makes, with no packages: its python."""
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(where)], check=True, timeout=120)
    return where / "bin" / "python"


def _picks_by_folder(where: Path) -> Path:
    """A folder holding a python3 that a version manager picks by the folder it runs in, as pyenv's shim does: the
    Python a .python-version names, in that folder or the nearest above it up to where; else the suite's own Python's
    base, which is no virtualenv's."""
    base = Path(sys.base_prefix) / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    assert base.is_file(), base
    bin_dir = where / "picks-by-folder"
    bin_dir.mkdir()
    shim = bin_dir / "python3"
    shim.write_text(
        "#!/bin/sh\n"
        f"top='{where.resolve()}'\n"
        "dir=$(pwd -P)\n"
        "while :; do\n"
        '  if [ -f "$dir/.python-version" ]; then exec "$(cat "$dir/.python-version")" "$@"; fi\n'
        '  case $dir in "$top" | /) break ;; esac\n'
        '  dir=$(dirname "$dir")\n'
        "done\n"
        f'exec "{base}" "$@"\n'
    )
    shim.chmod(0o755)
    return bin_dir


@pytest.mark.parametrize(
    "how",
    [
        "python3 here is no virtualenv",
        "python3 here is another project's",
        "PYTHON a relative path",
        "PYTHON a version manager's shim",
    ],
)
def test_the_python_is_the_one_the_checkout_s_folder_picks_and_never_the_working_folder_s(home, tmp_path, how) -> None:
    # The checkout's folder picks its virtualenv, venv/; the project's folder the launcher is run from has one of its
    # own at the same relative path, which its version manager picks but in the first case. Neither is installed into.
    checkout = _checkout(tmp_path, "picked")
    ours = _virtualenv(checkout / "venv")
    project = tmp_path / "project"
    theirs = _virtualenv(project / "venv")
    _uv(tmp_path)
    env = {"PYTHON": "", "UV": str(tmp_path / "uv-bin" / "uv"), **NO_GIT_CONFIG}
    shims = _picks_by_folder(tmp_path)
    first_on_path: tuple[Path, ...] = (shims,)
    (checkout / ".python-version").write_text(f"{ours}\n")
    if how != "python3 here is no virtualenv":
        (project / ".python-version").write_text(f"{theirs}\n")
    if how == "PYTHON a relative path":
        env["PYTHON"], first_on_path = "venv/bin/python", ()
    elif how == "PYTHON a version manager's shim":
        env["PYTHON"], first_on_path = str(shims / "python3"), ()
    result = run_launcher(
        "status", home=home, launcher=checkout / "aw", cwd=project, env=env, first_on_path=first_on_path
    )
    assert result.returncode == 0, result.stderr
    assert Path(_ran(result)["prefix"]).resolve() == (checkout / "venv").resolve()
    assert (result.stderr, _uv_runs(tmp_path)) == ("", [])
    assert not (checkout / ".git" / "hooks" / "pre-commit").exists()


# A tools/aw that says the Python it runs on, and a tools/env-run that notes it was asked and is today's.
SAYS_PYTHON = "import sys\n\nprint(sys.executable)\n"
NOTED = '#!/bin/sh\necho "$*" >> "$(dirname "$0")/asked"\nexec "$(dirname "$0")/env-run.today" "$@"\n'


def _made_by_uv(where: Path, *, home: str | None = None, links_to: Path | None = None) -> Path:
    """A virtualenv as uv lays one out, its pyvenv.cfg's home and what its python links to as given: its python3."""
    base = Path(sys.base_prefix) / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    (where / "bin").mkdir(parents=True)
    (where / "pyvenv.cfg").write_text(
        (f"home = {base.parent}\n" if home is None else home)
        + f"implementation = CPython\nuv = 0.13.5\nversion_info = {sys.version_info.major}.{sys.version_info.minor}\n"
    )
    (where / "bin" / "python").symlink_to(links_to or base)
    (where / "bin" / "python3").symlink_to("python")
    return where / "bin" / "python3"


# Each kind of Python, and whether the launcher tells it, asking nothing; None where its sh decides: bash's
# POSIX mode finds by an absolute path what dash finds by a relative one. The comment is what only that case holds, of
# told or of the question after it.
KINDS = {
    "an activated virtualenv": True,
    "one made by uv": True,
    "PYTHON absolute": True,
    "PYTHON relative": False,  # the checkout's, by the question
    "a shim": False,  # the pyvenv.cfg
    "a virtualenv's link to a shim": False,  # the script
    "a link into a virtualenv": False,  # the pyvenv.cfg's folder, the link's and not its target's
    "a Python that is none": False,  # the answer the checkout's own environment
    "a virtualenv whose base is gone": False,  # the home that is a folder
    "a Python copied into a virtualenv": False,  # the link
    "two homes in its pyvenv.cfg": True,  # the first, which Python takes
    "a relative folder on PATH": None,  # the checkout's folder, where python3 is looked for
    # The variables, each by its own case.
    "PYTHONHOME set": False,
    "PYTHONPATH set": False,
    "PYTHONEXECUTABLE set": False,
    "__PYVENV_LAUNCHER__ set": False,
}


@pytest.mark.parametrize("kind", list(KINDS))
def test_the_python_the_launcher_runs_is_the_one_env_run_names(home, tmp_path, monkeypatch, kind) -> None:
    checkout = _checkout(tmp_path, "agrees")
    (checkout / "tools" / "aw").write_text(SAYS_PYTHON)
    (checkout / "tools" / "env-run").rename(checkout / "tools" / "env-run.today")
    (checkout / "tools" / "env-run").write_text(NOTED)
    (checkout / "tools" / "env-run").chmod(0o755)
    bin_dir = tmp_path / "first"
    bin_dir.mkdir()
    env = {"PYTHON": ""}
    match kind:
        case "an activated virtualenv":
            bin_dir = _virtualenv(tmp_path / "venv").parent
        case "one made by uv":
            bin_dir = _made_by_uv(tmp_path / "venv").parent
        case "PYTHON absolute" | "PYTHON relative":
            python = _made_by_uv(checkout / "venv")
            env["PYTHON"] = str(python if kind == "PYTHON absolute" else python.relative_to(checkout))
        case "a shim":
            (checkout / ".python-version").write_text(f"{_made_by_uv(tmp_path / 'venv')}\n")
            bin_dir = _picks_by_folder(tmp_path)
        case "a virtualenv's link to a shim":
            bin_dir = _made_by_uv(tmp_path / "venv", links_to=_picks_by_folder(tmp_path) / "python3").parent
        case "a link into a virtualenv":
            (bin_dir / "python3").symlink_to(_made_by_uv(tmp_path / "venv"))
        case "a Python that is none":
            (bin_dir / "python3").symlink_to(Path(sys.base_prefix) / "bin" / "python3")
        case "a virtualenv whose base is gone":
            bin_dir = _made_by_uv(tmp_path / "venv", home=f"home = {tmp_path}/gone/bin\n").parent
        case "a Python copied into a virtualenv":
            bin_dir = _made_by_uv(tmp_path / "venv").parent
            (bin_dir / "python3").unlink()
            shutil.copy2(bin_dir / "python", bin_dir / "python3")
        case "a relative folder on PATH":
            _made_by_uv(checkout / "venv")
            later = _made_by_uv(tmp_path / "venv").parent
            monkeypatch.setenv("PATH", f"venv/bin{os.pathsep}{later}{os.pathsep}{os.environ['PATH']}")
        case "two homes in its pyvenv.cfg":
            homes = f"home = {sys.base_prefix}/bin\nhome = {tmp_path}/gone/bin\n"
            bin_dir = _made_by_uv(tmp_path / "venv", home=homes).parent
        case _:
            python = _made_by_uv(tmp_path / "venv")
            bin_dir = python.parent
            # Values that leave the answer as it is, on macOS too, where the last two name the Python that runs.
            values = {"PYTHONHOME": sys.base_prefix, "PYTHONPATH": str(tmp_path / "no-modules")}
            name = kind.removesuffix(" set")
            env[name] = values.get(name, str(python))
    given = environment(home, env, (bin_dir,))
    # The checkout's own environment is there, so that a run that comes to it makes none.
    data = subprocess.check_output([checkout / "tools" / "env-run.today", "--data"], env=given, text=True).strip()
    _made_by_uv(Path(data) / "venv")
    which = subprocess.check_output(["tools/env-run.today", "--which"], cwd=checkout, env=given, text=True)
    answer = which.strip().partition(" ")[2]
    says = [answer, "-I", "-c", "import sys; print(sys.executable)"]
    expected = checkout.resolve() / subprocess.check_output(says, cwd=checkout, env=given, text=True).strip()
    result = run_launcher("status", home=home, launcher=checkout / "aw", env=env, first_on_path=(bin_dir,))
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{expected}\n", "")
    assert KINDS[kind] in (None, not (checkout / "tools" / "asked").exists())


@pytest.mark.parametrize("how", ["told, from its project", "asked, from its project", "told, from no repository"])
def test_started_in_another_repository_the_launcher_never_takes_its_virtualenv_on_path(home, tmp_path, how) -> None:
    # PYTHON unset and python3 on PATH another project's virtualenv: told by the launcher with no Python started, or
    # named by tools/env-run --which through a wrapper it cannot tell, which records each run. Started in that project,
    # the checkout's own runs, as tools/check started and tools/env-run --started=elsewhere say, and that python3 is
    # never run; from a folder in no repository, that virtualenv, as before.
    checkout = _checkout(tmp_path, "mine")
    (checkout / "tools" / "aw").write_text(SAYS_PYTHON)
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    _git(project, "init", "--quiet")
    theirs = _made_by_uv(project / ".venv")
    bin_dir = theirs.parent
    if how.startswith("asked"):
        bin_dir = tmp_path / "wrapper"
        bin_dir.mkdir()
        (bin_dir / "python3").write_text(f'#!/bin/sh\necho ran >> "{tmp_path}/ran"\nexec "{theirs}" "$@"\n')
        (bin_dir / "python3").chmod(0o755)
    env = {"PYTHON": "", **NO_GIT_CONFIG}
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home, env), text=True)
    own = _made_by_uv(Path(data.strip()) / "venv")
    start = project / "src" if how.endswith("its project") else tmp_path
    result = run_launcher("status", home=home, launcher=checkout / "aw", cwd=start, env=env, first_on_path=(bin_dir,))
    assert (result.returncode, result.stderr) == (0, ""), result.stderr
    assert Path(result.stdout.strip()).parent == (own if how.endswith("its project") else theirs).parent
    assert not (tmp_path / "ran").exists()


def test_started_in_another_repository_with_no_environment_the_launcher_makes_none_unasked(home, tmp_path) -> None:
    # As tools/env-run --started=elsewhere --bin refuses: python3 on PATH, that project's virtualenv, may be the one a
    # person meant, so PYTHON is named, and the checkout's own is made only by aw install.
    checkout = _checkout(tmp_path, "mine")
    project = tmp_path / "project"
    project.mkdir()
    _git(project, "init", "--quiet")
    theirs = _made_by_uv(project / ".venv")
    _uv(tmp_path)
    env = {"PYTHON": "", "UV": str(tmp_path / "uv-bin" / "uv"), **NO_GIT_CONFIG}
    result = run_launcher(
        "status", home=home, launcher=checkout / "aw", cwd=project, env=env, first_on_path=(theirs.parent,)
    )
    assert (result.returncode, result.stdout, _uv_runs(tmp_path)) == (1, "", [])
    assert result.stderr == (
        "error: this checkout has no Python environment yet, and aw was started in another repository, so python3 on"
        " PATH, which may be that project's virtualenv, is not taken: set PYTHON to a virtualenv of this project's, or"
        f" run {shlex.quote(str(checkout / 'aw'))} install, which makes this checkout's own\n"
    )
    # aw install, which that sentence names, makes it there, as at a first use.
    made = run_launcher(
        "install", home=home, launcher=checkout / "aw", cwd=project, env=env, first_on_path=(theirs.parent,)
    )
    assert (made.returncode, _ran(made)["argv"][1:]) == (0, ["install"]), made.stderr
    assert _uv_runs(tmp_path) == [["sync", "--locked", "--managed-python", "--python", "3.14", "--group", "control"]]


# How a dirname first on PATH, which the launcher runs before it asks where it was started, takes that folder, its
# working folder, away the first time it runs, as a shell left in it would have it: gone, or not to be entered.
TAKEN_AWAY = {"gone": "rmdir", "not to be entered": "chmod 0"}
# A shell's own word on running in a folder that is gone, which it may print before any line of the launcher runs:
# dash's (Ubuntu's /bin/sh) and bash's. One such line ahead of aw's own is allowed, and no other (§16.3).
SHELL_S_WORD = re.compile(
    r"(?:sh: [0-9]+: getcwd\(\) failed|shell-init: error retrieving current directory: getcwd: cannot access parent"
    r" directories): No such file or directory\n"
)


def _past_the_shell_s_word(stderr: str) -> str:
    """stderr past one leading line of SHELL_S_WORD's, where it opens with one."""
    found = SHELL_S_WORD.match(stderr)
    return stderr[found.end() :] if found else stderr


def _taken_away(tmp_path: Path, how: str) -> tuple[Path, Path, Path, dict[str, str]]:
    """A checkout, a start in another repository's folder, and first on PATH a dirname that takes the start away as
    TAKEN_AWAY's how and a python3 that records each run and runs that project's virtualenv: the checkout, the start,
    their folder, and the environment, PYTHON unset."""
    checkout = _checkout(tmp_path, "mine")
    (checkout / "tools" / "aw").write_text(SAYS_PYTHON)
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    _git(project, "init", "--quiet")
    theirs = _made_by_uv(project / ".venv")
    bin_dir = tmp_path / "wrapper"
    bin_dir.mkdir()
    (bin_dir / "python3").write_text(f'#!/bin/sh\necho ran >> "{tmp_path}/ran"\nexec "{theirs}" "$@"\n')
    (bin_dir / "python3").chmod(0o755)
    dirname, taken = shutil.which("dirname"), tmp_path / "taken"
    (bin_dir / "dirname").write_text(
        f'#!/bin/sh\n[ -e "{taken}" ] || {{ : > "{taken}" && {TAKEN_AWAY[how]} "$(pwd -P)"; }}\nexec "{dirname}" "$@"\n'
    )
    (bin_dir / "dirname").chmod(0o755)
    return checkout, project / "src", bin_dir, {"PYTHON": "", "UV": str(tmp_path / "uv-bin" / "uv"), **NO_GIT_CONFIG}


def _from_taken_away(
    home: Path, checkout: Path, start: Path, bin_dir: Path, env: dict[str, str], *words: str
) -> subprocess.CompletedProcess[str]:
    try:
        return run_launcher(*words, home=home, launcher=checkout / "aw", cwd=start, env=env, first_on_path=(bin_dir,))
    finally:
        if start.exists():
            start.chmod(0o755)


@pytest.mark.parametrize("how", TAKEN_AWAY)
def test_started_in_a_folder_it_cannot_read_the_launcher_runs_nothing_on_path(home, tmp_path, how) -> None:
    # That folder may be another repository's, so python3 on PATH is neither run nor taken: the checkout's own runs; and
    # where the checkout has none, none is made there, aw install's step being one that starts in that folder. As root
    # a folder of mode 0 is entered, and is another repository's, which is the same but for aw install.
    checkout, start, bin_dir, env = _taken_away(tmp_path, how)
    _uv(tmp_path)
    if how == "gone" or os.geteuid() != 0:
        # A first install (install --from) too, which asks python3 nothing, by the shell's own check (review 444, B3).
        # It is told to run the same words from a folder it can read, never the roads it keeps off (review 448, L2).
        unread = "error: this checkout has no Python environment yet, and aw was started in a folder it cannot read,"
        said = {
            ("install",): f"{unread} which may be another project's, so python3 on PATH is not taken: set PYTHON to a"
            f" virtualenv of this project's, or run {shlex.quote(str(checkout / 'aw'))} install from a folder it can"
            " read, which makes this checkout's own\n",
            ("install", "--from", str(checkout)): f"{unread} which may be another project's: run the same command from"
            " a folder it can read\n",
        }
        for words, sentence in said.items():
            refused = _from_taken_away(home, checkout, start, bin_dir, env, *words)
            assert (refused.returncode, refused.stdout, _uv_runs(tmp_path)) == (1, "", []), refused.stderr
            assert _past_the_shell_s_word(refused.stderr) == sentence
            start.mkdir(exist_ok=True)
            (tmp_path / "taken").unlink()
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home, env), text=True)
    own = _made_by_uv(Path(data.strip()) / "venv")
    result = _from_taken_away(home, checkout, start, bin_dir, env, "status")
    assert (result.returncode, _past_the_shell_s_word(result.stderr)) == (0, ""), result.stderr
    assert Path(result.stdout.strip()).parent == own.parent
    assert not (tmp_path / "ran").exists()


DASH = "sh: 0: getcwd() failed: No such file or directory\n"
DENIED = "sh: 0: getcwd() failed: Permission denied\n"
GONE = ": No such file or directory\n"
BASH = (
    "shell-init: error retrieving current directory: getcwd: cannot access parent directories: No such file or"
    " directory\n"
)


@pytest.mark.parametrize(
    ("stderr", "past"),
    [
        (f"{DASH}error: x\n", "error: x\n"),
        (f"{BASH}error: x\n", "error: x\n"),
        (f"{DASH}{DASH}error: x\n", f"{DASH}error: x\n"),
        (f"error: x\n{DASH}", f"error: x\n{DASH}"),
        (f"{DENIED}error: x\n", f"{DENIED}error: x\n"),
        ("sh: 0: cd: can't cd to x\nerror: x\n", "sh: 0: cd: can't cd to x\nerror: x\n"),
        (f"sh: 0: cd: can't cd to x{GONE}error: x\n", f"sh: 0: cd: can't cd to x{GONE}error: x\n"),
    ],
)
def test_one_word_of_the_shell_s_on_a_folder_that_is_gone_is_allowed_ahead_of_aw_s_and_no_other(stderr, past) -> None:
    assert _past_the_shell_s_word(stderr) == past


# The shells a launcher may run under that this machine has: dash, Ubuntu's /bin/sh, and bash, macOS's.
SHELLS = [shell for shell in ("dash", "bash") if shutil.which(shell)]


@pytest.mark.skipif(not SHELLS, reason="neither dash nor bash is here")
@pytest.mark.parametrize("shell", SHELLS)
def test_started_in_a_folder_gone_before_its_shell_started_the_launcher_runs_nothing_on_path(
    home, tmp_path, shell
) -> None:
    # A shell left in a folder that was then removed starts aw: the launcher's shell never knew that folder, and dash's
    # pwd -P answers "" there with exit 0. A shell of the test's own removes the folder it starts in, then runs the
    # launcher under shell; with no environment of the checkout's own none is made, then with one it runs.
    checkout, start, bin_dir, env = _taken_away(tmp_path, "gone")
    (bin_dir / "dirname").unlink()
    _uv(tmp_path)
    given = environment(home, env, first_on_path=(bin_dir,))

    def gone_first() -> subprocess.CompletedProcess[str]:
        start.mkdir(exist_ok=True)
        removes = 'rmdir "$(pwd -P)" && exec "$0" "$@"'
        argv = ["/bin/sh", "-c", removes, str(shutil.which(shell)), str(checkout / "aw"), "status"]
        return subprocess.run(argv, cwd=start, env=given, capture_output=True, text=True, timeout=120)

    refused = gone_first()
    assert (refused.returncode, refused.stdout, _uv_runs(tmp_path)) == (1, "", []), refused.stderr
    assert "and aw was started in a folder it cannot read" in refused.stderr
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home, env), text=True)
    own = _made_by_uv(Path(data.strip()) / "venv")
    result = gone_first()
    assert result.returncode == 0, result.stderr
    assert Path(result.stdout.strip()).parent == own.parent
    assert not (tmp_path / "ran").exists()


@pytest.mark.parametrize("python_set", [True, False], ids=["PYTHON set", "python3 a virtualenv's"])
def test_a_module_in_the_folder_it_is_run_from_never_runs(home, tmp_path, python_set) -> None:
    # A repository a person cloned and runs aw in: python puts the folder it runs in first on sys.path, and sysconfig
    # is not loaded at start, so a sysconfig.py there would run wherever that folder asks which Python it is.
    checkout = _checkout(tmp_path, "planted")
    cloned = tmp_path / "cloned"
    cloned.mkdir()
    mark = tmp_path / "planted-ran"
    (cloned / "sysconfig.py").write_text(f"open({str(mark)!r}, 'w').write('planted sysconfig ran')\n")
    bin_dir = tmp_path / "virtualenv-python3"
    bin_dir.mkdir()
    (bin_dir / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (bin_dir / "python3").chmod(0o755)
    env = {} if python_set else {"PYTHON": ""}
    result = run_launcher("status", home=home, launcher=checkout / "aw", cwd=cloned, env=env, first_on_path=(bin_dir,))
    assert result.returncode == 0, result.stderr
    assert (_ran(result)["checkout"], _ran(result)["prefix"]) == ("planted", sys.prefix)
    assert not mark.exists(), mark.read_text()


def test_with_no_environment_the_launcher_makes_the_checkout_s_own_then_the_hook_then_runs(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "fresh")
    _uv(tmp_path)
    managed = _managed(tmp_path)
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    venv = Path(data.strip()) / "venv"
    result = run_launcher("status", "--json", home=home, launcher=checkout / "aw", cwd=tmp_path, **managed)
    assert result.returncode == 0, result.stderr
    # Today's just install's words for the checkout's own environment, from the checkout's top, once.
    assert _uv_runs(tmp_path) == [["sync", "--locked", "--managed-python", "--python", "3.14", "--group", "control"]]
    assert _uv_env(tmp_path) == [f"UV_PROJECT_ENVIRONMENT={venv}", "UV_PYTHON_DOWNLOADS=automatic"]
    assert _lines(tmp_path / "uv.env")[2] == f"PWD={checkout.resolve()}"
    hook = checkout / ".git" / "hooks" / "pre-commit"
    assert hook.read_bytes() == (REPO / "tools" / "git-hook").read_bytes() and os.access(hook, os.X_OK)
    # The program as it was started, by its path, with no aw on PATH that is it: quoted where a shell needs it.
    program = shlex.quote(str(checkout / "aw"))
    assert (
        f"This checkout has no Python environment yet: it is made first, from uv.lock, as {program} install makes it."
        in result.stderr.splitlines()
    )
    assert "Installed git's pre-commit hook." in result.stderr
    # Then the program, with that environment's Python, and nothing of the install on standard output.
    assert _ran(result)["argv"][1:] == ["status", "--json"]
    again = run_launcher("status", home=home, launcher=checkout / "aw", cwd=tmp_path, **managed)
    assert again.returncode == 0 and again.stderr == "" and len(_uv_runs(tmp_path)) == 1


# A tools/aw that says, as it starts, what the launcher put in place before it: init's first question comes after.
FIRST_SEEN = """#!/usr/bin/env python3
import json
import os
import sys

print(json.dumps({{"argv": sys.argv, "synced": os.path.exists({synced!r}), "hook": os.path.exists({hook!r})}}))
"""


def test_aw_init_in_a_fresh_clone_installs_the_environment_and_the_hook_before_init_asks_anything(
    home, tmp_path
) -> None:
    # Since the flip (K14) there is no init recipe to install first: the launcher's own first use does it.
    checkout = _checkout(tmp_path, "clone")
    hook = checkout / ".git" / "hooks" / "pre-commit"
    (checkout / "tools" / "aw").write_text(FIRST_SEEN.format(synced=str(tmp_path / "uv.args"), hook=str(hook)))
    _uv(tmp_path)
    result = run_launcher("init", home=home, launcher=checkout / "aw", cwd=tmp_path, **_managed(tmp_path))
    assert result.returncode == 0, result.stderr
    seen = _ran(result)
    assert (seen["argv"][1:], seen["synced"], seen["hook"]) == (["init"], True, True), seen
    assert _uv_runs(tmp_path) == [["sync", "--locked", "--managed-python", "--python", "3.14", "--group", "control"]]
    assert hook.read_bytes() == (REPO / "tools" / "git-hook").read_bytes()


def test_install_lock_is_uv_lock_alone(home, tmp_path) -> None:
    # With no environment of the checkout's own, uv's own Python, asked of uv alone, in the checkout's own environment
    # and with neither of uv's variables that name a Python, which win over --managed-python (review 341's M1), nor
    # CONDA_PREFIX, whose Python uv runs to read it (H53).
    checkout = _checkout(tmp_path, "lock")
    _uv(tmp_path)
    named = {
        "UV_PYTHON": "/elsewhere/bin/python",
        "UV_INTERNAL__PARENT_INTERPRETER": "/elsewhere/bin/python",
        "CONDA_PREFIX": "/elsewhere",
    }
    result = run_launcher("install", "--lock", home=home, launcher=checkout / "aw", **_managed(tmp_path, **named))
    assert result.returncode == 0, result.stderr
    assert _uv_runs(tmp_path) == [["python", "find", "--managed-python", "--system"], ["lock", "--managed-python"]]
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    unset = "UV_PYTHON=unset UV_INTERNAL__PARENT_INTERPRETER=unset CONDA_PREFIX=unset"
    own = [f"UV_PROJECT_ENVIRONMENT={Path(data.strip()) / 'venv'}", "UV_PYTHON_DOWNLOADS=never"]
    assert [[*env[:2], env[3]] for env in _uv_envs(tmp_path)] == [[*own, unset]] * 2
    assert result.stdout == "" and not (checkout / ".git" / "hooks" / "pre-commit").exists()
    # python3 here a virtualenv, told by its name: handed by the path the launcher found, never the name, which uv
    # would look for on PATH (review 341's L3), in that virtualenv.
    theirs = _made_by_uv(tmp_path / "theirs")
    told = run_launcher(
        "install",
        "--lock",
        home=home,
        launcher=checkout / "aw",
        env={"PYTHON": "", "UV": str(tmp_path / "uv-bin" / "uv"), **NO_GIT_CONFIG},
        first_on_path=(theirs.parent,),
    )
    assert told.returncode == 0, told.stderr
    assert _uv_runs(tmp_path)[2:] == [["lock", "--python", str(theirs)]]
    assert _uv_envs(tmp_path)[2][0] == f"UV_PROJECT_ENVIRONMENT={theirs.parent.parent}"
    # A virtualenv of your own below the floor: just install's sentence, before uv (review 341's L1).
    below = tmp_path / "below" / "python"
    below.parent.mkdir()
    says = '[ "$1" = --version ] && echo "Python 3.12.3" && exit 0'
    below.write_text(f'#!/bin/sh\n{says}\nexec "{sys.executable}" "$@"\n')
    below.chmod(0o755)
    env = {"PYTHON": str(below), "UV": str(tmp_path / "uv-bin" / "uv")}
    refused = run_launcher("install", "--lock", home=home, launcher=checkout / "aw", env=env)
    assert (refused.returncode, len(_uv_runs(tmp_path))) == (1, 3), refused.stderr
    assert refused.stderr.startswith(f"error: [{below}] is Python 3.12.3, and this project needs Python 3.13 or later")
    # A find that fails but for want of a Python: its own first line, nothing more (review 341's L2).
    failing = tmp_path / "failing-uv" / "uv"
    failing.parent.mkdir()
    failing.write_text("#!/bin/sh\necho \"error: unexpected argument '--system' found\" >&2\necho more >&2\nexit 2\n")
    failing.chmod(0o755)
    said = run_launcher("install", "--lock", home=home, launcher=checkout / "aw", **_managed(tmp_path, UV=str(failing)))
    assert (said.returncode, said.stdout) == (1, "")
    assert said.stderr == (
        "error: this checkout has no Python environment yet, and uv python find --managed-python --system, which asks"
        " uv for a Python of its own for uv lock, failed: error: unexpected argument '--system' found\n"
    )
    # A Python of your own that cannot be run: the launcher's sentence, and no uv.
    named = "/nonexistent/aw-test/python"
    env = {"PYTHON": named, "UV": str(tmp_path / "uv-bin" / "uv")}
    unrunnable = run_launcher("install", "--lock", home=home, launcher=checkout / "aw", env=env)
    assert (unrunnable.returncode, unrunnable.stdout, len(_uv_runs(tmp_path))) == (1, "", 3)
    assert unrunnable.stderr == (
        f"error: the Python {named} cannot be run: set PYTHON to a virtualenv's python, or leave it unset and aw makes"
        " this checkout's own\n"
    )


def _marked(where: Path) -> tuple[Path, Path]:
    """Another project's virtualenv, whose every start a .pth file of its own writes a line to its mark: its python and
    the mark, empty, once a start of its own has shown that the mark works."""
    python, mark = _virtualenv(where), where.parent / "started"
    purelib = subprocess.check_output(
        [python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True
    )
    marks = f"import os; open({str(mark)!r}, 'a').write('started\\n')\n"
    (Path(purelib.strip()) / "aw_test_mark.pth").write_text(marks)
    subprocess.run([python, "-c", "pass"], check=True, timeout=60)
    assert mark.read_text()
    mark.write_text("")
    return python, mark


REAL_UV = shutil.which("uv")


@pytest.mark.skipif(REAL_UV is None, reason="no uv here")
@pytest.mark.parametrize("how", ["activated, from its project", "first on PATH, from a folder gone before aw started"])
def test_install_lock_never_starts_a_virtualenv_s_python_on_path(home, tmp_path, how) -> None:
    # Review 339's run Q: the real uv, with no Python of its own (an empty UV_PYTHON_INSTALL_DIR) and a cache of each
    # run's own, which would otherwise hold its last reading of a Python in place of a start. Left to find a Python,
    # uv lock starts each python3 on PATH, that project's virtualenv first. Refused, then handed the checkout's own:
    # that virtualenv never starts, and uv.lock is as it was. uv reads the project's environment too, and starts it:
    # that virtualenv as a .venv at the checkout's top in the first row, exported as UV_PROJECT_ENVIRONMENT in the
    # second (review 341's M1).
    checkout = _checkout(tmp_path, "mine")
    shutil.copy2(REPO / "pyproject.toml", checkout / "pyproject.toml")
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    _git(project, "init", "--quiet")
    theirs, mark = _marked(project / ".venv")
    (tmp_path / "no-pythons").mkdir()
    env = {"PYTHON": "", "UV": str(REAL_UV), "UV_PYTHON_INSTALL_DIR": str(tmp_path / "no-pythons"), **NO_GIT_CONFIG}
    env |= {"UV_OFFLINE": "1", "UV_NO_CONFIG": "1"}
    if how.startswith("activated"):
        env["VIRTUAL_ENV"] = str(theirs.parent.parent)
        (checkout / ".venv").symlink_to(theirs.parent.parent, target_is_directory=True)
    else:
        env["UV_PROJECT_ENVIRONMENT"] = str(theirs.parent.parent)
    given = environment(home, env, first_on_path=(theirs.parent,))

    def lock(run: int) -> subprocess.CompletedProcess[str]:
        given["UV_CACHE_DIR"] = str(tmp_path / f"uv-cache-{run}")
        start, argv = project / "src", [str(checkout / "aw"), "install", "--lock"]
        if how.endswith("gone before aw started"):
            # Under /bin/sh, dash on Ubuntu, which then knows no folder: its pwd -P answers "".
            start.mkdir(exist_ok=True)
            argv = ["/bin/sh", "-c", 'rmdir "$(pwd -P)" && exec "$0" "$@"', *argv]
        return subprocess.run(argv, cwd=start, env=given, capture_output=True, text=True, timeout=120)

    refused = lock(1)
    assert (refused.returncode, refused.stdout, mark.read_text()) == (1, "", "")
    program = shlex.quote(str(checkout / "aw"))
    # The sentence, last: dash says first that it found no folder.
    assert refused.stderr.splitlines()[-1] == (
        "error: this checkout has no Python environment yet and uv has no Python of its own of 3.13 or later, so uv"
        f" lock has none to run, and it never looks for one on PATH: run {shlex.quote(str(REAL_UV))} python install"
        f" 3.14, then {program} install --lock again, or set PYTHON to a virtualenv of this project's"
    )
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home, env), text=True)
    _made_by_uv(Path(data.strip()) / "venv")
    locked = lock(2)
    assert (locked.returncode, mark.read_text()) == (0, ""), locked.stderr
    assert "Resolved" in locked.stderr
    assert (checkout / "uv.lock").read_bytes() == (REPO / "uv.lock").read_bytes()


def test_install_says_how_to_put_aw_on_path_where_aw_on_path_is_not_this_launcher(home, tmp_path) -> None:
    # The owner's answer 4 of 2026-11-21: one sentence, and nothing written outside the checkout for it (H25); the
    # folder made where it is missing, and said to be one PATH must name (review/code/H25.md 8). The checkout's folder
    # holds a ' and a space, which the line quotes as a shell reads it back (H25.md 4).
    checkout = _checkout(tmp_path, "it's a co")
    _uv(tmp_path)
    env = {"PYTHON": sys.executable, "UV": str(tmp_path / "uv-bin" / "uv"), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    told = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    target = str(checkout.resolve() / "aw")
    hint = f"mkdir -p ~/.local/bin && ln -s {shlex.quote(target)} ~/.local/bin/aw"
    assert told.returncode == 0, told.stderr
    said = "To run aw from any folder, link it into ~/.local/bin and have that folder on your PATH: "
    assert f"{said}{hint}" in told.stdout.splitlines()
    # Pasted where ~/.local/bin is missing, it makes the folder and the link, to that very launcher: run with /bin/sh,
    # never the launcher, in a home of the test's own.
    pasted = home / "pasted"
    pasted.mkdir()
    ran = subprocess.run(
        ["/bin/sh", "-c", hint],
        env={"HOME": str(pasted), "PATH": os.defpath},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert ran.returncode == 0, ran.stderr
    assert os.readlink(pasted / ".local" / "bin" / "aw") == target
    linked = on_path(home, checkout / "aw")
    again = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env, first_on_path=(linked,))
    assert again.returncode == 0 and "To run aw from any folder" not in again.stdout + again.stderr


def test_a_core_hooks_path_of_yours_gets_no_hook_and_is_said(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "hooks-path")
    _uv(tmp_path)
    yours = tmp_path / "your-hooks"
    yours.mkdir()
    hooks = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(yours)}
    result = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path, **hooks))
    assert result.returncode == 0, result.stderr
    assert "warning: git's core.hooksPath is set, so aw install put no git hook there" in result.stderr
    assert list(yours.iterdir()) == [] and not (checkout / ".git" / "hooks" / "pre-commit").exists()


# A tools/aw that says the job's marker its environment holds, as Python reads it and, on Linux, as the system shows the
# process's own environment.
MARKED = """#!/usr/bin/env python3
import json, os
shown = None
if os.path.isfile("/proc/self/environ"):
    with open("/proc/self/environ", "rb") as environ:
        shown = [each.decode() for each in environ.read().split(b"\\0") if each.startswith(b"AGENT_WAREHOUSE_JOB=")]
print(json.dumps({"marker": os.environ.get("AGENT_WAREHOUSE_JOB"), "shown": shown}))
"""


def test_the_launcher_hands_the_program_no_job_s_marker_it_inherited(home, tmp_path) -> None:
    # A run started by a marked process (an agent's job, a terminal of an editor a run opened) is handed another job's
    # ID, which every child it starts outside the one way of starting them would carry (review/code/C2.md 2).
    checkout = _checkout(tmp_path, "marked")
    (checkout / "tools" / "aw").write_text(MARKED)
    result = run_launcher("status", home=home, launcher=checkout / "aw", env={"AGENT_WAREHOUSE_JOB": JOB})
    assert result.returncode == 0, result.stderr
    said = _ran(result)
    assert said["marker"] is None and said["shown"] in (None, [])


@pytest.mark.parametrize("job", ["", "0123", "0123456789ABCDEF", f"{JOB}\n"])
def test_install_env_is_refused_but_from_a_job(home, tmp_path, job) -> None:
    checkout = _checkout(tmp_path, "no-job")
    _uv(tmp_path)
    env = {"PYTHON": sys.executable, "UV": str(tmp_path / "uv-bin" / "uv"), "AGENT_WAREHOUSE_JOB": job}
    result = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    assert (result.returncode, result.stdout) == (1, "")
    # The program as it was started, quoted where a shell needs it (review/code/H25.md 8).
    program = shlex.quote(str(checkout / "aw"))
    assert (
        result.stderr == f"error: --install-env is a step that {program} install's run starts: run {program} install\n"
    )
    assert _uv_runs(tmp_path) == []


def test_install_env_from_a_job_syncs_your_virtualenv_as_just_install_does(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "job")
    _uv(tmp_path)
    env = {"PYTHON": sys.executable, "UV": str(tmp_path / "uv-bin" / "uv"), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    result = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == 0, result.stderr
    # --inexact: the environment is yours, and nothing in it the lock does not list is removed; no Python downloaded.
    assert _uv_runs(tmp_path)[0][:5] == ["sync", "--locked", "--inexact", "--python", sys.executable]
    assert _uv_env(tmp_path)[:2] == [f"UV_PROJECT_ENVIRONMENT={sys.prefix}", "UV_PYTHON_DOWNLOADS=never"]
    assert (checkout / ".git" / "hooks" / "pre-commit").exists()
    locked = run_launcher("--install-env", "--lock", home=home, launcher=checkout / "aw", env=env)
    assert locked.returncode == 0 and _uv_runs(tmp_path)[-1] == ["lock", "--python", sys.executable]


def test_your_virtualenv_without_the_packages_is_never_installed_into_unasked(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "yours", program="real")
    _uv(tmp_path)
    venv = tmp_path / "your-venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, timeout=120)
    env = {"PYTHON": str(venv / "bin" / "python"), "UV": str(tmp_path / "uv-bin" / "uv")}
    result = run_launcher("status", home=home, launcher=checkout / "aw", env=env)
    assert (result.returncode, result.stdout) == (1, "")
    [line] = result.stderr.splitlines()
    # Run by its path, with no aw on PATH that is it: the program as it was started (H25).
    program = shlex.quote(str(checkout / "aw"))
    assert line.startswith("error: the Python environment") and line.endswith(f"run {program} install"), line
    assert _uv_runs(tmp_path) == [] and not (checkout / ".git" / "hooks" / "pre-commit").exists()


def test_a_python_that_is_no_virtualenv_s_is_refused_naming_python(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "system", program="real")
    _uv(tmp_path)
    base = Path(sys.base_prefix) / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    # As it says itself: the path it was started by, which the launcher gave it.
    executable = subprocess.run(
        [base, "-I", "-c", "import sys; print(sys.executable)"], capture_output=True, text=True, check=True, timeout=60
    ).stdout.strip()
    env = {"PYTHON": str(base), "UV": str(tmp_path / "uv-bin" / "uv")}
    result = run_launcher("status", home=home, launcher=checkout / "aw", env=env)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == dispatch.NO_VIRTUALENV.format(python=executable) + "\n"
    assert _uv_runs(tmp_path) == [] and not (checkout / ".git" / "hooks" / "pre-commit").exists()


@pytest.mark.parametrize("named", ["/nonexistent/aw-test/python", "no-such-python-of-aw", "./tools", "tools/git-hook"])
def test_a_python_that_cannot_be_run_is_the_launcher_s_sentence(home, tmp_path, named) -> None:
    # Not there, a name no folder on PATH has, a folder, a file that is no program: each the checkout's where relative.
    checkout = _checkout(tmp_path, "unrunnable")
    (checkout / "tools" / "git-hook").chmod(0o644)
    result = run_launcher("status", home=home, launcher=checkout / "aw", env={"PYTHON": named})
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == (
        f"error: the Python {named} cannot be run: set PYTHON to a virtualenv's python, or leave it unset and aw makes"
        " this checkout's own\n"
    )


def test_the_launcher_says_where_there_is_no_uv_and_where_uv_made_no_python(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "no-uv")
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    python = Path(data.strip()) / "venv" / "bin" / "python"
    result = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path, UV="no-such-uv-of-aw"))
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.splitlines()[-1] == (
        "error: no no-such-uv-of-aw: install uv (https://docs.astral.sh/uv/getting-started/installation/), or name it"
        " with UV="
    )
    makes_nothing = tmp_path / "makes-nothing" / "uv"
    makes_nothing.parent.mkdir()
    makes_nothing.write_text("#!/bin/sh\nexit 0\n")
    makes_nothing.chmod(0o755)
    result = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path, UV=str(makes_nothing)))
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.splitlines()[-1] == (
        f"error: uv made no Python at {python}: run {shlex.quote(str(checkout / 'aw'))} install again, and read what it"
        " says"
    )


# Folders a checkout may be in whose names the launcher's lines must say as they are: a ' and a space, which a shell
# would split and end at; and a backslash before n, t and c, which dash's echo, and macOS's sh's, read as a newline, a
# tab and the end of the line (review/code/H27.md 2 and 3).
AWKWARD_FOLDERS = {
    "quote-and-space": "it's a co",
    "backslash-n": "co\\nfolder",
    "backslash-t": "co\\tfolder",
    "backslash-c": "co\\cfolder",
}


@pytest.mark.parametrize("folder", list(AWKWARD_FOLDERS.values()), ids=list(AWKWARD_FOLDERS))
def test_every_line_the_launcher_says_holds_a_path_and_the_program_as_they_are(home, tmp_path, folder) -> None:
    # Each line that names a path or the program through printf '%s\n', never echo, and its three sentences that say
    # what to run with the program as the printer quotes a word, so that each line equals the printer's.
    checkout = _checkout(tmp_path, folder)
    program = printer.quoted(str(checkout / "aw"))
    assert program == shlex.quote(str(checkout / "aw")) != str(checkout / "aw")
    _uv(tmp_path)
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    venv = data.removesuffix("\n") + "/venv"
    made_first = (
        f"This checkout has no Python environment yet: it is made first, from uv.lock, as {program} install makes it."
    )
    installing = (
        f"Installing into this checkout's own environment, {venv}: PYTHON is unset and python3 is no virtualenv."
    )
    on_path_hint = (
        "To run aw from any folder, link it into ~/.local/bin and have that folder on your PATH: mkdir -p ~/.local/bin"
        f" && ln -s {printer.quoted(str(checkout.resolve() / 'aw'))} ~/.local/bin/aw"
    )
    # --install-env with no job's marker: the first sentence.
    env = {"PYTHON": sys.executable, "UV": str(tmp_path / "uv-bin" / "uv"), **NO_GIT_CONFIG}
    refused = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    assert (refused.returncode, refused.stdout) == (1, "")
    assert refused.stderr.splitlines() == [
        f"error: --install-env is a step that {program} install's run starts: run {program} install"
    ]
    # A uv named by a path in that folder that is not there.
    no_uv = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path, UV=str(checkout / "uv")))
    assert no_uv.stderr.splitlines() == [
        made_first,
        f"error: no {checkout / 'uv'}: install uv (https://docs.astral.sh/uv/getting-started/installation/), or name it"
        " with UV=",
    ]
    # A uv that makes no environment: the second sentence, the environment by its path, and the third sentence, at
    # once: nothing is compiled and no hook put in place.
    makes_nothing = tmp_path / "makes-nothing" / "uv"
    makes_nothing.parent.mkdir()
    makes_nothing.write_text("#!/bin/sh\nexit 0\n")
    makes_nothing.chmod(0o755)
    nothing = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path, UV=str(makes_nothing)))
    assert (nothing.returncode, nothing.stdout) == (1, "")
    assert nothing.stderr.splitlines() == [
        made_first,
        installing,
        f"error: uv made no Python at {venv}/bin/python: run {program} install again, and read what it says",
    ]
    # The stand-in uv makes it: the same lines, the hook and the line that puts aw on PATH, and then the program runs.
    made = run_launcher("status", home=home, launcher=checkout / "aw", **_managed(tmp_path))
    assert made.returncode == 0, made.stderr
    assert made.stderr.splitlines() == [made_first, installing, "Installed git's pre-commit hook.", on_path_hint]
    assert _ran(made)["argv"][1:] == ["status"]
    # A Python named by a path in that folder that cannot be run.
    python = str(checkout / "no-python")
    unrunnable = run_launcher("status", home=home, launcher=checkout / "aw", env={"PYTHON": python})
    assert unrunnable.stderr.splitlines() == [
        f"error: the Python {python} cannot be run: set PYTHON to a virtualenv's python, or leave it unset and aw makes"
        " this checkout's own"
    ]


def test_a_program_typed_as_a_path_that_starts_with_equals_is_said_quoted(home, tmp_path) -> None:
    # The launcher's word quotes a word that starts with =, which zsh expands to a command's path, as the printer's
    # quoted does: only a path typed from the folder above, whose first folder's name starts with =, reaches it
    # (review/code/H27.md 3).
    _checkout(tmp_path, "=co")
    env = {"PYTHON": sys.executable, "AGENT_WAREHOUSE_JOB": ""}
    result = run_launcher("--install-env", home=home, launcher="=co/aw", cwd=tmp_path, env=env)
    program = printer.quoted("=co/aw")
    assert program == "'=co/aw'" and shlex.quote("=co/aw") == "=co/aw"
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.splitlines() == [
        f"error: --install-env is a step that {program} install's run starts: run {program} install"
    ]


def test_the_launcher_says_nothing_through_echo() -> None:
    # printf '%s\n' says a line as it is; dash's echo reads a backslash in it (review/code/H27.md 2).
    code = [line for line in LAUNCHER.read_text().splitlines() if not line.lstrip().startswith("#")]
    assert [line for line in code if re.search(r"(?<![\w-])echo(?![\w-])", line)] == []
    assert sum("printf '%s\\n'" in line for line in code) >= 10


def test_the_launcher_is_posix_sh_and_executable() -> None:
    text = LAUNCHER.read_text()
    assert text.startswith("#!/bin/sh\n") and stat.S_IMODE(LAUNCHER.stat().st_mode) & 0o111
    # It finds its checkout from its own path, never the working directory.
    assert '"$checkout/tools/aw"' in text and "$PWD" not in text and "git rev-parse --show-toplevel" not in text
