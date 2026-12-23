"""The helper as one script for a machine's standard input: its sources packed after a mark, each defined in memory
under the name it is imported by, then its dispatcher handed a verb (docs/architecture/engine/10-guest.md §16.10).

The helper is one program for the machine's own `python3`, held to Python 3.10 and to the standard library, sent
whole on standard input at each use, where `BOOTSTRAP`, the one word on the command line, reads it; `installed()` is the
same sources as one program configure installs at `INSTALLED`, which reads `entry()`'s frame under a bound and a
limit and runs the verb its command line names, its probe the held one (cards F9, L14; §16.10).
The script has a marked end (`frame`): a line of its own, `MARK` and the script's length in bytes, after a newline,
then that many bytes. The bootstrap first prints `STARTED`, a line of its own, so that its caller knows the machine's
Python ran (and so that `sudo` let it); then it reads standard input a line at a time up to the mark's line, reads
exactly the script's length, and executes it. What comes before the mark's line - a line that `sudo -S` was handed and
left there, a password's - is read and dropped, never executed or said back: the mark's line is the whole of a line,
and a line in front of it holds a newline only at its end. What comes after the script is the verb's own standard
input, read on from where the bootstrap stopped (`sys.stdin.buffer`), never compiled with the script. The verb, its
words and what it is asked travel inside the script as JSON, never on a command line.

Its sources are read by `sources()` and `installed()` alone, through `_files()`, every one from `guest/helper/`, this
package's own folder, found from this module's own place, never the working directory. A release is a checkout of a
signed tag, so it holds the same files. A verb's sources keep the names a module of Ansible's imported them by,
`ansible.module_utils.<name>` for what the modules share, so each runs on a machine as it did. A script packs its own
verb's sources alone: the probe's five for `probe`, and for a verb of the helper's own files (`OWN`: `clones`, the
checkouts' writer, `export`, a save's list, `present`, layer 1's states, the adoption marker's four (its read, write
and removal, and layer 1's base read), an account's key lines' four, and the four of Claude's sign-in kept on the
machine, the add-on's, and the accounts' six), that file, after what it imports (`NEEDS`: the key lines'
reading half, `keylines_read.py`, which the account's verbs read too, and the marker's, `marker_read.py`, both of
which the probe carries too; and the walk from `/` to a folder of root's, `walk.py`, that the marker's verbs and the
run lock's share), so that the probe's script, held to reads, carries no writer. run-hold reads its standard input's
descriptor itself (`select`), below the bootstrap's buffer: nothing is sent after its script until its first answer.
The script defines `ansible` and `ansible.module_utils` as empty modules, each source put in `sys.modules` before the
one that imports it, so the probe's own imports resolve on a machine with no Ansible.

`reach.probe_script`, status's bundler of the probe for aw status, is not this module's: the two live side by side,
held to the same document by `tests/unit/test_aw_guest_helper.py`.

Standard library only; nothing is read when this module is imported.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
# The helper's own files, in this package.
HELPER = Path(__file__).resolve().parent / "helper"
# What the script's own line starts with, the script's length in bytes after it: `#!agent-warehouse-helper 49152`.
MARK = "#!agent-warehouse-helper"
# The mark's line as the bootstrap reads it, the whole of a line: a length of one to nine digits.
LINE = rb"#!agent-warehouse-helper ([0-9]{1,9})\n"
# The most bytes a script's length says.
MOST = 999_999_999
# The line the bootstrap prints first, before it reads anything: the machine's Python ran. A JSON document, as every
# line a verb prints is.
STARTED = '{"helper": "started"}'
# What the machine's python3 is given on its command line, -I and -B before it (command): STARTED printed; standard
# input read a line at a time up to the mark's line, then exactly the length it says, executed; anything else, one line
# on standard error and exit status 2, nothing executed. The rest of standard input is the verb's.
BOOTSTRAP = (
    "import re, sys; "
    f"sys.stdout.write({STARTED!r} + chr(10)); sys.stdout.flush(); "
    "b = sys.stdin.buffer; "
    f"m = next(filter(None, map(re.compile({LINE!r}).fullmatch, iter(b.readline, b''))), None); "
    "s = b.read(int(m.group(1))) if m else b''; "
    "m and len(s) == int(m.group(1)) and s "
    "or (sys.stderr.write('helper: no whole script on standard input' + chr(10)), "
    "sys.exit(2)); "
    "exec(compile(s, '<helper>', 'exec'))"
)
# The machine's own interpreter, by its path.
PYTHON = "/usr/bin/python3"
# §16.10
FLOOR = (3, 10)
BELOW = 3
BELOW_KEY = "python"
VERSION_PARTS = 3
FLOOR_REFUSAL = (
    f"if sys.version_info < {FLOOR!r}:\n"
    f"    sys.stdout.write(json.dumps({{{BELOW_KEY!r}: list(sys.version_info[:{VERSION_PARTS}])}}) + chr(10))\n"
    f"    sys.exit({BELOW})\n"
)
# The modules the probe's sources are imported from, defined empty: no Ansible is on a machine for them.
PACKAGES = ("ansible", "ansible.module_utils")
# The probe's sources, as their modules name them, in the order the script defines them: each imports only those
# before it.
PROBE = ("agent_warehouse", "git_checkouts", "keylines_read", "marker_read", "status_probe")
# The name the script defines the dispatcher (helper/main.py) under, and calls last.
DISPATCHER = "helper"
# The verbs whose sources are the helper's own files, each by its verb: the file of this package and the name the
# script defines it under, the one the dispatcher's VERBS gives. Each script packs its own verb's sources alone, so that
# the probe's script, which aw status's rule holds to reads, carries no writer.
OWN = {
    "clones": ("clones.py", "clones"),
    "export": ("export.py", "export"),
    "present": ("present.py", "present"),
    "marker-read": ("marker.py", "marker"),
    "marker-write": ("marker.py", "marker"),
    "marker-remove": ("marker.py", "marker"),
    "marker-look": ("marker.py", "marker"),
    "marker-swap": ("marker.py", "marker"),
    "marker-drop": ("marker.py", "marker"),
    "base-read": ("marker.py", "marker"),
    "keylines-connection": ("keylines.py", "keylines"),
    "keylines-files": ("keylines.py", "keylines"),
    "keylines-list": ("keylines.py", "keylines"),
    "keylines-remove": ("keylines.py", "keylines"),
    "keylines-add": ("keylines.py", "keylines"),
    "keylines-only": ("keylines.py", "keylines"),
    "signin-start": ("signin.py", "signin"),
    "signin-complete": ("signin.py", "signin"),
    "signin-end": ("signin.py", "signin"),
    "signin-watch": ("signin.py", "signin"),
    "run-hold": ("runlock.py", "runlock"),
    "account-make": ("account.py", "account"),
    "account-keys": ("account.py", "account"),
    "account-end": ("account.py", "account"),
    "account-drop": ("account.py", "account"),
    "bootstrap-make": ("account.py", "account"),
    "sessions-end": ("account.py", "account"),
    "reader-make": ("account.py", "account"),
    "reader-drop": ("account.py", "account"),
}
# §16.10
WITH_PROBE = frozenset({"present"})
# §16.10
NEEDS = {
    "keylines": ("keylines_read",),
    "marker": ("marker_read", "walk"),
    "runlock": ("walk",),
    "account": ("keylines_read",),
}
MODULES = {
    "claude_config_info": ("agent_warehouse",),
    "claude_config_carry": ("agent_warehouse",),
    "claude_sessions_info": ("agent_warehouse",),
    "claude_sessions_copy": ("agent_warehouse",),
    "git_checkouts_info": ("agent_warehouse", "git_checkouts"),
    "git_sync_info": ("agent_warehouse", "git_checkouts", "git_sync"),
    "git_sync_apply": ("agent_warehouse", "git_checkouts", "git_sync"),
}
BASIC = "ansible.module_utils.basic"
# §16.10
VERBS = (*MODULES, "probe", *OWN)
INSTALLED = "/usr/local/lib/agent-warehouse/helper"
# test: tests/unit/test_aw_guest_helper.py::test_the_installed_program_reads_under_a_bound_and_a_limit
INSTALLED_SECONDS = 20
BEFORE_MOST = 1 << 16
ENTRY_MOST = 1 << 24
HELD_ARGV = 4
HELD = "held"
INSTALLED_RUN = (
    "import json, re, signal, sys, types\n"
    f"signal.alarm({INSTALLED_SECONDS})\n"
    f"sys.stdout.write({STARTED!r} + chr(10)); sys.stdout.flush()\n"
    "b, m, n = sys.stdin.buffer, None, 0\n"
    f"for line in iter(lambda: b.readline({BEFORE_MOST + 1}), b''):\n"
    "    n += len(line)\n"
    f"    m = None if n > {BEFORE_MOST} else re.fullmatch({LINE!r}, line)\n"
    f"    if m or n > {BEFORE_MOST}:\n"
    "        break\n"
    f"s = b.read(int(m.group(1))) if m and int(m.group(1)) <= {ENTRY_MOST} else b''\n"
    "signal.alarm(0)\n"
    f"argv = len(sys.argv) == 2 or len(sys.argv) == {HELD_ARGV} and sys.argv[1] == 'probe'\n"
    "try:\n"
    "    words, asked = json.loads(s.decode()) if m and len(s) == int(m.group(1)) and argv else 0\n"
    "except (TypeError, ValueError):\n"
    "    words = None\n"
    "if not isinstance(words, list):\n"
    "    sys.stderr.write('helper: no verb, or no whole entry on standard input' + chr(10))\n"
    "    sys.exit(2)\n"
)


def _files(verb: str) -> dict[str, Path]:
    probe = {f"ansible.module_utils.{name}": HELPER / f"{name}.py" for name in PROBE}
    if verb in OWN:
        file, name = OWN[verb]
        packed = {**probe} if verb in WITH_PROBE else {}
        packed.update({f"ansible.module_utils.{need}": HELPER / f"{need}.py" for need in NEEDS.get(name, ())})
        packed[name] = HELPER / file
    elif verb in MODULES:
        packed = {BASIC: HELPER / "basic.py"}
        for name in MODULES[verb]:
            packed[f"ansible.module_utils.{name}"] = HELPER / f"{name}.py"
        packed[verb] = HELPER / f"{verb}.py"
    else:
        packed = probe
    packed[DISPATCHER] = HELPER / "main.py"
    return packed


def sources(verb: str = "probe") -> dict[str, str]:
    """Every source the script for verb packs, by the module name the script defines it under, in that order: a verb
    of OWN's, its file, after the probe's five for one of WITH_PROBE and its NEEDS; of MODULES', helper/basic.py, its
    module_utils and its module; any other, the probe's five; each read from HELPER, then the dispatcher. OSError
    where one cannot be read."""
    return {name: path.read_text(encoding="utf-8") for name, path in _files(verb).items()}


def _every() -> dict[str, Path]:
    packed: dict[str, Path] = {}
    for verb in VERBS:
        packed.update(_files(verb))
    packed[HELD] = HELPER / f"{HELD}.py"
    packed[DISPATCHER] = packed.pop(DISPATCHER)
    return packed


def installed_from() -> tuple[str, ...]:
    """Each file the installed program is made from, from the checkout's top: this module and every verb's sources."""
    every = (Path(__file__).resolve(), *_every().values())
    return tuple(path.relative_to(CHECKOUT).as_posix() for path in every)


def _literal(value: object) -> str:
    """value as JSON inside a Python string literal: JSON's text is ASCII, and a JSON string is a Python one."""
    return json.dumps(json.dumps(value, allow_nan=False))


