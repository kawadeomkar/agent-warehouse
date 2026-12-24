"""The aliases: one SSH alias a VM in the managed SSH config on this computer, so that `ssh alpha` and the editor follow
the VM's address, each block naming the host the VM is on (card G8; docs/architecture/engine/4-engine.md §16.4).

The sequence of 2.x's SSH-config task file in plain code, over the pure functions it called, unchanged:
proxmox.py's `ssh_config_blocks`, `ssh_config_elsewhere` and `ssh_config_prune`, and checks.py's `ssh_alias_refusals`
and `ssh_hostname`. The files (`Files.of`) are under the person's home: the managed file `~/.ssh/agent-warehouse.conf`
(fleet/hosts.py's ALIASES), the person's own `~/.ssh/config`, which gets one `Include` line and nothing else, and the
product's known-hosts file beside them, which each block names.

**A write** (`write`) is refused, nothing written, where a name or an address is not one plain word, or an identity is
not one of this product's (`checks.HOST_KEY_ALIAS_RE`); where a name is one ssh would take for another host
(`checks.ssh_alias_refusals`: an address, a name this computer reaches a host of the fleet by, a dot the person did not
name) or one whose block records another host of the fleet (`ssh_config_elsewhere`), named; where the person's own
config has a `Host` line of the name; where `claude_ssh_options` sets what the block writes itself, or a `Host`, `Match`
or `Include`; and where `claude_ssh_identity_file` is not a path the runner takes (`runner._file`). Fleet-wide (no
name given) a VM of such a name is left out and said, and the rest written. A block holds what ssh reads and one
comment, `# origin: <host>`: `HostName` (the address, or `<name>.<domain>` with `claude_ssh_host_domain` and the route
direct), `User`, a `ProxyJump` where the route gives one, `HostKeyAlias` the VM's identity, `UserKnownHostsFile` the
product's file, `CheckHostIP no`, `UpdateHostKeys no`, `StrictHostKeyChecking` yes (accept-new for a VM with no
identity), `IdentityFile` where set (in double quotes), `ForwardAgent` (`no` unless `claude_ssh_forward_agent`), then
the options as given.
The file is read, its new text worked out and handed to the real ssh, `ssh -G -F <it> <alias>` for each alias written,
from a scratch file of that check's own in the run's directory, and only then written: under its short lock, the file
read again and replaced whole (`store.replace`) only while it is what was read, else worked out again. Then the
`Include`: none where the line is there before the file's first `Host` or `Match` line (where ssh reads it for every
host); otherwise only where `ssh -G -F ~/.ssh/config <first alias>` does not come back with the `HostName` just written,
or no line of the file names the managed file in a spelling ssh reads: one line at its top, ending as the file's first
line does, the rest of the file byte for byte and its mode kept; never where `claude_ssh_config_include` is off, which
says the line to add. The person's file is read with its line endings as they are; the managed file, which the product
writes, with every line ending read as LF, so a CRLF copy's blocks are still found.

**`code`'s alias** (`one`, card G17) is its one VM's, written the same way from the read `code` made, before the
window that goes through it: refused, nothing written, where it is not written.

**A machine machines.yml lists** (card J12; §16.4) has a block of the same form, recording `# origin: machines`
(fleet.LISTED, which no host takes) and `# fleet: <the fleet's ID>`, at its address alone, with its `Port`, its identity
(the vault's key of it filed first, fleet_keys.taken) and its own `vm_ssh_options` (routes.own_options) held as the
runner holds them (`runner._given`) and no `Host`, `Match` or `Include`, never the hop or a jump of
`claude_ssh_options`. Another fleet's such block is refused to a write, as a host's is, and so is any to a VM's; destroy
keeps any. A host's prune never reads one; a fleet-wide run, which reads machines.yml after the VMs' write, removes this
fleet's whose name it no longer lists, and none where that read was refused.

**A removal** (`remove`) takes each named block out, under the same lock, and nothing else; the `Include` stays.
**The prune** (`refresh` with no names) reads the host's listing and its pool, and removes only what `ssh_config_prune`
says: a block of this host's whose VM no longer exists, and one no alias may have; never another host's. What is the
fleet's is engine/fleet.py's `refusal`, pve/ownership.py's one rule, never a tag.

`~/.ssh/known_hosts` is never read or written here, and a VM's key is never filed or removed here: the alias points the
person's own ssh at the product's file, under the VM's identity, where the engine's connections filed it
(ssh/hostkeys.py), and a deleted VM's key stays there. Every ssh is started by runs/children.py's `start`, under a
limit; asyncio is imported where it is used.
"""

from __future__ import annotations

import dataclasses
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from .. import checks, store
from .. import route as hop_rules
from ..fleet import hosts, paths
from ..proxmox import BLOCK_RE, ssh_config_blocks, ssh_config_elsewhere, ssh_config_prune
from ..pve.answers import ProxmoxError
from ..runs.stages import Declared, Stage
from ..schema import patterns
from ..schema.printer import line, said
from ..schema.words import Line
from ..ssh import runner
from ..ssh.resolved import resolved
from ..ssh.runner import SSH_PROGRAM
from ..text import one_line
from ..vendors.transport import TransportError
from . import fleet, fleet_keys, report, routes

if TYPE_CHECKING:
    from ..runs.attached import Context
    from ..runs.job import Job

# deploy --only ssh-config's one stage, as runs/stages.py's DEPLOY labels it: the host's work.
STAGE = "aliases"
DECLARED = Declared("deploy", (Stage(STAGE, "SSH aliases", each_machine=False),))
# NEXT STEPS' matter of every report the aliases say (run/next_steps.py's MATTERS).
MATTER = "aliases"
# §16.11
ELSEWHERE_ALIAS = (
    "The SSH alias of {name} on your computer, where it keeps one, goes at your next {line} there, of any machine the"
    " controller gives you."
)
# A block's markers, as Ansible's blockinfile writes them.
MARK = "agent-warehouse"
# The product's known-hosts file, beside the managed one, and the person's own config.
KNOWN_HOSTS = "agent-warehouse.known_hosts"
USER_CONFIG = "config"
# One plain word of an ssh config; a ProxyJump as route.jump_spec writes one.
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
JUMP = re.compile(r"[A-Za-z0-9_.@:\[\]-]+")
# What the block writes itself, which claude_ssh_options may not set, and what it may make StrictHostKeyChecking.
PINNED = ("hostname", "user", "hostkeyalias", "userknownhostsfile", "checkhostip", "updatehostkeys", "forwardagent",
          "identityfile")  # fmt: skip
