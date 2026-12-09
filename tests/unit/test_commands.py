"""Every just command the project names is one the justfile accepts, and none is a verb of aw's.

The playbooks' messages, the roles' NEXT STEPS lines, the session notes, the wiki, the README,
CLAUDE.md, CI and the justfile's own messages tell a person what to type. Each `just <recipe> ...` in
them is checked against `just --json`:

- every setting before the recipe is one of the justfile's;
- every option is one of its recipe's own, and its value one the option takes;
- no word after the recipe is a `NAME=value` (a setting goes before the recipe, or just reads it as a VM name);
- no word is a misspelt part (a word that is no part and close to none is the prose after the command);
- no word is a second recipe, which just would run after the first, or refuse as a part.

Since the flip (K14) the justfile holds the repository's own tasks alone and the product's command is aw: a
`just <verb>` of a verb of aw's that is no task fails, but in the files the cards after it rewrite or delete
(NOT_YET_AW), a list that only shrinks.

A command split by Jinja (`'just deploy ' ~ name ~ ' --tags x'`), an f-string or a shell variable is read
with a placeholder for what it splices in.

Each `aw <verb> ...` the same files and the new engine's code name is checked the same way against the new engine's
one table of verbs and options (lib/claude_vm/schema/words.py): every word before the verb is one aw takes there,
every option is one of its verb's own (--detach on a verb whose run is a job), and every value is one its pattern
takes.

And no `make <recipe>` is left anywhere but in the pages that tell the history - nor a make run, nor a name
after a make command (`make-code`) - no variable the Makefile read (`TAGS=`) but on a line that says it
was make's, no `just <target>` of a target only the Makefile had, and no misspelt recipe.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from harness import just_json, repo_files
from harness import just_settings as _settings
from harness import public_recipes as _recipes

from claude_vm.schema.patterns import full
from claude_vm.schema.words import BEFORE, VERBS, Option, Verb

REPO = Path(__file__).resolve().parents[2]
# Where a command is told to a person.
SOURCES = [
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CLAUDE.md",
    "deploy.yml",
    "*.cfg",
    "Vagrantfile",
    "docs/**/*.md",
    "playbooks/**/*.yml",
    "playbooks/**/*.j2",
    "roles/*/tasks/*.yml",
    "roles/*/vars/*.yml",
    "roles/*/defaults/*.yml",
    "roles/*/templates/*",
    "inventory/group_vars/all/*",
    "filter_plugins/*.py",
    "callback_plugins/*.py",
    "tools/*",
    "tests/unit/*.py",
    "justfile",
    ".github/**/*.yml",
    ".pre-commit-config.yaml",
]
# What tells the history: the make commands of earlier versions.
HISTORY = {"docs/architecture/decisions.md"}
# What is about refusals, and so names commands that are refused on purpose.
REFUSED_ON_PURPOSE = {"tests/unit/test_justfile.py", "tests/unit/test_commands.py", "docs/architecture/decisions.md"}
PLACEHOLDER = "X"


def _files() -> list[Path]:
    # Tracked, or new and not ignored: a file is checked before its first commit too.
    listed = set(repo_files(untracked=True))
    return sorted({path for pattern in SOURCES for path in REPO.glob(pattern) if path in listed})


def _normalized(text: str) -> str:
    """Text with what Jinja or an f-string splices into a command read as one placeholder word."""
    text = re.sub(r"\{\{.*?\}\}", PLACEHOLDER, text)
    text = re.sub(r"(['\"])\s*~\s*[^~'\"\n]+?\s*~\s*\1", PLACEHOLDER, text)
    text = re.sub(r"(['\"])\s*~\s*[A-Za-z_][\w.\[\]]*", PLACEHOLDER + r"\1", text)
    text = re.sub(r"\{[a-z_][\w.\[\]'\"]*\}", PLACEHOLDER, text)
    # A message split over string literals: "... just" " deploy x".
    return re.sub(r"(['\"])\n\s*f?\1", "", text)


# just, the settings before the recipe, the recipe, and its words, which run to the end of their code span,
# string or line: a second just starts a command of its own.
SETTING = r"[A-Z][A-Z_]*=(?:'[^'\n]*'|\"[^\"\n]*\"|[^\s`'\"]+)"
COMMAND = re.compile(
    rf"\bjust((?:[ \t]+{SETTING})*)[ \t]+([a-z][a-z-]*)\b(?![-\w])((?:[ \t]+(?!just\b)[^\s`'\"|)(;\\]+)*)"
)


def _matches(text: str, name: str = ""):
    """Each just command in text: the file, its line, the settings before it, the recipe, and its words."""
    text = _normalized(text)
    for match in COMMAND.finditer(text):
        line = text[: match.start()].count("\n") + 1
        settings = re.findall(rf"(?<!\S){SETTING}", match.group(1))
        yield name, line, [s.split("=", 1)[0] for s in settings], match.group(2), match.group(3).split()


def _commands_in(text: str, name: str = ""):
    recipes = _recipes()
    for match in _matches(text, name):
        if match[3] in recipes:
            yield match


def _sources(skip: set[str] = REFUSED_ON_PURPOSE):
    """Each file a command is told in, by its name, with its text: but those of skip, and a file that is not text."""
    for path in _files():
        name = str(path.relative_to(REPO))
        if name in skip:
            continue
        try:
            yield name, path.read_text()
        except UnicodeDecodeError:
            continue


def _lines(normalized: bool = False):
    """Each line of the files a make command could be left in, but the history's (HISTORY) and the refusals':
    its file, its number and the line - read with each splice a placeholder, when normalized."""
    for name, text in _sources(HISTORY | REFUSED_ON_PURPOSE):
        for number, line in enumerate((_normalized(text) if normalized else text).splitlines(), 1):
            yield name, number, line


def _commands():
    for name, text in _sources():
        yield from _commands_in(text, name)


def _placeholder(word: str) -> bool:
    return PLACEHOLDER in word or "$" in word or word.startswith(("<", "[")) or word == "..."


def _refused(parameter: dict, value: str) -> str | None:
    """Why a value is not one the parameter takes: outside its pattern, and close to a word the pattern
    names (a misspelling), or any value outside it when the pattern names no words."""
    pattern = parameter["pattern"][0] if parameter["pattern"] else None
    if pattern is None or _placeholder(value) or re.fullmatch(pattern, value):
        return None
    words = re.findall(r"[a-z][a-z-]+", pattern)
    if not re.fullmatch(r"\(?[a-z|-]+\)?\??", pattern):
        return f"{value} is not what {parameter['name']} takes ({pattern})"
    if difflib.get_close_matches(value, words, n=1, cutoff=0.75):
        return f"{value} is none of {', '.join(words)}"
    return None


def _one_word(parameter: dict) -> bool:
    """A * parameter named in the singular takes one word, and its recipe refuses a second (justfile, header)."""
    return parameter["kind"] == "star" and not parameter["name"].endswith("S")


def _problem(recipe: dict, recipes: dict, words: list[str]) -> str | None:
    longs = {p["long"]: p for p in recipe["parameters"] if p["long"]}
    shorts = {p["short"]: p for p in recipe["parameters"] if p["short"]}
    positional = [p for p in recipe["parameters"] if not p["long"] and not p["short"] and p["name"] != "EXTRA"]
    # init's EXTRA takes every other word, to refuse it: none is taken here.
    takes_extra = any(p["name"] == "EXTRA" for p in recipe["parameters"])
    took_its_one_word = False
    i = 0
    while i < len(words):
        raw = words[i]
        word = raw.rstrip(".,:;")
        option = None
        if word.startswith("#"):
            return None  # a comment
        if word.startswith("--"):
            name, given, value = word[2:].partition("=")
            if name not in longs:
                return f"no option --{name}"
            option = longs[name]
            if option["value"] is None and not given and i + 1 < len(words):
                i += 1
                raw = words[i]
                value = raw.rstrip(".,:;")
        elif re.fullmatch(r"-[a-z]", word):
            if word[1] not in shorts:
                return f"no option {word}"
            option = shorts[word[1]]
            if i + 1 < len(words):
                i += 1
                raw = words[i]
                value = raw.rstrip(".,:;")
        elif re.fullmatch(r"[A-Z][A-Z_]*=\S*", word):
            return f"{word} after the recipe: a setting goes before it"
        elif positional and positional[0]["name"] in ("NAMES", "NAME"):
            # Names are any words, prose's too: deploy refuses a stage's as it runs.
            pass
        elif positional and positional[0]["pattern"]:
            # Parts: a word that is none of them, nor close to one, ends the command, and is prose.
            refused = _refused(positional[0], word)
            if refused:
                return refused
            if re.fullmatch(positional[0]["pattern"][0], word) or _placeholder(word):
                if positional[0]["kind"] == "singular" or _one_word(positional[0]):
                    took_its_one_word = _one_word(positional[0])
                    positional = positional[1:]
            elif word in recipes:
                return f"{word} is none of {recipe['name']}'s parts, and just refuses it: run one recipe at a time"
            else:
                return None
        elif word in recipes and took_its_one_word:
            return f"{word} is a second word, which {recipe['name']} refuses: run one recipe at a time"
        elif word in recipes and not takes_extra:
            # A recipe that takes no more words takes the next for a recipe to run after it.
            return f"{word} is a second recipe, which just runs after {recipe['name']}: run one recipe at a time"
        elif not _placeholder(word):
            return None
        if option is not None and option["value"] is None:
            refused = _refused(option, value)
            if refused:
                return f"--{option['long'] or option['short']} {refused}"
        # A word that ends a sentence or a clause ends the command: what follows is prose.
        if raw != raw.rstrip(".,:;"):
            return None
        i += 1
    return None


def test_every_just_command_named_is_one_the_justfile_accepts() -> None:
    recipes = _recipes()
    problems = []
    seen = 0
    for name, line, settings, recipe, words in _commands():
        seen += 1
        problem = _problem(recipes[recipe], recipes, words)
        unknown = [setting for setting in settings if setting not in _settings()]
        if unknown:
            problem = f"no setting {', '.join(unknown)}: the justfile's are {', '.join(sorted(_settings()))}"
        if problem:
            problems.append(f"{name}:{line}: just {recipe} {' '.join(words)} - {problem}")
    assert seen > 200, seen
    assert problems == [], "\n".join(problems)


# The files that still tell a person `just <verb>` for a verb of aw's, each by the cards that rewrite or delete them:
# the architecture's sections on the 2.x engine and the role pages generated from 2.x's role files, and
# the old engine, its tests and the new engine's words for it, K24 to K29; and the sentences of the engine's pages that
# still compare it with 2.x, by the sweep K22's Notes hand on. Each entry still holds one
# (test_each_file_not_yet_aw_still_names_a_verb_of_aw_s).
NOT_YET_AW = {
    "docs/architecture/*.md": "K24 to K29",
    "docs/architecture/engine/*.md": "the sweep K22's Notes hand on",
    "docs/reference/roles/*.md": "K25 and K28",
    "deploy.yml": "K24 to K29",
    # The project's Ansible configuration, by a glob: test_gathered_facts.py refuses a test that names the file.
    "ansible.*": "K24 to K29",
    "inventory/group_vars/all/*": "K24 to K29",
    "playbooks/**/*.yml": "K24 to K29",
    "playbooks/**/*.j2": "K24 to K29",
    "roles/*/*/*": "K24 to K29",
    "filter_plugins/*.py": "K24 to K29",
    "callback_plugins/*.py": "K24 to K29",
    "tools/check": "K24 to K29",
    "tools/host": "K24 to K29",
    "tools/proxmox-access.sh": "K24 to K29",
    "tools/settings": "K24 to K29",
    "tools/status": "K24 to K29",
    ".github/workflows/ci.yml": "K24 to K29",
    "tests/unit/*.py": "K24 to K29",
    "lib/claude_vm/engine/certificate.py": "K24 to K29",
    "lib/claude_vm/fleet/registry.py": "K24 to K29",
    "lib/claude_vm/fleet/settings_verb.py": "K24 to K29",
    "lib/claude_vm/guest/bundle.py": "K24 to K29",
    "lib/claude_vm/guest/export.py": "K24 to K29",
    "lib/claude_vm/guest/helper/export.py": "K24 to K29",
    "lib/claude_vm/guest/states.py": "K24 to K29",
    "lib/claude_vm/schema/rules.py": "K24 to K29",
}
# Where a `just <verb>` of aw's is looked for: where a just command is told, and the new engine's code.
NEW_ENGINE = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")
AW_VERB_SOURCES = [*SOURCES, *(f"lib/claude_vm/{package}/**/*.py" for package in NEW_ENGINE)]


def _aw_verbs_after_just(text: str, name: str = ""):
    """Each `just <verb>` in text whose verb is aw's and no task of the justfile's: its file, its line and the verb."""
    verbs = set(VERBS) - set(just_json()["recipes"])
    for found, line, _, recipe, _ in _matches(text, name):
        if recipe in verbs:
            yield found, line, recipe


def _naming_aw_verbs_after_just() -> dict[str, list[str]]:
    # A line a run left on a machine, which changes only with a migration (test_persisted_names.py), names what it did.
    from test_persisted_names import LINES

    persisted = {(where, line) for where, line in LINES}
    listed = set(repo_files(untracked=True))
    paths = sorted({path for pattern in AW_VERB_SOURCES for path in REPO.glob(pattern) if path in listed})
    named: dict[str, list[str]] = {}
    for path in paths:
        name = str(path.relative_to(REPO))
        if name in REFUSED_ON_PURPOSE:
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        lines = text.splitlines()
        for _, line, verb in _aw_verbs_after_just(text, name):
            if (name, lines[line - 1].strip()) not in persisted:
                named.setdefault(name, []).append(f"{name}:{line}: just {verb}")
    return named


def _not_yet_aw() -> set[str]:
    return {str(path.relative_to(REPO)) for pattern in NOT_YET_AW for path in REPO.glob(pattern)}


def test_no_just_command_names_a_verb_of_aw_s_but_in_a_file_not_yet_aw() -> None:
    not_yet = _not_yet_aw()
    left = [line for name, lines in _naming_aw_verbs_after_just().items() if name not in not_yet for line in lines]
    assert left == [], "the product's command is aw since the flip (K14):\n" + "\n".join(left)
    assert [verb for *_, verb in _aw_verbs_after_just("just deploy alpha, just lint, then just status --json")] == [
        "deploy",
        "status",
    ]
    assert list(_aw_verbs_after_just("aw deploy alpha; a VM just deployed; just install")) == []


def test_each_file_not_yet_aw_still_names_a_verb_of_aw_s() -> None:
    # An entry whose files name none any more is taken out: the list only shrinks.
    named = _naming_aw_verbs_after_just()
    for pattern in NOT_YET_AW:
        matched = {str(path.relative_to(REPO)) for path in REPO.glob(pattern)}
        assert matched & set(named), f"{pattern} names no just <verb> of aw's any more: take it out of NOT_YET_AW"


def _misspelt(word: str) -> bool:
    """A word after just that is close to a recipe's name and is not one, nor an inflection of one (a VM just
    deployed)."""
    close = difflib.get_close_matches(word, _recipes(), n=1, cutoff=0.8)
    return bool(close) and word not in _recipes() and not re.fullmatch(rf"{close[0]}(s|es|d|ed|ing)", word)


def test_no_recipe_named_is_misspelt() -> None:
    misspelt = [
        f"{name}:{line}: just {recipe}"
        for source, text in _sources()
        for name, line, _, recipe, _ in _matches(text, source)
        if _misspelt(recipe)
    ]
    assert misspelt == [], "\n".join(misspelt)
    assert _misspelt("vagarnt") and _misspelt("claen") and _misspelt("instal")
    assert not _misspelt("installed") and not _misspelt("lints") and not _misspelt("install")


def test_the_check_catches_what_it_is_for() -> None:
    recipes = _recipes()
    assert _problem(recipes["test"], recipes, ["unit", "--type", "x"]) == "no option --type"
    assert "a setting goes before it" in _problem(recipes["test"], recipes, ["unit", "TAGS=claude_code"])
    assert _problem(recipes["vagrant"], recipes, ["destroy"]) is None
    assert _problem(recipes["test"], recipes, ["--role", "common", "--jobs", "4"]) is None
    assert _problem(recipes["test"], recipes, ["unit", "before", "pushing"]) is None
    assert (
        _problem(recipes["test"], recipes, ["integartion"])
        == "integartion is none of unit, engine, molecule, role, integration, provision, system"
    )
    assert _problem(recipes["lint"], recipes, ["synatx"]) is not None
    assert _problem(recipes["docs"], recipes, ["serv"]) is not None
    assert _problem(recipes["test"], recipes, ["--role", "Common"]) is not None
    assert _problem(recipes["test"], recipes, ["--shard", "1/x"]) is not None
    assert _problem(recipes["test"], recipes, ["--role", "<role>"]) is None
    assert _problem(recipes["test"], recipes, ["#", "every", "test"]) is None
    assert [words for *_, words in _commands_in("just lint and just test --role common")] == [
        ["and"],
        ["--role", "common"],
    ]
    # A just command of a verb that is aw's is no task's, so it is not one this check reads (the test above fails it).
    assert list(_commands_in("just deploy alpha")) == []
    # Chained: a second recipe after one that takes no more words, or among parts.
    assert "second recipe" in _problem(recipes["install"], recipes, ["clean"])
    assert "second word" in _problem(recipes["docs"], recipes, ["serve", "lint"])
    assert "just refuses it" in _problem(recipes["lint"], recipes, ["docs"])
    assert _problem(recipes["install"], recipes, ["first", "then"]) is None
    assert _problem(recipes["test"], recipes, ["--role", "$roles"]) is None
    # Settings before the recipe, which the test holds to the justfile's.
    [(_, _, settings, recipe, words)] = _matches("just PYTHON='/a b' LOG_DIR=x test unit")
    assert (settings, recipe, words) == (["PYTHON", "LOG_DIR"], "test", ["unit"])
    assert {"LOG_DIR", "PYTHON", "BIN", "AW"} <= _settings() and not {"TYPE", "ANSIBLE_ARGS"} & _settings()


# aw, the words before its verb, the verb, and its words, which run as a just command's do: to the end of their code
# span, string or line. A word before the verb is an option, with its value after =.
AW_COMMAND = re.compile(
    r"\baw((?:[ \t]+--[a-z][a-z-]*(?:=[^\s`'\"|)(;\\]*)?)*)[ \t]+([a-z][a-z-]*)\b(?![-\w])"
    r"((?:[ \t]+(?!aw\b|just\b)[^\s`'\"|)(;\\]+)*)"
)
# Where an aw command is told: where a just command is, and the new engine's code.
AW_SOURCES = [*SOURCES, "lib/**/*.py"]


def _aw_sources():
    """Each file an aw command is told in, by its name, with its text: but those that refuse on purpose."""
    listed = set(repo_files(untracked=True))
    for path in sorted({path for pattern in AW_SOURCES for path in REPO.glob(pattern) if path in listed}):
        name = str(path.relative_to(REPO))
        if name in REFUSED_ON_PURPOSE:
            continue
        try:
            yield name, path.read_text()
        except UnicodeDecodeError:
            continue


def _aw_commands_in(text: str, name: str = ""):
    """Each aw command in text whose verb is one of the table's: the file, its line, the words before the verb, the
    verb, and its words."""
    text = _normalized(text)
    for match in AW_COMMAND.finditer(text):
        if match.group(2) in VERBS:
            line = text[: match.start()].count("\n") + 1
            yield name, line, match.group(1).split(), match.group(2), match.group(3).split()


def _spelled(option: Option) -> str:
    return f"--{option.long}" if option.long else f"-{option.short}"


def _aw_takes(option: Option, value: str) -> str | None:
    """Why a value is not one the option takes: outside its pattern."""
    if option.pattern is None or _placeholder(value) or full(option.pattern, value):
        return None
    return f"{value} is not what {_spelled(option)} takes ({option.pattern})"


def _aw_problem(before: list[str], verb: Verb, words: list[str]) -> str | None:
    """Why a command, aw <before> <verb> <words>, is not one the table accepts; None where it is, or where its words
    turn to prose."""
    befores = {_spelled(option): option for option in BEFORE}
    for word in before:
        name, given, value = word.partition("=")
        if name not in befores:
            return f"no word {name} before a verb"
        if given and befores[name].kind == "flag":
            return f"{name} takes no value"
        refused = _aw_takes(befores[name], value)
        if refused:
            return refused
    longs: dict[str, Option | None] = {option.long: option for option in verb.options if option.long}
    if verb.changes:
        longs["detach"] = None  # the parser gives it to a verb whose run is a job: a flag
    shorts = {option.short: option for option in verb.options if option.short}
    took_its_one_word = False
    i = 0
    while i < len(words):
        raw = words[i]
        word = raw.rstrip(".,:;")
        if word.startswith("#"):
            return None  # a comment
        if word.startswith("--"):
            name, given, value = word[2:].partition("=")
            if name not in longs:
                return f"no option --{name}"
            option = longs[name]
            if option is None or option.kind in ("flag", "counted"):
                if given:
                    return f"--{name} takes no value"
            else:
                if not given and i + 1 < len(words):
                    i += 1
                    raw = words[i]
                    value = raw.rstrip(".,:;")
                refused = _aw_takes(option, value)
                if refused:
                    return refused
        elif re.fullmatch(r"-[a-z]+", word):
            option = shorts.get(word[1])
            if option is None or (len(word) > 2 and (option.kind != "counted" or set(word[1:]) != {option.short})):
                return f"no option {word}"
            if option.kind != "counted" and i + 1 < len(words):
                i += 1
                raw = words[i]
                refused = _aw_takes(option, raw.rstrip(".,:;"))
                if refused:
                    return refused
        elif re.fullmatch(r"[A-Z][A-Z_]*=\S*", word):
            return f"{word} after the verb: a setting for one run is --set name=value"
        elif verb.words is None or verb.words.field == "extra" or took_its_one_word:
            # A word after a verb that takes none, refuses any, or has its one: a second verb, or prose.
            if word in VERBS:
                return f"{word} is a second word, which aw {verb.name} refuses: run one verb at a time"
            return None
        elif _placeholder(word) or full(verb.words.pattern or "text", word):
            took_its_one_word = not verb.words.plural
        else:
            return None  # prose
        # A word that ends a sentence or a clause ends the command: what follows is prose.
        if raw != raw.rstrip(".,:;"):
            return None
        i += 1
    return None


def test_every_aw_command_named_is_one_the_table_accepts() -> None:
    problems = [
        f"{source}:{line}: aw {' '.join([*before, verb, *words])} - {problem}"
        for name, text in _aw_sources()
        for source, line, before, verb, words in _aw_commands_in(text, name)
        if (problem := _aw_problem(before, VERBS[verb], words))
    ]
    assert problems == [], "\n".join(problems)


def test_the_aw_check_catches_what_it_is_for() -> None:
    deploy, status, help_, init = VERBS["deploy"], VERBS["status"], VERBS["help"], VERBS["init"]
    assert _aw_problem([], deploy, ["alpha", "--tags", "claude_code", "--check"]) is None
    assert _aw_problem([], deploy, ["alpha", "-t", "claude_code", "-vvv", "--set", "vm_cores=4", "--detach"]) is None
    assert _aw_problem(["--attended=1"], deploy, ["alpha"]) is None
    assert _aw_problem(["--no-lock"], deploy, ["alpha"]) == "no word --no-lock before a verb"
    assert _aw_problem([], deploy, ["alpha", "--type", "configure"]) == "no option --type"
    assert _aw_problem([], status, ["--detach"]) == "no option --detach"
    assert _aw_problem(["--run-lock=x"], deploy, []) == "no word --run-lock before a verb"
    assert _aw_problem(["--detached-run=1"], deploy, []) == "--detached-run takes no value"
    assert _aw_problem(["--attended=2"], deploy, []) is not None
    assert _aw_problem([], deploy, ["--only", "configre"]) is not None
    assert _aw_problem([], deploy, ["--cores=0"]) is not None
    assert _aw_problem([], deploy, ["--check=yes"]) == "--check takes no value"
    assert _aw_problem([], deploy, ["-x"]) == "no option -x"
    assert _aw_problem([], deploy, ["-vt"]) == "no option -vt"
    assert "--set name=value" in _aw_problem([], deploy, ["alpha", "TAGS=claude_code"])
    assert _aw_problem([], deploy, ["--tags", "<role>"]) is None
    assert "second word" in _aw_problem([], help_, ["deploy", "login"])
    assert _aw_problem([], help_, ["deploy", "then"]) is None
    assert _aw_problem([], VERBS["logs"], ["0123456789abcdef", "--follow"]) is None
    assert _aw_problem([], init, ["--check", "--no-prompt"]) is None
    assert _aw_problem([], init, ["--migrate"]) == "no option --migrate"
    assert _aw_problem([], init, ["--export=x"]) == "no option --export"
    assert _aw_problem([], init, ["--address", "pve.lan", "and", "then"]) is None
    [(_, _, before, verb, words)] = _aw_commands_in("run `aw --attended=1 deploy alpha --only configure` once")
    assert (before, verb, words) == (["--attended=1"], "deploy", ["alpha", "--only", "configure"])
    assert list(_aw_commands_in("the new engine behind aw is not built; aw from the checkout")) == []
    assert [verb for *_, verb, _ in _aw_commands_in("tools/aw status and aw help deploy")] == ["status", "help"]


RECIPES = "init|install|vault|deploy|code|login|list|destroy|logs|lint|test|docs|vagrant|clean|help"
MAKE = re.compile(
    rf"\bmake ({RECIPES})\b(?![-\w])"
    # A run of make, make's name in a sentence, and a name after a make command: make-code, make_code_dir.
    rf"|\bmake runs?\b|\bruns? `?make\b|(?<![A-Za-z])make[-_]({RECIPES})(?![a-z])"
)
# The variables the Makefile read, which are options now (--tags, --session) or a word (just test unit).
MAKE_VARIABLE = re.compile(
    r"(?<![\w$-])(TYPE|VM_NAME|TAGS|ROLE|PROJECT|SESSION|MOLECULE_ROLES|SCENARIO|HOST|TOKEN_USER|TOKEN_NAME"
    r"|TOKEN_SECRET|TOKEN_SECRET_FILE|GITHUB_USER|STORAGE|BRIDGE|TAILSCALE|PROMPT)="
)
# A justfile line that declares a recipe, whose parameters may share make's names.
SIGNATURE = re.compile(r"^[a-z][a-z-]* .*:$")


def test_no_make_command_is_left() -> None:
    left = [f"{name}:{number}: {line.strip()}" for name, number, line in _lines() if MAKE.search(line)]
    assert left == [], "\n".join(left)
    assert MAKE.search("the one you run `make` on") and MAKE.search("one log per make run")
    assert MAKE.search("bash -lc <script> make-code") and MAKE.search("def test_make_deploy_goes_on():")
    assert not MAKE.search("a make-era worktree") and not MAKE.search("roles_make_it_before_their_roles")


def test_no_make_variable_is_left() -> None:
    # `TAGS=dev_tools` outlived the Makefile on a role's page, and SESSION in --session's refusals: a line
    # that tells the history says whose spelling it was.
    left = [
        f"{name}:{number}: {line.strip()}"
        for name, number, line in _lines()
        if MAKE_VARIABLE.search(line)
        and not re.search(r"\bmake\b", line)
        and not (name == "justfile" and SIGNATURE.match(line))
    ]
    assert left == [], "\n".join(left)
    assert MAKE_VARIABLE.search("`TAGS=dev_tools` runs it alone") and MAKE_VARIABLE.search('VM_NAME="a b"')
    assert not MAKE_VARIABLE.search("just ANSIBLE_ARGS=-vvv deploy") and not MAKE_VARIABLE.search("--host=pve")
    assert not MAKE_VARIABLE.search("AGENT_WAREHOUSE_TOKEN_SECRET=x")


# The targets only an earlier Makefile had, whose names no sentence would put after "just".
REMOVED = [
    "venv",
    "deps",
    "vault-encrypt",
    "vault-edit",
    "logs-clean",
    "ssh-config",
    "claude-login",
    "github-login",
    "tailscale-login",
    "docs-serve",
    "docs-build",
    "syntax",
    "pre-commit",
    "unit",
    "molecule",
    "molecule-scenario",
    "molecule-integration",
    "molecule-provision",
    "vagrant-up",
    "vagrant-destroy",
]
OLD_TARGET = re.compile(rf"\bjust ({'|'.join(map(re.escape, REMOVED))})\b(?![-\w])")


def test_no_target_only_the_makefile_had_is_named() -> None:
    assert not set(REMOVED) & set(_recipes())
    left = [
        f"{name}:{number}: {line.strip()}" for name, number, line in _lines(normalized=True) if OLD_TARGET.search(line)
    ]
    assert left == [], "\n".join(left)
    assert OLD_TARGET.search("run just claude-login alpha") and not OLD_TARGET.search("just unit-ish")