def frame(body: str) -> str:
    """body behind its mark's line, as BOOTSTRAP reads it: a newline, MARK and body's length in bytes (UTF-8), a
    newline, then body; ValueError where body is not text, or longer than MOST bytes."""
    if not isinstance(body, str):
        raise ValueError("the helper's script is text")
    length = len(body.encode("utf-8"))
    if length > MOST:
        raise ValueError(f"the helper's script is at most {MOST} bytes")
    return f"\n{MARK} {length}\n{body}"


def script(entry: Sequence[str], asked: object) -> str:
    """The helper as one text for a machine's standard input, run by BOOTSTRAP: its mark's line (frame), a Python
    older than FLOOR refused (FLOOR_REFUSAL), each of the verb's sources() defined in memory under its name, then the
    dispatcher handed entry, the verb and its words, and asked, what the verb is given, both as JSON. ValueError where
    entry is not a verb and words, or asked is not JSON."""
    if isinstance(entry, str) or not isinstance(entry, Sequence) or not entry:
        raise ValueError("the helper's entry is a list of words, the verb first")
    if not all(isinstance(word, str) for word in entry):
        raise ValueError("each word of the helper's entry is text")
    try:
        words, given = _literal(list(entry)), _literal(asked)
    except (TypeError, ValueError) as error:
        raise ValueError(f"what the helper is asked is JSON: {error}") from None
    called = _called(f"json.loads({words})", f"json.loads({given})")
    return frame(f"import json, sys, types\n{FLOOR_REFUSAL}{_defined(sources(entry[0]))}{called}")