BLOCKS = ("host", "match", "include")
STRICTER = ("yes", "ask", "accept-new")
STRICT = "stricthostkeychecking"
JUMPS = ("proxyjump", "proxycommand")
# §16.11
HOP_LINES = (
    ("HostName", ""),
    ("User", ""),
    ("Port", "22"),
    ("ProxyJump", "none"),
    ("CanonicalizeHostname", "no"),
    ("HostKeyAlias", ""),
    ("UserKnownHostsFile", ""),
    ("GlobalKnownHostsFile", "none"),
    ("CheckHostIP", "no"),
    ("UpdateHostKeys", "no"),
    ("StrictHostKeyChecking", "yes"),
    ("KnownHostsCommand", "none"),
    ("VerifyHostKeyDNS", "no"),
    ("IdentityFile", ""),
    ("IdentitiesOnly", "yes"),
    ("IdentityAgent", "none"),
    ("PKCS11Provider", "none"),
    ("BatchMode", "yes"),
    ("ControlPath", "none"),
    ("ForwardAgent", "no"),
    ("ForwardX11", "no"),
    ("PermitLocalCommand", "no"),
    ("RemoteCommand", "none"),
    ("ClearAllForwardings", "yes"),
    ("ServerAliveInterval", "15"),
    ("ServerAliveCountMax", "3"),
)
# §16.4
LISTED = fleet.LISTED
FLEET = re.compile(r"^# fleet: (?P<fleet>\S+)$", re.M)
OF_HOST = "the VM of {origin}"
HOST_S = "{origin}'s VM"
HOST_KEY = checks.HOST_KEY_ALIAS_RE
# The start of the name of each scratch file in the run's directory that ssh validates the managed file's next text
# from: one of its own for each check, so that writes of one run side by side never read or remove each other's.
SCRATCH = "ssh-config-check-"
# The first line of an ssh config's first block: an Include after it is read for the hosts that block matches alone.
BLOCK_START = re.compile(r"\s*(?:host|match)(?:\s|=)", re.I)
# How many times a write is worked out again where the file changed between its read and its write.
TRIES = 5
# The tag the prune's listing gives a VM the fleet owns, or one the pool lists with no name (a node that is down), and
# the pattern ssh_config_prune is handed for it.
OWNED = "owned"
OWNED_PATTERN = r"\Aowned\Z"
# How to reach an alias written: ssh to it, and the editor's window on it, with the workspace it opens where known.
CONNECT = "{name}: ssh {name}   |   {line}"
CONNECT_OPENS = "{name}: ssh {name}   |   {line}   (opens {opens})"


class Refused(Exception):
    """An alias not written, nothing written: why, in one sentence with no "error: " before it."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


@dataclasses.dataclass(frozen=True)
class Files:
    """The managed SSH config, the person's own ssh config and the product's known-hosts file: under the person's home,
    or a test's own folder; and the fleet's state folder, whose locks/ holds each write's short lock."""

    config: Path
    user: Path
    known_hosts: Path
    state: Path

    @classmethod
    def of(cls, environ: Mapping[str, str], state: Path) -> Files:
        """The files under the home environ names (HOME), as fleet/hosts.py's ALIASES names the managed one."""
        managed = paths.user_home(environ).joinpath(*hosts.ALIASES)
        return cls(managed, managed.parent / USER_CONFIG, managed.parent / KNOWN_HOSTS, state)


@dataclasses.dataclass(frozen=True)
class Alias:
    """One VM's alias: its name, its address ("" where a domain names it), the account, its identity
    (agent-warehouse-<SMBIOS UUID>, "" for none), the ProxyJump the route gives it ("" for none), the workspace, for
    the line that says how to connect alone; for a machine machines.yml lists (listed), its port and its own options."""

    name: str
    address: str
    user: str
    identity: str = ""
    jump: str = ""
    workspace: str = ""
    port: int | None = None
    listed: bool = False
    options: Mapping[str, object] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Hop:
    """A jump the aliases go through by its own block (a controller's, §16.11): its name, its address, the account, the
    ID its host key is filed under in its own known-hosts file, and the key it offers first."""

    name: str
    address: str
    user: str
    identity: str
    known_hosts: Path
    key: Path


@dataclasses.dataclass(frozen=True)
class Rules:
    """What a write is held to: the host the VMs are on (origin), the fleet's ID (fleet_id), its other hosts, the names
    this computer reaches a host by, the names given (none: fleet-wide), the settings of the block
    (claude_ssh_config_include, claude_ssh_host_domain where the route is direct, claude_ssh_identity_file,
    claude_ssh_forward_agent, claude_ssh_options), the host's flag a line ends with, the ssh to ask, and the
    environment it is started with."""

    origin: str
    fleet_id: str = ""
    others: tuple[str, ...] = ()
    reached_by: tuple[str, ...] = ("localhost",)
    chosen: tuple[str, ...] = ()
    include: bool = True
    domain: str = ""
    identity_file: str = ""
    forward_agent: bool = False
    options: Mapping[str, object] = dataclasses.field(default_factory=dict)
    host_flag: str = ""
    ssh: str = SSH_PROGRAM
    environ: Mapping[str, str] = dataclasses.field(default_factory=dict, repr=False)

    @property
    def named(self) -> bool:
        """Whether names were given: then a name that cannot be an alias is refused, never left out."""
        return bool(self.chosen)

    @property
    def own_jump(self) -> bool:
        """Whether claude_ssh_options names a jump of the person's own, which takes the hop's place."""
        return any(str(key).lower() in JUMPS for key in self.options)

    @classmethod
    def of(cls, host: fleet.Host, names: Sequence[str], *, through: bool = False) -> Rules:
        """The rules of a run against host with names given; through, whether the route goes through the host, where
        no domain is used: the host's sshd would resolve the name itself."""
        values = {name: value.value for name, value in host.values.items()}
        options = values.get("claude_ssh_options")
        return cls(
            origin=host.name,
            fleet_id=host.fleet.fleet,
            others=tuple(name for name in host.hosts_named if name not in ("localhost", host.name)),
            reached_by=tuple(host.reached_by),
            chosen=tuple(names),
            include=values.get("claude_ssh_config_include") is not False,
            domain="" if through else str(values.get("claude_ssh_host_domain") or ""),
            identity_file=str(values.get("claude_ssh_identity_file") or ""),
            forward_agent=values.get("claude_ssh_forward_agent") is True,
            options=dict(options) if isinstance(options, Mapping) else {},
            host_flag=host.host_flag,
            ssh=str(values.get("ssh_executable") or SSH_PROGRAM),
            environ=dict(host.environ),
        )


@dataclasses.dataclass(frozen=True)
class Written:
    """What a write did: the names written, those left out ({name, why, unnamed}), those whose block records another
    host ({name, origin}), and what became of the Include: added, there, off or none (nothing written)."""

    written: tuple[str, ...] = ()
    left_out: tuple[checks.AliasRefusal, ...] = ()
    theirs: tuple[dict[str, object], ...] = ()
    include: str = "none"


# ------------------------------------------------------------------------------------------- the text ----


def _marked(name: str) -> re.Pattern[str]:
    return re.compile(rf"^# BEGIN {MARK}: {re.escape(name)}\n.*?^# END {MARK}: {re.escape(name)}$\n?", re.M | re.S)


def put(text: str, name: str, body: str) -> str:
    """text with name's block holding body: in its place where it is there, else at the end, as blockinfile puts it."""
    block = f"# BEGIN {MARK}: {name}\n{body}# END {MARK}: {name}\n"
    found = _marked(name).search(text)
    if found:
        return text[: found.start()] + block + text[found.end() :]
    if text and not text.endswith("\n"):
        text += "\n"
    return text + block


