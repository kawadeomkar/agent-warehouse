"""What a machine's system layer should be, as a digest, and what the probe reads of it (card F28; §16.10).

`digest(settings, choices, version)` is the pure function; `version()` the digest of layer 1's code; `ask(...)` what
the helper's `present` reads by `TABLE`, or why only the child does it; `read(...)` that read; `decide(...)` the skip.
Standard library and guest/'s pure modules at import; yaml and the sender inside the functions that use them."""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import hmac
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from claude_vm.guest import system, wiring
from claude_vm.secret import Secret

if TYPE_CHECKING:
    from claude_vm.fleet.overrides import Value
    from claude_vm.guest import remote
    from claude_vm.runs.job import Job
    from claude_vm.ssh import runner

REPO = Path(__file__).resolve().parents[3]
FORM = b"agent-warehouse desired (1)\n"
PASSWORDLESS = system.PASSWORDLESS
# §16.10
CODE = ("playbooks/system.yml", "playbooks/tasks/remote_tmp.yml", "lib/claude_vm/guest/ansible")
SKIPPED_FOLDERS = frozenset({"molecule", "__pycache__"})
ENTRY = {"tailscale": "system"}
LISTS_MOST = 3600
SSHD = ("/run/sshd", "/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d/*")
DUES = frozenset({"lists", "upgrades", "downloads"})
OPTION = re.compile(r"\{(\w+)\}")
NPM_NAME = re.compile(r"(@[^@/\s]+/[^@/\s]+|[^@/\s]+)(?:@([^@/\s]*))?")
NOT_READ = "{what} is no state the probe reads"
NO_DIGEST = "its record holds no digest it converged to"
CHANGED = "its settings or layer 1's code changed since it last converged"
UNREAD = "what layer 1 keeps on it was not read"
MOVED = "a state layer 1 keeps changed since it last converged"


@dataclasses.dataclass(frozen=True)
class Read:
    """One row: the globs read (paths), those that must match (needs), the packages and units, whether the account and
    the hostname, npm's packages by an option; what makes it due (dues, lists' most age); read only where its option
    (when) is true; and the option's value (child) under which only the child does it."""

    paths: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    account: bool = False
    npm: str = ""
    dues: tuple[str, ...] = ()
    lists: str | int = 0
    when: str = ""
    child: tuple[str, object] | None = None