def _defined(packed: dict[str, str]) -> str:
    listed = _literal(list(packed.items()))
    return (
        "def _module(name, source):\n"
        "    module = types.ModuleType(name); sys.modules[name] = module\n"
        "    exec(compile(source, name, 'exec'), module.__dict__); return module\n"
        f"for _name in {PACKAGES!r}:\n"
        "    _module(_name, '')\n"
        f"for _name, _source in json.loads({listed}):\n"
        "    _module(_name, _source)\n"
    )


def _called(entry: str, asked: str, installed: bool = False) -> str:
    held = ", installed=True" if installed else ""
    return f"sys.exit(sys.modules[{DISPATCHER!r}].main({entry}, {asked}{held}))\n"


def installed(seconds: int = INSTALLED_SECONDS) -> str:
    """The helper as one program to install at INSTALLED, every verb's sources in it: run as `python3 -I -B <it>
    <verb>`, it prints STARTED, reads `entry(words, asked)`'s frame within BEFORE_MOST and ENTRY_MOST bytes and seconds,
    refuses a Python older than FLOOR as script() does, and runs the verb; `probe <account> <folder>`, the held probe
    (helper/held.py). OSError where a source cannot be read."""
    every = {name: path.read_text(encoding="utf-8") for name, path in _every().items()}
    called = _called("sys.argv[1:] + words", "asked", installed=True)
    run = INSTALLED_RUN.replace(f"signal.alarm({INSTALLED_SECONDS})", f"signal.alarm({int(seconds)})", 1)
    return f"#!{PYTHON} -IB\n{run}{FLOOR_REFUSAL}{_defined(every)}{called}"