def cut(text: str, name: str) -> str:
    """text with name's block taken out, and nothing else."""
    return _marked(name).sub("", text, count=1)


def strictness(alias: Alias, options: Mapping[str, object]) -> str:
    """The StrictHostKeyChecking alias's block writes: yes for a VM its key is checked under the identity of, so that
    the person's own ssh files no key; else the options' own, else accept-new."""
    if alias.identity:
        return "yes"
    given = [str(value) for key, value in options.items() if str(key).lower() == STRICT]
    return given[0] if given else "accept-new"


def hostname(alias: Alias, rules: Rules) -> str:
    """Where alias points: a listed machine's address, else checks.ssh_hostname's answer under the rules' domain."""
    if alias.listed:
        return alias.address
    return checks.ssh_hostname({"name": alias.name, "address": alias.address}, rules.domain)


def options(alias: Alias, rules: Rules) -> list[tuple[str, object]]:
    """The options alias's block writes after its own lines: a listed machine's own first, then claude_ssh_options less
    a jump and less what its own set; a VM's, claude_ssh_options. StrictHostKeyChecking is never among them."""
    if not alias.listed:
        return [(str(key), value) for key, value in rules.options.items() if str(key).lower() != STRICT]
    own = [(str(key), value) for key, value in alias.options.items() if str(key).lower() != STRICT]
    taken = {key.lower() for key, _ in own} | {*JUMPS, STRICT}
    return own + [(str(key), value) for key, value in rules.options.items() if str(key).lower() not in taken]


def body(alias: Alias, rules: Rules, files: Files) -> str:
    """The lines of alias's block, in their order: its origin, then what ssh reads."""
    if alias.listed:
        rules = dataclasses.replace(rules, origin=LISTED)
    lines = [f"# origin: {rules.origin}"] if rules.origin else []
    lines += [f"# fleet: {rules.fleet_id}"] if alias.listed else []
    lines += [f"Host {alias.name}", f"    HostName {hostname(alias, rules)}", f"    User {alias.user}"]
    lines += [f"    Port {alias.port}"] if alias.port is not None else []
    lines += [f"    ProxyJump {alias.jump}"] if alias.jump else []
    lines += [f"    HostKeyAlias {alias.identity}"] if alias.identity else []
    lines += [f"    UserKnownHostsFile {checks.vm_ssh_word(str(files.known_hosts))}", "    CheckHostIP no"]
    lines += ["    UpdateHostKeys no", f"    StrictHostKeyChecking {strictness(alias, rules.options)}"]
    lines += [f"    IdentityFile {checks.vm_ssh_word(rules.identity_file)}"] if rules.identity_file else []
    lines += [f"    ForwardAgent {'yes' if rules.forward_agent else 'no'}"]
    lines += [f"    {key} {value}" for key, value in options(alias, rules)]
    return "".join(f"{each}\n" for each in lines)


def hop_body(hop: Hop) -> str:
    """The lines of hop's block: its ID as its origin, then what ssh reads, none of the person's options among them."""
    given = {
        "HostName": hop.address,
        "User": hop.user,
        "HostKeyAlias": hop.identity,
        "UserKnownHostsFile": checks.vm_ssh_word(str(hop.known_hosts)),
        "IdentityFile": checks.vm_ssh_word(str(hop.key)),
    }
    lines = [f"# origin: {hop.identity}", f"Host {hop.name}"]
    lines += [f"    {key} {given.get(key, value)}" for key, value in HOP_LINES]
    return "".join(f"{each}\n" for each in lines)


def read(path: Path, *, exact: bool = False) -> str | None:
    """path's text, None where there is no file: Refused where it cannot be read. exact (the person's own config), its
    line endings as they are, so a CRLF file is put back byte for byte; else (the managed file, which the product
    writes) every line ending read as LF, so a CRLF copy's blocks are found and the file is written back as LF."""
    try:
        with path.open(encoding="utf-8", newline="" if exact else None) as stream:
            return stream.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"{path} cannot be read ({one_line(str(error), 200)}), so nothing was written") from None


def user_hosts(text: str) -> list[str]:
    """Every name a Host line of the person's config names, several on one line among them."""
    return [word for found in re.findall(r"^\s*Host\s+(.+?)\s*$", text, re.M | re.I) for word in found.split()]


def _spellings(files: Files, environ: Mapping[str, str]) -> list[str]:
    """Each way a line of the person's config may name the managed file that ssh reads as it: its path, ~/... and
    ${HOME}/... under the home, and its bare name beside the person's config."""
    spelled = [str(files.config)]
    home = str(environ.get("HOME") or "").rstrip("/")
    if home and str(files.config).startswith(home + "/"):
        rest = str(files.config)[len(home) :]
        spelled += [f"~{rest}", f"${{HOME}}{rest}"]
    if files.config.parent == files.user.parent:
        spelled.append(files.config.name)
    return spelled


def first(text: str, files: Files, environ: Mapping[str, str]) -> bool:
    """Whether text's first line that is no blank or comment names the managed file in a spelling ssh reads, so that
    every value of its blocks comes before any of the person's (§16.11)."""
    names = "|".join(re.escape(each) for each in _spellings(files, environ))
    for each in text.splitlines():
        if each.strip() and not each.strip().startswith("#"):
            return re.fullmatch(rf"\s*include\s+({names})\s*", each, flags=re.I) is not None
    return False


def ahead(text: str, wanted: str) -> bool:
    """Whether wanted is a line of text before its first Host or Match line, where ssh reads it for every host."""
    for each in text.splitlines():
        if each == wanted:
            return True
        if BLOCK_START.match(each):
            return False
    return False


def included(text: str, files: Files, environ: Mapping[str, str], shown: str, name: str) -> bool:
    """Whether the person's config reaches the managed file: a line of it names the file in a spelling ssh reads, and
    ssh -G of the first alias through it (shown) gives the HostName just written (name)."""
    names = "|".join(re.escape(each) for each in _spellings(files, environ))
    there = re.search(rf"^\s*include\s+({names})\s*$", text, flags=re.M | re.I) is not None
    return there and f"hostname {name}" in shown.splitlines()


# ------------------------------------------------------------------------------------------- ssh -G ----


async def shown(job: Job, rules: Rules, config: Path | str, *destination: str) -> tuple[bool, str, str]:
    """ssh -G -F config, then destination's words, through ssh/resolved.py: whether it answered 0, what it said and its
    standard error."""
    return await resolved(job, rules.ssh, config, rules.environ, *destination)


# ------------------------------------------------------------------------------------------- a write ----


def kept_blocks(text: str) -> list[dict[str, str]]:
    """ssh_config_blocks' {name, origin} of text, each with the fleet's ID its block records (fleet, "" for none)."""
    bodies = [match.group("body") for match in BLOCK_RE.finditer(text)]
    fleets = [found.group("fleet") if (found := FLEET.search(body)) else "" for body in bodies]
    return [{**block, "fleet": each} for block, each in zip(ssh_config_blocks(text), fleets, strict=True)]