TABLE: Mapping[str, Read] = MappingProxyType(
    {
        "playbooks/system.yml": Read(paths=("{aw_page_writer}",)),
        "playbooks/tasks/remote_tmp.yml": Read(),
        "roles/common/tasks/main.yml": Read(paths=("/etc/hostname",), account=True),
        "roles/common/tasks/names.yml": Read(
            paths=("/etc/apt/apt.conf.d/90claude-on-proxmox-downloads", "/etc/cloud/cloud.cfg.d/*", *SSHD)
        ),
        "roles/common/tasks/apt.yml": Read(
            paths=("/etc/apt/apt.conf.d/90agent-warehouse-downloads",),
            packages=("{common_packages}", "{common_extra_packages}"),
            dues=("lists", "upgrades", "downloads"),
            lists="common_apt_cache_valid_time",
        ),
        "roles/common/tasks/timezone.yml": Read(paths=("/etc/localtime", "/etc/timezone")),
        "roles/common/tasks/user.yml": Read(account=True),
        "roles/common/tasks/sudo.yml": Read(
            paths=("/etc/sudoers", "/etc/sudoers.d/*", "/etc/cloud/cloud.cfg.d/*"), child=(PASSWORDLESS, False)
        ),
        "roles/common/tasks/keys.yml": Read(paths=("~/.ssh", "~/.ssh/authorized_keys")),
        "roles/common/tasks/sshd.yml": Read(paths=SSHD),
        "roles/common/tasks/profile.yml": Read(paths=("/etc/profile.d/local-bin-path.sh",)),
        "roles/common/tasks/ssh_path.yml": Read(paths=("/etc/environment", *SSHD), account=True),
        "roles/common/tasks/tmux.yml": Read(paths=("/etc/tmux.conf",)),
        "roles/common/tasks/services.yml": Read(
            paths=("/dev/virtio-ports/org.qemu.guest_agent.0",), units=("{common_enabled_services}",)
        ),
        "roles/common/tasks/masked_units.yml": Read(units=("{common_masked_units}",)),
        "roles/vscode_server/tasks/main.yml": Read(
            paths=(*SSHD, "/etc/sysctl.d/60-vscode-server.conf", "/proc/sys/fs/inotify/max_user_watches"),
            packages=("bash", "tar"),
        ),
        "roles/dev_tools/tasks/main.yml": Read(
            packages=("{dev_tools_apt_packages}",), account=True, dues=("lists",), lists=LISTS_MOST
        ),
        "roles/dev_tools/tasks/node.yml": Read(
            paths=("/etc/apt/sources.list.d/nodesource.sources", "/etc/apt/preferences.d/nodesource"),
            packages=("nodejs",),
            npm="dev_tools_npm_global_packages",
            when="dev_tools_install_node",
        ),
        "roles/dev_tools/tasks/docker.yml": Read(
            paths=("/etc/apt/sources.list.d/docker.sources",),
            packages=("{dev_tools_docker_packages}",),
            units=("docker.service",),
            account=True,
            when="dev_tools_install_docker",
        ),
        "roles/dev_tools/tasks/gh.yml": Read(
            paths=("/etc/apt/sources.list.d/github-cli.sources",), packages=("gh",), when="dev_tools_install_gh"
        ),
        "roles/dev_tools/tasks/uv.yml": Read(
            needs=("{dev_tools_uv_install_dir}/uv", "{dev_tools_uv_install_dir}/uvx"), when="dev_tools_install_uv"
        ),
        "roles/dev_tools/tasks/rust.yml": Read(
            paths=("/etc/profile.d/cargo-bin-path.sh",),
            needs=("~/.rustup/toolchains/{dev_tools_rust_toolchain}-*/lib/rustlib/components",),
            packages=("rustup",),
            when="dev_tools_install_rust",
        ),
        "roles/tailscale/tasks/system.yml": Read(),
        "roles/tailscale/tasks/ownership.yml": Read(
            paths=(
                "/usr/sbin/tailscaled",
                "/usr/local/sbin/tailscaled",
                "/usr/local/bin/tailscaled",
                "/snap/bin/tailscale",
                "{tailscale_marker_dir}/tailscale-installed",
                "{tailscale_marker_dir}/tailscale-joined",
            ),
            when="tailscale_wanted",
        ),
        "roles/tailscale/tasks/install.yml": Read(
            paths=(
                "/etc/systemd/system/tailscaled.service.d/*",
                "/etc/apt/sources.list.d/tailscale.list",
                "/etc/apt/sources.list.d/tailscale.sources",
                "/etc/default/tailscaled",
            ),
            packages=("python3-debian", "tailscale"),
            units=("tailscaled.service",),
            dues=("lists",),
            lists=LISTS_MOST,
            when="tailscale_wanted",
        ),
    }
)
# §16.10
HELD: Mapping[str, str] = MappingProxyType(
    {
        "settings": "wiring.role_variables of every part of the play, the play's own wait left out",
        "code": "version(): every file of the play's roles, the play, its tasks and the engine's plugins",
        "choices": "the machine's name, and the VMs' password keyed by the host's token where sudo asks for it",
    }
)
CHILD_ONLY: Mapping[str, str] = MappingProxyType(
    {
        "the password sudo asks for": f"{PASSWORDLESS} false: the VMs' password put in place",
        "a run's own wait": "the play's wait for the machine and its temporary directory, which leave no state",
        "a role's checks": "each assert re-runs on what the probe reads, so a state read the same passes them again",
        "a role's handlers": "each runs only where a task of the child's changed something",
    }
)


class Refused(ValueError):
    """What the digest is made from is not what it may be: said by name, never by a value."""


@dataclasses.dataclass(frozen=True)
class Choices:
    """What a run chose of one machine: its name, and the keyed digest of a fleet's secret layer 1 puts there."""

    name: str
    secret: str = ""


@dataclasses.dataclass(frozen=True)
class Ask:
    """What the helper's present is asked of each part (parts), and of what makes layer 1 due (due); or why only the
    child does it (child), nothing asked."""

    parts: Mapping[str, Mapping[str, object]] = dataclasses.field(default_factory=dict)
    due: Mapping[str, object] = dataclasses.field(default_factory=dict)
    child: str = ""


@dataclasses.dataclass(frozen=True)
class Found:
    """What a read found: each part's states, and why layer 1 is due whatever they are."""

    found: Mapping[str, object]
    due: tuple[str, ...]