def pinned(seconds: int = INSTALLED_SECONDS) -> str:
    """The held probe as the script a reader's gate pins (guest/reader.py): the probe's sources and helper/held.py,
    its words the line's, its input after it on standard input, read within seconds; one text for every machine and run
    of a release."""
    packed = {f"ansible.module_utils.{name}": HELPER / f"{name}.py" for name in PROBE}
    packed[HELD] = HELPER / f"{HELD}.py"
    sources = {name: path.read_text(encoding="utf-8") for name, path in packed.items()}
    called = f"sys.exit(sys.modules[{HELD!r}].run(sys.argv[1:], {int(seconds)}))\n"
    return f"import json, sys, types\n{FLOOR_REFUSAL}{_defined(sources)}{called}"


def pinned_digest() -> str:
    """The SHA-256 of pinned(), as hexadecimal: the digest a reader's gate pins for this release."""
    return hashlib.sha256(pinned().encode("utf-8")).hexdigest()


def installed_digest() -> str:
    """The SHA-256 of installed(), as hexadecimal."""
    return hashlib.sha256(installed().encode("utf-8")).hexdigest()


def entry(words: Sequence[str], asked: object) -> str:
    """What the installed program reads on standard input for a verb: words and asked as one JSON document, framed.
    ValueError where they are not JSON."""
    try:
        return frame(json.dumps([list(words), asked], allow_nan=False))
    except (TypeError, ValueError) as error:
        raise ValueError(f"what the helper is asked is JSON: {error}") from None


def command(python: str = PYTHON, installed: str | None = None, verb: str = "") -> list[str]:
    """What runs the script on a machine, its text on standard input: python, isolated and writing no bytecode, given
    BOOTSTRAP; or, with installed, the program installed there, given verb."""
    if installed is not None:
        return [python, "-I", "-B", installed, verb]
    return [python, "-I", "-B", "-c", BOOTSTRAP]