def ours(block: Mapping[str, object], rules: Rules) -> bool:
    """Whether block is a listed machine's of this fleet's: recording LISTED and the fleet's ID."""
    return block["origin"] == LISTED and block.get("fleet") == rules.fleet_id


def _whose(block: Mapping[str, object], rules: Rules, *, by: str = OF_HOST) -> str:
    """Whose alias block is, as a sentence says: a host's VM (by), or a listed machine of this fleet's or another's."""
    if block["origin"] != LISTED:
        return by.format(origin=block["origin"])
    return "a machine machines.yml lists" if ours(block, rules) else "a machine another fleet's machines.yml lists"


def _decided(
    aliases: Sequence[Alias], rules: Rules, kept: Sequence[Mapping[str, str]]
) -> tuple[list[Alias], list[checks.AliasRefusal], list[dict[str, object]]]:
    """Which aliases are written, which are left out ({name, why, unnamed}) and which keep another host's block
    ({name, origin}): named, each of those refuses the write instead."""
    refusals = checks.ssh_alias_refusals([{"name": each.name} for each in aliases], list(rules.reached_by),
                                         list(rules.chosen) or None)  # fmt: skip
    vms = {each.name for each in aliases if not each.listed}
    listed = {each.name for each in aliases if each.listed}
    hosts_of = [*rules.others, *([rules.origin] if rules.origin != LISTED else [])]
    theirs: list[dict[str, object]] = [
        block for block in ssh_config_elsewhere(kept, rules.origin, list(rules.others)) if block["name"] in vms
    ]
    theirs += [dict(block) for block in kept if block["origin"] == LISTED and block["name"] in vms]
    theirs += [block for block in ssh_config_elsewhere(kept, LISTED, hosts_of) if block["name"] in listed]
    theirs += [dict(block) for block in kept if block["name"] in listed and block["origin"] == LISTED
               and not ours(block, rules)]  # fmt: skip
    if rules.named and refusals:
        whys = "; ".join(f"{each['name']}: {each['why']}" for each in refusals)
        raise Refused(
            f"Not writing an alias for {', '.join(each['name'] for each in refusals)}: an alias is the VM's name, and"
            f" ssh would take it for another host ({whys}). Rename the VM in Proxmox."
        )
    if rules.named and theirs:
        that = "that name" if len(theirs) == 1 else "those names"
        whose = ", ".join(dict.fromkeys(_whose(block, rules) for block in theirs))
        renames = " ".join(dict.fromkeys(_rename(str(block["name"]) in listed) for block in theirs))
        raise Refused(
            f"Not writing an alias for {', '.join(str(block['name']) for block in theirs)}: the alias of {that} is"
            f" {whose}, as its block in the managed SSH config records, and a name belongs to one machine. {renames}"
        )
    out = {each["name"] for each in refusals} | {block["name"] for block in theirs}
    return [each for each in aliases if each.name not in out], refusals, theirs


def _rename(listed: bool) -> str:
    return "Rename the machine in machines.yml." if listed else "Rename this host's VM in Proxmox."


def _listed_identity(name: str) -> str:
    """The identity a listed machine of that name takes (runner.listed_identity), or "" where its name takes none."""
    try:
        return runner.listed_identity(name)
    except runner.Refused:
        return ""


def _held(aliases: Sequence[Alias], rules: Rules, user_text: str) -> None:
    """Every refusal of a write that reads nothing of the managed file: Refused for the first that holds."""
    unsafe = [
        each.name
        for each in aliases
        if not WORD.fullmatch(each.name)
        or not WORD.fullmatch(each.user)
        or ((each.listed or not rules.domain) and not WORD.fullmatch(each.address))
        or (each.listed and (not each.identity or each.identity != _listed_identity(each.name)))
        or (not each.listed and each.identity and not HOST_KEY.fullmatch(each.identity))
        or (each.jump and not JUMP.fullmatch(each.jump))
        or (each.port is not None and (type(each.port) is not int or not 0 < each.port < 65536))
    ]
    if unsafe:
        named = ", ".join(repr(name) for name in dict.fromkeys(unsafe))
        raise Refused(
            f"Not writing an alias for {one_line(named, 400)}: its name, account, address, port or identity is not one"
            " plain word, and ssh would read the rest as options of its own. The address is what the VM's guest agent"
            " reported, or machines.yml lists."
        )
    if rules.identity_file:
        try:
            runner._file(rules.identity_file, "claude_ssh_identity_file")
        except runner.Refused as refused:
            raise Refused(f"Not writing an alias: {refused}.") from None
    if any(each.listed for each in aliases) and not patterns.full("fleet_id", rules.fleet_id):
        raise Refused("Not writing a listed machine's alias: the fleet's ID, which its block records, is not known.")
    for each in (each for each in aliases if each.listed):
        try:
            runner._given(each.options)
        except runner.Refused as refused:
            raise Refused(f"Not writing an alias for {each.name}: {refused}.") from None
        blocks = [str(key) for key in each.options if str(key).lower() in BLOCKS]
        if blocks:
            raise Refused(
                f"Not writing an alias for {each.name}: its vm_ssh_options set {', '.join(blocks)}, which would start a"
                " block of ssh's own in the managed SSH config, read for every host after it. Take that out of"
                " client.yml's vm_ssh_options for the machine."
            )
    if not all(isinstance(key, str) and runner._OPTION.fullmatch(key) for key in rules.options):
        raise Refused(
            "claude_ssh_options names each option as ssh does: a letter, then letters and digits, with no space or ="
            " in it, which ssh would read as the option's end and the rest as its value. Give the value as the value."
        )
    pinned = [str(key) for key in rules.options if str(key).lower() in PINNED]
    loose = [str(value) for key, value in rules.options.items() if str(key).lower() == STRICT]
    loose = [value for value in loose if value.lower() not in STRICTER]
    if pinned or loose:
        sets = ", ".join(pinned + [f"StrictHostKeyChecking {value}" for value in loose])
        raise Refused(
            f"claude_ssh_options sets {sets}, which the alias block writes itself: agent forwarding is"
            " claude_ssh_forward_agent, and the host key's checking may only be made stricter (yes or ask). Take that"
            " out of claude_ssh_options."
        )
    blocks = [str(key) for key in rules.options if str(key).lower() in BLOCKS]
    if blocks:
        raise Refused(
            f"claude_ssh_options sets {', '.join(blocks)}, which would start a block of ssh's own in the managed SSH"
            " config, read for every host after it. Take that out of claude_ssh_options."
        )
    theirs = set(user_hosts(user_text))
    taken = [each.name for each in aliases if each.name in theirs]
    if taken:
        raise Refused(
            f"your own ssh config already has a Host entry named {', '.join(taken)}, and the alias this project keeps"
            " for a VM is the VM's name. The managed file is included ahead of your own entries, so writing it would"
            " silently override yours. Rename the VM, or rename that entry in your ssh config."
        )