def keyed(password: Secret | None, key: Secret | None) -> str:
    """The VMs' password as a digest keyed by key (the host's token): never its value."""
    if password is None or key is None:
        return ""
    if not isinstance(password, Secret) or not isinstance(key, Secret):
        raise Refused("the password and its key are each a Secret")
    message = b"vm_password\0" + password.reveal().encode()
    return hmac.new(key.reveal().encode(), message, hashlib.sha256).hexdigest()


def choices(name: str, settings: Mapping[str, Value], *, password: Secret | None, key: Secret | None) -> Choices:
    """name's choices: the password's keyed digest where passwordless sudo is off, so that layer 1 puts it there."""
    held = settings.get(PASSWORDLESS)
    off = held is not None and held.value is False
    return Choices(name, keyed(password, key) if off else "")


def _files(repo: Path) -> list[Path]:
    found: list[Path] = []
    for where in (*(f"roles/{part}" for part in system.PARTS), *CODE):
        top = repo / where
        walked = top.rglob("*") if top.is_dir() else [top]
        found += [path for path in walked if path.is_file() and not SKIPPED_FOLDERS & set(path.parts)]
    return sorted(found)


@functools.cache
def version(repo: Path = REPO) -> str:
    """The digest of layer 1's code: every file of the play's roles, the play, its tasks and the engine's plugins."""
    digest = hashlib.sha256(FORM)
    for path in _files(repo):
        held = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{path.relative_to(repo).as_posix()}\0{held}\n".encode())
    return digest.hexdigest()


