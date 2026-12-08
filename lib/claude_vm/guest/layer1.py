"""Layer 1's child: one `ansible-playbook` that converges one machine, started as a child of the run in a session of its
own, with a configuration, an inventory and an environment the engine makes and nothing of the caller's (docs/
architecture/engine.md §16.10).

`run(job, target, play, variables_file, ...)` writes two files into the run's directory (runs/rundir.py): the child's
configuration, `layer1.cfg`, and an inventory of one host, `inventory-<identity>.yml`, so that a run over several
machines starts one child a machine, each with an inventory of its own. The configuration names the stdout callback
(`CALLBACK`) and no other, one fork, facts kept under `ansible_facts`, pipelining, the `yaml` inventory plugin alone,
the roles of this checkout or release (`ROLES`), Ansible's home and local temporary files in the run's directory, and
every folder Ansible looks for a plugin or a collection in: the product's own (the callback's, `CALLBACKS`, and the two
filters the roles call, `FILTERS`, a folder of the engine's own beside the callback's that holds them alone - never
today's filter_plugins/, whose filters reach out from this computer - and its one lookup, `LOOKUPS`' aw_secret), and an
empty folder of the run's directory
(`NONE`) for every other kind and for the collections, with Python's path not scanned for collections, so that nothing
under the caller's HOME or under /usr/share/ansible is searched (a vars plugin in ~/.ansible/plugins/vars runs without
being enabled): every module the system play's roles call is ansible.builtin's, so the play needs no Galaxy collection
(tests/unit/test_aw_layer1_ratchet.py). `ssh_args`, the one place ahead of Ansible's own words to ssh, holds `SSH_ARGS`:
public keys and no other way to log in, as the runner offers (Ansible's own `PreferredAuthentications` puts GSSAPI and
host-based first), never Ansible's default, which would put `ControlMaster=auto` ahead of the host's options and make
the child a connection's master. The inventory's one host is named by the machine's identity, `agent-warehouse-<its
SMBIOS UUID>` (a listed machine's `agent-warehouse-machine-<its name>`, card J7), never by a name a person chose,
which is a variable (`NAME_VARIABLE`): a VM named after an inventory host once had today's status send the API token to
the address its own agent reported. Its variables are the address, the
account, `/usr/bin/python3` and `/usr/bin/sudo` by their paths, and the connection exactly as the SSH runner makes it
(`runner.ansible_vars`): its options first, `StrictHostKeyChecking=yes` against the product's own known-hosts file under
the identity, the shared control socket (the master `connections.ensure` opened before) with `ControlMaster=no`, and the
hop only where the target carries one. The child never takes a key at first use: a target whose identity has no key
filed is refused by name before anything starts, with the line that files it (`NoKey`), and so is a first use's target.
The inventory is a source Ansible templates, so a value of it that would open a template is refused, never written. The
variables file is held first to what guest/variables.py writes, since an extra variable outranks the inventory, the
play's own variables and its roles': no `ansible_` name, which would replace the connection's; no name but those the
play takes, from layer 1's own list of each play's (`PLAY_NAMES`, guest/system.py's `NAMES` for the system play), never
a caller's, so that a variables file beside a play with no list is refused; and every string wrapped, so that none is
read as a template.

The child's environment is an allow list (`KEPT`, then the engine's own): `PATH`, `HOME`, `LANG` and `SSH_AUTH_SOCK`
where the caller's environment has them, `ANSIBLE_CONFIG` naming the generated configuration, the untrusted-template
switch at `ignore` (Ansible hands an untrusted template back as its text and never renders it; `error` would fail
every task that reads a machine's output holding `{{`, for no protection more), the number of the events pipe's
descriptor (`EVENTS_VARIABLE`), `ANSIBLE_VERBOSITY` only for a run
given `-v`, the socket the run answers a secret on (`SECRETS_VARIABLE`) only for a run given `become`, the child's own
mark (`CHILD_MARKER`, a random value), by which what it leaves running is found and ended, and the job's
marker, which children.start adds. A run given the become password (`become`, F24) names it in the inventory as the
lookup `ASKED`, for `ansible_become_password` and `common_user_password` alike, and answers the lookup on a socket of
its own directory, or of a short folder of its own where that path is too long for a socket (`_short`), while the child
runs (`_serve`): the password is in no file, word or variable of the child.
Nothing else of the caller's reaches it: no other
`ANSIBLE_*`, no `PYTHON*`, no stdout callback exported. Its command line is the program, `-i` and the inventory, the
variables only as `-e @<file>` (never `key=value`, which splits on whitespace), `--tags` with the parts asked for,
`--check` and `--diff` where asked (`check` asks for both: F21's deep diff, which returns each task's verdict as
guest/events.py makes it), and the play. It is started through children.start as an `ansible` child of the run,
in the run's directory, so that no file of the folder the run was started from is one Ansible finds (a relative path
of a task file is looked for in the working folder too), in a session of its own, so that it has no terminal and a
terminal's Ctrl-C reaches the run alone, which hands it on as SIGINT to the child's group (runs/attached.py); its
standard input is `/dev/null`, and its one pipe is the events', whose write end goes over through start's descriptors
and whose read end the run reads to its end, while the child runs: the product's callback (`CALLBACK`, in `CALLBACKS`,
which only this configuration names) writes each event of the play there as a line of JSON, and guest/events.py hands
each to the run's own `emit` as a `step` event of the machine, keyed by its identity as the run's record keys it, with
the name a person chose beside it, every secret of the run's redaction list (the job's, `Job.redacted`, every secret the
run opened) struck from it. A listener that fails while the child runs ends the child, and its error is raised. What the
child prints on its standard output and error - with the product's callback, Ansible's own words alone: a warning, an
error before a play starts - goes to a file of its own, never the terminal, and its last `MOST` bytes from a line's
start come back, struck and plain the same way, with the exit status and the counts the events gave (`Ended`). However
the call ends, a child still running is ended with its tree (claude_vm.proc); what carries its mark is ended too, and
what may still run is said, unless the child ended by itself and let the events pipe go.

Only tests pass `test_connection`: the host variables of a test-only connection, `local` for a play of one task on a
stand-in machine (tests/unit/aw_machine.py's `layer1_host`) and `community.docker.docker` for a Molecule container,
whose collection the configuration finds in the folder a test gives beside it (`test_collections`), named in the
place of the empty folder; no product code passes either, which tests/unit/test_aw_layer1.py holds. The real roles
never run over `local`: they would run as root on the computer running the tests.

Standard library only; asyncio, tempfile and claude_vm.proc are imported inside the coroutine that starts the child. The
callback, which imports Ansible, runs in
the child alone: nothing here imports it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import shlex
import shutil
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Protocol

from claude_vm import route
from claude_vm.guest import events, image, keys, system
from claude_vm.guest import variables as play_variables
from claude_vm.runs import children, rundir
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import VERBOSITY_MOST, Line
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner

if TYPE_CHECKING:
    import asyncio
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

# The generated configuration's name in the run's directory, and the folder of Ansible's own local_tmp files
# there: one of each for a run, whatever its machines.
CONFIG = "layer1.cfg"
LOCAL_TMP = "ansible-local"
ANSIBLE_HOME = "ansible-home"
# An inventory's name in the run's directory, before the machine's identity: one for each machine of the run.
INVENTORY_PREFIX = "inventory-"
INVENTORY_SUFFIX = ".yml"
# What a machine's inventory name starts with: its identity, agent-warehouse-<its SMBIOS UUID>.
PREFIX = "agent-warehouse-"
# The host variable that carries the name a person chose for the machine, which is never the inventory's name.
NAME_VARIABLE = "aw_name"
# The names each play's variables may hold, by the play: a variables file is given only beside a play listed here, and
# holds its names alone. The system play, the one task that takes a key off (guest/keys.py) and the generalise play
# (guest/image.py). Each list is its play's module's, never a caller's, since a name the play does not take would
# outrank its own variables, its checks' and its roles' for every task.
PLAY_NAMES: Mapping[Path, frozenset[str]] = MappingProxyType(
    {system.PLAY: system.NAMES, keys.PLAY: keys.NAMES, image.GENERALIZE: image.GENERALIZE_NAMES}
)
# The machine's own interpreter and sudo, by their paths: a python3 or a sudo on the account's PATH (~/.local/bin is
# first there) would run as root.
PYTHON = "/usr/bin/python3"
SUDO = "/usr/bin/sudo"
# The stdout callback the configuration names, and no other prints: the product's own, which writes one event a line to
# the events pipe, from its folder beside this module, which only this configuration names.
CALLBACK = "aw_events"
CALLBACKS = Path(__file__).resolve().parent / "ansible" / "callback_plugins"
# The roles of this checkout or release: the folder beside lib/ that holds this module.
ROLES = Path(__file__).resolve().parents[3] / "roles"
# The two filters the roles call, plain_text and sshd_match_spec, in a folder of the engine's own beside the callback's
# that holds them alone: today's filter_plugins/ holds filters that reach out from this computer (proxmox_trust_holds
# opens a connection to the address it is given), which a play could call.
FILTERS = Path(__file__).resolve().parent / "ansible" / "filter_plugins"
LOOKUPS = Path(__file__).resolve().parent / "ansible" / "lookup_plugins"
SECRET_LOOKUP = "aw_secret"
SECRETS_VARIABLE = "AGENT_WAREHOUSE_SECRETS"
BECOME = "become"
ASKED = f"{{{{ lookup('{SECRET_LOOKUP}', '{BECOME}') }}}}"
ASKED_BY = ("ansible_become_password", "common_user_password")
SOCKET_PREFIX = "aw-secrets-"
SOCKET_SUFFIX = ".sock"
SOCKET_MOST = 103
ASK_LINE_MOST = 4096
ASK_SECONDS = 10
# The empty folder of the run's directory that every other plugin folder and the collections' path name, so that none
# of Ansible's defaults under the caller's HOME, or /usr/share/ansible, is searched.
NONE = "ansible-none"
# Each setting of a folder Ansible searches for a plugin of a kind, by its key in the configuration: those not the
# product's own folders name NONE.
PLUGIN_FOLDERS = (
    "action_plugins",
    "become_plugins",
    "cache_plugins",
    "cliconf_plugins",
    "connection_plugins",
    "doc_fragment_plugins",
    "httpapi_plugins",
    "inventory_plugins",
    "library",
    "module_utils",
    "netconf_plugins",
    "strategy_plugins",
    "terminal_plugins",
    "test_plugins",
    "vars_plugins",
)
# What ssh_args holds, ahead of Ansible's own words to ssh: a key, and no other way to log in, as the runner offers.
SSH_ARGS = "-o PreferredAuthentications=publickey -o GSSAPIAuthentication=no -o HostbasedAuthentication=no"

# The caller's variables the child keeps, where the caller's environment has them; every other is left out.
KEPT = ("PATH", "HOME", "LANG", "SSH_AUTH_SOCK")
# The engine's own: the generated configuration, the untrusted-template switch (Ansible's own variable, experimental),
# the events pipe's descriptor, and the verbosity of a run given -v. The switch is at ignore, Ansible's own default,
# pinned: an untrusted template is handed back as its text and never rendered, where error fails every task that reads
# a module's result holding {{ (a machine's own words), for no protection more. guest/variables.py's wrapping, not
# the switch, is what keeps a setting from being a template.
CONFIG_VARIABLE = "ANSIBLE_CONFIG"
UNTRUSTED_VARIABLE = "_ANSIBLE_TEMPLAR_UNTRUSTED_TEMPLATE_BEHAVIOR"
UNTRUSTED = "ignore"
EVENTS_VARIABLE = "AGENT_WAREHOUSE_EVENTS"
VERBOSITY_VARIABLE = "ANSIBLE_VERBOSITY"

# How much of what the child printed comes back: its last 64 KiB, from a line's start, where Ansible says why it
# stopped. How long the events pipe is read once the child has ended: a task worker it left behind holds the pipe's
# write end, and is ended by the mark each child carries, its own.
MOST = 64 * 1024
EVENTS_GRACE = 1.0
CHILD_MARKER = "AGENT_WAREHOUSE_LAYER1"
# §16.10
ENDS = 20
QUIET = 3600.0
QUIET_SAID = (
    "{name}: layer 1 heard nothing of its play for {seconds:g} s, so its child was ended, as a task that hangs on the"
    " machine is."
)
SSH_LOG = "layer1-ssh-{identity}.log"
LOOK = 0.5
LEFT_ENDED = (
    "{name}: layer 1's child left processes running on this computer once it had ended: those that carried its mark"
    " were ended."
)
LEFT_RUNNING = (
    "{name}: something layer 1's child started may still run on this computer: not all it left running once it had"
    " ended was found and ended."
)

# The test-only connections, and the host variables a test's connection may give: its kind, where it reaches, the
# interpreter there, the module's folder there, and become with the stand-in's own sudo.
TEST_CONNECTIONS = ("local", "community.docker.docker")
TEST_HOST_VARIABLES = frozenset(
    {
        "ansible_connection",
        "ansible_host",
        "ansible_user",
        "ansible_python_interpreter",
        "ansible_remote_tmp",
        "ansible_become",
        "ansible_become_exe",
    }
)

# A part asked for with --tags: a role's name, as today's tags are.
_TAG = re.compile(r"[a-z][a-z0-9_]{0,63}")
# What opens a template where Ansible templates a value: an inventory's strings are trusted as templates.
_TEMPLATE = ("{{", "{%", "{#")
# What a path in the configuration may not hold: an ini file's comment, configparser's interpolation, a pathspec's
# separator, a line's end.
_INI_UNSAFE = re.compile(r"[%;#:\x00-\x1f\x7f]")


class Refused(ValueError):
    """A target, a play, a file or a value the layer-1 child does not take, said by what is wrong: the child was not
    started and nothing was written."""


REKEY = (
    "{name}'s SSH host key was filed before, as its record in Proxmox keeps, and neither {known_hosts} here nor the"
    " fleet's vault holds one under {identity}, so no run takes one at first use again: whatever answers at its address"
    " would be trusted. Run {files} on the computer that made it, which puts its key in the vault, copy the fleet's"
    " folder from there in place of this one, then run {line} again. Where nothing holds its key any more (that"
    " computer is gone, or its known-hosts file is lost), read it on the VM's own console (cat"
    " /etc/ssh/ssh_host_ed25519_key.pub), add it to {known_hosts} as one line, {identity} and then the key, and run"
    " {line} again."
)


class NoKey(Refused):
    """A machine whose identity has no host key filed in the product's known-hosts file: the child never takes one, so
    nothing was started."""


@dataclasses.dataclass(frozen=True)
class Ended:
    """How the child ended: its exit status (negative, the signal that ended it); the last MOST bytes it printed, from a
    line's start, secrets struck and made plain (said: Ansible's words, a machine's data, said line by line, one_line);
    and the counts its events gave (guest/events.py's Counts); quiet, where it was ended for saying nothing of its play
    for QUIET seconds, said then ending in QUIET_SAID, or for a login of its play's that waited on the person's agent
    for runner.OPEN seconds, said then ending in runner.NOT_SIGNED's sentence."""

    status: int
    said: str
    counts: events.Counts
    quiet: bool = False


# ---------------------------------------------------------------- what is held before anything starts ----


def _machine(target: object) -> runner.Target:
    """target held to a machine's own: a runner.Target with a machine's identity (a VM's or, since card J7, a listed
    machine's: runner.is_identity), which is the inventory's name, and its key checked strictly, never a first use's."""
    if not isinstance(target, runner.Target):
        raise Refused("layer 1 reaches a machine given as a runner.Target")
    if target.is_host:
        raise Refused("the Proxmox host is no machine of layer 1's: its inventory names one machine by its identity")
    identity = target.identity
    if not runner.is_identity(identity):
        words = runner.IDENTITY_WORDS
        raise Refused(f"an inventory names a machine by its identity, {words}, and {identity!r} is not one")
    if target.first_use:
        raise Refused(
            f"{identity} is a first use's target: layer 1's child checks the key filed for it and never takes one"
        )
    return target


def _name(name: object) -> str:
    """The name a person chose for the machine: one VM name, never several."""
    if not isinstance(name, str) or "," in name or not patterns.full("vm_name", name):
        raise Refused("a machine's name is one VM name: letters, digits, dots, underscores and hyphens")
    return name


def _key_filed(target: runner.Target, name: str, host_flag: str) -> None:
    """NoKey where the known-hosts file target names files no key under its identity (key_filed)."""
    key_filed(target.known_hosts, str(target.identity), name, host_flag)


def key_filed(known_hosts: Path | str | None, identity: str, name: str, host_flag: str, *, keyed: bool = False) -> None:
    """NoKey where the product's known-hosts file at known_hosts files no key under identity: its first connection
    files it, before its first configure, and the line that makes it is said; where its record says a key was filed
    (keyed), no first use takes one again, and REKEY names the fleet's copy. The line is made first, so a host's
    flag the printer would refuse is refused here too. Asked before any connection to a machine; run asks it again."""
    files = Line("deploy", {"names": [name], "only": "provision"}, host_flag=host_flag)
    try:
        printer.line(files.verb, files.values, refused=True, host_flag=files.host_flag)
    except ValueError as error:
        raise Refused(f"the line that files a machine's key cannot be made: {error}") from None
    try:
        if known_hosts is not None and hostkeys.kept(known_hosts, identity):
            return
    except hostkeys.Refused as error:
        raise Refused(str(error)) from None
    if keyed:
        configures = Line("deploy", {"names": [name], "only": "configure"}, host_flag=host_flag)
        filled = {
            "name": name,
            "identity": identity,
            "known_hosts": known_hosts,
            "files": files,
            "line": configures,
        }
        raise NoKey(printer.said(REKEY, filled))
    raise NoKey(
        printer.said(
            "no host key of {identity} is filed in {known_hosts}, and layer 1 never takes one: a machine's key is"
            " filed at its first connection, before its first configure, which {files} makes",
            {"identity": identity, "known_hosts": known_hosts, "files": files},
        )
    )


def _file(path: object, what: str) -> Path:
    """An absolute path to a file that is there."""
    if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
        raise Refused(f"{what} is an absolute path")
    found = Path(path)
    if not found.is_file():
        raise Refused(f"{what}, {found}, is not a file")
    return found


def _variables(path: Path, play: Path) -> Path:
    """The variables file held to what guest/variables.py writes, and to the names play takes (PLAY_NAMES): a variable
    it gives outranks the inventory, the play's own variables and its roles', so none may name the play's connection
    (an ansible_ name) or be any name but the play's, and none of its strings may be read as a template. A play with no
    list takes no variables file."""
    names = PLAY_NAMES.get(play)
    if names is None:
        raise Refused(
            f"{play} takes no variables file: layer 1 holds one to the names of a play it lists alone, the system"
            " play's (guest/system.py's NAMES)"
        )
    try:
        return play_variables.held(path, names)
    except play_variables.Refused as refused:
        raise Refused(str(refused)) from None


def _become(given: object) -> Secret | None:
    """given held as a become password sudo can be given: a Secret of one line, not empty."""
    if given is None:
        return None
    if not isinstance(given, Secret):
        raise Refused("the become password is a Secret, read from the fleet's store")
    value = given.reveal()
    if not value or any(end in value for end in "\n\r\x00"):
        raise Refused("the become password is one line, not empty, as sudo reads it: set the VMs' password again")
    return given


def _tags(tags: object) -> tuple[str, ...]:
    """The parts asked for, each a role's name, each once."""
    if isinstance(tags, (str, bytes)) or not isinstance(tags, Sequence):
        raise Refused("the parts asked for are a list of names")
    if not all(isinstance(tag, str) and _TAG.fullmatch(tag) for tag in tags) or len(set(tags)) != len(tags):
        raise Refused("each part asked for is a role's name, once: lower-case letters, digits and underscores")
    return tuple(tags)


def _flag(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise Refused(f"{what} is True or False")
    return value


def _verbosity(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= VERBOSITY_MOST:
        raise Refused(f"the verbosity is a count from 0 to {VERBOSITY_MOST}, as -v to -vvvvv give it")
    return value


def _test_connection(given: object) -> dict[str, object]:
    """A test's own connection held: one of TEST_CONNECTIONS, with no host variable but TEST_HOST_VARIABLES."""
    if given is None:
        return {}
    if not isinstance(given, Mapping) or given.get("ansible_connection") not in TEST_CONNECTIONS:
        raise Refused(f"a test-only connection is one of {', '.join(TEST_CONNECTIONS)}")
    extra = sorted(set(given) - TEST_HOST_VARIABLES)
    if extra:
        raise Refused(f"a test-only connection gives no {', '.join(map(str, extra))}")
    return dict(given)


def _untemplated(variables: Mapping[str, object]) -> None:
    """Refused, naming the variable, where a string of the inventory would open a template: Ansible reads an inventory
    as a trusted source and templates its values."""
    for key, value in variables.items():
        if isinstance(value, str) and any(opener in value for opener in _TEMPLATE):
            raise Refused(f"the inventory's {key} would open a template: a value of an inventory is never one")


def _collections(given: object, test_connection: object) -> Path | None:
    """A test's own folder of collections, where its connection is a collection's: an absolute folder that is there,
    given only beside a test-only connection."""
    if given is None:
        return None
    if test_connection is None:
        raise Refused("a folder of collections is a test's, given only beside a test-only connection")
    if not isinstance(given, (str, Path)) or not Path(given).is_absolute() or not Path(given).is_dir():
        raise Refused("a test's folder of collections is an absolute path to a folder that is there")
    return Path(given)


def _ini(path: Path, what: str) -> str:
    """path as one value of the configuration file: absolute, with no character an ini file or a pathspec reads."""
    value = str(path)
    if not path.is_absolute() or _INI_UNSAFE.search(value) or value != value.strip():
        raise Refused(f"{what}, {value!r}, is an absolute path with no %, ;, #, : or control character in it")
    return value


# ---------------------------------------------------------------- what the child is given ----


def program() -> Path:
    """ansible-playbook of the environment this engine runs in, by its path: never one found on PATH."""
    found = Path(sys.executable).with_name("ansible-playbook")
    if not found.is_file():
        raise Refused(f"there is no ansible-playbook beside {sys.executable}: the environment lacks ansible-core")
    return found


def configuration_text(directory: Path, collections: Path | None = None) -> str:
    """The child's configuration for a run whose directory is directory: every plugin folder named, the product's own or
    NONE there, and the collections' path NONE, or the folder a test gives (test_collections)."""
    none = _ini(directory / NONE, "the empty plugin folder")
    found = none if collections is None else _ini(collections, "the folder of collections")
    return "\n".join(
        [
            "[defaults]",
            f"stdout_callback = {CALLBACK}",
            f"callback_plugins = {_ini(CALLBACKS, 'the callback folder')}",
            f"filter_plugins = {_ini(FILTERS, 'the filter folder')}",
            f"lookup_plugins = {_ini(LOOKUPS, 'the lookup folder')}",
            *(f"{key} = {none}" for key in PLUGIN_FOLDERS),
            f"collections_path = {found}",
            "collections_scan_sys_path = false",
            "forks = 1",
            "inject_facts_as_vars = false",
            f"roles_path = {_ini(ROLES, 'the roles path')}",
            f"home = {_ini(directory / ANSIBLE_HOME, 'the home of Ansible')}",
            f"local_tmp = {_ini(directory / LOCAL_TMP, 'the local temporary folder')}",
            "",
            "[inventory]",
            "enable_plugins = yaml",
            "",
            "[connection]",
            "pipelining = true",
            "",
            "[ssh_connection]",
            f"ssh_args = {SSH_ARGS}",
            "",
        ]
    )


def host_variables(
    target: runner.Target,
    name: str,
    test_connection: Mapping[str, object] | None = None,
    asked: bool = False,
    log: Path | None = None,
) -> dict[str, object]:
    """The one host's variables: the connection as the SSH runner makes it, over Ansible's own ssh connection, which no
    setting changes (its default, and no variable of the caller's reaches the child), the machine's interpreter and sudo
    by their paths, and the name a person chose; a test's own connection over them, where a test gives one. With log,
    its ssh alone (never sftp or scp) writes its own words there at route.SIGNS (§16.10)."""
    variables: dict[str, object] = {
        **runner.ansible_vars(target),
        **({"ansible_ssh_extra_args": shlex.join(["-v", "-E", str(log)])} if log is not None else {}),
        "ansible_python_interpreter": PYTHON,
        "ansible_become_exe": SUDO,
        NAME_VARIABLE: name,
    }
    variables.update(_test_connection(test_connection))
    _untemplated(variables)
    if _flag(asked, "asked"):
        variables.update(dict.fromkeys(ASKED_BY, ASKED))
    return variables


def inventory_document(
    target: runner.Target,
    name: str,
    test_connection: Mapping[str, object] | None = None,
    asked: bool = False,
    log: Path | None = None,
) -> dict[str, object]:
    """The inventory of one host, named by target's identity; where asked, the become password and the role's copy of
    it are each the run's lookup (ASKED), never a value; log, host_variables'."""
    return {"all": {"hosts": {str(target.identity): host_variables(target, name, test_connection, asked, log)}}}


def environment(
    env: Mapping[str, str], config: Path, events: int, verbosity: int = 0, secrets: Path | None = None
) -> dict[str, str]:
    """The child's environment: KEPT's variables where env has them, then the engine's own. The job's marker is
    children.start's to add."""
    if not isinstance(env, Mapping):
        raise Refused("the run's environment is a mapping of names to values")
    built = {name: env[name] for name in KEPT if isinstance(env.get(name), str)}
    built[CONFIG_VARIABLE] = str(config)
    built[UNTRUSTED_VARIABLE] = UNTRUSTED
    built[EVENTS_VARIABLE] = str(events)
    if _verbosity(verbosity):
        built[VERBOSITY_VARIABLE] = str(verbosity)
    if secrets is not None:
        built[SECRETS_VARIABLE] = str(secrets)
    return built


def argv(
    inventory: Path,
    play: Path,
    variables_file: Path | None = None,
    tags: Sequence[str] = (),
    check: bool = False,
    diff: bool = False,
) -> list[str]:
    """The child's command line: the program, its inventory, the variables only as -e @<file>, the parts asked for,
    check mode and its diff where asked, and the play."""
    words = [str(program()), "-i", str(_file(inventory, "the inventory"))]
    if variables_file is not None:
        words += ["-e", f"@{_file(variables_file, 'the variables file')}"]
    if _tags(tags):
        words += ["--tags", ",".join(tags)]
    if _flag(check, "check"):
        words.append("--check")
    if _flag(diff, "diff"):
        words.append("--diff")
    return [*words, str(_file(play, "the play"))]


def _write(path: Path, content: str) -> None:
    """content written to path at 0600, whole: a file of its own beside it, never through a link, then put in place."""
    staged = path.with_name(f".{path.name}.writing")
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as out:
            descriptor = -1
            out.write(content)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    os.replace(staged, path)


def _directory(job: Job) -> Path:
    made = rundir.made(job)
    if made is None:
        raise Refused(f"job {job.id} has no run directory, where layer 1's files go: rundir.make")
    return made


# ---------------------------------------------------------------- the child ----


class _Peer(Protocol):
    def getsockopt(self, level: int, option: int, size: int, /) -> bytes: ...


def _peer_user(connected: _Peer) -> int | None:
    """The user of the process at a Unix socket's other end, by the system's own word: SO_PEERCRED's on Linux,
    LOCAL_PEERCRED's xucred on macOS; None where neither is there."""
    import socket
    import struct

    if hasattr(socket, "SO_PEERCRED"):
        credentials = connected.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", credentials)[1]
    if sys.platform == "darwin":
        return struct.unpack_from("=II", connected.getsockopt(0, 1, 76))[1]
    return None


def _short(job: Job, path: Path) -> tuple[Path, Path | None]:
    """The socket's path: path where it fits SOCKET_MOST bytes, else its name in a folder of the run's own made at 0700
    in rundir.FALLBACK, named for job, with that folder, which the caller removes."""
    import tempfile

    if len(os.fsencode(path)) <= SOCKET_MOST:
        return path, None
    folder = Path(tempfile.mkdtemp(prefix=f"{SOCKET_PREFIX}{job.id}-", dir=rundir.FALLBACK))
    os.chmod(folder, 0o700)
    return folder / path.name, folder


async def _serve(path: Path, declared: Mapping[str, Secret]):
    """A server on a Unix socket at path, 0600 in the run's 0700 directory, that answers each connection of the run's
    own user with one line of JSON: the value of the secret of declared it names, or why not; any other is refused."""
    import asyncio

    if len(os.fsencode(path)) > SOCKET_MOST:
        raise Refused(f"the folder {path.parent} is too long a path for a socket in it, past {SOCKET_MOST} bytes")

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), ASK_SECONDS)
            if _peer_user(writer.get_extra_info("socket")) != os.getuid():
                said: dict[str, str] = {"refused": "the run answers its own user alone"}
            else:
                asked = json.loads(line)
                name = asked.get("name") if isinstance(asked, dict) else None
                held = declared.get(name) if isinstance(name, str) else None
                said = (
                    {"value": held.reveal()}
                    if held is not None
                    else {"refused": "the run answers a name it declared for this child alone"}
                )
            writer.write(json.dumps(said).encode() + b"\n")
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    server = await asyncio.start_unix_server(answer, path=str(path), limit=ASK_LINE_MOST)
    os.chmod(path, 0o600)
    return server


def _end_marked(mark: str) -> tuple[tuple[int, ...], bool]:
    """What carries the child's mark ended (proc.carrying, proc.end_left) and read again, ENDS ends at most, until a
    read finds none: the pids ended, and whether something may still run, where no read said none."""
    from claude_vm import proc

    ended: list[int] = []
    for _ in range(ENDS):
        try:
            found = proc.carrying(CHILD_MARKER, mark)
        except proc.Blind:
            found = None
        if not found:
            return tuple(ended), found is None
        ended += [each for each in proc.end_left(found) if each not in ended]
    return tuple(ended), True


async def _left(heeding: asyncio.Future[events.Counts], mark: str) -> tuple[tuple[int, ...], bool]:
    """The child gone, ended by a signal or the events pipe still held after the grace: what carries its mark ended
    (_end_marked), and whether something may still run, the pipe held a grace after that too. The pids ended, and
    that."""
    import asyncio

    ended, running = await asyncio.to_thread(_end_marked, mark)
    try:
        await asyncio.wait_for(asyncio.shield(heeding), EVENTS_GRACE)
    except TimeoutError:
        return ended, True
    return ended, running


class _Login:
    """The log of the ssh the child's play runs, one at a time (§16.10)."""

    def __init__(self, path: Path) -> None:
        self.path, self._said, self._since = path, "", 0.0

    def read(self) -> str:
        """The log's last MOST bytes; "" before the first ssh."""
        try:
            with open(self.path, "rb") as log:
                log.seek(max(os.fstat(log.fileno()).st_size - MOST, 0))
                return log.read().decode("utf-8", "replace")
        except FileNotFoundError:
            return ""

    def words(self) -> str:
        """What its last ssh said of a machine it did not reach."""
        return route.login_words(self.read(), False, 0)

    def unsigned(self) -> bool:
        """Whether its last login has waited on the person's agent alone for runner.OPEN seconds."""
        said, now = self.read(), time.monotonic()
        if said != self._said or not route.signing(said):
            self._said, self._since = said, now
        return now - self._since >= runner.OPEN


async def _heeded(
    heard: events.Heard,
    heeding: asyncio.Future[events.Counts],
    waiting: asyncio.Future[int],
    login: _Login | None = None,
) -> str:
    """Why the child is ended: QUIET_SAID where it said nothing of its play for QUIET seconds, counted again from each
    line heard; runner.NOT_SIGNED where a login of its waited on the agent (_Login.unsigned); "" where it ended."""
    import asyncio

    while True:
        left = heard.at + QUIET - time.monotonic()
        if left <= 0:
            return QUIET_SAID
        if login is not None:
            if login.unsigned():
                return runner.NOT_SIGNED
            left = min(left, LOOK)
        done, _ = await asyncio.wait((heeding, waiting), timeout=left, return_when=asyncio.FIRST_COMPLETED)
        if done:
            return ""


def _report(job: Job, machine: runner.Target, name: str, text: str) -> None:
    from claude_vm.engine import report

    report.say(job, str(machine.identity), "configure", text.format(name=name), "")


def _said(printed: IO[bytes], heard: events.Heard) -> str:
    """The last MOST bytes the child printed, from the first line's start among them where they are not all of it,
    so that no secret on one line is cut in two before it is struck; struck and plain as an event's strings are."""
    size = os.fstat(printed.fileno()).st_size
    data = os.pread(printed.fileno(), MOST, max(size - MOST, 0))
    if size > MOST:
        data = data.partition(b"\n")[2]
    return heard.clean(data.decode("utf-8", "replace"), MOST, end=True).strip()


async def run(
    job: Job,
    target: runner.Target,
    play: Path,
    variables_file: Path | None = None,
    *,
    name: str,
    host_flag: str,
    env: Mapping[str, str],
    tags: Sequence[str] = (),
    check: bool = False,
    diff: bool = False,
    verbosity: int = 0,
    started: Callable[[Process], None] | None = None,
    test_connection: Mapping[str, object] | None = None,
    test_collections: Path | None = None,
    become: Secret | None = None,
) -> Ended:
    """play run on target by one ansible-playbook: see _child, whose Ended this is."""
    ended, _ = await _child(
        job,
        target,
        play,
        variables_file,
        name=name,
        host_flag=host_flag,
        env=env,
        tags=tags,
        check=check,
        diff=diff,
        verbosity=verbosity,
        started=started,
        test_connection=test_connection,
        test_collections=test_collections,
        become=become,
    )
    return ended


@dataclasses.dataclass(frozen=True)
class Checked:
    """A run in check mode with its diff: how the child ended, and each task as check mode makes it (events.Checked:
    would change, would not change or not evaluated, with its diff), in the order they started."""

    ended: Ended
    tasks: tuple[events.Checked, ...]


async def check(
    job: Job,
    target: runner.Target,
    play: Path,
    variables_file: Path | None = None,
    *,
    name: str,
    host_flag: str,
    env: Mapping[str, str],
    tags: Sequence[str] = (),
    verbosity: int = 0,
    started: Callable[[Process], None] | None = None,
    test_connection: Mapping[str, object] | None = None,
    test_collections: Path | None = None,
    become: Secret | None = None,
) -> Checked:
    """play run on target as run runs it, with --check and --diff (F21's deep diff, deploy --check's system layer):
    nothing changed on the machine, each task's verdict and diff kept. A diff is written by the callback only in this
    mode and never for a task Ansible censored for no_log, and each is struck of the run's redaction list as every
    event is."""
    ended, heard = await _child(
        job,
        target,
        play,
        variables_file,
        name=name,
        host_flag=host_flag,
        env=env,
        tags=tags,
        check=True,
        diff=True,
        verbosity=verbosity,
        started=started,
        test_connection=test_connection,
        test_collections=test_collections,
        become=become,
    )
    return Checked(ended, heard.checked)


async def _child(
    job: Job,
    target: runner.Target,
    play: Path,
    variables_file: Path | None = None,
    *,
    name: str,
    host_flag: str,
    env: Mapping[str, str],
    tags: Sequence[str] = (),
    check: bool = False,
    diff: bool = False,
    verbosity: int = 0,
    started: Callable[[Process], None] | None = None,
    test_connection: Mapping[str, object] | None = None,
    test_collections: Path | None = None,
    become: Secret | None = None,
) -> tuple[Ended, events.Heard]:
    """play run on target by one ansible-playbook, a child of job's run in a session of its own, with the configuration
    and the inventory written into the run's directory, where it works, and the environment built from env's allow
    list; started(process) called once it runs; each event of the play handed to job's emit as a step event of the
    machine, keyed by target's identity with name beside it, as it comes, every secret of the job's redaction list
    (job.redacted, every secret the run opened) struck from it; its exit status, the end of what it printed, and the
    counts. The configuration names no folder of collections but test_collections, where a test gives it. name is the
    name a person chose for the machine, and host_flag the host a line that names it names (the printer's). A
    variables file holds the names its play takes and no other, from layer 1's own list of the play's (PLAY_NAMES:
    guest/system.py's NAMES for the system play), never a caller's. Everything is held before anything is written or
    started: a target that is no machine's, a first use's, or whose identity has no key filed, a play or a variables
    file that is not there, a variables file beside a play with no list, one that is not what guest/variables.py
    writes or that holds a name the play does not take, a part, a flag or a verbosity that is not one, and a test's
    folder of collections given without a test-only connection, and a become password that is not one. become, where
    given, joins job's redaction list, and the child's become password and common_user_password are each the lookup
    ASKED, answered on a socket of the run's directory (or _short's folder), while the child runs, to the run's own user
    alone (_serve). A
    listener of job's that fails while the child runs ends the child, and its error is raised."""
    import asyncio
    import tempfile

    from claude_vm import proc

    machine = _machine(target)
    name = _name(name)
    _key_filed(machine, name, host_flag)
    play = _file(play, "the play")
    variables = None if variables_file is None else _variables(_file(variables_file, "the variables file"), play)
    tags = _tags(tags)
    check, diff, verbosity = _flag(check, "check"), _flag(diff, "diff"), _verbosity(verbosity)
    if not isinstance(env, Mapping):
        raise Refused("the run's environment is a mapping of names to values")
    become = _become(become)
    if become is not None:
        job.redact(become)
    heard = events.Heard(job, str(machine.identity), name, job.redacted)
    collections = _collections(test_collections, test_connection)
    directory = _directory(job)
    login = _Login(directory / SSH_LOG.format(identity=machine.identity))
    heard.ssh_said = login.words
    document = inventory_document(machine, name, test_connection, become is not None, login.path)
    config = directory / CONFIG
    configuration = configuration_text(directory, collections)
    program()

    with contextlib.suppress(FileExistsError):
        os.mkdir(directory / NONE, 0o700)
    _write(config, configuration)
    inventory = directory / f"{INVENTORY_PREFIX}{machine.identity}{INVENTORY_SUFFIX}"
    _write(inventory, json.dumps(document, indent=2, sort_keys=True) + "\n")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(login.path)
    words = argv(inventory, play, variables, tags, check, diff)

    loop = asyncio.get_running_loop()
    reading, writing = os.pipe()
    pipe = process = transport = server = folder = None
    returned = False
    mark = os.urandom(8).hex()
    asking = directory / f"{SOCKET_PREFIX}{os.urandom(8).hex()}{SOCKET_SUFFIX}"
    tasks: list[asyncio.Future[events.Counts] | asyncio.Future[int]] = []
    try:
        if become is not None:
            asking, folder = _short(job, asking)
            server = await _serve(asking, {BECOME: become})
        given = environment(env, config, writing, verbosity, None if server is None else asking)
        given[CHILD_MARKER] = mark
        with tempfile.TemporaryFile() as printed:
            # The events pipe's write end goes over through start's descriptors: no other is handed. The child works in
            # the run's directory, never the caller's folder, where Ansible looks for a task file a relative path names.
            process = await children.start(
                job,
                words,
                children.SESSION,
                given,
                asyncio.subprocess.DEVNULL,
                printed,
                printed,
                children.ANSIBLE,
                pass_fds=(writing,),
                cwd=directory,
            )
            os.close(writing)
            writing = -1
            pipe, reading = os.fdopen(reading, "rb", buffering=0), -1
            reader = asyncio.StreamReader(limit=events.LINE_MOST)
            transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), pipe)
            heeding = asyncio.ensure_future(heard.read(reader))
            waiting = asyncio.ensure_future(process.wait())
            tasks += [heeding, waiting]
            if started is not None:
                started(process)
            why = await _heeded(heard, heeding, waiting, login)
            quiet = bool(why)
            if quiet:
                proc.end(process.pid)
            elif heeding.done() and not waiting.done():
                # A listener's failure ends the child, in the finally below, and is raised; a pipe at its end, read
                # whole, lets the child end in its own time.
                heeding.result()
            await waiting
            remains: tuple[int, ...] = ()
            running = False
            status = process.returncode
            assert status is not None
            held = False
            try:
                await asyncio.wait_for(asyncio.shield(heeding), EVENTS_GRACE)
            except TimeoutError:
                held = True
            # test: tests/unit/test_aw_layer1.py::test_a_sigkill_of_the_child_ends_what_carries_its_mark
            if held or status < 0:
                remains, running = await _left(heeding, mark)
            if remains or running:
                _report(job, machine, name, LEFT_RUNNING if running else LEFT_ENDED)
            returned = True
            said = _said(printed, heard)
            if why == runner.NOT_SIGNED:
                unsigned = route.UNSIGNED.format(seconds=runner.OPEN)
                said = f"{said}\n{runner.ended_at_once(name, machine.address, unsigned)}.".strip()
            elif quiet:
                said = f"{said}\n{QUIET_SAID.format(name=name, seconds=QUIET)}".strip()
            return Ended(status, said, heard.counts, quiet), heard
    finally:
        # The pipe's reading and the wait for the child, where the call ends before them.
        unfinished = [task for task in tasks if not task.done()]
        for task in unfinished:
            task.cancel()
        if unfinished:
            await asyncio.wait(unfinished)
        # However the call ends - cancelled, started raising - nothing the child started is left running.
        if process is not None and not returned:
            if process.returncode is None:
                proc.end(process.pid)
            # test: tests/unit/test_aw_layer1.py::test_a_call_cancelled_once_its_child_was_killed_ends_what_it_left
            if _end_marked(mark)[1]:
                with contextlib.suppress(Exception):
                    _report(job, machine, name, LEFT_RUNNING)
            await process.wait()
        if transport is not None:
            transport.close()
        elif pipe is not None:
            pipe.close()
        if server is not None:
            server.close()
            await server.wait_closed()
            with contextlib.suppress(FileNotFoundError):
                os.unlink(asking)
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        for left in (reading, writing):
            if left >= 0:
                os.close(left)