def _hops_held(
    hops: Sequence[Hop], aliases: Sequence[Alias], user_text: str, kept: Sequence[Mapping[str, str]] = ()
) -> None:
    """Every refusal of a hop's block, as _held's of an alias: Refused for the first that holds."""
    taken = {each.name for each in aliases} | set(user_hosts(user_text))
    for hop in hops:
        plain = all(WORD.fullmatch(each) for each in (hop.name, hop.user))
        if not plain or checks.ssh_alias_refusal(hop.name) or not patterns.full("fleet_id", hop.identity):
            raise Refused(
                f"Not writing the jump {one_line(hop.name, 200)}: its name, account or ID is not one plain word, which"
                " ssh would read as options of its own, or its name is one ssh would take for another host."
            )
        if not WORD.fullmatch(hop.address):
            raise Refused(
                f"Not writing the jump {hop.name}: the controller's address {one_line(hop.address, 200)!r} is no name"
                " or IPv4 address, which is all its block takes, and ssh would read the rest as options of its own."
            )
        recorded = [block["origin"] for block in kept if block["name"] == hop.name and block["origin"] != hop.identity]
        if recorded:
            raise Refused(
                f"Not writing the jump {hop.name}: its name's block in the managed SSH config records {recorded[0]},"
                " and a name belongs to one host. Remove that block if its host is gone."
            )
        if hop.name in taken:
            raise Refused(
                f"Not writing the jump {hop.name}: a machine's alias, or a Host entry of your own ssh config, has its"
                " name. Rename that one."
            )
        try:
            runner._file(hop.key, "the jump's key file")
            runner._file(hop.known_hosts, "the jump's known-hosts file")
        except runner.Refused as refused:
            raise Refused(f"Not writing the jump {hop.name}: {refused}.") from None


def swap(path: Path, before: str | None, after: str, *, state: Path, exact: bool = False) -> bool:
    """path replaced whole by after, under its short lock in state's locks/, only while it is still before (None: no
    file): whether it was, read as read reads it (exact). Its folder is made at the folders' mode where it is missing; a
    file made has the files' mode, and one there keeps its own."""
    from ..runs import locks

    path.parent.mkdir(mode=paths.DIR_MODE, parents=True, exist_ok=True)
    with locks.short(state, path):
        if read(path, exact=exact) != before:
            return False
        store.replace(path, after, mode_if_new=paths.FILE_MODE)
    return True


def _scratch(folder: Path, text: str) -> Path:
    """A scratch file of its own in folder, made 0600 by mkstemp, holding text, for ssh to validate: its path."""
    handle, name = tempfile.mkstemp(dir=folder, prefix=SCRATCH)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


async def _validated(job: Job, rules: Rules, text: str, names: Sequence[str]) -> None:
    """text handed to the real ssh as a config of its own, from a scratch file of this check's own in the run's
    directory, removed after, for each alias in names: Refused where ssh refuses it."""
    import asyncio

    from ..runs import rundir

    # path_for holds the job to this process's own and to a run with its directory; the file is mkstemp's.
    check = await asyncio.to_thread(_scratch, rundir.path_for(job, SCRATCH).parent, text)
    try:
        # test: tests/unit/test_aw_back_edges.py::test_no_back_edge_out_of_the_exception_table_skips_a_cleanup
        await _each_shown(job, rules, check, names)
    finally:
        await asyncio.to_thread(check.unlink, missing_ok=True)


async def _each_shown(job: Job, rules: Rules, check: Path, names: Sequence[str]) -> None:
    """Each alias in names read by the real ssh from the config check: Refused at the first ssh refuses."""
    for name in names:
        ok, _, err = await shown(job, rules, check, name)
        if not ok:
            said_back = one_line(err.replace(str(check), "the managed SSH config").strip(), 300) or "nothing"
            raise Refused(
                f"The alias of {name} failed to validate (ssh -G said: {said_back}), so the managed SSH config was"
                " left as it was. Look at claude_ssh_options."
            )


async def write(job: Job, files: Files, aliases: Sequence[Alias], rules: Rules, hops: Sequence[Hop] = ()) -> Written:
    """Each of aliases written into the managed file, with each of hops' blocks, then the Include, as the module says:
    Refused, nothing written, for a refusal. The text is validated in the run's directory (runs/rundir.py), which job's
    run has."""
    import asyncio

    for _ in range(TRIES):
        before = await asyncio.to_thread(read, files.config)
        kept = kept_blocks(before or "")
        chosen, left_out, theirs = _decided(aliases, rules, kept)
        if not chosen:
            return Written((), tuple(left_out), tuple(theirs))
        user_text = await asyncio.to_thread(read, files.user, exact=True) or ""
        _held(chosen, rules, user_text)
        _hops_held(hops, aliases, user_text, kept)
        after = before or ""
        for hop in hops:
            after = put(after, hop.name, hop_body(hop))
        for each in chosen:
            after = put(after, each.name, body(each, rules, files))
        if after != (before or "") or before is None:
            await _validated(job, rules, after, [*(hop.name for hop in hops), *(each.name for each in chosen)])
            if not await asyncio.to_thread(swap, files.config, before, after, state=files.state):
                continue
        include = await _include(job, files, rules, chosen[0], hopped=bool(hops))
        return Written(tuple(each.name for each in chosen), tuple(left_out), tuple(theirs), include)
    raise Refused(f"{files.config} changed under every one of {TRIES} writes, so the aliases were not written")


async def _include(job: Job, files: Files, rules: Rules, alias: Alias, *, hopped: bool = False) -> str:
    """The Include at the top of the person's config, where ssh says it does not reach the managed file yet and the line
    is not there already, or with a hop (hopped) wherever it is not the config's first: added, there, or off."""
    import asyncio

    if not rules.include:
        return "off"
    wanted = f"Include {files.config}"
    for _ in range(TRIES):
        text = await asyncio.to_thread(read, files.user, exact=True)
        if text is not None and hopped:
            if first(text, files, rules.environ):
                return "there"
        elif text is not None:
            if ahead(text, wanted):
                return "there"
            _, out, _ = await shown(job, rules, files.user, alias.name)
            if included(text, files, rules.environ, out, hostname(alias, rules)):
                return "there"
        # The line ends as the file's first line does, so a CRLF file stays one.
        end = "\r\n" if (text or "").partition("\n")[0].endswith("\r") else "\n"
        changed = f"{wanted}{end}" + (text or "")
        if await asyncio.to_thread(swap, files.user, text, changed, state=files.state, exact=True):
            return "added"
    raise Refused(f"{files.user} changed under every one of {TRIES} writes, so its Include line was not added")


async def remove(files: Files, names: Sequence[str]) -> tuple[str, ...]:
    """Each of names' blocks taken out of the managed file, and nothing else: the names whose block was there."""
    import asyncio

    for _ in range(TRIES):
        before = await asyncio.to_thread(read, files.config)
        if before is None:
            return ()
        there = tuple(name for name in dict.fromkeys(names) if _marked(name).search(before))
        after = before
        for name in there:
            after = cut(after, name)
        if not there or await asyncio.to_thread(swap, files.config, before, after, state=files.state):
            return there
    raise Refused(f"{files.config} changed under every one of {TRIES} writes, so no alias was removed")


# ------------------------------------------------------------------------------------------- what is said ----


def _say(ctx: Context, text: str, then: str = "") -> None:
    report.say(ctx, None, MATTER, text, then)