def digest(settings: Mapping[str, Value], choices: Choices, version: str) -> str:
    """What the machine should be: the play's variables for every part but the play's own, its choices and version.
    wiring.Refused where the settings are not what the variables are made from."""
    if not isinstance(choices, Choices) or not isinstance(version, str) or not version:
        raise Refused("a digest is made from the settings, a Choices and the code's version")
    document = wiring.role_variables(settings, choices.name, system.PARTS)
    held = {name: value for name, value in document.items() if name not in wiring.PLAY}
    text = json.dumps(
        {"choices": dataclasses.asdict(choices), "variables": held, "version": version},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(FORM + text.encode()).hexdigest()


def seen(found: Mapping[str, object]) -> str:
    """The digest of what a read found."""
    return hashlib.sha256(FORM + json.dumps(found, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@functools.cache
def reached(part: str, repo: Path = REPO) -> tuple[str, ...]:
    """Each task file of the part's role the play runs, from repo's top."""
    from claude_vm import golden

    files = golden.reached(part, ENTRY.get(part, "main"), repo=repo)
    return tuple(path.relative_to(repo).as_posix() for path in files if path.parent.name == "tasks")


def options(document: Mapping[str, object], repo: Path = REPO) -> dict[str, object]:
    """The play's roles' defaults under document's variables, under the roles' own vars; a templated one left out."""
    import yaml

    def plain(where: str) -> dict[str, object]:
        found: dict[str, object] = {}
        for part in system.PARTS:
            path = repo / "roles" / part / where
            held = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
            for name, value in (held or {}).items():
                if "{{" not in json.dumps(value, default=str):
                    found[name] = value
        return found

    return {**plain("defaults/main.yml"), **document, **plain("vars/main.yml")}


def _filled(template: str, given: Mapping[str, object]) -> list[str] | None:
    named = OPTION.findall(template)
    if not named:
        return [template]
    if len(named) != 1 or named[0] not in given:
        return None
    value = given[named[0]]
    items = list(value) if isinstance(value, (list, tuple)) else [value]
    if not all(isinstance(item, (str, int)) and not isinstance(item, bool) for item in items):
        return None
    return [template.replace(f"{{{named[0]}}}", str(item)) for item in items]


def _all(templates: Sequence[str], given: Mapping[str, object]) -> list[str] | None:
    made: list[str] = []
    for template in templates:
        filled = _filled(template, given)
        if filled is None:
            return None
        made += filled
    return made


def _npm(option: str, given: Mapping[str, object]) -> list[list[str]] | None:
    value = given.get(option, ())
    if not isinstance(value, (list, tuple)):
        return None
    names = [NPM_NAME.fullmatch(str(item)) for item in value]
    if not all(names):
        return None
    return [[match[1], match[2] or ""] for match in names if match]


def _part(rows: Sequence[Read], given: Mapping[str, object], due: dict[str, object]) -> dict[str, object] | str:
    lists: dict[str, list[str]] = {"paths": [], "needs": [], "packages": [], "units": []}
    npm: list[list[str]] = []
    account = False
    for row in rows:
        if row.child and given.get(row.child[0]) == row.child[1]:
            return f"{row.child[0]} is {json.dumps(row.child[1])}"
        if row.when and given.get(row.when) is not True:
            continue
        for field, held in lists.items():
            made = _all(getattr(row, field), given)
            if made is None:
                return NOT_READ.format(what=f"what {field} its options name")
            held += made
        if row.npm:
            found = _npm(row.npm, given)
            if found is None:
                return NOT_READ.format(what=f"what {row.npm} names")
            npm += found
        account = account or row.account
        for word in row.dues:
            _due(word, row, given, due)
    return {**{field: sorted(set(held)) for field, held in lists.items()}, "npm": npm, "account": account}


def _due(word: str, row: Read, given: Mapping[str, object], due: dict[str, object]) -> None:
    if word == "lists":
        most = row.lists if isinstance(row.lists, int) else given.get(row.lists)
        if isinstance(most, int) and not isinstance(most, bool):
            held = due.get("lists")
            due["lists"] = max(1, min(most, held) if isinstance(held, int) else most)
    elif word == "upgrades":
        due["upgrades"] = given.get("common_apt_upgrade") is True
    elif word == "downloads":
        due["downloads"] = given.get("common_apt_keep_downloads") is not True


def ask(document: Mapping[str, object], *, wait: bool, repo: Path = REPO) -> Ask:
    """What the helper's present is asked of a machine whose play's variables are document (every part's), and of
    cloud-init where the play waits for it; Ask's child, why only the child does it, where a row says so or a task file
    the play runs has no row."""
    from claude_vm.guest.signin import claude

    given = {**options(document, repo), "aw_page_writer": claude.PAGE_WRITER_PATH}
    due: dict[str, object] = {"cloud_init": wait}
    parts: dict[str, Mapping[str, object]] = {}
    play = [path for path in TABLE if path.startswith("playbooks/")]
    for part in system.PARTS:
        files = [*play, *reached(part, repo)] if part == system.PARTS[0] else reached(part, repo)
        missing = [path for path in files if path not in TABLE]
        if missing:
            return Ask(child=NOT_READ.format(what=", ".join(missing)))
        made = _part([TABLE[path] for path in files], given, due)
        if isinstance(made, str):
            return Ask(child=made)
        if any(made[field] for field in ("paths", "needs", "packages", "units", "account", "npm")):
            parts[part] = made
    return Ask(parts=parts, due=due)


def asked(ask: Ask, user: str, *, due: bool) -> dict[str, object]:
    """What the helper's present is given for ask on a machine whose account is user, with due's reads or none."""
    return {"user": user, "parts": dict(ask.parts), "due": dict(ask.due) if due else None}


def answer(lines: Sequence[object], ask: Ask) -> Found | None:
    """The helper's last line read as a Found of every part ask names: None where it is not one."""
    last = lines[-1] if lines else None
    if not isinstance(last, dict) or not isinstance(last.get("found"), dict) or not isinstance(last.get("due"), list):
        return None
    if set(last["found"]) != set(ask.parts):
        return None
    return Found(last["found"], tuple(str(each) for each in last["due"]))


def decide(converged: str, present: str, wanted: str, ask: Ask, found: Found | None) -> str:
    """Why layer 1's child runs on a machine whose record holds converged and present, wanted its digest now and found
    what was read: "" where it may be left."""
    if not converged:
        return NO_DIGEST
    if converged != wanted:
        return CHANGED
    if ask.child:
        return ask.child
    if found is None or not present:
        return UNREAD
    if found.due:
        return found.due[0]
    if seen(found.found) != present:
        return MOVED
    return ""


async def read(
    job: Job,
    target: runner.Target,
    user: str,
    ask: Ask,
    *,
    due: bool,
    env: Mapping[str, str],
    password: remote.Password | None,
    become_exe: str,
) -> Found | None:
    """What the helper's present found of ask's parts on target, as root, with due's reads where due: None where it
    did not answer whole."""
    from claude_vm.guest import remote

    outcome = await remote.helper(
        job, target, "present", asked=asked(ask, user, due=due), password=password, env=env, become_exe=become_exe
    )
    if not isinstance(outcome, remote.Answer) or outcome.status != 0:
        return None
    return answer(outcome.lines, ask)