def _again(names: Sequence[str], host_flag: str) -> Line:
    """deploy --only ssh-config, for names or (none) fleet-wide."""
    values: dict[str, object] = {"only": "ssh-config"}
    if names:
        values["names"] = list(names)
    return Line("deploy", values, host_flag=host_flag)


def _line(found: Line) -> str:
    return line(found.verb, found.values, refused=False, host_flag=found.host_flag)


def said_written(ctx: Context, done: Written, rules: Rules, files: Files, aliases: Sequence[Alias]) -> None:
    """What a write says: who keeps another host's alias, who got none and why, how to connect to each alias written,
    and the Include line to add where it is off."""
    if done.theirs:
        listed = "; ".join(
            f"{each['name']} (the alias of that name is {_whose(each, rules, by=HOST_S)})" for each in done.theirs
        )
        mine = {each.name for each in aliases if each.listed}
        renames = " ".join(dict.fromkeys(_rename(str(each["name"]) in mine) for each in done.theirs))
        _say(
            ctx,
            f"No alias for {listed}: a name belongs to one machine, and the alias stays with the one its block"
            f" records. {renames}",
        )
    if done.left_out:
        whys = "; ".join(f"{each['name']} ({each['why']})" for each in done.left_out)
        unnamed = [str(each["name"]) for each in done.left_out if each["unnamed"]]
        renamed = [str(each["name"]) for each in done.left_out if not each["unnamed"]]
        text = (
            f"No alias for {whys}: an alias is the VM's name, and the file ssh reads first would send this computer's"
            " own connections there. The other VMs' aliases are written."
        )
        if unnamed:
            one = len(unnamed) == 1
            text += said(
                " A name with a dot gets its alias only from a run that names it, so that a VM someone else named"
                " github.com never gets one: {line}, if {it} yours. An alias {has} already is left as it was.",
                {
                    "line": _again(unnamed, rules.host_flag),
                    "it": "it is" if one else "they are",
                    "has": "it has" if one else "they have",
                },
            )
        if renamed:
            whom = "it" if len(renamed) == 1 else "them"
            text += f" Rename {', '.join(renamed)} in Proxmox, or ask whoever made {whom}."
        _say(ctx, text, _line(_again(unnamed, rules.host_flag)) if unnamed else "")
    by_name = {each.name: each for each in aliases}
    for name in done.written:
        workspace = by_name[name].workspace if name in by_name else ""
        flag = "" if name in by_name and by_name[name].listed else rules.host_flag
        filled = {"name": name, "line": Line("code", {"name": name}, host_flag=flag), "opens": workspace}
        connect = CONNECT_OPENS if workspace else CONNECT
        _say(ctx, said(connect, filled))
    if done.written and done.include == "off":
        _say(
            ctx,
            f"Not added to {files.user} (claude_ssh_config_include is off). Put this line at its top: Include"
            f" {files.config}",
        )


# ------------------------------------------------------------------------------------------- the workflow ----


def listing(host: fleet.Host) -> list[dict[str, object]]:
    """The host's VMs as ssh_config_prune reads a cluster's listing: each the cluster lists as far as the token may see,
    and each member of the pool, tagged OWNED where engine/fleet.py's refusal says the fleet owns it, or where the pool
    lists it with no name (a node that is down: any block could be its). fleet.Refused where either cannot be read."""
    everyone = fleet.members(host)
    try:
        listed = host.client.resources("vm")
    except (ProxmoxError, TransportError) as error:
        raise fleet.Refused(f"{host.name}'s VMs could not be listed: {fleet.sentence(error)}") from None
    found: dict[int, dict[str, object]] = {}
    for entry in listed:
        if entry.type == fleet.QEMU and entry.vmid is not None:
            found[entry.vmid] = {"type": fleet.QEMU, "vmid": entry.vmid, "name": entry.name or "", "tags": ""}
    for each in everyone:
        found.setdefault(each.vmid, {"type": fleet.QEMU, "vmid": each.vmid, "name": each.name, "tags": ""})
        if not each.name or not fleet.refusal(each):
            found[each.vmid]["tags"] = OWNED
    return list(found.values())


async def _jumps(
    ctx: Context, route: routes.Route | None, machines: Sequence[fleet.Target], rules: Rules
) -> dict[str, str]:
    """Each machine whose alias may be written, by name, with the ProxyJump it gains ("" for none). Direct, or through
    a jump of the person's own in claude_ssh_options, none. Through the host, only once the route's targets returned for
    it (its forward checked), and only for one whose Target takes the hop: one with a jump of its own keeps its own.
    Through a host that cannot be the hop (route None: its login failed), no machine's: said, and nothing written."""
    if route is not None and (not route.through or rules.own_jump):
        return {machine.name: "" for machine in machines}
    if route is None:
        _say(ctx, _unusable_said("the Proxmox host", ""))
        return {}
    jumps: dict[str, str] = {}
    for machine in machines:
        if not machine.address:
            continue
        try:
            [target] = await route.targets([machine])
        except routes.Unusable as unusable:
            _say(ctx, _unusable_said(route.label, unusable.sentence))
            return {}
        except routes.Refused as refused:
            _say(ctx, f"No alias for {machine.name}: {one_line(refused.sentence, 400)}")
            continue
        jumps[machine.name] = route.proxy_jump if target.hop is not None else ""
    return jumps


def _unusable_said(label: str, why: str) -> str:
    because = f" ({one_line(why, 300).rstrip('.')})" if why else " (said above)"
    return (
        f"No alias was written through {label}, which cannot be used as the hop{because}; those already in the"
        " managed SSH config are left as they are. Set vm_ssh_route: direct where this computer reaches the VMs'"
        " network, or give claude_ssh_options a ProxyJump of your own."
    )


async def _hop_key(ctx: Context, route: routes.Route, files: Files, rules: Rules) -> None:
    """Where the aliases go through the host and ssh would not offer it the key the host's settings name, the lines
    that give the jump that key: a ProxyJump carries none, and the jump reads the person's own config for the host."""
    hop = route.settled.get("hop")
    key = str(hop.get("key") or "") if isinstance(hop, Mapping) else ""
    if not key or not isinstance(hop, Mapping):
        return
    config = files.user if files.user.is_file() else Path(os.devnull)
    place = ["-p", str(hop["port"])] if hop.get("port") else []
    where = f"{hop['user']}@{hop['host']}" if hop.get("user") else str(hop["host"])
    _, out, _ = await shown(ctx.job, rules, config, *place, where)
    if not hop_rules.hop_key_offered(out, key):
        _say(
            ctx,
            f"The aliases reach their VMs through {route.label}, and ssh may not offer it the key the host's settings"
            f" name for it ({key}): a ProxyJump carries none, and the jump reads your own ssh config for the host. A"
            f" key the agent holds works either way; otherwise add to {files.user}:\n  Host {hop['host']}\n"
            f"      IdentityFile {key}",
        )


async def refresh(ctx: Context, host: fleet.Host, names: Sequence[str]) -> bool:
    """deploy --only ssh-config: each VM and listed machine named, or every VM of the pool the fleet owns and then every
    machine machines.yml lists, given its alias from a live read of the fleet; with no names, the prune. Read-only
    against Proxmox. True once done, False where the listed machines' were refused fleet-wide (said, the VMs' done):
    Refused (this module's, engine/fleet.py's or engine/routes.py's) for a refusal, nothing written."""
    import asyncio

    ctx.emit("stage", None, STAGE)
    if not host.aliases:
        _say(ctx, "claude_ssh_config is false, so this project keeps no SSH aliases on this computer. Nothing to do.")
        ctx.emit("stage", None, STAGE, outcome="skipped")
        return True
    files = Files.of(host.environ, paths.state(host.home))
    # This run connects to no VM: a host that cannot be the hop stops nothing here, and the prune still runs.
    route: routes.Route | None = None
    if host.proxmox:
        try:
            route = await routes.settle(ctx, host)
        except routes.Unusable:
            route = None
    through = host.proxmox and (route is None or route.through)
    asked = names or host.proxmox
    found = await asyncio.to_thread(fleet.requested, host, tuple(names), change=False) if asked else fleet.Requested(())
    for each in found.said:
        _say(ctx, each)
    rules = Rules.of(host, names, through=through)
    owned = []
    for target in (each for each in found.targets if each.kind != fleet.MACHINE):
        why = fleet.refusal(target)
        if why and names:
            raise Refused(f"Not writing an alias for {target.name}: {why}")
        if why:
            _say(ctx, f"Left out: {why}.")
        elif target.name:
            owned.append(target)
    reached = [target for target in owned if target.address or rules.domain]
    unaddressed = [target.name for target in owned if target not in reached]
    jumps = await _jumps(ctx, route, reached, rules) if host.proxmox else {}
    workspace = str(host.values["vm_projects_dir"].value or "") if "vm_projects_dir" in host.values else ""
    aliases = [
        Alias(target.name, target.address, target.user, target.identity, jumps[target.name], workspace)
        for target in reached
        if target.name in jumps
    ]
    machines: list[fleet.Target] | None = [target for target in found.targets if target.kind == fleet.MACHINE]
    if names:
        aliases += await _listed(ctx, host, machines or [], workspace)
    done = await write(ctx.job, files, aliases, rules) if aliases else Written()
    said_written(ctx, done, rules, files, aliases)
    if route is not None and any(each.jump for each in aliases if each.name in done.written):
        await _hop_key(ctx, route, files, rules)
    count = len(done.written)
    if not names:
        machines, written = await _every_listed(ctx, host, files, rules, found.names, workspace)
        count += len(written)
    _say(ctx, f"{count} alias{'es' if count != 1 else ''} refreshed in {files.config}.")
    if unaddressed:
        _say(
            ctx,
            f"Not refreshed, no address (stopped, booting, or without the agent): {', '.join(unaddressed)}. An alias"
            " they had is kept as it was.",
        )
    if names:
        _say(ctx, said("Only the VMs and machines named were refreshed; a fleet-wide {line} also prunes.",
                       {"line": _again((), rules.host_flag)}))  # fmt: skip
    else:
        await _prune(ctx, host, files, rules, machines)
    ctx.emit("stage", None, STAGE, outcome="done")
    return machines is not None


async def _listed(ctx: Context, host: fleet.Host, machines: Sequence[fleet.Target], workspace: str) -> list[Alias]:
    """The aliases of machines, listed machines, each key the fleet's vault keeps of theirs filed here first
    (fleet_keys.taken; why one was not, said): listed_alias's, Refused as it is."""
    import asyncio

    if machines and (why := await asyncio.to_thread(fleet_keys.taken, host, [each.identity for each in machines])):
        _say(ctx, why)
    return [await asyncio.to_thread(listed_alias, host, each, workspace) for each in machines]


async def _every_listed(
    ctx: Context, host: fleet.Host, files: Files, rules: Rules, vms: Sequence[str], workspace: str
) -> tuple[list[fleet.Target] | None, tuple[str, ...]]:
    """Fleet-wide, after the VMs', every machine machines.yml lists given its alias, said: the machines and the names
    written; None and none where machines.yml, a machine's options or their write is refused, said, so that no
    machine's block is pruned on a read that failed."""
    import asyncio

    try:
        spelled = await asyncio.to_thread(fleet.listed_names, host.home, (), vms=vms)
        found = await asyncio.to_thread(fleet.requested, host, spelled, change=False) if spelled else None
        machines = list(found.targets) if found is not None else []
        listed = await _listed(ctx, host, machines, workspace)
        done = await write(ctx.job, files, listed, rules) if listed else Written()
    except (fleet.Refused, routes.Refused, Refused) as refused:
        why = one_line(getattr(refused, "sentence", None) or str(refused), 600).removeprefix("error: ")
        _say(ctx, f"No listed machine's alias was refreshed, and none was pruned: {why}")
        return None, ()
    said_written(ctx, done, rules, files, listed)
    return machines, done.written


def listed_alias(host: fleet.Host, target: fleet.Target, workspace: str) -> Alias:
    """The alias of target, a machine machines.yml lists, from a run against host: at its address and port, under its
    identity, with its own vm_ssh_options (routes.own_options; routes.Refused where they cannot be read)."""
    own = routes.own_options(host.home, host.name, host.values, host.environ, target)
    return Alias(target.name, target.address, target.user, target.identity, "", workspace, target.port, True, own)


async def one(
    ctx: Context,
    host: fleet.Host,
    route: routes.Route,
    machine: fleet.Target,
    reached: runner.Target,
    rules: Rules,
    workspace: str,
) -> Alias:
    """`code`'s alias (card G17): machine's alone, from the live read `code` made, written before its window opens,
    which goes through it, and said as a write is: through the hop only where the route's Target for it takes it
    (reached, from Route.targets), a jump of the person's own in claude_ssh_options in its place, with the lines that
    give the hop the host's key where it goes through it. Refused, nothing written, where it is not written: the window
    would have nothing to reach the VM through."""
    import asyncio

    files = Files.of(host.environ, paths.state(host.home))
    jump = route.proxy_jump if route.through and not rules.own_jump and reached.hop is not None else ""
    alias = Alias(machine.name, machine.address, machine.user, machine.identity, jump, workspace)
    if machine.kind == fleet.MACHINE:
        jump, alias = "", await asyncio.to_thread(listed_alias, host, machine, workspace)
    done = await write(ctx.job, files, [alias], rules)
    said_written(ctx, done, rules, files, [alias])
    if machine.name not in done.written:
        raise Refused(f"No alias was written for {machine.name}, so the editor would have nothing to reach it through")
    if jump:
        await _hop_key(ctx, route, files, rules)
    return alias


def unlisted(kept: Sequence[Mapping[str, str]], machines: Sequence[fleet.Target], rules: Rules) -> list[str]:
    """Of the blocks kept (kept_blocks'), the names of this fleet's listed machines' (ours) that machines, all
    machines.yml lists, no longer names as it spells them: ssh's Host matches a name in its letters' case."""
    named = {machine.name for machine in machines}
    return [block["name"] for block in kept if ours(block, rules) and block["name"] not in named]


async def _prune(
    ctx: Context, host: fleet.Host, files: Files, rules: Rules, machines: Sequence[fleet.Target] | None
) -> None:
    """The fleet-wide prune: ssh_config_prune's answer from the host's listing, where there is a host, over the blocks
    no listed machine's alias wrote; and each of this fleet's listed machines' that machines.yml no longer lists, where
    it was read (machines, None where not): removed and said. Another fleet's block is never removed."""
    import asyncio

    listed = await asyncio.to_thread(listing, host) if host.proxmox else []
    kept = kept_blocks(await asyncio.to_thread(read, files.config) or "")
    hosts_kept = [block for block in kept if block["origin"] != LISTED and host.proxmox]
    plan = ssh_config_prune(hosts_kept, listed, OWNED_PATTERN, list(rules.reached_by), rules.origin, list(rules.others))
    gone = unlisted(kept, machines, rules) if machines is not None else []
    if plan["prune"] or plan["refused"] or gone:
        await remove(files, [*plan["prune"], *plan["refused"], *gone])
    if gone:
        _say(ctx, f"Pruned, a machine machines.yml no longer lists: {', '.join(gone)}.")
    if plan["prune"]:
        _say(ctx, f"Pruned, no VM of that name exists any more: {', '.join(plan['prune'])}.")
    if plan["refused"]:
        _say(
            ctx,
            "Removed, a name no alias may have (an address, or one this computer reaches a host of the fleet by):"
            f" {', '.join(plan['refused'])}. Rename the VM in Proxmox.",
        )
    if plan["untagged"]:
        _say(
            ctx,
            f"Left alone: {', '.join(plan['untagged'])}. A VM of that name exists but is not the fleet's, so it is not"
            " this project's. Remove the alias by hand if it is stale.",
        )
    if plan["elsewhere"]:
        listed_said = ", ".join(f"{each['name']} ({each['origin']})" for each in plan["elsewhere"])
        _say(
            ctx,
            f"Left alone, recorded for a host this fleet does not have: {listed_said}. The prune reads only"
            f" {rules.origin}'s VMs: remove such a block from {files.config} by hand once its VM is gone. A block"
            " recorded for a controller is a client's: its code verb takes it out once the editor device holds that"
            " machine no longer.",
        )
    if plan["unknown"]:
        _say(
            ctx,
            f"Left alone, no host recorded: {', '.join(plan['unknown'])}. With more than one host, any of them could"
            " have that VM; the next write of its alias records its host, and a prune against that host removes it.",
        )
    if plan["nameless"]:
        could = ", ".join(plan["held"]) if plan["held"] else "any alias"
        _say(
            ctx,
            f"Nothing pruned: VMID {', '.join(plan['nameless'])} is a member of the pool {host.pool} listed without a"
            f" name, which is what a node that is down looks like, and {could} could be its. Run this again once every"
            " node reports.",
            _line(_again((), rules.host_flag)),
        )


async def unlist(ctx: Context, host: fleet.Host, target: fleet.Target, matter: str) -> str:
    """A released machine's alias removed (release, card J13): its block only where it records this fleet's listed
    machine (ours), read again under the write's lock; another fleet's, or a host's VM's of its name, kept and said
    under matter. Its host key stays filed. The stage's outcome: done, skipped where there is none to remove, or failed
    where it could not be removed, which is said with what removes it."""
    if not host.aliases:
        return "skipped"
    files = Files.of(host.environ, paths.state(host.home))
    rules = Rules.of(host, (target.name,))
    try:
        block, removed = await _cut_ours(files, rules, target.name)
    except (Refused, OSError) as error:
        why = one_line(getattr(error, "sentence", None) or str(error), 300).rstrip(".")
        text = f"Its SSH alias was not removed ({why}): remove its block from {files.config} by hand."
        report.say(ctx, target.identity, matter, text, "")
        return "failed"
    if block is None:
        return "skipped"
    if removed:
        report.say(ctx, target.identity, matter, f"Removed the SSH alias {target.name}.", "")
    else:
        whose = _whose(block, rules)
        report.say(ctx, target.identity, matter, f"Kept the SSH alias {target.name}: it is {whose}.", "")
    return "done"


async def _cut_ours(files: Files, rules: Rules, name: str) -> tuple[dict[str, str] | None, bool]:
    """name's first block (None for none), and whether it was this fleet's and is cut out; Refused where the file
    changed under every one of TRIES writes."""
    import asyncio

    for _ in range(TRIES):
        before = await asyncio.to_thread(read, files.config)
        found = [each for each in kept_blocks(before or "") if each["name"] == name]
        if not found or not ours(found[0], rules):
            return (found[0] if found else None), False
        if await asyncio.to_thread(swap, files.config, before, cut(before or "", name), state=files.state):
            return found[0], True
    raise Refused(f"{files.config} changed under every one of {TRIES} writes, so no alias was removed")


def _listed_of(kept: Sequence[dict[str, str]], name: str) -> list[dict[str, str]]:
    """The blocks of name that record a listed machine, any fleet's, which a VM's destroy keeps."""
    return [each for each in kept if each["origin"] == LISTED and each["name"] == name]


async def forget(ctx: Context, host: fleet.Host, target: fleet.Target, matter: str) -> str:
    """A deleted VM's alias removed (destroy, inside the deletion's shield), unless its block records another host of
    the fleet, or is a listed machine's (any fleet's): then kept, and said under matter. Its host key stays filed. A
    removal that fails is said, with the run that prunes it, and fails nothing: the VM is gone. The stage's outcome:
    done, or skipped where no alias is kept or it could not be removed; in a controller's job (paths.Handed), whose
    home is its own, skipped and said: the person's computer takes its block out at its next aw code (review 707)."""
    import asyncio

    if not host.aliases:
        return "skipped"
    if host.home.handed is not None:
        code = Line("code", {}, host_flag="")
        report.say(ctx, target.identity, matter, said(ELSEWHERE_ALIAS, {"name": target.name, "line": code}), "")
        return "skipped"
    files = Files.of(host.environ, paths.state(host.home))
    rules = Rules.of(host, (target.name,))
    try:
        kept = ssh_config_blocks(await asyncio.to_thread(read, files.config) or "")
        theirs = [each for each in ssh_config_elsewhere(kept, rules.origin, list(rules.others))
                  if each["name"] == target.name]  # fmt: skip
        theirs += _listed_of(kept, target.name)
        if theirs:
            listed = theirs[0]["origin"] == LISTED
            whose = "a listed machine's, its own" if listed else "the VM of the host its block records"
            report.say(
                ctx,
                target.identity,
                matter,
                f"Kept the SSH alias of {target.name} (it records {theirs[0]['origin']}): the alias of a name is"
                f" {whose}, and this run deleted {host.name}'s.",
                "",
            )
            return "done"
        await remove(files, [target.name])
    except (Refused, OSError) as error:
        why = one_line(getattr(error, "sentence", None) or str(error), 300).rstrip(".")
        again = _again((), host.host_flag)
        report.say(
            ctx,
            target.identity,
            matter,
            said("Its SSH alias was not removed ({why}): {line} prunes it.", {"why": why, "line": again}),
            _line(again),
        )
        return "skipped"
    return "done"
